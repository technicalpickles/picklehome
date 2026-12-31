"""Unit tests for disk monitor utility."""

import csv
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from homelab.services.disk_monitor import disk_monitor
from homelab.services.disk_monitor.disk_monitor import (
    FILESYSTEMS,
    SshError,
    build_alert,
    calculate_rate,
    estimate_time_to_full,
    parse_df,
    should_alert,
)


class TestParseDf:
    """Test df output parsing."""

    def test_parse_two_filesystems(self):
        df_output = """Filesystem     1K-blocks     Used Available Use% Mounted on
/dev/sda1      312563200 78123456 234439744  25% /
/dev/sdb1      104857600 52428800  52428800  50% /srv"""

        result = parse_df(df_output)

        assert "/" in result
        assert "/srv" in result
        assert result["/"]["used_pct"] == 25
        assert result["/srv"]["used_pct"] == 50
        assert result["/"]["used_gb"] == 74.5
        assert result["/"]["avail_gb"] == 223.6

    def test_parse_single_filesystem(self):
        df_output = """Filesystem     1K-blocks     Used Available Use% Mounted on
/dev/sda1      100000000 80000000  20000000  80% /"""

        result = parse_df(df_output)

        assert len(result) == 1
        assert result["/"]["used_pct"] == 80


class TestCalculateRate:
    """Test rate of change calculation."""

    def test_calculate_rate_from_history(self):
        # 48 hours ago at 50GB, now at 54GB
        now = datetime.now()
        history = [
            {
                "timestamp": now - timedelta(hours=48),
                "mount": "/",
                "used_pct": 50.0,
                "used_gb": 50.0,
            },
            {
                "timestamp": now,
                "mount": "/",
                "used_pct": 54.0,
                "used_gb": 54.0,
            },
        ]

        gb_per_day, pct_per_week = calculate_rate(history, "/")

        # 4GB over 48 hours = 2 GB/day
        assert gb_per_day == pytest.approx(2.0, rel=0.1)
        assert pct_per_week == pytest.approx(14.0, rel=0.1)

    def test_calculate_rate_shrinking(self):
        now = datetime.now()
        history = [
            {
                "timestamp": now - timedelta(hours=48),
                "mount": "/",
                "used_pct": 60.0,
                "used_gb": 60.0,
            },
            {
                "timestamp": now,
                "mount": "/",
                "used_pct": 56.0,
                "used_gb": 56.0,
            },
        ]

        gb_per_day, _ = calculate_rate(history, "/")

        # -4GB over 48 hours = -2 GB/day
        assert gb_per_day == pytest.approx(-2.0, rel=0.1)

    def test_calculate_rate_insufficient_history(self):
        history = [{"timestamp": datetime.now(), "mount": "/", "used_pct": 50.0, "used_gb": 50.0}]

        gb_per_day, pct_per_week = calculate_rate(history, "/")

        assert gb_per_day is None
        assert pct_per_week is None


class TestEstimateTimeToFull:
    """Test time to full estimation."""

    def test_estimate_at_current_rate(self):
        usage = {"used_gb": 80.0, "avail_gb": 20.0}
        rate_gb_per_day = 2.0

        ttf = estimate_time_to_full(usage, rate_gb_per_day)

        assert ttf == pytest.approx(10.0, rel=0.01)

    def test_estimate_no_growth(self):
        usage = {"used_gb": 80.0, "avail_gb": 20.0}
        rate_gb_per_day = 0

        ttf = estimate_time_to_full(usage, rate_gb_per_day)

        assert ttf is None

    def test_estimate_shrinking(self):
        usage = {"used_gb": 80.0, "avail_gb": 20.0}
        rate_gb_per_day = -1.0

        ttf = estimate_time_to_full(usage, rate_gb_per_day)

        assert ttf is None


