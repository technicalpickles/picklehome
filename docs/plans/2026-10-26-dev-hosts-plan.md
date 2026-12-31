# picklehome dev hosts implementation plan

**Goal:** an OrbStack machine that every `just deploy-<service>` recipe targets unmodified, cloned from a golden machine, with picklelab's deploy path provably unchanged.

**Architecture:** host identity moves from literals in `deploy.sh` into a per-host env file read by one sourced helper. `scripts/service-env` gains a per-host overlay so one `.env.template` serves every host. A `deploy-preflight` script owns the Mac-side guards for both deploy recipes. Golden, new, rm and ls are shell scripts under `homelab/devhost/` with `just` wrappers.

**Tech Stack:** bash, just, OrbStack `orb` CLI, 1Password `op`, Tailscale, pytest with stub executables on `PATH` (the pattern in `tests/homelab/test_wait_for_health.py`).

**Spec:** `docs/plans/2026-10-26-dev-hosts.md`. Its "Refinements from planning" section records four small changes this plan makes to it.

## Global constraints

- picklelab's behavior is unchanged. Proof is `homelab/scripts/host-snapshot.sh` output before and after, with an empty diff (devhost-identity, devhost-env-overlay, devhost-source-refs).
- Every `deploy.sh` that reads a `HOMELAB_*` variable sources `homelab/scripts/host-identity.sh` right after `deploy-lock.sh`, and references the variables as `${VAR?}` so a script that forgot to source fails instead of serving a prod name from a dev box.
- Dev hosts are OrbStack machines with `isolated`, `isolate_network` and `forward_ssh_agent` all `true` and no `mounts`.
- Prod identity files are committed under `homelab/hosts/`. Dev identity files are generated under `homelab/hosts/local/`, which is gitignored, and copied to `/etc/opt/homelab/host.env` on the box.
- The two token file paths `/etc/opt/homelab/op-token-picklehome` and `/etc/opt/homelab/op-token-pickleclaw` stay. On a dev host both hold the dev service-account token.
- No em dashes, no `op:` scheme spelled out in comments (`op inject` parses comments).
- Commit after every task with a message file and `git commit -F`, scoped to the task's paths.

## Review focus

1. A host whose `hostname -s` has no identity file anywhere must fail the deploy with exit 78 naming both paths it looked at, never default to prod. Pinned by `test_missing_identity_exits_78` in devhost-identity.
2. A `deploy.sh` that reads `HOMELAB_SERVICE_SUFFIX` without sourcing the helper must fail under `set -u`, not serve `svc:openclaw` from a dev box. Pinned by `test_every_deploy_sh_that_uses_identity_sources_it` in devhost-identity.
3. `just deploy-openclaw host=picklelab.tail2023b7.ts.net` must get prod rules through the alias list, and an unknown host must be refused, not treated as dev. Pinned by `test_alias_resolves_to_prod` and `test_unknown_host_refused` in devhost-deploy-remote-guards.
4. An overlay key that is in neither the base template nor the service's `.env.vars` is a typo and must warn on stderr. Pinned by `test_overlay_unknown_key_warns` in devhost-env-overlay.
5. `devhost-new picklelab`, `devhost-new picklelab-golden`, and a name that already exists must refuse before `orb clone` runs. Pinned by `test_new_refuses_protected_and_existing_names` in devhost-new.

---

### devhost-identity: Host identity helper, picklelab's identity file, and the snapshot lever

**Files:**
- Create: `homelab/scripts/host-identity.sh`
- Create: `homelab/hosts/picklelab.env`
- Create: `homelab/hosts/dev-identity.env` (the template `devhost-new` copies)
- Create: `homelab/scripts/host-snapshot.sh`
- Modify: `homelab/services/openclaw/deploy.sh:2-3` (source), `:12-20` (secondary vault grep), `:131` (gog account client name), `:293-294` (workspace git identity), `:684`, `:692`, `:776`, `:778` (`svc:` names)
- Modify: `homelab/services/brineworks-server/deploy.sh:2-3` (source), `:84`, `:129`, `:131` (`svc:` names), the `BRINEWORKS_URL` line
- Modify: `.gitignore` (add `homelab/hosts/local/`)
- Test: `tests/homelab/test_host_identity.py`

