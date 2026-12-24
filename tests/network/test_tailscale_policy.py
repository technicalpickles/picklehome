import json
import re
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from network import tailscale_policy as tp

OWNER = "owner@example.com"
REPO_NETWORK = Path(tp.__file__).parent


def fake_session(validate_body=None, status=200):
    s = MagicMock()
    users = MagicMock()
    users.json.return_value = {"users": [{"loginName": OWNER, "role": "owner"},
                                         {"loginName": "other@example.com", "role": "member"}]}
    s.get.return_value = users
    resp = MagicMock(ok=status < 400, status_code=status)
    resp.json.return_value = {} if validate_body is None else validate_body
    s.post.return_value = resp
    return s


def test_placeholder_round_trips():
    text = '{"sshTests": [{"src": "owner@example.com"}]}'
    in_git = tp.to_git(text, OWNER)
    assert OWNER not in in_git
    assert tp.OWNER_PLACEHOLDER in in_git
    assert tp.to_console(in_git, OWNER) == text


def test_owner_login_requires_exactly_one_owner():
    s = MagicMock()
    s.get.return_value.json.return_value = {"users": [{"loginName": "a@x", "role": "member"}]}
    with pytest.raises(RuntimeError, match="exactly one tailnet owner"):
        tp.owner_login(s)


def test_validate_sends_real_login_and_passes_on_empty_body(tmp_path, capsys):
    f = tmp_path / "p.hujson"
    f.write_text('{"src": "OWNER_LOGIN"}')
    s = fake_session()
    assert tp.validate(s, [f]) == 0
    assert s.post.call_args.kwargs["data"] == b'{"src": "owner@example.com"}'
    assert "PASS" in capsys.readouterr().out


def test_validate_fails_on_http_200_with_report_and_hides_login(tmp_path, capsys):
    f = tmp_path / "p.hujson"
    f.write_text("{}")
    s = fake_session({"message": "test(s) failed", "data": [{"user": OWNER}]})
    assert tp.validate(s, [f]) == 1
    out = capsys.readouterr().out
    assert "FAIL" in out
    assert OWNER not in out


def test_committed_policies_carry_no_login():
    for name in ("tailscale-policy.hujson",):
        text = (REPO_NETWORK / name).read_text()
        assert "@" not in text.replace("alice@example.com", "").replace("bob@example.com", ""), name


def test_render_with_owner_needs_no_api(tmp_path, monkeypatch, capsys):
    # CI renders with the login from a secret and has no OAuth client for the API.
    f = tmp_path / "p.hujson"
    f.write_text('{"src": "OWNER_LOGIN"}')
    monkeypatch.setattr(tp, "session", lambda: pytest.fail("render --owner must not call the API"))
    monkeypatch.setattr("sys.argv", ["tailscale_policy.py", "render", str(f), "--owner", OWNER])
    assert tp.main() == 0
    assert capsys.readouterr().out == '{"src": "owner@example.com"}'


def load_policy():
    text = (REPO_NETWORK / "tailscale-policy.hujson").read_text()
    # Drop // comments and trailing commas, leaving strings alone.
    text = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*', lambda m: m.group(1) or "", text)
    text = re.sub(r'("(?:\\.|[^"\\])*")|,(?=\s*[}\]])', lambda m: m.group(1) or "", text)
    return json.loads(text)


# These reach skift and nothing else, and nothing connects in to them.
SKIFT_ONLY = ["tag:cloud-claude", "tag:mill"]
PEOPLE = {"autogroup:member", "autogroup:admin", "autogroup:owner", tp.OWNER_PLACEHOLDER}


def can_include(src, tag):
    """Fail closed: only people and other tags are known not to cover the tag's nodes."""
    if src in PEOPLE:
        return False
    return not (src.startswith("tag:") and src != tag)


@pytest.mark.parametrize("tag", SKIFT_ONLY)
def test_skift_only_tags_reach_skift_and_nothing_else(tag):
    # The policy's own tests can only sample ports. This reads every rule.
    policy = load_policy()
    assert "acls" not in policy
    grants = [g for g in policy["grants"] if any(can_include(s, tag) for s in g["src"])]
    assert grants == [{"src": [tag], "dst": ["tag:skift"], "ip": ["tcp:80"]}]
    assert not [r for r in policy["ssh"] if any(can_include(s, tag) for s in r["src"])]
    # Nor may the tag own tags, serve publicly, or auto-approve anything.
    assert not [t for t, owners in policy["tagOwners"].items() if tag in owners]
    for attr in policy["nodeAttrs"]:
        assert not any(can_include(t, tag) for t in attr["target"])
    assert tag not in json.dumps(policy.get("autoApprovers", {}))


def test_people_reach_every_zone_and_service_but_skift_only_tags():
    # The member grant lists destinations, so a new tag or service must be added.
    policy = load_policy()
    [people] = [g for g in policy["grants"] if g["src"] == ["autogroup:member"]]
    wanted = set(policy["tagOwners"]) - set(SKIFT_ONLY)
    wanted |= set(re.findall(r"svc:[a-z0-9-]+", json.dumps(policy)))
    served = set()
    for script in REPO_NETWORK.parent.glob("homelab/services/*/deploy.sh"):
        served |= set(re.findall(r"--service=(svc:[a-z0-9-]+)", script.read_text()))
    assert served, "found no Services in the deploy scripts"
    wanted |= served
    wanted |= {"autogroup:member", "autogroup:internet"}
    assert wanted - set(people["dst"]) == set()
    for grant in policy["grants"]:
        assert not {"*", "autogroup:tagged", *SKIFT_ONLY} & set(grant["dst"]), grant


def test_every_tag_is_tested_against_every_zone_and_service():
    # The policy's deny lists are kept by hand. A tag or Service added to the
    # policy but not to them leaves that pair untested.
    policy = load_policy()
    [people] = [g for g in policy["grants"] if g["src"] == ["autogroup:member"]]
    zones = set(policy["tagOwners"]) | {d for d in people["dst"] if d.startswith("svc:")}
    blocks = {b["src"]: b for b in policy["tests"]}
    assert set(policy["tagOwners"]) - set(blocks) == set(), "tags with no tests block"
    missing = {}
    for src in policy["tagOwners"]:
        entries = blocks[src].get("accept", []) + blocks[src].get("deny", [])
        gap = zones - {src} - {e.rsplit(":", 1)[0] for e in entries}
        if gap:
            missing[src] = sorted(gap)
    assert not missing, "add an accept or deny entry to these tests blocks"


def test_no_doc_carries_its_own_copy_of_the_policy():
    # A pasted snippet goes stale and reads as something to add in the console.
    root = REPO_NETWORK.parent
    point_in_time = ("docs/plans/", "docs/superpowers/", "docs/adr/")
    tracked = subprocess.run(["git", "ls-files", "*.md"], cwd=root, check=True,
                             capture_output=True, text=True).stdout.split()
    copies = [f for f in tracked if not f.startswith(point_in_time)
              and re.search(r'"(tagOwners|grants|autoApprovers)"\s*:', (root / f).read_text())]
    assert not copies, 'edit network/tailscale-policy.hujson; see network/README.md "Tailnet policy"'
