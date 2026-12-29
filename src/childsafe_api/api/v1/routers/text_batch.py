"""Hybrid ViSoBERT + RoBERTa CPU ONNX batch text moderation endpoint."""

from __future__ import annotations

import logging
import time

from fastapi import APIRouter, Depends

from childsafe_api.api.v1.deps import (
    TranscriptEngineDep,
    rate_limit_dependency,
    verify_demo_access,
)
from childsafe_api.schemas.text_batch import TextBatchRequest, TextBatchResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["inference"])


@router.post(
    "/infer/text-batch",
    response_model=TextBatchResponse,
    dependencies=[
        Depends(verify_demo_access),
        Depends(rate_limit_dependency("infer_text_batch")),
    ],
)
async def infer_text_batch(
    req: TextBatchRequest,
    engine: TranscriptEngineDep,
) -> TextBatchResponse:
    """Score a bounded batch of scrubbed public comments on CPU ONNX (zero text logging)."""
    t0 = time.perf_counter()
    probs, langs = await engine.score_text_batch(req.texts, lang=req.lang)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    logger.info(
        "text_batch scored count=%d lang=%s latency_ms=%.1f",
        len(req.texts),
        req.lang,
        latency_ms,
    )
    return TextBatchResponse(
        probs=[round(max(0.0, min(1.0, float(p))), 6) for p in probs],
        langs=list(langs),
        latency_ms=latency_ms,
    )
