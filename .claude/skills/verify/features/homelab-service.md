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
- **Image.** Commit, then run `scripts/check-images --changed-since origin/main`. It builds only the images your commits changed and pushes nothing.

## Gotchas

- `check-service` uses a placeholder for every variable. It cannot tell you that a secret exists in 1Password, a port is free, or a container starts.
- It proves nothing about sudoers files or anything `deploy.sh` does on the host. Report those as not verified.
- `check-images` compares commits, so it skips an uncommitted Dockerfile change and still exits 0.
