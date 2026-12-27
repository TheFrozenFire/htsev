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


def test_captcha_feed_hides_witness(web_server: str):
    status, issued = _post(
        web_server + "/api/captcha",
        {"family": "balanced_partition", "tier": 1, "seed": 9},
    )
    assert status == 200
    challenge_id = issued["challenge_id"]
    encoded = json.dumps(issued)
    assert "verifier_source" not in encoded
    assert "seed" not in issued
    assert "cases" not in issued["problem"]
    status, again = _post(
        web_server + "/api/captcha",
        {"family": "balanced_partition", "tier": 1, "seed": 9},
    )
    assert status == 200
    assert again["problem"]["prompt"] != issued["problem"]["prompt"]
    assert issued["problem"]["prompt"]
    assert issued["accepted"] is False

    status, shown = _get(web_server + f"/api/captcha/{challenge_id}")
    assert status == 200
    assert shown["problem"]["id"] == issued["problem"]["id"]
    assert "verifier_source" not in json.dumps(shown)

    status, listed = _get(web_server + "/api/problems")
    assert status == 200
    assert all(item["id"] != challenge_id for item in listed["problems"])

    status, rejected = _post(
        web_server + f"/api/captcha/{challenge_id}/submit",
        {"candidate": "{}"},
    )
    assert status == 200
    assert rejected["ok"] is False
    assert rejected["attempts"] == 1

    status, missing = _post(web_server + "/api/captcha/not-an-id/submit", {"candidate": "{}"})
    assert status == 404
    assert "error" in missing

    for _ in range(4):
        status, graded = _post(
            web_server + f"/api/captcha/{challenge_id}/submit",
            {"candidate": "{}"},
        )
        assert status == 200
        assert graded["ok"] is False
    status, closed = _post(
        web_server + f"/api/captcha/{challenge_id}/submit",
        {"candidate": "{}"},
    )
    assert status == 409
    assert closed["error"] == "attempt limit reached"


def test_static_files_match_repo_root():
    root = Path(__file__).resolve().parents[1]
    packaged = root / "src" / "htsev" / "web" / "static"
    for name in ("index.html", "app.js", "styles.css", "favicon.svg"):
        assert (root / name).read_bytes() == (packaged / name).read_bytes()


def test_unknown_problem_is_404(web_server: str):
    with pytest.raises(urllib.error.HTTPError) as exc:
        _get(web_server + "/api/problems/does-not-exist")
    assert exc.value.code == 404
