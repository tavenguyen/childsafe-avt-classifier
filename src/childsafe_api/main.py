"""FastAPI application factory, security middlewares, exception handlers, and lifespan."""

from __future__ import annotations

import logging
import math
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from childsafe_api.adapters.demo_cache import LocalDemoCache
from childsafe_api.adapters.memory_store import MemoryStateStore
from childsafe_api.adapters.mock_engines import (
    MockAVEngine,
    MockMediaFetcher,
    MockTranscriptEngine,
)
from childsafe_api.adapters.url_checker import HybridUrlChecker
from childsafe_api.api.v1.routers import (
    av,
    chunks,
    health,
    prepare,
    session,
    text_batch,
    transcript,
    url_check,
    visual,
)
from childsafe_api.core.config import Settings, get_settings
from childsafe_api.core.errors import AppError, RateLimitExceededError
from childsafe_api.core.logging_hygiene import configure_logging
from childsafe_api.core.rate_limit import TieredRateLimiter
from childsafe_api.domain.policy import CalibrationConfig
from childsafe_api.domain.protocols import (
    AVInferenceEngine,
    DemoCache,
    MediaDecoder,
    MediaFetcher,
    StateStore,
    TranscriptEngine,
    UrlChecker,
)
from childsafe_api.schemas.text_batch import MAX_TEXT_BATCH_PAYLOAD_BYTES
from childsafe_api.schemas.visual import MAX_VISUAL_PAYLOAD_BYTES
from childsafe_api.services.av_orchestrator import AVOrchestrator
from childsafe_api.services.transcript_orchestrator import TranscriptOrchestrator

logger = logging.getLogger(__name__)

_SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cache-control", b"no-store"),
)

_PAYLOAD_TOO_LARGE_BODY = (
    b'{"error_code":"PAYLOAD_TOO_LARGE","detail":"Request body exceeds maximum size"}'
)


class _BodyTooLargeError(Exception):
    """Internal control-flow signal when streamed request body exceeds cap."""


class BodySizeLimitMiddleware:
    """Pure ASGI middleware enforcing max request body size on Content-Length and stream."""

    def __init__(
        self,
        app: ASGIApp,
        max_body_bytes: int,
        path_limits: dict[str, int] | None = None,
    ) -> None:
        self.app = app
        self.max_body_bytes = max(1, max_body_bytes)
        self.path_limits = {k: max(1, v) for k, v in (path_limits or {}).items()}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        effective_limit = self.path_limits.get(scope.get("path", ""), self.max_body_bytes)

        for header_name, header_value in scope.get("headers", ()):
            if header_name.lower() == b"content-length":
                try:
                    content_length = int(header_value.decode("latin-1").strip())
                except ValueError:
                    break
                if content_length > effective_limit:
                    await self._send_413(send)
                    return
                break

        bytes_received = 0
        body_too_large = False
        response_started = False

        async def _limited_receive() -> Message:
            nonlocal bytes_received, body_too_large
            message = await receive()
            if message["type"] == "http.request":
                chunk = message.get("body", b"")
                bytes_received += len(chunk)
                if bytes_received > effective_limit:
                    body_too_large = True
                    raise _BodyTooLargeError()
            return message

        async def _tracking_send(message: Message) -> None:
            nonlocal response_started
            if body_too_large:
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        with suppress(_BodyTooLargeError):
            await self.app(scope, _limited_receive, _tracking_send)
        if body_too_large and not response_started:
            await self._send_413(send)

    @staticmethod
    async def _send_413(send: Send) -> None:
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(_PAYLOAD_TOO_LARGE_BODY)).encode("latin-1")),
            *_SECURITY_HEADERS,
        ]
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": headers,
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": _PAYLOAD_TOO_LARGE_BODY,
                "more_body": False,
            }
        )


