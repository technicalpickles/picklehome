#!/usr/bin/env bash
# Deploy backup service on picklelab.
# Idempotent: safe to run on first setup or any subsequent deploy.
# Run from the repo root on the target host.
set -euo pipefail

# One deploy at a time on picklelab (no-op when `just` already holds the lock).
source "$(dirname "${BASH_SOURCE[0]}")/../../scripts/deploy-lock.sh"

REPO_DIR=/opt/homelab
SERVICE_DIR="$REPO_DIR/homelab/services/backup"
BACKUP_DIR=/srv/backups/restic
CACHE_DIR=/srv/backups/restic-cache
OP_CONFIG_DIR=/srv/backups/op-config

cd "$REPO_DIR"

BACKUP_USER="backup"

echo "==> Deploying commit $(git rev-parse --short HEAD)"

echo "==> Checking the second backup disk is mounted"
"$SERVICE_DIR/second-repo.sh" check

echo "==> Writing filtered op-run template"
"$REPO_DIR/scripts/service-env" "$SERVICE_DIR/.env.vars" --template "$REPO_DIR/.env.template" > "$SERVICE_DIR/.env.op.template"

echo "==> Installing dependencies"
NEEDED=()
command -v restic  &> /dev/null || NEEDED+=(restic)
command -v setfacl &> /dev/null || NEEDED+=(acl)
if [ "${#NEEDED[@]}" -gt 0 ]; then
    sudo apt-get update
    sudo apt-get install -y "${NEEDED[@]}"
fi

echo "==> Creating backup user"
if ! id "$BACKUP_USER" &> /dev/null; then
    sudo useradd --system --shell /usr/sbin/nologin "$BACKUP_USER"
fi
# Docker group gives access to `docker exec` for pg_dump
if ! id -nG "$BACKUP_USER" | grep -qw docker; then
    sudo usermod -aG docker "$BACKUP_USER"
fi

echo "==> Creating directories"
sudo mkdir -p "$BACKUP_DIR" "$CACHE_DIR" "$OP_CONFIG_DIR"
sudo chown "$BACKUP_USER:$BACKUP_USER" "$BACKUP_DIR" "$CACHE_DIR" "$OP_CONFIG_DIR"
# op refuses to use a config dir with permissions broader than 700.
sudo chmod 700 "$OP_CONFIG_DIR"
# Pre-create dump directories so backup user can write to them. Every service
# that backup.sh's dump_postgres() handles needs one here, or its dump fails
# with "mktemp: No such file or directory" and backup.service goes red.
for svc in brineworks-server bugsink; do
    sudo mkdir -p "/srv/data/$svc/dumps"
    sudo chown "$BACKUP_USER:$BACKUP_USER" "/srv/data/$svc/dumps"
done

echo "==> Granting backup user read ACLs on service data"
sudo "$SERVICE_DIR/reapply-acls.sh"

echo "==> Initializing restic repo (if needed)"
# deploy.sh runs as the unprivileged deploy user, so it can't read
# /etc/opt/homelab/op-token-picklehome (0600 root:root) itself. Resolve
# RESTIC_REPOSITORY/RESTIC_PASSWORD via the root-owned wrapper instead, then
# hand them to restic (running as $BACKUP_USER) with `sudo -E`.
export RESTIC_REPOSITORY
export RESTIC_PASSWORD
RESTIC_REPOSITORY=$(sudo "$SERVICE_DIR/read-picklehome-var.sh" RESTIC_REPOSITORY)
RESTIC_PASSWORD=$(sudo "$SERVICE_DIR/read-picklehome-var.sh" RESTIC_PASSWORD)
if ! sudo -u "$BACKUP_USER" -E restic snapshots &> /dev/null; then
    echo "    Initializing new restic repository at $RESTIC_REPOSITORY"
    sudo -u "$BACKUP_USER" -E restic init
else
    echo "    Restic repository already initialized"
fi

echo "==> Setting up the second restic repo (if needed)"
"$SERVICE_DIR/second-repo.sh" setup

echo "==> Linking systemd units"
sudo ln -sf "$SERVICE_DIR/backup.service" /etc/systemd/system/
sudo ln -sf "$SERVICE_DIR/backup.timer" /etc/systemd/system/
sudo ln -sf "$SERVICE_DIR/backup-second-repo.service" /etc/systemd/system/

echo "==> Reloading systemd and enabling timer"
sudo systemctl daemon-reload
sudo systemctl enable backup.timer
sudo systemctl restart backup.timer

echo "==> Status"
systemctl status backup.timer --no-pager

echo ""
echo "Done! Next run:"
systemctl list-timers backup.timer --no-pager
