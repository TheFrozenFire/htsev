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


def test_static_index_and_health(web_server: str):
    status, body = _get(web_server + "/")
    assert status == 200
    assert "Hard to Solve, Easy to Verify" in body
    status, health = _get(web_server + "/api/health")
    assert status == 200
    assert health["ok"] is True


def test_list_and_detail_endpoints(web_server: str):
    status, payload = _get(web_server + "/api/problems?tier=1")
    assert status == 200
    assert payload["problems"]
    assert all(item["tier"] == 1 for item in payload["problems"])
    problem_id = payload["problems"][0]["id"]
    status, detail = _get(web_server + f"/api/problems/{problem_id}")
    assert status == 200
    assert detail["prompt"]
    assert "def verify" in detail["verifier_source"]
    assert detail["cases"]["valid"]
    assert detail["cases"]["invalid"]


def test_verify_endpoint_uses_real_verifier(web_server: str):
    status, detail = _get(web_server + "/api/problems/t1-balanced-partition")
    assert status == 200
    witness = detail["cases"]["valid"][0]["raw"]
    status, accepted = _post(
        web_server + "/api/problems/t1-balanced-partition/verify",
        {"candidate": witness},
    )
    assert status == 200
    assert accepted["ok"] is True
    assert accepted["code"] == "ok"
    assert accepted["latency_ms"] >= 0
    status, rejected = _post(
        web_server + "/api/problems/t1-balanced-partition/verify",
        {"candidate": "{}"},
    )
    assert status == 200
    assert rejected["ok"] is False
    assert rejected["code"] in {"reject", "malformed"}


def test_soundness_endpoint(web_server: str):
    status, payload = _post(
        web_server + "/api/problems/t1-hop-sequence/soundness",
        {"repeats": 1},
    )
    assert status == 200
    assert payload["ok"] is True
    assert payload["reports"][0]["checks"]


def test_generate_and_eval_endpoints(web_server: str):
    status, generated = _post(
        web_server + "/api/generate",
        {"family": "hop_sequence", "seed": 21},
    )
    assert status == 200
    problem_id = generated["problem"]["id"]
    status, listed = _get(web_server + "/api/problems?source=generated")
    assert status == 200
    assert any(item["id"] == problem_id for item in listed["problems"])

    status, evaluated = _post(web_server + "/api/eval", {"solvers": ["oracle", "naive"]})
    assert status == 200
    solvers = {report["solver"]: report for report in evaluated["reports"]}
    assert solvers["oracle"]["passed"] == solvers["oracle"]["problems"]
    assert solvers["naive"]["passed"] == 0


def test_unknown_problem_is_404(web_server: str):
    with pytest.raises(urllib.error.HTTPError) as exc:
        _get(web_server + "/api/problems/does-not-exist")
    assert exc.value.code == 404


def test_captcha_feed_markdown_json_submit_and_status(web_server: str):
    status, created = _post(
        web_server + "/api/captcha/sessions",
        {"tier": 1, "family": "hop_sequence"},
    )
    assert status == 200
    session_id = created["session_id"]
    assert created["locked"] is True
    assert created["credits"] == 0
    assert "witness" not in json.dumps(created).lower()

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


def test_explorer_challenge_session_pins_problem_and_reports_result(web_server: str):
    status, created = _post(
        web_server + "/api/captcha/sessions",
        {"problem_id": "t3-argon2-pow"},
    )
    assert status == 200
    session_id = created["session_id"]
    assert created["pinned"] is True
    assert created["locked"] is True
    challenge_id = created["challenge"]["id"]
    assert challenge_id.startswith("cap-")
    assert challenge_id != "t3-argon2-pow"
    assert created["last_result"] is None
    assert "witness" not in json.dumps(created).lower()
    assert "seed" not in json.dumps(created).lower()

    with pytest.raises(urllib.error.HTTPError) as hidden:
        _get(web_server + f"/api/problems/{challenge_id}")
    assert hidden.value.code == 404
    status, listed = _get(web_server + "/api/problems")
    assert all(not item["id"].startswith("cap-") for item in listed["problems"])

    status, markdown = _get(web_server + f"/c/{session_id}")
    assert status == 200
    assert challenge_id in markdown
    assert "nonce" in markdown
    assert "243" not in markdown

    status, rejected = _post(web_server + f"/c/{session_id}/submit", {"nonce": "0"})
    assert status == 200
    assert rejected["ok"] is False
    status, waiting = _get(web_server + f"/c/{session_id}/status")
    assert waiting["locked"] is True
    assert waiting["attempts"] == 1
    assert waiting["last_result"]["ok"] is False
    assert waiting["challenge"]["id"] == challenge_id

    status, accepted = _post(web_server + f"/api/captcha/sessions/{session_id}/simulate", {})
    assert status == 200
    assert accepted["ok"] is True
    status, solved = _get(web_server + f"/c/{session_id}/status")
    assert solved["unlocked"] is True
    assert solved["credits"] == 1
    assert solved["attempts"] == 2
    assert solved["last_result"]["ok"] is True
    assert solved["challenge"]["id"] == challenge_id
    assert solved["history"]

    status, replay = _post(web_server + f"/c/{session_id}/submit", {"nonce": "243"})
    assert status == 409
    assert replay["error"] == "challenge already solved"
