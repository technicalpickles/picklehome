set dotenv-load
set positional-arguments

# Default target host for recipes that can't take `host` as a parameter because
# they end in variadic `*ARGS` (positional binding would eat the first ob arg as
# the host). Override per-call with `just host=otherhost <recipe> ...`.
host := "picklelab"

# First-time setup: PIN flow + thermostat discovery
climate-auth:
    uv run python -m climate.sync auth

# List thermostats and climate refs on this account
climate-list:
    uv run python -m climate.sync list

# Show current thermostat state
climate-status *ARGS:
    uv run python -m climate.sync status {{ARGS}}

# Show room-sensor temperature and occupancy history
climate-history *ARGS:
    uv run python -m climate.sync history {{ARGS}}

# Replay the comfort auto-switch band (and --band LO/HI alternatives) against runtime history
climate-replay-band *ARGS:
    uv run python -m climate.sync replay-band {{ARGS}}

# Push schedule.yaml to Ecobee
climate-sync *ARGS:
    uv run python -m climate.sync sync {{ARGS}}

# Preview expanded schedule without pushing
climate-sync-dry *ARGS:
    uv run python -m climate.sync sync --dry-run {{ARGS}}

# Validate schedule.yaml matches the live schedule on Ecobee
climate-validate *ARGS:
    uv run python -m climate.sync validate {{ARGS}}

# Snapshot current comfort mode temps from Ecobee into comforts.yaml
climate-comforts-capture *ARGS:
    uv run python -m climate.sync capture-comforts {{ARGS}}

# Push comforts.yaml setpoints to Ecobee
climate-comforts-sync *ARGS:
    uv run python -m climate.sync sync-comforts {{ARGS}}

# Create a custom climate (one-time): just climate-create-climate upstairs --name "Sleep Cool" --heat 67 --cool 72
climate-create-climate *ARGS:
    uv run python -m climate.sync create-climate {{ARGS}}

# Preview comfort changes without pushing
climate-comforts-sync-dry *ARGS:
    uv run python -m climate.sync sync-comforts --dry-run {{ARGS}}

# Discover nearby Ambient Weather stations (--radius N miles)
climate-weather-discover *ARGS:
    uv run python -m climate.sync discover-stations {{ARGS}}

# Show current outdoor temp and comfort mode recommendation
climate-weather *ARGS:
    uv run python -m climate.sync weather {{ARGS}}

# List configured locations (main house, beachhouse, ...)
climate-locations *ARGS:
    uv run python -m climate.sync locations {{ARGS}}

# Show current outdoor air quality and pollen
climate-air-quality *ARGS:
    uv run python -m climate.sync air-quality {{ARGS}}

# Set HVAC mode on managed thermostats (auto | heat | cool | off | auxHeatOnly)
climate-hvac-mode MODE *ARGS:
    uv run python -m climate.sync hvac-mode {{MODE}} {{ARGS}}

# Push device settings from thermostats.yaml (hold_action, etc.)
climate-settings-sync *ARGS:
    uv run python -m climate.sync settings-sync {{ARGS}}

# Enroll the sensors from thermostats.yaml in every climate (replaces the thermostat's own sensor)
climate-sensors-sync *ARGS:
    uv run python -m climate.sync sensors-sync {{ARGS}}

# Switch schedule comfort mode: heat | cool | auto
climate-comfort-switch MODE *ARGS:
    uv run python -m climate.sync comfort-switch {{MODE}} {{ARGS}}

# Preview comfort mode switch without writing or syncing
climate-comfort-switch-dry MODE *ARGS:
    uv run python -m climate.sync comfort-switch {{MODE}} --dry-run {{ARGS}}

# BlueAir purifier management: just blueair auth | discover | status [--json]
blueair *ARGS:
    uv run python climate/blueair_cli.py {{ARGS}}

# Set a blueair property on a specific device (handles quoting): just blueair-set "Bedroom Purifier" brightness 25
blueair-set DEVICE PROPERTY VALUE:
    uv run python climate/blueair_cli.py set {{PROPERTY}} {{VALUE}} --device "{{DEVICE}}"

# Hisense ductless HVAC (ConnectLife): just hisense status [name] [--json] | set <name> [--power/--mode/--temp/--fan]
hisense *ARGS:
    uv run python climate/hisense_cli.py {{ARGS}}

# ISP and CDN status: Cloudflare + Radar BGP/traffic + RIPE BGP state + AT&T outage by ZIP
network-status zip="":
    uv run network/isp_status.py {{ if zip != "" { "--zip " + zip } else { "" } }}

# Full point-in-time network snapshot: BGW fiber + broadband, USG WAN, DNS, traceroute
network-snapshot *ARGS:
    uv run network/snapshot.py {{ARGS}}

# DNS resolution comparison across Cloudflare, Google, BGW, and USG resolvers
network-resolve *ARGS:
    uv run network/resolve.py {{ARGS}}

# Profile a URL with a headless browser: per-hostname latency and errors
network-profile *ARGS:
    uv run network/profile.py {{ARGS}}

# AT&T BGW gateway diagnostics: just bgw fiber | broadband | trace <ip> | ping <ip> | nslookup <host>
bgw *ARGS:
    uv run network/bgw.py {{ARGS}}

