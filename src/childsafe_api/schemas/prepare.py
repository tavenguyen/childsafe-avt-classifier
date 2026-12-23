"""Schemas for POST /api/v1/video/prepare."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from childsafe_api.core.security import VIDEO_ID_RE
from childsafe_api.domain.models import VerdictType


class VideoPrepareRequest(BaseModel):
    """Early prefetch trigger fired by the Extension on navigation commit."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: UUID
    source: str = Field(default="youtube", min_length=1, max_length=32)
    video_id: str = Field(min_length=1, max_length=64)
    start_sec: float = Field(default=0.0, ge=0.0, le=43200.0)
    audio_lang: str | None = Field(default=None, max_length=16)

    @field_validator("source")
    @classmethod
    def _normalize_source(cls, value: str) -> str:
        return value.strip().lower()

    @model_validator(mode="after")
    def _validate_youtube_video_id(self) -> VideoPrepareRequest:
        if self.source == "youtube" and not VIDEO_ID_RE.fullmatch(self.video_id):
            raise ValueError("video_id must match ^[A-Za-z0-9_-]{11}$ for source='youtube'")
        return self


class VideoPrepareResponse(BaseModel):
    """Response payload for POST /api/v1/video/prepare."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: str = Field(max_length=32)
    verdict: VerdictType = VerdictType.UNKNOWN
    reason: str | None = Field(default=None, max_length=128)
    estimated_ready_ms: int = Field(default=0, ge=0)
