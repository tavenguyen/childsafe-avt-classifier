"""Orchestrator for /api/v1/infer/av and /api/v1/video/prepare."""

from __future__ import annotations

import time
from collections import OrderedDict
from typing import Any

from childsafe_api.core.config import Settings
from childsafe_api.core.errors import (
    AppError,
    DemoOnlyRestrictedError,
    InvalidVideoError,
    UnsupportedLivestreamError,
    YoutubeBotBlockedError,
)
from childsafe_api.core.security import (
    compute_ip_subnet_hash,
    compute_owner_fingerprint,
)
from childsafe_api.domain.models import (
    ActionType,
    DomainType,
    HysteresisState,
    LabelName,
    PriorityType,
    SourceMode,
    VerdictType,
)
from childsafe_api.domain.policy import (
    CalibrationConfig,
    apply_temperature_scaling,
    evaluate_tiered_policy,
)
from childsafe_api.domain.protocols import (
    AVInferenceEngine,
    DemoCache,
    MediaDecoder,
    MediaFetcher,
    StateStore,
)
from childsafe_api.domain.quantization import (
    build_av_cache_key,
    quantize_window_idx,
    window_bounds,
)
from childsafe_api.schemas.av import AVInferRequest, AVInferResponse, LabelScores
from childsafe_api.schemas.prepare import VideoPrepareRequest, VideoPrepareResponse
from childsafe_api.services.single_flight import SingleFlight

_MAX_DURATION_CEIL_SEC = 86400.0
_DURATION_SLACK_SEC = 5.0
_MAX_KNOWN_DURATIONS = 10_000
_AV_VERSION = "av_v3"
_DEFAULT_MODEL_VERSION = "causal_fusion_v3"


def _default_hits() -> dict[str, int]:
    return {
        LabelName.VIOLENCE.value: 0,
        LabelName.DISTURBING.value: 0,
        LabelName.NSFW.value: 0,
    }


def _to_label_scores(probs: dict[str, float] | None) -> LabelScores | None:
    if probs is None:
        return None
    return LabelScores(
        violence=float(probs.get(LabelName.VIOLENCE.value, 0.0)),
        disturbing=float(probs.get(LabelName.DISTURBING.value, 0.0)),
        nsfw=float(probs.get(LabelName.NSFW.value, 0.0)),
    )