# UniFi network management: just unifi clients | wifi aps | usg stats | ...
unifi *ARGS:
    uv run network/unifi_cli.py {{ARGS}}

# Lutron Caseta lighting: just lutron devices | status | on <device> | off <device> | set <device> <value>
lutron *ARGS:
    uv run lighting/lutron_cli.py {{ARGS}}

# Philips Hue lighting: just hue lights | sensors | buttons | scenes | groups | on <light> | off <light> | set <light> <bri> | scene <scene> | status | pair [<host>]
hue *ARGS:
    uv run lighting/hue_cli.py {{ARGS}}

# Client WiFi and connectivity diagnostic (run on any Mac in the house)
wifi-diag *ARGS:
    uv run network/wifi-diag.py {{ARGS}}

# Install dependencies (run once after clone)
install:
    uv sync

# Generate .env from 1Password (local Mac dev only; run after clone or when secrets change).
# Deploy recipes don't use this—they resolve secrets host-side via op run.
dotenv *ARGS:
    scripts/dotenv {{ARGS}}

# Shared implementation for every deploy-<service> recipe: pre-flight checks,
# push if needed, then one ssh call that pulls and runs that service's deploy.sh
# on the host. No local .env involved -- deploy.sh resolves its own secrets via
# op run against the host's 1Password service-account token.
_deploy-remote service host="picklelab":
    #!/usr/bin/env bash
    set -euo pipefail
    # Guards and push live in scripts/deploy-preflight. Assign first, then eval:
    # `eval "$(...)"` would swallow a refusal (eval of nothing exits 0).
    PREFLIGHT=$(scripts/deploy-preflight {{host}})
    eval "$PREFLIGHT"
    source scripts/deploy-lock.sh
    deploy_lock_acquire {{host}} "deploy-{{service}}"
    echo "Deploying commit $(git rev-parse --short HEAD) to {{host}}"
    ssh {{host}} "cd /opt/homelab && $DEPLOY_UPDATE && HOMELAB_DEPLOY_LOCK_HELD=1 HOMELAB_DEPLOY_EVEN_IF_BUSY=${HOMELAB_DEPLOY_EVEN_IF_BUSY:-} homelab/services/{{service}}/deploy.sh"

# Deploy climate-auto-switch to picklelab (idempotent: first setup or update)
deploy-climate host="picklelab":
    just _deploy-remote climate-auto-switch {{host}}

# Seed ecobee token file to picklelab (one-time, from Mac)
seed-climate-tokens host="picklelab":
    ssh {{host}} "sudo mkdir -p /srv/data/climate-auto-switch"
    scp ~/.local/state/picklehome/ecobee-tokens.json {{host}}:/tmp/ecobee-tokens.json
    ssh {{host}} "sudo mv /tmp/ecobee-tokens.json /srv/data/climate-auto-switch/ && sudo chmod 600 /srv/data/climate-auto-switch/ecobee-tokens.json"

# Show last climate auto-switch state (from picklelab)
climate-check host="picklelab":
    ssh {{host}} "cat /srv/data/climate-auto-switch/last-state.json | python3 -m json.tool"

# Show recent climate auto-switch run log (from picklelab)
climate-log host="picklelab" lines="10":
    ssh {{host}} "tail -n {{lines}} /srv/data/climate-auto-switch/run-log.jsonl | python3 -m json.tool --json-lines"

# Deploy TaskChampion sync server to picklelab (idempotent: first setup or update)
deploy-taskchampion host="picklelab":
    just _deploy-remote taskchampion-sync {{host}}

# Deploy skift (service + PostgreSQL, its own tailnet node) to picklelab (idempotent)
deploy-skift host="picklelab":
    just _deploy-remote skift {{host}}

# Rotate skift's Postgres password after changing it in 1Password (docs/runbooks/rotate-skift.md)
rotate-skift-db-password host="picklelab":
    #!/usr/bin/env bash
    set -euo pipefail
    source scripts/deploy-lock.sh
    deploy_lock_acquire {{host}} "rotate-skift-db-password"
    homelab/services/skift/rotate-postgres-password.sh {{host}}


# Status check for TaskChampion sync (systemd + loopback HTTP + tailscale routing)
taskchampion-status host="picklelab":
    #!/usr/bin/env bash
    set -uo pipefail
    echo "==> systemd unit on {{host}}"
    ssh {{host}} "sudo systemctl status taskchampion-sync.service --no-pager" || true
    echo ""
    echo "==> loopback HTTP on {{host}}"
    ssh {{host}} "curl -fsS http://127.0.0.1:9080/ -w '\nHTTP %{http_code}  %{time_total}s\n'" || echo "loopback FAILED"
    echo ""
    echo "==> tailscale routing (from this machine)"
    if [ -z "${TASKCHAMPION_SYNC_SERVER_URL:-}" ]; then
        echo "TASKCHAMPION_SYNC_SERVER_URL not set in shell env (fnox not loaded?)"
    else
        curl -fsS "$TASKCHAMPION_SYNC_SERVER_URL" -w "\nHTTP %{http_code}  %{time_total}s\n" || echo "tailscale routing FAILED"
    fi

