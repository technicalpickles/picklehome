import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONF = ROOT / "homelab" / "config" / "nut"
SETUP = ROOT / "homelab" / "scripts" / "setup-nut.sh"


def _stub(bin_dir, name, body):
    path = bin_dir / name
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def _run_setup(tmp_path, ups_commands, polls_before_data=0):
    bin_dir, nut_dir = tmp_path / "bin", tmp_path / "nut"
    bin_dir.mkdir()
    nut_dir.mkdir()
    calls = tmp_path / "calls"
    for name in ("apt-get", "udevadm", "upsd", "flock"):
        _stub(bin_dir, name, "exit 0")
    _stub(bin_dir, "systemctl", f'echo "$@" >>{calls}')
    # Like the real driver: status reads WAIT, and no commands are listed, until
    # it has published its data.
    polls = tmp_path / "polls"
    ready = f'[ "$(wc -l <{polls})" -gt {polls_before_data} ]'
    _stub(bin_dir, "upsc", f"echo x >>{polls}\nif {ready}; then echo OL; else echo WAIT; fi")
    listing = "printf '%s\\n' " + " ".join(f"'{c} - x'" for c in ups_commands)
    _stub(bin_dir, "upscmd", f"if {ready}; then {listing}; fi")
    _stub(bin_dir, "sudo", 'exec "$@"')
    # install(1) without the root/nut ownership a test user can't set
    _stub(bin_dir, "install", 'mode=$2; shift 6; cp "$1" "$2" && chmod "$mode" "$2"')
    env = os.environ | {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "NUT_DIR": str(nut_dir),
        "NUT_POLL_SECS": "0",
        "HOMELAB_DEPLOY_LOCK_HELD": "1",
    }
    result = subprocess.run(["bash", str(SETUP)], env=env, capture_output=True, text=True, timeout=30)
    return result, calls.read_text().splitlines(), nut_dir


def test_arms_shutdown_when_ups_can_restore_power(tmp_path):
    result, calls, nut_dir = _run_setup(tmp_path, ["shutdown.return", "shutdown.stayoff"])
    assert result.returncode == 0, result.stderr
    assert calls.index("unmask nut-monitor.service") < calls.index("restart nut-monitor.service")
    monitor = (nut_dir / "upsmon.conf").read_text()
    password = next(line.split()[4] for line in monitor.splitlines() if line.startswith("MONITOR"))
    assert password != "@PASSWORD@"
    assert f"password = {password}" in (nut_dir / "upsd.users").read_text()


def test_leaves_shutdown_off_when_ups_cannot_restore_power(tmp_path):
    result, calls, _ = _run_setup(tmp_path, ["shutdown.stayoff"])
    assert result.returncode != 0
    assert "mask --now nut-monitor.service" in calls
    assert not any(c.startswith(("unmask", "enable nut-monitor", "restart nut-monitor")) for c in calls)


def test_waits_for_the_driver_to_publish_before_judging_the_ups(tmp_path):
    result, calls, _ = _run_setup(tmp_path, ["shutdown.return"], polls_before_data=3)
    assert result.returncode == 0, result.stderr
    assert "restart nut-monitor.service" in calls


def test_leaves_shutdown_off_when_the_driver_never_reports(tmp_path):
    result, calls, _ = _run_setup(tmp_path, ["shutdown.return"], polls_before_data=1000)
    assert result.returncode != 0
    assert "never reported" in result.stderr
    assert not any(c.startswith(("unmask", "restart nut-monitor")) for c in calls)


def test_five_minutes_on_battery_forces_shutdown(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _stub(bin_dir, "logger", "exit 0")
    _stub(bin_dir, "upsmon", f'echo "$@" >>{tmp_path}/upsmon')
    env = os.environ | {"PATH": f"{bin_dir}:{os.environ['PATH']}"}
    timer = next(
        line.split()[-2] for line in (CONF / "upssched.conf").read_text().splitlines() if "START-TIMER" in line
    )
    subprocess.run([str(CONF / "upssched-cmd"), timer], env=env, check=True)
    assert (tmp_path / "upsmon").read_text().split() == ["-c", "fsd"]
