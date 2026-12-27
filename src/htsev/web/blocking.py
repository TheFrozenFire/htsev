"""Bridge synchronous callers and stores that may return awaitables."""

from __future__ import annotations

import asyncio
import inspect
from typing import Any, Awaitable, TypeVar

T = TypeVar("T")


async def resolve(value: T | Awaitable[T]) -> T:
    if inspect.isawaitable(value):
        return await value
    return value


def run_blocking(coro: Awaitable[Any]) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    raise RuntimeError("sync wrapper called while an event loop is running")
