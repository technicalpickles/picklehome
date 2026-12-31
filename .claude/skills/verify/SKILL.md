---
name: verify
description: Prove a picklehome change works without touching the house or picklelab. Covers the Python CLIs, `uv run pytest`, climate YAML, homelab service files (compose, systemd units, scripts, Dockerfiles), and docs. Use before calling any change here done, before opening a PR, or when unsure whether a command is safe to run.
---

# Verify a picklehome change

This repo controls real locks, a garage door, thermostats, lights and a home server. Treat every `just` recipe, project CLI and repo script as live unless this skill or its [feature map](features/README.md) says to run it. So is anything else that reaches a device, its cloud account, picklelab or the tailnet, such as `ssh`, `op`, `tailscale` or `curl`. Reading files is fine, and so are `git` and `gh` on your own branch. A push or merge to `main` is live: it publishes images and can apply the tailnet policy.

Work in a worktree, from its root. Never set this up in the main checkout: its `.env` holds real credentials.

## Launch

There is no server to start. Install the dependencies and put a fake `.env` in place:

```bash
uv sync --locked
mkdir -p tmp/verify
cp -n .claude/skills/verify/verify.env .env
```

Without that `.env`, `just` and some modules find the main checkout's real one, because a worktree sits inside it.

## Doctor

Run this before anything else through `just`:

```bash
cmp .claude/skills/verify/verify.env .env && just climate-status
```

It must print `ECOBEE_API_KEY not set` and exit 1. If `cmp` reports a difference, stop. That `.env` is not yours to replace. If you see thermostats, your shell has real credentials in it, so stop too.

## Drive

| You changed | Do this |
|---|---|
| Python code or a CLI | [features/python-cli.md](features/python-cli.md) |
| `climate/config/*.yaml` | [features/climate-config.md](features/climate-config.md) |
| Anything under `homelab/services/` | [features/homelab-service.md](features/homelab-service.md) |
| Only docs or comments | [features/docs.md](features/docs.md), which needs no Launch or Doctor |
| The `Justfile` | `just --list`, then `just --dry-run <recipe>`, which prints the commands and runs nothing |

Unless the change is docs-only, finish with the full test suite. This is what CI runs, with the restic version from picklelab. It takes 3 to 8 minutes, longer than most agent command timeouts, so run it in the background and read the file when it ends:

```bash
mise exec restic@0.16.4 -- uv run pytest > tmp/verify/pytest.txt 2>&1; echo "exit $?" >> tmp/verify/pytest.txt
```

Without `mise exec`, the 15 backup tests skip and pytest still exits 0.

## Commands that change something

Never run these to verify a change. `--dry-run` as a flag to `just` itself is the only safe way to look at them.

| Changes | Commands |
|---|---|
| Thermostats | `just climate-sync`, `climate-comforts-sync`, `climate-create-climate`, `climate-hvac-mode`, `climate-settings-sync`, `climate-sensors-sync`, `climate-comfort-switch` |
| Purifiers, mini-splits | `just blueair set`, `blueair-set`, `hisense set` |
| Lights, fans | `just lutron on\|off\|set`, `just hue on\|off\|set\|scene\|pair` |
| Garage door | `just garage open\|close` |
| WiFi, tailnet | `just unifi rename\|api`, `just unifi wifi set-power\|set-channel\|locate`, `just tailscale <anything>` |
| Saved logins | `just dotenv`, `just climate-auth`, `just <module> auth`, `just secret-entry` |
| picklelab | `just deploy-*`, `seed-*`, `rotate-*`, `*-now`, `nikke-login`, `install-openclaw-pipe`, `obsidian-sync-exec`, and any `deploy.sh` or `homelab/scripts/` script run by hand |
| Dev hosts, registry | `just devhost-*`, `scripts/check-images --push` |

These sound safe and are not offline:

- `just climate-*-dry` and `climate-validate` push nothing, but they read the live thermostats and can rewrite the saved Ecobee login.
- `just disk-monitor-check` connects to picklelab over ssh and writes its history and alert state.
- `just *-status`, `*-logs` and `*-verify` read live devices or picklelab. They show what is deployed, not your change.

## Traps

- **The fake `.env` protects `just`, not `uv run`.** Most modules only read variables that `just` exported. `uv run python garage/garage_cli.py open` ignores `.env`, uses any login saved in your home directory, and opens the door.
- **A test can pass alone and fail in a full run.** Importing `network/` or `lighting/` loads the nearest `.env` into the whole pytest process. Clear the variable with `monkeypatch.delenv` in the test, as `tests/ambient/test_client.py` does.
- **`tests/test_no_sensitive_identifiers.py` scans tracked files only.** Run `git add` on new files before you trust it. This repo is public.

## Evidence

Put output in `tmp/verify/`, which git ignores, and paste the parts that matter into the PR. Show three things: the command, its output with the exit code, and the check failing when the change is broken or reverted. If no check can fail on your change, say so and give the source that proves it instead. Breaking something unrelated only tests the checker. Say what you could not verify. A service change first runs for real at the deploy, which is not part of this skill.

## Cleanup

After CI is green, so a red run doesn't mean doing Launch again:

```bash
cmp .claude/skills/verify/verify.env .env && rm .env
```

`tmp/verify/` stays until the worktree is removed, so copy out anything you still need. `check-service` removes its own container. If `check-images` built something, remove it with `docker rmi check-images/<name>`.