class TestShouldAlert:
    """Test alert threshold logic."""

    def test_alert_on_high_usage(self):
        usage = {"/": {"used_pct": 85, "used_gb": 85, "avail_gb": 15}}
        history = []

        assert should_alert(usage, history) is True

    def test_no_alert_on_normal_usage(self):
        usage = {"/": {"used_pct": 50, "used_gb": 50, "avail_gb": 50}}
        history = []

        assert should_alert(usage, history) is False

    def test_alert_on_high_fill_rate(self):
        # Normal usage but filling fast: 20GB over 48 hours = 10GB/day, 4 days of runway
        usage = {"/": {"used_pct": 60, "used_gb": 60, "avail_gb": 40}}
        now = datetime.now()
        history = [
            {
                "timestamp": now - timedelta(hours=48),
                "mount": "/",
                "used_pct": 40.0,
                "used_gb": 40.0,
            },
            {
                "timestamp": now,
                "mount": "/",
                "used_pct": 60.0,
                "used_gb": 60.0,
            },
        ]

        assert should_alert(usage, history) is True

    def test_build_alert_points_at_disk_report_instead_of_embedding_it(self):
        usage = {"/": {"used_pct": 85, "used_gb": 25.5, "avail_gb": 4.5}}

        message = build_alert(usage, [])

        assert "🚨 Picklelab Disk Alert" in message
        assert "⚠️ WARNING /" in message
        assert "just disk-report" in message
        assert "Top /srv paths" not in message
        assert "Full disk-report:" not in message

    def test_alert_on_time_to_full(self):
        # 10GB free, filling at 6GB over 48h = 3GB/day, ~3.3 days to full < 7 day threshold
        usage = {"/": {"used_pct": 70, "used_gb": 70, "avail_gb": 10}}
        now = datetime.now()
        history = [
            {
                "timestamp": now - timedelta(hours=48),
                "mount": "/",
                "used_pct": 64.0,
                "used_gb": 64.0,
            },
            {
                "timestamp": now,
                "mount": "/",
                "used_pct": 70.0,
                "used_gb": 70.0,
            },
        ]

        assert should_alert(usage, history) is True

    def test_no_alert_on_stable_low_usage(self):
        usage = {"/": {"used_pct": 40, "used_gb": 40, "avail_gb": 60}}
        now = datetime.now()
        history = [
            {
                "timestamp": now - timedelta(hours=24),
                "mount": "/",
                "used_pct": 40.0,
                "used_gb": 40.0,
            },
            {
                "timestamp": now,
                "mount": "/",
                "used_pct": 40.0,
                "used_gb": 40.0,
            },
        ]

        assert should_alert(usage, history) is False

    def test_alert_on_srv_not_root(self):
        # Root is fine, but /srv is at 90%
        usage = {
            "/": {"used_pct": 50, "used_gb": 50, "avail_gb": 50},
            "/srv": {"used_pct": 90, "used_gb": 90, "avail_gb": 10},
        }
        history = []

        assert should_alert(usage, history) is True


FOUR_MOUNTS_DF = """Filesystem                1K-blocks     Used Available Use% Mounted on
/dev/mapper/vg0-root       31457280  8000000  23457280  26% /
/dev/mapper/vg0-srv        73400320 47000000  26400320  65% /srv
/dev/mapper/vg0-containerd 157286400 142000000 15286400  91% /srv/containerd
/dev/mapper/vg0-ci-docker  104857600 20000000  84857600  20% /srv/ci-docker"""


class TestFourMounts:
    """The Docker split adds /srv/containerd and /srv/ci-docker as own mounts."""

    def test_monitors_all_four_mounts_and_the_backup_disk(self):
        assert FILESYSTEMS == ["/", "/srv", "/srv/containerd", "/srv/ci-docker", "/mnt/backup-sandisk"]

    def test_parse_df_handles_four_mounts(self):
        result = parse_df(FOUR_MOUNTS_DF)

        assert set(result) == {"/", "/srv", "/srv/containerd", "/srv/ci-docker"}
        assert result["/srv/containerd"]["used_pct"] == 91

    def test_alert_fires_for_containerd_when_others_are_fine(self):
        usage = parse_df(FOUR_MOUNTS_DF)
        usage["/srv/containerd"]["used_pct"] = 90
        for mount in ("/", "/srv", "/srv/ci-docker"):
            usage[mount]["used_pct"] = 40

        assert should_alert(usage, []) is True

    def test_no_alert_when_all_four_are_fine(self):
        usage = parse_df(FOUR_MOUNTS_DF)
        for data in usage.values():
            data["used_pct"] = 40

        assert should_alert(usage, []) is False