**Interfaces:**
- Produces: sourcing `homelab/scripts/host-identity.sh` exports `HOMELAB_HOST_NAME`, `HOMELAB_HOST_KIND` (`prod` or `dev`), `HOMELAB_SERVICE_SUFFIX` (empty on prod, `-dev` on dev), `HOMELAB_ENV_OVERLAY` (empty, or an overlay name under `homelab/hosts/overlays/`), `HOMELAB_SECONDARY_VAULT`, `BRINEWORKS_REF`, `PICKLECLAW_REF`, `HOMELAB_HOST_ALIASES` (space-separated, may be empty). Lookup order: `${HOMELAB_HOST_FILE}` if set, else `${HOMELAB_REPO_DIR:-/opt/homelab}/homelab/hosts/${HOMELAB_HOST_NAME:-$(hostname -s)}.env`, else `/etc/opt/homelab/host.env`. Exit 78 when none exists or a required key is missing.
- Produces: `homelab/scripts/host-snapshot.sh` prints to stdout, in a fixed order: `systemctl cat openclaw.service brineworks-server.service`, every `homelab/services/*/.env.op*.template` as `path: key=ref` lines sorted, `homelab/services/brineworks-server/.env.build`, and `tailscale serve status`. Run on the host from `/opt/homelab`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/homelab/test_host_identity.py
HELPER = ROOT / "homelab" / "scripts" / "host-identity.sh"

def _source(tmp_path, host, extra_env=None):
    # runs: bash -c 'source "$HELPER"; env | grep ^HOMELAB_; echo BRINEWORKS_REF=$BRINEWORKS_REF'
    # with HOMELAB_REPO_DIR=ROOT, HOMELAB_HOST_NAME=host, HOMELAB_HOST_FILE unset, HOME=tmp_path

def test_picklelab_identity_matches_todays_constants():
    out = _source(tmp_path, "picklelab")
    assert "HOMELAB_HOST_KIND=prod" in out
    assert "HOMELAB_SERVICE_SUFFIX=" in out          # empty
    assert "HOMELAB_ENV_OVERLAY=" in out              # empty
    assert 'HOMELAB_SECONDARY_VAULT=Brent Pickleclaw' in out
    assert "BRINEWORKS_REF=main" in out and "PICKLECLAW_REF=main" in out
    assert "picklelab.tail2023b7.ts.net" in out       # alias

def test_missing_identity_exits_78():
    r = _source_raw(tmp_path, "nope")                # returns CompletedProcess
    assert r.returncode == 78
    assert "homelab/hosts/nope.env" in r.stderr and "/etc/opt/homelab/host.env" in r.stderr

def test_box_file_is_the_fallback(tmp_path):
    # write tmp_path/host.env with kind=dev, suffix=-dev, overlay=dev, vault=picklehome-dev, refs
    # source with HOMELAB_HOST_NAME=zz, HOMELAB_HOST_FILE=tmp_path/host.env
    assert "HOMELAB_HOST_KIND=dev" in out and "HOMELAB_SERVICE_SUFFIX=-dev" in out

def test_required_key_missing_exits_78(tmp_path):
    # host.env without HOMELAB_SECONDARY_VAULT -> rc 78, stderr names the key

def test_every_deploy_sh_that_uses_identity_sources_it():
    for f in (ROOT / "homelab" / "services").glob("*/deploy.sh"):
        text = f.read_text()
        if "HOMELAB_" in text:
            assert "host-identity.sh" in text, f
