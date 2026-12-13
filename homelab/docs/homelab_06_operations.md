# Operations Runbook

This document describes the routine operational procedures for managing the homelab server. It is intended to be practical and task-oriented.

The goal is to make common actions predictable and safe.

---

## Service Deployment

### Deploy or Update a Service

From the Mac, on a clean `main` that matches `origin/main`:

```
just deploy-<service>
```

That pushes if needed, then runs one ssh command on picklelab: `cd /opt/homelab && git pull && homelab/services/<service>/deploy.sh`. The deploy script is idempotent (first setup or update), writes the service's filtered op-run template, and (re)starts the unit. Secrets resolve from 1Password inside the unit at container start; see [services/README.md](../services/README.md#deployment-pattern). `openclaw` and `backup` add an scp step before the ssh call; everything else goes straight through the shared `_deploy-remote` recipe.

Tail logs afterwards with the service's recipe (`just <service>-logs`, `just <service>-logs-follow`). Those wrap `docker compose` with placeholder env so it parses without secrets.

---

## Restarting Services

```
sudo systemctl restart <service>.service
```

Units are named after the service directory (`climate-auto-switch.service`, `openclaw.service`). `systemctl` is on the passwordless-sudo allowlist, so this works over non-interactive ssh.

---

## Inspecting System State

### Check Running Containers

```
docker ps
```

### Check Service Status

```
systemctl status <service>.service
```

Most services also have a `just <service>-status` recipe that checks systemd, the loopback port, and Tailscale routing together.

### View Logs

```
journalctl -u <service>.service
```

The unit's journal has compose's own output (op run, image pull, build). Container logs come from `just <service>-logs`, which is `docker compose logs` with the placeholder env.

---

## Disk Usage Monitoring

### Check Overall Usage

```
df -h
```

### Inspect Persistent Data Growth

```
du -sh /srv/data/*
```

### Interactive Inspection

```
ncdu /srv
```

### Root Filesystem Growth (sudo required, interactive only)

`du /srv/data/*` and `ncdu /srv` only cover `/srv`. If `df -h` shows the **root** volume (`/dev/mapper/vg0-root`, mounted `/`) filling while `/srv` stays healthy, the culprit is a root-owned directory an unprivileged `du` can't traverse: it reports a few KB and silently skips. Find it with:

```
sudo du -xh -d2 /var/lib /root 2>/dev/null | sort -rh | head -20
```

