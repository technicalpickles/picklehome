#!/usr/bin/env bash
# Set up NUT on picklelab for the USB-connected cabinet UPS.
# Idempotent: safe to re-run.
# Run as root: ssh picklelab-root /opt/homelab/homelab/scripts/setup-nut.sh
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

if [ "$(id -u)" != 0 ] && [ "$NUT_DIR" = /etc/nut ]; then
    echo "ERROR: run as root (ssh picklelab-root)" >&2
    exit 1
fi

echo "==> Installing packages"
command -v upsd >/dev/null || { apt-get update && apt-get install -y nut-server nut-client; }

# Stop the shutdown daemon before touching its config. It stays off unless every
# check below passes. Mask, not disable: nut.target wants it and would start a
# disabled unit at the next boot.
systemctl mask --now nut-monitor.service

echo "==> Installing config to $NUT_DIR"
password=$(head -c 32 /dev/urandom | sha256sum | cut -c1-32)
put() { install -m "$2" -o root -g nut "$1" "$NUT_DIR/$(basename "$1")"; }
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
udevadm control --reload
udevadm trigger --subsystem-match=usb --attr-match=idVendor=0764 --action=add
udevadm settle
systemctl restart nut-driver-enumerator.service
systemctl restart nut-driver@lab.service nut-server.service

echo "==> Waiting for the UPS to answer"
for _ in $(seq 1 20); do
    upsc "$UPS" ups.status >/dev/null 2>&1 && break
    sleep "${NUT_POLL_SECS:-2}"
done
if ! upsc "$UPS"; then
    echo "ERROR: the UPS never answered. Leaving nut-monitor off." >&2
    exit 1
fi

echo "==> Checking the UPS can cut and restore its own outlets"
commands=$(upscmd -l "$UPS")
if ! grep -q '^shutdown\.return ' <<<"$commands"; then
    echo "$commands"
    echo "ERROR: no shutdown.return. Leaving nut-monitor off: a shutdown would not power back on." >&2
    exit 1
fi

echo "==> Arming the shutdown daemon"
systemctl unmask nut-monitor.service
systemctl enable nut-monitor.service
systemctl restart nut-monitor.service
systemctl is-active nut-driver@lab.service nut-server.service nut-monitor.service

echo ""
echo "Done. UPS delays as it reports them:"
upsc "$UPS" ups.delay.shutdown
upsc "$UPS" ups.delay.start
echo "Not proven until a plug-pull test: homelab/docs/homelab_06_operations.md, 'UPS and Power Outages'."
