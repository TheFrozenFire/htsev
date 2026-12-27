"""Durable CAPTCHA session and generated-bundle storage."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS captcha_sessions (
      session_id TEXT PRIMARY KEY,
      tier INTEGER,
      family TEXT,
      credits INTEGER NOT NULL,
      unlocked INTEGER NOT NULL,
      current_problem_id TEXT NOT NULL,
      pinned INTEGER NOT NULL,
      attempts INTEGER NOT NULL,
      last_result TEXT,
      history TEXT NOT NULL,
      created_at DOUBLE PRECISION NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS generated_bundles (
      problem_id TEXT PRIMARY KEY,
      files_json TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS rate_limits (
      ip TEXT NOT NULL,
      bucket TEXT NOT NULL,
      window_start DOUBLE PRECISION NOT NULL,
      count INTEGER NOT NULL,
      PRIMARY KEY (ip, bucket)
    )
    """,
)


def published_runtime() -> bool:
    return bool(
        os.environ.get("CURSOR_APP_ID", "").strip()
        or os.environ.get("VERCEL", "").strip()
        or os.environ.get("VERCEL_ENV", "").strip()
    )


class DurableStore:
    def __init__(self, *, sqlite_path: Path | None = None, database_url: str | None = None) -> None:
        self.database_url = (database_url if database_url is not None else os.environ.get("DATABASE_URL", "")).strip()
        self.sqlite_path = sqlite_path
        self._lock = threading.Lock()
        if not self.database_url and published_runtime():
            raise RuntimeError("DATABASE_URL is not set: declare the database in cursor-app.json and publish again")
        if not self.database_url and self.sqlite_path is None:
            raise RuntimeError("sqlite_path is required when DATABASE_URL is unset")
        if self.sqlite_path is not None:
            self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        self.ensure_schema()

    def ensure_schema(self) -> None:
        with self._connect() as conn:
            for statement in SCHEMA_STATEMENTS:
                conn.execute(statement)
            self._ensure_column(conn, "generated_bundles", "hidden", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "generated_bundles", "created_at", "DOUBLE PRECISION NOT NULL DEFAULT 0")
            conn.commit()

    def _ensure_column(self, conn: Any, table: str, column: str, decl: str) -> None:
        if self.database_url:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {decl}")
            return
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        names = {row[1] for row in rows}
        if column not in names:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")

    def save_session(self, payload: dict[str, Any]) -> None:
        sql = """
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
        """
        values = (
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
        )
        self._execute(sql, values)

    def load_session(self, session_id: str) -> dict[str, Any] | None:
        row = self._fetchone(
            """
            SELECT session_id, tier, family, credits, unlocked, current_problem_id,
                   pinned, attempts, last_result, history, created_at
            FROM captcha_sessions
            WHERE session_id = ?
            """,
            (session_id,),
        )
        if row is None:
            return None
        last_result = json.loads(row[8]) if row[8] else None
        return {
            "session_id": row[0],
            "tier": row[1],
            "family": row[2],
            "credits": int(row[3]),
            "unlocked": bool(row[4]),
            "current_problem_id": row[5],
            "pinned": bool(row[6]),
            "attempts": int(row[7]),
            "last_result": last_result,
            "history": json.loads(row[9] or "[]"),
            "created_at": float(row[10]),
        }

    def save_bundle(self, problem_id: str, files: dict[str, str], *, hidden: bool = False) -> None:
        self._execute(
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

    def load_bundle(self, problem_id: str) -> dict[str, str] | None:
        row = self._fetchone(
            "SELECT files_json FROM generated_bundles WHERE problem_id = ?",
            (problem_id,),
        )
        if row is None:
            return None
        payload = json.loads(row[0])
        return {str(key): str(value) for key, value in payload.items()}

    def bundle_hidden(self, problem_id: str) -> bool:
        row = self._fetchone(
            "SELECT hidden FROM generated_bundles WHERE problem_id = ?",
            (problem_id,),
        )
        return bool(row and row[0])

    def list_bundles(self) -> list[tuple[str, bool, float]]:
        rows = self._fetchall(
            "SELECT problem_id, hidden, created_at FROM generated_bundles ORDER BY created_at ASC"
        )
        return [(str(row[0]), bool(row[1]), float(row[2] or 0)) for row in rows]

    def delete_bundle(self, problem_id: str) -> None:
        self._execute("DELETE FROM generated_bundles WHERE problem_id = ?", (problem_id,))

    def list_active_problem_ids(self, *, now: float, ttl_seconds: float) -> set[str]:
        rows = self._fetchall(
            "SELECT current_problem_id, created_at FROM captcha_sessions",
        )
        active: set[str] = set()
        for problem_id, created_at in rows:
            if now - float(created_at) <= ttl_seconds:
                active.add(str(problem_id))
        return active

    def delete_expired_sessions(self, *, now: float, ttl_seconds: float) -> None:
        self._execute(
            "DELETE FROM captcha_sessions WHERE created_at < ?",
            (now - ttl_seconds,),
        )

    def hit_rate_limit(
        self,
        ip: str,
        bucket: str,
        limit: int,
        window: int,
        now: float,
    ) -> tuple[bool, int]:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute(
                    self._adapt("SELECT window_start, count FROM rate_limits WHERE ip = ? AND bucket = ?"),
                    (ip, bucket),
                ).fetchone()
                if row is None or now - float(row[0]) >= window:
                    conn.execute(
                        self._adapt(
                            """
                            INSERT INTO rate_limits (ip, bucket, window_start, count)
                            VALUES (?, ?, ?, 1)
                            ON CONFLICT(ip, bucket) DO UPDATE SET
                              window_start = excluded.window_start,
                              count = excluded.count
                            """
                        ),
                        (ip, bucket, now),
                    )
                    conn.commit()
                    return True, 0
                count = int(row[1]) + 1
                retry_after = max(1, int(window - (now - float(row[0]))))
                if count > limit:
                    conn.commit()
                    return False, retry_after
                conn.execute(
                    self._adapt("UPDATE rate_limits SET count = ? WHERE ip = ? AND bucket = ?"),
                    (count, ip, bucket),
                )
                conn.commit()
                return True, 0

    def _execute(self, sql: str, values: tuple[Any, ...]) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(self._adapt(sql), values)
                conn.commit()

    def _fetchone(self, sql: str, values: tuple[Any, ...]) -> tuple[Any, ...] | None:
        with self._lock:
            with self._connect() as conn:
                cursor = conn.execute(self._adapt(sql), values)
                row = cursor.fetchone()
        return tuple(row) if row is not None else None

    def _fetchall(self, sql: str, values: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
        with self._lock:
            with self._connect() as conn:
                cursor = conn.execute(self._adapt(sql), values)
                rows = cursor.fetchall()
        return [tuple(row) for row in rows]

    def _adapt(self, sql: str) -> str:
        if self.database_url:
            return sql.replace("?", "%s")
        return sql

    def _connect(self) -> Any:
        if self.database_url:
            import psycopg

            return psycopg.connect(self.database_url)
        assert self.sqlite_path is not None
        conn = sqlite3.connect(self.sqlite_path, timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn
