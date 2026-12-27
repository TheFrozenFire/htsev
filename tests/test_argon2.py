from __future__ import annotations

import json
from pathlib import Path

from htsev.bundle import load_bundle, write_bundle
from htsev.generate.templates import (
    ARGON2_DIFFICULTY_BITS,
    OfflineTemplateGenerator,
    _argon2_digest,
    _leading_zero_bits,
)
from htsev.hygiene import check_verifier_source
from htsev.runner import run_verifier
from htsev.soundness import validate_bundle


def test_argon2_import_is_allowlisted_and_other_third_party_imports_are_not():
    allowed = '''
import json
import sys
from argon2.low_level import Type, hash_secret_raw

def verify(candidate):
    return {"ok": False, "code": "reject", "reason": "no", "metrics": {}}

def main():
    json.dump(verify(None), sys.stdout)
'''
    report = check_verifier_source(allowed)
    assert report.ok, report.issues
    denied = allowed.replace("from argon2.low_level import Type, hash_secret_raw", "import requests")
    report = check_verifier_source(denied)
    assert not report.ok


def test_argon2_pow_generation_and_verification(tmp_path: Path):
    problem = OfflineTemplateGenerator().generate("argon2_pow", 7, "gen-argon2-demo")
    path = write_bundle(tmp_path, problem.spec, problem.verifier_source, problem.files)
    bundle = load_bundle(path)
    report = validate_bundle(bundle, repeats=1)
    assert report.ok, report.to_dict()
    witness = json.loads(problem.files["cases/valid/witness.json"])
    digest = _argon2_digest(problem.spec.metadata["instance"]["challenge"], witness["nonce"])
    assert _leading_zero_bits(digest) >= ARGON2_DIFFICULTY_BITS
    accepted = run_verifier(bundle, candidate=witness)
    assert accepted.ok, accepted.reason
    rejected = run_verifier(bundle, candidate={"nonce": "0"})
    assert not rejected.ok


def test_hybrid_preimage_requires_structure_and_hash(tmp_path: Path):
    problem = OfflineTemplateGenerator().generate("hybrid_preimage", 13, "gen-hybrid-demo")
    path = write_bundle(tmp_path, problem.spec, problem.verifier_source, problem.files)
    bundle = load_bundle(path)
    report = validate_bundle(bundle, repeats=1)
    assert report.ok, report.to_dict()
    witness = json.loads(problem.files["cases/valid/witness.json"])
    nonce = witness["nonce"]
    digit_sum = problem.spec.metadata["instance"]["digit_sum"]
    assert len(nonce) >= 3
    assert sum(int(ch) for ch in nonce) == digit_sum
    digest = _argon2_digest(problem.spec.metadata["instance"]["challenge"], nonce)
    assert _leading_zero_bits(digest) >= ARGON2_DIFFICULTY_BITS
    rejected = run_verifier(bundle, candidate={"nonce": "999"})
    assert not rejected.ok
