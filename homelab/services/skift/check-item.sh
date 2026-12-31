#!/usr/bin/env bash
# Check the Skift 1Password item before a deploy: prints each field's label and
# whether it is set, never a value. Run it on picklelab in an interactive ssh
# session (from the phone works): the service-account token is root-only, so
# sudo asks for the password.
set -euo pipefail
sudo bash -c 'set -a; . /etc/opt/homelab/op-token-picklehome; op item get Skift --vault picklehome --format json' |
  jq -r '.fields[] | select(.label != "" and .label != "notesPlain") | "\(.label)\t\(if (.value // "") == "" then "EMPTY" else "set" end)"'
