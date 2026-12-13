#!/usr/bin/env bash
# Set up NUT on picklelab for the USB-connected cabinet UPS.
# Idempotent: safe to re-run.
# Run on picklelab as technicalpickles, not under sudo (it calls sudo itself,
# and will ask for a password): /opt/homelab/homelab/scripts/setup-nut.sh
#
# Configs are installed as root-owned copies, not links into this user-writable
# checkout: upsmon runs SHUTDOWNCMD as root.
#
# upsmon (the part that can power the host off) stays masked unless the UPS
# offers shutdown.return. Without it, picklelab would halt and never come back.
# The check reads what the UPS advertises; only a plug-pull test proves that the
# outlets actually come back.
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/deploy-lock.sh"

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/../config/nut" && pwd)"
NUT_DIR="${NUT_DIR:-/etc/nut}"
UPS=lab@localhost

# Under sudo the deploy lock would end up root-owned and block later deploys.
if [ "$(id -u)" = 0 ]; then
    echo "ERROR: run as yourself, not root. The script calls sudo where it needs to." >&2
    exit 1
fi

echo "==> Installing packages"
command -v upsd >/dev/null || { sudo apt-get update && sudo apt-get install -y nut-server nut-client; }

# Stop the shutdown daemon before touching its config. It stays off unless every
# check below passes. Mask, not disable: nut.target wants it and would start a
# disabled unit at the next boot.
sudo systemctl mask --now nut-monitor.service

echo "==> Installing config to $NUT_DIR"
password=$(head -c 32 /dev/urandom | sha256sum | cut -c1-32)
put() { sudo install -m "$2" -o root -g nut "$1" "$NUT_DIR/$(basename "$1")"; }
render=$(mktemp -d)
trap 'rm -rf "$render"' EXIT
for f in upsd.users upsmon.conf; do
    sed "s/@PASSWORD@/$password/" "$SRC/$f" >"$render/$f"
    put "$render/$f" 0640
done
for f in nut.conf ups.conf upssched.conf; do put "$SRC/$f" 0640; done
put "$SRC/upssched-cmd" 0750

echo "==> Starting the driver and data server"
# The package's udev rule gives group nut the USB device, but only on plug-in.
sudo udevadm control --reload
sudo udevadm trigger --subsystem-match=usb --attr-match=idVendor=0764 --action=add
sudo udevadm settle
sudo systemctl restart nut-driver-enumerator.service
sudo systemctl restart nut-driver@lab.service nut-server.service

echo "==> Waiting for the UPS to answer"
# upsd answers with status WAIT before the driver has published anything, and
# lists no commands until it has.
status=
for _ in $(seq 1 30); do
    status=$(upsc "$UPS" ups.status 2>/dev/null) || status=
    case "$status" in
        '' | WAIT*) sleep "${NUT_POLL_SECS:-2}" ;;
        *) break ;;
    esac
done
case "$status" in
    '' | WAIT*)
        echo "ERROR: the driver never reported UPS data. Leaving nut-monitor off." >&2
        exit 1
        ;;
esac
upsc "$UPS"

echo "==> Checking the UPS can cut and restore its own outlets"
commands=$(upscmd -l "$UPS")
if ! grep -q '^shutdown\.return ' <<<"$commands"; then
    echo "$commands"
    echo "ERROR: no shutdown.return. Leaving nut-monitor off: a shutdown would not power back on." >&2
    exit 1
fi

echo "==> Arming the shutdown daemon"
sudo systemctl unmask nut-monitor.service
sudo systemctl enable nut-monitor.service
sudo systemctl restart nut-monitor.service
systemctl is-active nut-driver@lab.service nut-server.service nut-monitor.service

echo ""
echo "Done. UPS delays as it reports them:"
upsc "$UPS" ups.delay.shutdown
upsc "$UPS" ups.delay.start
echo "Not proven until a plug-pull test: homelab/docs/homelab_06_operations.md, 'UPS and Power Outages'."
