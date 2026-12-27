"""Stdlib HTTP server for the htsev showcase app."""

from __future__ import annotations

import json
import os
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from htsev.captcha import ChallengeStore
from htsev.web.api import (
    ApiError,
    dumps,
    handle_captcha_issue,
    handle_captcha_show,
    handle_captcha_submit,
    handle_detail,
    handle_eval,
    handle_generate,
    handle_list,
    handle_meta,
    handle_soundness,
    handle_verify,
)
from htsev.web.catalog import Catalog

MAX_BODY_BYTES = 80_000
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".ico": "image/x-icon",
}


def default_generated_dir() -> Path:
    override = os.environ.get("HTSEV_DATA_DIR")
    if override:
        return Path(override)
    return Path(tempfile.gettempdir()) / "htsev-web" / "generated"


def static_dir() -> Path:
    packaged = Path(__file__).resolve().parent / "static"
    if (packaged / "index.html").is_file():
        return packaged
    cwd_public = Path.cwd() / "public"
    if (cwd_public / "index.html").is_file():
        return cwd_public
    raise FileNotFoundError("htsev web static files are missing")


class HtsevServer(ThreadingHTTPServer):
    def __init__(
        self,
        address: tuple[str, int],
        catalog: Catalog,
        assets: Path,
        challenges: ChallengeStore,
    ) -> None:
        super().__init__(address, HtsevHandler)
        self.catalog = catalog
        self.assets = assets.resolve()
        self.challenges = challenges


class HtsevHandler(BaseHTTPRequestHandler):
    server: HtsevServer

    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        self._dispatch()

    def do_POST(self) -> None:
        self._dispatch()

    def do_HEAD(self) -> None:
        self._dispatch(head_only=True)

    def _dispatch(self, head_only: bool = False) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        try:
            if path.startswith("/api/"):
                self._handle_api(path, parse_qs(parsed.query), head_only=head_only)
                return
            self._handle_static(path, head_only=head_only)
        except ApiError as exc:
            self._send_json(exc.status, {"error": exc.message}, head_only=head_only)
        except Exception:
            self._send_json(500, {"error": "internal server error"}, head_only=head_only)

    def _read_json(self) -> Any:
        length_header = self.headers.get("Content-Length", "0")
        try:
            length = int(length_header)
        except ValueError as exc:
            raise ApiError(400, "invalid Content-Length") from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise ApiError(413, "request body is too large")
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiError(400, "request body must be JSON") from exc

    def _handle_api(self, path: str, query: dict[str, list[str]], head_only: bool) -> None:
        catalog = self.server.catalog
        flat_query = {key: values[-1] for key, values in query.items() if values}
        if self.command == "GET" and path == "/api/health":
            self._send_json(200, {"ok": True}, head_only=head_only)
            return
        if self.command == "GET" and path == "/api/meta":
            self._send_json(200, handle_meta(), head_only=head_only)
            return
        if self.command == "GET" and path == "/api/problems":
            self._send_json(200, handle_list(catalog, flat_query), head_only=head_only)
            return
        if path.startswith("/api/problems/"):
            rest = path[len("/api/problems/") :]
            parts = [part for part in rest.split("/") if part]
            if not parts:
                raise ApiError(404, "not found")
            problem_id = parts[0]
            if self.command == "GET" and len(parts) == 1:
                self._send_json(200, handle_detail(catalog, problem_id), head_only=head_only)
                return
            if self.command == "POST" and parts[1:] == ["verify"]:
                self._send_json(200, handle_verify(catalog, problem_id, self._read_json()), head_only=head_only)
                return
            if self.command == "POST" and parts[1:] == ["soundness"]:
                self._send_json(
                    200,
                    handle_soundness(catalog, problem_id, self._read_json()),
                    head_only=head_only,
                )
                return
        if self.command == "POST" and path == "/api/soundness":
            self._send_json(200, handle_soundness(catalog, None, self._read_json()), head_only=head_only)
            return
        if self.command == "POST" and path == "/api/generate":
            self._send_json(200, handle_generate(catalog, self._read_json()), head_only=head_only)
            return
        if self.command == "POST" and path == "/api/eval":
            self._send_json(200, handle_eval(catalog, self._read_json()), head_only=head_only)
            return
        if self.command == "POST" and path == "/api/captcha":
            self._send_json(
                200,
                handle_captcha_issue(self.server.challenges, self._read_json()),
                head_only=head_only,
            )
            return
        if path.startswith("/api/captcha/"):
            rest = path[len("/api/captcha/") :]
            parts = [part for part in rest.split("/") if part]
            if len(parts) == 1 and self.command == "GET":
                self._send_json(
                    200,
                    handle_captcha_show(self.server.challenges, parts[0]),
                    head_only=head_only,
                )
                return
            if len(parts) == 2 and parts[1] == "submit" and self.command == "POST":
                self._send_json(
                    200,
                    handle_captcha_submit(self.server.challenges, parts[0], self._read_json()),
                    head_only=head_only,
                )
                return
        raise ApiError(404, "not found")

    def _handle_static(self, path: str, head_only: bool) -> None:
        relative = "index.html" if path in {"", "/"} else path.lstrip("/")
        if "/" in relative or relative.startswith("."):
            raise ApiError(404, "not found")
        target = (self.server.assets / relative).resolve()
        if self.server.assets not in target.parents and target != self.server.assets:
            raise ApiError(404, "not found")
        if not target.is_file():
            if Path(relative).suffix:
                raise ApiError(404, "not found")
            target = self.server.assets / "index.html"
        suffix = target.suffix.lower()
        content_type = STATIC_TYPES.get(suffix, "application/octet-stream")
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if not head_only:
            self.wfile.write(data)

    def _send_json(self, status: int, payload: dict[str, Any], head_only: bool = False) -> None:
        data = dumps(payload)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if not head_only:
            self.wfile.write(data)


def create_server(
    host: str = "0.0.0.0",
    port: int = 8765,
    *,
    generated_dir: Path | None = None,
    assets: Path | None = None,
    captcha_dir: Path | None = None,
) -> HtsevServer:
    generated = (generated_dir or default_generated_dir()).resolve()
    catalog = Catalog(generated)
    challenges = ChallengeStore(captcha_dir or generated.parent / "captcha")
    return HtsevServer((host, port), catalog, assets or static_dir(), challenges)


def main(argv: list[str] | None = None) -> int:
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8765"))
    server = create_server(host, port)
    print(f"htsev web listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nshutting down", flush=True)
    finally:
        server.server_close()
    return 0
