"""Shared request handling for the stdlib server and WSGI entrypoint."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import parse_qs, unquote, urlparse

from htsev.web.api import (
    ApiError,
    dumps,
    handle_detail,
    handle_eval,
    handle_generate,
    handle_list,
    handle_meta,
    handle_soundness,
    handle_verify,
    simulate_enabled,
)
from htsev.web.limits import RateLimiter, client_ip
from htsev.web.captcha import CaptchaStore, challenge_brief, challenge_markdown
from htsev.web.catalog import Catalog
from htsev.web.origin import public_base_url
from htsev.web.server_paths import default_generated_dir, default_store_path, static_dir
from htsev.web.store import DurableStore

MAX_BODY_BYTES = 80_000
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".ico": "image/x-icon",
}


class HeaderMap:
    def __init__(self, headers: Mapping[str, str] | None = None) -> None:
        self._headers = {str(key).lower(): str(value) for key, value in dict(headers or {}).items()}

    def get(self, name: str, default: str = "") -> str:
        return self._headers.get(name.lower(), default)


class ShowcaseApp:
    def __init__(
        self,
        *,
        generated_dir: Path | None = None,
        assets: Path | None = None,
        catalog: Catalog | None = None,
        store: DurableStore | None = None,
    ) -> None:
        generated = generated_dir or default_generated_dir()
        self.store = store or DurableStore(sqlite_path=default_store_path(generated))
        self.catalog = catalog or Catalog(generated, store=self.store)
        if self.catalog.store is None:
            self.catalog.store = self.store
        self.captcha = CaptchaStore(self.catalog, self.store)
        self.limiter = RateLimiter(self.store)
        self.assets = (assets or static_dir()).resolve()

    def handle(
        self,
        method: str,
        raw_path: str,
        headers: Mapping[str, str] | HeaderMap | None,
        body: bytes,
    ) -> tuple[int, str, bytes, dict[str, str]]:
        header_map = headers if isinstance(headers, HeaderMap) else HeaderMap(headers)
        parsed = urlparse(raw_path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        try:
            if path.startswith("/api/"):
                return self._handle_api(method, path, query, header_map, body)
            if path.startswith("/c/"):
                return self._handle_challenge(method, path, query, header_map, body)
            return self._handle_static(path)
        except ApiError as exc:
            extra = {}
            payload = {"error": exc.message}
            if exc.retry_after is not None:
                extra["Retry-After"] = str(exc.retry_after)
                payload["retry_after"] = exc.retry_after
            return _json_response(exc.status, payload, extra)
        except Exception:
            return _json_response(500, {"error": "internal server error"})

    def _read_json(self, headers: HeaderMap, body: bytes) -> Any:
        length_header = headers.get("Content-Length", "0") or "0"
        try:
            length = int(length_header)
        except ValueError as exc:
            raise ApiError(400, "invalid Content-Length") from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise ApiError(413, "request body is too large")
        if length and len(body) > length:
            body = body[:length]
        if not body:
            return {}
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiError(400, "request body must be JSON") from exc

    def _handle_api(
        self,
        method: str,
        path: str,
        query: dict[str, list[str]],
        headers: HeaderMap,
        body: bytes,
    ) -> tuple[int, str, bytes, dict[str, str]]:
        catalog = self.catalog
        flat_query = {key: values[-1] for key, values in query.items() if values}
        if method == "GET" and path == "/api/health":
            return _json_response(200, {"ok": True})
        if method == "GET" and path == "/api/meta":
            return _json_response(200, handle_meta())
        if method == "GET" and path == "/api/problems":
            return _json_response(200, handle_list(catalog, flat_query))
        if path.startswith("/api/problems/"):
            rest = path[len("/api/problems/") :]
            parts = [part for part in rest.split("/") if part]
            if not parts:
                raise ApiError(404, "not found")
            problem_id = parts[0]
            if method == "GET" and len(parts) == 1:
                return _json_response(200, handle_detail(catalog, problem_id))
            if method == "POST" and parts[1:] == ["verify"]:
                self.limiter.check(client_ip(headers), "verify")
                return _json_response(200, handle_verify(catalog, problem_id, self._read_json(headers, body)))
            if method == "POST" and parts[1:] == ["soundness"]:
                self.limiter.check(client_ip(headers), "soundness")
                return _json_response(
                    200,
                    handle_soundness(catalog, problem_id, self._read_json(headers, body)),
                )
        if method == "POST" and path == "/api/soundness":
            self.limiter.check(client_ip(headers), "soundness")
            return _json_response(200, handle_soundness(catalog, None, self._read_json(headers, body)))
        if method == "POST" and path == "/api/generate":
            self.limiter.check(client_ip(headers), "generate")
            generated = handle_generate(catalog, self._read_json(headers, body))
            problem_id = generated.get("problem", {}).get("id")
            if problem_id:
                catalog.persist_generated(str(problem_id), hidden=False)
            catalog.prune_generated()
            return _json_response(200, generated)
        if method == "POST" and path == "/api/eval":
            self.limiter.check(client_ip(headers), "eval")
            return _json_response(200, handle_eval(catalog, self._read_json(headers, body)))
        if method == "POST" and path == "/api/captcha/sessions":
            self.limiter.check(client_ip(headers), "captcha")
            payload = self._read_json(headers, body)
            if not isinstance(payload, dict):
                raise ApiError(400, "JSON body must be an object")
            tier = payload.get("tier")
            family = payload.get("family")
            problem_id = payload.get("problem_id")
            if tier is not None:
                tier = int(tier)
            if problem_id is not None:
                problem_id = str(problem_id)
            session = self.captcha.create(tier=tier, family=family, problem_id=problem_id)
            status = session.to_status(catalog)
            status["challenge_url"] = f"{self._base_url(headers)}/c/{session.session_id}"
            return _json_response(200, status)
        if path.startswith("/api/captcha/sessions/"):
            rest = path[len("/api/captcha/sessions/") :]
            parts = [part for part in rest.split("/") if part]
            if method == "POST" and len(parts) == 2 and parts[1] == "simulate":
                if not simulate_enabled():
                    raise ApiError(404, "not found")
                result = self.captcha.simulate(parts[0])
                return _json_response(200, result)
        raise ApiError(404, "not found")

    def _base_url(self, headers: HeaderMap) -> str:
        return public_base_url(headers)

    def _wants_json(self, query: dict[str, list[str]], headers: HeaderMap) -> bool:
        if query.get("format", [""])[-1] == "json":
            return True
        accept = headers.get("Accept").lower()
        return "application/json" in accept and "text/markdown" not in accept

    def _handle_challenge(
        self,
        method: str,
        path: str,
        query: dict[str, list[str]],
        headers: HeaderMap,
        body: bytes,
    ) -> tuple[int, str, bytes, dict[str, str]]:
        parts = [part for part in path.split("/") if part]
        if len(parts) < 2:
            raise ApiError(404, "not found")
        session_id = parts[1]
        session = self.captcha.get(session_id)
        catalog = self.catalog
        base_url = self._base_url(headers)
        if method == "GET" and len(parts) == 2:
            if self._wants_json(query, headers):
                return _json_response(200, challenge_brief(session, catalog, base_url))
            markdown = challenge_markdown(session, catalog, base_url)
            return 200, "text/markdown; charset=utf-8", markdown.encode("utf-8"), {}
        if method == "GET" and parts[2:] == ["status"]:
            payload = session.to_status(catalog)
            payload["challenge_url"] = f"{base_url}/c/{session.session_id}"
            return _json_response(200, payload)
        if method == "POST" and parts[2:] == ["submit"]:
            self.limiter.check(client_ip(headers), "submit")
            result = self.captcha.submit(session_id, self._read_json(headers, body))
            return _json_response(200, result)
        raise ApiError(404, "not found")

    def _handle_static(self, path: str) -> tuple[int, str, bytes, dict[str, str]]:
        relative = "index.html" if path in {"", "/"} else path.lstrip("/")
        if "/" in relative or relative.startswith("."):
            raise ApiError(404, "not found")
        target = (self.assets / relative).resolve()
        if self.assets not in target.parents and target != self.assets:
            raise ApiError(404, "not found")
        if not target.is_file():
            if Path(relative).suffix:
                raise ApiError(404, "not found")
            target = self.assets / "index.html"
        suffix = target.suffix.lower()
        content_type = STATIC_TYPES.get(suffix, "application/octet-stream")
        return 200, content_type, target.read_bytes(), {}


def _json_response(
    status: int,
    payload: dict[str, Any],
    extra_headers: dict[str, str] | None = None,
) -> tuple[int, str, bytes, dict[str, str]]:
    return status, "application/json; charset=utf-8", dumps(payload), extra_headers or {}
