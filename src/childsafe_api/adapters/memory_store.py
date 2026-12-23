"""Bounded in-memory LRU+TTL StateStore adapter for single-worker deployments."""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from typing import Any

from childsafe_api.core.errors import SessionOwnershipMismatchError
from childsafe_api.core.security import verify_constant_time
from childsafe_api.domain.models import FeatureEntry, HysteresisState, VerdictType


@dataclass
class _CacheEntry:
    value: Any
    expires_at: float


@dataclass
class _SessionRecord:
    owner_fingerprint: str
    expires_at: float
    hysteresis: HysteresisState
    history: deque[tuple[int, bytes]] = field(default_factory=deque)


@dataclass
class _QuorumRecord:
    voters: set[str]
    triggered_label: str
    expires_at: float


class _BoundedTTLCache:
    """OrderedDict-based LRU cache with monotonic TTL expiration."""

    def __init__(self, max_size: int) -> None:
        self._max_size = max(1, max_size)
        self._data: OrderedDict[str, _CacheEntry] = OrderedDict()

    def get(self, key: str, now: float) -> Any | None:
        entry = self._data.get(key)
        if entry is None:
            return None
        if entry.expires_at <= now:
            self._data.pop(key, None)
            return None
        self._data.move_to_end(key)
        return entry.value

    def set(self, key: str, value: Any, ttl_sec: int, now: float) -> None:
        if ttl_sec <= 0:
            self._data.pop(key, None)
            return
        self._data[key] = _CacheEntry(value=value, expires_at=now + ttl_sec)
        self._data.move_to_end(key)
        while len(self._data) > self._max_size:
            self._data.popitem(last=False)

    def __len__(self) -> int:
        return len(self._data)


