"""A token bucket per key, in memory (per instance)."""

from __future__ import annotations

import time
from collections.abc import Callable

MAX_KEYS = 10_000


class RateLimiter:
    """``allow(key)`` takes one token. A bucket holds ``burst`` tokens and
    refills at ``per_minute`` tokens a minute. Keys are bounded: when more than
    ``MAX_KEYS`` exist, full buckets are forgotten (they behave like new ones)."""

    def __init__(self, per_minute: int = 60, burst: int = 10, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._buckets: dict[str, tuple[float, float]] = {}
        self.configure(per_minute, burst)

    def configure(self, per_minute: int, burst: int | None = None) -> None:
        self.per_minute = max(1, int(per_minute))
        self.burst = max(1, int(burst if burst is not None else min(self.per_minute, 10)))

    def allow(self, key: str) -> bool:
        now = self._clock()
        tokens, last = self._buckets.get(key, (float(self.burst), now))
        tokens = min(float(self.burst), tokens + (now - last) * self.per_minute / 60.0)
        if tokens < 1.0:
            self._buckets[key] = (tokens, now)
            return False
        if key not in self._buckets and len(self._buckets) >= MAX_KEYS:
            self._prune(now)
        self._buckets[key] = (tokens - 1.0, now)
        return True

    def _prune(self, now: float) -> None:
        refill = self.per_minute / 60.0
        self._buckets = {
            k: (t, last) for k, (t, last) in self._buckets.items() if t + (now - last) * refill < self.burst
        }
        if len(self._buckets) >= MAX_KEYS:  # everyone is busy: start over rather than grow
            self._buckets.clear()
