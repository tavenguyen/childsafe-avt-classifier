"""Priority-aware async dynamic batcher with bounded queue backpressure."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Generic, TypeVar

from childsafe_api.core.errors import ServiceBusyError
from childsafe_api.domain.models import PriorityType

T = TypeVar("T")
R = TypeVar("R")


@dataclass
class _BatchItem(Generic[T, R]):
    payload: T
    future: asyncio.Future[R]


class DynamicBatcher(Generic[T, R]):
    """Accumulate async items into bounded batches with a priority lane.

    Items submitted with ``PriorityType.SAFE_START`` are always drained ahead
    of ``PriorityType.NORMAL`` items. When total queued items reach
    ``max_queue_size``, ``submit`` fails fast with ``ServiceBusyError``.
    """

    def __init__(
        self,
        handler: Callable[[list[T]], Awaitable[list[R]]],
        *,
        max_batch_size: int = 8,
        max_wait_ms: int = 20,
        max_queue_size: int = 32,
    ) -> None:
        if max_batch_size < 1:
            raise ValueError("max_batch_size must be >= 1")
        if max_wait_ms < 0:
            raise ValueError("max_wait_ms must be >= 0")
        if max_queue_size < 1:
            raise ValueError("max_queue_size must be >= 1")

        self._handler = handler
        self._max_batch_size = max_batch_size
        self._max_wait_sec = max_wait_ms / 1000.0
        self._max_queue_size = max_queue_size

        self._safe_start_queue: deque[_BatchItem[T, R]] = deque()
        self._normal_queue: deque[_BatchItem[T, R]] = deque()
        self._wakeup = asyncio.Event()
        self._worker_task: asyncio.Task[None] | None = None
        self._stopping = False

    @property
    def queue_depth(self) -> int:
        """Total number of items currently waiting across both lanes."""
        return len(self._safe_start_queue) + len(self._normal_queue)

    @property
    def is_running(self) -> bool:
        """Return True while the background worker task is active."""
        return self._worker_task is not None and not self._worker_task.done()

    def start(self) -> None:
        """Start the background batching worker task."""
        if self.is_running:
            return
        self._stopping = False
        self._worker_task = asyncio.create_task(self._worker_loop(), name="dynamic-batcher")

    async def stop(self) -> None:
        """Stop the worker gracefully and reject any remaining queued items."""
        self._stopping = True
        self._wakeup.set()
        task = self._worker_task
        self._worker_task = None
        if task is not None:
            await task
        self._fail_remaining(ServiceBusyError("Batcher stopped"))

    async def submit(
        self,
        item: T,
        *,
        priority: PriorityType = PriorityType.NORMAL,
    ) -> R:
        """Enqueue an item and await its batched result."""
        if not self.is_running or self._stopping:
            raise ServiceBusyError("Batcher is not running")
        if self.queue_depth >= self._max_queue_size:
            raise ServiceBusyError("Inference queue is full")

        loop = asyncio.get_running_loop()
        future: asyncio.Future[R] = loop.create_future()
        entry = _BatchItem(payload=item, future=future)

        if priority == PriorityType.SAFE_START:
            self._safe_start_queue.append(entry)
        else:
            self._normal_queue.append(entry)

        self._wakeup.set()
        return await future

    def _drain_batch(self) -> list[_BatchItem[T, R]]:
        batch: list[_BatchItem[T, R]] = []
        while len(batch) < self._max_batch_size:
            if self._safe_start_queue:
                batch.append(self._safe_start_queue.popleft())
            elif self._normal_queue:
                batch.append(self._normal_queue.popleft())
            else:
                break
        return batch

    def _fail_remaining(self, exc: BaseException) -> None:
        for queue in (self._safe_start_queue, self._normal_queue):
            while queue:
                entry = queue.popleft()
                if not entry.future.done():
                    entry.future.set_exception(exc)

    async def _worker_loop(self) -> None:
        while True:
            if self.queue_depth == 0:
                if self._stopping:
                    return
                self._wakeup.clear()
                if self.queue_depth == 0 and not self._stopping:
                    await self._wakeup.wait()
                continue

            if self.queue_depth < self._max_batch_size and self._max_wait_sec > 0.0 and not self._stopping:
                await asyncio.sleep(self._max_wait_sec)

            batch = self._drain_batch()
            if not batch:
                continue

            try:
                results = await self._handler([entry.payload for entry in batch])
                if len(results) != len(batch):
                    msg = f"Batch handler returned {len(results)} results for {len(batch)} items"
                    raise RuntimeError(msg)
            except BaseException as exc:
                for entry in batch:
                    if not entry.future.done():
                        entry.future.set_exception(exc)
            else:
                for entry, result in zip(batch, results, strict=True):
                    if not entry.future.done():
                        entry.future.set_result(result)
