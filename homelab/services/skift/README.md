# skift

[skift](https://skift.stead.ing) (`steading-ai/skift`, v0.5.2) is a Go service over PostgreSQL that holds Josh's personal backlog (replacing taskwarrior). Callers are the Mac's `skift` CLI and the brined-almanac compose stack that runs on the Mac. Deploy docs: <https://skift.stead.ing/docs/deploying/>.

Status: drafted on branch `skift-service`, not deployed. Nothing below has run on picklelab.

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

- Nothing is reachable at `localhost` on picklelab. `deploy.sh` checks health over the tailnet, so picklelab itself needs a grant to reach the node (see "Tailnet policy").
- Do not mount skift's unix socket onto the host. skift maps a socket caller by uid, and a uid does not survive leaving the container. The socket is only for `docker exec ... skift ...`, which acts as uid 65532.
- Every caller needs its own node bound to a principal (`--tailscale-node`, below). A caller without one gets `unauthenticated`.

## What's in this directory

| File | Purpose |
|------|---------|
| `compose.yaml` | The release's compose file (skift + `postgres:18`, both pinned by digest), adapted. Header comment lists every change from upstream |
| `compose.picklelab.yaml` | Bind mounts under `/srv/data/skift/` |
| `deploy.sh` | Op-run template, data dirs and ownership, systemd, health over the tailnet |
| `skift.service` | Wraps `docker compose up -d` in `op run` |
| `skift-snapshot.service`, `.timer`, `snapshot.sh` | Nightly `skift admin snapshot` at 02:30 |
| `.env.vars` | `SKIFT_POSTGRES_PASSWORD`, `SKIFT_TS_AUTHKEY` |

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

Restore: `skift admin restore --clean <snapshot>` with the service stopped; see the [restore section of the deploy docs](https://skift.stead.ing/docs/deploying/#restore-a-snapshot). Unverified here: nobody has restored one on this setup.

Run one by hand: `ssh picklelab sudo systemctl start skift-snapshot.service`, then `ls /srv/data/skift/snapshots`.

## One-time steps for Josh

Order matters. Steps 1 to 3 come before the branch merges.

### 1. Tailnet policy

The tailnet policy lives in `network/tailscale-policy.hujson`, a copy of the live policy that the admin console still owns. skift's additions are on the `tailnet-policy-review` branch, which passes `just tailscale-policy-validate`:

- `tag:skift` in `tagOwners`, so the auth key in step 2 can carry it.
- A grant from `tag:homelab` (picklelab) to `tag:skift` on `tcp:80`, for `deploy.sh`'s health check, with an accept test.

Save that branch's `network/tailscale-policy.hujson` in the admin console at `https://login.tailscale.com/admin/acls` (`just tailscale-policy-render | pbcopy` from that branch fills in the owner placeholder). The live wildcard grant (`*` to `*`) still lets every node in, so the new grant changes nothing until default-deny lands; it's the one that keeps the health check working after.

The Mac needs no grant of its own. It's untagged, so it reaches skift under the wildcard today and under the draft's `autogroup:member` grant later. Port 80 is skift's default tailnet port; native MCP over TLS (443) is off and not enabled here.

### 2. Auth key

Admin console, Settings, Keys: generate an auth key with tag `tag:skift`, non-ephemeral. It is used once, on the node's first start. Needs `tag:skift` from step 1 to exist first. It goes in the `Skift` item as `ts_authkey` (step 3).

### 3. 1Password item (before merging)

`.env.template` references the item, and `op inject` fails on a missing one, which breaks `just dotenv` for every module. Create it first.

Item `Skift` in the `picklehome` vault:

| Field | Value |
|---|---|
| `host` | `skift.tail2023b7.ts.net` |
| `postgres_password` | `openssl rand -hex 32` |
| `ts_authkey` | Tailscale auth key from step 2 |

### 4. Deploy

```bash
just dotenv        # optional: pulls SKIFT_HOST to the Mac's .env
just deploy-skift
```

Needs a clean `main` matching `origin/main`, so merge first. First start enrols the node as `skift` and applies migrations. If the MagicDNS name comes out as `skift-1`, an old device already held `skift`: rename the machine in Tailscale Machines (names do not self-correct).

### 5. Migrate and bootstrap

`skift serve` applies migrations on start, so `skift admin migrate` is not needed on this deploy. To run it explicitly:

```bash
ssh picklelab 'docker exec $(docker ps -qf label=com.docker.compose.project=skift -f label=com.docker.compose.service=skift) skift admin migrate'
```

Bootstrap creates the organization and Josh's principal, and binds the Mac's node to it. On the Mac:

```bash
tailscale status --json | jq -r .Self.ID     # the stable node id
```

Then on picklelab (65532 is the uid the service runs as; `DATABASE_URL` is already in the container's env):

```bash
ssh picklelab 'docker exec $(docker ps -qf label=com.docker.compose.project=skift -f label=com.docker.compose.service=skift) skift admin bootstrap 65532 <organization> --tailscale-node <stable id>'
```

It is idempotent. Run it again with another stable id to bind another node to the same principal. The brined-almanac stack runs on the Mac, so it should be seen as the Mac's node and need no extra id. Unverified: that a container's traffic leaves the Mac under the Mac's tailnet identity (it should, since it egresses through the host's network). If brined-almanac gets `unauthenticated` while the CLI works, that is the thing to check.

### 6. Point the Mac at it

`~/.config/skift/config.json` (every process reads it, including MCP servers a harness starts):

```json
{"address": "http://skift.tail2023b7.ts.net"}
```

`$SKIFT_ADDRESS` overrides it for one shell. Then `skift project list` should print an empty list. `unauthenticated` means the Mac's node is not bound: re-run bootstrap with its id. This file belongs in dotfiles (like `taskrc.sh` does for taskwarrior); not done here.

## Status and logs

No `just` status recipe yet. By hand:

```bash
ssh picklelab 'sudo systemctl status skift.service --no-pager'
ssh picklelab 'docker logs --tail 50 $(docker ps -qf label=com.docker.compose.project=skift -f label=com.docker.compose.service=skift)'
curl -fsS http://skift.tail2023b7.ts.net/healthz     # from a node the policy lets in
```

Ready means the log says `database reachable; ready`.

## Upgrading

Take the next release's `docker-compose.yaml` (`gh release download v<next> --repo steading-ai/skift -p docker-compose.yaml`), copy its two `image:` lines into `compose.yaml`, and `just deploy-skift`. The upstream file warns that a new PostgreSQL major cannot open the previous major's data directory: if the `postgres:` image's major changes, dump and restore (or `pg_upgrade`) first.
