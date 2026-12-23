"""Health and readiness probe endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from childsafe_api.api.v1.deps import (
    AVEngineDep,
    TranscriptEngineDep,
    rate_limit_dependency,
)
from childsafe_api.schemas.health import HealthResponse, ReadyResponse

router = APIRouter(tags=["health"])


@router.get("/healthz", response_model=HealthResponse)
async def healthz() -> HealthResponse:
    """Liveness probe."""
    return HealthResponse(status="ok")


@router.get(
    "/readyz",
    response_model=ReadyResponse,
    dependencies=[Depends(rate_limit_dependency("readyz"))],
)
async def readyz(
    av_engine: AVEngineDep,
    transcript_engine: TranscriptEngineDep,
) -> ReadyResponse | JSONResponse:
    """Readiness probe; opens once AV engine is ready."""
    if not av_engine.is_ready:
        return JSONResponse(
            status_code=503,
            content={"error_code": "SERVICE_BUSY", "detail": "AV engine warming up"},
        )
    return ReadyResponse(
        status="ready",
        av_ready=True,
        transcript_ready=transcript_engine.is_ready,
    )
