"""Durable CAPTCHA session and generated-bundle storage."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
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
            conn.commit()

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

    def save_bundle(self, problem_id: str, files: dict[str, str]) -> None:
        self._execute(
            """
            INSERT INTO generated_bundles (problem_id, files_json)
            VALUES (?, ?)
            ON CONFLICT(problem_id) DO UPDATE SET files_json = excluded.files_json
            """,
            (problem_id, json.dumps(files)),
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
