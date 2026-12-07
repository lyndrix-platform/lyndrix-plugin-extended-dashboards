"""Cache for the data of cards the host fetches itself.

One entry per (dashboard, revision, view, card): fifty browsers polling the same
card cause one probe round. Concurrent misses share one computation. The cache
is bounded; a changed document has a new revision and so a new key.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Hashable
from typing import Any

MAX_ENTRIES = 256


class CardDataCache:
    def __init__(self, max_entries: int = MAX_ENTRIES, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.max_entries = max_entries
        self._clock = clock
        # key -> (expires, fetched_at, value)
        self._items: dict[Hashable, tuple[float, int, Any]] = {}
        self._inflight: dict[Hashable, asyncio.Task[tuple[int, Any]]] = {}

    def __len__(self) -> int:
        return len(self._items)

    async def get(self, key: Hashable, ttl: float, producer: Callable[[], Awaitable[Any]]) -> tuple[Any, int]:
        """``(value, fetched_at)``; ``producer`` runs only on a miss."""
        hit = self._items.get(key)
        if hit is not None and self._clock() < hit[0]:
            return hit[2], hit[1]
        task = self._inflight.get(key)
        if task is None:
            task = asyncio.ensure_future(self._fill(key, ttl, producer))
            self._inflight[key] = task
            task.add_done_callback(lambda done, k=key: self._done(k, done))
        fetched_at, value = await asyncio.shield(task)
        return value, fetched_at

    async def _fill(self, key: Hashable, ttl: float, producer: Callable[[], Awaitable[Any]]) -> tuple[int, Any]:
        value = await producer()
        fetched_at = int(time.time())
        now = self._clock()
        self._items.pop(key, None)
        self._items[key] = (now + ttl, fetched_at, value)
        self._trim(now)
        return fetched_at, value

    def _done(self, key: Hashable, task: asyncio.Task) -> None:
        if self._inflight.get(key) is task:
            del self._inflight[key]
        if not task.cancelled():
            task.exception()  # mark retrieved; every waiter sees it through its own await

    def _trim(self, now: float) -> None:
        if len(self._items) <= self.max_entries:
            return
        self._items = {k: v for k, v in self._items.items() if v[0] > now}
        while len(self._items) > self.max_entries:
            del self._items[next(iter(self._items))]  # oldest first
