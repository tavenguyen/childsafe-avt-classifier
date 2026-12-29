"""Integration and unit tests for hybrid ViSoBERT + RoBERTa POST /api/v1/infer/text-batch."""

from __future__ import annotations

import base64
import io
import json
import struct
from typing import Any

import httpx
import pytest
from PIL import Image
from scripts.local_helper import create_helper_app

from childsafe_api.adapters.mock_engines import MockTranscriptEngine
from childsafe_api.adapters.transcript_engine import HybridTranscriptEngine
from childsafe_api.core.config import Settings
from childsafe_api.core.errors import AppError
from childsafe_api.core.rate_limit import DEFAULT_RATE_LIMITS
from childsafe_api.main import create_app
from childsafe_api.schemas.text_batch import (
    MAX_TEXT_BATCH_ITEMS,
    MAX_TEXT_BATCH_PAYLOAD_BYTES,
    MAX_TEXT_ITEM_CHARS,
)


def _make_jpeg_bytes(width: int = 64, height: int = 64) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(10, 20, 30)).save(buf, format="JPEG", quality=80)
    return buf.getvalue()


def _pack_visual_batch(blobs: list[bytes]) -> bytes:
    out = bytearray([len(blobs)])
    for blob in blobs:
        out.extend(struct.pack(">I", len(blob)))
        out.extend(blob)
    return bytes(out)


def _encode_meta(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _test_settings() -> Settings:
    return Settings(
        env="test",
        mock_mode=True,
        demo_access_code="",
        allowed_extension_id="",
    )


def test_text_batch_rate_limit_rule() -> None:
    rule = DEFAULT_RATE_LIMITS["infer_text_batch"]
    assert rule.rate_per_sec == pytest.approx(15 / 60.0)
    assert rule.burst == 5


@pytest.mark.asyncio
async def test_fastapi_text_batch_auto_routing_and_order() -> None:
    app = create_app(_test_settings(), transcript_engine=MockTranscriptEngine(ready=True))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/infer/text-batch",
                json={
                    "texts": [
                        "Hello friend, nice post!",
                        "What the fuck is this",
                        "Hôm nay trời đẹp quá",
                        "Mày là đồ ngu thật sự",
                    ],
                    "lang": "auto",
                },
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["skipped"] is False
            assert body["reason"] is None
            assert body["latency_ms"] >= 0.0
            assert body["langs"] == ["en", "en", "vi", "vi"]
            assert body["probs"] == [0.05, 0.95, 0.05, 0.95]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"texts": []},
        {"texts": ["   "]},
        {"texts": ["ok"] * (MAX_TEXT_BATCH_ITEMS + 1)},
        {"texts": ["a" * (MAX_TEXT_ITEM_CHARS + 1)]},
        {"texts": ["ok"], "lang": "fr"},
        {"texts": ["ok"], "extra_field": True},
    ],
)
async def test_fastapi_text_batch_validation_errors(payload: dict[str, Any]) -> None:
    app = create_app(_test_settings(), transcript_engine=MockTranscriptEngine(ready=True))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post("/api/v1/infer/text-batch", json=payload)
            assert resp.status_code == 422


@pytest.mark.asyncio
async def test_fastapi_text_batch_rate_limit_burst_5() -> None:
    app = create_app(_test_settings(), transcript_engine=MockTranscriptEngine(ready=True))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            statuses = []
            for _ in range(6):
                resp = await client.post(
                    "/api/v1/infer/text-batch",
                    json={"texts": ["clean comment"], "lang": "en"},
                )
                statuses.append(resp.status_code)
            assert statuses[:5] == [200] * 5
            assert statuses[5] == 429


@pytest.mark.asyncio
async def test_fastapi_text_batch_warming_up_returns_503() -> None:
    app = create_app(_test_settings(), transcript_engine=MockTranscriptEngine(ready=False))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/infer/text-batch",
                json={"texts": ["hello"], "lang": "auto"},
            )
            assert resp.status_code == 503
            assert resp.json()["error_code"] == "SERVICE_WARMING_UP"


