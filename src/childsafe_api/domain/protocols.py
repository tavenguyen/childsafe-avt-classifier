"""Domain Protocol interfaces decoupling services from infrastructure adapters."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from childsafe_api.domain.models import (
    AVInferenceOutput,
    FeatureEntry,
    HysteresisState,
    PreparedMediaInfo,
    TranscriptOutput,
    UrlCheckOutput,
)


class StateStore(Protocol):
    """Atomic state, history, hysteresis, shared cache, and quorum storage contract."""

    async def get_history(self, session_id: str, video_id: str, limit: int) -> list[FeatureEntry]: ...

    async def get_hysteresis(self, session_id: str, video_id: str) -> HysteresisState | None: ...

    async def update_session_state(
        self,
        session_id: str,
        video_id: str,
        owner_fingerprint: str,
        entry: FeatureEntry,
        hysteresis: HysteresisState,
        max_history: int = 8,
    ) -> None: ...

    async def reset_session(
        self,
        session_id: str,
        video_id: str,
        owner_fingerprint: str,
    ) -> None: ...

    async def get_av_cache(self, cache_key: str) -> dict[str, Any] | None: ...

    async def set_av_cache(self, cache_key: str, payload: dict[str, Any], ttl_sec: int) -> None: ...

    async def get_tr_cache(self, cache_key: str) -> dict[str, Any] | None: ...

    async def set_tr_cache(self, cache_key: str, payload: dict[str, Any], ttl_sec: int) -> None: ...

    async def get_feat_cache(self, cache_key: str) -> FeatureEntry | None: ...

    async def set_feat_cache(self, cache_key: str, entry: FeatureEntry, ttl_sec: int) -> None: ...

    async def get_url_cache(self, hostname: str) -> dict[str, Any] | None: ...

    async def set_url_cache(self, hostname: str, payload: dict[str, Any], ttl_sec: int) -> None: ...

    async def get_negative_cache(self, source: str, video_id: str) -> str | None: ...

    async def set_negative_cache(
        self, source: str, video_id: str, reason: str, ttl_sec: int
    ) -> None: ...

    async def get_video_verdict(self, version: str, video_id: str) -> dict[str, Any] | None: ...

    async def record_quorum_vote(
        self,
        version: str,
        video_id: str,
        ip_subnet_hash: str,
        triggered_label: str,
        min_voters: int,
    ) -> int: ...


class AVInferenceEngine(Protocol):
    """Causal Audio-Visual inference engine contract."""

    @property
    def is_ready(self) -> bool: ...

    async def infer_batch(self, items: list[dict[str, Any]]) -> list[AVInferenceOutput]: ...

    def infer_static_tiles(
        self,
        tiles_rgb: Sequence[Any],
        *,
        mode: str = "static_tiles",
    ) -> Any: ...


class TranscriptEngine(Protocol):
    """Transcript VAD + ASR + Toxicity + Lexicon engine contract."""

    @property
    def is_ready(self) -> bool: ...

    async def infer_chunk(
        self,
        pcm_bytes: bytes,
        chunk_start_sec: float,
        chunk_end_sec: float,
        audio_lang: str | None = None,
        *,
        audio_lang_source: str | None = None,
        video_id: str | None = None,
    ) -> TranscriptOutput: ...

    async def score_text_batch(
        self,
        texts: Sequence[str],
        *,
        lang: str = "auto",
    ) -> tuple[list[float], list[str]]: ...


class MediaFetcher(Protocol):
    """Media resolver and RAM-buffered prefetcher contract."""

    async def prepare(
        self,
        session_id: str,
        source: str,
        video_id: str,
        start_sec: float = 0.0,
        audio_lang: str | None = None,
    ) -> PreparedMediaInfo: ...

    async def cancel_session(self, session_id: str, video_id: str) -> None: ...


class MediaDecoder(Protocol):
    """Window decoder for RGB frames and 16 kHz PCM audio slices."""

    async def decode_av_window(
        self,
        session_id: str,
        source: str,
        video_id: str,
        window_start_sec: float,
        window_sec: float = 2.0,
    ) -> tuple[bytes, bytes, bool]: ...

    async def decode_audio_chunk(
        self,
        session_id: str,
        source: str,
        video_id: str,
        chunk_start_sec: float,
        chunk_end_sec: float,
    ) -> bytes: ...


class UrlChecker(Protocol):
    """Layer-2 hostname reputation checker contract."""

    async def check(self, hostname: str) -> UrlCheckOutput: ...


class DemoCache(Protocol):
    """Pre-cached demo pack reader contract."""

    def has_video(self, video_id: str) -> bool: ...

    def get_av_window(self, video_id: str, window_idx: int) -> dict[str, Any] | None: ...

    def get_transcript_chunk(self, video_id: str, chunk_idx: int) -> dict[str, Any] | None: ...
