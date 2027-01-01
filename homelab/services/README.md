# Services

Reference for services running on picklelab. Covers the shared deployment pattern, on-host paths, and a registry of each service.

For per-service setup details, see the service's own `README.md`.

## Deployment pattern

All services follow the same shape. Deploy from any machine with an `ssh` config
entry for `picklelab` (no local picklehome checkout needed):

```bash
just deploy-<service>          # push if needed, ssh in, git pull, run deploy.sh
```

Only one deploy runs on picklelab at a time. The recipes take a host-wide `flock`
(`/run/lock/homelab-deploy.lock`) for their whole run, and every `deploy.sh` and
`homelab/scripts/setup-*.sh` takes it too when run by hand. A second deploy fails
immediately (exit 75) saying who holds it; re-run when that one finishes. The kernel
drops the lock when the holder dies, so there's nothing to clean up. See
[ADR 0002](../../docs/adr/0002-host-side-deploy-lock.md). New `deploy.sh`: source
`homelab/scripts/deploy-lock.sh` right after `set -euo pipefail`; new multi-step recipe:
`source scripts/deploy-lock.sh; deploy_lock_acquire {{host}} "<label>"`, and pass
`HOMELAB_DEPLOY_LOCK_HELD=1` on the ssh that runs `deploy.sh`.

The `openclaw` and `brineworks-server` deploys also refuse (exit 75) while Brent was active in the last 5 minutes, because the restart kills an in-flight turn: `just openclaw-quiet` runs the check on its own, and `HOMELAB_DEPLOY_EVEN_IF_BUSY=1 just deploy-<service>` overrides it. See [ADR 0003](../../docs/adr/0003-refuse-deploys-while-brent-is-active.md).

Waiting for a service to come up: source `homelab/scripts/wait-for-health.sh` and call
`wait_for_health <label> <url> [budget_secs]` instead of hand-rolling an attempt-count
loop. It polls against a wall-clock budget (default 120s, `HEALTH_WAIT_SECS` overrides it
on a hand-run `deploy.sh`), prints elapsed time, and returns 1 on timeout so the caller
picks the failure message. brineworks-server and openclaw use it; the older 5x3s loops in
other `deploy.sh` files haven't been migrated yet.

Secrets never touch the Mac or scp anywhere. Each service directory in
`homelab/services/<name>/` contains:

| File | Purpose |
|------|---------|
| `compose.yaml` | Local dev compose (or, for extracted services, lives in the app's own repo — see that service's README) |
| `compose.picklelab.yaml` | Production overrides (volumes, restart policy) |
| `deploy.sh` | Called by `just deploy-<name>` (via the shared `_deploy-remote` Justfile recipe); writes the filtered op-run template, handles systemd + Tailscale |
| `.env.vars` | Which env vars this service needs, filtered from `.env.template` (not `.env`) into a per-service op-run template by `scripts/service-env` |
| `Dockerfile` | Custom image build (if applicable) |
| `<name>.service` | systemd unit; `ExecStart` wraps `docker compose up` in `op run --env-file=<filtered-template>`, resolving secrets from 1Password directly on the host |
| `<name>.timer` | systemd timer (timer-based services only, e.g. `backup`, `climate-auto-switch`, `nikke-sync`) |

On picklelab, `/etc/opt/homelab/op-token-picklehome` and `/etc/opt/homelab/op-token-pickleclaw`
are read-only, single-vault 1Password service-account tokens (0600), referenced by each
service's systemd unit via `EnvironmentFile=`. No `.env` file exists anywhere under
`homelab/services/*/` on picklelab — only `.env.op.template` (or `.env.op.<vault>.template`
for the two dual-vault services), which contain `op://` references, never resolved secrets.
`backup` follows the same rule despite running as a dedicated system user rather than in a
container: its `deploy.sh` resolves `RESTIC_REPOSITORY`/`RESTIC_PASSWORD` host-side via a
root-owned `read-picklehome-var.sh` wrapper (same pattern as openclaw's, see that service's
README) rather than sourcing a plaintext file.

`just dotenv` still exists for **local Mac dev/test** (`climate/`, `garage/`, etc. load `.env`
directly via `python-dotenv`), but is no longer part of the deploy path.

