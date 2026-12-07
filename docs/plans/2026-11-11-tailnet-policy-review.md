# Tailnet policy review

Point-in-time review of the tailnet's access policy, tags, keys and device
hygiene, taken 2026-11-11 from the live API with the read-only OAuth client.
Written as the criticism a reviewer would raise, then a draft fix and a plan
for checking the draft's assumptions before it goes live.

- Draft policy: [`network/tailscale-policy.draft.hujson`](../../network/tailscale-policy.draft.hujson). Not applied.
- Backlog: taskwarrior `0b32e876-290b-4707-bbb7-2115b4607b00` (move off the default allow-all).

## The headline

The policy is the default template with six tags added. Its first line still
reads `// Example/default ACLs for unrestricted connections.` and the default
grant is still live:

```json
{"src": ["*"], "dst": ["*"], "ip": ["*"]}
```

That grant makes the two scoped rules decorative. Both are already allowed by
the wildcard:

- `tag:ci-agent` to `tag:ci` on `tcp:9000`
- `tag:thicket-bridge` to `tag:thicket-second-brain:443`

Six tags, two scoped rules, no enforcement. It is a flat network with labels.

## Findings

### Access

| # | Finding | Why it matters |
|---|---|---|
| A1 | `woodpecker` (`tag:ci`) has Funnel and can reach every node and service. | The one internet-facing node has the whole tailnet behind it. The Woodpecker README is careful to put Funnel on a dedicated node instead of picklelab's identity; the policy then gives that node everything anyway. |
| A2 | `woodpecker-agent` (`tag:ci-agent`) has the same flat access. | It executes repo code. |
| A3 | Two reusable auth keys carry no tags ("thicket-second-brain dev", "thicket-bridge dev"). | A node joining with an untagged key joins as the owner. Device approval is off, so the key alone is enough. They expire 2026-12-10 and 2026-12-11. |
| A4 | Tailscale SSH covers personal devices only. The single rule is member to `autogroup:self`, root included. | Tagged nodes are not "self", so every server is reached by plain sshd over the wildcard. |
| A5 | The Woodpecker README says gRPC `:9000` is reachable "by tailnet members only". | True of Funnel (it is absent from `AllowFunnel`), but inside the tailnet every node can reach it. |
| A6 | `impressed-hosting`, a production WordPress host that serves the public web, carries `tag:server`, the same tag as picklelab. | Today the wildcard lets it reach every node. Under a default-deny policy it would still inherit every `tag:server` grant and could be auto-approved to host any `tag:server` service. A public web host is the likeliest box here to be compromised, so it gets its own tag. |
| A7 | Containers on picklelab reach the tailnet as picklelab. Measured: requests from the host, two ordinary containers and the Woodpecker sidecar's network namespace all arrived from picklelab's tailnet address. | The `tag:ci` identity limits who can connect in to Woodpecker, not what its containers connect out to. Whatever picklelab's tag may reach, the internet-facing Woodpecker server may reach. See ADR 0005. |

### Structure

| # | Finding | Why it matters |
|---|---|---|
| S1 | The policy is not in git. `aclsExternallyManagedOn` is false and it is edited by hand in the admin console. | The repo has an audit script, a rotation runbook and a checked-in `funnel.json`, and no copy of the rule set they depend on. |
| S2 | No `tests` block. The commented-out example is still there. | Nothing catches a rule that stops doing what it was meant to. Task `0b32e876` already says the move to default-deny "wants ACL tests". |
| S3 | `acls` and `grants` are both in use. | The legacy `acls` block sits at the bottom, after the commented tests, and is easy to miss. |
| S4 | Tags mix two schemes: roles (`server`, `ci`, `ci-agent`, `devhost`) and one project's two instances (`thicket-second-brain`, `thicket-bridge`). | Not wrong, but a reader has to work out which kind each tag is. |
| S5 | `tag:devhost` has no devices and no auth key. `homelab/devhost/new.sh` expects a key restricted to it. | Either the script has never been run for real or the key was revoked. |
| S6 | `seapickle` is an untagged Linux node owned by the user. `kenny-chen` is too, on purpose. | seapickle is "expiry disabled but untagged" by `network/tailscale_audit.py`'s own rules, and is untagged so the `autogroup:self` SSH rule covers it. kenny-chen is a VM on the laptop that runs operations the way the owner would, so it stays a person. The audit script calls it "unknown" and needs to learn that. |

