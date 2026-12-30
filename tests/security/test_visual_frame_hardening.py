"""Offline security and correctness tests for Layer 4 visual-frame screening (Plan P1)."""

from __future__ import annotations

import base64
import io
import json
import struct
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from PIL import Image
from scripts.local_helper import DEFAULT_EXTENSION_ID, create_helper_app

from childsafe_api.adapters.av_engine import forward_causal_with_start_pos
from childsafe_api.adapters.mock_engines import MockAVEngine
from childsafe_api.core.config import Settings
from childsafe_api.main import create_app
from childsafe_api.schemas.visual import MAX_VISUAL_PAYLOAD_BYTES
from childsafe_api.services.gpu_lock import PriorityGPULock


def _make_jpeg_bytes(
    width: int = 224,
    height: int = 224,
    color: tuple[int, int, int] = (10, 20, 30),
) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), color=color)
    img.save(buf, format="JPEG", quality=80)
    return buf.getvalue()


def _make_sof0_bomb_jpeg(width: int = 65535, height: int = 65535) -> bytes:
    """Minimal JPEG with SOF0 frame header advertising huge dimensions."""
    sof0_payload = struct.pack(">BHHB", 8, height, width, 3) + b"\x01\x11\x00\x02\x11\x00\x03\x11\x00"
    sof0 = b"\xff\xc0" + struct.pack(">H", len(sof0_payload) + 2) + sof0_payload
    return b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + sof0 + b"\xff\xd9"


def _make_png_bytes(width: int = 64, height: int = 64) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(50, 60, 70)).save(buf, format="PNG")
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


def _make_backend_app(**kwargs: Any):
    demo_code = kwargs.pop("demo_access_code", "")
    settings = Settings(mock_mode=True, demo_access_code=demo_code)
    return create_app(settings=settings, **kwargs)


async def _chunked_stream(data: bytes, chunk_size: int = 32 * 1024) -> AsyncIterator[bytes]:
    for idx in range(0, len(data), chunk_size):
        yield data[idx : idx + chunk_size]


@pytest.mark.asyncio
async def test_visual_frame_valid_static_and_video_burst() -> None:
    app = _make_backend_app()
    jpeg = _make_jpeg_bytes(224, 224)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            for count, mode in ((1, "static_tiles"), (5, "static_tiles"), (4, "video_burst")):
                resp = await client.post(
                    "/api/v1/infer/visual-frame",
                    content=_pack_visual_batch([jpeg] * count),
                    headers={
                        "Content-Type": "application/octet-stream",
                        "X-ChildSafe-Meta": _encode_meta({"mode": mode, "score": 3}),
                    },
                )
                assert resp.status_code == 200
                body = resp.json()
                assert body["action"] == "ALLOW"
                assert body["mode"] == mode
                assert len(body["tile_nsfw_probs"]) == count
                assert 0.0 <= body["nsfw_prob"] <= 1.0
                assert 0.0 <= body["max_tile_nsfw"] <= 1.0


@pytest.mark.asyncio
async def test_visual_frame_video_burst_rejects_5_tiles() -> None:
    app = _make_backend_app()
    jpeg = _make_jpeg_bytes(64, 64)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/infer/visual-frame",
                content=_pack_visual_batch([jpeg] * 5),
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "video_burst", "score": 3}),
                },
            )
            assert resp.status_code == 400
            assert resp.json()["error_code"] == "INVALID_VISUAL_PAYLOAD"


@pytest.mark.asyncio
async def test_visual_frame_rejects_non_octet_stream_on_backend() -> None:
    app = _make_backend_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/infer/visual-frame",
                json={"url": "https://evil.example/img.jpg"},
                headers={"X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 2})},
            )
            assert resp.status_code == 415
            assert resp.json()["error_code"] == "UNSUPPORTED_MEDIA_TYPE"


