#!/usr/bin/env python3
"""
Tailnet policy file: fetch the live copy into git, and validate a local file
against Tailscale's validate endpoint.

The live policy is still edited in the admin console. `fetch` copies it into
network/tailscale-policy.hujson so changes show up as reviewable diffs; git is
a copy, not the source of truth, until the gitops cutover.

`validate` posts a file to /acl/validate, which parses it and runs its
`tests` and `sshTests` without applying anything. The endpoint returns HTTP
200 even when the policy fails: an empty JSON object means pass, anything
else is the failure report.

Tests that need a person as their source (sshTests only accept a login or a
tag, never an autogroup) name the tailnet owner as the placeholder
OWNER_LOGIN, so the login never lands in this public repo. `fetch` swaps the
owner's login for the placeholder, `validate` swaps it back before sending,
and `render` prints a file with the real login, ready to paste into the
console (`just tailscale-policy-render | pbcopy`). CI passes `--owner` from a
secret instead, because under GitOps it authenticates with a federated
identity and has no OAuth client to look the login up with.

Read-only: uses TAILSCALE_OAUTH_CLIENT_ID/SECRET (all:read is enough for
all three), never mutates the tailnet.

Usage:
    uv run --with requests --with python-dotenv network/tailscale_policy.py fetch
    uv run --with requests --with python-dotenv network/tailscale_policy.py validate [FILE ...]
    uv run --with requests --with python-dotenv network/tailscale_policy.py render [FILE]
"""

import argparse
import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

API = "https://api.tailscale.com/api/v2"
LIVE_COPY = Path(__file__).with_name("tailscale-policy.hujson")
DRAFT = Path(__file__).with_name("tailscale-policy.draft.hujson")
OWNER_PLACEHOLDER = "OWNER_LOGIN"


def owner_login(s: requests.Session) -> str:
    resp = s.get(f"{API}/tailnet/-/users", timeout=15)
    resp.raise_for_status()
    owners = [u["loginName"] for u in resp.json()["users"] if u.get("role") == "owner"]
    if len(owners) != 1:
        raise RuntimeError(f"expected exactly one tailnet owner, found {len(owners)}")
    return owners[0]


def to_git(text: str, owner: str) -> str:
    return text.replace(owner, OWNER_PLACEHOLDER)


def to_console(text: str, owner: str) -> str:
    return text.replace(OWNER_PLACEHOLDER, owner)


def session() -> requests.Session:
    resp = requests.post(
        f"{API}/oauth/token",
        auth=(os.environ["TAILSCALE_OAUTH_CLIENT_ID"], os.environ["TAILSCALE_OAUTH_CLIENT_SECRET"]),
        data={"grant_type": "client_credentials"},
        timeout=10,
    )
    resp.raise_for_status()
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {resp.json()['access_token']}"
    return s


def fetch(s: requests.Session, out: Path) -> int:
    resp = s.get(f"{API}/tailnet/-/acl", headers={"Accept": "application/hujson"}, timeout=15)
    resp.raise_for_status()
    text = resp.text if resp.text.endswith("\n") else resp.text + "\n"
    text = to_git(text, owner_login(s))
    out.write_text(text)
    print(f"wrote {out} ({len(text)} bytes, etag {resp.headers.get('ETag', '?')})")
    return 0


def validate(s: requests.Session, paths: list[Path]) -> int:
    failed = 0
    owner = owner_login(s)
    for path in paths:
        resp = s.post(
            f"{API}/tailnet/-/acl/validate",
            headers={"Content-Type": "application/hujson"},
            data=to_console(path.read_text(), owner).encode(),
            timeout=20,
        )
        try:
            body = resp.json()
        except ValueError:
            body = {"raw": resp.text}
        if resp.ok and body == {}:
            print(f"PASS  {path}")
            continue
        failed += 1
        print(f"FAIL  {path} (HTTP {resp.status_code})")
        print(to_git(json.dumps(body, indent=2), owner))
    return 1 if failed else 0


def render(path: Path, owner: str) -> int:
    sys.stdout.write(to_console(path.read_text(), owner))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="copy the live policy into git")
    f.add_argument("--out", type=Path, default=LIVE_COPY)
    v = sub.add_parser("validate", help="validate policy files (default: live copy and draft)")
    v.add_argument("files", nargs="*", type=Path, default=[LIVE_COPY, DRAFT])
    r = sub.add_parser("render", help="print a policy file with the owner's login filled in, for the console")
    r.add_argument("file", nargs="?", type=Path, default=LIVE_COPY)
    r.add_argument("--owner", help="the owner's login; skips the API lookup (CI has no OAuth client)")
    args = parser.parse_args()

    if args.cmd == "render":
        return render(args.file, args.owner or owner_login(session()))
    s = session()
    if args.cmd == "fetch":
        return fetch(s, args.out)
    return validate(s, args.files)


if __name__ == "__main__":
    sys.exit(main())