# Tail TaskChampion container logs from picklelab
# compose.yaml's environment: entries use ${VAR:?required}, so compose refuses
# to even parse the file unless every var is set in the process environment --
# regardless of whether `logs` actually consumes them. `--env-file .env` used
# to satisfy this from a scp'd .env file; that file no longer exists (secrets
# now flow through op run at container-start time only), so placeholder
# values are derived from .env.vars instead, same pattern as open-webui-logs.
# .env.build still supplies the real TASKCHAMPION_SYNC_PORT (not a secret).
taskchampion-logs host="picklelab" lines="50":
    ssh {{host}} "cd /opt/homelab/homelab/services/taskchampion-sync && env \$(sed -e '/^#/d' -e '/^[[:space:]]*\$/d' -e 's/\$/=build-placeholder/' .env.vars) docker compose --env-file .env.build -f compose.yaml -f compose.picklelab.yaml logs --tail={{lines}}"

# Follow TaskChampion container logs live from picklelab
taskchampion-logs-follow host="picklelab":
    ssh -t {{host}} "cd /opt/homelab/homelab/services/taskchampion-sync && env \$(sed -e '/^#/d' -e '/^[[:space:]]*\$/d' -e 's/\$/=build-placeholder/' .env.vars) docker compose --env-file .env.build -f compose.yaml -f compose.picklelab.yaml logs -f"

# Deploy Brineworks PRM server to picklelab (idempotent), then warn on stale skill copies
deploy-brineworks-server host="picklelab":
    just _deploy-remote brineworks-server {{host}}
    scripts/brineworks-skills-check

# Warn if openclaw-workspace skill copies are stale vs brineworks (read-only, never fails)
brineworks-skills-check:
    scripts/brineworks-skills-check

# Verify brineworks-server on picklelab: health, alembic at head, no Gmail errors in logs (read-only)
brineworks-server-verify host="picklelab" since="30m":
    ssh {{host}} 'bash -s -- {{since}}' < homelab/services/brineworks-server/verify.sh

# Check whether Brent was active recently; exits 75 if so (read-only, same check the openclaw and brineworks-server deploys run)
openclaw-quiet host="picklelab" minutes="5":
    ssh {{host}} 'bash -s -- {{minutes}}' < homelab/scripts/openclaw-quiet.sh

# Seed (or re-seed) brineworks-server's Gmail token keyring on picklelab (one browser consent click)
seed-brineworks-gmail host="picklelab":
    scripts/seed-brineworks-gmail {{host}}

# Tail Brineworks server container logs from picklelab. By container name, not compose:
# compose needs the root-only op token to interpolate its env (same reason as verify.sh)
brineworks-server-logs host="picklelab" lines="50":
    ssh {{host}} docker logs --tail={{lines}} brineworks-server-server-1

# Follow Brineworks server container logs live from picklelab
brineworks-server-logs-follow host="picklelab":
    ssh -t {{host}} docker logs -f brineworks-server-server-1


# Deploy the Bugsink error tracker to picklelab (idempotent: first setup or update)
deploy-bugsink host="picklelab":
    just _deploy-remote bugsink {{host}}

# Verify Bugsink: health, pinned version, Postgres, vacuum timer on the host, then the login page over the tailnet from here (read-only)
bugsink-verify host="picklelab":
    #!/usr/bin/env bash
    set -uo pipefail
    ssh {{host}} 'bash -s' < homelab/services/bugsink/verify.sh
    rc=$?
    echo "==> Login page over the tailnet (from $(hostname -s))"
    # deploy.sh writes the served URL into .env.build, so this never guesses the tailnet name.
    url=$(ssh {{host}} "sed -n 's/^BUGSINK_BASE_URL=//p' /opt/homelab/homelab/services/bugsink/.env.build" </dev/null)
    if [ -z "$url" ]; then
        echo "    FAIL: no BUGSINK_BASE_URL in .env.build on {{host}} (deployed yet?)"
        exit 1
    fi
    if curl -fsS --max-time 15 -o /dev/null "$url/accounts/login/"; then
        echo "    PASS: $url/accounts/login/ loads"
    else
        echo "    FAIL: $url/accounts/login/ did not load (Tailscale Service approved?)"
        rc=1
    fi
    if [ "$rc" -eq 0 ]; then echo "PASS"; else echo "FAIL"; fi
    exit "$rc"

# Tail Bugsink container logs from picklelab (by container name: compose would need the 1Password token)
bugsink-logs host="picklelab" lines="50":
    ssh {{host}} "docker logs --tail={{lines}} bugsink-web-1"

# Deploy Woodpecker CI to picklelab (idempotent: first setup or update)
deploy-woodpecker host="picklelab":
    just _deploy-remote woodpecker {{host}}

# Tail Woodpecker container logs from picklelab
# compose.yaml's environment: entries use ${VAR:?required} (WOODPECKER_GITHUB_CLIENT,
# WOODPECKER_GITHUB_SECRET, WOODPECKER_AGENT_SECRET, WOODPECKER_TS_AUTHKEY),
# evaluated at parse time for every subcommand including `logs`/`ps` --
# placeholder values derived from .env.vars satisfy that, same pattern as
# open-webui-logs.
woodpecker-logs host="picklelab":
    ssh {{host}} "cd /opt/homelab/homelab/services/woodpecker && env \$(sed -e '/^#/d' -e '/^[[:space:]]*\$/d' -e 's/\$/=build-placeholder/' .env.vars) docker compose -f compose.yaml -f compose.picklelab.yaml logs -f --tail=100"

