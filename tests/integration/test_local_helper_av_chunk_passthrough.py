"""Integration tests for Local Helper POST /api/v1/infer/av-chunk pass-through."""

from __future__ import annotations

import base64
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from scripts.local_helper import _MAX_AV_CHUNK_BYTES, _MODAL_WARM_WINDOW_SEC, create_helper_app

_WEBM_BYTES = b"\x1a\x45\xdf\xa3" + b"\x01\x00\x00\x00\x00\x00\x00\x20webm"
_MP4_BYTES = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"

_VALID_META: dict[str, Any] = {
    "session_id": "11111111-1111-4111-8111-111111111111",
    "source": "youtube",
    "video_id": "dQw4w9WgXcQ",
    "timestamp_sec": 12.0,
    "window_sec": 2.0,
}


def _encode_meta(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_meta(header: str) -> dict[str, Any]:
    padded = header + "=" * (-len(header) % 4)
    return json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))


async def _chunked_stream(data: bytes, chunk_size: int = 64 * 1024) -> AsyncIterator[bytes]:
    for idx in range(0, len(data), chunk_size):
        yield data[idx : idx + chunk_size]


def _make_mock_modal(
    captured: list[httpx.Request],
    status_box: list[int],
) -> httpx.MockTransport:
    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        status = status_box[0]
        if status == 429:
            return httpx.Response(
                429,
                json={"error_code": "RATE_LIMIT_EXCEEDED", "detail": "Too many requests"},
                headers={"Retry-After": "4"},
            )
        if status == 503:
            return httpx.Response(
                503,
                json={"error_code": "SERVICE_WARMING_UP", "detail": "Warming up"},
                headers={"Retry-After": "9"},
            )
        if request.url.path == "/api/v1/infer/visual-frame":
            return httpx.Response(
                200,
                json={
                    "action": "ALLOW",
                    "mode": "static_tiles",
                    "nsfw_prob": 0.05,
                    "max_tile_nsfw": 0.05,
                    "tile_nsfw_probs": [0.05],
                    "latency_ms": 5.0,
                },
            )
        return httpx.Response(
            200,
            json={
                "source": "youtube",
                "video_id": "dQw4w9WgXcQ",
                "window_idx": 6,
                "window_start_sec": 12.0,
                "window_end_sec": 14.0,
                "action": "ALLOW",
                "domain": "safe",
                "probs": {"violence": 0.01, "disturbing": 0.01, "nsfw": 0.01},
                "cache_hit": False,
                "source_mode": "chunk",
                "context_len": 1,
                "model_version": "test",
                "latency_ms": 11.2,
            },
        )

    return httpx.MockTransport(_handler)


@pytest.mark.asyncio
async def test_av_chunk_passthrough_validation_errors() -> None:
    captured: list[httpx.Request] = []
    helper = create_helper_app(
        "https://example.modal.run",
        transport=_make_mock_modal(captured, [200]),
    )
    meta_hdr = _encode_meta(_VALID_META)

    async with helper.router.lifespan_context(helper):
        transport = httpx.ASGITransport(app=helper)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000"
        ) as client:
            # 415 on non-octet-stream Content-Type
            resp_415 = await client.post(
                "/api/v1/infer/av-chunk",
                json={"url": "https://evil.example/video.webm"},
                headers={"X-ChildSafe-Meta": meta_hdr},
            )
            assert resp_415.status_code == 415

            # 400 on invalid / negative Content-Length
            resp_bad_cl = await client.post(
                "/api/v1/infer/av-chunk",
                content=_WEBM_BYTES,
                headers={
                    "Content-Type": "application/octet-stream",
                    "Content-Length": "not-a-number",
                    "X-ChildSafe-Meta": meta_hdr,
                },
            )
            assert resp_bad_cl.status_code == 400

            resp_neg_cl = await client.post(
                "/api/v1/infer/av-chunk",
                content=_WEBM_BYTES,
                headers={
                    "Content-Type": "application/octet-stream",
                    "Content-Length": "-1",
                    "X-ChildSafe-Meta": meta_hdr,
                },
            )
            assert resp_neg_cl.status_code == 400

            # 413 on oversized Content-Length header
            oversized = _WEBM_BYTES + (b"\x00" * _MAX_AV_CHUNK_BYTES)
            resp_413_hdr = await client.post(
                "/api/v1/infer/av-chunk",
                content=oversized,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": meta_hdr,
                },
            )
            assert resp_413_hdr.status_code == 413

            # 413 on oversized chunked stream without Content-Length
            resp_413_stream = await client.post(
                "/api/v1/infer/av-chunk",
                content=_chunked_stream(oversized),
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": meta_hdr,
                },
            )
            assert resp_413_stream.status_code == 413

            # 400 INVALID_AV_PAYLOAD on bad magic bytes
            resp_magic = await client.post(
                "/api/v1/infer/av-chunk",
                content=b"NOT_A_MEDIA_CONTAINER_BYTES",
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": meta_hdr,
                },
            )
            assert resp_magic.status_code == 400
            assert resp_magic.json()["error_code"] == "INVALID_AV_PAYLOAD"

            # 422 VALIDATION_ERROR on missing, malformed, and extra-field meta
            resp_no_meta = await client.post(
                "/api/v1/infer/av-chunk",
                content=_WEBM_BYTES,
                headers={"Content-Type": "application/octet-stream"},
            )
            assert resp_no_meta.status_code == 422
            assert resp_no_meta.json()["error_code"] == "VALIDATION_ERROR"

            resp_extra_meta = await client.post(
                "/api/v1/infer/av-chunk",
                content=_WEBM_BYTES,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({**_VALID_META, "extra": "forbidden"}),
                },
            )
            assert resp_extra_meta.status_code == 422
            assert resp_extra_meta.json()["error_code"] == "VALIDATION_ERROR"

            assert len(captured) == 0