### Services

| # | Finding | Why it matters |
|---|---|---|
| V1 | Ten services, three tagged (`openclaw`, `openwebui`, `taskchampion` carry `tag:server`). | The other seven cannot be targeted by tag. |
| V2 | `svc:brineworks-dev`, `svc:openclaw-dev` and `svc:openclaw-widgets-dev` are defined and nothing advertises them right now. | Withdrawn as a defect. They are the dev hosts' copies of the services (`HOMELAB_SERVICE_SUFFIX=-dev` in `homelab/hosts/dev-identity.env`), idle because no dev host is tagged and up. The first version of this review called them orphans and proposed deleting them. That was wrong. |
| V3 | No `autoApprovers`. | Every new service is a manual approval in the console. |

### Hygiene

| # | Finding |
|---|---|
| H1 | `joshs-macbook-pro` has been offline 130 days, its key expired 2026-09-17, it is on 1.98.2, and it is still in the tailnet. |
| H2 | Both iOS devices report the hostname `localhost`. |
| H3 | `thicket-second-brain` runs a dirty dev build (`1.102.3-dev20260906-…-dirty`). |
| H4 | Client versions span 1.98 to 1.104 with tailnet-wide auto-update on. |
| H5 | The OAuth client is `all:read` and never expires. `.env.template` and the rotation runbook describe it as Policy File read plus a few extras. |
| H6 | No webhooks. The 2026-09-17 key-expiry outage cost picklelab its tag, and nothing pushes a warning about the next expiry. |
| H7 | `CLAUDE.md` and `README.md` call seapickle a subnet router. `homelab/seapickle/README.md` says it deliberately is not one, and the live device advertises no routes. |
| H8 | Tailnet Lock is not enabled (found by tailsnitch, rated high). Left out of the proposal: it is separate from the policy and adds operational friction on a one-person tailnet. |
| H9 | HTTPS certificates publish machine names to Certificate Transparency logs (found by tailsnitch). |

### What holds up

- Tagged infra nodes have key expiry disabled, and the audit script flags the
  node that loses its tag.
- Funnel is on a dedicated node, and gRPC is kept out of `AllowFunnel`.
- CI keys are tagged per purpose (`tag:ci`, `tag:ci-agent`).
- One owner, so `autogroup:admin` owning every tag is fine.
- Services bind to loopback and are fronted by `tailscaled`.

## Draft policy

[`network/tailscale-policy.draft.hujson`](../../network/tailscale-policy.draft.hujson)
is default-deny. Tailscale policy is allow-only, so "deny" means no grant
matches.

| Change | Addresses |
|---|---|
| Wildcard replaced by `autogroup:member` to `*`. People reach everything; tagged nodes reach only what is listed. | A1, A2, A5 |
| `tag:ci`, `tag:webhost`, `tag:jumpbox`, `tag:devhost` and `tag:thicket-second-brain` get no outbound grants. | A1, S6 |
| The `acls` rule moves into `grants`. | S3 |
| An SSH rule for `tag:jumpbox`, `tag:devhost` and `tag:webhost`. | A4, S6 |
| New `tag:jumpbox` for seapickle; `tag:devhost` for dev VMs made by `homelab/devhost/new.sh`. kenny-chen stays user-owned. | S5, S6 |
| New `tag:webhost` for impressed-hosting, with no outbound grants. | A6 |
| `tag:server` retired; picklelab becomes `tag:homelab`. Tags name trust zones (ADR 0005). | A6, A7 |
| `tag:homelab` has a deny test for every other zone. | A7 |
| `tag:homelab` may reach only its health-check targets (found by the flow inventory). | keeps `host-state` working |
| `autoApprovers.services`: `tag:homelab` for the production services, `tag:devhost` for the three `-dev` services. | V3 |
| A generated `tests` block: every tag against every other zone and every service. 8 sources, 7 accept and 143 deny assertions. | S2 |

Not in the draft, because they are console or key actions and not policy:
revoking the untagged keys (A3), removing the dead MacBook Pro (H1), tagging
the production services (V1), and adding expiry webhooks (H6).

