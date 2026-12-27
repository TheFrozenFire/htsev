from __future__ import annotations

from pathlib import Path

from htsev.evaluate.harness import evaluate_suite, write_eval_outputs
from htsev.evaluate.solvers import BaselineSolver, NaiveSolver, OracleSolver


def test_oracle_solver_passes_seed_suite(seed_bundles):
    report = evaluate_suite(seed_bundles, OracleSolver())
    assert report.results
    assert all(item.mode == "valid" and item.passed for item in report.results)
    assert all(item.verify_latency_seconds is not None for item in report.results)
    assert all(
        item.asymmetry_ratio is not None and item.asymmetry_ratio >= 0 for item in report.results
    )


def test_baseline_misses_coloring_cycle_and_knapsack(seed_bundles):
    wanted = {"t2-graph-coloring", "t2-hamiltonian-cycle", "t3-knapsack"}
    bundles = [bundle for bundle in seed_bundles if bundle.id in wanted]
    report = evaluate_suite(bundles, BaselineSolver())
    assert {item.problem_id for item in report.results} == wanted
    assert all(not item.passed for item in report.results)


def test_naive_solver_fails_seed_suite(seed_bundles):
    report = evaluate_suite(seed_bundles, NaiveSolver())
    assert all(not item.passed for item in report.results)
    assert all(item.mode in {"wrong_answer", "format_error"} for item in report.results)


def test_eval_writes_json_and_markdown(seed_bundles, tmp_path: Path):
    report = evaluate_suite(seed_bundles[:1], BaselineSolver())
    json_path, md_path = write_eval_outputs(report, tmp_path)
    assert json_path.is_file()
    assert md_path.is_file()
    text = md_path.read_text(encoding="utf-8")
    assert "Evaluation summary" in text
    assert seed_bundles[0].id in text
