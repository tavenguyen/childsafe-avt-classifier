"""Deterministic mock engines for local testing and Extension development (0 GPU, 0 network)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from childsafe_api.adapters.av_engine import VisualScanOutput
from childsafe_api.core.errors import (
    AppError,
    UnsupportedLivestreamError,
    YoutubeBotBlockedError,
)
from childsafe_api.domain.models import (
    FEATURE_VECTOR_BYTES,
    ActionType,
    AVInferenceOutput,
    BeepMode,
    BeepSpanDomain,
    DomainType,
    FeatureEntry,
    LabelName,
    PreparedMediaInfo,
    SourceMode,
    TranscriptOutput,
)

_ZERO_VECTOR_FP16 = b"\x00" * FEATURE_VECTOR_BYTES
_MOCK_TOXIC_KEYWORDS = ("fuck", "địt", "bitch", "lồn", "cặc", "chịch", "đồ ngu")
_MOCK_VI_MARKERS = ("địt", "lồn", "cặc", "chịch", "đồ ngu", "đ", "ă", "â", "ê", "ô", "ơ", "ư")


class MockAVEngine:
    """Mock AVInferenceEngine supporting canonical demo scenarios by video_id."""

    def __init__(self, *, ready: bool = True) -> None:
        self._ready = ready

    @property
    def is_ready(self) -> bool:
        return self._ready

    async def infer_batch(self, items: list[dict[str, Any]]) -> list[AVInferenceOutput]:
        outputs: list[AVInferenceOutput] = []
        for item in items:
            video_id = str(item.get("video_id", ""))
            window_idx = int(item.get("window_idx", 0))
            history = item.get("history", [])
            context_len = len(history) + 1
            entry = FeatureEntry(
                vector_fp16=_ZERO_VECTOR_FP16,
                audio_valid=True,
                window_idx=window_idx,
            )

            if video_id == "mockBotB001":
                raise YoutubeBotBlockedError()
            if video_id == "mockLive001":
                raise UnsupportedLivestreamError()
            if video_id == "mockAgeR001":
                outputs.append(
                    AVInferenceOutput(
                        logits=None,
                        probs=None,
                        domain=DomainType.LIVE_ACTION,
                        context_len=context_len,
                        feature_entry=entry,
                        action=ActionType.HARD_BLOCK,
                        triggered_label=None,
                        reason="platform_age_restricted",
                        source_mode=SourceMode.LIVE,
                    )
                )
            elif video_id == "mockViol001":
                outputs.append(
                    AVInferenceOutput(
                        logits=None,
                        probs={
                            LabelName.VIOLENCE.value: 0.95,
                            LabelName.DISTURBING.value: 0.2,
                            LabelName.NSFW.value: 0.05,
                        },
                        domain=DomainType.LIVE_ACTION,
                        context_len=context_len,
                        feature_entry=entry,
                        action=ActionType.HARD_BLOCK,
                        triggered_label=LabelName.VIOLENCE.value,
                        reason="mock_violence",
                        source_mode=SourceMode.LIVE,
                    )
                )
            else:
                outputs.append(
                    AVInferenceOutput(
                        logits=None,
                        probs={
                            LabelName.VIOLENCE.value: 0.02,
                            LabelName.DISTURBING.value: 0.03,
                            LabelName.NSFW.value: 0.01,
                        },
                        domain=DomainType.ANIMATION,
                        context_len=context_len,
                        feature_entry=entry,
                        action=ActionType.ALLOW,
                        triggered_label=None,
                        reason=None,
                        source_mode=SourceMode.LIVE,
                    )
                )
        return outputs

    def infer_static_tiles(
        self,
        tiles_rgb: Sequence[Any],
        *,
        mode: str = "static_tiles",
    ) -> VisualScanOutput:
        """Return deterministic offline Layer 4 NSFW scan output without torch/PIL/HF."""
        if not tiles_rgb:
            raise ValueError("tiles_rgb must contain at least one tile")
        count = len(tiles_rgb)
        tile_probs = tuple(0.02 for _ in range(count))
        max_tile = max(tile_probs)
        return VisualScanOutput(
            action=ActionType.ALLOW,
            mode=mode,
            nsfw_prob=max_tile,
            max_tile_nsfw=max_tile,
            tile_nsfw_probs=tile_probs,
            latency_ms=1.0,
        )


class MockTranscriptEngine:
    """Mock TranscriptEngine supporting warmup toggling and toxic beep/mute spans."""

    def __init__(self, *, ready: bool = True, default_video_id: str | None = None) -> None:
        self._ready = ready
        self._default_video_id = default_video_id

    @property
    def is_ready(self) -> bool:
        return self._ready

    def set_ready(self, ready: bool) -> None:
        """Toggle readiness flag (useful for testing TRANSCRIPT_WARMING_UP)."""
        self._ready = ready

    async def infer_chunk(
        self,
        pcm_bytes: bytes,
        chunk_start_sec: float,
        chunk_end_sec: float,
        audio_lang: str | None = None,
        *,
        video_id: str | None = None,
        audio_lang_source: str | None = None,
    ) -> TranscriptOutput:
        _ = pcm_bytes, audio_lang_source
        target_id = video_id if video_id is not None else self._default_video_id
        lang = audio_lang or "en"

        if target_id == "mockToxic01":
            mid_sec = (chunk_start_sec + chunk_end_sec) / 2.0
            spans = (
                BeepSpanDomain(
                    start_sec=round(chunk_start_sec + 0.5, 2),
                    end_sec=round(min(chunk_start_sec + 1.2, chunk_end_sec), 2),
                    mode=BeepMode.BEEP,
                    word="[REDACTED]",
                ),
                BeepSpanDomain(
                    start_sec=round(mid_sec, 2),
                    end_sec=round(min(mid_sec + 0.8, chunk_end_sec), 2),
                    mode=BeepMode.SILENT_MUTE,
                    word="[REDACTED]",
                ),
            )
            return TranscriptOutput(
                language=lang,
                action=ActionType.SOFT_INTERVENTION,
                toxic_prob=0.88,
                beep_spans=spans,
            )

        return TranscriptOutput(
            language=lang,
            action=ActionType.ALLOW,
            toxic_prob=0.05,
            beep_spans=(),
        )

    async def score_text_batch(
        self,
        texts: Sequence[str],
        *,
        lang: str = "auto",
    ) -> tuple[list[float], list[str]]:
        """Deterministic offline toxicity scoring for text-batch tests."""
        if not self._ready:
            raise AppError(
                "Transcript classifiers warming up",
                error_code="SERVICE_WARMING_UP",
                status_code=503,
            )
        norm_lang = (lang or "auto").strip().lower()
        probs: list[float] = []
        langs: list[str] = []
        for text in texts:
            lowered = text.lower()
            if norm_lang in {"vi", "en"}:
                item_lang = norm_lang
            elif any(marker in lowered for marker in _MOCK_VI_MARKERS):
                item_lang = "vi"
            else:
                item_lang = "en"
            is_toxic = any(kw in lowered for kw in _MOCK_TOXIC_KEYWORDS)
            probs.append(0.95 if is_toxic else 0.05)
            langs.append(item_lang)
        return probs, langs


class MockMediaFetcher:
    """Deterministic MockMediaFetcher for local testing without yt-dlp or network."""

    async def prepare(
        self,
        session_id: str,
        source: str,
        video_id: str,
        start_sec: float = 0.0,
        audio_lang: str | None = None,
    ) -> PreparedMediaInfo:
        _ = (session_id, start_sec)
        if video_id == "mockBotB001":
            raise YoutubeBotBlockedError()
        if video_id == "mockLive001":
            raise UnsupportedLivestreamError()
        if video_id == "mockAgeR001":
            return PreparedMediaInfo(
                source=source,
                video_id=video_id,
                duration_sec=180.0,
                is_live=False,
                age_restricted=True,
                audio_lang=audio_lang,
                stream_url=None,
                source_mode=SourceMode.LIVE,
                estimated_ready_ms=0,
            )
        return PreparedMediaInfo(
            source=source,
            video_id=video_id,
            duration_sec=300.0,
            is_live=False,
            age_restricted=False,
            audio_lang=audio_lang,
            stream_url=None,
            source_mode=SourceMode.LIVE,
            estimated_ready_ms=100,
        )

    async def cancel_session(self, session_id: str, video_id: str) -> None:
        _ = (session_id, video_id)
