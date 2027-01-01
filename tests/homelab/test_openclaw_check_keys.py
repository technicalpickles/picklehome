"""Tests for homelab/services/openclaw/check-keys.mjs with fetch stubbed, so no API is called.

The script goes in on stdin, the way the runbook runs it. Needs node on PATH.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "homelab" / "services" / "openclaw" / "check-keys.mjs"
KEY = "fake-gemini-key-for-tests"
OK = (200, {"models": []})

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def _google_error(code, status, reason=None):
    # Google quotes the key in some messages, so every error here does.
    return code, {"error": {"code": code, "status": status, "message": f"Consumer 'api_key:{KEY}' said no",
                            "details": [{"reason": reason}] if reason else []}}


def _shim_error(kind):
    return 502, {"error": "all backends failed", "backends": [{"backend": "brave", "kind": kind, "message": "x"}]}


def _run(tmp_path, gemini=OK, brave=OK, key=KEY):
    stub = tmp_path / "stub.mjs"
    stub.write_text(f"""
        const replies = {json.dumps({"gemini": gemini, "brave": brave})};
        globalThis.fetch = async (url, init) => {{
          const google = new URL(url).hostname === "generativelanguage.googleapis.com";
          if (google && init.headers["x-goog-api-key"] !== {json.dumps(KEY)}) throw new Error("no key sent");
          if (url.includes({json.dumps(KEY)})) throw new Error("key in the URL");
          const [status, body] = replies[google ? "gemini" : "brave"];
          return new Response(JSON.stringify(body), {{ status }});
        }};
    """)
    env = {"PATH": os.environ["PATH"], **({"GEMINI_API_KEY": key} if key else {})}
    out = subprocess.run(["node", "--import", stub.as_uri(), "--input-type=module", "-"],
                         input=SCRIPT.read_text(), env=env, capture_output=True, text=True, timeout=30)
    assert KEY not in out.stdout + out.stderr
    lines = {line.split()[0]: line.split()[1] for line in out.stdout.splitlines()}
    return lines, out


@pytest.mark.parametrize("reply, verdict, code", [
    (OK, "OK", 0),
    (_google_error(429, "RESOURCE_EXHAUSTED"), "THROTTLED", 0),
    (_google_error(400, "INVALID_ARGUMENT", "API_KEY_INVALID"), "BAD", 1),
    (_google_error(403, "PERMISSION_DENIED"), "BAD", 1),
    (_google_error(401, "UNAUTHENTICATED"), "BAD", 1),
    (_google_error(400, "FAILED_PRECONDITION"), "UNKNOWN", 1),
    (_google_error(503, "UNAVAILABLE"), "UNKNOWN", 1),
])
def test_gemini_verdicts(tmp_path, reply, verdict, code):
    lines, out = _run(tmp_path, gemini=reply)
    assert (lines, out.returncode) == ({"gemini": verdict, "brave": "OK"}, code), out.stderr


@pytest.mark.parametrize("kind, verdict, code", [
    ("rate_limit", "THROTTLED", 0), ("auth", "BAD", 1), ("timeout", "UNKNOWN", 1),
])
def test_brave_verdicts(tmp_path, kind, verdict, code):
    lines, out = _run(tmp_path, brave=_shim_error(kind))
    assert (lines, out.returncode) == ({"gemini": "OK", "brave": verdict}, code), out.stderr


def test_missing_gemini_key_is_bad(tmp_path):
    lines, out = _run(tmp_path, key=None)
    assert (lines["gemini"], out.returncode) == ("BAD", 1)