# Woodpecker systemd + container status from picklelab
woodpecker-status host="picklelab":
    ssh {{host}} "systemctl status woodpecker.service --no-pager; echo; cd /opt/homelab/homelab/services/woodpecker && env \$(sed -e '/^#/d' -e '/^[[:space:]]*\$/d' -e 's/\$/=build-placeholder/' .env.vars) docker compose -f compose.yaml -f compose.picklelab.yaml ps"

# Agent-switch timer + last run logs from picklelab (see woodpecker/README.md "Agent switch")
woodpecker-switch-logs host="picklelab" lines="50":
    ssh {{host}} "systemctl list-timers woodpecker-agent-switch.timer --no-pager; echo; sudo journalctl -u woodpecker-agent-switch.service -n {{lines}} --no-pager"

# Rollback: stop the switch timer, then restore picklelab schedulable + laptop filter default
woodpecker-switch-reset host="picklelab":
    ssh {{host}} "sudo systemctl stop woodpecker-agent-switch.timer && sudo systemctl stop woodpecker-agent-switch.service && sudo systemctl start woodpecker-agent-switch-reset.service; sudo journalctl -u woodpecker-agent-switch-reset.service -n 20 --no-pager"

# Tailscale VPN overlay: just tailscale [status]
tailscale *ARGS:
    tailscale {{ if ARGS == "" { "status" } else { ARGS } }}

# Show MagicDNS hostname for the current node
tailscale-dns:
    tailscale status --self --json | jq -r '.Self.DNSName | rtrimstr(".")'

# Audit tailnet devices for key-expiry hygiene (read-only, uses Tailscale API)
tailscale-audit *ARGS:
    uv run --with requests --with python-dotenv network/tailscale_audit.py {{ARGS}}

# Copy the live tailnet policy into network/tailscale-policy.hujson (read-only, uses Tailscale API)
tailscale-policy-fetch:
    uv run --with requests --with python-dotenv network/tailscale_policy.py fetch

# Validate policy files and run their tests against Tailscale (default: the policy; applies nothing)
tailscale-policy-validate *FILES:
    uv run --with requests --with python-dotenv network/tailscale_policy.py validate {{FILES}}

# Print a policy file with the owner's login filled in, ready for the admin console (pipe to pbcopy)
tailscale-policy-render FILE="network/tailscale-policy.hujson":
    @uv run --with requests --with python-dotenv network/tailscale_policy.py render {{FILE}}

# Aladdin garage door: just garage auth | status | open | close
garage *ARGS:
    uv run python garage/garage_cli.py {{ARGS}}

# Yale Access locks: just locks auth | status
locks *ARGS:
    uv run python locks/locks_cli.py {{ARGS}}

# Nest/Google SDM devices: just nest auth | status
nest *ARGS:
    uv run python nest/nest_cli.py {{ARGS}}

# Sonos speakers: just sonos status | roster | list
sonos *ARGS:
    uv run python sonos/sonos_cli.py {{ARGS}}

# LG appliances: just lg status | laundry | fridge | devices [--raw]
# Shebang + "$@" (not {{ARGS}}) preserves quoting for multi-word args
lg *ARGS:
    #!/usr/bin/env bash
    set -euo pipefail
    uv run python lg/lg_cli.py "$@"

# Moen Flo water shutoff (read-only): just water status, just water device --raw
water *ARGS:
    #!/usr/bin/env bash
    set -euo pipefail
    uv run python water/water_cli.py "$@"

# Type secrets from a phone over the tailnet: just secret-entry [--sink av] FLO_USERNAME FLO_PASSWORD
# Escape hatch for when 1Password/op is unreachable. Tailnet-only, never funnel.
secret-entry *ARGS:
    #!/usr/bin/env bash
    set -euo pipefail
    uv run python scripts/secret_entry.py "$@"

# Deploy backup service to picklelab (idempotent: first setup or update)
deploy-backup host="picklelab":
    just _deploy-remote backup {{host}}

# Deploy Telegram alert plumbing to picklelab (run before deploy-disk-monitor)
deploy-notify host="picklelab":
    just _deploy-remote notify {{host}}

# Deploy disk monitor timer to picklelab (needs deploy-notify first)
deploy-disk-monitor host="picklelab":
    just _deploy-remote disk_monitor {{host}}

# Run the disk monitor now on picklelab (triggers the systemd service, then shows its log)
disk-monitor-run-now host="picklelab":
    ssh {{host}} "sudo systemctl start disk-monitor.service; journalctl -u disk-monitor.service -n 60 --no-pager"

# Deploy the host-state collector timer to picklelab (writes /var/lib/host-state/picklelab.json every 5 min)
deploy-host-state host="picklelab":
    just _deploy-remote host-state {{host}}

# Run the host-state collector now on picklelab (triggers the systemd service, then shows its log)
host-state-run-now host="picklelab":
    ssh {{host}} "sudo systemctl start host-state.service; journalctl -u host-state.service -n 60 --no-pager"

