"""Agent CAPTCHA sessions and challenge-feed state."""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from htsev.bundle import read_case
from htsev.generate.pipeline import GenerateRequest, generate_problems
from htsev.generate.templates import FAMILY_TIERS, families_for_tier
from htsev.runner import run_verifier
from htsev.web.api import ApiError
from htsev.web.catalog import Catalog
from htsev.web.store import DurableStore

SESSION_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{8,64}$")


@dataclass
class CaptchaSession:
    session_id: str
    tier: int | None
    family: str | None
    credits: int = 0
    unlocked: bool = False
    current_problem_id: str = ""
    pinned: bool = False
    attempts: int = 0
    last_result: dict[str, Any] | None = None
    history: list[dict[str, Any]] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)

    def to_record(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "tier": self.tier,
            "family": self.family,
            "credits": self.credits,
            "unlocked": self.unlocked,
            "current_problem_id": self.current_problem_id,
            "pinned": self.pinned,
            "attempts": self.attempts,
            "last_result": dict(self.last_result) if self.last_result else None,
            "history": list(self.history),
            "created_at": self.created_at,
        }

    @classmethod
    def from_record(cls, payload: dict[str, Any]) -> CaptchaSession:
        return cls(
            session_id=str(payload["session_id"]),
            tier=payload.get("tier"),
            family=payload.get("family"),
            credits=int(payload.get("credits") or 0),
            unlocked=bool(payload.get("unlocked")),
            current_problem_id=str(payload.get("current_problem_id") or ""),
            pinned=bool(payload.get("pinned")),
            attempts=int(payload.get("attempts") or 0),
            last_result=payload.get("last_result"),
            history=list(payload.get("history") or []),
            created_at=float(payload.get("created_at") or time.time()),
        )

    def to_status(self, catalog: Catalog) -> dict[str, Any]:
        try:
            bundle, source = catalog.get(self.current_problem_id)
        except FileNotFoundError as exc:
            raise ApiError(404, f"unknown challenge {self.current_problem_id}") from exc
        return {
            "session_id": self.session_id,
            "locked": not self.unlocked,
            "unlocked": self.unlocked,
            "credits": self.credits,
            "tier": self.tier,
            "family": self.family,
            "pinned": self.pinned,
            "attempts": self.attempts,
            "last_result": dict(self.last_result) if self.last_result else None,
            "challenge": {
                "id": bundle.id,
                "title": bundle.spec.title,
                "tier": bundle.spec.tier,
                "category": bundle.spec.category,
                "source": source,
                "prompt": bundle.spec.prompt,
                "solution_format": bundle.spec.solution_format,
            },
            "history": list(self.history),
        }


class CaptchaStore:
    def __init__(self, catalog: Catalog, store: DurableStore | None = None) -> None:
        self.catalog = catalog
        self.store = store
        self._sessions: dict[str, CaptchaSession] = {}
        self._lock = threading.Lock()
        self._seed = int(time.time()) % 100000

    def _save(self, session: CaptchaSession) -> None:
        self._sessions[session.session_id] = session
        if self.store is not None:
            self.store.save_session(session.to_record())

    def create(
        self,
        *,
        tier: int | None = None,
        family: str | None = None,
        problem_id: str | None = None,
    ) -> CaptchaSession:
        session_id = secrets.token_urlsafe(12)
        if problem_id:
            try:
                bundle, _source = self.catalog.get(str(problem_id))
            except FileNotFoundError as exc:
                raise ApiError(404, f"unknown problem {problem_id}") from exc
            session = CaptchaSession(
                session_id=session_id,
                tier=bundle.spec.tier,
                family=bundle.spec.metadata.get("family"),
                current_problem_id=bundle.id,
                pinned=True,
            )
            with self._lock:
                self._save(session)
            return session
        if family is not None and family not in FAMILY_TIERS:
            raise ApiError(400, f"unknown family {family}")
        if tier is not None and tier not in (1, 2, 3):
            raise ApiError(400, "tier must be 1, 2, or 3")
        if family and tier and FAMILY_TIERS[family] != tier:
            raise ApiError(400, "family does not belong to the selected tier")
        minted_id = self._mint_challenge(tier=tier, family=family)
        session = CaptchaSession(
            session_id=session_id,
            tier=tier,
            family=family,
            current_problem_id=minted_id,
        )
        with self._lock:
            self._save(session)
        return session

    def get(self, session_id: str) -> CaptchaSession:
        if not SESSION_ID_RE.match(session_id):
            raise ApiError(404, "unknown session")
        with self._lock:
            if self.store is not None:
                record = self.store.load_session(session_id)
                if record is None:
                    raise ApiError(404, "unknown session")
                session = CaptchaSession.from_record(record)
                self._sessions[session_id] = session
                return session
            session = self._sessions.get(session_id)
        if session is None:
            raise ApiError(404, "unknown session")
        return session

    def submit(self, session_id: str, payload: Any) -> dict[str, Any]:
        session = self.get(session_id)
        candidate_raw = _candidate_raw(payload)
        try:
            bundle, _source = self.catalog.get(session.current_problem_id)
        except FileNotFoundError as exc:
            raise ApiError(404, f"unknown challenge {session.current_problem_id}") from exc
        run = run_verifier(bundle, candidate_raw=candidate_raw)
        result = {
            "ok": run.ok and run.error is None and not run.timed_out,
            "code": run.code,
            "reason": run.reason,
            "metrics": run.metrics,
            "latency_ms": round(run.latency_seconds * 1000, 3),
            "problem_id": bundle.id,
            "session_id": session.session_id,
        }
        snapshot = {
            "ok": result["ok"],
            "code": result["code"],
            "reason": result["reason"],
            "metrics": result["metrics"],
            "latency_ms": result["latency_ms"],
            "problem_id": bundle.id,
            "title": bundle.spec.title,
        }
        if not result["ok"]:
            with self._lock:
                session.attempts += 1
                session.last_result = snapshot
                self._save(session)
                unlocked = session.unlocked
                credits = session.credits
                attempts = session.attempts
            result["unlocked"] = unlocked
            result["credits"] = credits
            result["attempts"] = attempts
            return result

        with self._lock:
            session.attempts += 1
            session.last_result = snapshot
            session.credits += 1
            session.unlocked = True
            session.history.append(
                {
                    "problem_id": bundle.id,
                    "title": bundle.spec.title,
                    "latency_ms": result["latency_ms"],
                    "solved_at": time.time(),
                }
            )
            if session.pinned:
                next_id = session.current_problem_id
            else:
                next_id = self._mint_challenge(tier=session.tier, family=session.family)
                session.current_problem_id = next_id
            self._save(session)
        result["unlocked"] = True
        result["credits"] = session.credits
        result["attempts"] = session.attempts
        result["next_problem_id"] = next_id
        return result

    def simulate(self, session_id: str) -> dict[str, Any]:
        session = self.get(session_id)
        try:
            bundle, _source = self.catalog.get(session.current_problem_id)
        except FileNotFoundError as exc:
            raise ApiError(404, f"unknown challenge {session.current_problem_id}") from exc
        if bundle.spec.soundness is None or not bundle.spec.soundness.valid:
            raise ApiError(500, "challenge has no planted witness")
        witness = read_case(bundle, bundle.spec.soundness.valid[0]).raw
        try:
            payload = json.loads(witness)
        except json.JSONDecodeError as exc:
            raise ApiError(500, "planted witness is not JSON") from exc
        return self.submit(session_id, payload)

    def _mint_challenge(self, *, tier: int | None, family: str | None) -> str:
        with self.catalog.lock():
            self._seed += 1
            chosen_family = family
            if chosen_family is None:
                names = families_for_tier(tier)
                chosen_family = names[self._seed % len(names)]
            request = GenerateRequest(
                out_dir=self.catalog.generated_dir,
                count=1,
                seed=self._seed,
                family=chosen_family,
                tier=tier,
                offline=True,
                max_attempts=6,
                repeats=1,
            )
            result = generate_problems(request)
            if not result.ok or not result.items:
                raise ApiError(500, result.errors[0] if result.errors else "challenge generation failed")
            problem_id = result.items[0].problem_id
            self.catalog.persist_generated(problem_id)
            return problem_id


