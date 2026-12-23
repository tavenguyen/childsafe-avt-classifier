"""Schemas for POST /api/v1/session/reset and GET /api/v1/video/{video_id}/status."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from childsafe_api.core.security import VIDEO_ID_RE
from childsafe_api.domain.models import VerdictType


class SessionResetRequest(BaseModel):
    """Atomic session reset request (typically triggered by seek debounce)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: UUID
    source: str = Field(default="youtube", min_length=1, max_length=32)
    video_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(default="seek", min_length=1, max_length=64)

    @field_validator("source")
    @classmethod
    def _normalize_source(cls, value: str) -> str:
        return value.strip().lower()

    @model_validator(mode="after")
    def _validate_youtube_video_id(self) -> SessionResetRequest:
        if self.source == "youtube" and not VIDEO_ID_RE.fullmatch(self.video_id):
            raise ValueError("video_id must match ^[A-Za-z0-9_-]{11}$ for source='youtube'")
        return self


class SessionResetResponse(BaseModel):
    """Response payload for POST /api/v1/session/reset."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: str = Field(default="reset_ok", max_length=32)


class VideoStatusResponse(BaseModel):
    """Response payload for GET /api/v1/video/{video_id}/status."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    video_id: str = Field(max_length=64)
    verdict: VerdictType = VerdictType.UNKNOWN
    triggered_label: str | None = Field(default=None, max_length=32)
    model_version: str = Field(default="causal_fusion_v3", max_length=64)
