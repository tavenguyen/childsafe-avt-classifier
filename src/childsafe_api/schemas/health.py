"""Schemas for GET /healthz and GET /readyz."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    """Liveness probe response."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: str = Field(default="ok", max_length=32)


class ReadyResponse(BaseModel):
    """Readiness probe response (opens early once AV is ready)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: str = Field(max_length=32)
    av_ready: bool
    transcript_ready: bool
