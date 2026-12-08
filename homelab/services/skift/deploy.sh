#!/usr/bin/env bash
# Deploy skift (service + PostgreSQL, its own tailnet node) on picklelab.
# Idempotent: safe to run on first setup or any subsequent deploy.
# Run from the repo root on the target host.
set -euo pipefail

# One deploy at a time on picklelab (no-op when `just` already holds the lock).
source "$(dirname "${BASH_SOURCE[0]}")/../../scripts/deploy-lock.sh"
source "$(dirname "${BASH_SOURCE[0]}")/../../scripts/wait-for-health.sh"

REPO_DIR=/opt/homelab
SERVICE_DIR="$REPO_DIR/homelab/services/skift"
DATA_DIR=/srv/data/skift
# The uid skift runs as in its image; compose.yaml sets `user:` to the same.
SKIFT_UID=65532

cd "$REPO_DIR"

echo "==> Deploying commit $(git rev-parse --short HEAD)"

echo "==> Writing filtered op-run template"
"$REPO_DIR/scripts/service-env" "$SERVICE_DIR/.env.vars" --template "$REPO_DIR/.env.template" > "$SERVICE_DIR/.env.op.template"

echo "==> Creating data directories"
# db/ is owned by the postgres image's own entrypoint (it chowns on first start).
sudo mkdir -p "$DATA_DIR/db" "$DATA_DIR/state" "$DATA_DIR/snapshots"
sudo chown -R "$SKIFT_UID:$SKIFT_UID" "$DATA_DIR/state" "$DATA_DIR/snapshots"

# No `tailscale serve` here, deliberately: skift joins the tailnet as its own node so it
# sees each caller's tailnet identity (README "Why not Tailscale Services").

echo "==> Linking systemd units"
sudo ln -sf "$SERVICE_DIR/skift.service" /etc/systemd/system/
sudo ln -sf "$SERVICE_DIR/skift-snapshot.service" /etc/systemd/system/
sudo ln -sf "$SERVICE_DIR/skift-snapshot.timer" /etc/systemd/system/

echo "==> Reloading systemd and restarting service"
sudo systemctl daemon-reload
sudo systemctl enable skift.service
sudo systemctl restart skift.service
sudo systemctl enable skift-snapshot.timer
sudo systemctl start skift-snapshot.timer

echo "==> Status"
systemctl status skift.service --no-pager

TAILNET=$(tailscale status --json | jq -r '.CurrentTailnet.MagicDNSSuffix')
SKIFT_URL="http://skift.${TAILNET}"

echo ""
echo "==> Checking health over the tailnet"
# The only listener is the tailnet node, so there is no loopback URL to poll. First start
# enrols the node and applies every migration; give it the full budget. /healthz needs
# picklelab to reach tag:skift on tcp:80 (README "First-time setup").
if wait_for_health "skift" "$SKIFT_URL/healthz" 120; then
    echo ""
    echo "Done! skift available at ${SKIFT_URL}"
    echo "First deploy? Bootstrap a principal next: see homelab/services/skift/README.md"
    exit 0
fi

echo ""
echo "==> Tailnet probe failed; checking the service log"
LOGS=$(docker logs --tail 200 "$(docker ps --filter label=com.docker.compose.project=skift \
        --filter label=com.docker.compose.service=skift --format '{{.Names}}' | head -n1)" 2>&1 || true)
if grep -q 'database reachable; ready' <<<"$LOGS"; then
    echo "    skift says it is ready, but picklelab could not reach ${SKIFT_URL}/healthz."
    echo "    Likely the tailnet policy: picklelab (tag:server) needs tcp:80 to tag:skift,"
    echo "    or the node is not enrolled yet. See README \"Tailnet policy\" and \"First deploy\"."
    exit 0
fi
echo "    ERROR: skift is not ready. Last log lines:"
tail -n 20 <<<"$LOGS"
echo "    Full log: docker logs <skift container>"
exit 1
