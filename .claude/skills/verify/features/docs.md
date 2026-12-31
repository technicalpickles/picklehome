# Docs and comments

A change is docs-only when every changed line is Markdown prose or a comment. The full test suite is optional for it, because CI runs it on the PR.

## Driving it

- **Claims.** Check each factual sentence you wrote against the code or config that makes it true, on `origin/main` after a fetch. Another doc or comment is a lead, not proof. For behavior that comes from a dependency, read its docs or source at the version pinned here.
- **Absence.** "Nothing uses X" needs more than a grep of this repo. A dependency can pick up an environment variable by itself, and part of a service's config can live elsewhere ([openclaw's does](homelab-service.md#gotchas)).
- **Siblings.** `git grep` the old wording. Fix the other copies, or list them in the PR.
- **Tests that read docs.** `git add` the files, then run `uv run pytest tests/test_no_sensitive_identifiers.py tests/network/test_tailscale_policy.py`.
- **A comment inside a config file or script.** Also run that file's check from the table in [SKILL.md](../SKILL.md), since a misplaced comment can break it. For `.env.template`, that is `uv run pytest tests/scripts`.

## Evidence

No check can fail on a wrong sentence. For each claim, give the file and line that proves it, or the URL and version, and say what only the live system could confirm.
