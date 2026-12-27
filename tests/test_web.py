from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from htsev.web.server import create_server


@pytest.fixture()
def web_server(tmp_path: Path):
    server = create_server("127.0.0.1", 0, generated_dir=tmp_path / "generated")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    try:
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _get(url: str) -> tuple[int, dict | str]:
    with urllib.request.urlopen(url) as response:
        raw = response.read().decode("utf-8")
        content_type = response.headers.get("Content-Type", "")
        if "json" in content_type:
            return response.status, json.loads(raw)
        return response.status, raw


def _post(url: str, payload: dict) -> tuple[int, dict]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def _status(url: str) -> int:
    try:
        with urllib.request.urlopen(url) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


def test_static_index_and_health(web_server: str):
    status, body = _get(web_server + "/")
    assert status == 200
    assert "Hard to Solve, Easy to Verify" in body or "Hard to solve. Easy to verify." in body
    assert "Agent CAPTCHA" in body
    assert "Explorer" not in body
    assert "Playground" not in body
    status, health = _get(web_server + "/api/health")
    assert status == 200
    assert health["ok"] is True


def test_debug_endpoints_are_removed(web_server: str):
    assert _status(web_server + "/api/problems") == 404
    assert _status(web_server + "/api/problems/t1-balanced-partition") == 404
    assert _post(web_server + "/api/problems/t1-balanced-partition/verify", {"candidate": "{}"})[0] == 404
    assert _post(web_server + "/api/soundness", {"repeats": 1})[0] == 404
    assert _post(web_server + "/api/generate", {"family": "hop_sequence", "seed": 1})[0] == 404
    assert _post(web_server + "/api/eval", {"solvers": ["oracle"]})[0] == 404


def test_captcha_feed_markdown_json_submit_and_status(web_server: str):
    status, created = _post(
        web_server + "/api/captcha/sessions",
        {"tier": 1, "family": "hop_sequence"},
    )
    assert status == 200
    session_id = created["session_id"]
    assert created["locked"] is True
    assert created["credits"] == 0
    assert created["challenge"]["id"].startswith("cap-")
    assert "witness" not in json.dumps(created).lower()
    assert "seed" not in json.dumps(created).lower()

    status, markdown = _get(web_server + f"/c/{session_id}")
    assert status == 200
    assert isinstance(markdown, str)
    assert "Agent CAPTCHA" in markdown
    assert created["challenge"]["prompt"].splitlines()[0] in markdown
    assert f"/c/{session_id}/submit" in markdown
    assert "curl -sS -X POST" in markdown
    assert created["challenge"]["solution_format"] in markdown

    status, brief = _get(web_server + f"/c/{session_id}?format=json")
    assert status == 200
    assert brief["submit_url"].endswith(f"/c/{session_id}/submit")
    assert brief["challenge"]["prompt"]
    assert "cases" not in brief
    assert "witness" not in json.dumps(brief).lower()

    status, rejected = _post(web_server + f"/c/{session_id}/submit", {"sequence": []})
    assert status == 200
    assert rejected["ok"] is False
    status, locked = _get(web_server + f"/c/{session_id}/status")
    assert locked["locked"] is True
    assert locked["credits"] == 0

    status, solved = _post(web_server + f"/api/captcha/sessions/{session_id}/simulate", {})
    assert status == 200
    assert solved["ok"] is True
    assert solved["latency_ms"] >= 0
    status, unlocked = _get(web_server + f"/c/{session_id}/status")
    assert unlocked["unlocked"] is True
    assert unlocked["credits"] == 1
    assert unlocked["history"]
    assert unlocked["challenge"]["id"] != created["challenge"]["id"]

    status, solved_again = _post(web_server + f"/api/captcha/sessions/{session_id}/simulate", {})
    assert solved_again["ok"] is True
    status, fed = _get(web_server + f"/c/{session_id}/status")
    assert fed["credits"] == 2


def test_tier3_argon2_session_hides_witness_and_rejects_replay(web_server: str):
    status, created = _post(
        web_server + "/api/captcha/sessions",
        {"tier": 3, "family": "argon2_pow"},
    )
    assert status == 200
    session_id = created["session_id"]
    challenge_id = created["challenge"]["id"]
    assert created["pinned"] is False
    assert challenge_id.startswith("cap-")
    assert "seed" not in json.dumps(created).lower()

    status, markdown = _get(web_server + f"/c/{session_id}")
    assert status == 200
    assert "nonce" in markdown
    assert "243" not in markdown

    status, rejected = _post(web_server + f"/c/{session_id}/submit", {"nonce": "0"})
    assert status == 200
    assert rejected["ok"] is False

    status, accepted = _post(web_server + f"/api/captcha/sessions/{session_id}/simulate", {})
    assert status == 200
    assert accepted["ok"] is True
    status, solved = _get(web_server + f"/c/{session_id}/status")
    assert solved["unlocked"] is True
    assert solved["credits"] == 1
    assert solved["last_result"]["ok"] is True
    assert solved["last_result"]["latency_ms"] >= 0