class TestGetDiskUsage:
    """get_disk_usage builds its df from FILESYSTEMS and tolerates missing mounts."""

    def test_df_command_lists_every_monitored_mount(self):
        with patch.object(disk_monitor, "ssh_command", return_value=FOUR_MOUNTS_DF) as ssh:
            disk_monitor.get_disk_usage()

        cmd = ssh.call_args.args[0]
        for mount in FILESYSTEMS:
            assert mount in cmd

    def test_missing_mount_does_not_break_the_run(self):
        # Before the Docker split, df prints only the mounts that exist.
        partial = "\n".join(FOUR_MOUNTS_DF.splitlines()[:3])
        with patch.object(disk_monitor, "ssh_command", return_value=partial):
            usage = disk_monitor.get_disk_usage()

        assert set(usage) == {"/", "/srv"}

    def test_df_exit_status_does_not_fail_the_ssh_call(self):
        # df exits non-zero when a mount is missing; ssh would then report failure.
        with patch.object(disk_monitor, "ssh_command", return_value=FOUR_MOUNTS_DF) as ssh:
            disk_monitor.get_disk_usage()

        assert ssh.call_args.args[0].rstrip().endswith("|| true")


class TestSshTarget:
    """The ssh user is configuration, not a hardcoded name."""

    def test_no_user_means_bare_host(self):
        assert disk_monitor.ssh_target(None) == disk_monitor.PICKLELAB_HOST

    def test_user_is_prefixed_when_set(self):
        assert disk_monitor.ssh_target("josh") == f"josh@{disk_monitor.PICKLELAB_HOST}"


class TestSshFailureIsLoud:
    """An unreachable picklelab must not look the same as a healthy one."""

    def test_ssh_command_raises_with_stderr_on_failure(self):
        failed = type("R", (), {"returncode": 255, "stdout": "", "stderr": "Permission denied (publickey)."})()
        with patch.object(disk_monitor.subprocess, "run", return_value=failed):
            with pytest.raises(SshError, match="Permission denied"):
                disk_monitor.ssh_command("true")

    def test_main_exits_nonzero_and_prints_an_alert(self, capsys):
        with patch.object(disk_monitor, "ssh_command", side_effect=SshError("Permission denied")):
            code = disk_monitor.main()

        out = capsys.readouterr().out
        assert code == 1
        assert "could not check picklelab" in out.lower()
        assert "Permission denied" in out


