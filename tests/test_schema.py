from __future__ import annotations

import pytest

from htsev.schema import ProblemSpec, SchemaError, VerifyResult


def _minimal_spec(**overrides):
    data = {
        "schema_version": "1.0",
        "id": "demo-problem",
        "title": "Demo",
        "tier": 1,
        "category": "constraint",
        "prompt": "Find a witness.",
        "solution_format": "JSON object",
        "limits": {
            "verifier": {"timeout_seconds": 1.5, "memory_mb": 128},
            "solver": {"timeout_seconds": 5, "memory_mb": 256},
        },
        "metadata": {"tags": ["demo"]},
        "soundness": {
            "valid": [{"id": "canonical", "path": "cases/valid/witness.json"}],
            "invalid": [
                {"id": "empty", "path": "cases/invalid/empty.json", "kind": "empty"},
                {"id": "bad", "path": "cases/invalid/bad.json", "kind": "malformed"},
                {"id": "near", "path": "cases/invalid/near.json", "kind": "near_miss"},
                {"id": "cheat", "path": "cases/invalid/cheat.json", "kind": "cheating"},
            ],
        },
    }
    data.update(overrides)
    return data


def test_problem_spec_round_trip():
    spec = ProblemSpec.from_dict(_minimal_spec())
    again = ProblemSpec.from_dict(spec.to_dict())
    assert again.id == "demo-problem"
    assert again.tier == 1
    assert again.verifier_limits.memory_mb == 128
    assert again.soundness is not None
    assert len(again.soundness.invalid) == 4


def test_rejects_bad_tier_and_id():
    with pytest.raises(SchemaError):
        ProblemSpec.from_dict(_minimal_spec(tier=9))
    with pytest.raises(SchemaError):
        ProblemSpec.from_dict(_minimal_spec(id="bad id"))


def test_rejects_incomplete_soundness():
    data = _minimal_spec()
    data["soundness"]["invalid"] = [
        {"id": "empty", "path": "cases/invalid/empty.json", "kind": "empty"}
    ]
    with pytest.raises(SchemaError):
        ProblemSpec.from_dict(data)


def test_verify_result_requires_consistent_code():
    result = VerifyResult.from_dict(
        {"ok": True, "code": "ok", "reason": "accepted", "metrics": {"n": 1}}
    )
    assert result.ok
    with pytest.raises(SchemaError):
        VerifyResult.from_dict({"ok": True, "code": "reject", "reason": "nope"})
    with pytest.raises(SchemaError):
        VerifyResult.from_dict({"ok": False, "code": "ok", "reason": "bad"})
