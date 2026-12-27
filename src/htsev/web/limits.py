"""Rate limits and client identity for expensive public endpoints."""

from __future__ import annotations

import os
import time
from typing import Mapping

from htsev.web.api import ApiError
from htsev.web.blocking import resolve
from htsev.web.store import DurableStore

DEFAULT_LIMITS = {
    "verify": (60, 60),
    "submit": (30, 60),
    "captcha": (20, 60),
    "generate": (10, 60),
    "soundness": (10, 60),
    "eval": (6, 60),
}


def client_ip(headers: Mapping[str, str]) -> str:
    forwarded = ""
    getter = getattr(headers, "get", None)
    if callable(getter):
        forwarded = str(
            getter("CF-Connecting-IP")
            or getter("X-Forwarded-For")
            or getter("X-Real-IP")
            or getter("Client-IP")
            or ""
        )
    if forwarded:
        return forwarded.split(",")[0].strip() or "unknown"
    return "unknown"


def limit_for(bucket: str) -> tuple[int, int]:
    default_count, default_window = DEFAULT_LIMITS[bucket]
    count = int(os.environ.get(f"HTSEV_RATE_LIMIT_{bucket.upper()}", default_count))
    window = int(os.environ.get(f"HTSEV_RATE_WINDOW_{bucket.upper()}", default_window))
    return max(1, count), max(1, window)


class RateLimiter:
    def __init__(self, store: DurableStore) -> None:
        self.store = store

    async def check(self, ip: str, bucket: str) -> None:
        limit, window = limit_for(bucket)
        allowed, retry_after = await resolve(self.store.hit_rate_limit(ip, bucket, limit, window, time.time()))
        if not allowed:
            raise ApiError(429, "rate limit exceeded", retry_after=retry_after)