**Root offender: `/var/lib/containerd` (docker's containerd image store).** This host's docker uses the **containerd image store** (the containerd snapshotter), so docker's image layers live in the system containerd's overlayfs snapshotter under `/var/lib/containerd` on the **root** volume. The daemon's `data-root: /srv/docker` only relocates docker's containers/volumes/metadata; it does **not** move the containerd snapshotter, so images quietly fill `/`. Confirmed via `sudo ctr -n moby images ls` listing every service image, with `du` showing 14G (12G overlayfs snapshots + 2.8G content) on 2026-06-13.

These are **live, in-use images** (the `moby` namespace, backing running containers), not leftover junk. Do **not** `rm -rf /var/lib/containerd`. Real fixes:

- **Relocate containerd's root to `/srv`** (durable, honors the data-on-`/srv` design). Set `root = "/srv/containerd"` in `/etc/containerd/config.toml`, stop `docker` then `containerd`, move the existing tree onto `/srv`, restart. `setup-docker.sh` already creates `/srv/containers` but never wires containerd to it, this closes that gap.
- **Prune unused images** to reclaim now: `docker image prune -a` *does* free real root space here (images are on root via containerd), at the cost of re-pulls for stopped services.

**Sudo here is interactive.** Passwordless sudo on picklelab is scoped to the deploy-ops allowlist (`config/sudoers-deploy-ops` → `/etc/sudoers.d/deploy-ops`: `mkdir`, `ln`, `systemctl`, `chown`, `tailscale serve`, `setfacl`, `apt-get`, user management). Disk forensics (`du`, `rm`, `lvextend`) are **not** on it and prompt for a password. An agent driving the host over non-interactive ssh cannot answer that prompt: the command fails silently with no output. This includes Claude Code's `!` session prefix, which is also non-interactive. Hand these to a human to run in an interactive shell (or `ssh -t picklelab`).

**Headroom escape hatch.** VG `vg0` has ~49G free, so `sudo lvextend -r -L +20G /dev/vg0/root` grows root online (ext4, no unmount) when cleanup is deferred.

### Migrating containerd to /srv (one-time, existing host)

The durable fix for the leak above. Fresh hosts get this from `setup-docker.sh`; an
already-running host needs to move the existing tree. **This stops docker and all
services briefly** (a minute or two). All `sudo` here is interactive (not on the
deploy-ops allowlist), so run it in a real shell on the host.

```bash
# 1. Pre-flight: confirm the hog and that /srv has room (needs ~14G headroom)
df -h / /srv
sudo du -sh /var/lib/containerd

# 2. Stop docker (and its socket, or systemd re-activates it) then containerd
sudo systemctl stop docker docker.socket
sudo systemctl stop containerd

# 3. Copy the tree to /srv (rsync preserves perms/xattrs/hardlinks). Source still
#    on root, so / does not grow during the copy; /srv grows ~14G.
sudo mkdir -p /srv/containerd
sudo rsync -aHAX /var/lib/containerd/ /srv/containerd/

# 4. Point containerd at the new root. The shipped config has `root` commented
#    out (`#root = "/var/lib/containerd"`); this uncomments and repoints it,
#    preserving the rest of the config. (Step 6's grep confirms it took.)
sudo sed -i 's|^#\?root = .*|root = "/srv/containerd"|' /etc/containerd/config.toml

# 5. Park the old tree (rollback safety), then bring the stack back.
sudo mv /var/lib/containerd /var/lib/containerd.old
# Use `restart`, NOT `start`. If containerd is already running (docker pulls it up
# as a dependency), `start` is a no-op and the new root never loads, so containerd
# keeps using /var/lib/containerd and recreates it. This exact bug broke the
# 2026-06-14 migration.
sudo systemctl restart containerd
sudo systemctl start docker

# 5b. Restart the systemd-managed compose units. Stopping docker propagated a
#     STOP to each (Requires=docker.service), which ran its `compose down` and
#     removed containers; starting docker does NOT restart them, so they stay
#     dead until you do this (or reboot). See taskwarrior 407e9404 for a durable fix.
sudo systemctl restart brineworks-server.service \
  obsidian-sync.service taskchampion-sync.service

# 6. SMOKE TEST, then verify. The smoke test is the check that actually catches a
#    wrong/unapplied root: it forces containerd to create a NEW snapshot in its
#    effective root. `docker ps` is NOT a smoke test, running containers ride on
#    already-mounted kernel overlays and stay "Up" even when containerd cannot
#    write a single snapshot (which is why 2026-06-14 looked fine three steps too
#    long). See homelab_07 "Validation and Safety Checks".
docker run --rm hello-world                        # MUST succeed (forces a fresh pull + snapshot)
grep '^root' /etc/containerd/config.toml           # root = "/srv/containerd"
test ! -e /var/lib/containerd && echo "OK: old root not recreated" \
  || echo "WARN: /var/lib/containerd is back, config not applied"
df -h / /srv                                       # data on /srv; / did not regrow
docker ps                                          # all expected services up

# 7. Once the smoke test passes and services are healthy, reclaim the ~14G on root
sudo rm -rf /var/lib/containerd.old
df -h / /srv
```

If anything looks wrong at step 6, roll back: stop docker+containerd, restore
`root = "/var/lib/containerd"` in the config (or remove the override), `sudo mv
/var/lib/containerd.old /var/lib/containerd`, restart.

---

## Docker Cleanup

### Remove Unused Images

```
docker image prune -af
```

### Clean Build Cache

```
docker builder prune -af
```

Do **not** blindly remove volumes unless the impact is understood.

---

## Backup Operations

### Trigger Manual Backup

```
homelab backup
```

### Verify Backup Logs

Check systemd timer and logs:

```
systemctl status backup-restic.timer
journalctl -u backup-restic.service
```

---

## System Updates

### Apply Package Updates

```
sudo apt update && sudo apt upgrade
```

Reboot if kernel updates were installed.

---

## UPS and Power Outages

Setup is in `homelab_03_host_setup.md`, "UPS monitoring (NUT)".

```bash
ssh picklelab upsc lab@localhost            # status, charge, runtime, load
ssh picklelab sudo journalctl -u nut-monitor -u nut-server -u nut-driver@lab
```

`ups.status` is `OL` on mains, `OB` on battery, `LB` low battery.

What an outage should do:

1. Under 5 minutes: nothing.
2. At 5 minutes (or 50% charge): picklelab shuts down and commands the UPS off.
3. 20 minutes later the UPS cuts every outlet. The modem and router go down too.
4. Mains returns, the UPS restores its outlets, and picklelab boots.

### Plug-pull test

Required after setup and after changing delays. It takes the whole network down, so pick a quiet time and be next to the rack.

1. Check `upsc lab@localhost ups.status` says `OL` and charge is near 100.
2. Pull the UPS's wall plug. picklelab should power off after about 5 minutes.
3. Wait for the outlets to cut, about 20 minutes after that.
4. Plug back in. The network and picklelab should come back with no button pressed.
5. Repeat, plugging back in after picklelab halts but before the outlets cut. The UPS should still cycle the outlets so the NUC boots.

If picklelab stays off, press its power button, then run `ssh picklelab-root systemctl mask --now nut-monitor` until the cause is found. `disable` is not enough: `nut.target` starts it again at boot.

Step 5 is the only cover for mains returning mid-shutdown. NUT's `POWEROFF_WAIT` fallback can't help here, because systemd kills shutdown hooks after 90 seconds.

---

## Safe Reboot Procedure

1. Confirm backups completed recently
2. Check disk usage
3. Verify critical services healthy

Then:

```
sudo reboot
```

After reboot:

- verify Tailscale connectivity
- confirm services started
- run validation checks

---

## Devcontainer Maintenance

Dev workloads are ephemeral.

Periodic cleanup:

```
docker system prune -af
```

Run only when confident no important containers are active.

---

## Troubleshooting Workflow

1. Identify failing service
2. Inspect container logs
3. Check systemd unit status
4. Verify disk space and memory pressure
5. Roll back recent configuration changes if necessary

If recovery is unclear, follow documented restore procedure.

---

## Tailscale Services Troubleshooting

### "Advertising the service, but some required ports are missing"

The port in the Tailscale admin console service definition doesn't match the port in the `tailscale serve` command.

**Symptoms:** Service works on localhost, DNS resolves to a service IP, but connections time out from other tailnet nodes.

**Why localhost still works:** picklelab routes to its own service IP locally, so `curl https://svc.<tailnet>.ts.net` succeeds on the host even when other nodes can't reach it. This makes it look like Tailscale is fine when it isn't.

**Diagnosis:**

```bash
# Check serve config (plain `serve status` doesn't show --service mode)
tailscale serve status --json

# Ping the service IP from another node (should respond if healthy)
ping <service-ip>
```

**Fix:** Update the service definition ports in the [admin console](https://login.tailscale.com/admin/services) to match the `--https` port in the serve command (usually 443), then re-advertise:

```bash
sudo tailscale serve --service=svc:<name> --https=443 off
sleep 2
sudo tailscale serve --service=svc:<name> --https=443 http://127.0.0.1:<port>
```

See [tailscale/tailscale#18442](https://github.com/tailscale/tailscale/issues/18442) for background.

### First deploy: service not responding

New services need approval in the admin console before other tailnet nodes can reach them. The deploy scripts print instructions when the Tailscale health check fails, but the short version:

1. Open [Tailscale Services](https://login.tailscale.com/admin/services)
2. Approve the pending service
3. Re-advertise (tailscaled doesn't auto-detect approval)
4. Verify with `curl`

---

## Routine Maintenance Checklist

Weekly or monthly:

- review disk growth
- verify backup success
- prune unused images
- apply system updates
- confirm infra repo is up to date

Operational discipline prevents most incidents.

---

## Summary

The homelab should feel predictable to operate.

Common actions should flow through:

- infrastructure repo changes
- wrapper commands
- validation checks
- observable logs

If an action feels ad hoc or risky, consider improving the operational interface before repeating it.

