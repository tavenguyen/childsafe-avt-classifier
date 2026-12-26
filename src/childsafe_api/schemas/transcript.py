"""Schemas for POST /api/v1/infer/transcript."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from childsafe_api.core.security import VIDEO_ID_RE
from childsafe_api.domain.models import ActionType, BeepMode


class BeepSpan(BaseModel):
    """Audio intervention span (beep or silent mute)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    start_sec: float = Field(ge=0.0, le=86400.0)
    end_sec: float = Field(ge=0.0, le=86400.0)
    mode: BeepMode
    word: str = Field(default="[REDACTED]", max_length=64)

    @model_validator(mode="after")
    def _validate_bounds(self) -> BeepSpan:
        if self.end_sec < self.start_sec:
            raise ValueError("end_sec must be >= start_sec")
        return self


class TranscriptInferRequest(BaseModel):
    """Lightweight JSON signal payload for Transcript chunk moderation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: UUID
    source: str = Field(default="youtube", min_length=1, max_length=32)
    video_id: str = Field(min_length=1, max_length=64)
    chunk_start_sec: float = Field(ge=0.0, le=86400.0)
    chunk_end_sec: float = Field(ge=0.0, le=86400.0)
    overlap_sec: float = Field(default=2.0, ge=0.0, le=4.0)
    is_ad: bool = False
    audio_lang: str | None = Field(default=None, max_length=16)

    @field_validator("source")
    @classmethod
    def _normalize_source(cls, value: str) -> str:
        return value.strip().lower()

    @model_validator(mode="after")
    def _validate_request(self) -> TranscriptInferRequest:
        if self.source == "youtube" and not VIDEO_ID_RE.fullmatch(self.video_id):
            raise ValueError("video_id must match ^[A-Za-z0-9_-]{11}$ for source='youtube'")
        if self.chunk_end_sec <= self.chunk_start_sec:
            raise ValueError("chunk_end_sec must be > chunk_start_sec")
        if (self.chunk_end_sec - self.chunk_start_sec) > 20.0:
            raise ValueError("transcript chunk duration must be <= 20.0 seconds")
        return self


class TranscriptInferResponse(BaseModel):
    """Response payload for POST /api/v1/infer/transcript."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: str = Field(max_length=32)
    video_id: str = Field(max_length=64)
    chunk_start_sec: float = Field(ge=0.0)
    chunk_end_sec: float = Field(ge=0.0)
    language: str = Field(max_length=16)
    action: ActionType
    toxic_prob: float = Field(ge=0.0, le=1.0)
    beep_spans: list[BeepSpan] = Field(default_factory=list)
    latency_ms: float = Field(ge=0.0)