class TestLocalMode:
    """DISK_MONITOR_LOCAL=1 runs commands with bash on this host instead of ssh."""

    def test_runs_command_with_bash_not_ssh(self, monkeypatch):
        monkeypatch.setenv("DISK_MONITOR_LOCAL", "1")
        ok = type("R", (), {"returncode": 0, "stdout": "out\n", "stderr": ""})()
        with patch.object(disk_monitor.subprocess, "run", return_value=ok) as run:
            result = disk_monitor.ssh_command("echo hi")

        assert run.call_args.args[0] == ["bash", "-c", "echo hi"]
        assert result == "out"

    def test_ssh_is_the_default(self, monkeypatch):
        monkeypatch.delenv("DISK_MONITOR_LOCAL", raising=False)
        ok = type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()
        with patch.object(disk_monitor.subprocess, "run", return_value=ok) as run:
            disk_monitor.ssh_command("true")

        assert run.call_args.args[0][0] == "ssh"

    def test_local_failure_raises_with_stderr(self, monkeypatch):
        monkeypatch.setenv("DISK_MONITOR_LOCAL", "1")
        failed = type("R", (), {"returncode": 3, "stdout": "", "stderr": "no such file"})()
        with patch.object(disk_monitor.subprocess, "run", return_value=failed):
            with pytest.raises(SshError, match=r"failed \(3\): no such file"):
                disk_monitor.ssh_command("false")

    def test_local_timeout_raises(self, monkeypatch):
        monkeypatch.setenv("DISK_MONITOR_LOCAL", "1")
        timeout = disk_monitor.subprocess.TimeoutExpired("bash", 30)
        with patch.object(disk_monitor.subprocess, "run", side_effect=timeout):
            with pytest.raises(SshError, match="timed out after 30"):
                disk_monitor.ssh_command("sleep 99")

    def test_local_run_really_executes_bash(self, monkeypatch):
        monkeypatch.setenv("DISK_MONITOR_LOCAL", "1")

        assert disk_monitor.ssh_command("echo a | tr a b") == "b"

    def test_empty_df_in_local_mode_is_loud(self, monkeypatch, capsys):
        monkeypatch.setenv("DISK_MONITOR_LOCAL", "1")
        with patch.object(disk_monitor, "ssh_command", return_value=""):
            code = disk_monitor.main()

        assert code == 1
        assert "could not check picklelab" in capsys.readouterr().out.lower()


class TestCsvPath:
    """DISK_MONITOR_CSV places the history file."""

    def test_default_is_under_home_state_dir(self, monkeypatch):
        monkeypatch.delenv("DISK_MONITOR_CSV", raising=False)

        assert disk_monitor.csv_path() == Path.home() / ".local/state/picklehome/disk-monitor.csv"

    def test_env_overrides_the_path(self, monkeypatch, tmp_path):
        target = tmp_path / "state" / "h.csv"
        monkeypatch.setenv("DISK_MONITOR_CSV", str(target))
        usage = {"/": {"used_pct": 50, "used_gb": 5.0, "avail_gb": 5.0}}

        disk_monitor.save_history(usage)
        history = disk_monitor.load_history()

        assert target.exists()
        assert [h["mount"] for h in history] == ["/"]


def _history(mount, points):
    """points: list of (minutes_ago, used_gb) at 100GB total."""
    now = datetime.now()
    return [
        {"timestamp": now - timedelta(minutes=m), "mount": mount, "used_pct": float(gb), "used_gb": gb}
        for m, gb in points
    ]


class TestRateAlertsAreNotNoise:
    """Rates extrapolated from a short window, or from a shrinking disk, are not alerts."""

    def test_a_cleanup_does_not_alert(self):
        # The real incident: /srv fell 47.3G -> 45.0G in 25 minutes (prune, CI cleanup).
        usage = {"/srv": {"used_pct": 69, "used_gb": 45.0, "avail_gb": 21.0}}
        history = _history("/srv", [(25, 47.3), (0, 45.0)])

        assert should_alert(usage, history) is False

    def test_a_short_window_does_not_extrapolate_into_an_alert(self):
        # +0.5GB in 25 minutes is ~29GB/day if extrapolated, but it is only 25 minutes of data.
        usage = {"/srv": {"used_pct": 40, "used_gb": 40.5, "avail_gb": 59.5}}
        history = _history("/srv", [(25, 40.0), (0, 40.5)])

        assert should_alert(usage, history) is False

    def test_no_rate_from_less_than_a_day_of_history(self):
        history = _history("/srv", [(23 * 60, 40.0), (0, 44.0)])

        assert calculate_rate(history, "/srv") == (None, None)

    def test_a_new_mount_with_a_few_hours_of_history_does_not_alert(self):
        # /srv/ci-docker, 2026-11-10: 1.5GB from one CI build over 6h read as 6GB/day, 3 days to full.
        usage = {"/srv/ci-docker": {"used_pct": 38, "used_gb": 10.8, "avail_gb": 18.2}}
        history = _history("/srv/ci-docker", [(480, 9.3), (360, 9.3), (0, 10.8)])

        assert should_alert(usage, history) is False

    def test_a_one_off_step_does_not_extrapolate_into_an_alert(self):
        # /srv, 2026-11-10: a migration added 5GB in one day after three flat days.
        usage = {"/srv": {"used_pct": 54, "used_gb": 50.2, "avail_gb": 30.0}}
        history = _history("/srv", [(4300, 45.0), (1320, 45.0), (0, 50.2)])

        assert should_alert(usage, history) is False

    def test_sustained_growth_still_alerts(self):
        # 18GB over 48 hours is 9GB/day with 4 days of runway.
        usage = {"/srv": {"used_pct": 60, "used_gb": 60.0, "avail_gb": 40.0}}
        history = _history("/srv", [(2880, 42.0), (0, 60.0)])

        assert should_alert(usage, history) is True


