#!/usr/bin/env bash
# The second restic repo, on the old SanDisk (a USB disk of its own).
#
#   second-repo.sh check   exit 1 unless the disk is mounted
#   second-repo.sh setup   create the repo if needed (deploy.sh, as the deploy user)
#   second-repo.sh copy    copy new nightly snapshots in, then apply retention
#                          (backup-second-repo.service, as the backup user)
#
# RESTIC_REPOSITORY and RESTIC_PASSWORD describe the primary, as in backup.sh.
# The second repo uses the same password.
#
# `restic copy`, not a mirror of the repo directory: it decrypts and verifies
# every blob it reads, so a damaged primary pack fails the copy instead of
# landing here, and a snapshot deleted from the primary stays here until this
# repo's own retention drops it.
set -euo pipefail

MOUNT="${BACKUP_SECOND_MOUNT:-/mnt/backup-sandisk}"
REPO="$MOUNT/restic"
BACKUP_TAG="nightly"
BACKUP_USER="backup"

fail() {
    echo "ERROR: SECOND backup repo: $*" >&2
    exit 1
}

# The mountpoint directory exists even when the disk is gone, so without this a
# write would aim at the root volume.
require_mount() {
    mountpoint -q "$MOUNT" || fail "$MOUNT is not mounted. Nothing was written there."
}

use_second_repo() {
    export RESTIC_FROM_REPOSITORY="$RESTIC_REPOSITORY"
    export RESTIC_FROM_PASSWORD="$RESTIC_PASSWORD"
    export RESTIC_REPOSITORY="$REPO"
}

setup() {
    sudo mkdir -p "$REPO"
    sudo chown "$BACKUP_USER:$BACKUP_USER" "$REPO"
    sudo chmod 700 "$REPO"

    if sudo -u "$BACKUP_USER" -E restic cat config &> /dev/null; then
        echo "    Second restic repository already initialized"
        return
    fi
    echo "    Initializing second restic repository at $REPO"
    # Same chunker parameters as the primary, or copied data would not
    # deduplicate. `restic init` refuses to touch a repo that already exists.
    sudo -u "$BACKUP_USER" -E restic init --copy-chunker-params
}

copy() {
    # Removes only stale locks. A USB disk pulled mid-run leaves one behind, and
    # it would block every later prune.
    restic unlock || fail "cannot open $REPO. If the disk was replaced, run 'just deploy-backup'."

    echo "==> Copying snapshots from the primary to $REPO"
    restic copy --tag "$BACKUP_TAG" || fail "restic copy failed. Nothing was pruned."

    echo "==> Pruning old snapshots in $REPO"
    restic forget \
        --tag "$BACKUP_TAG" \
        --keep-daily 7 \
        --keep-weekly 4 \
        --keep-monthly 6 \
        --prune || fail "the copy is done, but restic forget --prune failed."

    restic snapshots --tag "$BACKUP_TAG" --latest 3
    echo "==> Second repo up to date"
}

case "${1:-}" in
    check) require_mount ;;
    setup) require_mount; use_second_repo; setup ;;
    copy)  require_mount; use_second_repo; copy ;;
    *)     echo "Usage: second-repo.sh check|setup|copy" >&2; exit 2 ;;
esac
