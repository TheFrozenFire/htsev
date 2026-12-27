"""Public origin derivation for challenge links."""

from __future__ import annotations

import os
from typing import Mapping
from urllib.parse import urlparse

CANONICAL_PUBLIC_ORIGIN = "https://htsev.apps.grok.bot"


def _first_header(headers: Mapping[str, str], name: str) -> str:
    getter = getattr(headers, "get", None)
    if callable(getter):
        for candidate in (name, name.lower(), name.title()):
            value = getter(candidate)
            if value:
                return str(value).split(",")[0].strip()
    lowered = name.lower()
    items = getattr(headers, "items", None)
    if callable(items):
        for key, value in items():
            if str(key).lower() == lowered and value:
                return str(value).split(",")[0].strip()
    return ""


def _host_name(host: str) -> str:
    return host.split(":")[0].strip().lower()


def public_base_url(headers: Mapping[str, str]) -> str:
    override = (
        os.environ.get("HTSEV_PUBLIC_ORIGIN", "").strip()
        or os.environ.get("CURSOR_APP_ORIGIN", "").strip()
    )
    if override:
        parsed = urlparse(override if "://" in override else f"https://{override}")
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}"

    forwarded_host = _first_header(headers, "X-Forwarded-Host")
    host = forwarded_host or _first_header(headers, "Host") or "127.0.0.1"
    proto = _first_header(headers, "X-Forwarded-Proto").lower()
    hostname = _host_name(host)

    if hostname.endswith(".apps.grok.bot") or hostname.endswith(".workers.dev"):
        return f"https://{hostname}"
    if hostname.endswith(".vercel.app") or hostname.endswith(".grok.bot"):
        return CANONICAL_PUBLIC_ORIGIN
    if proto not in {"http", "https"}:
        proto = "http"
    return f"{proto}://{host}"
