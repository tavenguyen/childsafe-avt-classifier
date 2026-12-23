"""Schemas for POST /api/v1/url/check."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from childsafe_api.core.errors import UnsafeUrlError
from childsafe_api.core.net_guard import validate_rfc1035_hostname


class URLCheckRequest(BaseModel):
    """Layer-2 URL reputation check payload (hostname only, never path/query)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    hostname: str = Field(min_length=1, max_length=253)

    @field_validator("hostname")
    @classmethod
    def _validate_hostname(cls, value: str) -> str:
        try:
            return validate_rfc1035_hostname(value)
        except UnsafeUrlError as exc:
            raise ValueError(exc.detail) from exc


class URLCheckResponse(BaseModel):
    """Response payload for POST /api/v1/url/check."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    hostname: str = Field(max_length=253)
    blocked: bool
    category: str | None = Field(default=None, max_length=64)
    cache_hit: bool
