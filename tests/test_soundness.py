from __future__ import annotations

from pathlib import Path

from htsev.bundle import load_bundle, write_bundle
from htsev.generate.templates import OfflineTemplateGenerator
from htsev.soundness import validate_bundle


def test_soundness_detects_accepting_invalid_witness(tmp_path: Path):
    problem = OfflineTemplateGenerator().generate("hop_sequence", 1, "broken-sequence")
    # Point an invalid case at the valid witness so the checker must fail.
    files = dict(problem.files)
    files["cases/invalid/near_miss.json"] = files["cases/valid/witness.json"]
    path = write_bundle(tmp_path, problem.spec, problem.verifier_source, files)
    report = validate_bundle(load_bundle(path), repeats=1)
    assert not report.ok
    assert any(check.name.startswith("invalid:") and not check.ok for check in report.checks)


def test_soundness_detects_nondeterministic_verifier(tmp_path: Path):
    problem = OfflineTemplateGenerator().generate("hop_sequence", 1, "flaky-sequence")
    flaky = problem.verifier_source.replace(
        '{"sum": total, "primes": prime_count}',
        '{"sum": total, "primes": prime_count, "nonce": id([])}',
    )
    path = write_bundle(tmp_path, problem.spec, flaky, problem.files)
    report = validate_bundle(load_bundle(path), repeats=3)
    assert not report.ok
    assert any(check.name.startswith("determinism:") and not check.ok for check in report.checks)