class AVOrchestrator:
    """Coordinates AV caching, single-flight coalescing, hysteresis, and quorum voting."""

    def __init__(
        self,
        *,
        state_store: StateStore,
        av_engine: AVInferenceEngine,
        demo_cache: DemoCache,
        calibration: CalibrationConfig,
        settings: Settings,
        single_flight: SingleFlight | None = None,
        media_fetcher: MediaFetcher | None = None,
        media_decoder: MediaDecoder | None = None,
    ) -> None:
        self._state_store = state_store
        self._av_engine = av_engine
        self._demo_cache = demo_cache
        self._calibration = calibration
        self._settings = settings
        self._single_flight = single_flight if single_flight is not None else SingleFlight()
        self._media_fetcher = media_fetcher
        self._media_decoder = media_decoder
        self._known_durations: OrderedDict[str, float] = OrderedDict()

    def register_duration(self, source: str, video_id: str, duration_sec: float) -> None:
        """Record a video's known duration in a bounded LRU map for bounds validation."""
        if duration_sec >= 0.0:
            key = f"{source}:{video_id}"
            self._known_durations.pop(key, None)
            while len(self._known_durations) >= _MAX_KNOWN_DURATIONS:
                self._known_durations.popitem(last=False)
            self._known_durations[key] = float(duration_sec)

    async def prepare_video(
        self,
        req: VideoPrepareRequest,
        client_ip: str,
    ) -> VideoPrepareResponse:
        """Handle early video prefetch trigger on navigation commit."""
        _ = client_ip
        if self._settings.demo_only_mode and not self._demo_cache.has_video(req.video_id):
            raise DemoOnlyRestrictedError()

        neg_reason = await self._state_store.get_negative_cache(req.source, req.video_id)
        if neg_reason == "youtube_bot_blocked":
            raise YoutubeBotBlockedError()
        if neg_reason == "unsupported_livestream":
            raise UnsupportedLivestreamError()

        verdict = await self._state_store.get_video_verdict(_AV_VERSION, req.video_id)
        if verdict is not None and verdict.get("verdict") == VerdictType.HARD_BLOCK.value:
            return VideoPrepareResponse(
                status="blocked",
                verdict=VerdictType.HARD_BLOCK,
                reason=str(verdict.get("reason") or "global_verdict_hard_block"),
                estimated_ready_ms=0,
            )

        if self._demo_cache.has_video(req.video_id):
            return VideoPrepareResponse(
                status="ready",
                verdict=VerdictType.UNKNOWN,
                reason=None,
                estimated_ready_ms=0,
            )

        if self._media_fetcher is None:
            return VideoPrepareResponse(
                status="warming",
                verdict=VerdictType.UNKNOWN,
                reason=None,
                estimated_ready_ms=0,
            )

        try:
            info = await self._media_fetcher.prepare(
                str(req.session_id),
                req.source,
                req.video_id,
                start_sec=req.start_sec,
                audio_lang=req.audio_lang,
            )
        except UnsupportedLivestreamError:
            await self._state_store.set_negative_cache(
                req.source,
                req.video_id,
                "unsupported_livestream",
                self._settings.negative_cache_ttl_sec,
            )
            raise

        if info.duration_sec is not None:
            self.register_duration(req.source, req.video_id, info.duration_sec)

        if info.is_live:
            await self._state_store.set_negative_cache(
                req.source,
                req.video_id,
                "unsupported_livestream",
                self._settings.negative_cache_ttl_sec,
            )
            raise UnsupportedLivestreamError()

        if info.age_restricted:
            return VideoPrepareResponse(
                status="blocked",
                verdict=VerdictType.HARD_BLOCK,
                reason="platform_age_restricted",
                estimated_ready_ms=0,
            )

        return VideoPrepareResponse(
            status="warming",
            verdict=VerdictType.UNKNOWN,
            reason=None,
            estimated_ready_ms=info.estimated_ready_ms,
        )

    async def infer_av(
        self,
        req: AVInferRequest,
        client_ip: str,
        *,
        predecoded_av: tuple[bytes, bytes, bool] | None = None,
    ) -> AVInferResponse:
        """Run causal Audio-Visual moderation for a single quantized window."""
        t0 = time.perf_counter()

        if not self._av_engine.is_ready:
            raise AppError(
                "Audio-visual inference engine is still warming up",
                error_code="SERVICE_WARMING_UP",
                status_code=503,
            )

        if (
            predecoded_av is None
            and self._settings.demo_only_mode
            and not self._demo_cache.has_video(req.video_id)
        ):
            raise DemoOnlyRestrictedError()

        duration_key = f"{req.source}:{req.video_id}"
        known_duration = self._known_durations.get(duration_key)
        if known_duration is not None:
            self._known_durations.move_to_end(duration_key)
            max_allowed = min(known_duration + _DURATION_SLACK_SEC, _MAX_DURATION_CEIL_SEC)
            if req.timestamp_sec > max_allowed:
                raise InvalidVideoError(
                    f"timestamp_sec {req.timestamp_sec} exceeds known video bounds ({max_allowed:.1f}s)"
                )

        window_idx = quantize_window_idx(req.timestamp_sec, req.window_sec)
        w_start, w_end = window_bounds(window_idx, req.window_sec)
        cache_key = build_av_cache_key(
            req.source,
            req.video_id,
            window_idx,
            version=_AV_VERSION,
            window_sec=int(req.window_sec),
        )

        salt = self._settings.server_salt.get_secret_value()
        owner_fp = compute_owner_fingerprint(client_ip, salt)
        subnet_hash = compute_ip_subnet_hash(client_ip, salt)
        session_id = str(req.session_id)

        verdict = await self._state_store.get_video_verdict(_AV_VERSION, req.video_id)
        if verdict is not None and verdict.get("verdict") == VerdictType.HARD_BLOCK.value:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            source_mode = (
                SourceMode.DEMO_CACHE if self._demo_cache.has_video(req.video_id) else SourceMode.LIVE
            )
            return AVInferResponse(
                source=req.source,
                video_id=req.video_id,
                window_idx=window_idx,
                window_start_sec=w_start,
                window_end_sec=w_end,
                action=ActionType.HARD_BLOCK,
                reason=str(verdict.get("reason") or "global_verdict_hard_block"),
                triggered_label=(
                    str(verdict["triggered_label"]) if verdict.get("triggered_label") else None
                ),
                domain=DomainType.LIVE_ACTION,
                probs=None,
                cache_hit=True,
                source_mode=source_mode,
                context_len=0,
                model_version=_DEFAULT_MODEL_VERSION,
                latency_ms=round(elapsed_ms, 3),
            )

        is_client_upload = predecoded_av is not None
        flight_key = f"{cache_key}:u:{owner_fp}" if is_client_upload else cache_key

        if not is_client_upload:
            cached = await self._state_store.get_av_cache(cache_key)
            if cached is not None:
                return self._response_from_cache(
                    req=req,
                    window_idx=window_idx,
                    w_start=w_start,
                    w_end=w_end,
                    payload=cached,
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                )

        async def _leader() -> dict[str, Any]:
            if not is_client_upload:
                recheck = await self._state_store.get_av_cache(cache_key)
                if recheck is not None:
                    return {**recheck, "_cache_hit": True}

            if not is_client_upload and self._demo_cache.has_video(req.video_id):
                demo_payload = self._demo_cache.get_av_window(req.video_id, window_idx)
                if demo_payload is not None:
                    normalized = self._normalize_demo_payload(demo_payload)
                    if not req.is_ad and int(normalized.get("context_len", 1)) >= 1:
                        await self._state_store.set_av_cache(
                            cache_key,
                            normalized,
                            self._settings.av_cache_ttl_sec,
                        )
                    return {**normalized, "_cache_hit": False}

            if req.is_seek:
                await self._state_store.reset_session(session_id, req.video_id, owner_fp)

            history = await self._state_store.get_history(session_id, req.video_id, limit=7)
            hyst = await self._state_store.get_hysteresis(session_id, req.video_id)
            prev_hits = dict(hyst.hits) if hyst is not None else _default_hits()

            item: dict[str, Any] = {
                "session_id": session_id,
                "source": req.source,
                "video_id": req.video_id,
                "window_idx": window_idx,
                "window_start_sec": w_start,
                "window_end_sec": w_end,
                "window_sec": req.window_sec,
                "priority": req.priority,
                "is_seek": req.is_seek,
                "is_ad": req.is_ad,
                "playback_rate": req.playback_rate,
                "audio_lang": req.audio_lang,
                "history": history,
            }
            if predecoded_av is not None:
                rgb_bytes, pcm_bytes, audio_valid = predecoded_av
                item["rgb_bytes"] = rgb_bytes
                item["pcm_bytes"] = pcm_bytes
                item["audio_valid"] = audio_valid
            elif self._media_decoder is not None:
                rgb_bytes, pcm_bytes, audio_valid = await self._media_decoder.decode_av_window(
                    session_id,
                    req.source,
                    req.video_id,
                    w_start,
                    req.window_sec,
                )
                item["rgb_bytes"] = rgb_bytes
                item["pcm_bytes"] = pcm_bytes
                item["audio_valid"] = audio_valid

            outputs = await self._av_engine.infer_batch([item])
            output = outputs[0]

            probs: dict[str, float] | None
            if output.probs is not None:
                probs = output.probs
            elif output.logits is not None:
                probs = apply_temperature_scaling(output.logits, self._calibration)
            else:
                probs = None

            if output.action == ActionType.HARD_BLOCK:
                action = ActionType.HARD_BLOCK
                triggered_label = output.triggered_label
                reason = output.reason
                new_hits = prev_hits
            elif probs is not None:
                action, triggered_label, new_hits = evaluate_tiered_policy(
                    probs,
                    output.domain,
                    self._calibration,
                    prev_hits,
                    is_safe_start=(req.priority == PriorityType.SAFE_START),
                )
                reason = output.reason or (
                    f"policy_{triggered_label}" if triggered_label is not None else None
                )
            else:
                action = ActionType.ALLOW
                triggered_label = None
                reason = output.reason
                new_hits = prev_hits

            if output.feature_entry is not None and not req.is_ad:
                updated_hyst = HysteresisState(
                    owner_fingerprint=owner_fp,
                    last_window_idx=window_idx,
                    domain_ema=hyst.domain_ema if hyst is not None else 0.5,
                    hits=new_hits,
                )
                await self._state_store.update_session_state(
                    session_id=session_id,
                    video_id=req.video_id,
                    owner_fingerprint=owner_fp,
                    entry=output.feature_entry,
                    hysteresis=updated_hyst,
                )

            payload: dict[str, Any] = {
                "action": action.value,
                "reason": reason,
                "triggered_label": triggered_label,
                "domain": output.domain.value,
                "probs": probs,
                "source_mode": output.source_mode.value,
                "context_len": output.context_len,
                "model_version": output.model_version,
            }

            if not is_client_upload and output.context_len >= 1 and not req.is_ad:
                await self._state_store.set_av_cache(
                    cache_key,
                    payload,
                    self._settings.av_cache_ttl_sec,
                )

            # Quorum voting uses subnet hash only (never session_id) to resist Sybil attacks.
            if action == ActionType.HARD_BLOCK and reason != "platform_age_restricted":
                await self._state_store.record_quorum_vote(
                    _AV_VERSION,
                    req.video_id,
                    subnet_hash,
                    triggered_label or "unknown",
                    self._settings.quorum_min_voters,
                )

            return {**payload, "_cache_hit": False}

        result = await self._single_flight.run(flight_key, _leader)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        cache_hit = bool(result.get("_cache_hit", False))
        return AVInferResponse(
            source=req.source,
            video_id=req.video_id,
            window_idx=window_idx,
            window_start_sec=w_start,
            window_end_sec=w_end,
            action=ActionType(result["action"]),
            reason=result.get("reason"),
            triggered_label=result.get("triggered_label"),
            domain=DomainType(result.get("domain", DomainType.LIVE_ACTION.value)),
            probs=_to_label_scores(result.get("probs")),
            cache_hit=cache_hit,
            source_mode=SourceMode(result.get("source_mode", SourceMode.LIVE.value)),
            context_len=int(result.get("context_len", 0)),
            model_version=str(result.get("model_version", _DEFAULT_MODEL_VERSION)),
            latency_ms=round(elapsed_ms, 3),
        )

    @staticmethod
    def _normalize_demo_payload(demo_payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "action": str(demo_payload.get("action", ActionType.ALLOW.value)),
            "reason": demo_payload.get("reason"),
            "triggered_label": demo_payload.get("triggered_label"),
            "domain": str(demo_payload.get("domain", DomainType.LIVE_ACTION.value)),
            "probs": demo_payload.get("probs"),
            "source_mode": SourceMode.DEMO_CACHE.value,
            "context_len": int(demo_payload.get("context_len", 1)),
            "model_version": str(demo_payload.get("model_version", _DEFAULT_MODEL_VERSION)),
        }

    @staticmethod
    def _response_from_cache(
        *,
        req: AVInferRequest,
        window_idx: int,
        w_start: float,
        w_end: float,
        payload: dict[str, Any],
        latency_ms: float,
    ) -> AVInferResponse:
        return AVInferResponse(
            source=req.source,
            video_id=req.video_id,
            window_idx=window_idx,
            window_start_sec=w_start,
            window_end_sec=w_end,
            action=ActionType(payload["action"]),
            reason=payload.get("reason"),
            triggered_label=payload.get("triggered_label"),
            domain=DomainType(payload.get("domain", DomainType.LIVE_ACTION.value)),
            probs=_to_label_scores(payload.get("probs")),
            cache_hit=True,
            source_mode=SourceMode(payload.get("source_mode", SourceMode.LIVE.value)),
            context_len=int(payload.get("context_len", 0)),
            model_version=str(payload.get("model_version", _DEFAULT_MODEL_VERSION)),
            latency_ms=round(latency_ms, 3),
        )