@pytest.mark.asyncio
async def test_visual_frame_requires_demo_code_when_configured() -> None:
    app = _make_backend_app(demo_access_code="top-secret-demo")
    payload = _pack_visual_batch([_make_jpeg_bytes(64, 64)])
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp_missing = await client.post(
                "/api/v1/infer/visual-frame",
                content=payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 2}),
                },
            )
            assert resp_missing.status_code == 403

            resp_wrong = await client.post(
                "/api/v1/infer/visual-frame",
                content=payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 2}),
                    "X-Demo-Code": "wrong-code",
                },
            )
            assert resp_wrong.status_code == 403

            resp_ok = await client.post(
                "/api/v1/infer/visual-frame",
                content=payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 2}),
                    "X-Demo-Code": "top-secret-demo",
                },
            )
            assert resp_ok.status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_meta_header",
    [
        None,
        "!!!not-base64!!!",
        _encode_meta({"mode": "static_tiles", "score": 2, "url": "https://evil.example"}),
        _encode_meta({"mode": "static_tiles", "score": -1}),
        _encode_meta({"mode": "static_tiles", "score": 11}),
        _encode_meta({"mode": "invalid_mode", "score": 2}),
    ],
)
async def test_visual_frame_rejects_invalid_meta_header(bad_meta_header: str | None) -> None:
    app = _make_backend_app()
    payload = _pack_visual_batch([_make_jpeg_bytes(64, 64)])
    headers = {"Content-Type": "application/octet-stream"}
    if bad_meta_header is not None:
        headers["X-ChildSafe-Meta"] = bad_meta_header
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post("/api/v1/infer/visual-frame", content=payload, headers=headers)
            assert resp.status_code == 422


@pytest.mark.asyncio
async def test_visual_frame_payload_too_large_fixed_and_chunked() -> None:
    app = _make_backend_app()
    oversized = b"\x01" + (b"\x00" * (MAX_VISUAL_PAYLOAD_BYTES + 1))
    headers = {
        "Content-Type": "application/octet-stream",
        "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 2}),
    }
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp_fixed = await client.post(
                "/api/v1/infer/visual-frame", content=oversized, headers=headers
            )
            assert resp_fixed.status_code == 413
            assert resp_fixed.json()["error_code"] == "PAYLOAD_TOO_LARGE"

            resp_chunked = await client.post(
                "/api/v1/infer/visual-frame",
                content=_chunked_stream(oversized),
                headers=headers,
            )
            assert resp_chunked.status_code == 413
            assert resp_chunked.json()["error_code"] == "PAYLOAD_TOO_LARGE"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_blob",
    [
        _make_png_bytes(64, 64),
        b"<html><body>not an image</body></html>",
        b"\xff\xd8\xff\xe0corrupt_jpeg_data",
    ],
)
async def test_visual_frame_rejects_non_jpeg_and_corrupt_magic(bad_blob: bytes) -> None:
    app = _make_backend_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/infer/visual-frame",
                content=_pack_visual_batch([bad_blob]),
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 2}),
                },
            )
            assert resp.status_code == 400
            assert resp.json()["error_code"] == "INVALID_VISUAL_PAYLOAD"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("width", "height", "expected_status"),
    [
        (31, 31, 400),
        (512, 512, 200),
        (513, 513, 400),
    ],
)
async def test_visual_frame_dimension_boundaries(
    width: int, height: int, expected_status: int
) -> None:
    app = _make_backend_app()
    jpeg = _make_jpeg_bytes(width, height)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/infer/visual-frame",
                content=_pack_visual_batch([jpeg]),
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 2}),
                },
            )
            assert resp.status_code == expected_status


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bomb_bytes",
    [
        _make_jpeg_bytes(1024, 1024),
        _make_sof0_bomb_jpeg(65535, 65535),
    ],
)
async def test_visual_frame_rejects_decompression_bomb_before_decode(
    monkeypatch: pytest.MonkeyPatch,
    bomb_bytes: bytes,
) -> None:
    app = _make_backend_app()
    called = False
    orig_convert = Image.Image.convert

    def _guard_convert(self: Image.Image, *args: Any, **kwargs: Any) -> Image.Image:
        nonlocal called
        called = True
        return orig_convert(self, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "convert", _guard_convert)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/infer/visual-frame",
                content=_pack_visual_batch([bomb_bytes]),
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 2}),
                },
            )
            assert resp.status_code == 400
            assert resp.json()["error_code"] == "INVALID_VISUAL_PAYLOAD"
            assert called is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_payload",
    [
        b"",
        b"\x00",
        b"\x06" + struct.pack(">I", 4) + b"\xff\xd8\xff\xe0",
        b"\x01\x00\x00",
        b"\x01" + struct.pack(">I", 50) + b"\xff\xd8\xff\xe0",
        _pack_visual_batch([_make_jpeg_bytes(64, 64)]) + b"\x00",
    ],
)
async def test_visual_frame_rejects_malformed_binary_framing(bad_payload: bytes) -> None:
    app = _make_backend_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/infer/visual-frame",
                content=bad_payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 2}),
                },
            )
            assert resp.status_code == 400
            assert resp.json()["error_code"] == "INVALID_VISUAL_PAYLOAD"


