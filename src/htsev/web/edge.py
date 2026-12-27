"""Fetch handler for the htsev Worker."""

from __future__ import annotations

import tempfile
from pathlib import Path
from urllib.parse import urlparse

from htsev.web.argon2_edge import install as install_argon2
from htsev.web.d1store import D1Store
from htsev.web.dispatch import ShowcaseApp
from htsev.web.pack import materialize_packaged_files
from workers import Response, WorkerEntrypoint


def _request_headers(request: object) -> dict[str, str]:
    source = getattr(request, "headers", None)
    parsed = urlparse(str(getattr(request, "url", "")))
    headers: dict[str, str] = {}
    for name in (
        "cf-connecting-ip",
        "x-forwarded-for",
        "x-forwarded-proto",
        "x-forwarded-host",
        "host",
        "accept",
        "content-type",
        "content-length",
    ):
        if source is None:
            break
        getter = getattr(source, "get", None)
        value = getter(name) if callable(getter) else None
        if value:
            headers[name] = str(value)
    if parsed.netloc:
        headers.setdefault("host", parsed.netloc)
    if parsed.scheme:
        headers.setdefault("x-forwarded-proto", parsed.scheme)
    return headers


class Default(WorkerEntrypoint):
    async def fetch(self, request: object) -> object:
        materialize_packaged_files()
        await install_argon2()
        generated = Path(tempfile.gettempdir()) / "htsev-web" / "generated"
        app = ShowcaseApp(generated_dir=generated, store=D1Store(self.env.DB))
        method = str(getattr(request, "method", "GET")).upper()
        parsed = urlparse(str(getattr(request, "url", "/")))
        raw_path = parsed.path or "/"
        if parsed.query:
            raw_path = f"{raw_path}?{parsed.query}"
        body = b""
        if method in {"POST", "PUT", "PATCH"}:
            text = await request.text()
            body = text.encode("utf-8")
        status, content_type, payload, extra = await app.ahandle(
            method,
            raw_path,
            _request_headers(request),
            body,
        )
        headers = {
            "content-type": content_type,
            "cache-control": "no-store",
        }
        headers.update({key.lower(): value for key, value in extra.items()})
        return Response(payload.decode("utf-8"), status=status, headers=headers)
