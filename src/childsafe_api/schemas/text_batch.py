"""Pydantic v2 schemas and limits for hybrid ViSoBERT + RoBERTa text-batch moderation."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_TEXT_BATCH_ITEMS = 16
MAX_TEXT_ITEM_CHARS = 280
MAX_TEXT_BATCH_PAYLOAD_BYTES = 16 * 1024

TextBatchLang = Literal["auto", "vi", "en"]


class TextBatchRequest(BaseModel):
    """Request payload for ``POST /api/v1/infer/text-batch``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    texts: list[str] = Field(min_length=1, max_length=MAX_TEXT_BATCH_ITEMS)
    lang: TextBatchLang = "auto"

    @field_validator("texts")
    @classmethod
    def _validate_texts(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in values:
            stripped = item.strip()
            if not (1 <= len(stripped) <= MAX_TEXT_ITEM_CHARS):
                raise ValueError(
                    f"Each text item must be between 1 and {MAX_TEXT_ITEM_CHARS} characters"
                )
            cleaned.append(stripped)
        return cleaned


class TextBatchResponse(BaseModel):
    """Response payload for ``POST /api/v1/infer/text-batch``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    probs: list[float] = Field(default_factory=list)
    langs: list[str] = Field(default_factory=list)
    latency_ms: float = Field(ge=0.0)
    skipped: bool = False
    reason: str | None = None
