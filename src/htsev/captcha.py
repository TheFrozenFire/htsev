"""Agent CAPTCHA feed.

A challenge is a freshly generated problem whose public view is the prompt,
the witness format, and the instance. The known witness, the verifier source,
and the soundness cases stay on disk and are not part of the feed.
"""

from __future__ import annotations

import json
import re
import secrets
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from htsev.bundle import load_bundle, read_case, write_bundle
from htsev.generate.templates import FAMILIES, FAMILY_TIERS, OfflineTemplateGenerator, families_for_tier
from htsev.runner import run_verifier
from htsev.soundness import validate_bundle

CHALLENGE_ID_RE = re.compile(r"^c[0-9a-f]{16}$")
RECORD_FILENAME = "challenge.json"
MAX_ISSUE_ATTEMPTS = 4
SUBMIT_LIMIT = 5


class CaptchaError(Exception):
    """A challenge could not be issued or loaded."""

    def __init__(self, message: str, *, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass
class ChallengeRecord:
    challenge_id: str
    family: str
    tier: int
    seed: int
    attempts: int = 0
    accepted: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "challenge_id": self.challenge_id,
            "family": self.family,
            "tier": self.tier,
            "seed": self.seed,
            "attempts": self.attempts,
            "accepted": self.accepted,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChallengeRecord:
        return cls(
            challenge_id=str(data["challenge_id"]),
            family=str(data["family"]),
            tier=int(data["tier"]),
            seed=int(data["seed"]),
            attempts=int(data.get("attempts") or 0),
            accepted=bool(data.get("accepted")),
        )


def resolve_family(family: str | None, tier: int | None, seed: int) -> str:
    if tier is not None and tier not in (1, 2, 3):
        raise CaptchaError("tier must be 1, 2, or 3")
    if family is not None and family not in FAMILIES:
        raise CaptchaError(f"unknown family {family}")
    if family is not None and tier is not None and FAMILY_TIERS[family] != tier:
        raise CaptchaError("family does not belong to the selected tier")
    if family is not None:
        return family
    names = families_for_tier(tier)
    if not names:
        raise CaptchaError(f"no families for tier {tier}")
    return names[seed % len(names)]


def public_problem(bundle) -> dict[str, Any]:
    """Fields an agent is allowed to see. No witness and no verifier."""
    metadata = bundle.spec.metadata
    instance = metadata.get("instance")
    return {
        "id": bundle.id,
        "title": bundle.spec.title,
        "tier": bundle.spec.tier,
        "category": bundle.spec.category,
        "prompt": bundle.spec.prompt,
        "solution_format": bundle.spec.solution_format,
        "limits": {
            "verifier": bundle.spec.verifier_limits.to_dict(),
            "solver": bundle.spec.solver_limits.to_dict(),
        },
        "family": metadata.get("family"),
        "instance": instance if isinstance(instance, dict) else None,
    }


class ChallengeStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def issue(self, *, family: str | None, tier: int | None, seed: int) -> ChallengeRecord:
        with self._lock:
            return self._issue(family=family, tier=tier, seed=seed)

    def describe(self, challenge_id: str) -> dict[str, Any]:
        with self._lock:
            record = self._read_record(challenge_id)
            bundle = load_bundle(self._dir(challenge_id))
            return self._public_record(record, bundle)

    def submit(self, challenge_id: str, candidate_raw: str) -> dict[str, Any]:
        with self._lock:
            record = self._read_record(challenge_id)
            if record.accepted:
                raise CaptchaError("challenge already accepted", status=409)
            if record.attempts >= SUBMIT_LIMIT:
                raise CaptchaError("attempt limit reached", status=409)
            bundle = load_bundle(self._dir(challenge_id))
            run = run_verifier(bundle, candidate_raw=candidate_raw)
            record.attempts += 1
            if run.ok:
                record.accepted = True
            self._write_record(record)
            return {
                "challenge_id": record.challenge_id,
                "attempts": record.attempts,
                "attempt_limit": SUBMIT_LIMIT,
                "accepted": record.accepted,
                "closed": self._closed(record),
                "ok": run.ok,
                "code": run.code,
                "reason": run.reason,
                "latency_ms": round(run.latency_seconds * 1000, 3),
                "timed_out": run.timed_out,
                "metrics": dict(run.metrics),
            }

    def _issue(self, *, family: str | None, tier: int | None, seed: int) -> ChallengeRecord:
        chosen = resolve_family(family, tier, seed)
        challenge_id = self._fresh_id()
        generator = OfflineTemplateGenerator()
        problem = None
        used_seed = seed
        for offset in range(MAX_ISSUE_ATTEMPTS):
            used_seed = seed + offset
            candidate = generator.generate(chosen, used_seed, challenge_id)
            candidate.spec.metadata["source"] = "captcha"
            if self._is_sound(candidate):
                problem = candidate
                break
        if problem is None:
            raise CaptchaError(
                f"could not issue a sound {chosen} challenge",
                status=500,
            )
        write_bundle(self.root, problem.spec, problem.verifier_source, problem.files)
        record = ChallengeRecord(
            challenge_id=challenge_id,
            family=chosen,
            tier=FAMILY_TIERS[chosen],
            seed=used_seed,
        )
        self._write_record(record)
        return record

    def _public_record(self, record: ChallengeRecord, bundle) -> dict[str, Any]:
        return {
            "challenge_id": record.challenge_id,
            "attempts": record.attempts,
            "attempt_limit": SUBMIT_LIMIT,
            "accepted": record.accepted,
            "closed": self._closed(record),
            "family": record.family,
            "tier": record.tier,
            "problem": public_problem(bundle),
        }

    @staticmethod
    def _closed(record: ChallengeRecord) -> bool:
        return record.accepted or record.attempts >= SUBMIT_LIMIT

    def canonical_witness_raw(self, challenge_id: str) -> str:
        """Operator-side witness. The feed does not return this."""
        bundle = load_bundle(self._dir(challenge_id))
        if bundle.spec.soundness is None or not bundle.spec.soundness.valid:
            raise CaptchaError("challenge has no witness", status=500)
        return read_case(bundle, bundle.spec.soundness.valid[0]).raw

    def _fresh_id(self) -> str:
        for _ in range(8):
            challenge_id = "c" + secrets.token_hex(8)
            if not (self.root / challenge_id).exists():
                return challenge_id
        raise CaptchaError("could not allocate a challenge id", status=500)

    def _dir(self, challenge_id: str) -> Path:
        if not CHALLENGE_ID_RE.match(challenge_id):
            raise FileNotFoundError(challenge_id)
        path = (self.root / challenge_id).resolve()
        if path.parent != self.root:
            raise FileNotFoundError(challenge_id)
        if not (path / "problem.json").is_file():
            raise FileNotFoundError(challenge_id)
        return path

    def _record_path(self, challenge_id: str) -> Path:
        return self._dir(challenge_id) / RECORD_FILENAME

    def _read_record(self, challenge_id: str) -> ChallengeRecord:
        path = self._record_path(challenge_id)
        if not path.is_file():
            raise FileNotFoundError(challenge_id)
        return ChallengeRecord.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def _write_record(self, record: ChallengeRecord) -> None:
        path = self._dir(record.challenge_id) / RECORD_FILENAME
        path.write_text(json.dumps(record.to_dict(), indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def _is_sound(problem) -> bool:
        with tempfile.TemporaryDirectory(prefix="htsev-captcha-") as tmp:
            path = write_bundle(Path(tmp), problem.spec, problem.verifier_source, problem.files)
            report = validate_bundle(load_bundle(path), repeats=1)
            return report.ok
