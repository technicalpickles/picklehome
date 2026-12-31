# network/

Network diagnostic tooling for investigating ISP/CDN connectivity issues.

See `TOPOLOGY.md` for network layout, key IPs, channel plan, DNS config, and issue history.

## Running scripts

The preferred way to run scripts is via `just` (see `just --list`). Scripts can also be run
directly with `uv run --with <deps>`, useful when iterating on a script or running it on
a machine that doesn't have the full repo checked out.

Each script's docstring documents its exact `uv run --with ...` invocation.

### `just` tasks

| Script | `just` task | What it does |
|---|---|---|
| `isp_status.py` | `just network-status [zip]` | ISP + CDN/BGP health check |
| `wifi-diag.py` | `just wifi-diag [args]` | Client-side WiFi + connectivity diagnostic |
| `unifi_cli.py` | `just unifi <subcommand>` | UniFi CloudKey diagnostics (`just unifi --help` lists subcommands) |
| `bgw.py` | `just bgw <subcommand>` | AT&T BGW gateway diagnostics (fiber, broadband, trace, ping, nslookup) |
| `snapshot.py` | `just network-snapshot [args]` | Full network snapshot (BGW + USG + DNS + peering trace) |
| `resolve.py` | `just network-resolve <host> ...` | DNS comparison across resolvers |
| `profile.py` | `just network-profile <url> [args]` | Per-hostname latency/errors for a URL (spot slow CDNs) |

### Running directly (without `just`)

Every script also runs standalone via `uv run --with <deps>`, useful when iterating on a
script or running it on a machine without the full repo checked out. Each script's docstring
documents its exact invocation. Examples:

```bash
uv run --with requests --with playwright network/bgw.py fiber
uv run --with requests --with python-dotenv --with paramiko --with dnspython --with playwright network/snapshot.py --no-trace
uv run --with dnspython network/resolve.py <hostname> [<hostname> ...]
uv run --with playwright network/profile.py <url> --slow-ms 1000 --timeout 15
```

## Tailnet policy

`tailscale-policy.hujson` is the tailnet's live policy. Git is the source of truth and the admin console is locked: a pull request that touches the file runs its tests, and merging to `main` applies it (`.github/workflows/tailnet-policy.yml`). Merging changes real access at once. To undo a change, merge a revert.

It is default-deny. A tag names a trust zone ([ADR 0005](../docs/adr/0005-tailnet-tags-name-trust-zones.md)), tagged nodes reach only what a grant lists, and people (`autogroup:member`) reach every destination in their grant's list.

### Zones

The tags in use today. [ADR 0005](../docs/adr/0005-tailnet-tags-name-trust-zones.md) records why tags name trust zones, and its table is the set as decided then. Keep this one current.

| Zone | Tag | Nodes | May host | Outbound over the tailnet |
|---|---|---|---|---|
| Internal | `tag:homelab` | picklelab | Every `svc:*`, auto-approved | Its health checks only |
| Public-facing | `tag:ci`, `tag:webhost` | woodpecker sidecar, impressed-hosting | Their own public endpoint | None for the identity. Woodpecker's containers leave as picklelab, so they get `tag:homelab`'s grants. |
| Runs unvetted code | `tag:ci-agent`, `tag:devhost` | remote CI agents, dev VMs | `tag:devhost`: its `-dev` copies of the services. `tag:ci-agent`: nothing. | `tag:ci-agent` to the CI server's gRPC port. `tag:devhost` none. |
| Remote foothold | `tag:jumpbox` | seapickle | Nothing | None |
| Ephemeral cloud | `tag:cloud-claude` | Claude Code cloud sessions | Nothing, and people can't connect in | `tag:skift` on port 80 |
| App pair | `tag:thicket-bridge`, `tag:thicket-second-brain` | the two thicket nodes | Their own endpoint | Bridge to second-brain on 443 |
| Contained agent | `tag:mill` | the `mill-runner` VM on the Mac | Nothing, and people can't connect in | `tag:skift` on port 80 |

**Adding a service** (`svc:<name>`), before its first deploy:

1. In the policy, add it to the member grant (or your own devices can't reach it) and to the `deny` list of every tag's `tests` block that shouldn't reach it.
2. In the admin console, under [Services](https://login.tailscale.com/admin/services), define it with port 443 and tag it `tag:homelab`. The policy auto-approves picklelab as a host by that tag. The console lock covers the policy file only.


**Adding a tag:** add it to `tagOwners` and to the member grant, give it only the grants it needs, and write its `tests` block plus a deny entry for it in the other blocks. `tag:cloud-claude` and `tag:mill` are left out of the member list, so that a person's machine can't connect into a cloud session or mill's VM.

**Widening `tag:cloud-claude` or `tag:mill`:** each reaches skift on port 80 and nothing else, on purpose. One pull request changes all of these:

- the grant, and in the tag's own test block move the destination from `deny` to `accept`
- the two comments in the policy that say "skift only"
- the exact grant list in `tests/network/test_tailscale_policy.py` (`test_skift_only_tags_reach_skift_and_nothing_else`)
- its row under [Zones](#zones) and an entry in `CHANGELOG.md`

**Checking a change** before pushing:

```bash
uv run pytest tests/network                                           # reads the rules
just tailscale-policy-validate                                         # runs the policy's tests on Tailscale's side
```

`validate` applies nothing and needs `just dotenv` plus the sandbox off. `just tailscale-policy-fetch` copies the live policy over the file, to check for drift with `git diff`; it overwrites uncommitted edits.

Tests that need a person as their source use the placeholder `OWNER_LOGIN`, so the owner's login stays out of this public repo. CI and `validate` fill it in.

## Secrets

Scripts that talk to the CloudKey or Cloudflare require `.env` (generated via `just dotenv`):

- `UNIFI_API_KEY`: UniFi CloudKey API key (Network → Integrations)
- `CLOUDFLARE_RADAR_API_TOKEN`: Cloudflare dashboard → My Profile → API Tokens → `Account > Radar: Read`
- `UNIFI_ADMIN_USERNAME` / `UNIFI_ADMIN_PASSWORD`: needed for the SSH-based `just unifi usg dns` and `just unifi usg resolve`