@pytest.mark.asyncio
async def test_visual_frame_unloaded_engine_returns_503() -> None:
    app = _make_backend_app(av_engine=MockAVEngine(ready=False))
    payload = _pack_visual_batch([_make_jpeg_bytes(64, 64)])
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/infer/visual-frame",
                content=payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 2}),
                },
            )
            assert resp.status_code == 503
            assert resp.json()["error_code"] == "SERVICE_WARMING_UP"


@pytest.mark.asyncio
async def test_visual_frame_gpu_lock_timeout_returns_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import childsafe_api.api.v1.routers.visual as visual_mod

    monkeypatch.setattr(visual_mod, "_VISUAL_LOCK_TIMEOUT_SEC", 0.05)
    lock = PriorityGPULock()
    app = _make_backend_app(gpu_lock=lock)
    payload = _pack_visual_batch([_make_jpeg_bytes(64, 64)])
    async with app.router.lifespan_context(app), lock.acquire(priority=0):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/infer/visual-frame",
                content=payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 2}),
                },
            )
            assert resp.status_code == 503
            assert resp.json()["error_code"] == "VISUAL_BUSY"


@pytest.mark.asyncio
async def test_visual_frame_rate_limit_burst_6() -> None:
    app = _make_backend_app()
    payload = _pack_visual_batch([_make_jpeg_bytes(64, 64)])
    headers = {
        "Content-Type": "application/octet-stream",
        "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 2}),
    }
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            statuses = []
            for _ in range(7):
                resp = await client.post(
                    "/api/v1/infer/visual-frame", content=payload, headers=headers
                )
                statuses.append(resp.status_code)
            assert statuses[:6] == [200, 200, 200, 200, 200, 200]
            assert statuses[6] == 429


def test_mock_av_engine_rejects_empty_tiles() -> None:
    engine = MockAVEngine()
    with pytest.raises(ValueError, match="at least one tile"):
        engine.infer_static_tiles([])


def test_forward_causal_v_dyn_valid_false_is_invariant_to_v_dyn() -> None:
    torch = pytest.importorskip("torch")
    from scripts.training.causal_fusion_model import CausalMultimodalClassifier, ModelConfig

    torch.manual_seed(42)
    cfg = ModelConfig(d_model=32, num_heads=4, conv_kernel_size=3, dropout=0.0, max_history=8)
    model = CausalMultimodalClassifier(cfg).eval()

    v_stat = torch.randn(2, 3, 768)
    audio = torch.zeros(2, 3, 768)
    seq_mask = torch.ones(2, 3, dtype=torch.bool)
    audio_valid = torch.zeros(2, 3, dtype=torch.bool)
    v_dyn_valid = torch.zeros(2, 3, dtype=torch.bool)
    v_stat_valid = torch.ones(2, 3, dtype=torch.bool)

    with torch.inference_mode():
        out_zero = forward_causal_with_start_pos(
            model,
            torch.zeros(2, 3, 768),
            v_stat,
            audio,
            seq_mask,
            audio_valid,
            start_pos=0,
            max_history=8,
            min_context_len=8,
            v_dyn_valid=v_dyn_valid,
            v_stat_valid=v_stat_valid,
        )
        out_noise = forward_causal_with_start_pos(
            model,
            torch.randn(2, 3, 768) * 10.0,
            v_stat,
            audio,
            seq_mask,
            audio_valid,
            start_pos=0,
            max_history=8,
            min_context_len=8,
            v_dyn_valid=v_dyn_valid,
            v_stat_valid=v_stat_valid,
        )

    assert out_zero.shape == (2, 3, 3)
    assert torch.allclose(out_zero, out_noise, atol=1e-6)