@pytest.mark.asyncio
async def test_hybrid_engine_score_text_batch_unloaded_raises_503() -> None:
    engine = HybridTranscriptEngine(device="cpu")
    with pytest.raises(AppError) as exc_info:
        await engine.score_text_batch(["xin chào"])
    assert exc_info.value.status_code == 503
    assert exc_info.value.error_code == "SERVICE_WARMING_UP"


@pytest.mark.asyncio
async def test_hybrid_engine_score_text_batch_routing_and_fallback() -> None:
    engine = HybridTranscriptEngine(device="cpu")
    engine._onnx_session = object()  # type: ignore[assignment]
    engine._vi_onnx_session = object()  # type: ignore[assignment]

    vi_calls: list[list[str]] = []
    en_calls: list[list[str]] = []

    def _fake_vi(texts: list[str]) -> list[float]:
        vi_calls.append(list(texts))
        return [0.81 if "đồ" in t else 0.11 for t in texts]

    def _fake_en(texts: list[str]) -> list[float]:
        en_calls.append(list(texts))
        return [0.91 if "bad" in t else 0.04 for t in texts]

    engine._score_vi_sync = _fake_vi  # type: ignore[method-assign]
    engine._score_en_sync = _fake_en  # type: ignore[method-assign]

    probs, langs = await engine.score_text_batch(
        ["good day", "   ", "bài viết hay", "bad word", "đồ ngốc"],
        lang="auto",
    )
    assert langs == ["en", "en", "vi", "en", "vi"]
    assert probs == [0.04, 0.0, 0.11, 0.91, 0.81]
    assert vi_calls == [["bài viết hay", "đồ ngốc"]]
    assert en_calls == [["good day", "bad word"]]

    # Fallback: when VI session is absent, VI items route to EN scorer.
    engine._vi_onnx_session = None
    en_calls.clear()
    probs_fb, langs_fb = await engine.score_text_batch(["xin chào bạn"], lang="vi")
    assert langs_fb == ["vi"]
    assert probs_fb == [0.04]
    assert en_calls == [["xin chào bạn"]]


