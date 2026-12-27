"""Verifier execution without a subprocess, which is what the Worker uses."""

from __future__ import annotations

from htsev.bundle import default_suite_dir, load_bundle, read_case
from htsev.runner import run_verifier


def test_inprocess_verifier_grades_a_seed_witness(monkeypatch) -> None:
    monkeypatch.setenv("HTSEV_INPROCESS_VERIFIER", "1")
    bundle = load_bundle(default_suite_dir() / "t1-balanced-partition")
    witness = read_case(bundle, bundle.spec.soundness.valid[0])
    accepted = run_verifier(bundle, candidate_raw=witness.raw)
    assert accepted.ok
    assert accepted.code == "ok"
    rejected = run_verifier(bundle, candidate_raw="{}")
    assert not rejected.ok
    assert rejected.error is None
