"""Audio-Visual inference endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from childsafe_api.api.v1.deps import (
    AVOrchestratorDep,
    ClientIPDep,
    rate_limit_dependency,
    verify_demo_access,
)
from childsafe_api.schemas.av import AVInferRequest, AVInferResponse

router = APIRouter(prefix="/api/v1", tags=["inference"])


@router.post(
    "/infer/av",
    response_model=AVInferResponse,
    dependencies=[
        Depends(verify_demo_access),
        Depends(rate_limit_dependency("infer_av")),
    ],
)
async def infer_av(
    req: AVInferRequest,
    client_ip: ClientIPDep,
    orchestrator: AVOrchestratorDep,
) -> AVInferResponse:
    """Run causal Audio-Visual moderation for a single quantized window."""
    return await orchestrator.infer_av(req, client_ip)
