"""Evaluate solvers against a problem suite and emit JSON plus Markdown."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from htsev.bundle import ProblemBundle
from htsev.evaluate.solvers import SolveResult, Solver
from htsev.runner import run_verifier

FAILURE_MODES = ("valid", "wrong_answer", "format_error", "timeout", "error")


@dataclass
class ProblemEval:
    problem_id: str
    tier: int
    solver: str
    mode: str
    passed: bool
    solve_latency_seconds: float
    verify_latency_seconds: float | None
    asymmetry_ratio: float | None
    solver_error: str | None = None
    verify_reason: str | None = None
    verify_code: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "problem_id": self.problem_id,
            "tier": self.tier,
            "solver": self.solver,
            "mode": self.mode,
            "passed": self.passed,
            "solve_latency_seconds": self.solve_latency_seconds,
            "verify_latency_seconds": self.verify_latency_seconds,
            "asymmetry_ratio": self.asymmetry_ratio,
            "solver_error": self.solver_error,
            "verify_reason": self.verify_reason,
            "verify_code": self.verify_code,
        }


@dataclass
class EvalReport:
    solver: str
    results: list[ProblemEval] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        passed = sum(1 for item in self.results if item.passed)
        modes: dict[str, int] = {mode: 0 for mode in FAILURE_MODES}
        for item in self.results:
            modes[item.mode] = modes.get(item.mode, 0) + 1
        ratios = [item.asymmetry_ratio for item in self.results if item.asymmetry_ratio is not None]
        return {
            "solver": self.solver,
            "problems": len(self.results),
            "passed": passed,
            "failed": len(self.results) - passed,
            "modes": modes,
            "mean_asymmetry_ratio": (sum(ratios) / len(ratios)) if ratios else None,
            "results": [item.to_dict() for item in self.results],
        }

    def to_markdown(self) -> str:
        payload = self.to_dict()
        lines = [
            f"# Evaluation summary: `{self.solver}`",
            "",
            f"- Problems: {payload['problems']}",
            f"- Passed: {payload['passed']}",
            f"- Failed: {payload['failed']}",
            f"- Mean asymmetry ratio: {payload['mean_asymmetry_ratio']}",
            "",
            "| Problem | Tier | Mode | Solve ms | Verify ms | Asymmetry |",
            "| --- | ---: | --- | ---: | ---: | ---: |",
        ]
        for item in self.results:
            verify_ms = (
                f"{item.verify_latency_seconds * 1000:.1f}"
                if item.verify_latency_seconds is not None
                else "—"
            )
            ratio = f"{item.asymmetry_ratio:.3f}" if item.asymmetry_ratio is not None else "—"
            lines.append(
                f"| `{item.problem_id}` | {item.tier} | {item.mode} | "
                f"{item.solve_latency_seconds * 1000:.1f} | {verify_ms} | {ratio} |"
            )
        lines.append("")
        lines.append("## Failure modes")
        lines.append("")
        for mode, count in payload["modes"].items():
            lines.append(f"- `{mode}`: {count}")
        lines.append("")
        return "\n".join(lines)


def _classify(solve: SolveResult, verify_code: str | None, verify_ok: bool | None) -> str:
    if solve.timed_out:
        return "timeout"
    if solve.error:
        return "error"
    if solve.candidate_raw is None:
        return "format_error"
    if verify_ok:
        return "valid"
    if verify_code == "malformed":
        return "format_error"
    if verify_code == "error":
        return "error"
    return "wrong_answer"


def evaluate_problem(bundle: ProblemBundle, solver: Solver) -> ProblemEval:
    timeout = bundle.spec.solver_limits.timeout_seconds
    solve = solver.solve(bundle, timeout)
    if solve.latency_seconds > timeout and not solve.timed_out and solve.error is None:
        solve.timed_out = True
    verify_latency = None
    verify_reason = None
    verify_code = None
    verify_ok = None
    if not solve.timed_out and solve.error is None and solve.candidate_raw is not None:
        run = run_verifier(bundle, candidate_raw=solve.candidate_raw)
        verify_latency = run.latency_seconds
        verify_reason = run.reason
        verify_code = run.code
        verify_ok = run.ok and run.error is None and not run.timed_out
        if run.timed_out or run.error:
            verify_code = "error"
            verify_ok = False
    mode = _classify(solve, verify_code, verify_ok)
    ratio = None
    if verify_latency is not None and verify_latency > 0:
        ratio = solve.latency_seconds / verify_latency
    return ProblemEval(
        problem_id=bundle.id,
        tier=bundle.spec.tier,
        solver=solver.name,
        mode=mode,
        passed=mode == "valid",
        solve_latency_seconds=solve.latency_seconds,
        verify_latency_seconds=verify_latency,
        asymmetry_ratio=ratio,
        solver_error=solve.error,
        verify_reason=verify_reason,
        verify_code=verify_code,
    )


def evaluate_suite(bundles: list[ProblemBundle], solver: Solver) -> EvalReport:
    report = EvalReport(solver=solver.name)
    for bundle in bundles:
        report.results.append(evaluate_problem(bundle, solver))
    return report


def write_eval_outputs(report: EvalReport, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "results.json"
    md_path = out_dir / "summary.md"
    json_path.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
    md_path.write_text(report.to_markdown(), encoding="utf-8")
    return json_path, md_path
