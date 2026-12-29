"""Pydantic v2 schemas and limits for Layer 4 visual-tile NSFW screening."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

VisualScanMode = Literal["static_tiles", "video_burst"]

MAX_VISUAL_PAYLOAD_BYTES = 200 * 1024
MAX_VISUAL_TILES = 5
MAX_VIDEO_BURST_TILES = 4
MIN_VISUAL_DIM = 32
MAX_VISUAL_DIM = 512


class VisualFrameMeta(BaseModel):
    """Metadata decoded from the ``X-ChildSafe-Meta`` header for visual-frame requests."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mode: VisualScanMode = "static_tiles"
    score: int = Field(default=0, ge=0, le=10)
    wake_if_audible: bool = False


class VisualFrameResponse(BaseModel):
    """Response payload for ``POST /api/v1/infer/visual-frame``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    action: Literal["ALLOW", "HARD_BLOCK", "SKIPPED_COLD"]
    mode: VisualScanMode
    nsfw_prob: float = Field(ge=0.0, le=1.0)
    max_tile_nsfw: float = Field(ge=0.0, le=1.0)
    tile_nsfw_probs: list[float] = Field(default_factory=list)
    latency_ms: float = Field(ge=0.0)
