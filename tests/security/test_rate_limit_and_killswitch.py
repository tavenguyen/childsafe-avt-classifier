"""SEC-1 tests: tiered rate limiting, demo kill-switch, X-Demo-Code, and GSB daily cap."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
from pydantic import SecretStr

from childsafe_api.adapters.memory_store import MemoryStateStore
from childsafe_api.adapters.url_checker import HybridUrlChecker
from childsafe_api.core.config import Settings
from childsafe_api.main import create_app


def _make_settings(tmp_path: Path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "env": "test",
        "mock_mode": True,
        "demo_cache_dir": tmp_path / "demo-cache",
        "blocklist_longtail_path": tmp_path / "blocklist.txt",
        "calibration_path": tmp_path / "missing-calibration.json",
        "server_salt": SecretStr("sec1-test-salt-0123456789abcdef"),
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


async def test_tiered_rate_limit_prepare_returns_429_with_retry_after(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    transport = httpx.ASGITransport(app=app, client=("203.0.113.5", 4000))
    sid = str(uuid4())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        r1 = await client.post(
            "/api/v1/video/prepare",
            json={"session_id": sid, "source": "youtube", "video_id": "mockSafe001"},
        )
        r2 = await client.post(
            "/api/v1/video/prepare",
            json={"session_id": sid, "source": "youtube", "video_id": "mockSafe001"},
        )
        r3 = await client.post(
            "/api/v1/video/prepare",
            json={"session_id": sid, "source": "youtube", "video_id": "mockSafe001"},
        )
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r3.status_code == 429
    assert r3.json()["error_code"] == "RATE_LIMIT_EXCEEDED"
    assert int(r3.headers["Retry-After"]) >= 1


async def test_demo_only_mode_blocks_uncached_and_allows_demo_cached(tmp_path: Path) -> None:
    demo_dir = tmp_path / "demo-cache"
    cached_vid = "demoCache01"
    vid_dir = demo_dir / cached_vid
    vid_dir.mkdir(parents=True)
    (vid_dir / "av_0.json").write_text(
        json.dumps(
            {
                "action": "ALLOW",
                "reason": None,
                "triggered_label": None,
                "domain": "animation",
                "probs": {"violence": 0.01, "disturbing": 0.02, "nsfw": 0.01},
                "context_len": 1,
            }
        ),
        encoding="utf-8",
    )

    app = create_app(_make_settings(tmp_path, demo_cache_dir=demo_dir, demo_only_mode=True))
    sid = str(uuid4())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        r_blocked = await client.post(
            "/api/v1/infer/av",
            json={
                "session_id": sid,
                "source": "youtube",
                "video_id": "mockSafe001",
                "timestamp_sec": 0.5,
            },
        )
        assert r_blocked.status_code == 403
        assert r_blocked.json()["error_code"] == "DEMO_ONLY_RESTRICTED"

        r_allowed = await client.post(
            "/api/v1/infer/av",
            json={
                "session_id": sid,
                "source": "youtube",
                "video_id": cached_vid,
                "timestamp_sec": 0.5,
            },
        )
        assert r_allowed.status_code == 200
        assert r_allowed.json()["source_mode"] == "demo_cache"


async def test_demo_access_code_enforced_with_constant_time_check(tmp_path: Path) -> None:
    access_value = "gate-code-987654"
    app = create_app(_make_settings(tmp_path, demo_access_code=SecretStr(access_value)))
    sid = str(uuid4())
    payload = {
        "session_id": sid,
        "source": "youtube",
        "video_id": "mockSafe001",
        "timestamp_sec": 0.5,
    }
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        r_missing = await client.post("/api/v1/infer/av", json=payload)
        assert r_missing.status_code == 403
        assert r_missing.json()["error_code"] == "INVALID_DEMO_CODE"

        r_wrong = await client.post(
            "/api/v1/infer/av",
            json=payload,
            headers={"X-Demo-Code": "wrong-code"},
        )
        assert r_wrong.status_code == 403
        assert r_wrong.json()["error_code"] == "INVALID_DEMO_CODE"

        r_ok = await client.post(
            "/api/v1/infer/av",
            json=payload,
            headers={"X-Demo-Code": access_value},
        )
        assert r_ok.status_code == 200


async def test_hybrid_url_checker_respects_max_daily_gsb_calls(tmp_path: Path) -> None:
    blocklist = tmp_path / "blocklist.txt"
    blocklist.write_text("known-bad.example\n", encoding="utf-8")
    store = MemoryStateStore()
    checker = HybridUrlChecker(
        state_store=store,
        blocklist_path=blocklist,
        safe_browsing_api_key="dummy-gsb-key-for-unit-test",
        max_daily_gsb_calls=1,
    )

    mock_query = AsyncMock(return_value=(False, None))
    with patch.object(checker, "_query_gsb", mock_query):
        r1 = await checker.check("first-site.example")
        r2 = await checker.check("second-site.example")
        r3 = await checker.check("known-bad.example")

    assert mock_query.await_count == 1
    assert r1.source == "gsb"
    assert r1.blocked is False
    assert r2.source == "local_allow"
    assert r2.blocked is False
    assert r3.source == "blocklist"
    assert r3.blocked is True
