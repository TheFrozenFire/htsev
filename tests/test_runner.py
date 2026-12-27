from __future__ import annotations

from htsev.runner import run_verifier_source
from htsev.schema import ResourceLimits

LIMITS = ResourceLimits(timeout_seconds=2.0, memory_mb=256)

ACCEPTING = '''
import json, sys

def verify(candidate):
    if candidate == {"x": 1}:
        return {"ok": True, "code": "ok", "reason": "accepted", "metrics": {"x": 1}}
    return {"ok": False, "code": "reject", "reason": "nope", "metrics": {}}

def main():
    raw = sys.stdin.read()
    try:
        candidate = json.loads(raw) if raw.strip() else None
    except json.JSONDecodeError:
        json.dump({"ok": False, "code": "malformed", "reason": "bad json", "metrics": {}}, sys.stdout)
        return
    json.dump(verify(candidate), sys.stdout)

if __name__ == "__main__":
    main()
'''

SLEEPING = '''
import json, sys, time

def verify(candidate):
    return {"ok": True, "code": "ok", "reason": "late", "metrics": {}}

def main():
    time.sleep(5)
    json.dump(verify(None), sys.stdout)

if __name__ == "__main__":
    main()
'''

MEMORY_HOG = '''
import json, sys

def verify(candidate):
    blob = bytearray(80 * 1024 * 1024)
    return {"ok": True, "code": "ok", "reason": str(len(blob)), "metrics": {}}

def main():
    json.dump(verify(None), sys.stdout)

if __name__ == "__main__":
    main()
'''

BAD_OUTPUT = '''
import sys

def verify(candidate):
    return None

def main():
    sys.stdout.write("not-json")

if __name__ == "__main__":
    main()
'''


def test_runner_accepts_valid_candidate():
    run = run_verifier_source(ACCEPTING, '{"x": 1}', LIMITS)
    assert run.ok
    assert run.code == "ok"
    assert run.metrics["x"] == 1
    assert run.latency_seconds < 2.0


def test_runner_rejects_wrong_candidate():
    run = run_verifier_source(ACCEPTING, '{"x": 2}', LIMITS)
    assert not run.ok
    assert run.code == "reject"


def test_runner_timeout():
    limits = ResourceLimits(timeout_seconds=0.4, memory_mb=256)
    run = run_verifier_source(SLEEPING, "{}", limits)
    assert run.timed_out
    assert not run.ok
    assert run.error == "timeout"


def test_runner_memory_limit():
    limits = ResourceLimits(timeout_seconds=2.0, memory_mb=48)
    run = run_verifier_source(MEMORY_HOG, "{}", limits)
    assert not run.ok
    assert run.error in {"nonzero_exit", "timeout", "bad_output"} or run.code == "error"


def test_runner_bad_output():
    run = run_verifier_source(BAD_OUTPUT, "{}", LIMITS)
    assert not run.ok
    assert run.error == "bad_output"
