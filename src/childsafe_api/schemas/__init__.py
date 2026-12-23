"""Pydantic v2 request and response schemas for REST API v1."""

from childsafe_api.schemas.av import AVInferRequest, AVInferResponse, LabelScores
from childsafe_api.schemas.health import HealthResponse, ReadyResponse
from childsafe_api.schemas.prepare import VideoPrepareRequest, VideoPrepareResponse
from childsafe_api.schemas.session import (
    SessionResetRequest,
    SessionResetResponse,
    VideoStatusResponse,
)
from childsafe_api.schemas.transcript import (
    BeepSpan,
    TranscriptInferRequest,
    TranscriptInferResponse,
)
from childsafe_api.schemas.url_check import URLCheckRequest, URLCheckResponse

__all__ = [
    "AVInferRequest",
    "AVInferResponse",
    "BeepSpan",
    "HealthResponse",
    "LabelScores",
    "ReadyResponse",
    "SessionResetRequest",
    "SessionResetResponse",
    "TranscriptInferRequest",
    "TranscriptInferResponse",
    "URLCheckRequest",
    "URLCheckResponse",
    "VideoPrepareRequest",
    "VideoPrepareResponse",
    "VideoStatusResponse",
]
