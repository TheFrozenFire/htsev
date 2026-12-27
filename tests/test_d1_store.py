"""D1 session storage against a sqlite stand-in for the binding."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

from htsev.web.d1store import D1Store
from htsev.web.dispatch import ShowcaseApp


class _Statement:
    def __init__(self, conn: sqlite3.Connection, sql: str) -> None:
        self.conn = conn
        self.sql = sql
        self.values: tuple = ()

    def bind(self, *values: object) -> _Statement:
        self.values = values
        return self

    async def run(self) -> dict:
        self.conn.execute(self.sql, self.values)
        self.conn.commit()
        return {}

    async def raw(self) -> SimpleNamespace:
        cursor = self.conn.execute(self.sql, self.values)
        return SimpleNamespace(results=cursor.fetchall())


class _Database:
    def __init__(self) -> None:
        self.conn = sqlite3.connect(":memory:")

    def prepare(self, sql: str) -> _Statement:
        return _Statement(self.conn, sql)


def test_d1_store_keeps_a_captcha_session(tmp_path: Path) -> None:
    app = ShowcaseApp(generated_dir=tmp_path / "generated", store=D1Store(_Database()))
    status, content_type, raw, _headers = app.handle(
        "POST",
        "/api/captcha/sessions",
        {"content-type": "application/json"},
        json.dumps({"tier": 1, "family": "hop_sequence"}).encode(),
    )
    assert status == 200, raw
    assert "json" in content_type
    created = json.loads(raw)
    session_id = created["session_id"]
    loaded = app.handle("GET", f"/c/{session_id}/status", {}, b"")
    assert loaded[0] == 200
    body = json.loads(loaded[2])
    assert body["session_id"] == session_id
    assert body["family"] == "hop_sequence"
