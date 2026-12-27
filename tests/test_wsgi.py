from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

from htsev.web.dispatch import ShowcaseApp
from htsev.web.wsgi import application


def _call(method: str, path: str, payload: dict | None = None, headers: dict[str, str] | None = None):
    body = b""
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path.split("?", 1)[0],
        "QUERY_STRING": path.split("?", 1)[1] if "?" in path else "",
        "SERVER_NAME": "127.0.0.1",
        "SERVER_PORT": "8765",
        "wsgi.input": BytesIO(b""),
        "HTTP_HOST": "127.0.0.1:8765",
    }
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        environ["CONTENT_TYPE"] = "application/json"
        environ["CONTENT_LENGTH"] = str(len(body))
        environ["wsgi.input"] = BytesIO(body)
    for key, value in (headers or {}).items():
        environ[f"HTTP_{key.upper().replace('-', '_')}"] = value

    captured: dict[str, object] = {}

    def start_response(status: str, response_headers: list[tuple[str, str]]) -> None:
        captured["status"] = status
        captured["headers"] = response_headers

    chunks = application(environ, start_response)
    raw = b"".join(chunks)
    status_code = int(str(captured["status"]).split()[0])
    content_type = dict(captured["headers"])["Content-Type"]  # type: ignore[arg-type]
    if "json" in content_type:
        return status_code, json.loads(raw.decode("utf-8"))
    return status_code, raw.decode("utf-8")


def test_wsgi_serves_index_and_health():
    status, body = _call("GET", "/")
    assert status == 200
    assert "Hard to Solve, Easy to Verify" in body
    status, health = _call("GET", "/api/health")
    assert status == 200
    assert health["ok"] is True


def test_wsgi_argon2_verify_and_captcha(tmp_path: Path, monkeypatch):
    showcase = ShowcaseApp(generated_dir=tmp_path / "generated")
    monkeypatch.setattr("htsev.web.wsgi._SHOWCASE", showcase)

    status, detail = _call("GET", "/api/problems/t3-argon2-pow")
    assert status == 200
    witness = detail["cases"]["valid"][0]["raw"]
    status, accepted = _call("POST", "/api/problems/t3-argon2-pow/verify", {"candidate": witness})
    assert status == 200
    assert accepted["ok"] is True

    status, created = _call("POST", "/api/captcha/sessions", {"tier": 1, "family": "hop_sequence"})
    assert status == 200
    session_id = created["session_id"]
    status, markdown = _call("GET", f"/c/{session_id}")
    assert status == 200
    assert "Agent CAPTCHA" in markdown
