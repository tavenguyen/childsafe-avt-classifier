"""Async request coalescing (single-flight) keyed by canonical cache key."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

T = TypeVar("T")


def _consume_exception(future: asyncio.Future[Any]) -> None:
    if not future.cancelled():
        _ = future.exception()


class SingleFlight:
    """Coalesce concurrent async calls sharing the same string key.

    The first caller (leader) executes ``fn`` and resolves/rejects the shared
    ``asyncio.Future``. Concurrent callers (followers) await the shielded
    future so follower cancellation never cancels the leader's work.
    """

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._inflight: dict[str, asyncio.Future[Any]] = {}

    async def run(self, key: str, fn: Callable[[], Awaitable[T]]) -> T:
        """Execute ``fn`` once per active ``key`` and share the result with followers."""
        loop = asyncio.get_running_loop()
        async with self._lock:
            existing = self._inflight.get(key)
            if existing is not None:
                future: asyncio.Future[Any] = existing
                is_leader = False
            else:
                future = loop.create_future()
                self._inflight[key] = future
                is_leader = True

        if not is_leader:
            result: T = await asyncio.shield(future)
            return result

        try:
            value = await fn()
        except BaseException as exc:
            if not future.done():
                future.set_exception(exc)
                # Prevent "Future exception was never retrieved" when no followers wait.
                future.add_done_callback(_consume_exception)
            raise
        else:
            if not future.done():
                future.set_result(value)
            return value
        finally:
            async with self._lock:
                if self._inflight.get(key) is future:
                    self._inflight.pop(key, None)

    @property
    def inflight_count(self) -> int:
        """Return the number of currently active in-flight keys."""
        return len(self._inflight)
