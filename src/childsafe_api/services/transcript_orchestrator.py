"""Orchestrator for /api/v1/infer/transcript."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from childsafe_api.core.config import Settings
from childsafe_api.core.errors import (
    AppError,
    DemoOnlyRestrictedError,
    TranscriptWarmingUpError,
)
from childsafe_api.core.security import compute_owner_fingerprint
from childsafe_api.domain.models import ActionType, BeepMode, BeepSpanDomain
from childsafe_api.domain.protocols import DemoCache, MediaDecoder, StateStore, TranscriptEngine
from childsafe_api.domain.quantization import build_tr_cache_key, quantize_chunk_idx
from childsafe_api.schemas.transcript import (
    BeepSpan,
    TranscriptInferRequest,
    TranscriptInferResponse,
)
from childsafe_api.services.single_flight import SingleFlight

_TR_VERSION = "tr_v7"
_TR_STRIDE_SEC = 6.0
_TR_CHUNK_SEC = 8


def _redact_span(span: BeepSpanDomain | dict[str, Any]) -> BeepSpan:
    """Convert a domain or cached span to schema with the spoken word redacted."""
    if isinstance(span, BeepSpanDomain):
        return BeepSpan(
            start_sec=span.start_sec,
            end_sec=span.end_sec,
            mode=span.mode,
            word="[REDACTED]",
        )
    return BeepSpan(
        start_sec=float(span["start_sec"]),
        end_sec=float(span["end_sec"]),
        mode=BeepMode(span["mode"]),
        word="[REDACTED]",
    )


class TranscriptOrchestrator:
    """Coordinates transcript warmup gating, caching, single-flight, and redaction."""

    def __init__(
        self,
        *,
        state_store: StateStore,
        transcript_engine: TranscriptEngine,
        demo_cache: DemoCache,
        settings: Settings,
        single_flight: SingleFlight | None = None,
        media_decoder: MediaDecoder | None = None,
        concurrency_limit: int = 1,
        gpu_lock: Any | None = None,
        gpu_infer_timeout_sec: float = 12.0,
        cpu_infer_timeout_sec: float = 20.0,
    ) -> None:
        self._state_store = state_store
        self._transcript_engine = transcript_engine
        self._demo_cache = demo_cache
        self._settings = settings
        self._single_flight = single_flight if single_flight is not None else SingleFlight()
        self._media_decoder = media_decoder
        self._semaphore = asyncio.Semaphore(max(1, concurrency_limit))
        self._gpu_lock = gpu_lock
        self._gpu_infer_timeout_sec = gpu_infer_timeout_sec
        self._cpu_infer_timeout_sec = cpu_infer_timeout_sec

    async def infer_transcript(
        self,
        req: TranscriptInferRequest,
        client_ip: str,
        *,
        predecoded_pcm: bytes | None = None,
        audio_lang_source: str | None = None,
    ) -> TranscriptInferResponse:
        """Run transcript moderation for a single audio chunk."""
        t0 = time.perf_counter()

        if not self._transcript_engine.is_ready:
            raise TranscriptWarmingUpError()

        is_client_upload = predecoded_pcm is not None
        if (
            not is_client_upload
            and self._settings.demo_only_mode
            and not self._demo_cache.has_video(req.video_id)
        ):
            raise DemoOnlyRestrictedError()

        salt = self._settings.server_salt.get_secret_value()
        owner_fp = compute_owner_fingerprint(client_ip, salt)

        chunk_idx = quantize_chunk_idx(req.chunk_start_sec, stride_sec=_TR_STRIDE_SEC)
        cache_key = build_tr_cache_key(
            req.source,
            req.video_id,
            chunk_idx,
            version=_TR_VERSION,
            chunk_sec=_TR_CHUNK_SEC,
        )
        flight_key = f"{cache_key}:u:{owner_fp}" if is_client_upload else cache_key

        if not is_client_upload:
            cached = await self._state_store.get_tr_cache(cache_key)
            if cached is not None:
                return self._response_from_payload(
                    req=req,
                    payload=cached,
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                )

        async def _leader() -> dict[str, Any]:
            if not is_client_upload:
                recheck = await self._state_store.get_tr_cache(cache_key)
                if recheck is not None:
                    return recheck

            if not is_client_upload and self._demo_cache.has_video(req.video_id):
                demo_chunk = self._demo_cache.get_transcript_chunk(req.video_id, chunk_idx)
                if demo_chunk is not None:
                    normalized = {
                        "language": str(demo_chunk.get("language", req.audio_lang or "en")),
                        "action": str(demo_chunk.get("action", ActionType.ALLOW.value)),
                        "toxic_prob": float(demo_chunk.get("toxic_prob", 0.0)),
                        "beep_spans": [
                            _redact_span(sp).model_dump(mode="json")
                            for sp in demo_chunk.get("beep_spans", [])
                        ],
                    }
                    if not req.is_ad:
                        await self._state_store.set_tr_cache(
                            cache_key,
                            normalized,
                            self._settings.tr_cache_ttl_sec,
                        )
                    return normalized

            pcm_bytes = b""
            if predecoded_pcm is not None:
                pcm_bytes = predecoded_pcm
            elif self._media_decoder is not None:
                pcm_bytes = await self._media_decoder.decode_audio_chunk(
                    str(req.session_id),
                    req.source,
                    req.video_id,
                    req.chunk_start_sec,
                    req.chunk_end_sec,
                )

            engine_video_id = f"{owner_fp}:{req.video_id}" if is_client_upload else req.video_id
            async with self._semaphore:
                use_gpu_lock = False
                if self._gpu_lock is not None:
                    uses_gpu_fn = getattr(self._transcript_engine, "uses_gpu_for_lang", None)
                    if callable(uses_gpu_fn):
                        try:
                            use_gpu_lock = bool(
                                uses_gpu_fn(
                                    req.audio_lang,
                                    video_id=engine_video_id,
                                    audio_lang_source=audio_lang_source,
                                )
                            )
                        except TypeError:
                            use_gpu_lock = bool(uses_gpu_fn(req.audio_lang))
                    else:
                        use_gpu_lock = (
                            getattr(self._transcript_engine, "whisper_device", "cpu") == "cuda"
                        )
                if use_gpu_lock:
                    try:
                        async with self._gpu_lock.acquire(priority=1, timeout=15.0):
                            try:
                                output = await asyncio.wait_for(
                                    self._transcript_engine.infer_chunk(
                                        pcm_bytes,
                                        req.chunk_start_sec,
                                        req.chunk_end_sec,
                                        audio_lang=req.audio_lang,
                                        audio_lang_source=audio_lang_source,
                                        video_id=engine_video_id,
                                    ),
                                    timeout=self._gpu_infer_timeout_sec,
                                )
                            except TimeoutError as exc:
                                raise AppError(
                                    "Transcript inference timed out; retry shortly",
                                    error_code="TRANSCRIPT_BUSY",
                                    status_code=503,
                                ) from exc
                    except TimeoutError as exc:
                        raise AppError(
                            "Transcript GPU queue is busy; retry shortly",
                            error_code="TRANSCRIPT_BUSY",
                            status_code=503,
                        ) from exc
                else:
                    try:
                        output = await asyncio.wait_for(
                            self._transcript_engine.infer_chunk(
                                pcm_bytes,
                                req.chunk_start_sec,
                                req.chunk_end_sec,
                                audio_lang=req.audio_lang,
                                audio_lang_source=audio_lang_source,
                                video_id=engine_video_id,
                            ),
                            timeout=self._cpu_infer_timeout_sec,
                        )
                    except TimeoutError as exc:
                        raise AppError(
                            "Transcript inference timed out; retry shortly",
                            error_code="TRANSCRIPT_BUSY",
                            status_code=503,
                        ) from exc

            payload: dict[str, Any] = {
                "language": output.language,
                "action": output.action.value,
                "toxic_prob": float(output.toxic_prob),
                "beep_spans": [_redact_span(sp).model_dump(mode="json") for sp in output.beep_spans],
            }
            if not is_client_upload and not req.is_ad:
                await self._state_store.set_tr_cache(
                    cache_key,
                    payload,
                    self._settings.tr_cache_ttl_sec,
                )
            return payload

        result = await self._single_flight.run(flight_key, _leader)
        return self._response_from_payload(
            req=req,
            payload=result,
            latency_ms=(time.perf_counter() - t0) * 1000.0,
        )

    @staticmethod
    def _response_from_payload(
        *,
        req: TranscriptInferRequest,
        payload: dict[str, Any],
        latency_ms: float,
    ) -> TranscriptInferResponse:
        spans = [_redact_span(sp) for sp in payload.get("beep_spans", [])]
        return TranscriptInferResponse(
            source=req.source,
            video_id=req.video_id,
            chunk_start_sec=req.chunk_start_sec,
            chunk_end_sec=req.chunk_end_sec,
            language=str(payload.get("language", req.audio_lang or "en")),
            action=ActionType(payload.get("action", ActionType.ALLOW.value)),
            toxic_prob=float(payload.get("toxic_prob", 0.0)),
            beep_spans=spans,
            latency_ms=round(latency_ms, 3),
        )
