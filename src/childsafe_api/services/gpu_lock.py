"""Priority async lock coordinating GPU access between AV and Whisper."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager


class PriorityGPULock:
    """Async exclusive lock where lower integer priority acquires first.

    Used to ensure AV HARD_BLOCK inference (`priority=0`) preempts queued
    Whisper ASR requests (`priority=1`) on the shared GPU, with aging so
    low-priority waiters cannot starve indefinitely.
    """

    def __init__(self, *, aging_sec: float = 5.0) -> None:
        self._locked: bool = False
        self._seq: int = 0
        self._aging_sec: float = aging_sec
        self._waiters: list[tuple[int, int, float, asyncio.Future[None]]] = []

    @property
    def locked(self) -> bool:
        return self._locked

    def _release(self) -> None:
        now = time.monotonic()
        while self._waiters:
            self._waiters = [w for w in self._waiters if not w[3].done()]
            if not self._waiters:
                break
            best_idx = min(
                range(len(self._waiters)),
                key=lambda i: (
                    0 if (now - self._waiters[i][2]) >= self._aging_sec else self._waiters[i][0],
                    self._waiters[i][1],
                ),
            )
            _prio, _seq, _enqueued_at, fut = self._waiters.pop(best_idx)
            if not fut.done():
                fut.set_result(None)
                return
        self._locked = False

    @asynccontextmanager
    async def acquire(
        self,
        priority: int = 1,
        *,
        timeout: float | None = None,
    ) -> AsyncIterator[None]:
        """Acquire the lock with given priority (lower integer runs first)."""
        if not self._locked and not self._waiters:
            self._locked = True
            acquired = True
            fut: asyncio.Future[None] | None = None
        else:
            loop = asyncio.get_running_loop()
            fut = loop.create_future()
            self._seq += 1
            self._waiters.append((priority, self._seq, time.monotonic(), fut))
            acquired = False
            try:
                if timeout is not None:
                    await asyncio.wait_for(fut, timeout=timeout)
                else:
                    await fut
                acquired = True
            except (TimeoutError, asyncio.CancelledError):
                if not fut.done():
                    fut.cancel()
                    self._waiters = [w for w in self._waiters if w[3] is not fut]
                elif not fut.cancelled():
                    # Ownership was transferred right as this task timed out or was cancelled.
                    self._release()
                else:
                    self._waiters = [w for w in self._waiters if w[3] is not fut]
                raise

        try:
            yield
        finally:
            if acquired:
                self._release()
