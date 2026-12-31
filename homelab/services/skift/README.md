# skift

[skift](https://skift.stead.ing) (`steading-ai/skift`, v0.6.0) is a Go service over PostgreSQL that holds Josh's personal backlog (replacing taskwarrior). Callers are the Mac's `skift` CLI and the brined-almanac compose stack that runs on the Mac. Deploy docs: <https://skift.stead.ing/docs/deploying/>.

Status: running on picklelab.

## Why not Tailscale Services

Every other service here binds `127.0.0.1:<port>` and is fronted by `tailscale serve` (Tailscale Services). That makes every caller look like loopback to the service.

skift has no API tokens. It identifies a caller by transport only: the unix uid on its socket, or the caller's Tailscale node via `WhoIs`. Behind the serve proxy, `WhoIs` would see picklelab for every request, so the Mac's CLI and the brined-almanac stack could not be told apart from anything else on the host.

So skift runs as its own tailnet node (tsnet, in-process, userspace) as `skift.<tailnet>.ts.net`, and callers connect to it directly on port 80. That is the only deviation from the default:

| | Default | skift |
|---|---|---|
| Listener | `127.0.0.1:<port>` published by compose | none published; the tailnet node listens on tcp:80 |
| TLS and hostname | `tailscaled` on the host (`svc:<name>`) | none (plain HTTP inside WireGuard) |
| `tailscale serve` in `deploy.sh` | yes | no |
| Identity | Tailscale identity headers or app auth | the caller's node, resolved by skift |
| Privileges | none | none (tsnet is userspace: no `NET_ADMIN`, no `/dev/net/tun`) |

Same shape as the container-as-node pattern in the [services README](../README.md#when-the-default-doesnt-fit-container-as-node-udp-native-node-identity), except skift embeds the node itself, so there is no sidecar.

Consequences:

- Nothing is reachable at `localhost` on picklelab. `deploy.sh` checks health over the tailnet, so picklelab itself needs a grant to reach the node (see "First-time setup").
- Do not mount skift's unix socket onto the host. skift maps a socket caller by uid, and a uid does not survive leaving the container. The socket is only for `docker exec ... skift ...`, which acts as uid 65532.
- Every caller needs its own node bound to a principal (`--tailscale-node`, below). A caller without one gets `unauthenticated`.

## What's in this directory

| File | Purpose |
|------|---------|
| `compose.yaml` | The release's compose file (skift + `postgres:18`, both pinned by digest), adapted. Header comment lists every change from upstream |
| `compose.picklelab.yaml` | Bind mounts under `/srv/data/skift/` |
| `deploy.sh` | Op-run template, data dirs and ownership, systemd, health over the tailnet |
| `compose.restore-drill.yaml` | Override that turns the stack into a throwaway copy for a [restore drill](#restore-drill) |
| `skift.service` | Wraps `docker compose up -d` in `op run` |
| `skift-snapshot.service`, `.timer`, `snapshot.sh` | Nightly `skift admin snapshot` at 02:30 |
| `.env.vars` | `SKIFT_POSTGRES_PASSWORD`, `SKIFT_TS_AUTHKEY` |
| `rotate-postgres-password.sh` | Run by `just rotate-skift-db-password` to apply a new Postgres password |

### Environment variables

Container-side names are upstream's. Host-side names have a `SKIFT_` prefix because `.env.template` is shared.

| Container variable | Source | Notes |
|---|---|---|
| `POSTGRES_PASSWORD`, and inside `DATABASE_URL` | `SKIFT_POSTGRES_PASSWORD` (1Password) | Letters and digits only: it is placed in a URL as written |
| `TS_AUTHKEY` | `SKIFT_TS_AUTHKEY` (1Password) | Enrols the node on first start only |
| `SKIFT_TAILNET_HOSTNAME` | constant `skift` in `compose.yaml` | Node name |
| `SKIFT_TAILNET_TAGS` | constant `tag:skift` in `compose.yaml` | Must match the tags on the auth key |
| `POSTGRES_USER`, `POSTGRES_DB` | constant `skift` | Not secrets |

`SKIFT_HOST` is also in `.env.template` (the node's FQDN, for Mac-side config) but is not in `.env.vars`: the host never needs it.

### Data and uids

| Path (picklelab) | uid | Contents | Restic |
|---|---|---|---|
| `/srv/data/skift/db` | 999 (postgres image entrypoint chowns it) | PostgreSQL data | excluded |
| `/srv/data/skift/state` | 65532 (`user: "65532:65532"`, `deploy.sh` chowns) | tailnet node state (holds the node key) | excluded |
| `/srv/data/skift/snapshots` | 65532 | `skift admin snapshot` files | included, via ACL grant |

65532 is the uid skift runs as in its image. Add a row for it to the uid table in the services README (done in this branch).

## Backups

The existing restic job backs up `/srv/data` wholesale, so by default it would try to read `/srv/data/skift/db` and `state`, hit permission errors (uid 999 and 65532 own them), exit 3, and mark `backup.service` failed every night. So this branch makes two small changes to the backup service:

- `backup.sh` excludes `skift/db` (raw Postgres dir, unreadable and not consistent while running) and `skift/state` (node key; losing it only means re-enrolling with a new auth key).
- `reapply-acls.sh` grants the `backup` user read on `/srv/data/skift/snapshots`.

The database backup is `skift admin snapshot`: one consistent-transaction copy of every table, written complete-or-not-at-all, 5 newest kept. `skift-snapshot.timer` runs it at 02:30, ahead of the 03:00 restic run, into `/srv/data/skift/snapshots`, which restic does pick up. So: restic covers the snapshots, not the live database. It does not use `backup.sh`'s `dump_postgres` (that finds a compose service named `db`; skift's is `postgres`, kept to match upstream).

Restore: `skift admin restore <snapshot>` into an empty database, or `--clean` to wipe one that already has data; see [Restoring](#restoring). Last proven 2026-12-31.

Run one by hand: `ssh picklelab sudo systemctl start skift-snapshot.service`, then `ls /srv/data/skift/snapshots`.

## Restoring

Upstream reference: [restore a snapshot](https://skift.stead.ing/docs/deploying/#restore-a-snapshot). Never run `skift admin ... --help`, because it prints the database password.

### Restore drill

This restores the newest snapshot out of restic into a throwaway stack on the Mac (OrbStack), so picklelab only serves the download. It uses the real `compose.yaml`, so the skift and Postgres images are production's.

A snapshot is the whole backlog. Keep it in a private temp folder and delete it at the end.

1. Save this as `fetch.sh`. The restic password stays in a shell variable on picklelab, and `--no-lock --no-cache` means nothing is written there.

   ```bash
   set -euo pipefail
   read_var=/opt/homelab/homelab/services/backup/read-picklehome-var.sh
   RESTIC_REPOSITORY=$(sudo -n "$read_var" RESTIC_REPOSITORY)
   RESTIC_PASSWORD=$(sudo -n "$read_var" RESTIC_PASSWORD)
   export RESTIC_REPOSITORY RESTIC_PASSWORD
   sudo -n -u backup -E restic --no-lock --no-cache --quiet "$@"
   ```

2. Find the newest snapshot file, then stream it to the Mac. The container reads the file as uid 65532, hence the `chmod`.

   ```bash
   mkdir -m 700 drill
   ssh picklelab 'bash -s -- ls latest /srv/data/skift/snapshots' < fetch.sh
   ssh picklelab 'bash -s -- dump latest /srv/data/skift/snapshots/<file>' < fetch.sh > drill/<file>
   chmod 644 drill/<file>
   ```

3. Save this as `drill.env`. `compose.yaml` insists on both values, and the drill needs neither secret.

   ```
   SKIFT_POSTGRES_PASSWORD=throwaway
   SKIFT_TS_AUTHKEY=unused
   ```

4. Save this as `dc` in the same folder and `chmod +x` it, so every command hits the same project on the local engine:

   ```bash
   #!/usr/bin/env bash
   S=<checkout>/homelab/services/skift
   exec docker --context orbstack compose -p skift-restore-drill --env-file drill.env \
     -f "$S/compose.yaml" -f "$S/compose.restore-drill.yaml" "$@"
   ```

5. Start Postgres alone and check the target before restoring anything:

   ```bash
   ./dc up -d --wait postgres
   ./dc config --format json | jq .services.skift.environment
   docker --context orbstack network inspect skift-restore-drill_default -f '{{.Internal}} {{range .Containers}}{{.Name}} {{end}}'
   ./dc exec postgres psql -U skift -d skift -tAc "select count(*) from pg_tables where schemaname='public'"
   ```

   Expect only `DATABASE_URL` with host `postgres` and password `throwaway`, then `true skift-restore-drill-postgres-1`, then `0`. Stop if any of them differs.

6. Restore, then start skift:

   ```bash
   ./dc run --rm --no-deps -T -v "$PWD/drill:/drill:ro" skift skift admin restore /drill/<file>
   ./dc up -d skift
   ./dc logs skift
   ```

   The restore prints `taken_by`, `schema_version` and a row count per table. The log should reach `database reachable; ready`.

7. Read it back. `skift` inside either container acts as the same principal, so the same commands work on both sides:

   ```bash
   ./dc exec -T skift skift project list --include-archived --page-size 200
   ./dc exec -T skift skift node list --view full --page-size 200
   ssh picklelab docker exec skift-skift-1 skift node list --view full --page-size 200
   ```

   Follow `next_page_token` with `--page-token`. Compare nodes by `id`, and leave out live nodes whose `created_at` is after the snapshot's `taken_at`. For a full read-back, diff `skift node show <ref>` for a node nobody has touched since.

8. Clean up, and check nothing is left:

   ```bash
   ./dc down --volumes --remove-orphans
   rm drill/<file> && rmdir drill
   docker --context orbstack ps -a --filter name=skift-restore-drill
   docker --context orbstack volume ls --filter name=skift-restore-drill
   ```

### Last drill: 2026-12-31

It worked. The snapshot was the 02:30 UTC one from that night's restic run (skift 0.6.0, schema 29, 6.6 MB).

| Check | Result |
|---|---|
| Fetch out of restic | about 4 seconds |
| Restore into an empty database | 1.4 seconds, 25 tables |
| Restore again with `--clean` over the restored data | 1.4 seconds; without `--clean` it refuses, as documented |
| Projects | 82 restored, 82 live, same ids |
| Nodes | 1419 restored, 1453 live. All 34 extra were created after the snapshot, and every project's count matches without them |
| Existing nodes that differ from live | 26, each with a live event after the snapshot |
| One node with a body, 3 comments, 3 edges and a result | `skift node show` output byte-identical to live |

### Restoring on picklelab

**Verify:** nobody has run this on picklelab. The drill proved the same `run ... restore --clean` step with production's images, but not the `op run` wrapper or the bind mounts.

`systemctl stop skift.service` runs `docker compose down`, which stops Postgres too, and the restore needs Postgres up. Stop only skift. This needs root, because `op run` reads the root-only service-account token. Everything written since the snapshot is lost.

```bash
docker stop skift-skift-1
cd /opt/homelab/homelab/services/skift
set -a; . /etc/opt/homelab/op-token-picklehome; set +a
op run --env-file=.env.op.template -- docker compose -f compose.yaml -f compose.picklelab.yaml \
  run --rm --no-deps -T skift skift admin restore --clean /var/lib/skift/snapshots/<file>
docker start skift-skift-1
```

If the file has to come from restic, put it in `/srv/data/skift/snapshots` first, readable by uid 65532.

**Reset event consumers after restoring onto a new Postgres data directory.** `skift events` cursors hold Postgres transaction ids, and a new cluster starts counting from near zero while the restored events keep their old, higher ids. In the drill, a consumer resuming with a cursor from the old server was sent 5278 events, nearly the whole history, when one new node was created. A consumer that started without a cursor got just the new one. So drop any saved cursor and start fresh. Reading the code, an old cursor can also miss events written before the consumer reconnects. A `--clean` restore into the existing cluster should not have this problem, since its counter carries on (not tested).

## First-time setup

Josh does three things from his phone. An agent session on the Mac does the rest without asking him for anything. Nothing below needs the `op` CLI, Touch ID on the Mac, or a manual Automic Vault approval:

- secrets resolve on picklelab through its 1Password service-account token;
- the agent's `ssh picklelab` key is auto-approved for agent sessions;
- every `sudo` in `deploy.sh` is on the passwordless allowlist (`homelab/config/sudoers-deploy-ops`).

When something does need a person on picklelab (a `sudo` off the allowlist, or a root-only read), ssh from the phone straight to `picklelab` and type the sudo password there. The phone's key is in picklelab's `authorized_keys`. Going through the Mac does not work: the Mac's ssh to picklelab signs with the Automic Vault agent, which refuses a session that did not come from Claude.

The tailnet policy is already done. `tag:skift` and a grant from `tag:homelab` (picklelab) to `tag:skift` on `tcp:80` (for `deploy.sh`'s health check, with an accept test) went live with the default-deny policy on 2026-12-07. The policy is applied from git, so a later change is a pull request against `network/tailscale-policy.hujson`. The Mac is an untagged member device and the member grant lists `tag:skift`, so it needs no other grant. Port 80 is skift's default tailnet port; native MCP over TLS (443) is off.

### On the phone

1. **Auth key.** Open [Tailscale keys](https://login.tailscale.com/admin/settings/keys) in the phone's browser and generate an auth key: reusable off, ephemeral off, tag `tag:skift`. Expiry can be a few days, since it only has to last until the first deploy. Copy it.

   The node uses the key once, on its first start, then keeps its identity in `/srv/data/skift/state`, so single-use is enough and a reusable `tag:skift` key never sits in the vault. That state is excluded from restic: if it is lost, generate a fresh key the same way, paste it over `ts_authkey` in the `Skift` item, and redeploy. Keep the field filled after first use too: compose requires `SKIFT_TS_AUTHKEY` to be set, though the node ignores it once it has state. The node's own key does not expire, because tagged nodes have key expiry off (`just tailscale-audit` checks it).
2. **1Password item.** In the 1Password app, add an item named `Skift` to the `picklehome` vault with three text fields. The labels must match exactly, with no trailing space (a stray space drops the field silently).

   | Field | Value |
   |---|---|
   | `host` | `skift.tail2023b7.ts.net` |
   | `postgres_password` | the app's password generator, 40 characters, symbols off (it goes inside a URL, so letters and digits only) |
   | `ts_authkey` | the auth key from step 1 |

   Create it before the branch merges: `.env.template` references the item, and `op inject` fails on a missing one.

   To check it, ssh from the phone to picklelab and run `/opt/homelab/homelab/services/skift/check-item.sh` (after this branch merges and picklelab's checkout updates). It reads the item with the service-account token, asks for the sudo password, and prints each field as `set` or `EMPTY`, never a value.
3. **Hand off.** Tell an agent session "Skift item is in, merge and deploy skift" (or merge [#255](https://github.com/technicalpickles/picklehome/pull/255) in the GitHub app and say "deploy skift").

### What the agent runs

1. Merge #255 if asked, then bring the local `main` checkout up to `origin/main`. `just deploy-skift` refuses on a dirty or stale checkout.
2. Deploy:

   ```bash
   just deploy-skift
   ```

   The first start enrols the node as `skift` and applies migrations. The health check runs over the tailnet from picklelab. If the MagicDNS name comes out as `skift-1`, an old device already held `skift`: Josh renames the machine in [Tailscale Machines](https://login.tailscale.com/admin/machines) (the phone works), since names do not self-correct.
3. Bootstrap the organization and Josh's principal, bound to the Mac's node (65532 is the uid the service runs as; `DATABASE_URL` is already in the container's env):

   ```bash
   tailscale status --json | jq -r .Self.ID
   ```

   ```bash
   ssh picklelab 'docker exec $(docker ps -qf label=com.docker.compose.project=skift -f label=com.docker.compose.service=skift) skift admin bootstrap 65532 <organization> --tailscale-node <stable id>'
   ```

   It is idempotent. Run it again with another stable id to bind another node to the same principal.
4. Point the Mac at it. `~/.config/skift/config.json` (every process reads it, including MCP servers a harness starts) belongs in dotfiles, next to `taskrc.sh`:

   ```json
   {"address": "http://skift.tail2023b7.ts.net"}
   ```

   `$SKIFT_ADDRESS` overrides it for one shell.
5. Verify. `skift project list` prints an empty list. `unauthenticated` means the Mac's node is not bound: re-run step 3 with its id.
6. Report back to Josh with the deploy commit, the health check, and the `skift project list` result.

`skift serve` applies migrations on start, so `skift admin migrate` is not part of setup. To run it explicitly:

```bash
ssh picklelab 'docker exec $(docker ps -qf label=com.docker.compose.project=skift -f label=com.docker.compose.service=skift) skift admin migrate'
```

The brined-almanac stack runs on the Mac, so skift should see it as the Mac's node and need no extra id. Unverified: that a container's traffic leaves the Mac under the Mac's tailnet identity (it should, since it egresses through the host's network). If brined-almanac gets `unauthenticated` while the CLI works, that is the thing to check.

## Status and logs

No `just` status recipe yet. By hand:

```bash
ssh picklelab 'sudo systemctl status skift.service --no-pager'
ssh picklelab 'docker logs --tail 50 $(docker ps -qf label=com.docker.compose.project=skift -f label=com.docker.compose.service=skift)'
curl -fsS http://skift.tail2023b7.ts.net/healthz     # from a node the policy lets in
```

Ready means the log says `database reachable; ready`.

## Rotating secrets

[docs/runbooks/rotate-skift.md](../../../docs/runbooks/rotate-skift.md). The Postgres password rotates with `just rotate-skift-db-password`, after a new value goes into the `Skift` item.

## Upgrading

Take the next release's `docker-compose.yaml` (`gh release download v<next> --repo steading-ai/skift -p docker-compose.yaml`), copy its two `image:` lines into `compose.yaml`, and `just deploy-skift`. The upstream file warns that a new PostgreSQL major cannot open the previous major's data directory: if the `postgres:` image's major changes, dump and restore (or `pg_upgrade`) first.
