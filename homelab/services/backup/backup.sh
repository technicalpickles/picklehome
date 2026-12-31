#!/usr/bin/env bash
# Nightly backup: dump databases, snapshot /srv/data with restic, prune old snapshots.
set -uo pipefail

BACKUP_TAG="nightly"
DATA_DIR="${BACKUP_DATA_DIR:-/srv/data}"

# --- Database dumps ---
# Each dump lands in the service's data dir so restic picks it up automatically.
# Uses `docker exec` with a container name lookup (instead of `docker compose exec`)
# so this script doesn't need read access to the compose project .env files.

dump_postgres() {
    local service_name="$1"
    local db_user="$2"
    local dump_dir="$DATA_DIR/$service_name/dumps"

    echo "==> Dumping $service_name postgres (user: $db_user)"

    # Look up the running db container by compose project label
    local container
    container=$(docker ps --filter "label=com.docker.compose.project=$service_name" \
                          --filter "label=com.docker.compose.service=db" \
                          --format '{{.Names}}' | head -n1)

    if [ -z "$container" ]; then
        echo "ERROR: no running db container for $service_name" >&2
        return 1
    fi

    local tmp_file
    tmp_file=$(mktemp "$dump_dir/pg_dumpall.XXXXXX.sql")

    if ! docker exec "$container" pg_dumpall -U "$db_user" > "$tmp_file"; then
        echo "ERROR: pg_dumpall failed for $service_name" >&2
        rm -f "$tmp_file"
        return 1
    fi

    if [ ! -s "$tmp_file" ]; then
        echo "ERROR: dump for $service_name is empty" >&2
        rm -f "$tmp_file"
        return 1
    fi

    mv "$tmp_file" "$dump_dir/pg_dumpall.sql"
    echo "    $(wc -c < "$dump_dir/pg_dumpall.sql") bytes written"
}

# openclaw's SQLite snapshots are made by dump-sqlite.sh (ExecStartPre=+, as
# root) just before this script runs. Verify they landed and are fresh; a
# stale copy would silently back up yesterday's state.
check_sqlite_snapshot() {
    local f="$DATA_DIR/openclaw/dumps/$1"
    echo "==> Checking openclaw SQLite snapshot ($1)"
    if [ -z "$(find "$f" -mmin -30 2>/dev/null)" ]; then
        echo "ERROR: $f is missing or older than 30 minutes (did dump-sqlite.sh fail?)" >&2
        return 1
    fi
}

DUMP_FAILURES=0
dump_postgres "brineworks-server" "brineworks" || DUMP_FAILURES=$((DUMP_FAILURES + 1))
dump_postgres "bugsink" "bugsink" || DUMP_FAILURES=$((DUMP_FAILURES + 1))
check_sqlite_snapshot "openclaw.sqlite" || DUMP_FAILURES=$((DUMP_FAILURES + 1))

# --- Restic backup ---
# Exclude /srv/data/brineworks-server/db and /srv/data/bugsink/db: the raw
# Postgres data dirs. The
# pg_dumpall above is the authoritative database backup -- the raw dir is
# large, owned by the postgres container's uid (unreadable by the backup
# user), and not consistent unless postgres is stopped.
#
# Exclude /srv/data/skift/db and /srv/data/skift/state: the raw Postgres data dir (uid 999,
# unreadable, inconsistent while running) and the tailnet node's key. The nightly
# `skift admin snapshot` into /srv/data/skift/snapshots is the database backup; losing
# state/ only means re-enrolling the node with a fresh auth key.
#
# Exclude /srv/data/open-terminal: Open Terminal's scratch home directory for
# the chat AI's sandboxed shell sessions. Disposable AI-experiment data, not
# source of truth -- anything worth keeping gets moved to a real vault/repo/
# service during the session. See docs/plans/2026-07-21-open-terminal-design.md.
#
# Exclude /srv/data/brineworks-server/keyring: the server's keyring (root 700,
# live secrets), same deliberate gap as the openclaw secrets below.
#
# Exclude /srv/data/open-webui/openclaw-bridge: the OpenClaw pipe's state dir
# (device identity and token, chat history ledger). Live pairing secrets, same
# gap as above. Losing it only means re-pairing: `just install-openclaw-pipe`.
#
# Exclude /srv/data/open-webui/.cache and /srv/data/open-webui/cache/embedding:
# pip's cache and the downloaded embedding model, re-downloaded on demand.
#
# Exclude /srv/data/openclaw/config/state: openclaw re-chmods it, which wipes
# the backup user's ACL grant and failed runs with "permission denied" (the
# race reapply-acls.sh can only narrow, not close). Its live WAL-mode SQLite
# files would not copy consistently anyway. dump-sqlite.sh snapshots them to
# openclaw/dumps/ as root before each run, and that is what restic picks up.
#
# Exclude /srv/data/openclaw/ssh and /srv/data/openclaw/gog-keyring: live
# secrets (deploy keys, OAuth keyring) that reapply-acls.sh deliberately does
# NOT grant the backup user read access to -- see that script's comment.
# Without this exclude, restic would try to read them every run and always
# come back exit 3 (partial/unreadable), which is what was silently failing
# backup.service every night.
echo "==> Running restic backup"
restic backup "$DATA_DIR" --tag "$BACKUP_TAG" --verbose \
    --exclude "$DATA_DIR/brineworks-server/db" \
    --exclude "$DATA_DIR/brineworks-server/keyring" \
    --exclude "$DATA_DIR/bugsink/db" \
    --exclude "$DATA_DIR/skift/db" \
    --exclude "$DATA_DIR/skift/state" \
    --exclude "$DATA_DIR/open-webui/openclaw-bridge" \
    --exclude "$DATA_DIR/open-webui/.cache" \
    --exclude "$DATA_DIR/open-webui/cache/embedding" \
    --exclude "$DATA_DIR/open-terminal" \
    --exclude "$DATA_DIR/openclaw/config/state" \
    --exclude "$DATA_DIR/openclaw/ssh" \
    --exclude "$DATA_DIR/openclaw/gog-keyring"
RESTIC_EXIT=$?

# Restic exit codes: 0 = success, 3 = partial (some files unreadable but snapshot saved).
# Treat 3 as a warning: snapshot is still valid, we want to continue to the prune.
if [ "$RESTIC_EXIT" -ne 0 ] && [ "$RESTIC_EXIT" -ne 3 ]; then
    echo "ERROR: restic backup failed with exit $RESTIC_EXIT" >&2
    exit "$RESTIC_EXIT"
fi

# --- Retention ---
echo "==> Pruning old snapshots"
restic forget \
    --tag "$BACKUP_TAG" \
    --keep-daily 7 \
    --keep-weekly 4 \
    --keep-monthly 6 \
    --prune
FORGET_EXIT=$?

echo "==> Backup complete"
restic snapshots --tag "$BACKUP_TAG" --latest 3

# Exit non-zero if anything went sideways, so systemd marks the run as failed
# and doesn't start backup-second-repo.service.
if [ "$FORGET_EXIT" -ne 0 ]; then
    echo "ERROR: restic forget --prune failed with exit $FORGET_EXIT: snapshot saved but old ones not pruned" >&2
    exit 1
fi
if [ "$DUMP_FAILURES" -gt 0 ]; then
    echo "WARNING: $DUMP_FAILURES database dump(s) failed" >&2
    exit 1
fi
if [ "$RESTIC_EXIT" -eq 3 ]; then
    echo "WARNING: restic backup had unreadable files (exit 3): snapshot saved but incomplete" >&2
    exit 1
fi
