from __future__ import annotations

import json
from pathlib import Path

from htsev.web.dispatch import ShowcaseApp
from htsev.web.origin import public_base_url
from htsev.web.store import DurableStore


def _handle(app: ShowcaseApp, method: str, path: str, payload: dict | None = None, headers: dict | None = None):
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    request_headers = {"Host": "127.0.0.1:8765", "Content-Type": "application/json"}
    if payload is not None:
        request_headers["Content-Length"] = str(len(body))
    if headers:
        request_headers.update(headers)
    status, content_type, raw, _headers = app.handle(method, path, request_headers, body)
    if "json" in content_type:
        return status, json.loads(raw.decode("utf-8"))
    return status, raw.decode("utf-8")


def test_session_survives_new_app_instance(tmp_path: Path):
    store = DurableStore(sqlite_path=tmp_path / "shared.db")
    first = ShowcaseApp(generated_dir=tmp_path / "instance-a", store=store)
    status, created = _handle(first, "POST", "/api/captcha/sessions", {"tier": 1, "family": "hop_sequence"})
    assert status == 200
    session_id = created["session_id"]
    problem_id = created["challenge"]["id"]

    status, solved = _handle(first, "POST", f"/api/captcha/sessions/{session_id}/simulate", {})
    assert status == 200
    assert solved["ok"] is True
    assert solved["unlocked"] is True
    assert solved["credits"] == 1

    second = ShowcaseApp(generated_dir=tmp_path / "instance-b", store=store)
    status, markdown = _handle(second, "GET", f"/c/{session_id}")
    assert status == 200
    assert "Agent CAPTCHA" in markdown
    status, current = _handle(second, "GET", f"/c/{session_id}/status")
    assert status == 200
    assert current["unlocked"] is True
    assert current["credits"] == 1
    assert current["history"]
    assert current["challenge"]["id"] != problem_id

    status, again = _handle(second, "POST", f"/c/{session_id}/submit", {"sequence": []})
    assert status == 200
    assert again["ok"] is False
    status, still = _handle(second, "GET", f"/c/{session_id}/status")
    assert still["credits"] == 1
    assert still["attempts"] >= 1


def test_public_origin_rewrites_vercel_host_and_keeps_local():
    assert public_base_url({"Host": "127.0.0.1:8765"}) == "http://127.0.0.1:8765"
    assert (
        public_base_url(
            {
                "Host": "htsev-apps-grok-abc123.vercel.app",
                "X-Forwarded-Proto": "https",
            }
        )
        == "https://htsev.apps.grok.bot"
    )
    assert (
        public_base_url(
            {
                "Host": "htsev-apps-grok-abc123.vercel.app",
                "X-Forwarded-Host": "htsev.apps.grok.bot",
                "X-Forwarded-Proto": "https",
            }
        )
        == "https://htsev.apps.grok.bot"
    )


def test_challenge_markdown_uses_public_origin(tmp_path: Path):
    app = ShowcaseApp(generated_dir=tmp_path / "generated", store=DurableStore(sqlite_path=tmp_path / "origin.db"))
    status, created = _handle(app, "POST", "/api/captcha/sessions", {"problem_id": "t1-hop-sequence"})
    assert status == 200
    session_id = created["session_id"]
    status, markdown = _handle(
        app,
        "GET",
        f"/c/{session_id}",
        headers={
            "Host": "htsev-apps-grok-abc123.vercel.app",
            "X-Forwarded-Proto": "https",
        },
    )
    assert status == 200
    assert f"https://htsev.apps.grok.bot/c/{session_id}/submit" in markdown
    assert f"https://htsev.apps.grok.bot/c/{session_id}/status" in markdown
    assert "vercel.app" not in markdown