# Run backup now on picklelab (manual trigger)
backup-now host="picklelab":
    ssh {{host}} "sudo systemctl start backup.service"

# Copy to the second repo now, without a new primary backup (e.g. after re-plugging the disk)
backup-second-now host="picklelab":
    ssh {{host}} "sudo systemctl start backup-second-repo.service"

# Show recent restic snapshots from picklelab
# Same secret-resolution path as deploy.sh's restic-init check: no plaintext
# .env exists on picklelab anymore, so this reads RESTIC_REPOSITORY/
# RESTIC_PASSWORD via the root-owned read-picklehome-var.sh wrapper.
backup-snapshots host="picklelab":
    ssh {{host}} "export RESTIC_REPOSITORY=\$(sudo /opt/homelab/homelab/services/backup/read-picklehome-var.sh RESTIC_REPOSITORY) RESTIC_PASSWORD=\$(sudo /opt/homelab/homelab/services/backup/read-picklehome-var.sh RESTIC_PASSWORD) RESTIC_CACHE_DIR=/srv/backups/restic-cache && sudo -u backup -E restic snapshots --tag nightly"

# Same for the second repo on the backup SanDisk
backup-second-snapshots host="picklelab":
    ssh {{host}} "export RESTIC_REPOSITORY=/mnt/backup-sandisk/restic RESTIC_PASSWORD=\$(sudo /opt/homelab/homelab/services/backup/read-picklehome-var.sh RESTIC_PASSWORD) RESTIC_CACHE_DIR=/srv/backups/restic-cache && sudo -u backup -E restic snapshots --tag nightly"

# Show backup timer status on picklelab
backup-status host="picklelab":
    ssh {{host}} "systemctl status backup.timer --no-pager && echo '' && systemctl list-timers backup.timer --no-pager"

# Show backup logs for both repos (last run output)
backup-logs host="picklelab" lines="50":
    ssh {{host}} "journalctl -u backup.service -u backup-second-repo.service --no-pager -n {{lines}}"

# Deploy disk-hygiene (docker-prune timer + disk-report utility) to picklelab
deploy-disk-hygiene host="picklelab":
    #!/usr/bin/env bash
    set -euo pipefail
    if [ -n "$(git status --porcelain)" ]; then
        echo "ERROR: uncommitted changes. Commit or stash first."
        exit 1
    fi
    BRANCH=$(git branch --show-current)
    if [ "$BRANCH" != "main" ]; then
        echo "ERROR: not on main (on $BRANCH). Switch to main first."
        exit 1
    fi
    LOCAL=$(git rev-parse HEAD)
    REMOTE=$(git rev-parse origin/main)
    if [ "$LOCAL" != "$REMOTE" ]; then
        echo "Pushing to origin/main..."
        git push
    fi
    source scripts/deploy-lock.sh
    deploy_lock_acquire {{host}} "deploy-disk-hygiene"
    echo "Deploying commit $(git rev-parse --short HEAD) to {{host}}"
    # -t: deploy.sh installs a root-owned disk-report and a sudoers drop-in, which are not
    # in the passwordless sudoers allowlist, so sudo needs a pty to prompt on.
    ssh -t {{host}} "cd /opt/homelab && git pull && HOMELAB_DEPLOY_LOCK_HELD=1 homelab/services/disk-hygiene/deploy.sh"

# Run docker prune now (triggers the systemd service, then shows its log)
docker-prune-now host="picklelab":
    ssh {{host}} "sudo systemctl start docker-prune.service && journalctl -u docker-prune.service -n 60 --no-pager"

# Show docker-prune timer + last-run status
docker-prune-status host="picklelab":
    ssh {{host}} "systemctl status docker-prune.timer --no-pager; echo; systemctl list-timers docker-prune.timer --no-pager"

# Tail docker-prune logs from picklelab
docker-prune-logs host="picklelab" lines="60":
    ssh {{host}} "journalctl -u docker-prune.service -n {{lines}} --no-pager"

# Run the read-only disk-report diagnostic on picklelab (passwordless sudo)
disk-report host="picklelab":
    ssh {{host}} "sudo disk-report"

# Deploy Obsidian Sync to picklelab (idempotent: first setup or update)
deploy-obsidian-sync host="picklelab":
    #!/usr/bin/env bash
    set -euo pipefail
    if [ -n "$(git status --porcelain)" ]; then
        echo "ERROR: uncommitted changes. Commit or stash first."
        exit 1
    fi
    BRANCH=$(git branch --show-current)
    if [ "$BRANCH" != "main" ]; then
        echo "ERROR: not on main (on $BRANCH). Switch to main first."
        exit 1
    fi
    LOCAL=$(git rev-parse HEAD)
    REMOTE=$(git rev-parse origin/main)
    if [ "$LOCAL" != "$REMOTE" ]; then
        echo "Pushing to origin/main..."
        git push
    fi
    source scripts/deploy-lock.sh
    deploy_lock_acquire {{host}} "deploy-obsidian-sync"
    echo "Deploying commit $(git rev-parse --short HEAD) to {{host}}"
    ssh {{host}} "cd /opt/homelab && git pull && HOMELAB_DEPLOY_LOCK_HELD=1 homelab/services/obsidian-sync/deploy.sh"

