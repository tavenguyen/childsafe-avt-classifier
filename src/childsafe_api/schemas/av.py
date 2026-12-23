"""Schemas for POST /api/v1/infer/av."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from childsafe_api.core.security import VIDEO_ID_RE
from childsafe_api.domain.models import ActionType, DomainType, PriorityType, SourceMode


class LabelScores(BaseModel):
    """Calibrated per-label probabilities."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    violence: float = Field(ge=0.0, le=1.0)
    disturbing: float = Field(ge=0.0, le=1.0)
    nsfw: float = Field(ge=0.0, le=1.0)


class AVInferRequest(BaseModel):
    """Lightweight JSON signal payload for Audio-Visual window inference."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: UUID
    source: str = Field(default="youtube", min_length=1, max_length=32)
    video_id: str = Field(min_length=1, max_length=64)
    timestamp_sec: float = Field(ge=0.0, le=43200.0)
    window_sec: float = Field(default=2.0)
    priority: PriorityType = PriorityType.NORMAL
    is_seek: bool = False
    is_ad: bool = False
    playback_rate: float = Field(default=1.0, ge=0.25, le=4.0)
    audio_lang: str | None = Field(default=None, max_length=16)

    @field_validator("source")
    @classmethod
    def _normalize_source(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("window_sec")
    @classmethod
    def _validate_window_sec(cls, value: float) -> float:
        if value != 2.0:
            raise ValueError("window_sec must be exactly 2.0")
        return value

    @model_validator(mode="after")
    def _validate_youtube_video_id(self) -> AVInferRequest:
        if self.source == "youtube" and not VIDEO_ID_RE.fullmatch(self.video_id):
            raise ValueError("video_id must match ^[A-Za-z0-9_-]{11}$ for source='youtube'")
        return self


class AVInferResponse(BaseModel):
    """Response payload for POST /api/v1/infer/av."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: str = Field(max_length=32)
    video_id: str = Field(max_length=64)
    window_idx: int = Field(ge=0)
    window_start_sec: float = Field(ge=0.0)
    window_end_sec: float = Field(ge=0.0)
    action: ActionType
    reason: str | None = Field(default=None, max_length=128)
    triggered_label: str | None = Field(default=None, max_length=32)
    domain: DomainType
    probs: LabelScores | None = None
    cache_hit: bool
    source_mode: SourceMode
    context_len: int = Field(ge=0)
    model_version: str = Field(max_length=64)
    latency_ms: float = Field(ge=0.0)
