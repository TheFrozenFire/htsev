from __future__ import annotations

from htsev.bundle import read_case
from htsev.runner import run_verifier
from htsev.soundness import validate_bundle


EXPECTED_SEED_IDS = {
    "t1-balanced-partition",
    "t1-hop-sequence",
    "t2-independent-set",
    "t2-nonogram",
    "t2-graph-coloring",
    "t2-hamiltonian-cycle",
    "t3-wide-subset-sum",
    "t3-knapsack",
}


def test_seed_suite_spans_all_tiers(seed_bundles):
    assert {bundle.id for bundle in seed_bundles} == EXPECTED_SEED_IDS
    tiers = {bundle.spec.tier for bundle in seed_bundles}
    assert tiers == {1, 2, 3}


def test_each_seed_problem_is_sound(seed_bundles):
    for bundle in seed_bundles:
        report = validate_bundle(bundle, repeats=2)
        assert report.ok, report.to_dict()


def test_seed_witnesses_verify_quickly(seed_bundles):
    for bundle in seed_bundles:
        case = bundle.spec.soundness.valid[0]
        loaded = read_case(bundle, case)
        run = run_verifier(bundle, candidate_raw=loaded.raw)
        assert run.ok, (bundle.id, run.reason)
        assert run.latency_seconds < bundle.spec.verifier_limits.timeout_seconds