class TestRateAloneIsNotAnAlert:
    """A fast rate with plenty of runway is not worth a page."""

    def test_fast_rate_with_long_runway_does_not_alert(self):
        # /srv growing 4GB/day with 43.7GB free is ~10.8 days to full.
        usage = {"/srv": {"used_pct": 54, "used_gb": 50.2, "avail_gb": 43.7}}
        history = _history("/srv", [(2880, 42.2), (0, 50.2)])

        assert should_alert(usage, history) is False

    def test_fast_rate_with_short_runway_still_alerts(self):
        usage = {"/srv": {"used_pct": 54, "used_gb": 50.2, "avail_gb": 20.0}}
        history = _history("/srv", [(2880, 42.2), (0, 50.2)])

        assert should_alert(usage, history) is True


class TestAlertContent:
    """Alerts name only the mounts that breach, and say what to do."""

    def test_only_breaching_mounts_are_listed(self):
        usage = {
            "/": {"used_pct": 17, "used_gb": 7.8, "avail_gb": 38.9},
            "/srv": {"used_pct": 85, "used_gb": 85.0, "avail_gb": 15.0},
        }

        message = disk_monitor.build_alert(usage, [])

        assert "/srv" in message
        assert "Used: 17%" not in message

    def test_each_reason_carries_a_what_to_do_line(self):
        usage = {"/srv": {"used_pct": 85, "used_gb": 85.0, "avail_gb": 15.0}}

        message = disk_monitor.build_alert(usage, [])

        assert "just docker-prune-now" in message
        assert "just disk-report" in message


class TestAlertDedupe:
    """The same condition is not re-sent every run."""

    def _reasons(self, kind="warning"):
        return [disk_monitor.Reason("/srv", kind)]

    def test_first_occurrence_sends(self):
        assert disk_monitor.should_send(self._reasons(), None, datetime.now()) is True

    def test_same_reasons_within_a_day_do_not_resend(self):
        now = datetime.now()
        state = disk_monitor.alert_state(self._reasons(), now - timedelta(hours=2))

        assert disk_monitor.should_send(self._reasons(), state, now) is False

    def test_same_reasons_resend_after_a_day(self):
        now = datetime.now()
        state = disk_monitor.alert_state(self._reasons(), now - timedelta(hours=25))

        assert disk_monitor.should_send(self._reasons(), state, now) is True

    def test_escalation_sends_immediately(self):
        now = datetime.now()
        state = disk_monitor.alert_state(self._reasons("warning"), now - timedelta(hours=2))

        assert disk_monitor.should_send(self._reasons("critical"), state, now) is True

    def test_a_new_mount_sends_immediately(self):
        now = datetime.now()
        state = disk_monitor.alert_state(self._reasons(), now - timedelta(hours=2))
        more = self._reasons() + [disk_monitor.Reason("/", "warning")]

        assert disk_monitor.should_send(more, state, now) is True

    def test_main_stays_silent_on_the_second_identical_run(self, monkeypatch, tmp_path, capsys):
        monkeypatch.setenv("DISK_MONITOR_CSV", str(tmp_path / "h.csv"))
        df = "Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/x 104857600 88080384 16777216 84% /srv"
        monkeypatch.setattr(disk_monitor, "ssh_command", lambda cmd: df if cmd.startswith("df") else "")

        disk_monitor.main()
        first = capsys.readouterr().out
        disk_monitor.main()
        second = capsys.readouterr().out

        assert "/srv" in first
        assert second == ""