# Run ob CLI against a specific vault's container (e.g. "rpg sync-status")
obsidian-sync-exec vault *ARGS:
    ssh -t {{host}} "docker exec -it obsidian-sync-{{vault}}-1 ob {{ARGS}}"

# Tail Obsidian Sync container logs from picklelab
obsidian-sync-logs host="picklelab" lines="50":
    ssh {{host}} "cd /opt/homelab/homelab/services/obsidian-sync && docker compose --env-file .env.image -f compose.yaml -f compose.picklelab.yaml logs --tail={{lines}}"

# Follow Obsidian Sync container logs live from picklelab
obsidian-sync-logs-follow host="picklelab":
    ssh -t {{host}} "cd /opt/homelab/homelab/services/obsidian-sync && docker compose --env-file .env.image -f compose.yaml -f compose.picklelab.yaml logs -f"

# Show Obsidian Sync service status on picklelab
obsidian-sync-status host="picklelab":
    ssh {{host}} "systemctl status obsidian-sync.service --no-pager"

# Deploy OpenClaw to picklelab (idempotent: first setup or update)
deploy-openclaw host="picklelab":
    #!/usr/bin/env bash
    set -euo pipefail
    # The pickleclaw checkout behind the include symlinks must be clean and at origin/main.
    # First, so a refusal happens before preflight pushes or anything is copied.
    scripts/pickleclaw-guard
    # Guards and push live in scripts/deploy-preflight. Assign first, then eval:
    # `eval "$(...)"` would swallow a refusal (eval of nothing exits 0).
    PREFLIGHT=$(scripts/deploy-preflight {{host}})
    eval "$PREFLIGHT"
    if [ ! -e homelab/services/openclaw/openclaw.tools.json5 ] || [ ! -e homelab/services/openclaw/openclaw.mcp.json5 ] || [ ! -e homelab/services/openclaw/openclaw.image.env ]; then
        echo "ERROR: openclaw.tools.json5 / openclaw.mcp.json5 / openclaw.image.env missing."
        echo "       Symlink them from the private pickleclaw repo first -- see"
        echo "       homelab/services/openclaw/README.md."
        exit 1
    fi
    source scripts/deploy-lock.sh
    deploy_lock_acquire {{host}} "deploy-openclaw"
    echo "Deploying commit $(git rev-parse --short HEAD) to {{host}}"
    echo "==> Pulling on {{host}}"
    ssh {{host}} "cd /opt/homelab && $DEPLOY_UPDATE"
    echo "==> Copying include files (private pickleclaw repo, gitignored here) to {{host}}"
    scp homelab/services/openclaw/openclaw.tools.json5 {{host}}:/opt/homelab/homelab/services/openclaw/openclaw.tools.json5
    scp homelab/services/openclaw/openclaw.mcp.json5 {{host}}:/opt/homelab/homelab/services/openclaw/openclaw.mcp.json5
    scp homelab/services/openclaw/openclaw.image.env {{host}}:/opt/homelab/homelab/services/openclaw/openclaw.image.env
    # scp lands these world-readable (644); they can contain tokens (mcp.json5 esp.),
    # and `openclaw security audit` flags exactly this -- tighten before deploy.sh
    # bind-mounts them into the container (bind mounts carry host perms through).
    # openclaw.image.env isn't a secret but gets the same treatment for consistency.
    ssh {{host}} "chmod 600 /opt/homelab/homelab/services/openclaw/openclaw.tools.json5 /opt/homelab/homelab/services/openclaw/openclaw.mcp.json5 /opt/homelab/homelab/services/openclaw/openclaw.image.env"
    echo "==> Copying brineworks-approval plugin (private pickleclaw repo, gitignored here) to {{host}}"
    if [ ! -e homelab/services/openclaw/plugins/brineworks-approval ]; then
        echo "ERROR: plugins/brineworks-approval missing. Symlink it from pickleclaw -- see"
        echo "       homelab/services/openclaw/README.md."
        exit 1
    fi
    PLUGIN_DIR=/opt/homelab/homelab/services/openclaw/plugins
    ssh {{host}} "mkdir -p $PLUGIN_DIR && rm -rf $PLUGIN_DIR/brineworks-approval"
    # scp -r follows the symlink and copies its contents. OpenClaw refuses a plugin path
    # that is group/world-writable or not owned by the gateway uid (1000, same as the
    # deploy user), so strip write bits from group/other after the copy.
    scp -r homelab/services/openclaw/plugins/brineworks-approval {{host}}:$PLUGIN_DIR/brineworks-approval
    ssh {{host}} "chmod -R go-w $PLUGIN_DIR/brineworks-approval"
    echo "==> Copying workspace-git-sync.sh (private pickleclaw repo, gitignored here) to {{host}}"
    scp homelab/services/openclaw/workspace-git-sync.sh {{host}}:/opt/homelab/homelab/services/openclaw/workspace-git-sync.sh
    # Stamp each `==>` step header with elapsed seconds so a slow deploy shows where the
    # time went. Done here, not in deploy.sh, so no output is lost to a buffered process
    # substitution when ssh exits; pipefail keeps ssh's exit status.
    ssh {{host}} "cd /opt/homelab && HOMELAB_DEPLOY_LOCK_HELD=1 HOMELAB_DEPLOY_EVEN_IF_BUSY=${HOMELAB_DEPLOY_EVEN_IF_BUSY:-} homelab/services/openclaw/deploy.sh" 2>&1 \
        | while IFS= read -r line; do
            case "$line" in
                "==> "*) printf '%s [+%ss]\n' "$line" "$SECONDS" ;;
                *) printf '%s\n' "$line" ;;
            esac
        done

