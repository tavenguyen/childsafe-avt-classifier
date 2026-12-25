"""Session reset and video verdict status endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from childsafe_api.api.v1.deps import (
    ClientIPDep,
    SettingsDep,
    StateStoreDep,
    rate_limit_dependency,
    verify_demo_access,
)
from childsafe_api.core.errors import InvalidVideoError
from childsafe_api.core.security import VIDEO_ID_RE, compute_owner_fingerprint
from childsafe_api.domain.models import VerdictType
from childsafe_api.schemas.session import (
    SessionResetRequest,
    SessionResetResponse,
    VideoStatusResponse,
)

_AV_VERSION = "av_v3"
_DEFAULT_MODEL_VERSION = "causal_fusion_v3"

router = APIRouter(prefix="/api/v1", tags=["session"])


@router.post(
    "/session/reset",
    response_model=SessionResetResponse,
    dependencies=[
        Depends(verify_demo_access),
        Depends(rate_limit_dependency("session_reset")),
    ],
)
async def reset_session(
    req: SessionResetRequest,
    client_ip: ClientIPDep,
    settings: SettingsDep,
    state_store: StateStoreDep,
) -> SessionResetResponse:
    """Reset per-session temporal state and hysteresis counters."""
    salt = settings.server_salt.get_secret_value()
    owner_fp = compute_owner_fingerprint(client_ip, salt)
    await state_store.reset_session(str(req.session_id), req.video_id, owner_fp)
    return SessionResetResponse(status="reset_ok")


@router.get(
    "/video/{video_id}/status",
    response_model=VideoStatusResponse,
    dependencies=[Depends(rate_limit_dependency("video_status"))],
)
async def get_video_status(
    video_id: str,
    state_store: StateStoreDep,
) -> VideoStatusResponse:
    """Return the cached global verdict for a validated YouTube video ID."""
    if not VIDEO_ID_RE.fullmatch(video_id):
        raise InvalidVideoError("video_id must match ^[A-Za-z0-9_-]{11}$")

    verdict_data = await state_store.get_video_verdict(_AV_VERSION, video_id)
    if verdict_data is None:
        return VideoStatusResponse(
            video_id=video_id,
            verdict=VerdictType.UNKNOWN,
            triggered_label=None,
            model_version=_DEFAULT_MODEL_VERSION,
        )

    raw_verdict = str(verdict_data.get("verdict", VerdictType.UNKNOWN.value))
    try:
        verdict = VerdictType(raw_verdict)
    except ValueError:
        verdict = VerdictType.UNKNOWN

    triggered_label = verdict_data.get("triggered_label")
    return VideoStatusResponse(
        video_id=video_id,
        verdict=verdict,
        triggered_label=str(triggered_label) if triggered_label is not None else None,
        model_version=_DEFAULT_MODEL_VERSION,
    )
