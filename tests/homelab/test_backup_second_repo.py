"""backup.sh and second-repo.sh against real restic repos in a temp dir.

`docker`, `sudo` and `mountpoint` are stubs on PATH; restic is real. picklelab runs
0.16.4, which is also what `apt-get install restic` gives CI. Locally:

    mise exec restic@0.16.4 -- uv run pytest tests/homelab/test_backup_second_repo.py
"""
import json
import os
import shutil
import signal
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from tests.homelab.test_op_units_retry import directives

SERVICE = Path(__file__).resolve().parents[2] / "homelab" / "services" / "backup"

# CI must not skip this quietly, so there a missing restic fails the tests instead.
pytestmark = pytest.mark.skipif(
    shutil.which("restic") is None and not os.environ.get("CI"), reason="restic not installed"
)

STUBS = {
    "docker": 'if [ "$1" = ps ]; then echo fake-db-1; else echo "-- dump"; fi',
    "mountpoint": '[ -e "$FAKE_MOUNTED" ]',
    # `sudo [-u user] [-E] cmd...` runs cmd as us. We can't chown to `backup`.
    "sudo": 'while :; do case "$1" in -u) shift 2 ;; -E) shift ;; *) break ;; esac; done\n'
            '[ "$1" = chown ] && exit 0\n'
            'exec "$@"',
}


class Host:
    """A picklelab stand-in: /srv/data, the primary repo and the second disk."""

    def __init__(self, root: Path):
        self.data = root / "data"
        self.primary = root / "primary"
        self.mount = root / "sandisk"
        self.second = self.mount / "restic"
        self.mounted = root / "mounted"
        bindir = root / "bin"
        for d in (bindir, self.mount, self.data / "openclaw/dumps",
                  self.data / "brineworks-server/dumps", self.data / "bugsink/dumps"):
            d.mkdir(parents=True)
        for name, body in STUBS.items():
            (bindir / name).write_text(f"#!/usr/bin/env bash\n{body}\n")
            (bindir / name).chmod(0o755)
        (self.data / "openclaw/dumps/openclaw.sqlite").write_bytes(os.urandom(4096))
        (self.data / "notes.bin").write_bytes(os.urandom(3_000_000))
        self.mounted.touch()
        self.env = {
            **os.environ,
            "PATH": f"{bindir}:{os.environ['PATH']}",
            "FAKE_MOUNTED": str(self.mounted),
            "BACKUP_DATA_DIR": str(self.data),
            "BACKUP_SECOND_MOUNT": str(self.mount),
            "RESTIC_REPOSITORY": str(self.primary),
            "RESTIC_PASSWORD": "test-only",
            "RESTIC_CACHE_DIR": str(root / "cache"),
        }

    def run(self, *cmd):
        return subprocess.run([str(c) for c in cmd], env=self.env, capture_output=True, text=True)

    def restic(self, repo, *args):
        r = self.run("restic", "-r", repo, *args)
        assert r.returncode == 0, r.stderr
        return r.stdout

    def primary_run(self):
        return self.run(SERVICE / "backup.sh")

    def second_run(self, verb="copy"):
        return self.run(SERVICE / "second-repo.sh", verb)

    def nightly(self):
        """What systemd does: the second unit starts only if the first succeeded."""
        first = self.primary_run()
        return first, (self.second_run() if first.returncode == 0 else None)

    def times(self, repo):
        """Snapshot times. IDs change on copy, times don't."""
        return sorted(s["time"] for s in json.loads(self.restic(repo, "snapshots", "--json")))

    def add_old_snapshots(self, repo, days):
        now = datetime.now()
        for n in days:
            when = (now - timedelta(days=n)).strftime("%Y-%m-%d %H:%M:%S")
            self.restic(repo, "backup", self.data, "--tag", "nightly", "--time", when)


def tree(path):
    return sorted(str(p.relative_to(path)) for p in path.rglob("*"))


@pytest.fixture(scope="module")
def templates(tmp_path_factory):
    """Repos as deploy.sh leaves them, built once: every restic call costs a slow key derivation."""
    h = Host(tmp_path_factory.mktemp("template"))
    h.restic(h.primary, "init")
    r = h.second_run("setup")
    assert r.returncode == 0, r.stderr
    history = h.mount.parent / "history"
    shutil.copytree(h.second, history)
    h.add_old_snapshots(history, range(1, 13))
    return {"primary": h.primary, "second": h.second, "history": history}


@pytest.fixture
def host(tmp_path, templates):
    h = Host(tmp_path)
    shutil.copytree(templates["primary"], h.primary)
    shutil.copytree(templates["second"], h.second)
    return h


@pytest.fixture
def host_with_history(host, templates):
    """The second repo holds 12 daily snapshots, more than its retention keeps."""
    shutil.rmtree(host.second)
    shutil.copytree(templates["history"], host.second)
    return host


def test_normal_run_fills_both_repos(host):
    first, second = host.nightly()

    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    assert len(host.times(host.primary)) == 1
    assert host.times(host.second) == host.times(host.primary)
    host.restic(host.second, "check", "--read-data")


def test_restore_from_the_second_repo_is_byte_identical(host, tmp_path):
    host.nightly()
    shutil.rmtree(host.primary)

    host.restic(host.second, "restore", "latest", "--target", tmp_path / "out")

    restored = tmp_path / "out" / host.data.relative_to("/")
    assert tree(restored) == tree(host.data)
    for f in (p for p in host.data.rglob("*") if p.is_file()):
        assert (restored / f.relative_to(host.data)).read_bytes() == f.read_bytes()


def test_copying_twice_changes_nothing(host):
    host.nightly()
    before = tree(host.second)

    again = host.second_run()

    assert again.returncode == 0, again.stderr
    assert tree(host.second) == before


