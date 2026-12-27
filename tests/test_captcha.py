from __future__ import annotations

import json
from pathlib import Path

from htsev.captcha import SUBMIT_LIMIT, CaptchaError, ChallengeStore, public_problem
from htsev.cli import main


def _witness_text(store: ChallengeStore, challenge_id: str) -> str:
    return store.canonical_witness_raw(challenge_id)


def test_issue_hides_witness_and_submit_grades_it(tmp_path: Path):
    store = ChallengeStore(tmp_path)
    record = store.issue(family="hop_sequence", tier=1, seed=3)
    public = store.describe(record.challenge_id)
    encoded = json.dumps(public)
    witness = _witness_text(store, record.challenge_id)
    assert "verifier_source" not in encoded
    assert "seed" not in public
    on_disk = json.loads((tmp_path / record.challenge_id / "challenge.json").read_text(encoding="utf-8"))
    assert "seed" in on_disk
    assert "cases" not in public["problem"]
    assert witness.strip() not in encoded
    assert public["problem"]["prompt"]
    assert public["accepted"] is False
    assert public["closed"] is False
    assert public["attempt_limit"] == SUBMIT_LIMIT
    assert on_disk["seed"] == 3

    rejected = store.submit(record.challenge_id, "{}")
    assert rejected["ok"] is False
    assert rejected["attempts"] == 1
    assert rejected["accepted"] is False

    accepted = store.submit(record.challenge_id, witness)
    assert accepted["ok"] is True
    assert accepted["code"] == "ok"
    assert accepted["attempts"] == 2
    assert accepted["accepted"] is True
    assert store.describe(record.challenge_id)["accepted"] is True


def test_submit_closes_at_the_attempt_limit_and_after_accept(tmp_path: Path):
    store = ChallengeStore(tmp_path)
    record = store.issue(family="hop_sequence", tier=1, seed=4)
    for index in range(SUBMIT_LIMIT):
        graded = store.submit(record.challenge_id, "{}")
        assert graded["ok"] is False
        assert graded["attempts"] == index + 1
        assert graded["closed"] is (index + 1 == SUBMIT_LIMIT)
    try:
        store.submit(record.challenge_id, "{}")
    except CaptchaError as exc:
        assert exc.status == 409
        assert "attempt limit" in exc.message
    else:
        raise AssertionError("a submission past the limit should be refused")
    assert store.describe(record.challenge_id)["attempts"] == SUBMIT_LIMIT

    accepted = store.issue(family="hop_sequence", tier=1, seed=6)
    witness = store.canonical_witness_raw(accepted.challenge_id)
    assert store.submit(accepted.challenge_id, witness)["accepted"] is True
    try:
        store.submit(accepted.challenge_id, witness)
    except CaptchaError as exc:
        assert exc.status == 409
        assert "already accepted" in exc.message
    else:
        raise AssertionError("a second submission after accept should be refused")
    assert store.describe(accepted.challenge_id)["attempts"] == 1


def test_public_problem_omits_verifier(tmp_path: Path):
    store = ChallengeStore(tmp_path)
    record = store.issue(family="balanced_partition", tier=None, seed=8)
    bundle_dir = tmp_path / record.challenge_id
    from htsev.bundle import load_bundle

    bundle = load_bundle(bundle_dir)
    payload = public_problem(bundle)
    assert set(payload) == {
        "id",
        "title",
        "tier",
        "category",
        "prompt",
        "solution_format",
        "limits",
        "family",
        "instance",
    }
    assert payload["family"] == "balanced_partition"
    assert (bundle_dir / "verifier.py").is_file()
    assert (bundle_dir / "challenge.json").is_file()


def test_unknown_challenge_and_bad_family(tmp_path: Path):
    store = ChallengeStore(tmp_path)
    try:
        store.describe("not-a-challenge")
    except FileNotFoundError:
        pass
    else:
        raise AssertionError("malformed id should be missing")
    try:
        store.issue(family="not-a-family", tier=None, seed=1)
    except Exception as exc:
        assert "unknown family" in str(exc)
    else:
        raise AssertionError("unknown family should fail")


def test_cli_captcha_issue_show_submit(tmp_path: Path, capsys):
    store_dir = tmp_path / "store"
    assert (
        main(
            [
                "captcha",
                "issue",
                "--family",
                "hop_sequence",
                "--seed",
                "5",
                "--store",
                str(store_dir),
                "--json",
            ]
        )
        == 0
    )
    issued = json.loads(capsys.readouterr().out)
    challenge_id = issued["challenge_id"]
    assert "def verify" not in json.dumps(issued)
    assert "verifier_source" not in json.dumps(issued)
    witness = ChallengeStore(store_dir).canonical_witness_raw(challenge_id)
    witness_path = tmp_path / "witness.json"
    witness_path.write_text(witness, encoding="utf-8")
    assert (
        main(
            [
                "captcha",
                "submit",
                challenge_id,
                "--candidate",
                str(witness_path),
                "--store",
                str(store_dir),
                "--json",
            ]
        )
        == 0
    )
    graded = json.loads(capsys.readouterr().out)
    assert graded["ok"] is True
    assert main(["captcha", "show", "missing", "--store", str(store_dir)]) == 2