What the draft does not do: keep CI steps that run on picklelab away from the
four health-checked services. See A7 and the open item below.

### Rollout

1. `revoke-untagged-keys`: revoke the two untagged reusable keys. Independent of everything else.
2. `policy-in-git`: commit the live policy as-is, so the diff to the draft is reviewable. Git is a copy at this point, not the source of truth.
3. `prep-live-policy`: add to the live policy, removing nothing: the new tags in `tagOwners` (`tag:homelab`, `tag:webhost`, `tag:jumpbox`), the SSH rule for tagged machines, and `autoApprovers`. The wildcard stays, so no access changes. Save it with an `sshTests` entry asserting the laptop reaches `tag:jumpbox` in check mode. **This must land before seapickle is tagged** (see below).
4. `flow-inventory`: record what tagged nodes actually connect to, over a longer window than the first pass.
5. `tag-services`: add `tag:homelab` to picklelab before removing `tag:server`, so the host is never untagged. Tag the seven production services `tag:homelab`. Leave the three `-dev` services to the dev hosts.
6. `tag-stragglers`: move impressed-hosting from `tag:server` to `tag:webhost` (it uses plain sshd; swapping one tag for another works from the console). Tag seapickle last, only after step 3, and confirm `ssh seapickle` works straight afterwards. After this nothing carries `tag:server`.
7. `apply-default-deny`: save the draft with its tests in the console, then run the post-apply checks. Console revert is the rollback. Applied 2026-12-07; results in "Post-apply checks" below.
8. `gitops-cutover`: once it has held, apply from git with `gitops-pusher` and a `policy_file` client, and turn on "prevent edits in the admin console". Steps in "GitOps cutover" below.
9. `cleanup`: the dead device, the sidecar template in `homelab/services/README.md` that still advertises `tag:server`, and the docs drift in H7.

### Post-apply checks

Run 2026-12-07, right after the draft was saved in the console.