TLS and external access use **Tailscale Services**: `tailscaled` on the host terminates HTTPS and proxies to the local container port. No reverse proxy container needed. Container ports bind to `127.0.0.1:<port>` only — this loopback-only bind is what makes it safe for a service to trust Tailscale's identity headers; see the `tailscale-serve-patterns` skill for why, and before deviating from this default.

Per-service hostname is stored in 1Password as `<SERVICE>_HOST`. The tailnet suffix is documented in the project [CLAUDE.md](../../CLAUDE.md).

**Debugging a Tailscale Service (`svc:<name>`)** — status looking wrong, self-curl hanging, etc: use the `tailscale-cli` skill rather than re-deriving these gotchas.

### Container user model and bind-mount ownership

Containers that write to `/srv/data/<service>/` bind mounts run as a **non-root user whose uid matches the host file ownership**. This is the invariant that makes volume sharing work: Linux bind mounts expose the host inode ownership directly, so a container process can only write if its uid owns (or has group write on) the files.

**How each piece enforces this:**

| Where | What it does |
|-------|--------------|
| `compose.yaml` `user: "uid:gid"` | Sets the process uid inside the container. Use explicit `"uid:gid"` string (e.g. `"1000:1000"`), not a named user — named users couple the compose file to the image's internal `/etc/passwd`. |
| `deploy.sh` `chown -R uid:gid /srv/data/<service>` | Fixes existing host files before the container restarts with a new uid. Pattern: chown immediately after `mkdir -p`, before `docker compose up`. |
| Dockerfile `ARG USER_UID` / `useradd` | Custom images (nikke) create the user inside the image at the same uid. Required when the container process needs a real login shell, home directory, or sshd. Off-the-shelf images (obsidian-sync, woodpecker) use `user:` in compose instead — no Dockerfile change needed. |

**Current uid assignments:**

