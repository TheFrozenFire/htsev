"""Isolated subprocess runner for problem verifiers."""

from __future__ import annotations

import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from htsev.bundle import ProblemBundle, candidate_stdin
from htsev.schema import ResourceLimits, SchemaError, VerifyResult

SANDBOX_PATH = Path(__file__).resolve().parent / "sandbox.py"
_VERIFY_SLOTS = threading.BoundedSemaphore(max(1, int(os.environ.get("HTSEV_VERIFY_CONCURRENCY", "4"))))
_VERIFY_WAIT_SECONDS = float(os.environ.get("HTSEV_VERIFY_WAIT_SECONDS", "8"))


@dataclass
class VerifyRun:
    ok: bool
    code: str
    reason: str
    metrics: dict[str, Any] = field(default_factory=dict)
    latency_seconds: float = 0.0
    timed_out: bool = False
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    error: str | None = None

    def to_result(self) -> VerifyResult:
        return VerifyResult(ok=self.ok, code=self.code, reason=self.reason, metrics=self.metrics)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "code": self.code,
            "reason": self.reason,
            "metrics": dict(self.metrics),
            "latency_seconds": self.latency_seconds,
            "timed_out": self.timed_out,
            "exit_code": self.exit_code,
            "error": self.error,
        }


def _kill_process(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=1)
    except subprocess.TimeoutExpired:
        pass


def _parse_stdout(stdout: str) -> VerifyResult:
    text = stdout.strip()
    if not text:
        raise SchemaError("verifier produced empty stdout")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SchemaError(f"verifier stdout is not JSON: {exc}") from exc
    return VerifyResult.from_dict(payload)


def _verifier_site_paths() -> str:
    paths: list[str] = []
    for entry in sys.path:
        if entry and Path(entry).is_dir():
            paths.append(entry)
    try:
        import site
    except ImportError:
        site = None
    if site is not None:
        getsitepackages = getattr(site, "getsitepackages", None)
        if callable(getsitepackages):
            paths.extend(path for path in getsitepackages() if path)
        getusersitepackages = getattr(site, "getusersitepackages", None)
        if callable(getusersitepackages):
            user_site = getusersitepackages()
            if user_site:
                paths.append(user_site)
    unique: list[str] = []
    seen: set[str] = set()
    for path in paths:
        if path not in seen:
            seen.add(path)
            unique.append(path)
    return os.pathsep.join(unique)


def _use_inprocess() -> bool:
    if os.environ.get("HTSEV_INPROCESS_VERIFIER") == "1":
        return True
    return sys.platform == "emscripten"


def run_verifier_inprocess(
    verifier_source: str,
    candidate_raw: str,
    limits: ResourceLimits,
) -> VerifyRun:
    """Run a verifier inside this interpreter.

    Cloudflare Workers have no process spawn. The verifier is still our generated
    checker: the candidate is data on stdin, not code.
    """
    started = time.perf_counter()
    stdout_buf = io.StringIO()
    stdin_buf = io.StringIO(candidate_raw)
    previous_in, previous_out = sys.stdin, sys.stdout
    try:
        sys.stdin = stdin_buf
        sys.stdout = stdout_buf
        namespace: dict[str, Any] = {"__name__": "__main__"}
        exec(compile(verifier_source, "<htsev-verifier>", "exec"), namespace)
    except Exception as exc:
        latency = time.perf_counter() - started
        return VerifyRun(
            ok=False,
            code="error",
            reason=f"verifier failed: {exc}",
            latency_seconds=latency,
            error=str(exc),
        )
    finally:
        sys.stdin = previous_in
        sys.stdout = previous_out
    latency = time.perf_counter() - started
    if latency > limits.timeout_seconds:
        return VerifyRun(
            ok=False,
            code="error",
            reason=f"verifier timed out after {limits.timeout_seconds:.3f}s",
            latency_seconds=latency,
            timed_out=True,
            error="timeout",
            stdout=stdout_buf.getvalue(),
        )
    try:
        result = _parse_stdout(stdout_buf.getvalue())
    except SchemaError as exc:
        return VerifyRun(
            ok=False,
            code="error",
            reason=str(exc),
            latency_seconds=latency,
            stdout=stdout_buf.getvalue(),
            error="bad_output",
        )
    return VerifyRun(
        ok=result.ok,
        code=result.code,
        reason=result.reason,
        metrics=result.metrics,
        latency_seconds=latency,
        stdout=stdout_buf.getvalue(),
    )