class _Clock:
    """Stand-in for disk_monitor.datetime whose now() the test moves."""

    def __init__(self, monkeypatch, start):
        self.t = start
        clock = self

        class FakeDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return clock.t

        monkeypatch.setattr(disk_monitor, "datetime", FakeDatetime)

    def advance(self, **kw):
        self.t += timedelta(**kw)


BAD_DF = "Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/x 104857600 88080384 16777216 84% /srv"
GOOD_DF = "Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/x 104857600 41943040 62914560 40% /srv"


class TestAlertClearingHasHysteresis:
    """One clean reading is not recovery; a mount hovering on a threshold must not re-alert every swing."""

    def _setup(self, monkeypatch, tmp_path):
        monkeypatch.setenv("DISK_MONITOR_CSV", str(tmp_path / "h.csv"))
        df = {"v": BAD_DF}
        commands = []

        def fake(cmd):
            commands.append(cmd)
            return df["v"] if cmd.startswith("df") else ""

        monkeypatch.setattr(disk_monitor, "ssh_command", fake)
        return df, commands, _Clock(monkeypatch, datetime(2026, 11, 10, 12, 0))

    def test_a_brief_dip_then_recurrence_stays_quiet(self, monkeypatch, tmp_path, capsys):
        df, _, clock = self._setup(monkeypatch, tmp_path)

        disk_monitor.main()
        assert "/srv" in capsys.readouterr().out

        df["v"] = GOOD_DF
        clock.advance(hours=2)
        disk_monitor.main()
        df["v"] = BAD_DF
        clock.advance(hours=2)
        disk_monitor.main()

        assert capsys.readouterr().out == ""

    def test_staying_clear_long_enough_resets_so_a_recurrence_alerts(self, monkeypatch, tmp_path, capsys):
        df, _, clock = self._setup(monkeypatch, tmp_path)

        disk_monitor.main()
        df["v"] = GOOD_DF
        for _ in range(4):
            clock.advance(hours=2)
            disk_monitor.main()
        df["v"] = BAD_DF
        clock.advance(hours=2)
        capsys.readouterr()
        disk_monitor.main()

        assert "/srv" in capsys.readouterr().out

    def test_a_recurrence_restarts_the_clear_clock(self, monkeypatch, tmp_path, capsys):
        df, _, clock = self._setup(monkeypatch, tmp_path)

        disk_monitor.main()
        df["v"] = GOOD_DF
        clock.advance(hours=4)
        disk_monitor.main()
        df["v"] = BAD_DF
        clock.advance(hours=2)
        disk_monitor.main()
        df["v"] = GOOD_DF
        clock.advance(hours=2)
        disk_monitor.main()
        df["v"] = BAD_DF
        clock.advance(hours=2)
        capsys.readouterr()
        disk_monitor.main()

        assert capsys.readouterr().out == ""


class TestAlertPathIsCheap:
    """The alert never runs du or disk-report; the message points at `just disk-report` instead."""

    def test_main_runs_only_df(self, monkeypatch, tmp_path, capsys):
        monkeypatch.setenv("DISK_MONITOR_CSV", str(tmp_path / "h.csv"))
        critical = "Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/x 104857600 99614720 5242880 95% /srv"
        commands = []

        def fake(cmd):
            commands.append(cmd)
            return critical

        monkeypatch.setattr(disk_monitor, "ssh_command", fake)

        disk_monitor.main()

        out = capsys.readouterr().out
        assert "CRITICAL /srv" in out
        assert len(commands) == 1 and commands[0].startswith("df ")
        assert "just disk-report" in out
