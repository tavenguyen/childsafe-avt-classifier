"""Structured application errors mapped to stable HTTP status and error codes."""

from __future__ import annotations


class AppError(Exception):
    """Base exception converted by FastAPI handlers into a sanitized JSON response."""

    status_code: int = 500
    error_code: str = "INTERNAL_ERROR"
    default_detail: str = "An unexpected error occurred"

    def __init__(
        self,
        detail: str | None = None,
        *,
        error_code: str | None = None,
        status_code: int | None = None,
    ) -> None:
        self.detail = detail if detail is not None else self.default_detail
        if error_code is not None:
            self.error_code = error_code
        if status_code is not None:
            self.status_code = status_code
        super().__init__(self.detail)


class RateLimitExceededError(AppError):
    status_code = 429
    error_code = "RATE_LIMIT_EXCEEDED"
    default_detail = "Rate limit exceeded"


class PayloadTooLargeError(AppError):
    status_code = 413
    error_code = "PAYLOAD_TOO_LARGE"
    default_detail = "Request body exceeds maximum allowed size"


class DemoOnlyRestrictedError(AppError):
    status_code = 403
    error_code = "DEMO_ONLY_RESTRICTED"
    default_detail = "Server is running in demo-only mode"


class SessionOwnershipMismatchError(AppError):
    status_code = 403
    error_code = "SESSION_OWNERSHIP_MISMATCH"
    default_detail = "Session does not belong to the requesting client"


class InvalidDemoCodeError(AppError):
    status_code = 403
    error_code = "INVALID_DEMO_CODE"
    default_detail = "Invalid or missing demo access code"


class UnsupportedLivestreamError(AppError):
    status_code = 422
    error_code = "UNSUPPORTED_LIVESTREAM"
    default_detail = "Livestream content is not supported"


class TranscriptWarmingUpError(AppError):
    status_code = 503
    error_code = "TRANSCRIPT_WARMING_UP"
    default_detail = "Transcript pipeline is still warming up"


class YoutubeBotBlockedError(AppError):
    status_code = 503
    error_code = "YOUTUBE_BOT_BLOCKED"
    default_detail = "Upstream video source temporarily blocked automated access"


class ServiceBusyError(AppError):
    status_code = 503
    error_code = "SERVICE_BUSY"
    default_detail = "Service is temporarily at capacity"


class InferenceTimeoutError(AppError):
    status_code = 504
    error_code = "INFERENCE_TIMEOUT"
    default_detail = "Inference deadline exceeded"


class InvalidVideoError(AppError):
    status_code = 400
    error_code = "INVALID_VIDEO"
    default_detail = "Invalid video identifier"


class UnsafeUrlError(AppError):
    status_code = 400
    error_code = "UNSAFE_URL"
    default_detail = "URL or hostname failed security validation"