def _candidate_raw(payload: Any) -> str:
    if payload is None:
        raise ApiError(400, "submit a JSON witness")
    if isinstance(payload, dict) and "candidate" in payload and len(payload) == 1:
        candidate = payload["candidate"]
        if isinstance(candidate, str):
            return candidate
        return json.dumps(candidate)
    if isinstance(payload, (dict, list)):
        return json.dumps(payload)
    raise ApiError(400, "submit a JSON witness object")


def challenge_brief(session: CaptchaSession, catalog: Catalog, base_url: str) -> dict[str, Any]:
    payload = session.to_status(catalog)
    submit_url = f"{base_url}/c/{session.session_id}/submit"
    example = _example_candidate(payload["challenge"]["solution_format"])
    payload["challenge_url"] = f"{base_url}/c/{session.session_id}"
    payload["submit_url"] = submit_url
    payload["status_url"] = f"{base_url}/c/{session.session_id}/status"
    payload["example_candidate"] = json.loads(example)
    payload["example_curl"] = (
        f"curl -sS -X POST {submit_url} "
        "-H 'Content-Type: application/json' "
        f"-d '{example}'"
    )
    return payload


def challenge_markdown(session: CaptchaSession, catalog: Catalog, base_url: str) -> str:
    try:
        bundle, _source = catalog.get(session.current_problem_id)
    except FileNotFoundError as exc:
        raise ApiError(404, f"unknown challenge {session.current_problem_id}") from exc
    submit_url = f"{base_url}/c/{session.session_id}/submit"
    status_url = f"{base_url}/c/{session.session_id}/status"
    example = _example_candidate(bundle.spec.solution_format)
    state = "unlocked" if session.unlocked else "locked"
    return "\n".join(
        [
            "# htsev Agent CAPTCHA",
            "",
            f"- session: `{session.session_id}`",
            f"- state: **{state}**",
            f"- credits: {session.credits}",
            f"- challenge: `{bundle.id}` (tier {bundle.spec.tier}, {bundle.spec.category})",
            "",
            "## Problem",
            "",
            bundle.spec.prompt,
            "",
            "## Candidate format",
            "",
            bundle.spec.solution_format,
            "",
            "## Submit",
            "",
            f"POST `{submit_url}` with `Content-Type: application/json`.",
            f"Check progress at GET `{status_url}`.",
            "",
            "```bash",
            f"curl -sS -X POST {submit_url} \\",
            "  -H 'Content-Type: application/json' \\",
            f"  -d '{example}'",
            "```",
            "",
        ]
    )


def _example_candidate(solution_format: str) -> str:
    lowered = solution_format.lower()
    if "nonce" in lowered:
        return '{"nonce":"0"}'
    if "vertices" in lowered:
        return '{"vertices":[0,1,2]}'
    if "indices" in lowered:
        return '{"indices":[0,1]}'
    if "grid" in lowered:
        return '{"grid":[]}'
    if "sequence" in lowered:
        return '{"sequence":[]}'
    if '"a"' in lowered or "set a" in lowered:
        return '{"A":[],"B":[]}'
    return "{}"