def test_a_second_night_leaves_both_repos_in_step(host):
    host.nightly()
    (host.data / "notes.bin").write_bytes(os.urandom(100_000))
    first, second = host.nightly()

    assert (first.returncode, second.returncode) == (0, 0)
    assert host.times(host.second) == host.times(host.primary)


def test_unmounted_disk_alerts_and_writes_nothing(host):
    # The mountpoint as it is with the disk gone: an empty directory. It is writable
    # here, so it is the script and not chattr +i that has to hold back.
    shutil.rmtree(host.second)
    host.mounted.unlink()

    first, second = host.nightly()

    assert first.returncode == 0, first.stderr
    assert len(host.times(host.primary)) == 1
    assert second.returncode != 0
    assert "SECOND backup repo" in second.stderr
    assert "not mounted" in second.stderr
    assert tree(host.mount) == []


def test_setup_refuses_when_the_disk_is_not_mounted(host):
    shutil.rmtree(host.second)
    host.mounted.unlink()

    assert host.second_run("check").returncode != 0
    assert host.second_run("setup").returncode != 0
    assert tree(host.mount) == []


def test_second_repo_failure_leaves_the_primary_good(host):
    (host.second / "config").unlink()

    first, second = host.nightly()

    assert first.returncode == 0, first.stderr
    assert second.returncode != 0
    assert "SECOND backup repo" in second.stderr
    assert len(host.times(host.primary)) == 1
    host.restic(host.primary, "check", "--read-data")


def test_retention_applies_to_the_second_repo_after_a_clean_run(host_with_history):
    # The control for the two tests below: these snapshots are prunable.
    host = host_with_history
    assert len(host.times(host.second)) == 12

    _, second = host.nightly()

    assert second.returncode == 0, second.stderr
    assert len(host.times(host.second)) < 12


def test_failed_primary_backup_does_not_touch_the_second_repo(host_with_history):
    host = host_with_history
    before = tree(host.second)
    (host.primary / "config").unlink()

    first, second = host.nightly()

    assert first.returncode != 0
    assert "SECOND" not in first.stderr
    assert second is None
    assert tree(host.second) == before


def test_failed_primary_prune_does_not_touch_the_second_repo(host_with_history):
    host = host_with_history
    before = tree(host.second)
    # A running restic holds a lock: `backup` can share it, `forget --prune` can't.
    with holding_a_lock(host, host.primary):
        first, second = host.nightly()

    assert first.returncode != 0
    assert "restic forget --prune failed" in first.stderr
    assert second is None
    assert tree(host.second) == before


def test_corrupt_primary_data_is_not_copied(host):
    host.nightly()
    before = host.times(host.second)
    old_packs = set((host.primary / "data").rglob("*"))
    (host.data / "new.bin").write_bytes(os.urandom(2_000_000))
    assert host.primary_run().returncode == 0
    for pack in set((host.primary / "data").rglob("*")) - old_packs:
        if pack.is_file():
            pack.chmod(0o600)
            pack.write_bytes(os.urandom(pack.stat().st_size))

    second = host.second_run()

    assert second.returncode != 0
    assert "Nothing was pruned" in second.stderr
    assert host.times(host.second) == before
    host.restic(host.second, "check", "--read-data")


def test_snapshots_deleted_from_the_primary_survive_in_the_second(host):
    host.add_old_snapshots(host.primary, [2, 1])
    host.nightly()
    before = host.times(host.second)
    assert len(before) == 3
    host.restic(host.primary, "forget", "--keep-last", "1", "--prune")

    assert host.second_run().returncode == 0

    assert len(host.times(host.primary)) == 1
    assert host.times(host.second) == before


def test_a_stale_lock_on_the_second_repo_clears_itself(host):
    # What pulling the USB disk mid-run leaves behind.
    with holding_a_lock(host, host.second):
        pass
    assert tree(host.second / "locks") != []

    _, second = host.nightly()

    assert second.returncode == 0, second.stderr


def test_setup_is_idempotent_and_shares_the_primarys_chunker_parameters(host):
    config = (host.second / "config").read_bytes()

    r = host.second_run("setup")

    assert r.returncode == 0, r.stderr
    assert (host.second / "config").read_bytes() == config
    assert (host.second.stat().st_mode & 0o777) == 0o700
    polynomial = [json.loads(host.restic(repo, "cat", "config"))["chunker_polynomial"]
                  for repo in (host.primary, host.second)]
    assert polynomial[0] == polynomial[1]


def test_units_chain_on_success_and_alert_separately():
    primary = directives(SERVICE / "backup.service")
    second = directives(SERVICE / "backup-second-repo.service")

    assert primary["OnSuccess"] == "backup-second-repo.service"
    assert primary["OnFailure"] == second["OnFailure"] == "notify-failure@%n.service"
    assert second["ExecStart"].endswith("/second-repo.sh copy")
    assert second["User"] == "backup"
    assert second["TimeoutStartSec"]


class holding_a_lock:
    """A real restic process with a lock on `repo`, SIGKILLed on exit so the lock stays."""

    def __init__(self, host, repo):
        self.host, self.repo = host, repo

    def __enter__(self):
        self.proc = subprocess.Popen(
            ["restic", "-r", str(self.repo), "backup", "--stdin", "--tag", "other"],
            env=self.host.env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
        )
        deadline = datetime.now() + timedelta(seconds=30)
        while not tree(self.repo / "locks"):
            assert self.proc.poll() is None and datetime.now() < deadline, "restic took no lock"

    def __exit__(self, *exc):
        self.proc.send_signal(signal.SIGKILL)
        self.proc.wait()
        self.proc.stdin.close()
