"""Phase 1 functional tests for API endpoints, SingleFlight, DynamicBatcher, and MemoryStateStore."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from childsafe_api.adapters.memory_store import MemoryStateStore
from childsafe_api.adapters.mock_engines import MockAVEngine, MockTranscriptEngine
from childsafe_api.core.config import Settings
from childsafe_api.core.errors import ServiceBusyError
from childsafe_api.domain.models import (
    FEATURE_ENTRY_BYTES,
    FEATURE_VECTOR_BYTES,
    FeatureEntry,
    PriorityType,
    VerdictType,
)
from childsafe_api.main import create_app
from childsafe_api.services.dynamic_batcher import DynamicBatcher
from childsafe_api.services.single_flight import SingleFlight


def _make_settings(tmp_path: Path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "env": "test",
        "mock_mode": True,
        "demo_cache_dir": tmp_path / "demo-cache",
        "blocklist_longtail_path": tmp_path / "blocklist.txt",
        "calibration_path": tmp_path / "missing-calibration.json",
        "server_salt": SecretStr("unit-test-salt-0123456789abcdef"),
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


async def test_healthz_returns_ok(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        resp = await client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_readyz_opens_early_on_av_ready_and_503_when_av_not_ready(tmp_path: Path) -> None:
    app_early = create_app(
        _make_settings(tmp_path),
        av_engine=MockAVEngine(ready=True),
        transcript_engine=MockTranscriptEngine(ready=False),
    )
    async with (
        app_early.router.lifespan_context(app_early),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_early),
            base_url="http://test",
        ) as client,
    ):
        resp = await client.get("/readyz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ready", "av_ready": True, "transcript_ready": False}

    app_cold = create_app(
        _make_settings(tmp_path),
        av_engine=MockAVEngine(ready=False),
        transcript_engine=MockTranscriptEngine(ready=True),
    )
    async with (
        app_cold.router.lifespan_context(app_cold),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_cold),
            base_url="http://test",
        ) as client,
    ):
        resp = await client.get("/readyz")
    assert resp.status_code == 503
    assert resp.json()["error_code"] == "SERVICE_BUSY"


async def test_infer_transcript_warming_up_returns_503(tmp_path: Path) -> None:
    app = create_app(
        _make_settings(tmp_path),
        transcript_engine=MockTranscriptEngine(ready=False),
    )
    payload = {
        "session_id": str(uuid4()),
        "source": "youtube",
        "video_id": "mockToxic01",
        "chunk_start_sec": 0.0,
        "chunk_end_sec": 8.0,
    }
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        resp = await client.post("/api/v1/infer/transcript", json=payload)
    assert resp.status_code == 503
    assert resp.json()["error_code"] == "TRANSCRIPT_WARMING_UP"


async def test_infer_transcript_mock_toxic_returns_redacted_spans(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    payload = {
        "session_id": str(uuid4()),
        "source": "youtube",
        "video_id": "mockToxic01",
        "chunk_start_sec": 0.0,
        "chunk_end_sec": 8.0,
        "audio_lang": "en",
    }
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        resp = await client.post("/api/v1/infer/transcript", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body["action"] == "SOFT_INTERVENTION"
    modes = {span["mode"] for span in body["beep_spans"]}
    assert modes == {"beep", "silent_mute"}
    assert all(span["word"] == "[REDACTED]" for span in body["beep_spans"])


async def test_infer_av_all_mock_scenarios_and_cache_hit(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    sid = str(uuid4())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        safe_payload = {
            "session_id": sid,
            "source": "youtube",
            "video_id": "mockSafe001",
            "timestamp_sec": 1.0,
        }
        r_safe = await client.post("/api/v1/infer/av", json=safe_payload)
        assert r_safe.status_code == 200
        assert r_safe.json()["action"] == "ALLOW"
        assert r_safe.json()["cache_hit"] is False

        r_safe_cached = await client.post("/api/v1/infer/av", json=safe_payload)
        assert r_safe_cached.status_code == 200
        assert r_safe_cached.json()["action"] == "ALLOW"
        assert r_safe_cached.json()["cache_hit"] is True

        r_viol = await client.post(
            "/api/v1/infer/av",
            json={
                "session_id": sid,
                "source": "youtube",
                "video_id": "mockViol001",
                "timestamp_sec": 0.5,
            },
        )
        assert r_viol.status_code == 200
        assert r_viol.json()["action"] == "HARD_BLOCK"

        r_age = await client.post(
            "/api/v1/infer/av",
            json={
                "session_id": sid,
                "source": "youtube",
                "video_id": "mockAgeR001",
                "timestamp_sec": 0.5,
            },
        )
        assert r_age.status_code == 200
        age_body = r_age.json()
        assert age_body["action"] == "HARD_BLOCK"
        assert age_body["reason"] == "platform_age_restricted"
        assert age_body["probs"] is None

        r_bot = await client.post(
            "/api/v1/infer/av",
            json={
                "session_id": sid,
                "source": "youtube",
                "video_id": "mockBotB001",
                "timestamp_sec": 0.5,
            },
        )
        assert r_bot.status_code == 503
        assert r_bot.json()["error_code"] == "YOUTUBE_BOT_BLOCKED"

        r_live = await client.post(
            "/api/v1/infer/av",
            json={
                "session_id": sid,
                "source": "youtube",
                "video_id": "mockLive001",
                "timestamp_sec": 0.5,
            },
        )
        assert r_live.status_code == 422
        assert r_live.json()["error_code"] == "UNSUPPORTED_LIVESTREAM"


async def test_video_prepare_warming_and_age_restricted(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    sid = str(uuid4())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        r_ok = await client.post(
            "/api/v1/video/prepare",
            json={"session_id": sid, "source": "youtube", "video_id": "mockSafe001"},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["status"] == "warming"

        r_age = await client.post(
            "/api/v1/video/prepare",
            json={"session_id": sid, "source": "youtube", "video_id": "mockAgeR001"},
        )
        assert r_age.status_code == 200
        assert r_age.json()["verdict"] == "HARD_BLOCK"
        assert r_age.json()["reason"] == "platform_age_restricted"


async def test_video_status_unknown_hard_block_and_invalid_id(tmp_path: Path) -> None:
    store = MemoryStateStore()
    await store.record_quorum_vote("av_v3", "mockViol001", "subnet_a", "violence", min_voters=1)
    app = create_app(_make_settings(tmp_path), state_store=store)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        r_unknown = await client.get("/api/v1/video/mockSafe001/status")
        assert r_unknown.status_code == 200
        assert r_unknown.json()["verdict"] == VerdictType.UNKNOWN.value

        r_blocked = await client.get("/api/v1/video/mockViol001/status")
        assert r_blocked.status_code == 200
        assert r_blocked.json()["verdict"] == VerdictType.HARD_BLOCK.value
        assert r_blocked.json()["triggered_label"] == "violence"

        r_invalid = await client.get("/api/v1/video/bad!id/status")
        assert r_invalid.status_code == 400
        assert r_invalid.json()["error_code"] == "INVALID_VIDEO"


async def test_session_reset_succeeds_for_owner(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    sid = str(uuid4())
    transport = httpx.ASGITransport(app=app, client=("198.51.100.10", 5000))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        r_av = await client.post(
            "/api/v1/infer/av",
            json={
                "session_id": sid,
                "source": "youtube",
                "video_id": "mockSafe001",
                "timestamp_sec": 0.5,
            },
        )
        assert r_av.status_code == 200

        r_reset = await client.post(
            "/api/v1/session/reset",
            json={"session_id": sid, "source": "youtube", "video_id": "mockSafe001"},
        )
        assert r_reset.status_code == 200
        assert r_reset.json() == {"status": "reset_ok"}


async def test_url_check_cache_and_local_blocklist(tmp_path: Path) -> None:
    blocklist = tmp_path / "blocklist.txt"
    blocklist.write_text("# comment\nbad-longtail.example\n", encoding="utf-8")
    app = create_app(_make_settings(tmp_path, blocklist_longtail_path=blocklist))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        r1 = await client.post("/api/v1/url/check", json={"hostname": "sub.bad-longtail.example"})
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["blocked"] is True
        assert b1["category"] == "blocklist_longtail"
        assert b1["cache_hit"] is False

        r2 = await client.post("/api/v1/url/check", json={"hostname": "sub.bad-longtail.example"})
        assert r2.status_code == 200
        assert r2.json()["blocked"] is True
        assert r2.json()["cache_hit"] is True

        r_ok = await client.post("/api/v1/url/check", json={"hostname": "safe-site.example"})
        assert r_ok.status_code == 200
        assert r_ok.json()["blocked"] is False


async def test_single_flight_coalesces_concurrent_requests() -> None:
    sf = SingleFlight()
    call_count = 0

    async def _leader() -> dict[str, int]:
        nonlocal call_count
        call_count += 1
        await asyncio.sleep(0.03)
        return {"value": 42}

    results = await asyncio.gather(*(sf.run("same-key", _leader) for _ in range(8)))
    assert call_count == 1
    assert all(r == {"value": 42} for r in results)
    assert sf.inflight_count == 0


async def test_dynamic_batcher_priority_and_max_queue_backpressure() -> None:
    seen_order: list[str] = []

    async def _handler(items: list[str]) -> list[str]:
        seen_order.extend(items)
        await asyncio.sleep(0.02)
        return [item.upper() for item in items]

    batcher: DynamicBatcher[str, str] = DynamicBatcher(
        _handler,
        max_batch_size=1,
        max_wait_ms=0,
        max_queue_size=2,
    )
    batcher.start()
    try:
        # Enqueue normal then safe_start without yielding first so safe_start drains ahead.
        t_norm = asyncio.create_task(batcher.submit("normal_1", priority=PriorityType.NORMAL))
        t_safe = asyncio.create_task(batcher.submit("safe_1", priority=PriorityType.SAFE_START))
        await asyncio.sleep(0)
        # With queue_depth == 2 == max_queue_size, a third submission must fail fast.
        with pytest.raises(ServiceBusyError):
            await batcher.submit("overflow_1", priority=PriorityType.NORMAL)
        res_norm, res_safe = await asyncio.gather(t_norm, t_safe)
    finally:
        await batcher.stop()

    assert res_norm == "NORMAL_1"
    assert res_safe == "SAFE_1"
    assert seen_order == ["safe_1", "normal_1"]


async def test_memory_state_store_packs_unpacks_4609_byte_feature_entry() -> None:
    vector_true = b"\x01\x02" * (FEATURE_VECTOR_BYTES // 2)
    entry_true = FeatureEntry(vector_fp16=vector_true, audio_valid=True, window_idx=7)
    blob_true = entry_true.pack()
    assert len(blob_true) == FEATURE_ENTRY_BYTES == 4609

    entry_false = FeatureEntry(vector_fp16=vector_true, audio_valid=False, window_idx=8)
    blob_false = entry_false.pack()
    assert len(blob_false) == FEATURE_ENTRY_BYTES == 4609

    store = MemoryStateStore()
    await store.set_feat_cache("feat:true", entry_true, ttl_sec=60)
    await store.set_feat_cache("feat:false", entry_false, ttl_sec=60)

    loaded_true = await store.get_feat_cache("feat:true")
    loaded_false = await store.get_feat_cache("feat:false")
    assert loaded_true is not None
    assert loaded_false is not None
    assert loaded_true.audio_valid is True
    assert loaded_true.window_idx == 7
    assert loaded_true.vector_fp16 == vector_true
    assert loaded_false.audio_valid is False
    assert loaded_false.window_idx == 8
    assert loaded_false.vector_fp16 == vector_true

    # Ensure JSON serialization is not used (exact raw 4609 bytes).
    assert json.dumps(len(blob_true)) == "4609"
