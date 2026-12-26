"""SEC-2 tests: session ownership, bounded LRU caps, quorum anti-Sybil, timestamp & path guards."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from childsafe_api.adapters.memory_store import MemoryStateStore
from childsafe_api.adapters.mock_engines import MockAVEngine
from childsafe_api.core.config import Settings
from childsafe_api.core.errors import InvalidVideoError, UnsafeUrlError
from childsafe_api.core.net_guard import safe_resolve_under_dir
from childsafe_api.domain.models import FEATURE_VECTOR_BYTES, FeatureEntry, HysteresisState
from childsafe_api.domain.policy import CalibrationConfig
from childsafe_api.main import create_app
from childsafe_api.schemas.av import AVInferRequest
from childsafe_api.services.av_orchestrator import AVOrchestrator

_ZERO_FP16 = b"\x00" * FEATURE_VECTOR_BYTES


def _make_settings(tmp_path: Path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "env": "test",
        "mock_mode": True,
        "demo_cache_dir": tmp_path / "demo-cache",
        "blocklist_longtail_path": tmp_path / "blocklist.txt",
        "calibration_path": tmp_path / "missing-calibration.json",
        "server_salt": SecretStr("sec2-test-salt-0123456789abcdef"),
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


async def test_session_reset_rejects_different_owner_ip(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    sid = str(uuid4())
    t_owner = httpx.ASGITransport(app=app, client=("198.51.100.1", 5000))
    t_other = httpx.ASGITransport(app=app, client=("198.51.100.2", 5000))

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=t_owner, base_url="http://test") as owner_client:
            r_av = await owner_client.post(
                "/api/v1/infer/av",
                json={
                    "session_id": sid,
                    "source": "youtube",
                    "video_id": "mockSafe001",
                    "timestamp_sec": 0.5,
                },
            )
            assert r_av.status_code == 200

        async with httpx.AsyncClient(transport=t_other, base_url="http://test") as other_client:
            r_reset = await other_client.post(
                "/api/v1/session/reset",
                json={"session_id": sid, "source": "youtube", "video_id": "mockSafe001"},
            )
            assert r_reset.status_code == 403
            assert r_reset.json()["error_code"] == "SESSION_OWNERSHIP_MISMATCH"


async def test_max_active_sessions_per_ip_evicts_oldest() -> None:
    store = MemoryStateStore(max_sessions=50, max_active_sessions_per_ip=5)
    entry = FeatureEntry(vector_fp16=_ZERO_FP16, audio_valid=True, window_idx=0)
    hyst = HysteresisState(owner_fingerprint="fp-ip-1")

    for idx in range(6):
        await store.update_session_state(
            session_id=f"sess-{idx}",
            video_id="mockSafe001",
            owner_fingerprint="fp-ip-1",
            entry=entry,
            hysteresis=hyst,
        )

    assert await store.get_history("sess-0", "mockSafe001", limit=5) == []
    assert len(await store.get_history("sess-5", "mockSafe001", limit=5)) == 1


async def test_bounded_lru_caps_enforce_ceilings_under_flooding() -> None:
    store = MemoryStateStore(max_sessions=4, max_active_sessions_per_ip=10, max_av_cache=3)
    entry = FeatureEntry(vector_fp16=_ZERO_FP16, audio_valid=True, window_idx=0)
    hyst = HysteresisState(owner_fingerprint="fp-flood")

    for idx in range(10):
        await store.set_av_cache(f"av:{idx}", {"action": "ALLOW"}, ttl_sec=60)
        await store.update_session_state(
            session_id=f"s-{idx}",
            video_id="mockSafe001",
            owner_fingerprint=f"fp-{idx}",
            entry=entry,
            hysteresis=hyst,
        )

    assert len(store._av_cache) == 3
    assert len(store._sessions) == 4
    assert await store.get_av_cache("av:0") is None
    assert await store.get_av_cache("av:9") == {"action": "ALLOW"}


async def test_quorum_spoofing_resistance_same_ip_vs_distinct_subnets(tmp_path: Path) -> None:
    store = MemoryStateStore()
    settings = _make_settings(tmp_path, quorum_min_voters=3)
    calibration = CalibrationConfig(
        temperature={"violence": 1.0, "disturbing": 1.0, "nsfw": 1.0},
        tau={"violence": 0.5, "disturbing": 0.5, "nsfw": 0.5},
        tau_med={"violence": 0.5, "disturbing": 0.5, "nsfw": 0.5},
        tau_high={"violence": 0.8, "disturbing": 0.8, "nsfw": 0.8},
        domain_calibration=False,
    )
    from childsafe_api.adapters.demo_cache import LocalDemoCache

    orch = AVOrchestrator(
        state_store=store,
        av_engine=MockAVEngine(),
        demo_cache=LocalDemoCache(tmp_path / "demo-cache"),
        calibration=calibration,
        settings=settings,
    )

    # 10 distinct session_ids from the exact same IP -> only 1 subnet voter.
    for idx in range(10):
        req = AVInferRequest(
            session_id=uuid4(),
            source="youtube",
            video_id="mockViol001",
            timestamp_sec=float(idx * 2),
        )
        await orch.infer_av(req, client_ip="198.51.100.42")

    assert await store.get_video_verdict("av_v3", "mockViol001") is None

    # 2 more distinct /24 subnets on distinct windows -> total 3 voters -> global HARD_BLOCK verdict.
    for offset, ip in enumerate(("203.0.113.10", "192.0.2.25")):
        req = AVInferRequest(
            session_id=uuid4(),
            source="youtube",
            video_id="mockViol001",
            timestamp_sec=float(40 + offset * 2),
        )
        await orch.infer_av(req, client_ip=ip)

    verdict = await store.get_video_verdict("av_v3", "mockViol001")
    assert verdict is not None
    assert verdict["verdict"] == "HARD_BLOCK"
    assert verdict["voter_count"] == 3


async def test_timestamp_bounds_reject_past_duration_and_43200_cap(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    sid = str(uuid4())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        # Register known duration = 60.0s -> max allowed = min(65.0, 86400.0) = 65.0
        app.state.av_orchestrator.register_duration("youtube", "mockSafe001", 60.0)

        r_over_dur = await client.post(
            "/api/v1/infer/av",
            json={
                "session_id": sid,
                "source": "youtube",
                "video_id": "mockSafe001",
                "timestamp_sec": 66.0,
            },
        )
        assert r_over_dur.status_code == 400
        assert r_over_dur.json()["error_code"] == "INVALID_VIDEO"

        r_over_max = await client.post(
            "/api/v1/infer/av",
            json={
                "session_id": sid,
                "source": "youtube",
                "video_id": "mockSafe001",
                "timestamp_sec": 86401.0,
            },
        )
        assert r_over_max.status_code == 422
        assert r_over_max.json()["error_code"] == "VALIDATION_ERROR"

    # Direct orchestrator check for the error type as well.
    with pytest.raises(InvalidVideoError):
        await app.state.av_orchestrator.infer_av(
            AVInferRequest(
                session_id=uuid4(),
                source="youtube",
                video_id="mockSafe001",
                timestamp_sec=70.0,
            ),
            client_ip="127.0.0.1",
        )


def test_safe_resolve_under_dir_rejects_traversal(tmp_path: Path) -> None:
    base = tmp_path / "demo"
    base.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("sensitive", encoding="utf-8")

    with pytest.raises(UnsafeUrlError):
        safe_resolve_under_dir(base, base / ".." / "secret.txt")
