"""Priority async lock coordinating GPU access between AV and Whisper."""

from __future__ import annotations

import asyncio
import heapq
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager


class PriorityGPULock:
    """Async exclusive lock where lower integer priority acquires first.

    Used to ensure AV HARD_BLOCK inference (`priority=0`) preempts queued
    Whisper ASR requests (`priority=1`) on the shared GPU.
    """

    def __init__(self) -> None:
        self._locked: bool = False
        self._seq: int = 0
        self._waiters: list[tuple[int, int, asyncio.Future[None]]] = []

    @property
    def locked(self) -> bool:
        return self._locked

    def _release(self) -> None:
        while self._waiters:
            _prio, _seq, fut = heapq.heappop(self._waiters)
            if not fut.done():
                fut.set_result(None)
                return
        self._locked = False

    @asynccontextmanager
    async def acquire(self, priority: int = 1) -> AsyncIterator[None]:
        """Acquire the lock with given priority (lower integer runs first)."""
        if not self._locked and not self._waiters:
            self._locked = True
            acquired = True
            fut: asyncio.Future[None] | None = None
        else:
            loop = asyncio.get_running_loop()
            fut = loop.create_future()
            self._seq += 1
            heapq.heappush(self._waiters, (priority, self._seq, fut))
            acquired = False
            try:
                await fut
                acquired = True
            except asyncio.CancelledError:
                if not fut.done():
                    fut.cancel()
                elif not fut.cancelled():
                    # Ownership was transferred right as this task was cancelled.
                    self._release()
                raise

        try:
            yield
        finally:
            if acquired:
                self._release()