class SecurityHeadersMiddleware:
    """Pure ASGI middleware attaching baseline HTTP security headers to all responses."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def _send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                existing = list(message.get("headers", ()))
                existing_keys = {name.lower() for name, _ in existing}
                for key, value in _SECURITY_HEADERS:
                    if key not in existing_keys:
                        existing.append((key, value))
                message["headers"] = existing
            await send(message)

        await self.app(scope, receive, _send_with_headers)


def _default_mock_calibration() -> CalibrationConfig:
    """Fallback CalibrationConfig when running mock_mode without calibration.json."""
    return CalibrationConfig(
        temperature={"violence": 1.0, "disturbing": 1.0, "nsfw": 1.0},
        tau={"violence": 0.5, "disturbing": 0.5, "nsfw": 0.5},
        tau_med={"violence": 0.5, "disturbing": 0.5, "nsfw": 0.5},
        tau_high={"violence": 0.8, "disturbing": 0.8, "nsfw": 0.8},
        domain_calibration=False,
    )


def _load_calibration(settings: Settings) -> CalibrationConfig:
    if settings.calibration_path.is_file():
        return CalibrationConfig.from_json_file(settings.calibration_path)
    if settings.mock_mode:
        return _default_mock_calibration()
    raise RuntimeError(
        f"Calibration file not found at '{settings.calibration_path}' with mock_mode=False"
    )


def _resolve_cors_origins(settings: Settings) -> list[str]:
    ext_id = settings.allowed_extension_id.strip()
    if ext_id:
        return [f"chrome-extension://{ext_id}"]
    return ["http://localhost:8000", "http://127.0.0.1:8000"]


def create_app(
    settings: Settings | None = None,
    *,
    av_engine: AVInferenceEngine | None = None,
    transcript_engine: TranscriptEngine | None = None,
    media_fetcher: MediaFetcher | None = None,
    media_decoder: MediaDecoder | None = None,
    state_store: StateStore | None = None,
    url_checker: UrlChecker | None = None,
    demo_cache: DemoCache | None = None,
    gpu_lock: Any | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    cfg = settings if settings is not None else get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        secrets = [
            cfg.server_salt.get_secret_value(),
            cfg.demo_access_code.get_secret_value(),
            cfg.safe_browsing_api_key.get_secret_value(),
            cfg.ytdlp_cookies_b64.get_secret_value(),
            cfg.ytdlp_proxy_url.get_secret_value(),
        ]
        configure_logging(level=cfg.log_level, secrets=[s for s in secrets if s])

        if not cfg.mock_mode and (av_engine is None or transcript_engine is None):
            raise RuntimeError(
                "mock_mode=False requires injected real av_engine and transcript_engine "
                "(Phase 2 engines are not configured yet)"
            )

        resolved_store: StateStore = (
            state_store
            if state_store is not None
            else MemoryStateStore(
                max_sessions=cfg.max_sessions,
                max_active_sessions_per_ip=cfg.max_active_sessions_per_ip,
                session_ttl_sec=cfg.session_ttl_sec,
                max_av_cache=cfg.max_av_cache,
                max_tr_cache=cfg.max_tr_cache,
                max_feat_cache=cfg.max_feat_cache,
                max_url_cache=cfg.max_url_cache,
                max_negative_cache=cfg.max_negative_cache,
                verdict_ttl_sec=cfg.verdict_cache_ttl_sec,
            )
        )
        resolved_demo_cache: DemoCache = (
            demo_cache if demo_cache is not None else LocalDemoCache(cfg.demo_cache_dir)
        )
        resolved_url_checker: UrlChecker = (
            url_checker
            if url_checker is not None
            else HybridUrlChecker(
                state_store=resolved_store,
                blocklist_path=cfg.blocklist_longtail_path,
                safe_browsing_api_key=cfg.safe_browsing_api_key.get_secret_value(),
                max_daily_gsb_calls=cfg.max_daily_gsb_calls,
                cache_ttl_sec=cfg.url_cache_ttl_sec,
            )
        )
        resolved_av_engine: AVInferenceEngine = (
            av_engine if av_engine is not None else MockAVEngine()
        )
        resolved_tr_engine: TranscriptEngine = (
            transcript_engine if transcript_engine is not None else MockTranscriptEngine()
        )
        resolved_media_fetcher: MediaFetcher | None = (
            media_fetcher if media_fetcher is not None else (MockMediaFetcher() if cfg.mock_mode else None)
        )
        calibration = _load_calibration(cfg)

        app.state.settings = cfg
        app.state.state_store = resolved_store
        app.state.demo_cache = resolved_demo_cache
        app.state.url_checker = resolved_url_checker
        app.state.av_engine = resolved_av_engine
        app.state.transcript_engine = resolved_tr_engine
        app.state.media_fetcher = resolved_media_fetcher
        app.state.media_decoder = media_decoder
        resolved_gpu_lock = gpu_lock or getattr(resolved_av_engine, "_gpu_lock", None)
        app.state.gpu_lock = resolved_gpu_lock
        app.state.visual_pending = 0
        app.state.rate_limiter = TieredRateLimiter()
        app.state.av_orchestrator = AVOrchestrator(
            state_store=resolved_store,
            av_engine=resolved_av_engine,
            demo_cache=resolved_demo_cache,
            calibration=calibration,
            settings=cfg,
            media_fetcher=resolved_media_fetcher,
            media_decoder=media_decoder,
        )
        app.state.transcript_orchestrator = TranscriptOrchestrator(
            state_store=resolved_store,
            transcript_engine=resolved_tr_engine,
            demo_cache=resolved_demo_cache,
            settings=cfg,
            media_decoder=media_decoder,
            gpu_lock=resolved_gpu_lock,
        )

        logger.info("ChildSafe API started (env=%s, mock_mode=%s)", cfg.env, cfg.mock_mode)
        yield
        logger.info("ChildSafe API shutting down")

    app = FastAPI(
        title="ChildSafe AVT Classifier API",
        version="1.0.0",
        lifespan=lifespan,
    )

    # Middlewares (outermost added last): body limit -> security headers -> CORS -> app
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_resolve_cors_origins(cfg),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-Demo-Code", "X-ChildSafe-Meta"],
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        BodySizeLimitMiddleware,
        max_body_bytes=cfg.max_request_body_bytes,
        path_limits={
            "/api/v1/infer/av-chunk": cfg.max_av_chunk_bytes,
            "/api/v1/infer/transcript-chunk": cfg.max_tr_chunk_bytes,
            "/api/v1/infer/visual-frame": MAX_VISUAL_PAYLOAD_BYTES,
            "/api/v1/infer/text-batch": MAX_TEXT_BATCH_PAYLOAD_BYTES,
        },
    )

    @app.exception_handler(AppError)
    async def _handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        headers: dict[str, str] | None = None
        if isinstance(exc, RateLimitExceededError):
            retry_after: Any = getattr(exc, "retry_after", None)
            if retry_after is not None:
                headers = {"Retry-After": str(max(1, math.ceil(float(retry_after))))}
        return JSONResponse(
            status_code=exc.status_code,
            content={"error_code": exc.error_code, "detail": exc.detail},
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        _request: Request,
        _exc: RequestValidationError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"error_code": "VALIDATION_ERROR", "detail": "Invalid request payload"},
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        tb = exc.__traceback__
        while tb is not None and tb.tb_next is not None:
            tb = tb.tb_next
        loc = f"{tb.tb_frame.f_code.co_filename}:{tb.tb_lineno}" if tb is not None else "unknown"
        logger.error("Unhandled exception: %s at %s", type(exc).__name__, loc)
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in _SECURITY_HEADERS}
        return JSONResponse(
            status_code=500,
            content={"error_code": "INTERNAL_ERROR", "detail": "Internal server error"},
            headers=headers,
        )

    app.include_router(health.router)
    app.include_router(av.router)
    app.include_router(transcript.router)
    app.include_router(text_batch.router)
    app.include_router(chunks.router)
    app.include_router(visual.router)
    app.include_router(prepare.router)
    app.include_router(url_check.router)
    app.include_router(session.router)

    return app


app = create_app()