| Service | uid:gid | Set via |
|---------|---------|---------|
| obsidian-sync (all vaults) | 1000:1000 | `compose.yaml` `user: "1000:1000"` |
| woodpecker-server | 1000:1000 | Image default (woodpecker v3 ships uid 1000); `deploy.sh` chowns `/srv/data/woodpecker/server` |
| woodpecker-agent | 2000:2000 | `compose.yaml` `user: "2000:2000"`; matches the `ci` system user that owns the rootless docker socket |
| climate-auto-switch | root | No volume sharing; no write-access risk |
| backup | `backup` system user | Systemd service user; uses `setfacl` for read access to other services' files |
| openclaw | 1000:1000 | Image default (node); `compose.yaml` `user: "1000:1000"` |
| open-webui | 1000:1000 | `compose.yaml` `user: "1000:1000"` + custom `Dockerfile` chowning `/app/backend/open_webui/static` at build time (stock image untested non-root, see service README "Non-root fix") |
| open-terminal | 1000:1000 | Image default (`useradd -m` on Debian base, no explicit uid); confirmed via `docker top` at first deploy, see `homelab/services/open-webui/deploy.sh` |
| skift | 65532:65532 | `compose.yaml` `user: "65532:65532"` (the image's own uid); `deploy.sh` chowns `/srv/data/skift/state` and `snapshots` |
| skift postgres | 999 | Image default; the postgres entrypoint chowns `/srv/data/skift/db` on first start; excluded from restic |
| nikke | 1000:1000 | `compose.yaml` `user: "1000:1000"`; Dockerfile `useradd -u 1000`; `deploy.sh` chowns `/srv/data/nikke` |

**Cross-service volume sharing** requires uid alignment at both ends:
- **Producer** (the writer): set `user: "uid:gid"` in compose
- **Consumer** (the reader/writer): set `user:` or build with matching uid in Dockerfile
- **deploy.sh**: chown the shared path to the common uid as part of both services' deploy scripts
- **Transition recovery**: if an entrypoint needs to chown a bind mount (e.g. files existed as root before the uid fix), gate it on a fast check (`stat -c %u`) so it doesn't recurse on every start once ownership is already correct

Current cross-service share: none.

### When the default doesn't fit: container-as-node (UDP, native node identity)

Tailscale Services (host `tailscaled` + serve) is **TCP/HTTP only**. A service that needs **UDP** (e.g. mosh, WireGuard, game/voice protocols) or wants its own first-class tailnet identity cannot use the serve proxy: UDP aimed at a serve-proxied hostname has nowhere to land.

For those, run a **`tailscale` sidecar** so the service container is its own tailnet node, and UDP flows natively over WireGuard:

```yaml
services:
  ts-<name>:
    image: tailscale/tailscale:latest
    hostname: <name>                     # becomes the MagicDNS name
    environment:
      - TS_AUTHKEY=${TS_AUTHKEY}          # reusable, tagged auth key; in the filtered .env
      - TS_STATE_DIR=/var/lib/tailscale   # node identity persists across recreates
      - TS_USERSPACE=false                # kernel/TUN mode: required for arbitrary UDP
      - TS_EXTRA_ARGS=--advertise-tags=tag:<name>  # its own tag (docs/adr/0005), declared and listed per network/README.md "Tailnet policy"
    volumes:
      - /srv/data/<name>/ts-state:/var/lib/tailscale
    devices:
      - /dev/net/tun:/dev/net/tun
    cap_add:
      - net_admin                          # NET_ADMIN only, not --privileged
    restart: unless-stopped

  <name>:
    network_mode: service:ts-<name>        # share the node's netns; drop the loopback ports: block
```

Tradeoffs to weigh before reaching for this:

- **`TS_USERSPACE=false` is load-bearing.** Userspace mode (the zero-privilege default) only proxies TCP/HTTP, so it does *not* solve UDP. TUN mode is what carries UDP, and it costs a `/dev/net/tun` device + the `NET_ADMIN` capability.
- **Privilege vs `homelab_07` (workload-not-ops).** `NET_ADMIN` + tun lets the container manage *its own* network interface, not the host. It is not `--privileged`, no docker socket, no sudo, no host mount, no host reach. Read as within the principle's spirit, but confirm per service. If you won't grant it, the fallback is to bind the published port(s) to the host's tailscale IP and reach the service as `picklelab` (fiddlier, and still no clean UDP for serve-style hostnames).
- **Persist `TS_STATE_DIR`** on `/srv/data/<name>/` (restic-backed) so the node doesn't churn the tailnet device list on every recreate.
- **MagicDNS names don't auto-reclaim.** Tailscale assigns the name at registration; if `<name>` is already taken then (a leftover `svc:<name>` Service, another device), it dedups to `<name>-1` and will **not** rename itself once the conflict clears. The tell: `ssh <name>.<tailnet>.ts.net` hangs (bare name resolves to nothing real) while `<name>-1` works. Fix by renaming the machine in [Tailscale Machines](https://login.tailscale.com/admin/machines) (or re-checking "auto-generate from OS hostname", since the container's `hostname:` already matches). Persisting `TS_STATE_DIR` keeps the corrected name across recreates.
- It **replaces** the serve/Service/loopback wiring for that service rather than adding to it.

