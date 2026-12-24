# 5. tailnet-tags-name-trust-zones

Date: 2026-11-11

## Status

Accepted. Applied to the live tailnet on 2026-12-07 (`network/tailscale-policy.hujson`). Review and rollout: `docs/plans/2026-11-11-tailnet-policy-review.md`.

## Context

The tailnet had one generic tag for anything server-shaped, `tag:server`. On 2026-11-11 a production WordPress host that serves the public web joined with it, the same tag as picklelab. Under a default-deny policy that box would have inherited every grant written for picklelab.

Renaming picklelab's tag raised the question of what "more trusted" should mean. picklelab is in the house, nothing on the internet can address it, and it hosts every service. The tempting reading is that a trusted box may reach more.

Two measurements on 2026-11-11 say otherwise.

- **Containers on picklelab reach the tailnet as picklelab.** A request from the host, from the `open-webui` container and from the `bugsink` container to a listener on another tailnet node all arrived from picklelab's tailnet address. Docker NATs container traffic through the host, and the host's tailnet identity goes with it.
- **So do the Woodpecker containers.** The Woodpecker server and local agent share the network namespace of the `ts-woodpecker` sidecar, which runs Tailscale in userspace mode and has no tunnel interface. A plain outbound socket from that namespace also arrived from picklelab's address, not from the `woodpecker` node's. The `tag:ci` identity governs who may connect in to Woodpecker. It does not govern what those containers connect out to.

So whatever picklelab's tag may reach, every container on picklelab may reach, including the one that answers the public internet through Funnel.

## Decision

A tag names a trust zone. Trust decides what a node may host and who may rely on it. It does not widen what the node may reach.

| Zone | Tag | Nodes | May host | Outbound over the tailnet |
|---|---|---|---|---|
| Internal | `tag:homelab` | picklelab | Every `svc:*`, auto-approved | Its health checks only |
| Public-facing | `tag:ci`, `tag:webhost` | woodpecker sidecar, impressed-hosting | Their own public endpoint | None for the identity. Woodpecker's containers leave as picklelab, so they get `tag:homelab`'s grants. |
| Runs unvetted code | `tag:ci-agent`, `tag:devhost` | remote CI agents, dev VMs | `tag:devhost`: its `-dev` copies of the services. `tag:ci-agent`: nothing. | `tag:ci-agent` to the CI server's gRPC port. `tag:devhost` none. |
| Remote foothold | `tag:jumpbox` | seapickle | Nothing | None |
| Ephemeral cloud (added 2026-12-22) | `tag:cloud-claude` | Claude Code cloud sessions | Nothing, and people can't connect in | `tag:skift` on port 80 |
| Contained agent (added 2026-12-24) | `tag:mill` | the `mill-runner` VM on the Mac | Nothing, and people can't connect in | `tag:skift` on port 80 |
| App pair | `tag:thicket-bridge`, `tag:thicket-second-brain` | the two thicket nodes | Their own endpoint | Bridge to second-brain on 443 |

Rules that follow:

- **`tag:server` is retired.** A generic tag gets reused for the next box that looks like a server. With no grants attached, a node that lands on it by habit gets nothing.
- **A new outbound grant for `tag:homelab` needs a named caller.** The two it has are for the `host-state` timer in `homelab/services/host-state/sites.conf`. Because every container on picklelab borrows the identity, each grant is also a grant to all of them.
- **A node the internet can reach gets its own tag,** even when it runs on trusted hardware. Location is not the axis. The woodpecker sidecar runs on picklelab and is public-facing.
- **A machine that acts for the owner stays a person.** kenny-chen is a VM on the laptop that runs operations the way the owner would, so it stays user-owned. It shares the laptop's hardware and so the laptop's trust. Off the laptop it would get its own tag with named grants.
- **The policy's `tests` block enforces this.** It is generated from one allow table: every tag is tested against every other zone and every service, so a grant added by accident fails the save. The tests are about tags, not machines. A node that has not been retagged is not covered.

## Consequences

- People still reach everything through the `autogroup:member` grant (since 2026-12-22 it lists each destination, to leave out `tag:cloud-claude`, and since 2026-12-24 `tag:mill`). The owner's devices become the one broad credential on the tailnet, and an untagged machine signed in as the owner counts as one of them.
- A tagged node that runs Tailscale SSH is reachable only through an SSH rule that names its tag. That rule has to be live before the node is tagged. seapickle is the only such node, and its retag cannot be undone remotely.
- Renaming means retagging picklelab and the services tagged `tag:server`. Add `tag:homelab` before removing `tag:server`: a service host that is briefly untagged fails with `service hosts must be tagged nodes`, which is what broke every service on 2026-09-17.
- The health-check grants let anything on picklelab open port 443 on four services. Taskwarrior `0b32e876-290b-4707-bbb7-2115b4607b00` wants CI unable to open a service socket. Tailnet policy alone cannot deliver that for CI steps that run on picklelab, because a grant cannot tell one process on a host from another. Closing it needs a host-level rule that stops container and `ci`-user traffic from leaving through the tailnet interface, or health checks that use loopback ports. Not decided here.
- Whether rootless-Docker CI step containers also leave as picklelab was not measured. Inferred yes, since rootless networking exits through the host's network stack.

## Alternatives considered

- **Keep `tag:server` and give the WordPress host a different tag.** Smaller change. It leaves the generic tag live for the next box to land on.
- **Trusted means broader outbound.** It reads naturally and it is wrong for this host. picklelab runs the largest number of containers on the tailnet, including an internet-facing one, and they all borrow its identity.
- **Compose a role tag with a zone tag** (`tag:server` plus `tag:home`). A node's access is the union of its tags' grants, so this works, and it is more machinery than twelve devices need.
- **`tag:labserver`.** It keeps the word "server", which is the word that got reused.