| Check | Result |
|---|---|
| Live policy vs the draft | Same apart from the console's formatting. The live copy is committed as `tailscale-policy.hujson`. |
| Laptop to the seven services | Same root codes as before tagging (brineworks 404, bugsink 302, nikke 200, openclaw 403, openclaw-widgets 404, openwebui 200, taskchampion 200), woodpecker 200. |
| `host-state` health checks from picklelab | All five pass (brineworks `/health` 200, taskchampion 200, bugsink 302, openwebui 200, woodpecker `/healthz` 204). |
| picklelab to nikke and openclaw | Still 200 and 403, though the draft grants neither. A host reaching its own Service is not policy-gated, so the deploy-script warnings predicted above do not happen. |
| Funnel ingress | A GitHub webhook ping to Woodpecker returned 200. Ingress needs no grant, as the client code suggested. |
| Remote agent to `woodpecker:9000` | Open. |
| Remote agent to picklelab:22 and `svc:brineworks` | Blocked. Its packets leave the VM through the laptop (OrbStack NAT), but they do not inherit the laptop's access. The borrowed-identity worry is unfounded. |
| `ssh seapickle` and `ssh impressed-hosting` | Both work, checked by the owner from a phone on the tailnet (an untagged member device, like the laptop). seapickle went through the tagged-node `check` rule, so the lockout risk is closed. |
| Thicket bridge to second-brain | 200 for `/.well-known/agent-card.json` at `thicket-second-brain:443`, fetched from inside the bridge container (`dev-vm-second-brain-bridge-1`, which shares the `tag:thicket-bridge` sidecar's netns). Checked 2026-12-07. |
| Full Woodpecker run | claudeofhours pipeline 8 (a rerun of #6) passed clone and test on 2026-12-07. The rerun before it, #7, failed in clone: the first fetch from GitHub worked, then a lazy blob fetch to github.com timed out after 300s. That is internet egress, which the policy does not touch, and #8 passed with nothing changed. |

### GitOps cutover

Prepared 2026-12-07, not yet run. `.github/workflows/tailnet-policy.yml` runs
`gitops-acl-action` (which wraps `gitops-pusher`): `test` on pull requests
that touch `network/tailscale-policy.hujson`, `apply` on a push to main. It
does nothing until the repo variable `TAILNET_GITOPS` is `true`.

It authenticates with Tailscale federated identities (GitHub OIDC), so the
repo stores no Tailscale secret. It renders `OWNER_LOGIN` with
`tailscale_policy.py render --owner`, using the login from the
`TAILNET_OWNER_LOGIN` secret, because it has no OAuth client to look the
login up with.

Run these after `apply-default-deny` has held:

1. Promote the draft. `just tailscale-policy-fetch` turns the live copy into
   the applied draft. Delete `tailscale-policy.draft.hujson` and remove it from
   the `validate` default and from `test_committed_policies_carry_no_login`. Done 2026-12-07.
2. In the admin console, under Trust credentials, add two OpenID Connect
   identities with issuer `https://token.actions.githubusercontent.com`:
   - test: subject `repo:technicalpickles/picklehome:pull_request`, scope `policy_file:read`
   - apply: subject `repo:technicalpickles/picklehome:ref:refs/heads/main`, scope `policy_file`
3. In the GitHub repo settings, add the variables `TS_GITOPS_TEST_CLIENT_ID`,
   `TS_GITOPS_TEST_AUDIENCE`, `TS_GITOPS_APPLY_CLIENT_ID` and
   `TS_GITOPS_APPLY_AUDIENCE`, the secret `TAILNET_OWNER_LOGIN`, and then
   `TAILNET_GITOPS=true`.
4. Open a pull request with a comment-only change to the policy file. The
   `test` job must pass. Unverified so far: `tailnet: "-"` (the API's alias
   for the caller's tailnet) working through `gitops-pusher`.
5. Merge it. The `apply` job must pass, and a fetch afterwards must show no
   diff apart from whitespace.
6. Turn on "prevent edits in the admin console".

Rollback under GitOps is a revert commit on main. Console revert is gone
from this point on.

**The seapickle lockout.** An earlier version of this rollout tagged seapickle
before the new policy was applied. That would have locked it out:

- seapickle is the only node running Tailscale SSH (`tailscale status --json`
  shows SSH host keys for it alone).
- Tailscale SSH takes over port 22 on the tailnet address, so sshd is no fallback.
- The live policy's only SSH rule targets `autogroup:self`. A tagged node is
  not "self".
- Removing all tags needs a re-auth on the node, and the node is at another site.

The validator shows the gap: the live policy plus a `tag:jumpbox` tag owner
fails an `sshTests` assertion with `want: "check" got: "deny"`, and passes once
the SSH rule is added. No other node can rehearse it, because no other node runs Tailscale SSH.

### Decided: kenny-chen stays a person

kenny-chen is a VM on the laptop. It is used for dev work, and it runs
operations (deploys, SSH to picklelab) the way the owner would. A tag with no
outbound grants would break that, so it stays user-owned and reaches what the
owner reaches through the `autogroup:member` grant.

It runs on the laptop's hardware, so it already shares the laptop's trust.
If it moves off the laptop, or its work narrows to a known list, give it its
own tag with named grants (ADR 0005).

### Open: CI steps and the health-check grants

Taskwarrior `0b32e876` wants CI unable to open a service socket. The health-check
grants let `tag:homelab` open port 443 on four services, and A7 means anything
running on picklelab leaves with that identity. A grant cannot tell one process
on a host from another, so the policy alone does not close this for CI steps
that run on picklelab. Two ways to close it, neither decided:

- A host firewall rule that stops container and `ci`-user traffic from leaving
  through the tailnet interface. This fixes the borrowed identity at its source.
- Point `host-state` at loopback ports and drop the service grants. Simpler, but
  the checks stop covering the Tailscale Services path.

Whether rootless-Docker CI step containers also leave as picklelab was not
measured. Inferred yes.

Related, and also not settled:

- **The remote CI agent may borrow the owner's identity.** `woodpecker-agent`
  is a VM on the laptop. Once default-deny removes its routes to other nodes,
  its traffic to tailnet addresses may leave through the laptop, which is a
  person and reaches everything. Unproven. Check after applying, with one
  request from inside that VM to a service.
- **Two deploy scripts will warn.** `homelab/services/openclaw/deploy.sh` and
  `homelab/services/nikke/deploy.sh` curl their own service URL from picklelab.
  The draft denies both, so each deploy prints its "Tailscale endpoint" warning.
  Non-fatal. Whether a host reaching its own service is policy-gated at all is
  undocumented, so this may not happen.
- **Fork pull requests.** `docs/plans/2026-06-18-woodpecker-ci-design.md` still
  lists confirming that fork-PR pipelines need approval as an open item. With
  A7, a pipeline an outsider can trigger runs with picklelab's identity.

## Checking the assumptions

The draft rests on assumptions about Tailscale's behavior and about what this
tailnet's nodes actually do. Three kinds of check, which can run in parallel.

### Already checked

Run 2026-11-11 against `POST /api/v2/tailnet/-/acl/validate`, which evaluates
a candidate policy and its tests without applying it. It works with the
existing `all:read` client.

Rows that mention `tag:server` record runs against earlier drafts, before the
tag was renamed `tag:homelab`. The current draft was re-validated after every
change, and the last four rows are from the current draft.

| Claim | Result |
|---|---|
| The draft parses and all its tests pass. | Pass. |
| The validator really runs tests. | Confirmed with a negative control: a test asserting `tag:ci` can reach `tag:server:443` came back `want: Accept, got: Drop`. |
| `svc:<name>:443` works as a test destination. | Confirmed, with its own negative control. |
| A service is a separate destination from its host. | Confirmed: with `tag:jumpbox` granted `*` on `tag:server`, `tag:server:22` was accepted and `svc:brineworks:443` was still denied. |
| `dst: ["*"]` covers services. | Confirmed. |
| `svc:<name>` works as a grant destination, scoped to one service. | Confirmed: granted `svc:brineworks`, `svc:bugsink` stayed denied. |
| Under the draft, the owner still reaches everything (`exp-owner-tests`). | Pass. With the owner login as `src`, accepted: `tag:server:22`, `tag:ci:443`, `tag:ci:9000`, `tag:jumpbox:22`, `tag:devhost:22`, `tag:thicket-second-brain:443`, and `svc:brineworks`, `svc:openclaw`, `svc:taskchampion`, `svc:bugsink` on 443. |
| A test `src` can be an autogroup. | No. `autogroup:member` is rejected with `unknown user or host`. A test source has to be a login or a tag, so the owner test lives in the console copy only. |
| The draft's deny tests describe real exposure today (`exp-live-vs-draft`). | Confirmed, and re-run against the current draft: the live policy violates all 143 deny assertions, every one `want: Drop, got: Accept`. An earlier draft had 16 and all 16 failed. |
| The tests catch a widened grant. | Confirmed with four controls: `tag:thicket-second-brain` to `*` (19 violations), `tag:ci` to `svc:nikke`, `tag:webhost` to picklelab's SSH, and `tag:homelab` to `svc:openclaw-dev` (one each). An independent review had shown the earlier, sampled tests let all of these through. |
| The tests catch a removed grant. | Confirmed: dropping the `svc:taskchampion` health grant fails its accept assertion. |
| The SSH rule is what keeps a tagged jump box reachable. | Confirmed with `sshTests`: without the rule, `want: "check" got: "deny"`. With it, pass. |

What the tests cannot show. They are symbolic over tags, so a pass says
nothing about a machine that has not been retagged. Four of the eight test
sources (`tag:homelab`, `tag:webhost`, `tag:jumpbox`, `tag:devhost`) are on no
device yet. Until seapickle is tagged it counts as a person and reaches
everything, with every test green.

### Flow inventory, first pass

Run 2026-11-11, read-only: per-peer byte counters from `tailscale status --json`
on each node that has a CLI. A pair with zero bytes has not talked since that
node's `tailscaled` last started.

| Node | Peers with traffic | Verdict |
|---|---|---|
| picklelab (`tag:server`) | the laptop, and `woodpecker` (`tag:ci`) | **Undocumented flow.** The `host-state` timer curls `woodpecker…/healthz` and four service health URLs every 5 minutes (`homelab/services/host-state/sites.conf`). The draft would have broken it. |
| woodpecker sidecar (`tag:ci`) | picklelab, `woodpecker-agent` | Same health check seen from the other side, plus the expected agent connection. |
| woodpecker-agent (`tag:ci-agent`) | `woodpecker` only | As drafted. |
| kenny-chen | none | Nothing to allow. |
| the laptop | picklelab, `impressed-hosting` | People reach everything. |

The draft now carries two grants for the health checks, `tag:homelab` to
`tag:ci` on 443 and `tag:homelab` to the four checked services on 443, with
tests for both. It still validates.

Limits of this pass:

- **Short window.** picklelab's `tailscaled` restarted 2026-11-10, so its
  counters cover about 28 hours. The woodpecker sidecar started 2026-11-11
  00:33 UTC, about 17 hours. A weekly job would not show. Repeat before applying.
- **Pairs, not ports or direction.** The health check was identified from the
  repo, not from the counters.
- **The thicket nodes have no CLI.** They are tsnet processes
  (`thicket-netd`). No other node shows traffic with either, so the only
  unobserved pair is the bridge and second-brain themselves.

### Flow inventory, second pass

Run 2026-12-07, same method. The window is about 14 days on the nodes that
matter: picklelab's `tailscaled` and the woodpecker sidecar both started
2026-11-23 00:4x UTC. The agent VM's `tailscaled` started 2026-12-05 19:02 UTC,
so it covers two days.

| Node | Peers with traffic | Verdict |
|---|---|---|
| picklelab (`tag:homelab`) | the laptop, `woodpecker` (`tag:ci`) | Same as the first pass. Nothing new. |
| woodpecker sidecar (`tag:ci`) | picklelab, `woodpecker-agent` | Same as the first pass. |
| woodpecker-agent (`tag:ci-agent`) | `woodpecker` only | As drafted. |
| kenny-chen | none | Nothing to allow. |
| the laptop | picklelab | People reach everything. |

No pair outside the draft's grants showed up in two weeks, so a weekly job
would have appeared by now. The draft (with `tag:skift` added 2026-12-06)
still validates. The limits from the first pass still apply: pairs only, no
ports, and the thicket tsnet nodes have no CLI.

New since the review started: a twelfth device, `impressed-hosting`, joined at
17:10 UTC with `tag:server`. It is a production box running WordPress hosting.
See A6: it should not share picklelab's tag.

### Docs

Read 2026-11-11 from tailscale.com docs, the API spec and the client source.
"Unclear" means the docs do not say, so it stays an experiment.

| Slug | Verdict | What it means here |
|---|---|---|
| `docs-funnel-ingress` | Unclear | The Funnel docs list the `funnel` nodeAttr as the only policy requirement and never mention grants. The client accepts ingress from peers holding an ingress capability, which points to no grant being needed. Not documented, so it is the first post-apply check. |
| `docs-member-scope` | Settled by experiment | The docs do not say whether the owner counts as a member. The owner-login test above passed with the member grant as the only matching rule, so it does. `*` covers tailnet addresses and approved subnet routes, not `autogroup:internet`; no node here is an exit node, so nothing changes. |
| `docs-autoapprove-services` | Settled | A `tag:` key matches only services carrying that tag. No service carries `tag:homelab` yet (three carry `tag:server`), so the production services need tagging before that entry does anything. A named service is `"svc:<name>": ["tag:devhost"]`, which is how the draft covers the `-dev` services. |
| `docs-ssh-tagged-dst` | Settled | `check` mode with a user source and tagged destination is the docs' own example. The node must run `tailscale set --ssh`. SSH needs both the `ssh` rule and network access on port 22. Running `tailscale set --ssh` hangs existing SSH sessions to the node's tailnet address. |
| `docs-retag-in-place` | Settled, with a catch | An admin can tag a user-owned node from the console with no re-auth. It removes the user identity. Key expiry does not change on that path, so kenny-chen needs expiry disabled by hand. Removing all tags needs a re-auth on the node itself, so tagging seapickle cannot be undone remotely. |
| `docs-test-src` | Settled | A test source is a login, group, tag or host. Autogroups are not supported (open feature request, tailscale/tailscale#4416). `svc:<name>:<port>` is a documented destination. One `tests` section covers both `acls` and `grants`. |
| `docs-service-host-grants` | Partly | A service host must be a tagged node. Only the client-to-`svc:` grant is documented; nothing says the host needs one. Nothing covers a host reaching its own service by hostname. Services on picklelab use loopback, per the config sweep. |
| `docs-gitops` | Settled | Validating needs `policy_file:read`; applying needs `policy_file`. `gitops-pusher` (`go install tailscale.com/cmd/gitops-pusher@latest`) runs `test` and `apply` from any CI and sends `If-Match` itself; pass `--github-syntax=false` outside GitHub Actions. "Prevent edits in the admin console" is a soft lock that admins can override. |

Two things change the rollout:

- **Console revert goes away under GitOps.** The console can revert the policy
  to an earlier version (history kept 90 days), but not once GitOps is on. So
  `apply-default-deny` happens by hand in the console first, where one click
  undoes it, and git becomes the source of truth after it has held.
- **seapickle's retag is one-way from here**, and it is the one node that
  depends on the new SSH rule. The rule goes live first (`prep-live-policy`).

### Experiments

| Slug | Experiment | Needs |
|---|---|---|
| `exp-flow-inventory` | Done: first pass 2026-11-11, second pass 2026-12-07 over about 14 days (above). No flow outside the draft. Original plan: on picklelab, the woodpecker sidecar and the thicket nodes, log outbound connections on the tailnet interface for a few days. Anything not in the draft's grants is a flow that would break. Network flow logs are off, so this is done on the nodes. | SSH to each node. |
| `exp-config-sweep` | Grep compose files, units and `.env.template` for tailnet hostnames and `100.x` addresses used node-to-node. First pass found only Woodpecker's own hostname. | Read-only. |
| `exp-apply-window` | Apply the draft, then: push a commit and confirm a pipeline starts (Funnel and the agent grant), load each service from the laptop and phone, SSH to picklelab and seapickle, confirm the thicket bridge still answers. Revert from the console's policy history if anything fails. | Josh present. |

## Prior art

Surveyed 2026-11-11. Only items whose pages were opened are listed.

| Tool | What it does | Covers this review? |
|---|---|---|
| [tailsnitch](https://github.com/Adversis/tailsnitch) | Go auditor with 57 checks: default allow-all, broad `tagOwners`, reusable and long-lived keys, stale devices, tagged devices with key expiry, Funnel and subnet routers. Read-only unless `--fix`. | The closest match. Worth running against this tailnet before building anything. Nothing seen on grants, `svc:`, or a missing `tests` block. |
| [tailscale/tailscale-skill](https://github.com/tailscale/tailscale-skill) | Tailscale's own Agent Skills repo (alpha). Reference docs for grants, tags, CLI, API, Serve and Funnel. | Knowledge only. No audit or validation workflow. |
| [gitops-acl-action](https://github.com/tailscale/gitops-acl-action) and `gitops-pusher` | Runs the policy's `tests` and applies it from CI. | Covers `gitops-cutover`. |
| [tailscale-network-topology-mapper](https://github.com/SimplyMinimal/tailscale-network-topology-mapper) | Renders a policy as an interactive access map. Handles grants and legacy `acls`. | Overlaps the reachability grid. No `svc:` support seen. |
| MCP servers ([HexSleeves](https://github.com/HexSleeves/tailscale-mcp), [r167](https://github.com/r167/tailscale-mcp)) | Devices, routes, status. One exposes a read-only `get_acl`. | No policy analysis. |
| Admin console | Visual editor with a Tests tab, and a "preview rules" view of what a user can reach under a candidate policy. | The preview is also an API: `POST /tailnet/-/acl/preview?type=user\|ipport&previewFor=<login or ip:port>` with a candidate policy as the body returns the matching rules and their line numbers (verified 2026-11-11). It explains a match; the `tests` and `sshTests` blocks are what assert one. |

Not found anywhere: decorative-rule detection, measuring exposure by running
deny tests against the live policy, a check for untagged reusable keys,
orphaned-service detection, or any audit that understands `svc:`.

### tailsnitch against this tailnet

Built from source at commit `6067943` after reading it, and run read-only on
2026-11-11 with the `all:read` client. 24 findings: 5 high, 7 medium, 5 low,
7 info.

| Result | Detail |
|---|---|
| Agrees with this review | Funnel on `tag:ci`, no tests, every tag reaching every device (ACL-011, which also notes which tags a reusable key can assign), reusable keys, the stale MacBook Pro, outdated clients, device approval off, no webhooks, seapickle's disabled expiry. |
| Found what this review missed | Tailnet Lock is not enabled (DEV-010, high). HTTPS certificates publish machine names to Certificate Transparency logs (NET-004). Device key expiry is 180 days. CI auth keys are reusable but not ephemeral (AUTH-004). |
| False negative | ACL-001, its critical "default allow all" check, passed. The wildcard loop in `pkg/auditor/acl.go` walks the legacy `acls` rules only and never looks at `grants`, where this policy's wildcard lives. ACL-011 catches the effect for tags. |
| Missed | ACL-009 passed although `acls` and `grants` are both present. Nothing on services: the untagged ones went unnoticed. |
| Disagrees on purpose | DEV-001 rates tagged devices with key expiry disabled as high. That is this tailnet's convention, per `network/tailscale_audit.py`. |

Tailnet Lock and the CT-log names are H8 and H9 in the hygiene table above.

## For the tailscale skill

Things this review turned up that the `tailscale-cli` skill does not say yet.
Wording for the public plugin should stay generic, with no names from this
tailnet.

| Capture | Detail |
|---|---|
| The validate endpoint | `POST /tailnet/-/acl/validate` with the candidate policy as the body checks syntax and runs `tests` without applying. A read-only client can call it. |
| Validate returns 200 on failure | The HTTP status is 200 either way. `{}` is a pass; a `message` and `data` body is a failure. Check the body. |
| Use a negative control | Flip one test to an assertion that must fail and confirm the failure shows up, before trusting a clean pass. |
| Test sources | A test `src` must be a login or a tag. An autogroup is rejected with `unknown user or host`, and that one bad entry makes every test in the file report the error. |
| Measure exposure before changing anything | Validate the live policy with deny tests added. Each `want: Drop, got: Accept` is a path the current policy leaves open, with no change made. |
| Services are their own destination | A grant to the host's tag does not open the services it hosts, and a deny test on the host's tag says nothing about them. `*` does cover services. |
| `svc:<name>` in grants and tests | Works as a grant `dst` and as `svc:<name>:<port>` in a test. |
| Read-only API beyond the policy | With an all-read client: `devices?fields=all`, `keys?all=true`, `vip-services`, `settings`, `dns/*`, `webhooks`. The log-stream config returns 403. |
| Auth key caps | In `keys`, a key whose `capabilities.devices.create` has no `tags` joins nodes as the creating user. Reusable plus untagged plus device approval off is a join ticket. |
| Orphaned services | Compare `vip-services` with the service addresses in each host's routes; a defined service that no host advertises may be dead config, or a service whose host is down. This review got that wrong once: check who is meant to host it before deleting. |
| Auto-approving services | In `autoApprovers.services`, a `tag:` key matches services carrying that tag, not services hosted by nodes with it. Only the Services page documents this; the policy syntax reference has no `services` subsection. |
| Tailscale SSH needs two rules | The `ssh` rule and network access on port 22. Under default-deny a correct `ssh` rule alone still fails. |
| Tagging a user-owned node | Works from the console with no re-auth and removes the user identity. Key expiry is left as it was. Removing all tags needs a re-auth on the node, so it is one-way for a remote box. |
| Funnel under default-deny | The docs name only the `funnel` nodeAttr. Whether ingress needs a grant is undocumented; verify after a policy change. |
| Containers borrow the host's tailnet identity | Docker NATs container traffic through the host, so it arrives from the host's tailnet address and gets the host's grants. This includes containers sharing the network namespace of a userspace-mode Tailscale sidecar: the sidecar's identity covers inbound only. Check with one request to a listener on another node and read the source address. |
| Trust is inbound | A trusted tag should say what a node may host and who may rely on it. Keep its outbound grants minimal, because everything on that host shares them. |
| Managing the policy from git | `gitops-pusher test|apply` works from any CI. `policy_file:read` validates, `policy_file` applies. Console revert is unavailable under GitOps. |
| A review checklist | The finding groups above (wildcard, legacy `acls`, tests, tag use, key caps, service tags, stale devices, version spread) work as a repeatable audit, possibly its own skill. |
| Correction | The skill's ACL reference says the OAuth client needs Policy File read. Note that validate works on the same client. |
