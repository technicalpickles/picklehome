# Homelab services

Each directory in `homelab/services/` is one service on picklelab. Read [homelab/services/CLAUDE.md](../../../../homelab/services/CLAUDE.md) before changing one.

## Sub-features

- `scripts`: shell scripts parse.
- `env`: names in `.env.vars` exist in `.env.template`.
- `compose`: the compose files parse, and each required variable has a source.
- `units`: systemd accepts the units and timers, and the scripts they run are executable.
- `image`: the Dockerfile builds.

## How to get to it (user POV)

- `just deploy-<service>`, which changes picklelab and is not part of verifying.

## Driving it with check-service

Preconditions: Docker is running and `shellcheck` is installed.

- **Files.** Run `.claude/skills/verify/scripts/check-service <service>`, about 20 seconds. Every line reads `PASS` or `SKIP`, and the exit code is 0. Report each `SKIP`.
- **A base compose file in another repo.** `brineworks-server` and `nikke` need its path as a second argument, for example `.claude/skills/verify/scripts/check-service nikke <nikke-roster-scanner checkout>/compose.yaml`.
- **Script behavior.** Run `uv run pytest tests/homelab tests/scripts`. For backup, run `mise exec restic@0.16.4 -- uv run pytest tests/homelab/test_backup_second_repo.py`, 2 to 4 minutes.
- **Image.** Commit, then run `scripts/check-images --changed-since origin/<your PR's base branch>`. It pushes nothing and builds only the images your commits changed, which can be none. Skip it if you touched no Dockerfile and no file an image copies in; the `build` lines at the end of the script list those.

## Gotchas

- `check-service` uses a placeholder for every variable. It cannot tell you that a secret exists in 1Password, a port is free, or a container starts.
- It proves nothing about sudoers files or anything `deploy.sh` does on the host. Report those as not verified.
- openclaw's gateway config is only partly here. `deploy.sh` sets most of it, and `openclaw.tools.json5` and `openclaw.mcp.json5` are gitignored symlinks, explained under "Include-file setup" in [its README](../../../../homelab/services/openclaw/README.md). OpenClaw also picks up provider keys from the environment by itself, so a key can be in use with no config naming it.
- `check-images` compares commits, so it skips an uncommitted Dockerfile change and still exits 0.
