"""Transcript toxicity and profanity moderation endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from childsafe_api.api.v1.deps import (
    ClientIPDep,
    TranscriptOrchestratorDep,
    rate_limit_dependency,
    verify_demo_access,
)
from childsafe_api.schemas.transcript import (
    TranscriptInferRequest,
    TranscriptInferResponse,
)

router = APIRouter(prefix="/api/v1", tags=["inference"])


@router.post(
    "/infer/transcript",
    response_model=TranscriptInferResponse,
    dependencies=[
        Depends(verify_demo_access),
        Depends(rate_limit_dependency("infer_transcript")),
    ],
)
async def infer_transcript(
    req: TranscriptInferRequest,
    client_ip: ClientIPDep,
    orchestrator: TranscriptOrchestratorDep,
) -> TranscriptInferResponse:
    """Run transcript moderation for an audio chunk."""
    return await orchestrator.infer_transcript(req, client_ip)
