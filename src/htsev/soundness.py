"""Soundness validation for problem verifiers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from htsev.bundle import ProblemBundle, read_case
from htsev.hygiene import check_verifier_file
from htsev.runner import VerifyRun, run_verifier

BUILTIN_MALFORMED = (
    ("builtin-empty-stdin", ""),
    ("builtin-not-json", "this is not json"),
    ("builtin-null", "null"),
    ("builtin-array", "[]"),
    ("builtin-number", "42"),
    ("builtin-truncated", '{"partial":'),
)


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str
    latency_seconds: float | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"name": self.name, "ok": self.ok, "detail": self.detail}
        if self.latency_seconds is not None:
            payload["latency_seconds"] = self.latency_seconds
        return payload


@dataclass
class SoundnessReport:
    problem_id: str
    ok: bool
    checks: list[CheckResult] = field(default_factory=list)
    max_verify_latency_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "problem_id": self.problem_id,
            "ok": self.ok,
            "max_verify_latency_seconds": self.max_verify_latency_seconds,
            "checks": [check.to_dict() for check in self.checks],
            "failed": [check.to_dict() for check in self.checks if not check.ok],
        }

    def summary(self) -> str:
        status = "PASS" if self.ok else "FAIL"
        failed = sum(1 for check in self.checks if not check.ok)
        return (
            f"{self.problem_id}: {status} "
            f"({len(self.checks) - failed}/{len(self.checks)} checks, "
            f"max verify {self.max_verify_latency_seconds * 1000:.1f} ms)"
        )


def _record_latency(report: SoundnessReport, run: VerifyRun) -> None:
    report.max_verify_latency_seconds = max(
        report.max_verify_latency_seconds, run.latency_seconds
    )


def _run_raw(bundle: ProblemBundle, raw: str) -> VerifyRun:
    return run_verifier(bundle, candidate_raw=raw)


def validate_bundle(
    bundle: ProblemBundle,
    *,
    repeats: int = 3,
    latency_budget_seconds: float | None = None,
) -> SoundnessReport:
    report = SoundnessReport(problem_id=bundle.id, ok=True)
    budget = (
        latency_budget_seconds
        if latency_budget_seconds is not None
        else bundle.spec.verifier_limits.timeout_seconds
    )

    hygiene = check_verifier_file(bundle.verifier_path)
    report.checks.append(
        CheckResult(
            name="hygiene",
            ok=hygiene.ok,
            detail="clean" if hygiene.ok else "; ".join(hygiene.issues),
        )
    )

    if bundle.spec.soundness is None:
        report.checks.append(
            CheckResult(name="soundness-spec", ok=False, detail="missing soundness cases")
        )
        report.ok = False
        return report

    for case in bundle.spec.soundness.valid:
        loaded = read_case(bundle, case)
        runs: list[VerifyRun] = []
        for _ in range(max(1, repeats)):
            run = _run_raw(bundle, loaded.raw)
            runs.append(run)
            _record_latency(report, run)
        first = runs[0]
        accepted = first.ok and first.code == "ok" and not first.timed_out and first.error is None
        report.checks.append(
            CheckResult(
                name=f"valid:{case.id}",
                ok=accepted,
                detail=first.reason if accepted else f"expected accept, got {first.code}: {first.reason}",
                latency_seconds=first.latency_seconds,
            )
        )
        deterministic = all(
            (run.ok, run.code, run.reason, run.metrics) == (first.ok, first.code, first.reason, first.metrics)
            for run in runs[1:]
        )
        report.checks.append(
            CheckResult(
                name=f"determinism:{case.id}",
                ok=deterministic,
                detail="stable across repeats" if deterministic else "verifier output changed across repeats",
            )
        )
        fast = all((not run.timed_out) and run.latency_seconds <= budget for run in runs)
        report.checks.append(
            CheckResult(
                name=f"latency:{case.id}",
                ok=fast,
                detail=(
                    f"max {max(run.latency_seconds for run in runs) * 1000:.1f} ms "
                    f"within {budget * 1000:.0f} ms"
                    if fast
                    else "verification exceeded latency budget or timed out"
                ),
                latency_seconds=max(run.latency_seconds for run in runs),
            )
        )

    for case in bundle.spec.soundness.invalid:
        loaded = read_case(bundle, case)
        run = _run_raw(bundle, loaded.raw)
        _record_latency(report, run)
        rejected = (not run.ok) and (not run.timed_out) and run.error is None and run.code in {"reject", "malformed"}
        report.checks.append(
            CheckResult(
                name=f"invalid:{case.id}",
                ok=rejected,
                detail=(
                    f"rejected ({case.kind}): {run.reason}"
                    if rejected
                    else f"expected reject, got ok={run.ok} code={run.code} error={run.error} reason={run.reason}"
                ),
                latency_seconds=run.latency_seconds,
            )
        )

    for probe_id, raw in BUILTIN_MALFORMED:
        run = _run_raw(bundle, raw)
        _record_latency(report, run)
        rejected = (not run.ok) and (not run.timed_out) and run.error is None
        report.checks.append(
            CheckResult(
                name=f"malformed:{probe_id}",
                ok=rejected,
                detail=run.reason if rejected else f"malformed probe was not rejected cleanly: {run.reason}",
                latency_seconds=run.latency_seconds,
            )
        )

    report.ok = all(check.ok for check in report.checks)
    return report


def validate_suite(
    bundles: list[ProblemBundle],
    *,
    repeats: int = 3,
) -> list[SoundnessReport]:
    return [validate_bundle(bundle, repeats=repeats) for bundle in bundles]