@pytest.mark.asyncio
async def test_av_chunk_passthrough_forward_allowlist_warm_and_relay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import scripts.local_helper as helper_mod

    fake_now = [500.0]
    monkeypatch.setattr(helper_mod.time, "monotonic", lambda: fake_now[0])

    captured: list[httpx.Request] = []
    status_box = [200]
    helper = create_helper_app(
        "https://example.modal.run",
        transport=_make_mock_modal(captured, status_box),
    )
    meta_hdr = _encode_meta(_VALID_META)

    async with helper.router.lifespan_context(helper):
        transport = httpx.ASGITransport(app=helper)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000"
        ) as client:
            # 1. Valid EBML WebM forwards with strict allowlist headers and marks Modal warm
            resp_webm = await client.post(
                "/api/v1/infer/av-chunk",
                content=_WEBM_BYTES,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": meta_hdr,
                    "X-Demo-Code": "demo-key",
                    "Referer": "https://private.example/watch",
                    "Cookie": "sid=secret",
                    "User-Agent": "PrivateBrowser/1.0",
                    "X-Forwarded-For": "203.0.113.99",
                },
            )
            assert resp_webm.status_code == 200
            assert resp_webm.json()["action"] == "ALLOW"
            assert len(captured) == 1
            assert captured[0].url.path == "/api/v1/infer/av-chunk"
            assert captured[0].content == _WEBM_BYTES

            fwd_headers = {k.lower(): v for k, v in captured[0].headers.items()}
            assert "referer" not in fwd_headers
            assert "cookie" not in fwd_headers
            assert "x-forwarded-for" not in fwd_headers
            assert "privatebrowser" not in fwd_headers.get("user-agent", "").lower()
            assert fwd_headers["content-type"] == "application/octet-stream"
            assert fwd_headers["x-demo-code"] == "demo-key"
            decoded = _decode_meta(fwd_headers["x-childsafe-meta"])
            assert decoded["video_id"] == "dQw4w9WgXcQ"
            assert decoded["session_id"] == _VALID_META["session_id"]

            # 2. Verify _mark_modal_warm() was called: low-score static_tiles forwards within warm window
            fake_now[0] += _MODAL_WARM_WINDOW_SEC - 5.0
            resp_warm_check = await client.post(
                "/api/v1/infer/visual-frame",
                content=b"\x01\x00\x00\x00\x04\xff\xd8\xff\xe0",
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta({"mode": "static_tiles", "score": 0}),
                },
            )
            assert resp_warm_check.status_code == 200
            assert resp_warm_check.json()["action"] == "ALLOW"
            assert len(captured) == 2

            # 3. Valid ISO BMFF MP4 magic is accepted too
            resp_mp4 = await client.post(
                "/api/v1/infer/av-chunk",
                content=_MP4_BYTES,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": meta_hdr,
                },
            )
            assert resp_mp4.status_code == 200
            assert len(captured) == 3

            # 4. Relay 429 and 503 with Retry-After header
            status_box[0] = 429
            resp_429 = await client.post(
                "/api/v1/infer/av-chunk",
                content=_WEBM_BYTES,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": meta_hdr,
                },
            )
            assert resp_429.status_code == 429
            assert resp_429.headers.get("retry-after") == "4"

            status_box[0] = 503
            resp_503 = await client.post(
                "/api/v1/infer/av-chunk",
                content=_WEBM_BYTES,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": meta_hdr,
                },
            )
            assert resp_503.status_code == 503
            assert resp_503.headers.get("retry-after") == "9"