First user was `brineworks-agent` (mosh from a phone; retired 2026-10-23). Full rationale and rejected alternatives live in the brineworks repo at `docs/decisions/0006-agent-tailnet-node-for-mosh.md` and `docs/runbooks/phone-ssh-agent-setup.md` (Part B). Reference: [Tailscale in Docker](https://tailscale.com/docs/features/containers/docker).

## Service registry

### climate-auto-switch

Runs `climate comfort-switch auto` every 15 minutes. Checks outdoor temperature and switches between heat/cool comfort modes.

| | |
|---|---|
| **Purpose** | Automated seasonal HVAC comfort mode switching |
| **Compose** | `/opt/homelab/homelab/services/climate-auto-switch/` |
| **Data** | `/srv/data/climate/` (OAuth tokens, last-run state, JSONL run log) |
| **Access** | No UI. systemd timer triggers the service unit. |
| **Env vars** | `ECOBEE_API_KEY`, `AMBIENT_STATION_MACS`, `HOME_LAT`, `HOME_LON`, `HOME_ZIP_CODE`, `BLUEAIR_*` |
| **Backup** | Yes, nightly (flat files) |
| **Restart** | N/A (runs on timer, not long-lived) |

Commands: `just deploy-climate`, `just seed-climate-tokens`, `just climate-check`, `just climate-log`

---

### backup

Nightly restic backups of `/srv/data` with Postgres dumps. Runs as a dedicated `backup` system user.

| | |
|---|---|
| **Purpose** | Nightly backup of all service data |
| **Compose** | N/A (restic runs directly on host, no container) |
| **Data** | `/srv/backups/restic` (restic repository on local SSD), copied nightly to `/mnt/backup-sandisk/restic` (separate USB disk) |
| **Access** | No UI. systemd timer at 3am. |
| **Env vars** | `RESTIC_REPOSITORY`, `RESTIC_PASSWORD` |
| **Backup** | This IS the backup service |
| **Restart** | N/A (runs on timer) |

Retention: 7 daily, 4 weekly, 6 monthly (GFS). Future: offsite repo on Backblaze B2.

Commands: `just deploy-backup`, `just backup-now`, `just backup-second-now`, `just backup-snapshots`, `just backup-second-snapshots`, `just backup-status`, `just backup-logs`

See [backup/README.md](backup/README.md) for what's captured and restore procedure.

---

### notify

Telegram alerts. Pipe text into `notify-telegram.sh`, or add `OnFailure=notify-failure@%n.service` to a unit.

| | |
|---|---|
| **Purpose** | Get picklelab alerts and failed-unit logs to Josh's phone |
| **Compose** | N/A (host script plus a systemd template unit, no container) |
| **Data** | None |
| **Access** | No UI. Delivers to the `picklehomealertbot` Telegram bot |
| **Env vars** | `TELEGRAM_ALERT_BOT_TOKEN`, `TELEGRAM_ALERT_CHAT_ID` |
| **Backup** | N/A |
| **Restart** | N/A (oneshot, runs only on failure or when piped to) |

Commands: `just deploy-notify`

See [notify/README.md](notify/README.md).

---

### disk-monitor

Checks `/`, `/srv`, `/srv/containerd` and `/srv/ci-docker` every 2 hours and sends a Telegram alert on high usage, fast growth or a failed check. Silent when healthy.

| | |
|---|---|
| **Purpose** | Warn before a mount fills up |
| **Compose** | N/A (host systemd timer, no container) |
| **Data** | `/var/lib/disk-monitor/disk-monitor.csv` (usage history, regenerable, not backed up) |
| **Access** | No UI. systemd timer every 2 hours. |
| **Env vars** | None of its own. Delivery uses the `notify` service's vars |
| **Backup** | No (history is regenerable) |
| **Restart** | N/A (runs on timer) |

Run `just deploy-notify` before `just deploy-disk-monitor`. The deploy refuses to continue without the notify template.

Commands: `just deploy-notify`, `just deploy-disk-monitor`, `just disk-monitor-run-now`

See [disk_monitor/README.md](disk_monitor/README.md).

---

### host-state

Writes one JSON report of failing timers, units and sites on picklelab every 5 minutes. brined-almanac pulls it and files a task when a check stays bad.

| | |
|---|---|
| **Purpose** | Get a taskwarrior task filed when a timer, unit or site breaks |
| **Compose** | N/A (host systemd timer, no container) |
| **Data** | `/var/lib/host-state/picklelab.json` (regenerated every run, not backed up) |
| **Access** | No UI. Read over ssh with a key fenced to one command |
| **Env vars** | None |
| **Backup** | No (regenerable) |
| **Restart** | N/A (runs on timer) |

Commands: `just deploy-host-state`, `just host-state-run-now`

See [host-state/README.md](host-state/README.md).

---

### disk-hygiene

Weekly docker prune (both roots) + a passwordless `disk-report` diagnostic. Keeps `/srv` from silently filling.

| | |
|---|---|
| **Purpose** | Reap docker build churn; one-command disk investigation |
| **Compose** | N/A (host systemd timer + scripts, no container) |
| **Data** | None (operates on `/srv/containerd`, `/srv/ci-docker`) |
| **Access** | No UI. systemd timer at Sat 04:00. |
| **Env vars** | None |
| **Backup** | N/A |
| **Restart** | N/A (runs on timer) |

Prunes dangling images (not build cache) on the main dockerd and the rootless `ci` dockerd. Ships a root-owned `disk-report` at `/usr/local/sbin`, passwordless-sudo-able via a pinned `/etc/sudoers.d/docker-prune`.

Commands: `just deploy-disk-hygiene`, `just docker-prune-now`, `just docker-prune-status`, `just docker-prune-logs`, `just disk-report`

See [disk-hygiene/README.md](disk-hygiene/README.md).

---

### obsidian-sync

Headless Obsidian Sync client that keeps vault files on picklelab in sync with the Obsidian cloud.

| | |
|---|---|
| **Purpose** | Sync Obsidian vaults to picklelab for agent access |
| **Compose** | `/opt/homelab/homelab/services/obsidian-sync/` |
| **Data** | `/srv/data/obsidian-sync/` (synced vault files) |
| **Access** | No UI. Long-running sync process. |
| **Env vars** | None in `.env.vars` (auth handled interactively via `just obsidian-sync-exec`) |
| **Backup** | Not yet (synced from cloud, so cloud is the source of truth) |
| **Restart** | `restart: unless-stopped` |

Commands: `just deploy-obsidian-sync`, `just obsidian-sync-exec`, `just obsidian-sync-logs`, `just obsidian-sync-logs-follow`, `just obsidian-sync-status`

---

### brineworks-server

FastAPI REST API for personal relationship management (contacts, interactions, organizations).

| | |
|---|---|
| **Purpose** | Backend for brineworks email triage pipeline |
| **Compose** | `/opt/homelab/homelab/services/brineworks-server/` |
| **Data** | `/srv/data/brineworks-server/` (Postgres) |
| **Access** | `https://brineworks-server.<tailnet>.ts.net` (Tailscale Services) |
| **Env vars** | `BRINEWORKS_DB_PASSWORD`, `BRINEWORKS_API_KEY` |
| **Backup** | Yes, nightly (`pg_dumpall` via the `backup` service's `dump_postgres`) |
| **Restart** | `restart: unless-stopped` |
| **Source** | `technicalpickles/brineworks` (private repo), cloned to `/opt/brineworks` on host |

Commands: `just deploy-brineworks-server`, `just brineworks-server-logs`, `just brineworks-server-logs-follow`

See [brineworks-server/README.md](brineworks-server/README.md) for full setup.

---

### bugsink

Self-hosted error tracker (Sentry SDK protocol) for the Brent stack: brineworks-server's exceptions and Brent's failed tool calls.

| | |
|---|---|
| **Purpose** | Group failures into issues, track resolve and regress |
| **Compose** | `/opt/homelab/homelab/services/bugsink/` |
| **Data** | `/srv/data/bugsink/` (Postgres) |
| **Access** | `https://bugsink.<tailnet>.ts.net` (Tailscale Services, port 8380 internally) |
| **Env vars** | `BUGSINK_SECRET_KEY`, `BUGSINK_DB_PASSWORD`, `BUGSINK_ADMIN_EMAIL`, `BUGSINK_ADMIN_PASSWORD` |
| **Backup** | Yes, nightly (`pg_dumpall` via the `backup` service's `dump_postgres`) |
| **Restart** | `restart: unless-stopped`; `bugsink-vacuum.timer` daily for the 90-day age cap |

Commands: `just deploy-bugsink`, `just bugsink-verify`, `just bugsink-logs`

See [bugsink/README.md](bugsink/README.md) for retention, secrets and the first-deploy order.

---


---

### taskchampion-sync

Self-hosted Taskwarrior sync server. Replicates the Mac's `~/.task` to picklelab; encryption secret stays client-side, server only sees opaque blobs.

| | |
|---|---|
| **Purpose** | Off-laptop replica of Taskwarrior data; future multi-device sync |
| **Compose** | `/opt/homelab/homelab/services/taskchampion-sync/` |
| **Data** | `/srv/data/taskchampion-sync/` (SQLite, encrypted blobs) |
| **Access** | `https://taskchampion.<tailnet>.ts.net` (Tailscale Services, port 9080 internally) |
| **Env vars** | `TASKCHAMPION_SYNC_HOST`, `TASKCHAMPION_SYNC_SERVER_CLIENT_ID` |
| **Backup** | Yes, nightly (SQLite picked up by `/srv/data` restic job) |
| **Restart** | `restart: unless-stopped` |

Commands: `just deploy-taskchampion`, `just taskchampion-status`, `just taskchampion-logs`, `just taskchampion-logs-follow`

See [taskchampion-sync/README.md](taskchampion-sync/README.md) for full setup.

---

### skift

Self-hosted personal backlog (Go service + PostgreSQL), replacing taskwarrior. Runs as its own tailnet node instead of behind Tailscale Services, because it identifies callers by their tailnet node and would see only loopback behind the serve proxy.

| | |
|---|---|
| **Purpose** | Backlog for the Mac's `skift` CLI and the brined-almanac stack |
| **Compose** | `/opt/homelab/homelab/services/skift/` |
| **Data** | `/srv/data/skift/` (`db/` Postgres, `state/` tailnet node, `snapshots/` nightly `skift admin snapshot`) |
| **Access** | `http://skift.<tailnet>.ts.net` (the container's own tailnet node, tcp:80; no host port, no `svc:`) |
| **Env vars** | `SKIFT_POSTGRES_PASSWORD`, `SKIFT_TS_AUTHKEY` |
| **Backup** | Snapshots only: `skift-snapshot.timer` writes them at 02:30 and restic picks them up. `db/` and `state/` are excluded |
| **Restart** | `restart: unless-stopped` |

Commands: `just deploy-skift`

See [skift/README.md](skift/README.md) for why it deviates from the default and the one-time setup steps.

---

### woodpecker

Self-hosted Woodpecker CI (server + agent + tailscale Funnel sidecar) for private GitHub repos. Test-only pipelines today. The one webhook-driven service, so it owns the homelab's only deliberate public ingress.

| | |
|---|---|
| **Purpose** | Self-hosted CI for private GitHub repos (consolidates onto one system) |
| **Compose** | `/opt/homelab/homelab/services/woodpecker/` |
| **Data** | `/srv/data/woodpecker/` (`server/` SQLite, `ts-state/` node identity) |
| **Access** | `https://woodpecker.<tailnet>.ts.net` (public via **Tailscale Funnel** on the sidecar's node, not host `tailscaled`) |
| **Env vars** | `WOODPECKER_GITHUB_CLIENT`, `WOODPECKER_GITHUB_SECRET`, `WOODPECKER_AGENT_SECRET`, `WOODPECKER_TS_AUTHKEY` |
| **Backup** | Yes, nightly (`/srv/data/woodpecker` picked up by restic; mostly rebuildable, `ts-state` is the bit worth keeping) |
| **Restart** | `restart: unless-stopped` |

CI steps run on a **rootless `dockerd` as a dedicated `ci` user** (uid 2000), so a compromised step can't read root/`technicalpickles`-owned secrets. Funnel uses userspace mode (HTTP-only, zero-priv); needs a one-time host setup (rootless docker for `ci`) and a Tailscale ACL granting `funnel` to `tag:ci`.

Commands: `just deploy-woodpecker`, `just woodpecker-logs`, `just woodpecker-status`

See [woodpecker/README.md](woodpecker/README.md) for full setup and the OAuth/Funnel prerequisites.

Also ships `woodpecker-agent-switch` (profile-gated compose service plus a 1 minute systemd timer, ships disabled) that sends CI to the laptop VM agent while it is online and back to picklelab when it is not. Commands: `just woodpecker-switch-logs`, `just woodpecker-switch-reset`. See the README's "Agent switch" section.

---

### openclaw

Self-hosted OpenClaw gateway (chat -> agent that can act), reached via Telegram and a Tailscale-only control UI. A migration from the `pickleclaw` OrbStack-VM spike, not a from-scratch bring-up.

| | |
|---|---|
| **Purpose** | Phone-reachable agent surface |
| **Compose** | `/opt/homelab/homelab/services/openclaw/` |
| **Data** | `/srv/data/openclaw/` (config, workspace/memory repo, auth-profile store, drop-in CLI dir) |
| **Access** | `https://openclaw.<tailnet>.ts.net` (Tailscale Services, port 18789 internally) + gateway token; Telegram bot gated by a chat-ID allowlist |
| **Env vars** | `OPENCLAW_HOST`, `OPENCLAW_GATEWAY_TOKEN`, `OLLAMA_API_KEY`, `BRAVE_API_KEY`, `OPENROUTER_API_KEY`, `TELEGRAM_BOT_TOKEN`, `GEMINI_API_KEY`, `OPENCLAW_ALLOWED_CHAT_IDS`, `GOOGLE_PLACES_API_KEY`, `OPENCLAW_WORKSPACE_GITHUB_TOKEN`, `OPENCLAW_PICKLECLAW_DEPLOY_KEY_B64`, `GOG_MCP_TOKEN`, `GOG_KEYRING_PASSWORD`, `OPENCLAW_IMAGE` |
| **Backup** | Yes, nightly (`/srv/data/openclaw` picked up by restic) |
| **Restart** | `restart: unless-stopped` |

Off-box inference only (Ollama Cloud, no local model — not viable on the J3455). Tool policy is `coding` with full exec (`security: "full"`, `ask: "off"`) and no deny list, widened from the original `minimal` on 2026-07-02 to match `pickleclaw`'s local model 1:1. No `docker.sock` grant. Session visibility is `agent` (2026-07-26), so the chat-ID allowlist is the only thing isolating sessions from each other. Both settings rest on this being a single-operator bot; see the [openclaw README](openclaw/README.md#security). Two config sections (`openclaw.tools.json5`, `openclaw.mcp.json5`) live in the private `pickleclaw` repo and are symlinked in, not committed here — the MCP one would leak real server names into a public repo.

Commands: `just deploy-openclaw`, `just openclaw-status`, `just openclaw-logs`, `just openclaw-logs-follow`

See [openclaw/README.md](openclaw/README.md) for full setup and the Telegram bot cutover procedure; [docs/plans/2026-06-30-openclaw-deploy.md](../../docs/plans/2026-06-30-openclaw-deploy.md) for design rationale.

---

### open-webui

Open WebUI chat interface backed by Ollama Cloud, plus [Open Terminal](https://docs.openwebui.com/features/open-terminal/) for sandboxed AI shell access. No local models; picklelab only hosts the UI/terminal containers and the UI's database, inference happens at ollama.com.

| | |
|---|---|
| **Purpose** | Web chat UI over Ollama Cloud models, single admin login, plus a sandboxed terminal the AI can drive |
| **Compose** | `/opt/homelab/homelab/services/open-webui/` |
| **Data** | `/srv/data/open-webui/` (SQLite `webui.db`, uploads, embedding cache); `/srv/data/open-terminal/` (Open Terminal's scratch home dir, **excluded from backup**) |
| **Access** | `https://openwebui.<tailnet>.ts.net` (Tailscale Services `svc:openwebui`, port 8090 internally); Open Terminal is internal-only (`http://open-terminal:8000` inside the Compose network, no host port) |
| **Env vars** | `OPEN_WEBUI_HOST`, `OPEN_WEBUI_ADMIN_EMAIL`, `OPEN_WEBUI_ADMIN_PASSWORD`, `OPEN_WEBUI_SECRET_KEY`, `OLLAMA_API_KEY`, `OPEN_TERMINAL_API_KEY` |
| **Backup** | Yes for `open-webui` (SQLite picked up by `/srv/data` restic job); no for `open-terminal` (excluded, disposable scratch space) |
| **Restart** | `restart: unless-stopped` (both containers) |

Commands: `just deploy-open-webui`, `just open-webui-status`, `just open-webui-logs`, `just open-webui-logs-follow`

See [open-webui/README.md](open-webui/README.md) for config-management gotchas (ConfigVar seeding) and upgrade steps.

---

### nikke

Roster dashboard for NIKKE, backed by a SQLite store synced from blablalink.com every 6 hours.

| | |
|---|---|
| **Purpose** | Browse and track a synced NIKKE character roster |
| **Compose** | `/opt/homelab/homelab/services/nikke/` |
| **Data** | `/srv/data/nikke/` (`roster.db`, `.blablalink-session.json`) |
| **Access** | `https://nikke.<tailnet>.ts.net` (Tailscale Services, port 8770 internally) |
| **Env vars** | None (no secrets; no `.env.vars` file or op-run template needed) |
| **Backup** | Yes, nightly (`/srv/data/nikke` picked up by the `/srv/data` restic job, no per-service registration) |
| **Restart** | `serve`: `restart: unless-stopped`; `sync`: `run --rm` from `nikke-sync.timer` (every 6h) |
| **Source** | `technicalpickles/nikke-roster-scanner` (private repo), cloned to `/opt/nikke-roster-scanner` on host (for its `compose.yaml` and commit sha); the image is published to `ghcr.io/technicalpickles/nikke` by its Woodpecker pipeline and pulled as root |

Commands: `just deploy-nikke`, `just nikke-logs`, `just nikke-logs-follow`, `just nikke-sync-now`, `just nikke-login`

See [nikke/README.md](nikke/README.md) for full setup.

---

## Planned services

- Home Assistant (containerized short-term, may migrate to dedicated hardware)
- Caddy reverse proxy (internal HTTPS hostnames), though Tailscale Services may make this unnecessary
