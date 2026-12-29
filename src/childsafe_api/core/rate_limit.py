"""Async-safe tiered Token-Bucket rate limiter keyed by (endpoint, client_ip)."""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from dataclasses import dataclass


@dataclass(frozen=True)
class RateLimitRule:
    """Token-bucket parameters for a single endpoint tier."""

    rate_per_sec: float
    burst: int


DEFAULT_RATE_LIMITS: dict[str, RateLimitRule] = {
    "prepare": RateLimitRule(rate_per_sec=6 / 60.0, burst=2),
    "infer_av": RateLimitRule(rate_per_sec=45 / 60.0, burst=10),
    "infer_transcript": RateLimitRule(rate_per_sec=15 / 60.0, burst=4),
    "infer_text_batch": RateLimitRule(rate_per_sec=15 / 60.0, burst=5),
    "infer_visual_frame": RateLimitRule(rate_per_sec=20 / 60.0, burst=6),
    "url_check": RateLimitRule(rate_per_sec=30 / 60.0, burst=10),
    "session_reset": RateLimitRule(rate_per_sec=20 / 60.0, burst=5),
    "video_status": RateLimitRule(rate_per_sec=30 / 60.0, burst=10),
    "readyz": RateLimitRule(rate_per_sec=10 / 60.0, burst=3),
}


@dataclass
class _BucketState:
    tokens: float
    last_refill: float


class TieredRateLimiter:
    """Bounded-memory async Token-Bucket rate limiter per (endpoint, client_ip)."""

    def __init__(
        self,
        rules: dict[str, RateLimitRule] | None = None,
        *,
        max_clients: int = 10_000,
    ) -> None:
        self._rules = dict(rules) if rules is not None else dict(DEFAULT_RATE_LIMITS)
        self._max_clients = max(1, max_clients)
        self._buckets: OrderedDict[tuple[str, str], _BucketState] = OrderedDict()
        self._lock = asyncio.Lock()

    async def check(self, endpoint: str, client_ip: str) -> tuple[bool, float]:
        """Consume 1 token for (endpoint, client_ip); returns (allowed, retry_after_sec)."""
        rule = self._rules.get(endpoint)
        if rule is None:
            return True, 0.0

        key = (endpoint, (client_ip or "").strip() or "unknown")
        now = time.monotonic()

        async with self._lock:
            state = self._buckets.get(key)
            if state is None:
                while len(self._buckets) >= self._max_clients:
                    self._buckets.popitem(last=False)
                state = _BucketState(tokens=float(rule.burst), last_refill=now)
                self._buckets[key] = state
            else:
                elapsed = max(0.0, now - state.last_refill)
                state.tokens = min(float(rule.burst), state.tokens + elapsed * rule.rate_per_sec)
                state.last_refill = now
                self._buckets.move_to_end(key)

            if state.tokens >= 1.0:
                state.tokens -= 1.0
                return True, 0.0

            deficit = 1.0 - state.tokens
            retry_after = deficit / rule.rate_per_sec if rule.rate_per_sec > 0 else 1.0
            return False, round(max(0.001, retry_after), 3)