# Status doubles as a self-test: systemd, loopback health, tailscale routing, security audit
openclaw-status host="picklelab":
    #!/usr/bin/env bash
    set -uo pipefail
    echo "==> systemd unit on {{host}}"
    # No sudo -- systemctl status is read-only and doesn't need root, and isn't
    # in the passwordless sudoers allowlist anyway (unlike enable/restart/start).
    ssh {{host}} "systemctl status openclaw.service --no-pager" || true
    echo ""
    echo "==> loopback health on {{host}}"
    ssh {{host}} "curl -fsS http://127.0.0.1:18789/healthz -o /dev/null -w 'healthz HTTP %{http_code}\n'" || echo "loopback FAILED"
    ssh {{host}} "curl -fsS http://127.0.0.1:18789/readyz  -o /dev/null -w 'readyz  HTTP %{http_code}\n'" || true
    echo ""
    echo "==> tailscale routing (from this machine)"
    if [ -z "${OPENCLAW_HOST:-}" ]; then
        echo "OPENCLAW_HOST not set in shell env"
    else
        curl -fsS "https://${OPENCLAW_HOST}/healthz" -o /dev/null -w "HTTP %{http_code}\n" || echo "tailscale routing FAILED"
    fi
    echo ""
    echo "==> openclaw security audit"
    # Container name is the compose project-service pattern (openclaw-openclaw-1),
    # not the bare service name -- compose derives the project name from the
    # directory (homelab/services/openclaw), which collides with the service name.
    ssh {{host}} "docker exec openclaw-openclaw-1 openclaw security audit" || true

# Tail OpenClaw container logs from picklelab
openclaw-logs host="picklelab" lines="50":
    ssh {{host}} "sudo journalctl -u openclaw.service --no-pager -n {{lines}}"

# Follow OpenClaw container logs live from picklelab
openclaw-logs-follow host="picklelab":
    ssh -t {{host}} "sudo journalctl -u openclaw.service -f"

# Deploy Open WebUI to picklelab (idempotent: first setup or update)
deploy-open-webui host="picklelab":
    just _deploy-remote open-webui {{host}}

# Status check for Open WebUI (systemd + loopback HTTP + tailscale routing)
open-webui-status host="picklelab":
    #!/usr/bin/env bash
    set -uo pipefail
    echo "==> systemd unit on {{host}}"
    ssh {{host}} "sudo systemctl status open-webui.service --no-pager" || true
    echo ""
    echo "==> loopback HTTP on {{host}}"
    ssh {{host}} "curl -fsS http://127.0.0.1:8090/health -w '\nHTTP %{http_code}  %{time_total}s\n'" || echo "loopback FAILED"
    echo ""
    echo "==> tailscale routing (from this machine)"
    if [ -z "${OPEN_WEBUI_HOST:-}" ]; then
        echo "OPEN_WEBUI_HOST not set (run 'just dotenv' first)"
    else
        curl -fsS "https://$OPEN_WEBUI_HOST/health" -w "\nHTTP %{http_code}  %{time_total}s\n" || echo "tailscale routing FAILED"
    fi
    echo ""
    echo "==> Open Terminal (internal container, no host port)"
    # compose.yaml's environment: entries use ${VAR:?required}, so compose
    # refuses to even parse the file unless every var is set in the process
    # environment -- regardless of whether `exec` actually consumes them. This
    # execs into the already-running open-terminal container (started by the
    # real op-run-dual-wrapped systemd unit), so placeholder values just
    # satisfy compose's interpolation check here, same rule as deploy.sh's own
    # Open Terminal health check. Placeholder names are derived from
    # .env.vars (via `env \$(...)`, escaped so the substitution runs on the
    # remote host, not locally) so adding/removing a var propagates
    # automatically.
    ssh {{host}} "cd /opt/homelab/homelab/services/open-webui && env \$(sed -e '/^#/d' -e '/^[[:space:]]*\$/d' -e 's/\$/=build-placeholder/' .env.vars) docker compose --env-file .env.image -f compose.yaml -f compose.picklelab.yaml exec -T open-terminal curl -fsS http://localhost:8000/health -w '\nHTTP %{http_code}  %{time_total}s\n'" || echo "Open Terminal health check FAILED"

# Tail Open WebUI container logs
open-webui-logs host="picklelab" lines="50":
    # See open-webui-status's Open Terminal check for why `logs` needs
    # placeholder env vars too: compose.yaml's ${VAR:?required} guards are
    # evaluated at parse time for every subcommand, not just `up`.
    ssh {{host}} "cd /opt/homelab/homelab/services/open-webui && env \$(sed -e '/^#/d' -e '/^[[:space:]]*\$/d' -e 's/\$/=build-placeholder/' .env.vars) docker compose --env-file .env.image -f compose.yaml -f compose.picklelab.yaml logs --tail={{lines}}"

