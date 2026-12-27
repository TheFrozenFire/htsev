from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from htsev.web.captcha import SESSION_TTL_SECONDS
from htsev.web.dispatch import ShowcaseApp
from htsev.web.store import DurableStore


def _handle(app: ShowcaseApp, method: str, path: str, payload: dict | None = None, ip: str = "203.0.113.10"):
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    headers = {
        "Host": "127.0.0.1:8765",
        "Content-Type": "application/json",
        "Client-IP": ip,
    }
    if payload is not None:
        headers["Content-Length"] = str(len(body))
    status, content_type, raw, extra = app.handle(method, path, headers, body)
    parsed = json.loads(raw.decode("utf-8")) if "json" in content_type else raw.decode("utf-8")
    return status, parsed, extra


def test_simulate_disabled_without_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("HTSEV_ENABLE_SIMULATE", raising=False)
    app = ShowcaseApp(generated_dir=tmp_path / "generated", store=DurableStore(sqlite_path=tmp_path / "sim.db"))
    status, created, _ = _handle(app, "POST", "/api/captcha/sessions", {"tier": 1, "family": "hop_sequence"})
    assert status == 200
    status, payload, _ = _handle(app, "POST", f"/api/captcha/sessions/{created['session_id']}/simulate", {})
    assert status == 404
    status, meta, _ = _handle(app, "GET", "/api/meta")
    assert meta["simulate_enabled"] is False


def test_captcha_ids_are_unguessable_and_hidden(tmp_path: Path):
    app = ShowcaseApp(generated_dir=tmp_path / "generated", store=DurableStore(sqlite_path=tmp_path / "hide.db"))
    status, created, _ = _handle(app, "POST", "/api/captcha/sessions", {"problem_id": "t3-argon2-pow"})
    assert status == 200
    challenge_id = created["challenge"]["id"]
    assert challenge_id.startswith("cap-")
    assert "seed" not in json.dumps(created)
    status, listed, _ = _handle(app, "GET", "/api/problems")
    assert status == 404
    status, detail, _ = _handle(app, "GET", f"/api/problems/{challenge_id}")
    assert status == 404
    bundle, _source = app.catalog.get(challenge_id, include_hidden=True)
    assert "seed" not in bundle.spec.metadata


def test_rate_limit_returns_429(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HTSEV_RATE_LIMIT_SUBMIT", "1")
    monkeypatch.setenv("HTSEV_RATE_WINDOW_SUBMIT", "60")
    app = ShowcaseApp(generated_dir=tmp_path / "generated", store=DurableStore(sqlite_path=tmp_path / "rate.db"))
    status, created, _ = _handle(app, "POST", "/api/captcha/sessions", {"tier": 1, "family": "hop_sequence"})
    assert status == 200
    session_id = created["session_id"]
    status, _payload, _ = _handle(app, "POST", f"/c/{session_id}/submit", {"sequence": []})
    assert status == 200
    status, payload, extra = _handle(app, "POST", f"/c/{session_id}/submit", {"sequence": []})
    assert status == 429
    assert payload["error"] == "rate limit exceeded"
    assert extra["Retry-After"]
    assert payload["retry_after"] >= 1


def test_session_ttl_expires(tmp_path: Path):
    store = DurableStore(sqlite_path=tmp_path / "ttl.db")
    app = ShowcaseApp(generated_dir=tmp_path / "generated", store=store)
    status, created, _ = _handle(app, "POST", "/api/captcha/sessions", {"tier": 1, "family": "hop_sequence"})
    assert status == 200
    record = store.load_session(created["session_id"])
    assert record is not None
    record["created_at"] = time.time() - SESSION_TTL_SECONDS - 5
    store.save_session(record)
    status, payload, _ = _handle(app, "GET", f"/c/{created['session_id']}/status")
    assert status == 404
    assert payload["error"] == "unknown session"


def test_generated_bundle_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("htsev.web.catalog.MAX_GENERATED_BUNDLES", 2)
    app = ShowcaseApp(generated_dir=tmp_path / "generated", store=DurableStore(sqlite_path=tmp_path / "cap.db"))
    session_ids = []
    for _ in range(3):
        status, created, _ = _handle(app, "POST", "/api/captcha/sessions", {"tier": 1, "family": "hop_sequence"})
        assert status == 200
        assert created["challenge"]["id"].startswith("cap-")
        session_ids.append(created["session_id"])
    for session_id in session_ids:
        record = app.store.load_session(session_id)
        assert record is not None
        record["created_at"] = time.time() - 10_000
        app.store.save_session(record)
    app.captcha._cleanup()
    remaining = [path.name for path in (tmp_path / "generated").iterdir() if path.is_dir()]
    assert len(remaining) <= 2


def test_verifier_concurrency_cap(monkeypatch: pytest.MonkeyPatch):
    import htsev.runner as runner
    from htsev.bundle import load_suite

    monkeypatch.setattr(runner, "_VERIFY_SLOTS", __import__("threading").BoundedSemaphore(1))
    monkeypatch.setattr(runner, "_VERIFY_WAIT_SECONDS", 0.05)
    bundle = load_suite()[0]
    assert runner._VERIFY_SLOTS.acquire(timeout=0.1)
    try:
        run = runner.run_verifier(bundle, candidate_raw="{}")
        assert run.error == "busy"
        assert run.reason == "verifier capacity exhausted"
    finally:
        runner._VERIFY_SLOTS.release()


def test_attempt_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("htsev.web.captcha.MAX_ATTEMPTS_PER_CHALLENGE", 2)
    app = ShowcaseApp(generated_dir=tmp_path / "generated", store=DurableStore(sqlite_path=tmp_path / "attempts.db"))
    status, created, _ = _handle(app, "POST", "/api/captcha/sessions", {"tier": 1, "family": "hop_sequence"})
    session_id = created["session_id"]
    assert _handle(app, "POST", f"/c/{session_id}/submit", {"sequence": []})[0] == 200
    assert _handle(app, "POST", f"/c/{session_id}/submit", {"sequence": []})[0] == 200
    status, payload, extra = _handle(app, "POST", f"/c/{session_id}/submit", {"sequence": []})
    assert status == 429
    assert extra["Retry-After"]
