"""Every boot-started unit that wraps its ExecStart in `op` must retry until it succeeds.

`op` needs DNS to reach 1Password. After a power cut picklelab can boot before the
router, so systemd-networkd-wait-online times out, network-online.target is reached
anyway, and `op` fails with "server misbehaving". A Type=oneshot unit with the default
Restart=no then stays failed for good, even though Docker's own restart policies bring
the containers back. That happened to brineworks-server (Oct 10-16 2026) and to
open-webui, openclaw, taskchampion-sync and woodpecker (2026-11-23).

Timer-driven units are exempt: their timer is the retry. So are units with no
[Install] section, which another unit starts (backup-second-repo).
"""
import re
from pathlib import Path

import pytest

SERVICES = Path(__file__).resolve().parents[2] / "homelab" / "services"


def directives(path: Path) -> dict[str, str]:
    out = {}
    for line in path.read_text().splitlines():
        m = re.match(r"\s*([A-Za-z]+)\s*=\s*(.*?)\s*$", line)
        if m:
            out.setdefault(m.group(1), m.group(2))
    return out


def boot_op_units():
    for unit in sorted(SERVICES.glob("*/*.service")):
        d = directives(unit)
        if not re.search(r"(^|/)(op run|op-run[\w-]*\.sh)\b", d.get("ExecStart", "")):
            continue
        if unit.with_suffix(".timer").exists() or "WantedBy" not in d:
            continue
        yield unit


UNITS = list(boot_op_units())


def test_finds_the_units():
    names = {u.stem for u in UNITS}
    assert {"woodpecker", "open-webui", "brineworks-server"} <= names


@pytest.mark.parametrize("unit", UNITS, ids=lambda u: u.stem)
def test_retries_forever_on_failure(unit):
    d = directives(unit)
    assert d.get("Restart") == "on-failure", f"{unit.name}: needs Restart=on-failure"
    assert d.get("RestartSec"), f"{unit.name}: needs RestartSec (the DNS-race backoff)"
    assert d.get("StartLimitIntervalSec") == "0", (
        f"{unit.name}: needs StartLimitIntervalSec=0 in [Unit] so retries never trip the rate limit"
    )