@pytest.mark.asyncio
async def test_local_helper_text_batch_guards_and_warm_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import scripts.local_helper as helper_mod

    fake_now = [2000.0]
    monkeypatch.setattr(helper_mod.time, "monotonic", lambda: fake_now[0])

    captured: list[httpx.Request] = []
    next_upstream_status = [200]
    next_retry_after: list[str | None] = [None]

    def _mock_modal(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.url.path == "/api/v1/infer/visual-frame":
            return httpx.Response(
                200,
                json={
                    "action": "ALLOW",
                    "mode": "static_tiles",
                    "nsfw_prob": 0.02,
                    "max_tile_nsfw": 0.02,
                    "tile_nsfw_probs": [0.02],
                    "latency_ms": 5.0,
                },
            )
        headers: dict[str, str] = {}
        if next_retry_after[0] is not None:
            headers["Retry-After"] = next_retry_after[0]
        if next_upstream_status[0] != 200:
            return httpx.Response(
                next_upstream_status[0],
                json={"error_code": "RATE_LIMITED", "detail": "Slow down"},
                headers=headers,
            )
        return httpx.Response(
            200,
            json={
                "probs": [0.12, 0.88],
                "langs": ["en", "vi"],
                "latency_ms": 14.5,
                "skipped": False,
                "reason": None,
            },
        )

    helper = create_helper_app(
        "https://example.modal.run",
        transport=httpx.MockTransport(_mock_modal),
    )

    async with helper.router.lifespan_context(helper):
        transport = httpx.ASGITransport(app=helper)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000"
        ) as client:
            # 1. 415 on non-JSON content-type
            r_415 = await client.post(
                "/api/v1/infer/text-batch",
                content=b"plain text",
                headers={"Content-Type": "text/plain"},
            )
            assert r_415.status_code == 415

            # 2. 413 on oversized body (> 16 KB)
            r_413 = await client.post(
                "/api/v1/infer/text-batch",
                content=b"x" * (MAX_TEXT_BATCH_PAYLOAD_BYTES + 1),
                headers={"Content-Type": "application/json"},
            )
            assert r_413.status_code == 413

            # 2b. 413 on chunked streaming body (> 16 KB, no Content-Length)
            async def _oversized_stream() -> Any:
                for _ in range(17):
                    yield b"x" * 1024

            r_413_chunked = await client.post(
                "/api/v1/infer/text-batch",
                content=_oversized_stream(),
                headers={"Content-Type": "application/json"},
            )
            assert r_413_chunked.status_code == 413

            # 3. 422 on invalid JSON / schema violation
            r_422_json = await client.post(
                "/api/v1/infer/text-batch",
                content=b"{not-json",
                headers={"Content-Type": "application/json"},
            )
            assert r_422_json.status_code == 422

            r_422_schema = await client.post(
                "/api/v1/infer/text-batch",
                json={"texts": []},
            )
            assert r_422_schema.status_code == 422

            # 4. Cold Modal -> immediate skipped response, 0 upstream calls
            r_cold = await client.post(
                "/api/v1/infer/text-batch",
                json={"texts": ["hello", "chào bạn"], "lang": "auto"},
            )
            assert r_cold.status_code == 200
            assert r_cold.json() == {
                "probs": [],
                "langs": [],
                "latency_ms": 0.0,
                "skipped": True,
                "reason": "cold_modal",
            }
            assert len(captured) == 0

            # 5. Warm Modal via visual-frame call (score=2 bypasses warm-only)
            r_warm_seed = await client.post(
                "/api/v1/infer/visual-frame",
                content=_pack_visual_batch([_make_jpeg_bytes()]),
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 2}),
                },
            )
            assert r_warm_seed.status_code == 200
            assert len(captured) == 1

            # 6. Warm text-batch forwards canonical JSON with strict header allowlist
            r_warm = await client.post(
                "/api/v1/infer/text-batch",
                json={"texts": [" hello ", "chào bạn"], "lang": "auto"},
                headers={
                    "X-Demo-Code": "demo-123",
                    "Referer": "https://secret.example/thread/1",
                    "Cookie": "sid=supersecret",
                    "User-Agent": "SensitiveBrowser/1.0",
                    "X-Forwarded-For": "203.0.113.9",
                },
            )
            assert r_warm.status_code == 200
            assert r_warm.json()["probs"] == [0.12, 0.88]
            assert len(captured) == 2

            fwd = captured[1]
            assert fwd.url.path == "/api/v1/infer/text-batch"
            assert json.loads(fwd.content) == {"texts": ["hello", "chào bạn"], "lang": "auto"}
            assert fwd.headers.get("content-type") == "application/json"
            assert fwd.headers.get("x-demo-code") == "demo-123"
            assert "referer" not in fwd.headers
            assert "cookie" not in fwd.headers
            assert fwd.headers.get("user-agent") != "SensitiveBrowser/1.0"
            assert "x-forwarded-for" not in fwd.headers

            # 7. Relay Retry-After on 429 / 503
            next_upstream_status[0] = 429
            next_retry_after[0] = "7"
            r_429 = await client.post(
                "/api/v1/infer/text-batch",
                json={"texts": ["hello"], "lang": "en"},
            )
            assert r_429.status_code == 429
            assert r_429.headers.get("retry-after") == "7"

            next_upstream_status[0] = 503
            next_retry_after[0] = "12"
            r_503 = await client.post(
                "/api/v1/infer/text-batch",
                json={"texts": ["hello"], "lang": "en"},
            )
            assert r_503.status_code == 503
            assert r_503.headers.get("retry-after") == "12"