def run_verifier_source(
    verifier_source: str,
    candidate_raw: str,
    limits: ResourceLimits,
    *,
    extra_files: dict[str, str] | None = None,
) -> VerifyRun:
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="htsev-verify-") as tmp:
        tmp_path = Path(tmp)
        verifier_path = tmp_path / "verifier.py"
        verifier_path.write_text(verifier_source, encoding="utf-8")
        if extra_files:
            for name, content in extra_files.items():
                (tmp_path / name).write_text(content, encoding="utf-8")
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "HOME": str(tmp_path),
            "TMPDIR": str(tmp_path),
            "HTSEV_MEM_MB": str(limits.memory_mb),
            "HTSEV_CPU_SEC": str(limits.timeout_seconds),
            "HTSEV_SITE_PATHS": _verifier_site_paths(),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
        }
        cmd = [
            sys.executable,
            "-I",
            "-B",
            str(SANDBOX_PATH),
            str(verifier_path),
        ]
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(tmp_path),
                env=env,
                text=True,
                start_new_session=True,
            )
        except OSError as exc:
            latency = time.perf_counter() - started
            return VerifyRun(
                ok=False,
                code="error",
                reason=f"failed to spawn verifier: {exc}",
                latency_seconds=latency,
                error=str(exc),
            )
        try:
            stdout, stderr = proc.communicate(
                input=candidate_raw,
                timeout=limits.timeout_seconds,
            )
        except subprocess.TimeoutExpired:
            _kill_process(proc)
            stdout, stderr = proc.communicate()
            latency = time.perf_counter() - started
            return VerifyRun(
                ok=False,
                code="error",
                reason=f"verifier timed out after {limits.timeout_seconds:.3f}s",
                latency_seconds=latency,
                timed_out=True,
                exit_code=proc.returncode,
                stdout=stdout or "",
                stderr=stderr or "",
                error="timeout",
            )
        latency = time.perf_counter() - started
        if proc.returncode != 0:
            reason = f"verifier exited with code {proc.returncode}"
            if stderr.strip():
                reason = f"{reason}: {stderr.strip().splitlines()[-1]}"
            return VerifyRun(
                ok=False,
                code="error",
                reason=reason,
                latency_seconds=latency,
                exit_code=proc.returncode,
                stdout=stdout or "",
                stderr=stderr or "",
                error="nonzero_exit",
            )
        try:
            result = _parse_stdout(stdout or "")
        except SchemaError as exc:
            return VerifyRun(
                ok=False,
                code="error",
                reason=str(exc),
                latency_seconds=latency,
                exit_code=proc.returncode,
                stdout=stdout or "",
                stderr=stderr or "",
                error="bad_output",
            )
        return VerifyRun(
            ok=result.ok,
            code=result.code,
            reason=result.reason,
            metrics=result.metrics,
            latency_seconds=latency,
            exit_code=proc.returncode,
            stdout=stdout or "",
            stderr=stderr or "",
        )


def run_verifier(
    bundle: ProblemBundle,
    candidate: Any | None = None,
    *,
    candidate_raw: str | None = None,
    limits: ResourceLimits | None = None,
) -> VerifyRun:
    if candidate_raw is None:
        if candidate is None:
            candidate_raw = ""
        elif isinstance(candidate, str):
            candidate_raw = candidate
        else:
            candidate_raw = candidate_stdin(candidate)
    source = bundle.verifier_path.read_text(encoding="utf-8")
    if _use_inprocess():
        return run_verifier_inprocess(source, candidate_raw, limits or bundle.spec.verifier_limits)
    acquired = _VERIFY_SLOTS.acquire(timeout=_VERIFY_WAIT_SECONDS)
    if not acquired:
        return VerifyRun(
            ok=False,
            code="error",
            reason="verifier capacity exhausted",
            error="busy",
        )
    try:
        return run_verifier_source(
            source,
            candidate_raw,
            limits or bundle.spec.verifier_limits,
        )
    finally:
        _VERIFY_SLOTS.release()