@pytest.mark.asyncio
async def test_local_helper_visual_frame_hardening(monkeypatch: pytest.MonkeyPatch) -> None:
    import scripts.local_helper as helper_mod

    fake_now = [100.0]
    monkeypatch.setattr(helper_mod.time, "monotonic", lambda: fake_now[0])

    captured_requests: list[httpx.Request] = []
    return_429 = [False]

    def _mock_modal(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        if return_429[0]:
            return httpx.Response(
                429,
                json={"error_code": "RATE_LIMIT_EXCEEDED", "detail": "Too many requests"},
                headers={"Retry-After": "6"},
            )
        return httpx.Response(
            200,
            json={
                "action": "ALLOW",
                "mode": "static_tiles",
                "nsfw_prob": 0.1,
                "max_tile_nsfw": 0.1,
                "tile_nsfw_probs": [0.1],
                "latency_ms": 12.5,
            },
        )

    helper = create_helper_app(
        "https://example.modal.run",
        transport=httpx.MockTransport(_mock_modal),
    )
    payload = _pack_visual_batch([_make_jpeg_bytes(64, 64)])
    oversized = b"\x01" + (b"\x00" * (MAX_VISUAL_PAYLOAD_BYTES + 1))

    async with helper.router.lifespan_context(helper):
        transport = httpx.ASGITransport(app=helper)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000"
        ) as client:
            # 1. CORS preflight OPTIONS allows X-ChildSafe-Meta
            resp_opt = await client.options(
                "/api/v1/infer/visual-frame",
                headers={
                    "Origin": f"chrome-extension://{DEFAULT_EXTENSION_ID}",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Content-Type,X-ChildSafe-Meta",
                },
            )
            assert resp_opt.status_code == 200
            allow_hdrs = resp_opt.headers.get("access-control-allow-headers", "").lower()
            assert "x-childsafe-meta" in allow_hdrs

            # 2. Reject application/json (URL smuggling)
            resp_json = await client.post(
                "/api/v1/infer/visual-frame",
                json={"url": "https://evil.example/img.jpg"},
                headers={"X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 5})},
            )
            assert resp_json.status_code == 415
            assert len(captured_requests) == 0

            # 3. Reject empty & chunked oversized bodies BEFORE waking Modal (even score >= 2)
            resp_empty = await client.post(
                "/api/v1/infer/visual-frame",
                content=b"",
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 8}),
                },
            )
            assert resp_empty.status_code == 400
            assert len(captured_requests) == 0

            resp_big = await client.post(
                "/api/v1/infer/visual-frame",
                content=_chunked_stream(oversized),
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 8}),
                },
            )
            assert resp_big.status_code == 413
            assert len(captured_requests) == 0

            # 4. Cold Modal + score < 2 -> SKIPPED_COLD without hitting Modal
            resp_cold = await client.post(
                "/api/v1/infer/visual-frame",
                content=payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 1}),
                },
            )
            assert resp_cold.status_code == 200
            assert resp_cold.json()["action"] == "SKIPPED_COLD"
            assert len(captured_requests) == 0

            # 5. score >= 2 forwards even when cold, strips sensitive headers & User-Agent/XFF
            resp_fwd = await client.post(
                "/api/v1/infer/visual-frame",
                content=payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 2}),
                    "X-Demo-Code": "secret-demo",
                    "Referer": "https://sensitive-site.example/private",
                    "Cookie": "session=secret-cookie",
                    "Origin": "chrome-extension://abcdef",
                    "User-Agent": "CustomBrowser/99.0",
                    "X-Forwarded-For": "203.0.113.5",
                    "X-Custom-Leak": "should-not-forward",
                },
            )
            assert resp_fwd.status_code == 200
            assert resp_fwd.json()["action"] == "ALLOW"
            assert len(captured_requests) == 1

            forwarded_headers = {k.lower(): v for k, v in captured_requests[0].headers.items()}
            assert "referer" not in forwarded_headers
            assert "cookie" not in forwarded_headers
            assert "origin" not in forwarded_headers
            assert "x-forwarded-for" not in forwarded_headers
            assert "x-custom-leak" not in forwarded_headers
            assert "custombrowser" not in forwarded_headers.get("user-agent", "").lower()
            assert "content-type" in forwarded_headers
            assert "x-childsafe-meta" in forwarded_headers
            assert "x-demo-code" in forwarded_headers

            # 6. Within 80s warm window, score < 2 forwards!
            fake_now[0] += 50.0
            resp_warm = await client.post(
                "/api/v1/infer/visual-frame",
                content=payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 0}),
                },
            )
            assert resp_warm.status_code == 200
            assert resp_warm.json()["action"] == "ALLOW"
            assert len(captured_requests) == 2

            # 7. After >285s idle, Modal is cold again -> SKIPPED_COLD
            fake_now[0] += 286.0
            resp_stale = await client.post(
                "/api/v1/infer/visual-frame",
                content=payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 1}),
                },
            )
            assert resp_stale.status_code == 200
            assert resp_stale.json()["action"] == "SKIPPED_COLD"
            assert len(captured_requests) == 2

            # 8. Retry-After header is relayed from Modal 429
            return_429[0] = True
            resp_429 = await client.post(
                "/api/v1/infer/visual-frame",
                content=payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 5}),
                },
            )
            assert resp_429.status_code == 429
            assert resp_429.headers.get("retry-after") == "6"