# Install or update the OpenClaw pipe in Open WebUI (runs on the Mac; needs `just dotenv`)
install-openclaw-pipe host="picklelab":
    homelab/services/open-webui/install-openclaw-pipe.sh {{host}}

# Follow Open WebUI container logs
open-webui-logs-follow host="picklelab":
    ssh -t {{host}} "cd /opt/homelab/homelab/services/open-webui && env \$(sed -e '/^#/d' -e '/^[[:space:]]*\$/d' -e 's/\$/=build-placeholder/' .env.vars) docker compose --env-file .env.image -f compose.yaml -f compose.picklelab.yaml logs -f"

# Inspect Open WebUI's persistent config (web search, RAG, etc.) and per-model
# capability overrides. No sqlite3 CLI in the image, so this pipes the local
# inspect_config.py script over SSH into the running container via stdin --
# works even if the host checkout hasn't been git-pulled yet. Optional prefix
# arg filters config keys (default: web.search./web.loader./models.default_metadata).
open-webui-inspect-config host="picklelab" prefix="":
    ssh {{host}} "docker exec -i open-webui-open-webui-1 python3 - {{prefix}}" < homelab/services/open-webui/inspect_config.py

# Deploy the nikke roster dashboard to picklelab (idempotent: first setup or update)
deploy-nikke host="picklelab":
    just _deploy-remote nikke {{host}}

# Tail nikke container logs from picklelab
nikke-logs host="picklelab" lines="50":
    ssh {{host}} "cd /opt/homelab/homelab/services/nikke && docker compose --project-directory /opt/homelab/homelab/services/nikke --env-file .env.build --env-file .env.image -f /opt/nikke-roster-scanner/compose.yaml -f compose.picklelab.yaml logs --tail={{lines}}"

# Follow nikke container logs live from picklelab
nikke-logs-follow host="picklelab":
    ssh -t {{host}} "cd /opt/homelab/homelab/services/nikke && docker compose --project-directory /opt/homelab/homelab/services/nikke --env-file .env.build --env-file .env.image -f /opt/nikke-roster-scanner/compose.yaml -f compose.picklelab.yaml logs -f"

# Run a blablalink sync right now instead of waiting for the timer
nikke-sync-now host="picklelab":
    ssh -t {{host}} "sudo systemctl start nikke-sync.service && journalctl -u nikke-sync.service -n 40 --no-pager"

# Refresh the blablalink session on the Mac (needs a browser) and upload it to picklelab.
# Run this when the dashboard's staleness banner reports auth_expired.
nikke-login host="picklelab" repo="~/github.com/technicalpickles/nikke-roster-scanner":
    #!/usr/bin/env bash
    set -euo pipefail
    REPO=$(eval echo {{repo}})
    SESSION="$REPO/.blablalink-session.json"
    echo "==> Opening a browser to log in to blablalink"
    echo "    Log in when the window appears; the session is cached on success."
    trap 'rm -f /tmp/nikke-login-throwaway.db' EXIT
    ( cd "$REPO" && uv run nikke-scan blablalink sync \
        --no-headless \
        --session-path "$SESSION" \
        --db /tmp/nikke-login-throwaway.db )
    if [ ! -f "$SESSION" ]; then
        echo "ERROR: no session file at $SESSION -- login did not complete."
        exit 1
    fi
    echo "==> Uploading the session to {{host}}"
    scp -p "$SESSION" {{host}}:/tmp/.blablalink-session.json
    ssh {{host}} "sudo install -o 1000 -g 1000 -m 600 /tmp/.blablalink-session.json /srv/data/nikke/.blablalink-session.json; rm -f /tmp/.blablalink-session.json"
    echo "==> Verifying with a real sync"
    just nikke-sync-now {{host}}

# Disk monitor: manual check (dry-run, outputs to stdout)
disk-monitor-check:
    python3 homelab/services/disk_monitor/disk_monitor.py

# Disk monitor: show recent history and current trend
disk-monitor-status:
    @echo "=== Recent disk usage history ==="
    @tail -20 ~/.local/state/picklehome/disk-monitor.csv 2>/dev/null || echo "No history yet"

# Build the stopped OrbStack machine picklelab-golden that dev hosts are cloned from (idempotent; needs orb and the pickleclaw image symlink)
devhost-golden:
    homelab/devhost/golden.sh

# Clone picklelab-golden into a throwaway dev host <name>: isolated OrbStack machine, own Tailscale node, dev identity and tokens (av inject supplies DEVHOST_OP_TOKEN and DEVHOST_TS_AUTH_KEY)
devhost-new name:
    av inject +DEVHOST_OP_TOKEN +DEVHOST_TS_AUTH_KEY -- homelab/devhost/new.sh {{name}}

# Delete dev host <name> made by devhost-new: the machine, its identity file and its ssh block
devhost-rm name:
    homelab/devhost/rm.sh {{name}}

# List dev hosts made by devhost-new with their OrbStack state
devhost-ls:
    homelab/devhost/ls.sh
