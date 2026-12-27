"""Stdlib HTTP server for the htsev showcase app."""

from __future__ import annotations

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from htsev.web.dispatch import MAX_BODY_BYTES, HeaderMap, ShowcaseApp
from htsev.web.server_paths import default_generated_dir, static_dir
from htsev.web.store import DurableStore

# Re-export path helpers for existing imports.
__all__ = ["HtsevHandler", "HtsevServer", "create_server", "default_generated_dir", "main", "static_dir"]


class HtsevServer(ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], showcase: ShowcaseApp) -> None:
        super().__init__(address, HtsevHandler)
        self.showcase = showcase
        self.catalog = showcase.catalog
        self.captcha = showcase.captcha
        self.assets = showcase.assets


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
        length_header = self.headers.get("Content-Length", "0")
        try:
            length = int(length_header)
        except ValueError:
            length = 0
        read_n = min(max(length, 0), MAX_BODY_BYTES + 1)
        body = self.rfile.read(read_n) if read_n else b""
        header_items = {key: value for key, value in self.headers.items()}
        header_items["Client-IP"] = self.client_address[0]
        headers = HeaderMap(header_items)
        status, content_type, payload, extra_headers = self.server.showcase.handle(
            self.command,
            self.path,
            headers,
            body,
        )
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        for key, value in extra_headers.items():
            self.send_header(key, value)
        self.end_headers()
        if not head_only:
            self.wfile.write(payload)


def create_server(
    host: str = "0.0.0.0",
    port: int = 8765,
    *,
    generated_dir: Path | None = None,
    assets: Path | None = None,
    store: DurableStore | None = None,
) -> HtsevServer:
    showcase = ShowcaseApp(
        generated_dir=generated_dir or default_generated_dir(),
        assets=assets or static_dir(),
        store=store,
    )
    return HtsevServer((host, port), showcase)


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
