"""WSGI entrypoint for hosted deployments."""

from __future__ import annotations

from typing import Any, Callable, Iterable

from htsev.web.dispatch import MAX_BODY_BYTES, ShowcaseApp
from htsev.web.server_paths import default_generated_dir, static_dir

StartResponse = Callable[[str, list[tuple[str, str]]], Any]

_SHOWCASE: ShowcaseApp | None = None

_STATUS_TEXT = {
    200: "OK",
    400: "Bad Request",
    404: "Not Found",
    409: "Conflict",
    413: "Payload Too Large",
    429: "Too Many Requests",
    500: "Internal Server Error",
}


def get_showcase() -> ShowcaseApp:
    global _SHOWCASE
    if _SHOWCASE is None:
        _SHOWCASE = ShowcaseApp(generated_dir=default_generated_dir(), assets=static_dir())
    return _SHOWCASE


def _headers_from_environ(environ: dict[str, Any]) -> dict[str, str]:
    headers: dict[str, str] = {}
    for key, value in environ.items():
        if key.startswith("HTTP_"):
            headers[key[5:].replace("_", "-")] = str(value)
    if environ.get("CONTENT_TYPE"):
        headers["Content-Type"] = str(environ["CONTENT_TYPE"])
    if environ.get("CONTENT_LENGTH"):
        headers["Content-Length"] = str(environ["CONTENT_LENGTH"])
    if environ.get("REMOTE_ADDR"):
        headers["Client-IP"] = str(environ["REMOTE_ADDR"])
    return headers


def _read_body(environ: dict[str, Any]) -> bytes:
    length_header = str(environ.get("CONTENT_LENGTH") or "0")
    try:
        length = int(length_header)
    except ValueError:
        length = 0
    if length <= 0:
        return b""
    stream = environ.get("wsgi.input")
    if stream is None:
        return b""
    return stream.read(min(length, MAX_BODY_BYTES + 1))


def application(environ: dict[str, Any], start_response: StartResponse) -> Iterable[bytes]:
    method = str(environ.get("REQUEST_METHOD") or "GET").upper()
    path = str(environ.get("PATH_INFO") or "/")
    query = str(environ.get("QUERY_STRING") or "")
    raw_path = f"{path}?{query}" if query else path
    headers = _headers_from_environ(environ)
    body = _read_body(environ) if method in {"POST", "PUT", "PATCH"} else b""
    status, content_type, payload, extra_headers = get_showcase().handle(method, raw_path, headers, body)
    reason = _STATUS_TEXT.get(status, "OK")
    response_headers = [
        ("Content-Type", content_type),
        ("Content-Length", str(len(payload))),
        ("Cache-Control", "no-store"),
    ]
    response_headers.extend(extra_headers.items())
    start_response(f"{status} {reason}", response_headers)
    if method == "HEAD":
        return [b""]
    return [payload]


app = application