```

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `uv run pytest tests/homelab/test_host_identity.py -v`
Expected: FAIL, `host-identity.sh` does not exist.

- [ ] **Step 3: Write `homelab/hosts/picklelab.env` and `homelab/hosts/dev-identity.env`**

`picklelab.env` holds exactly the values the test asserts. `dev-identity.env` holds `HOMELAB_HOST_KIND=dev`, `HOMELAB_SERVICE_SUFFIX=-dev`, `HOMELAB_ENV_OVERLAY=dev`, `HOMELAB_SECONDARY_VAULT=picklehome-dev`, `BRINEWORKS_REF=main`, `PICKLECLAW_REF=main`, `HOMELAB_HOST_ALIASES=` and no `HOMELAB_HOST_NAME` (devhost-new fills it). Both are `KEY=value` lines, quoted where the value has a space. Add `homelab/hosts/local/` to `.gitignore`.

- [ ] **Step 4: Write `homelab/scripts/host-identity.sh`**

Sourced, not executed. Implements the lookup order in Interfaces, sources the file under `set -a`, checks the seven required keys with a loop, and exits 78 with one line per problem. Guard against being executed: `[ "${BASH_SOURCE[0]}" = "$0" ] && { echo "source this file" >&2; exit 64; }`.

- [ ] **Step 5: Run the tests**

Run: `uv run pytest tests/homelab/test_host_identity.py -v`
Expected: PASS except `test_every_deploy_sh_that_uses_identity_sources_it`, which passes trivially until Step 7 and must still pass after it.

- [ ] **Step 6: Write `homelab/scripts/host-snapshot.sh`** per Interfaces. Executable, `set -euo pipefail`, no sudo (every input is readable by the deploy user; `systemctl cat` and `tailscale serve status` need no root).

- [ ] **Step 7: Take the before snapshot on picklelab**

Run: `scp homelab/scripts/host-snapshot.sh picklelab:/tmp/ && ssh picklelab 'cd /opt/homelab && /tmp/host-snapshot.sh' > /tmp/picklelab-before.txt`. The script only reads, so running it from `/tmp` against the untouched `main` checkout is the honest "before". Nothing on picklelab changes branch.
Expected: a non-empty file whose first line is `# /etc/systemd/system/openclaw.service`.

- [ ] **Step 8: Thread identity through both deploy scripts**

