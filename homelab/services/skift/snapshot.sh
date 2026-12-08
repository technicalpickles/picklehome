#!/usr/bin/env bash
# Take a `skift admin snapshot` inside the running skift container.
# Run by skift-snapshot.service. Finds the container by compose label and uses
# `docker exec`, so no secrets are needed to interpolate the compose file; the
# container already has DATABASE_URL.
set -euo pipefail

container=$(docker ps --filter "label=com.docker.compose.project=skift" \
                      --filter "label=com.docker.compose.service=skift" \
                      --format '{{.Names}}' | head -n1)
if [ -z "$container" ]; then
    echo "ERROR: no running skift container" >&2
    exit 1
fi

# --dir is the bind-mounted snapshots dir, /srv/data/skift/snapshots on the host.
# skift keeps the 5 newest by default and prints the path of the file it wrote.
docker exec "$container" skift admin snapshot --dir /var/lib/skift/snapshots
