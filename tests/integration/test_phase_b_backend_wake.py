"""Integration tests for Phase B backend wake_if_audible and rate-limit updates."""

from __future__ import annotations

import base64
import io
import json
import struct
from typing import Any

import httpx
import pytest
from PIL import Image
from pydantic import ValidationError
from scripts.local_helper import _VISUAL_AUTO_WAKE_COOLDOWN_SEC, create_helper_app

from childsafe_api.core.rate_limit import DEFAULT_RATE_LIMITS
from childsafe_api.schemas.visual import VisualFrameMeta


def _make_jpeg_bytes(width: int = 64, height: int = 64) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(30, 60, 90)).save(buf, format="JPEG", quality=80)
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


def _decode_meta(header: str) -> dict[str, Any]:
    padded = header + "=" * (-len(header) % 4)
    return json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))


def test_visual_frame_meta_wake_if_audible_contract() -> None:
    # Backwards compatibility: omitting wake_if_audible defaults to False
    default_meta = VisualFrameMeta.model_validate({"mode": "static_tiles", "score": 0})
    assert default_meta.wake_if_audible is False

    # Explicit True validates cleanly
    wake_meta = VisualFrameMeta.model_validate(
        {"mode": "video_burst", "score": 0, "wake_if_audible": True}
    )
    assert wake_meta.wake_if_audible is True
    assert wake_meta.mode == "video_burst"

    # Unknown extra field is still forbidden
    with pytest.raises(ValidationError):
        VisualFrameMeta.model_validate(
            {"mode": "video_burst", "score": 0, "wake_if_audible": True, "url": "https://x.test"}
        )


def test_visual_frame_rate_limit_phase_b() -> None:
    rule = DEFAULT_RATE_LIMITS["infer_visual_frame"]
    assert rule.rate_per_sec == pytest.approx(20 / 60.0)
    assert rule.burst == 6


@pytest.mark.asyncio
async def test_local_helper_wake_if_audible_cooldown(monkeypatch: pytest.MonkeyPatch) -> None:
    import scripts.local_helper as helper_mod

    fake_now = [1000.0]
    monkeypatch.setattr(helper_mod.time, "monotonic", lambda: fake_now[0])

    captured: list[httpx.Request] = []

    def _mock_modal(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={
                "action": "ALLOW",
                "mode": "video_burst",
                "nsfw_prob": 0.12,
                "max_tile_nsfw": 0.12,
                "tile_nsfw_probs": [0.12],
                "latency_ms": 8.0,
            },
        )

    helper = create_helper_app(
        "https://example.modal.run",
        transport=httpx.MockTransport(_mock_modal),
    )
    payload = _pack_visual_batch([_make_jpeg_bytes(64, 64)])

    async with helper.router.lifespan_context(helper):
        transport = httpx.ASGITransport(app=helper)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000"
        ) as client:
            # 1. Cold + score=0 + wake_if_audible=False -> SKIPPED_COLD (0 upstream calls)
            resp_no_wake = await client.post(
                "/api/v1/infer/visual-frame",
                content=payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta(
                        {"mode": "video_burst", "score": 0, "wake_if_audible": False}
                    ),
                },
            )
            assert resp_no_wake.status_code == 200
            assert resp_no_wake.json()["action"] == "SKIPPED_COLD"
            assert len(captured) == 0

            # 2. Cold + score=0 + wake_if_audible=True -> 1st request wakes Modal
            resp_wake_1 = await client.post(
                "/api/v1/infer/visual-frame",
                content=payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta(
                        {"mode": "video_burst", "score": 0, "wake_if_audible": True}
                    ),
                    "X-Demo-Code": "demo-secret",
                    "Referer": "https://private.example/watch",
                    "Cookie": "sid=leak",
                    "User-Agent": "PrivateBrowser/1.0",
                },
            )
            assert resp_wake_1.status_code == 200
            assert resp_wake_1.json()["action"] == "ALLOW"
            assert len(captured) == 1

            # Verify canonical header re-encoding and strict 3-header allowlist
            fwd_headers = {k.lower(): v for k, v in captured[0].headers.items()}
            assert "referer" not in fwd_headers
            assert "cookie" not in fwd_headers
            assert "privatebrowser" not in fwd_headers.get("user-agent", "").lower()
            assert fwd_headers["content-type"] == "application/octet-stream"
            assert fwd_headers["x-demo-code"] == "demo-secret"
            assert _decode_meta(fwd_headers["x-childsafe-meta"]) == {
                "mode": "video_burst",
                "score": 0,
                "wake_if_audible": True,
            }

            # 3. Modal goes cold again (> 80 s), but still within 180 s auto-wake cooldown
            fake_now[0] += 90.0
            resp_cooldown = await client.post(
                "/api/v1/infer/visual-frame",
                content=payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta(
                        {"mode": "video_burst", "score": 0, "wake_if_audible": True}
                    ),
                },
            )
            assert resp_cooldown.status_code == 200
            assert resp_cooldown.json()["action"] == "SKIPPED_COLD"
            assert len(captured) == 1

            # 4. After 180 s cooldown elapses -> allows next wake cleanly
            fake_now[0] += _VISUAL_AUTO_WAKE_COOLDOWN_SEC - 90.0
            resp_wake_2 = await client.post(
                "/api/v1/infer/visual-frame",
                content=payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta(
                        {"mode": "video_burst", "score": 0, "wake_if_audible": True}
                    ),
                },
            )
            assert resp_wake_2.status_code == 200
            assert resp_wake_2.json()["action"] == "ALLOW"
            assert len(captured) == 2