class MemoryStateStore:
    """Thread-safe (asyncio.Lock) bounded in-memory StateStore implementation."""

    def __init__(
        self,
        *,
        max_sessions: int = 200,
        max_active_sessions_per_ip: int = 5,
        session_ttl_sec: int = 300,
        max_av_cache: int = 10_000,
        max_tr_cache: int = 5_000,
        max_feat_cache: int = 1_000,
        max_url_cache: int = 5_000,
        max_negative_cache: int = 2_000,
        verdict_ttl_sec: int = 3600,
        max_verdicts: int = 5_000,
    ) -> None:
        self._lock = asyncio.Lock()
        self._max_sessions = max(1, max_sessions)
        self._max_active_sessions_per_ip = max(1, max_active_sessions_per_ip)
        self._session_ttl_sec = max(1, session_ttl_sec)
        self._verdict_ttl_sec = max(1, verdict_ttl_sec)

        self._sessions: OrderedDict[tuple[str, str], _SessionRecord] = OrderedDict()
        self._av_cache = _BoundedTTLCache(max_av_cache)
        self._tr_cache = _BoundedTTLCache(max_tr_cache)
        self._feat_cache = _BoundedTTLCache(max_feat_cache)
        self._url_cache = _BoundedTTLCache(max_url_cache)
        self._negative_cache = _BoundedTTLCache(max_negative_cache)
        self._verdicts = _BoundedTTLCache(max_verdicts)
        self._quorum: OrderedDict[tuple[str, str], _QuorumRecord] = OrderedDict()
        self._max_quorum = max(1, max_verdicts)

    def _get_live_session(self, key: tuple[str, str], now: float) -> _SessionRecord | None:
        record = self._sessions.get(key)
        if record is None:
            return None
        if record.expires_at <= now:
            self._sessions.pop(key, None)
            return None
        self._sessions.move_to_end(key)
        return record

    def _evict_expired_sessions(self, now: float) -> None:
        expired = [k for k, rec in self._sessions.items() if rec.expires_at <= now]
        for key in expired:
            self._sessions.pop(key, None)

    def _enforce_per_ip_limit(self, owner_fingerprint: str) -> None:
        ip_keys = [
            key
            for key, rec in self._sessions.items()
            if verify_constant_time(rec.owner_fingerprint, owner_fingerprint)
        ]
        overflow = len(ip_keys) - self._max_active_sessions_per_ip
        for key in ip_keys[: max(0, overflow)]:
            self._sessions.pop(key, None)

    async def get_history(self, session_id: str, video_id: str, limit: int) -> list[FeatureEntry]:
        if limit <= 0:
            return []
        async with self._lock:
            now = time.monotonic()
            record = self._get_live_session((session_id, video_id), now)
            if record is None or not record.history:
                return []
            items = list(record.history)[-limit:]
            return [FeatureEntry.unpack(blob, win_idx) for win_idx, blob in items]

    async def get_hysteresis(self, session_id: str, video_id: str) -> HysteresisState | None:
        async with self._lock:
            now = time.monotonic()
            record = self._get_live_session((session_id, video_id), now)
            if record is None:
                return None
            return record.hysteresis

    async def update_session_state(
        self,
        session_id: str,
        video_id: str,
        owner_fingerprint: str,
        entry: FeatureEntry,
        hysteresis: HysteresisState,
        max_history: int = 8,
    ) -> None:
        packed_blob = entry.pack()
        key = (session_id, video_id)
        async with self._lock:
            now = time.monotonic()
            self._evict_expired_sessions(now)
            existing = self._sessions.get(key)
            if existing is not None:
                if not verify_constant_time(owner_fingerprint, existing.owner_fingerprint):
                    raise SessionOwnershipMismatchError()
                existing.expires_at = now + self._session_ttl_sec
                existing.hysteresis = hysteresis
                existing.history.append((entry.window_idx, packed_blob))
                while len(existing.history) > max(1, max_history):
                    existing.history.popleft()
                self._sessions.move_to_end(key)
            else:
                history_dq: deque[tuple[int, bytes]] = deque([(entry.window_idx, packed_blob)])
                self._sessions[key] = _SessionRecord(
                    owner_fingerprint=owner_fingerprint,
                    expires_at=now + self._session_ttl_sec,
                    hysteresis=hysteresis,
                    history=history_dq,
                )
                self._sessions.move_to_end(key)
                self._enforce_per_ip_limit(owner_fingerprint)
                while len(self._sessions) > self._max_sessions:
                    self._sessions.popitem(last=False)

    async def reset_session(
        self,
        session_id: str,
        video_id: str,
        owner_fingerprint: str,
    ) -> None:
        key = (session_id, video_id)
        async with self._lock:
            now = time.monotonic()
            record = self._sessions.get(key)
            if record is None:
                return
            if record.expires_at <= now:
                self._sessions.pop(key, None)
                return
            if not verify_constant_time(owner_fingerprint, record.owner_fingerprint):
                raise SessionOwnershipMismatchError()
            self._sessions.pop(key, None)

    async def get_av_cache(self, cache_key: str) -> dict[str, Any] | None:
        async with self._lock:
            value = self._av_cache.get(cache_key, time.monotonic())
            return dict(value) if value is not None else None

    async def set_av_cache(self, cache_key: str, payload: dict[str, Any], ttl_sec: int) -> None:
        async with self._lock:
            self._av_cache.set(cache_key, dict(payload), ttl_sec, time.monotonic())

    async def get_tr_cache(self, cache_key: str) -> dict[str, Any] | None:
        async with self._lock:
            value = self._tr_cache.get(cache_key, time.monotonic())
            return dict(value) if value is not None else None

    async def set_tr_cache(self, cache_key: str, payload: dict[str, Any], ttl_sec: int) -> None:
        async with self._lock:
            self._tr_cache.set(cache_key, dict(payload), ttl_sec, time.monotonic())

    async def get_feat_cache(self, cache_key: str) -> FeatureEntry | None:
        async with self._lock:
            stored = self._feat_cache.get(cache_key, time.monotonic())
            if stored is None:
                return None
            window_idx, blob = stored
            return FeatureEntry.unpack(blob, window_idx)

    async def set_feat_cache(self, cache_key: str, entry: FeatureEntry, ttl_sec: int) -> None:
        packed = (entry.window_idx, entry.pack())
        async with self._lock:
            self._feat_cache.set(cache_key, packed, ttl_sec, time.monotonic())

    async def get_url_cache(self, hostname: str) -> dict[str, Any] | None:
        async with self._lock:
            value = self._url_cache.get(hostname, time.monotonic())
            return dict(value) if value is not None else None

    async def set_url_cache(self, hostname: str, payload: dict[str, Any], ttl_sec: int) -> None:
        async with self._lock:
            self._url_cache.set(hostname, dict(payload), ttl_sec, time.monotonic())

    async def get_negative_cache(self, source: str, video_id: str) -> str | None:
        key = f"{source}:{video_id}"
        async with self._lock:
            value = self._negative_cache.get(key, time.monotonic())
            return str(value) if value is not None else None

    async def set_negative_cache(
        self,
        source: str,
        video_id: str,
        reason: str,
        ttl_sec: int,
    ) -> None:
        key = f"{source}:{video_id}"
        async with self._lock:
            self._negative_cache.set(key, reason, ttl_sec, time.monotonic())

    async def get_video_verdict(self, version: str, video_id: str) -> dict[str, Any] | None:
        key = f"{version}:{video_id}"
        async with self._lock:
            value = self._verdicts.get(key, time.monotonic())
            return dict(value) if value is not None else None

    async def record_quorum_vote(
        self,
        version: str,
        video_id: str,
        ip_subnet_hash: str,
        triggered_label: str,
        min_voters: int,
    ) -> int:
        qkey = (version, video_id)
        vkey = f"{version}:{video_id}"
        async with self._lock:
            now = time.monotonic()
            record = self._quorum.get(qkey)
            if record is None or record.expires_at <= now:
                record = _QuorumRecord(
                    voters={ip_subnet_hash},
                    triggered_label=triggered_label,
                    expires_at=now + self._verdict_ttl_sec,
                )
                self._quorum[qkey] = record
            else:
                record.voters.add(ip_subnet_hash)
                record.triggered_label = triggered_label
                record.expires_at = now + self._verdict_ttl_sec
            self._quorum.move_to_end(qkey)

            while len(self._quorum) > self._max_quorum:
                self._quorum.popitem(last=False)

            voter_count = len(record.voters)
            if voter_count >= max(1, min_voters):
                self._verdicts.set(
                    vkey,
                    {
                        "verdict": VerdictType.HARD_BLOCK.value,
                        "triggered_label": triggered_label,
                        "reason": "quorum_hard_block",
                        "voter_count": voter_count,
                    },
                    self._verdict_ttl_sec,
                    now,
                )
            return voter_count
