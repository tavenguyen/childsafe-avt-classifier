"""Early video prefetch preparation endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from childsafe_api.api.v1.deps import (
    AVOrchestratorDep,
    ClientIPDep,
    rate_limit_dependency,
    verify_demo_access,
)
from childsafe_api.schemas.prepare import VideoPrepareRequest, VideoPrepareResponse

router = APIRouter(prefix="/api/v1", tags=["video"])


@router.post(
    "/video/prepare",
    response_model=VideoPrepareResponse,
    dependencies=[
        Depends(verify_demo_access),
        Depends(rate_limit_dependency("prepare")),
    ],
)
async def prepare_video(
    req: VideoPrepareRequest,
    client_ip: ClientIPDep,
    orchestrator: AVOrchestratorDep,
) -> VideoPrepareResponse:
    """Trigger early video prefetch on navigation commit."""
    return await orchestrator.prepare_video(req, client_ip)
