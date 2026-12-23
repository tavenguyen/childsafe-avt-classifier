"""Domain enums and immutable value objects."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

FEATURE_DIM = 2304
FEATURE_VECTOR_BYTES = FEATURE_DIM * 2  # FP16: 4608 bytes
FEATURE_ENTRY_BYTES = FEATURE_VECTOR_BYTES + 1  # + 1 byte audio_valid = 4609 bytes


class ActionType(StrEnum):
    ALLOW = "ALLOW"
    SOFT_INTERVENTION = "SOFT_INTERVENTION"
    HARD_BLOCK = "HARD_BLOCK"


class DomainType(StrEnum):
    ANIMATION = "animation"
    LIVE_ACTION = "live_action"


class LabelName(StrEnum):
    VIOLENCE = "violence"
    DISTURBING = "disturbing"
    NSFW = "nsfw"


class VerdictType(StrEnum):
    UNKNOWN = "UNKNOWN"
    SAFE_SEEN = "SAFE_SEEN"
    HARD_BLOCK = "HARD_BLOCK"


class SourceMode(StrEnum):
    LIVE = "live"
    DEMO_CACHE = "demo_cache"


class BeepMode(StrEnum):
    BEEP = "beep"
    SILENT_MUTE = "silent_mute"


class PriorityType(StrEnum):
    SAFE_START = "safe_start"
    NORMAL = "normal"


@dataclass(frozen=True)
class FeatureEntry:
    """Single window feature vector (FP16) plus audio_valid flag (exact 4609 bytes packed)."""

    vector_fp16: bytes
    audio_valid: bool
    window_idx: int

    def __post_init__(self) -> None:
        if len(self.vector_fp16) != FEATURE_VECTOR_BYTES:
            msg = f"vector_fp16 must be exactly {FEATURE_VECTOR_BYTES} bytes, got {len(self.vector_fp16)}"
            raise ValueError(msg)

    def pack(self) -> bytes:
        """Serialize to exact 4609-byte layout: 4608B FP16 vector + 1B audio_valid."""
        flag = b"\x01" if self.audio_valid else b"\x00"
        return self.vector_fp16 + flag

    @classmethod
    def unpack(cls, blob: bytes, window_idx: int) -> FeatureEntry:
        """Deserialize from exact 4609-byte layout."""
        if len(blob) != FEATURE_ENTRY_BYTES:
            msg = f"Packed FeatureEntry must be exactly {FEATURE_ENTRY_BYTES} bytes, got {len(blob)}"
            raise ValueError(msg)
        vector_fp16 = blob[:FEATURE_VECTOR_BYTES]
        audio_valid = blob[FEATURE_VECTOR_BYTES] != 0
        return cls(vector_fp16=vector_fp16, audio_valid=audio_valid, window_idx=window_idx)


@dataclass(frozen=True)
class HysteresisState:
    """Per-session, per-video tracking state for 2-threshold hysteresis and domain EMA."""

    owner_fingerprint: str
    last_window_idx: int = -1
    domain_ema: float = 0.5
    hits: dict[str, int] = field(
        default_factory=lambda: {
            LabelName.VIOLENCE.value: 0,
            LabelName.DISTURBING.value: 0,
            LabelName.NSFW.value: 0,
        }
    )


@dataclass(frozen=True)
class AVInferenceOutput:
    """Normalized output from an AV inference engine or cache."""

    logits: dict[str, float] | None
    probs: dict[str, float] | None
    domain: DomainType
    context_len: int
    feature_entry: FeatureEntry | None = None
    action: ActionType | None = None
    triggered_label: str | None = None
    reason: str | None = None
    source_mode: SourceMode = SourceMode.LIVE
    model_version: str = "causal_fusion_v3"


@dataclass(frozen=True)
class BeepSpanDomain:
    """Time span within a transcript chunk requiring beep or silent mute."""

    start_sec: float
    end_sec: float
    mode: BeepMode
    word: str = "[REDACTED]"


@dataclass(frozen=True)
class TranscriptOutput:
    """Normalized output from the transcript moderation pipeline."""

    language: str
    action: ActionType
    toxic_prob: float
    beep_spans: tuple[BeepSpanDomain, ...] = ()


@dataclass(frozen=True)
class PreparedMediaInfo:
    """Metadata returned by media fetcher when preparing a video stream."""

    source: str
    video_id: str
    duration_sec: float | None
    is_live: bool = False
    age_restricted: bool = False
    audio_lang: str | None = None
    stream_url: str | None = None
    source_mode: SourceMode = SourceMode.LIVE
    estimated_ready_ms: int = 2400


@dataclass(frozen=True)
class UrlCheckOutput:
    """Result from Layer-2 URL checker (long-tail blocklist + GSB proxy)."""

    hostname: str
    blocked: bool
    category: str | None = None
    cache_hit: bool = False
    source: str = "none"