In `homelab/services/openclaw/deploy.sh`: source the helper on the line after `deploy-lock.sh`. Replace the literal `op://Brent Pickleclaw/` in the second template grep with `"op://${HOMELAB_SECONDARY_VAULT?}/"` using `grep -F`. Replace the four `svc:openclaw` and `svc:openclaw-widgets` literals with `svc:openclaw${HOMELAB_SERVICE_SUFFIX?}` and `svc:openclaw-widgets${HOMELAB_SERVICE_SUFFIX?}`. Replace `"picklelab"` in the gog `account_clients` heredoc and `picklelab agent` / `picklelab@localhost` with `${HOMELAB_HOST_NAME?}` (the heredoc loses its quotes on `EOF`, so escape the JSON's other `$` if any; there are none today).

In `homelab/services/brineworks-server/deploy.sh`: source the helper; replace the three `svc:brineworks` literals with `svc:brineworks${HOMELAB_SERVICE_SUFFIX?}` and build `BRINEWORKS_URL` from `brineworks${HOMELAB_SERVICE_SUFFIX?}`.

- [ ] **Step 9: Run the tests, then deploy to picklelab and diff**

Run: `uv run pytest tests/homelab/test_host_identity.py -v`
Expected: PASS, all five.

Then merge this task to `main` through its PR, run `just deploy-openclaw` and `just deploy-brineworks-server`, and
`ssh picklelab 'cd /opt/homelab && homelab/scripts/host-snapshot.sh' > /tmp/picklelab-after.txt && diff /tmp/picklelab-before.txt /tmp/picklelab-after.txt`
Expected: no output from `diff`. Any line of output is a bug in this task.

- [ ] **Step 10: Commit**

```bash
git add homelab/scripts/host-identity.sh homelab/scripts/host-snapshot.sh homelab/hosts .gitignore homelab/services/openclaw/deploy.sh homelab/services/brineworks-server/deploy.sh tests/homelab/test_host_identity.py
git commit -F "$TMPDIR/devhost-identity.txt" -- <those paths>
```

### devhost-env-overlay: Per-host env overlay in `service-env`, and the dev overlay

**Files:**
- Modify: `scripts/service-env` (argument parsing at lines 3-13, the `while` loop at 30-41)
- Create: `homelab/hosts/overlays/dev.env.template`
- Modify: `homelab/services/openclaw/deploy.sh` and `homelab/services/brineworks-server/deploy.sh` (the `service-env` calls)
- Test: `tests/scripts/test_service_env.py`

**Interfaces:**
- Consumes: `HOMELAB_ENV_OVERLAY` from devhost-identity.
- Produces: `scripts/service-env <vars> --template <base> [--overlay <file>]`. For each wanted key, the overlay's line wins when present, else the base's. `--template` mustache stripping applies to both. An overlay key that appears in neither the base nor `<vars>` prints `WARNING: overlay key K is not in <base> or <vars>` to stderr and continues. A missing overlay file is an error, exit 1.

- [ ] **Step 1: Write the failing tests**

```python
# tests/scripts/test_service_env.py
def test_overlay_key_wins(tmp_path):
    base: A=op://picklehome/x/a  B=op://picklehome/x/b ; overlay: A=op://picklehome-dev/x/a ; vars: A B
    out == "A=op://picklehome-dev/x/a\nB=op://picklehome/x/b\n"

def test_overlay_absent_key_falls_through(tmp_path): ...
def test_overlay_unknown_key_warns(tmp_path):
    overlay has C, vars has A only -> stderr contains "WARNING: overlay key C"
def test_overlay_missing_file_fails(tmp_path): rc == 1
def test_overlay_mustache_stripped(tmp_path):
    overlay line "A={{ op://picklehome-dev/x/a }}" with --template -> "A=op://picklehome-dev/x/a"
```

- [ ] **Step 2: Run them to confirm they fail**

Run: `uv run pytest tests/scripts/test_service_env.py -v`
Expected: FAIL, `--overlay` is reported as an unknown argument.

- [ ] **Step 3: Implement `--overlay` in `scripts/service-env`** per Interfaces. Read the overlay once into a bash associative array keyed by name before the wanted-keys loop.

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/scripts/test_service_env.py -v`
Expected: PASS.

- [ ] **Step 5: Write `homelab/hosts/overlays/dev.env.template`**

Eight keys, each a mustache reference into the `picklehome-dev` vault, items named in the devhost-env-overlay prerequisites below: `OPENCLAW_HOST`, `OPENCLAW_WIDGETS_HOST`, `OPENCLAW_GATEWAY_TOKEN`, `OPENCLAW_ALLOWED_CHAT_IDS`, `TELEGRAM_BOT_TOKEN`, `OLLAMA_API_KEY`, `OPENROUTER_API_KEY`, `GEMINI_API_KEY`. The last three are the Brent Pickleclaw vault's entries, which the dev account cannot read. Comments describe the reference in words, never with the scheme.

- [ ] **Step 6: Wire the overlay into both deploy scripts**

Each `service-env ... --template "$REPO_DIR/.env.template"` call gains `${OVERLAY_ARGS[@]}` where `OVERLAY_ARGS=()` and, when `HOMELAB_ENV_OVERLAY` is non-empty, `OVERLAY_ARGS=(--overlay "$REPO_DIR/homelab/hosts/overlays/${HOMELAB_ENV_OVERLAY}.env.template")`.

- [ ] **Step 7: Prerequisites Josh does by hand, recorded in `homelab/docs/homelab_08_dev_hosts.md` (devhost-docs writes the doc; do the work now)**

In 1Password: a vault `picklehome-dev`; an item `OpenClaw dev` with fields `host`, `widgets_host`, `gateway_token`, `allowed_chat_ids`; an item `Dev Telegram bot` with `token` (the dev BotFather token from pickleclaw `docs/howto/dev-telegram-bot.md`); items `Ollama dev key`, `OpenRouter dev key`, `Gemini dev key`, each minted on the provider's dashboard, never copied from prod; a service account `picklehome-dev` with read access to `picklehome` and `picklehome-dev` only, its token saved as item `picklehome-dev service account` field `credential`.

- [ ] **Step 8: Deploy to picklelab and diff**

Same as devhost-identity Step 9. picklelab's overlay is empty, so `OVERLAY_ARGS` is empty.
Expected: no output from `diff`.

- [ ] **Step 9: Commit** scoped to `scripts/service-env`, `homelab/hosts/overlays/`, both `deploy.sh`, `tests/scripts/test_service_env.py`.

### devhost-golden: The golden machine

**Files:**
- Create: `homelab/devhost/golden.sh` (runs on the Mac)
- Create: `homelab/devhost/golden-inside.sh` (runs inside the machine, fed through `orb -m`)
- Modify: `Justfile` (add `devhost-golden`)
- Test: `tests/homelab/test_devhost_golden.py` (stub `orb` on `PATH`)

**Interfaces:**
- Produces: `homelab/devhost/golden.sh` creates `picklelab-golden` from `ubuntu:noble` if absent, runs `golden-inside.sh` in it with `OPENCLAW_IMAGE` exported, and leaves it stopped. Reruns are idempotent. `GOLDEN_NAME` env overrides the name for tests.
- Produces: `golden-inside.sh` does, in order: `sudo apt-get install -y jq git curl nodejs`; clone `https://github.com/technicalpickles/picklehome.git` to `/opt/homelab` if absent (public repo, no key); `homelab/scripts/setup-docker.sh`; `curl -fsSL https://tailscale.com/install.sh | sh` (install only, no `tailscale up`); `homelab/scripts/setup-deploy-access.sh`; `docker pull "$OPENCLAW_IMAGE"`; if `ssh -T git@github.com` authenticates through the forwarded agent, clone `brineworks` to `/opt/brineworks` and `pickleclaw` to `/opt/pickleclaw` and build `gog-mcp` and `goplaces-node` with placeholder env (the `env $(sed ... .env.vars)` trick from the `taskchampion-logs` recipe); otherwise print `SKIP: no github ssh, first deploy builds` and continue.

- [ ] **Step 1: Write the failing test**

```python
# tests/homelab/test_devhost_golden.py, stub orb logs argv to a file
def test_golden_creates_when_absent_and_stops(tmp_path):
    # stub `orb list` prints nothing; expect argv log to contain, in order:
    # "create ubuntu:noble picklelab-golden", "-m picklelab-golden", "stop picklelab-golden"
def test_golden_reuses_when_present(tmp_path):
    # stub `orb list` prints "picklelab-golden  stopped ..." -> no "create" line
def test_golden_refuses_name_picklelab(tmp_path):
    # GOLDEN_NAME=picklelab -> rc 1, no orb call at all
```

- [ ] **Step 2: Run to confirm failure.** Run: `uv run pytest tests/homelab/test_devhost_golden.py -v`. Expected: FAIL, script missing.

- [ ] **Step 3: Write both scripts and the recipe.** `golden.sh` reads `OPENCLAW_IMAGE` from `homelab/services/openclaw/openclaw.image.env` on the Mac and fails if the file is missing (it is the pickleclaw symlink). Justfile: `devhost-golden:` runs `homelab/devhost/golden.sh`.

- [ ] **Step 4: Run the tests.** Expected: PASS.

- [ ] **Step 5: Build the real golden and measure it**

Run: `time just devhost-golden` from a normal Mac terminal (it needs the Mac's ssh agent for the private clones).
Expected: `orb list` shows `picklelab-golden stopped`, and `orb -m picklelab-golden docker images` lists the pinned openclaw tag. Record the wall-clock time and whether the private clones ran in the devhost-docs doc.

- [ ] **Step 6: Commit** scoped to `homelab/devhost/golden.sh`, `homelab/devhost/golden-inside.sh`, `Justfile`, the test.

### devhost-new: `devhost-new`, `devhost-rm`, `devhost-ls`

**Files:**
- Create: `homelab/devhost/new.sh`, `homelab/devhost/rm.sh`, `homelab/devhost/ls.sh`
- Modify: `Justfile` (three recipes)
- Test: `tests/homelab/test_devhost_new.py`

**Interfaces:**
- Consumes: `homelab/hosts/dev-identity.env` from devhost-identity.
- Produces: `new.sh <name>` refuses `picklelab`, `picklelab-golden`, and any name `orb list` already shows, then: `orb clone picklelab-golden <name>`; `orb config set machine.<name>.isolated true`, `.isolate_network true`, `.forward_ssh_agent true`; `orb start <name>`; writes `homelab/hosts/local/<name>.env` as `dev-identity.env` plus `HOMELAB_HOST_NAME=<name>`; copies it to `/etc/opt/homelab/host.env` in the machine; writes both token files from `op read "op://picklehome-dev/picklehome-dev service account/credential"` as `OP_SERVICE_ACCOUNT_TOKEN=<value>`, mode 0600, through `orb -m <name> sudo tee`; runs `sudo tailscale up --auth-key=<op read of item "Tailscale devhost auth key" field credential> --hostname <name> --advertise-tags=tag:devhost`; appends `Host <name>` / `HostName <name>.orb.local` to `~/.ssh/config.d/hosts` if absent. `ORB_BIN` and `OP_BIN` env override the binaries for tests.
- Produces: `rm.sh <name>` runs `orb delete -f <name>`, deletes `homelab/hosts/local/<name>.env`, removes the ssh block. Refuses the same protected names.
- Produces: `ls.sh` prints one line per file in `homelab/hosts/local/` with the machine's `orb status` word.

- [ ] **Step 1: Write the failing tests**

```python
def test_new_refuses_protected_and_existing_names(tmp_path):
    for name in ("picklelab", "picklelab-golden", "already-there"):   # stub orb list prints already-there
        rc == 1 and "clone" not in argv_log
def test_new_happy_path_order(tmp_path):
    # stub orb + stub op (prints TOKEN); assert argv order: clone, config set x3, start, -m ... tee host.env,
    # -m ... tee op-token-picklehome, -m ... tee op-token-pickleclaw, -m ... tailscale up, and
    # ~/.ssh/config.d/hosts (HOME=tmp_path) ends with the Host block
def test_rm_removes_local_file_and_ssh_block(tmp_path): ...
```

- [ ] **Step 2: Run to confirm failure.** Expected: FAIL, scripts missing.

- [ ] **Step 3: Write the three scripts and recipes** (`devhost-new name`, `devhost-rm name`, `devhost-ls`).

- [ ] **Step 4: Run the tests.** Expected: PASS.

- [ ] **Step 5: Prerequisites Josh does by hand**

Tailscale admin console: add `tag:devhost` to `tagOwners`, create a reusable, pre-authorized auth key restricted to `tag:devhost`, store it as `Tailscale devhost auth key` field `credential` in `picklehome-dev`. Dotfiles: add `*.orb.local:22` to `config/gost/agent-ssh-relay.yml` matchers and reload the LaunchAgent; if gost rejects the wildcard, add `picklelab-dev.orb.local:22` instead and note it in the devhost-docs doc.

- [ ] **Step 6: Create a real host and verify the three properties**

Run: `time just devhost-new picklelab-dev` from a normal Mac terminal (needs `op`).
Then: `ssh picklelab-dev hostname -s` prints `picklelab-dev`; `orb info picklelab-dev -f json | jq '.config | {isolated, isolate_network}'` prints both `true`; `ssh picklelab-dev 'timeout 3 bash -c "</dev/tcp/host.orb.internal/22" && echo REACHABLE || echo blocked'` prints `blocked`; `ssh picklelab-dev tailscale status --json | jq -r .Self.HostName` prints `picklelab-dev`. From an agent session, the same `ssh picklelab-dev hostname -s` works through the relay.
If `orb config set machine.<name>.isolated true` on a clone does not take effect, the fallback is to create the golden with `--isolated --isolate-network --forward-ssh-agent` and confirm a clone inherits it; record which held.

- [ ] **Step 7: Commit** scoped to `homelab/devhost/{new,rm,ls}.sh`, `Justfile`, the test.

### devhost-deploy-remote-guards: `deploy-preflight` and the two deploy recipes

**Files:**
- Create: `scripts/deploy-preflight`
- Modify: `Justfile:150-170` (`_deploy-remote`) and `:441-458` (`deploy-openclaw` guards and the pull line)
- Test: `tests/scripts/test_deploy_preflight.py` (a temp repo with a bare `origin`)

**Interfaces:**
- Consumes: `homelab/hosts/<host>.env`, `homelab/hosts/local/<host>.env`, `HOMELAB_HOST_ALIASES` from devhost-identity.
- Produces: `scripts/deploy-preflight <host>` prints `DEPLOY_KIND=prod|dev` and `DEPLOY_REF=<branch>` to stdout and exits 0, or prints one reason to stderr and exits 1. Resolution: `homelab/hosts/<host>.env`, else `homelab/hosts/local/<host>.env`, else the committed file whose `HOMELAB_HOST_ALIASES` contains `<host>`, else refuse with `no identity for host <host>`. Always refuses a dirty tree. `prod`: branch must be `main`; pushes when `HEAD != origin/main`. `dev`: pushes `HEAD:refs/heads/<branch>` and returns the branch. `HOMELAB_REPO_DIR` env points the lookup at a repo other than the cwd for tests.
- The recipes replace their inline guards with `eval "$(scripts/deploy-preflight {{host}})"` and replace `git pull` on the host with `git fetch -q origin "$DEPLOY_REF" && git checkout -q -B "$DEPLOY_REF" "origin/$DEPLOY_REF"`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.fixture
def repo(tmp_path):  # git init, commit, bare origin, push main, hosts/picklelab.env + hosts/local/picklelab-dev.env
def test_dirty_tree_refused(repo): rc 1, "uncommitted" in stderr
def test_prod_on_branch_refused(repo): checkout -b feat -> rc 1, "not on main" in stderr
def test_prod_pushes_when_behind_origin(repo): new commit on main -> stdout has DEPLOY_KIND=prod, DEPLOY_REF=main, origin main == HEAD
def test_dev_pushes_branch(repo): checkout -b feat, commit -> DEPLOY_KIND=dev, DEPLOY_REF=feat, origin has feat
def test_alias_resolves_to_prod(repo): host picklelab.tail2023b7.ts.net -> DEPLOY_KIND=prod
def test_unknown_host_refused(repo): host nope -> rc 1, "no identity for host nope" in stderr
```

- [ ] **Step 2: Run to confirm failure.** Expected: FAIL, script missing.

- [ ] **Step 3: Write `scripts/deploy-preflight`** per Interfaces. Pure bash, no `just`.

- [ ] **Step 4: Run the tests.** Expected: PASS.

- [ ] **Step 5: Rewrite the two recipes** to use it. Keep the deploy lock, the scp block and the chmod lines in `deploy-openclaw` as they are. Both ssh commands use the fetch-and-checkout form.

- [ ] **Step 6: Prove picklelab unchanged, then prove a dev deploy**

`just deploy-openclaw` on `main` to picklelab, then the snapshot diff from devhost-identity Step 9. Expected: empty.
Then from a throwaway branch with one whitespace commit: `just deploy-openclaw host=picklelab-dev`. Expected: the recipe pushes the branch, the host checks it out (`ssh picklelab-dev 'git -C /opt/homelab branch --show-current'` prints it), and `deploy.sh` reaches `tailscale serve --service=svc:openclaw-dev`. The approval step in the Tailscale admin console happens once per Service name, as for prod.

- [ ] **Step 7: Commit** scoped to `scripts/deploy-preflight`, `Justfile`, the test.

### devhost-source-refs: Source refs through one checkout helper

**Files:**
- Create: `homelab/scripts/checkout-ref.sh`
- Modify: `homelab/services/openclaw/deploy.sh:225-243` (pickleclaw clone-or-pull block)
- Modify: `homelab/services/brineworks-server/deploy.sh` (the `Updating brineworks source` block)
- Test: `tests/homelab/test_checkout_ref.py` (temp bare repo with two branches)

**Interfaces:**
- Consumes: `BRINEWORKS_REF`, `PICKLECLAW_REF` from devhost-identity.
- Produces: sourced `checkout_ref <dir> <url> <ref>`: clones `<url>` into `<dir>` when `<dir>/.git` is missing (with the existing `sudo mkdir -p` and `chown` dance), then `git fetch -q origin <ref>` and `git checkout -q -B <ref> origin/<ref>`. Honors `GIT_SSH_COMMAND` from the environment. Prints `    <dir> at <short sha> (<ref>)`. Returns non-zero on a fetch failure instead of continuing on a stale checkout.

- [ ] **Step 1: Write the failing tests**

```python
def test_clones_then_checks_out_ref(tmp_path): dir absent -> after call, branch == "feat", HEAD == origin feat
def test_switches_ref_on_existing_clone(tmp_path): clone at main, call with feat -> branch == "feat"
def test_fetch_failure_is_nonzero(tmp_path): ref "nope" -> rc != 0
```

- [ ] **Step 2: Run to confirm failure.** Expected: FAIL.

- [ ] **Step 3: Write the helper, then replace both blocks** with `checkout_ref "$PICKLECLAW_DIR" git@github.com:technicalpickles/pickleclaw.git "${PICKLECLAW_REF?}"` (inside the existing deploy-key `if`) and `checkout_ref "$BRINEWORKS_REPO" git@github.com:technicalpickles/brineworks.git "${BRINEWORKS_REF?}"`. The openclaw block's "continue on a stale checkout" warning goes away: a failed fetch now fails the deploy, which is the behavior the brineworks block already had.

- [ ] **Step 4: Run the tests.** Expected: PASS.

- [ ] **Step 5: Prove picklelab unchanged** with the snapshot diff, and prove a dev ref: set `BRINEWORKS_REF` in `homelab/hosts/local/picklelab-dev.env` and `/etc/opt/homelab/host.env` on the box to a pushed brineworks branch, `just deploy-brineworks-server host=picklelab-dev`, and `ssh picklelab-dev 'git -C /opt/brineworks branch --show-current'` prints it.

- [ ] **Step 6: Commit** scoped to the helper, both `deploy.sh`, the test.

### devhost-docs: Docs

**Files:**
- Create: `homelab/docs/homelab_08_dev_hosts.md` (how-to: prerequisites from devhost-env-overlay Step 7 and devhost-new Step 5, the five recipes, deploying to a host, what differs from picklelab, the measured times from devhost-golden and devhost-new)
- Modify: `homelab/services/README.md` "Deployment pattern" (the `just deploy-<service>` paragraph gains the host identity sentence and the fetch-and-checkout shape; the file table gains `homelab/hosts/`)
- Modify: `CLAUDE.md` "Homelab" bullet two (`needs a clean main checkout` becomes `needs a clean checkout; main for picklelab, any pushed branch for a dev host`)
- Modify: `homelab/docs/homelab_03_host_setup.md` "Infra repo" (a sentence pointing at the identity file)
- Modify: `README.md` "homelab/" paragraph (one sentence: dev hosts exist, link to the how-to)

- [ ] **Step 1: Write them.** How-to mode: steps and commands, no background. Sentence case headings, no em dashes.
- [ ] **Step 2: Cross-repo sweep** per pickleclaw's CLAUDE.md rule 5: `grep -rniE "clean main|_deploy-remote|svc:openclaw|op-token-pickleclaw" ~/github.com/technicalpickles/pickleclaw ~/github.com/technicalpickles/picklehome --exclude-dir=.git --exclude-dir=vendor --exclude-dir=node_modules` and fix living docs that now lie. Dated records stay.
- [ ] **Step 3: Commit** scoped to those files.

### devhost-proofs: End-to-end proofs

No new files. This is the spec's Verification section run as written.

- [ ] **Step 1: Fresh host, both services, unmodified recipes**

`just devhost-rm picklelab-dev && time just devhost-new picklelab-dev`, then `just deploy-openclaw host=picklelab-dev` and `just deploy-brineworks-server host=picklelab-dev`.
Expected: both deploys end in their health checks passing against `https://openclaw-dev.<tailnet>/healthz` and `https://brineworks-dev.<tailnet>/health`.

- [ ] **Step 2: The bot reaches the host's own brineworks**

`ssh picklelab-dev 'docker exec openclaw-openclaw-1 openclaw mcp probe brineworks --json' | jq '.tools | length'` prints a number above 30, and `ssh picklelab-dev 'docker exec openclaw-openclaw-1 openclaw agent --agent main -m "triage contacts" --json' | jq .result.meta.executionTrace.winnerModel` prints an `ollama-cloud/` model while the brineworks-server container log shows the `/mcp/` requests.

- [ ] **Step 3: Create-to-delete under five minutes**

`time (just devhost-new picklelab-dev2 && just devhost-rm picklelab-dev2)`. Expected: `real` under `5m0s`. Record the number in the how-to.

- [ ] **Step 4: Isolation**

From inside `picklelab-dev`, port 22 on `host.orb.internal` is closed (devhost-new Step 6 command). Record it.

- [ ] **Step 5: Close the taskwarrior tasks** `c3912f0d`, `4f694def`, `5f640d5b`, `d766bba8`, `1945d461`, `624426a5`, `8d76c339` with `task <uuid> done`, and annotate `894fd268` (inotify) as still open for the pickleclaw plan.
