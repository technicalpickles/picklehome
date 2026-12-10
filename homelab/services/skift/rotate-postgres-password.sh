#!/usr/bin/env bash
# Container ids and $HOST expand on the Mac on purpose; the value itself only
# ever expands inside the containers, in the quoted heredocs.
# shellcheck disable=SC2029
# Rotate skift's PostgreSQL password once the `postgres_password` field in the
# picklehome/Skift 1Password item holds a new value. Run from the Mac as
# `just rotate-skift-db-password`. The procedure is docs/runbooks/rotate-skift.md.
#
# The value never leaves picklelab's containers. Restarting skift.service makes
# `op run` resolve the new value, and compose recreates the postgres container
# with it in POSTGRES_PASSWORD. Postgres reads that variable only when it first
# creates the data directory, so the role still has the old password. The
# ALTER ROLE runs inside the container from the container's own environment,
# over the local socket, which the image trusts. The scripts below reach the
# containers on stdin, so the value is never on a host command line.
set -euo pipefail

HOST=${1:-picklelab}
SKIFT_URL=${SKIFT_URL:-http://skift.tail2023b7.ts.net}

container() {
  ssh "$HOST" "docker ps -qf label=com.docker.compose.project=skift -f label=com.docker.compose.service=$1"
}

# A short hash of the running postgres container's value, to tell whether the
# restart picked up a new one.
fingerprint() {
  ssh "$HOST" "docker exec -i $(container postgres) sh" <<'SH'
printf %s "$POSTGRES_PASSWORD" | sha256sum | cut -c1-12
SH
}

before=$(fingerprint)
echo "==> Restarting skift.service so op run reads the 1Password item"
ssh "$HOST" "sudo systemctl restart skift.service"
after=$(fingerprint)
if [[ $before == "$after" ]]; then
  echo "The postgres container still has the old value (fingerprint $after)." >&2
  echo "Change postgres_password in the picklehome/Skift item first. Nothing was changed." >&2
  exit 1
fi
echo "    fingerprint $before -> $after"

pg=$(container postgres)
echo "==> Setting the role's password from the container's POSTGRES_PASSWORD"
# Letters and digits only: the value goes inside a SQL literal here and inside
# DATABASE_URL in compose.yaml, neither of which is escaped.
ssh "$HOST" "docker exec -i $pg sh" <<'SH'
set -eu
case $POSTGRES_PASSWORD in
  "" | *[!A-Za-z0-9]*) echo "POSTGRES_PASSWORD is empty or not only letters and digits" >&2; exit 3 ;;
esac
printf "ALTER ROLE skift PASSWORD '%s';\n" "$POSTGRES_PASSWORD" | psql -v ON_ERROR_STOP=1 -q -U skift -d skift
SH

echo "==> Checking a password login with the new value"
# Over the container's network address, which pg_hba checks with scram. Loopback
# is trusted, so a login there would pass with any password.
ssh "$HOST" "docker exec -i $pg sh" <<'SH' >/dev/null
PGPASSWORD=$POSTGRES_PASSWORD psql -h "$(hostname -i | cut -d' ' -f1)" -U skift -d skift -tAc 'select 1'
SH
echo "    ok"

echo "==> Restarting the skift container so it reconnects now"
ssh "$HOST" "docker restart $(container skift)" >/dev/null
for _ in $(seq 1 30); do
  if curl -fsS --max-time 3 "$SKIFT_URL/healthz" >/dev/null 2>&1 &&
    ssh "$HOST" "docker logs --since 2m $(container skift) 2>&1" | grep -q 'database reachable; ready'; then
    echo "    skift is ready at $SKIFT_URL"
    exit 0
  fi
  sleep 2
done
echo "skift did not report ready within 60s. Read its log: docker logs <skift container> on $HOST" >&2
exit 1
