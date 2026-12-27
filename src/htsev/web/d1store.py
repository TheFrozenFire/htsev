"""CAPTCHA session storage on a Cloudflare D1 database."""

from __future__ import annotations

import json
import time
from typing import Any

from htsev.web.store import SCHEMA_STATEMENTS


def _cell(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (str, int, float, bytes)):
        return value
    # Pyodide wraps D1 cell values in JsProxy. str() is the safe fallback for text.
    text = getattr(value, "to_py", None)
    if callable(text):
        return text()
    return value


class D1Store:
    """Same records as DurableStore, executed through a D1 binding."""

    def __init__(self, database: Any) -> None:
        self.database = database
        self._ready = False

    async def ensure_schema(self) -> None:
        if self._ready:
            return
        for statement in SCHEMA_STATEMENTS:
            await self._run(statement, ())
        await self._ensure_column("generated_bundles", "hidden", "INTEGER NOT NULL DEFAULT 0")
        await self._ensure_column("generated_bundles", "created_at", "REAL NOT NULL DEFAULT 0")
        self._ready = True

    async def _ensure_column(self, table: str, column: str, decl: str) -> None:
        rows = await self._rows(f"PRAGMA table_info({table})", ())
        names = {str(_cell(row[1])) for row in rows}
        if column not in names:
            await self._run(f"ALTER TABLE {table} ADD COLUMN {column} {decl}", ())

    async def save_session(self, payload: dict[str, Any]) -> None:
        await self.ensure_schema()
        await self._run(
            """
            INSERT INTO captcha_sessions (
              session_id, tier, family, credits, unlocked, current_problem_id,
              pinned, attempts, last_result, history, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
              tier = excluded.tier,
              family = excluded.family,
              credits = excluded.credits,
              unlocked = excluded.unlocked,
              current_problem_id = excluded.current_problem_id,
              pinned = excluded.pinned,
              attempts = excluded.attempts,
              last_result = excluded.last_result,
              history = excluded.history,
              created_at = excluded.created_at
            """,
            (
                payload["session_id"],
                payload.get("tier"),
                payload.get("family"),
                int(payload["credits"]),
                1 if payload["unlocked"] else 0,
                payload["current_problem_id"],
                1 if payload["pinned"] else 0,
                int(payload["attempts"]),
                json.dumps(payload["last_result"]) if payload.get("last_result") is not None else None,
                json.dumps(payload.get("history") or []),
                float(payload["created_at"]),
            ),
        )

    async def load_session(self, session_id: str) -> dict[str, Any] | None:
        await self.ensure_schema()
        rows = await self._rows(
            """
            SELECT session_id, tier, family, credits, unlocked, current_problem_id,
                   pinned, attempts, last_result, history, created_at
            FROM captcha_sessions
            WHERE session_id = ?
            """,
            (session_id,),
        )
        if not rows:
            return None
        row = rows[0]
        last_raw = _cell(row[8])
        history_raw = _cell(row[9])
        return {
            "session_id": str(_cell(row[0])),
            "tier": _cell(row[1]),
            "family": _cell(row[2]),
            "credits": int(_cell(row[3])),
            "unlocked": bool(_cell(row[4])),
            "current_problem_id": str(_cell(row[5])),
            "pinned": bool(_cell(row[6])),
            "attempts": int(_cell(row[7])),
            "last_result": json.loads(last_raw) if last_raw else None,
            "history": json.loads(history_raw or "[]"),
            "created_at": float(_cell(row[10])),
        }

    async def save_bundle(self, problem_id: str, files: dict[str, str], *, hidden: bool = False) -> None:
        await self.ensure_schema()
        await self._run(
            """
            INSERT INTO generated_bundles (problem_id, files_json, hidden, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(problem_id) DO UPDATE SET
              files_json = excluded.files_json,
              hidden = excluded.hidden,
              created_at = excluded.created_at
            """,
            (problem_id, json.dumps(files), 1 if hidden else 0, time.time()),
        )

    async def load_bundle(self, problem_id: str) -> dict[str, str] | None:
        await self.ensure_schema()
        rows = await self._rows(
            "SELECT files_json FROM generated_bundles WHERE problem_id = ?",
            (problem_id,),
        )
        if not rows:
            return None
        payload = json.loads(str(_cell(rows[0][0])))
        return {str(key): str(value) for key, value in payload.items()}

    async def bundle_hidden(self, problem_id: str) -> bool:
        await self.ensure_schema()
        rows = await self._rows(
            "SELECT hidden FROM generated_bundles WHERE problem_id = ?",
            (problem_id,),
        )
        return bool(rows and _cell(rows[0][0]))

    async def list_bundles(self) -> list[tuple[str, bool, float]]:
        await self.ensure_schema()
        rows = await self._rows(
            "SELECT problem_id, hidden, created_at FROM generated_bundles ORDER BY created_at ASC",
            (),
        )
        return [(str(_cell(row[0])), bool(_cell(row[1])), float(_cell(row[2]) or 0)) for row in rows]

    async def delete_bundle(self, problem_id: str) -> None:
        await self.ensure_schema()
        await self._run("DELETE FROM generated_bundles WHERE problem_id = ?", (problem_id,))

    async def list_active_problem_ids(self, *, now: float, ttl_seconds: float) -> set[str]:
        await self.ensure_schema()
        rows = await self._rows(
            "SELECT current_problem_id, created_at FROM captcha_sessions",
            (),
        )
        active: set[str] = set()
        for problem_id, created_at in rows:
            if now - float(_cell(created_at)) <= ttl_seconds:
                active.add(str(_cell(problem_id)))
        return active

    async def delete_expired_sessions(self, *, now: float, ttl_seconds: float) -> None:
        await self.ensure_schema()
        await self._run(
            "DELETE FROM captcha_sessions WHERE created_at < ?",
            (now - ttl_seconds,),
        )

    async def hit_rate_limit(
        self,
        ip: str,
        bucket: str,
        limit: int,
        window: int,
        now: float,
    ) -> tuple[bool, int]:
        await self.ensure_schema()
        rows = await self._rows(
            "SELECT window_start, count FROM rate_limits WHERE ip = ? AND bucket = ?",
            (ip, bucket),
        )
        if not rows or now - float(_cell(rows[0][0])) >= window:
            await self._run(
                """
                INSERT INTO rate_limits (ip, bucket, window_start, count)
                VALUES (?, ?, ?, 1)
                ON CONFLICT(ip, bucket) DO UPDATE SET
                  window_start = excluded.window_start,
                  count = excluded.count
                """,
                (ip, bucket, now),
            )
            return True, 0
        count = int(_cell(rows[0][1])) + 1
        retry_after = max(1, int(window - (now - float(_cell(rows[0][0])))))
        if count > limit:
            return False, retry_after
        await self._run(
            "UPDATE rate_limits SET count = ? WHERE ip = ? AND bucket = ?",
            (count, ip, bucket),
        )
        return True, 0

    def _statement(self, sql: str, values: tuple[Any, ...]) -> Any:
        statement = self.database.prepare(sql)
        if values:
            statement = statement.bind(*values)
        return statement

    async def _run(self, sql: str, values: tuple[Any, ...]) -> None:
        await self._statement(sql, values).run()

    async def _rows(self, sql: str, values: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        payload = await self._statement(sql, values).raw()
        results = getattr(payload, "results", payload)
        rows: list[tuple[Any, ...]] = []
        for row in list(results or []):
            rows.append(tuple(row))
        return rows
