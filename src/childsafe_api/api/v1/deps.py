"""FastAPI dependencies for API v1: client IP, demo auth, rate limiting, and DI getters."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request

from childsafe_api.core.config import Settings
from childsafe_api.core.errors import InvalidDemoCodeError, RateLimitExceededError
from childsafe_api.core.security import verify_demo_code
from childsafe_api.domain.protocols import (
    AVInferenceEngine,
    StateStore,
    TranscriptEngine,
    UrlChecker,
)
from childsafe_api.services.av_orchestrator import AVOrchestrator
from childsafe_api.services.transcript_orchestrator import TranscriptOrchestrator


class _RateLimitExceededWithRetry(RateLimitExceededError):
    """RateLimitExceededError carrying Retry-After duration in seconds."""

    def __init__(self, retry_after: float, detail: str | None = None) -> None:
        super().__init__(detail)
        self.retry_after = retry_after


def get_settings_dep(request: Request) -> Settings:
    """Return application Settings stored on app.state."""
    return request.app.state.settings  # type: ignore[no-any-return]


def get_state_store(request: Request) -> StateStore:
    """Return the active StateStore stored on app.state."""
    return request.app.state.state_store  # type: ignore[no-any-return]


def get_av_orchestrator(request: Request) -> AVOrchestrator:
    """Return the AVOrchestrator stored on app.state."""
    return request.app.state.av_orchestrator  # type: ignore[no-any-return]


def get_transcript_orchestrator(request: Request) -> TranscriptOrchestrator:
    """Return the TranscriptOrchestrator stored on app.state."""
    return request.app.state.transcript_orchestrator  # type: ignore[no-any-return]


def get_url_checker(request: Request) -> UrlChecker:
    """Return the UrlChecker stored on app.state."""
    return request.app.state.url_checker  # type: ignore[no-any-return]


def get_av_engine(request: Request) -> AVInferenceEngine:
    """Return the AVInferenceEngine stored on app.state."""
    return request.app.state.av_engine  # type: ignore[no-any-return]


def get_transcript_engine(request: Request) -> TranscriptEngine:
    """Return the TranscriptEngine stored on app.state."""
    return request.app.state.transcript_engine  # type: ignore[no-any-return]


def get_client_ip(request: Request) -> str:
    """Return peer IP from request.client safely without trusting spoofed headers."""
    if request.client is not None and request.client.host:
        return request.client.host
    return "127.0.0.1"


def verify_demo_access(request: Request) -> None:
    """Guard endpoints with optional constant-time X-Demo-Code verification."""
    settings: Settings = request.app.state.settings
    configured = settings.demo_access_code.get_secret_value()
    provided = request.headers.get("X-Demo-Code")
    if not verify_demo_code(provided, configured):
        raise InvalidDemoCodeError()


def rate_limit_dependency(endpoint: str) -> Callable[..., object]:
    """Create a FastAPI dependency enforcing the tiered token-bucket limit."""

    async def _check_limit(
        request: Request,
        client_ip: Annotated[str, Depends(get_client_ip)],
    ) -> None:
        allowed, retry_after = await request.app.state.rate_limiter.check(endpoint, client_ip)
        if not allowed:
            raise _RateLimitExceededWithRetry(retry_after=retry_after)

    return _check_limit


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
StateStoreDep = Annotated[StateStore, Depends(get_state_store)]
AVOrchestratorDep = Annotated[AVOrchestrator, Depends(get_av_orchestrator)]
TranscriptOrchestratorDep = Annotated[TranscriptOrchestrator, Depends(get_transcript_orchestrator)]
UrlCheckerDep = Annotated[UrlChecker, Depends(get_url_checker)]
AVEngineDep = Annotated[AVInferenceEngine, Depends(get_av_engine)]
TranscriptEngineDep = Annotated[TranscriptEngine, Depends(get_transcript_engine)]
ClientIPDep = Annotated[str, Depends(get_client_ip)]
