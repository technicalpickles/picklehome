# Backup

Nightly restic backups of `/srv/data` with Postgres database dumps. Runs as a dedicated `backup` system user via systemd timer at 3am. A second unit then copies the snapshots to a [separate disk](#second-repo).

## What's backed up

Everything under `/srv/data`, except the raw Postgres data directories (backed up via SQL dumps instead), and a few paths deliberately excluded because the `backup` user has no read access to them by design (see [Security Model](#security-model)).

| Service | Captured | How |
|---------|----------|-----|
| climate-auto-switch | OAuth tokens, last-state, run log | restic snapshots `/srv/data/climate-auto-switch/` directly (flat files, no database) |
| brineworks-server | Postgres data | `dump_postgres` runs `pg_dumpall` into `/srv/data/brineworks-server/dumps/pg_dumpall.sql`; the raw `db/` dir is excluded from the restic run |
| bugsink | Postgres data | Same as brineworks-server, into `/srv/data/bugsink/dumps/pg_dumpall.sql`; raw `db/` excluded |

See [How Database Dumps Work](#how-database-dumps-work) for the `dump_postgres` mechanics.

## Retention

GFS (grandfather-father-son) retention, pruned automatically after each run. Both repos use these numbers, but each prunes its own snapshots:

- **7 daily** snapshots
- **4 weekly** snapshots
- **6 monthly** snapshots

## Backup targets

| Repo | Where | Written by |
|------|-------|------------|
| Primary | `/srv/backups/restic`, on the NUC's own SSD | `backup.service` |
| Second | `/mnt/backup-sandisk/restic`, on the old SanDisk in a USB case | `backup-second-repo.service` |

An offsite repo is still to do (Backblaze B2, `picklehome.homelab.backup#2`). It gets its own unit, added to `OnSuccess=` in `backup.service` next to the second repo's.

### Second repo

It holds the same `nightly` snapshots as the primary, encrypted with the same password.

**It covers** a dead main SSD, a full `/srv`, a damaged primary repo, and snapshots deleted from the primary by mistake.

**It does not cover** anything that takes out the whole machine or the house: theft, fire, a power surge, or someone with root on picklelab. Both disks are plugged into the same NUC. A file deleted from `/srv/data` also ages out of both repos on the same schedule.

How a run goes:

1. `backup.service` finishes cleanly, and systemd starts `backup-second-repo.service` (`OnSuccess=`). After a failed or partial primary run, the second repo is not touched. The next clean run copies whatever it missed.
2. `second-repo.sh copy` checks that `/mnt/backup-sandisk` is mounted. If it isn't, it writes nothing and fails.
3. `restic copy` brings over the snapshots the second repo doesn't have. It verifies every blob it reads, so damaged primary data fails the copy instead of spreading. That is why this isn't an `rsync` of the repo directory.
4. Only after a complete copy, `restic forget --prune` applies retention.

Both units alert on Telegram, and the alert names the unit. `backup.service` means the primary failed. `backup-second-repo.service` means last night's primary backup is fine and the second copy is not, and its error line starts with `ERROR: SECOND backup repo`.

If the disk was unplugged, plug it in, run `sudo mount /mnt/backup-sandisk`, then `just backup-second-now`. If it was replaced, follow [the runbook](../../../docs/runbooks/provision-backup-sandisk.md), then run `just deploy-backup` to create the repo. The nightly run never creates one.

## Prerequisites (one-time)

Create a `Restic Backup` item in the `picklehome` 1Password vault:

| field | value |
|-------|-------|
| `repository` | `/srv/backups/restic` (local for now) |
| `password` | generate with `openssl rand -base64 32` (**losing this means losing all backups**) |

## First-time Setup

```bash
just deploy-backup   # install restic, create backup user, set up ACLs, init both repos, enable timer
```

No local `.env` needed — secrets resolve host-side via `op run` against picklelab's
1Password service-account token, same as every other service (see
[homelab/services/README.md](../README.md)).

`deploy.sh` is idempotent. It creates the `backup` system user (in `docker` group so `docker exec` works for pg_dump), sets up ACLs on service data dirs (so the backup user can read files owned by container UIDs), and initializes each restic repo if not already initialized. It stops before changing anything if `/mnt/backup-sandisk` isn't mounted.

## Deploying Updates

```bash
just deploy-backup
```

## Running Backups

```bash
just backup-now               # manual trigger (both repos)
just backup-second-now        # copy to the second repo only
just backup-snapshots         # list snapshots
just backup-second-snapshots  # list snapshots in the second repo
just backup-status            # timer status + next run
just backup-logs              # last 50 journal lines from both units
```

## How Database Dumps Work

The script uses `docker exec` with a container lookup via compose labels, rather than `docker compose exec`, so it doesn't need read access to service `.env` files:

```bash
docker ps --filter "label=com.docker.compose.project=<service>" \
          --filter "label=com.docker.compose.service=db" \
          --format '{{.Names}}'
```

Dumps land inside `/srv/data/<service>/dumps/pg_dumpall.sql`, so the single `restic backup /srv/data` picks them up alongside file data. Dumps write to a temp file and only `mv` into place on success, so a failed dump preserves the previous good one.

A dump failure doesn't block the rest of the backup: restic still runs, other dumps still run, and the script exits non-zero so systemd marks the run as failed for operator visibility.

## Restore

Restores use `restic restore`. The restic repo and password are in 1Password (`op://picklehome/Restic Backup`).

```bash
# On the target host:
export RESTIC_REPOSITORY=$(sudo /opt/homelab/homelab/services/backup/read-picklehome-var.sh RESTIC_REPOSITORY)
export RESTIC_PASSWORD=$(sudo /opt/homelab/homelab/services/backup/read-picklehome-var.sh RESTIC_PASSWORD)
sudo -u backup -E restic snapshots             # list available snapshots
sudo mkdir -p /srv/restore && sudo chown backup:backup /srv/restore
sudo -u backup -E restic restore latest --target /srv/restore   # files land in /srv/restore/srv/data
```

These work as-is at an interactive terminal (a plain `sudo -u backup ...` isn't covered
by the `NOPASSWD: /usr/bin/sudo -u backup *` sudoers rule verbatim, so sudo falls back
to prompting for your own password, which you can type). **Scripted or non-interactive
use (e.g. `ssh host "sudo -u backup ..."`, or an agent checking backup-readability for
another service) has no TTY to prompt into and fails with "a password is required."**
The rule only matches when `sudo` itself is the command being run -- double it:
`sudo sudo -u backup <cmd>` (or `sudo -n sudo -u backup <cmd>` to fail fast instead of
hanging if something's still wrong). Confirmed while checking `open-webui`'s backup
readability, 2026-07-21.

Database dumps inside the restored tree can be replayed into a fresh Postgres with:

```bash
cat /srv/data/<service>/dumps/pg_dumpall.sql | docker exec -i <service>-db-1 psql -U <db_user>
```

restic recreates the full path under `--target`, so `--target /srv/data` would write to
`/srv/data/srv/data`. Files restored as `backup` are owned by `backup`. To put everything
back in place with its original owners, run restic as root, which asks for your password and
overwrites what is there: `sudo -E restic restore latest --target /`.

### Restore from the second disk

Same commands and password, different repo:

```bash
export RESTIC_REPOSITORY=/mnt/backup-sandisk/restic
```

If picklelab itself is dead, plug the USB disk into any Linux machine with restic (it's ext4,
which macOS can't read), mount it, and use the password from 1Password:

```bash
sudo mount /dev/disk/by-label/backup-sandisk /mnt
sudo restic -r /mnt/restic restore latest --target /srv/restore
```

## Data Locations (on picklelab)

```
/srv/backups/restic/         : restic repository (snapshots, encrypted)
/mnt/backup-sandisk/restic/  : second restic repository, on its own disk
/srv/backups/restic-cache/   : restic cache for both repos (owned by backup user, safe to delete)
/srv/data/<service>/dumps/   : per-service SQL dumps (rewritten each run)
```

## Security Model

- Backup runs as the `backup` system user (no login shell, `/var/backups` home)
- Member of `docker` group (effectively root-equivalent, but that's the nature of Docker access)
- `RESTIC_REPOSITORY` and `RESTIC_PASSWORD` resolve at `ExecStart` time via `op run` against
  the host's 1Password service-account token (`/etc/opt/homelab/op-token-picklehome`, 0600
  root:root) — no plaintext `.env` on disk. `deploy.sh`'s restic-init check and
  `just backup-snapshots` resolve the same way, via the root-owned `read-picklehome-var.sh`
  wrapper (same pattern as openclaw's, see `homelab/services/openclaw/README.md`)
- ACLs grant read-only access to service data without changing file ownership
- `/srv/data/openclaw/ssh` (deploy keys) and `/srv/data/openclaw/gog-keyring` (OAuth keyring) are
  never ACL-granted to `backup` -- standing plaintext read access there was explicitly rejected
  as a tradeoff. `backup.sh` excludes both from the restic run so this stays a deliberate gap,
  not a permission-denied warning on every run.
- Other deliberate excludes, for the same reason (live secrets or disposable data, so no
  permission-denied warnings): `brineworks-server/keyring`, `open-webui/openclaw-bridge` (the
  OpenClaw pipe's device identity; losing it means re-pairing with `just install-openclaw-pipe`),
  and `open-webui/.cache` plus `open-webui/cache/embedding` (re-downloaded on demand).
- Restic encrypts all snapshots at rest, so it's safe to ship the repo offsite

### Why ACLs get re-applied every run

A one-shot `setfacl` doesn't stay granted. Any `chmod()` on a file or directory
-- even one unrelated to backups, like a service locking a freshly-written
token down to `600` -- recalculates the POSIX ACL mask and silently collapses
the `backup` grant back to nothing. This isn't hypothetical: it's hit both a
regenerated file (`climate-auto-switch/ecobee-tokens.json`, rewritten on every
OAuth refresh) and a directory an app re-locks on its own lifecycle
(`openclaw/config/state`).

`reapply-acls.sh` re-grants the full list unconditionally. `backup.service`
runs it via `ExecStartPre=+...` (the `+` runs that one line as root even
though the unit itself runs as `backup`) before every nightly backup, and
`deploy.sh` runs it too so a fresh deploy doesn't have to wait for the first
scheduled run. Add a new consumer's data path to the `TREES` or `PATHS` array
in that script, not a one-off `setfacl` in `deploy.sh`.

### openclaw's SQLite state is snapshotted, not read in place

Re-applying ACLs narrows the `openclaw/config/state` race but can't close it:
openclaw re-chmods the dir whenever it likes, and a hit mid-run fails the
backup with `permission denied`. The databases there are also live WAL-mode
SQLite, so restic copying `openclaw.sqlite` on its own could capture a torn or
stale file.

So `backup.service` runs `dump-sqlite.sh` as root (`ExecStartPre=-+...`, after
`reapply-acls.sh`). It uses SQLite's online backup API (via python3, since the
`sqlite3` CLI isn't installed) to write integrity-checked snapshots of
`openclaw.sqlite` and `openclaw-quarantine.sqlite` to
`/srv/data/openclaw/dumps/`. `backup.sh` excludes `config/state` and fails the
run if the snapshot is missing or older than 30 minutes. The `-` prefix means a
failed snapshot doesn't block the rest of the backup; that check is what makes
it loud.

To restore: copy `dumps/openclaw.sqlite` back to `config/state/` with the
gateway stopped, and delete any leftover `-wal`/`-shm` files first.
