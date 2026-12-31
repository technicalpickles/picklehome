# Rotate skift secrets

Rotate these on a schedule, and whenever one leaks. See the [shared procedure](README.md#rotating-secrets) first.

| Secret | 1Password (`picklehome/Skift`) | Used by | Action |
|---|---|---|---|
| `SKIFT_POSTGRES_PASSWORD` | `postgres_password` | the `skift` Postgres role, and skift's `DATABASE_URL` | Change in 1Password, then `just rotate-skift-db-password` |
| `SKIFT_TS_AUTHKEY` | `ts_authkey` | enrols the tailnet node on its first start only | Nothing to rotate while the node keeps its state. See the [skift README](../../homelab/services/skift/README.md#on-the-phone) if the node must re-enrol |

## Database password

Postgres reads `POSTGRES_PASSWORD` only when it creates an empty data
directory. A new value in 1Password reaches the container's environment on the
next restart, but the role keeps the old password until an `ALTER ROLE` changes
it. `just rotate-skift-db-password` does both halves without the value leaving
picklelab's containers. That is why this runbook breaks the
[rules](README.md#rules) that say to type the value into a `psql` prompt
yourself.

Callers notice a short outage, under a minute: the brined-almanac stack and the
Mac's `skift` CLI get errors while skift restarts. The almanac retries filings
from its outbox, so nothing it files is lost.

### Steps

1. **New value.** In the 1Password app, open `Skift` in the `picklehome` vault
   and regenerate `postgres_password`: 40 characters, **symbols off**. The value
   goes inside a URL and a SQL literal without escaping, so the script refuses
   anything but letters and digits. Saving it changes nothing that is running.
2. **Apply it.** From a picklehome checkout on the Mac:

   ```bash
   just rotate-skift-db-password
   ```

   It holds picklelab's deploy lock, then:
   - restarts `skift.service`, so `op run` resolves the new value and compose
     recreates the postgres container with it;
   - stops if the container's value did not change (step 1 not saved). Nothing
     is altered in that case;
   - runs `ALTER ROLE skift PASSWORD` inside the postgres container, from the
     container's own `POSTGRES_PASSWORD`, over the local socket;
   - logs in with the new value over the container's network address, which
     `pg_hba.conf` checks with scram. Loopback is `trust`, so a login there
     proves nothing;
   - restarts the skift container and waits for `/healthz` and
     `database reachable; ready`.
3. **Check callers.** `skift project list` on the Mac. In brined-almanac,
   `mise run prod -- sync-check` prints `skift ok, listed nodes`.

### If it fails

- **"still has the old value"**: 1Password did not save, or the field label
  changed. Fix the item and rerun. Nothing was altered.
- **The `ALTER ROLE` or the login check fails**: the role still has the old
  password and skift cannot connect. Put the old value back from the item's
  history in 1Password, then `just deploy-skift`.
- **skift never reports ready**: read the skift container's log on picklelab
  (`docker logs`). A `password authentication failed` line means the role and
  `DATABASE_URL` disagree. The role already has the new value at this point, so
  do not put the old one back. `just deploy-skift` recreates both containers
  from 1Password. Any other error is not about the password.

### Don't leak the new one

Up to skift v0.5.3, `skift admin <command> --help` prints `DATABASE_URL`,
password included, as the flag's default
([steading-ai/skift#190](https://github.com/steading-ai/skift/issues/190)).
That is how the first value leaked into a Claude transcript on 2026-12-08. Until
#190 is fixed, don't run `skift admin ... --help` inside the container, and
don't ask an agent to.

## Done when

- `just rotate-skift-db-password` printed `skift is ready`.
- `skift project list` works on the Mac and brined-almanac's sync-check is ok.
- Any task tracking the rotation is closed with a note of what changed.

## History

- 2026-12-10: rotated after the steading-ai/skift#190 leak on 2026-12-08. The script ran clean on the first try and both callers worked on the new value. The old value had a character outside letters and digits. The new one does not.
