"""Integration tests for _mark_modal_cold() warm-state resets and Retry-After relay."""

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


def _make_jpeg_bytes(width: int = 64, height: int = 64) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(20, 40, 80)).save(buf, format="JPEG", quality=80)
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


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_mode", ["connect_error", "http_502", "http_503"])
async def test_readyz_failure_marks_modal_cold_for_warm_only_gates(
    failure_mode: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import scripts.local_helper as helper_mod

    fake_now = [1000.0]
    monkeypatch.setattr(helper_mod.time, "monotonic", lambda: fake_now[0])

    state = {"fail": False}
    upstream_calls: list[str] = []

    def _mock_modal(request: httpx.Request) -> httpx.Response:
        upstream_calls.append(request.url.path)
        if state["fail"]:
            if failure_mode == "connect_error":
                raise httpx.ConnectError("upstream down", request=request)
            status = 502 if failure_mode == "http_502" else 503
            return httpx.Response(status, json={"error_code": "UPSTREAM_UNREACHABLE"})
        if request.url.path == "/readyz":
            return httpx.Response(
                200,
                json={"ready": True, "av_ready": True, "transcript_ready": True},
            )
        return httpx.Response(
            200,
            json={"probs": [0.01], "langs": ["vi"], "latency_ms": 1.0},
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
            r_warm = await client.get("/readyz")
            assert r_warm.status_code == 200

            r_tb_warm = await client.post(
                "/api/v1/infer/text-batch",
                json={"texts": ["hello world"]},
            )
            assert r_tb_warm.status_code == 200
            assert r_tb_warm.json().get("skipped") is not True

            # Expire readyz cache and trigger upstream failure on /readyz
            fake_now[0] += 15.0
            state["fail"] = True
            r_fail = await client.get("/readyz")
            if failure_mode == "connect_error":
                assert r_fail.status_code == 502
                assert r_fail.json()["error_code"] == "UPSTREAM_UNREACHABLE"
            else:
                expected = 502 if failure_mode == "http_502" else 503
                assert r_fail.status_code == expected

            calls_before = len(upstream_calls)
            r_tb_cold = await client.post(
                "/api/v1/infer/text-batch",
                json={"texts": ["should skip when cold"]},
            )
            assert r_tb_cold.status_code == 200
            assert r_tb_cold.json()["skipped"] is True
            assert r_tb_cold.json()["reason"] == "cold_modal"
            assert len(upstream_calls) == calls_before

            payload = _pack_visual_batch([_make_jpeg_bytes(64, 64)])
            r_vis_cold = await client.post(
                "/api/v1/infer/visual-frame",
                content=payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta(
                        {"mode": "static_tiles", "score": 0, "wake_if_audible": False}
                    ),
                },
            )
            assert r_vis_cold.status_code == 200
            assert r_vis_cold.json()["action"] == "SKIPPED_COLD"
            assert len(upstream_calls) == calls_before


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_mode", ["connect_error", "http_502", "http_503"])
async def test_proxy_failure_clears_readyz_cache_and_marks_modal_cold(
    failure_mode: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import scripts.local_helper as helper_mod

    fake_now = [2000.0]
    monkeypatch.setattr(helper_mod.time, "monotonic", lambda: fake_now[0])

    state = {"fail_text": False, "fail_readyz": False}
    readyz_upstream_calls = 0

    def _mock_modal(request: httpx.Request) -> httpx.Response:
        nonlocal readyz_upstream_calls
        if request.url.path == "/readyz":
            readyz_upstream_calls += 1
            if state["fail_readyz"]:
                return httpx.Response(503, json={"error_code": "WARMING_UP"})
            return httpx.Response(
                200,
                json={"ready": True, "av_ready": True, "transcript_ready": True},
            )
        if state["fail_text"]:
            if failure_mode == "connect_error":
                raise httpx.ConnectError("boom", request=request)
            status = 502 if failure_mode == "http_502" else 503
            return httpx.Response(status, json={"error_code": "UPSTREAM_UNREACHABLE"})
        return httpx.Response(200, json={"probs": [0.02], "langs": ["en"], "latency_ms": 1.0})

    helper = create_helper_app(
        "https://example.modal.run",
        transport=httpx.MockTransport(_mock_modal),
    )

    async with helper.router.lifespan_context(helper):
        transport = httpx.ASGITransport(app=helper)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000"
        ) as client:
            assert (await client.get("/readyz")).status_code == 200
            assert readyz_upstream_calls == 1

            # Within the 10s readyz cache TTL, proxy failure clears readyz_cache and marks cold.
            fake_now[0] += 2.0
            state["fail_text"] = True
            r_err = await client.post("/api/v1/infer/text-batch", json={"texts": ["x"]})
            expected = 503 if failure_mode == "http_503" else 502
            assert r_err.status_code == expected

            # Warm-only gate sees cold Modal immediately.
            r_skip = await client.post("/api/v1/infer/text-batch", json={"texts": ["y"]})
            assert r_skip.status_code == 200
            assert r_skip.json()["skipped"] is True
            assert r_skip.json()["reason"] == "cold_modal"

            # Calling /readyz still within the 10s TTL must RE-PROBE upstream (not return cached 200).
            state["fail_readyz"] = True
            r_readyz = await client.get("/readyz")
            assert readyz_upstream_calls == 2
            assert r_readyz.status_code == 503


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [200, 404, 429])
async def test_non_cold_statuses_do_not_reset_warm_state(
    status_code: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import scripts.local_helper as helper_mod

    fake_now = [3000.0]
    monkeypatch.setattr(helper_mod.time, "monotonic", lambda: fake_now[0])

    state = {"text_status": 200}

    def _mock_modal(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/readyz":
            return httpx.Response(
                200,
                json={"ready": True, "av_ready": True, "transcript_ready": True},
            )
        if state["text_status"] == 200:
            return httpx.Response(200, json={"probs": [0.01], "langs": ["en"], "latency_ms": 1.0})
        return httpx.Response(
            state["text_status"],
            json={"error_code": f"HTTP_{state['text_status']}"},
            headers={"Retry-After": "4"} if state["text_status"] == 429 else None,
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
            assert (await client.get("/readyz")).status_code == 200

            state["text_status"] = status_code
            r_probe = await client.post("/api/v1/infer/text-batch", json={"texts": ["a"]})
            assert r_probe.status_code == status_code
            if status_code == 429:
                assert r_probe.headers.get("retry-after") == "4"

            # Subsequent warm-only request must still forward (NOT SKIPPED / cold_modal).
            state["text_status"] = 200
            r_after = await client.post("/api/v1/infer/text-batch", json={"texts": ["b"]})
            assert r_after.status_code == 200
            assert r_after.json().get("skipped") is not True


@pytest.mark.asyncio
async def test_local_skipped_cold_and_transcript_429_retry_after_relay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import socket
    import wave

    import scripts.local_helper as helper_mod

    monkeypatch.setattr(helper_mod.time, "monotonic", lambda: 4000.0)

    def _make_loud_wav() -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(struct.pack("<10h", *([2000] * 10)))
        return buf.getvalue()

    loud_wav = _make_loud_wav()

    def _fake_ytdlp(watch_url: str, timeout_sec: float) -> dict[str, Any]:
        _ = (watch_url, timeout_sec)
        return {
            "is_live": False,
            "age_limit": 0,
            "duration": 120,
            "url": "https://rr1---sn-test.googlevideo.com/videoplayback",
        }

    async def _fake_ffmpeg(
        cmd: list[str],
        out_path: Any,
        *,
        max_bytes: int,
        timeout_sec: float,
    ) -> bytes:
        _ = (cmd, out_path, max_bytes, timeout_sec)
        return loud_wav

    async def _fake_compress(*args: Any, **kwargs: Any) -> None:
        return None

    def _fake_public_dns(_host: str, port: int) -> list[Any]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("142.250.190.46", port))]

    monkeypatch.setattr(helper_mod, "_extract_ytdlp_info_sync", _fake_ytdlp)
    monkeypatch.setattr(helper_mod, "_run_ffmpeg_to_bytes", _fake_ffmpeg)
    monkeypatch.setattr(helper_mod, "compress_wav_to_m4a_bytes", _fake_compress)
    monkeypatch.setattr(helper_mod.shutil, "which", lambda name: "ffmpeg")

    def _mock_modal(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/infer/transcript-chunk":
            return httpx.Response(
                429,
                json={"error_code": "RATE_LIMITED", "detail": "Too many requests"},
                headers={"Retry-After": "9"},
            )
        if request.url.path == "/readyz":
            return httpx.Response(
                429,
                json={"error_code": "RATE_LIMITED", "detail": "Too many requests"},
                headers={"Retry-After": "6"},
            )
        return httpx.Response(404)

    helper = create_helper_app(
        "https://example.modal.run",
        transport=httpx.MockTransport(_mock_modal),
        dns_resolver=_fake_public_dns,
    )

    async with helper.router.lifespan_context(helper):
        transport = httpx.ASGITransport(app=helper)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000"
        ) as client:
            # Local SKIPPED_COLD returns 200 without raising or calling upstream.
            payload = _pack_visual_batch([_make_jpeg_bytes(64, 64)])
            r_cold = await client.post(
                "/api/v1/infer/visual-frame",
                content=payload,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": _encode_meta(
                        {"mode": "static_tiles", "score": 0, "wake_if_audible": False}
                    ),
                },
            )
            assert r_cold.status_code == 200
            assert r_cold.json()["action"] == "SKIPPED_COLD"

            # SingleFlight /readyz preserves Retry-After
            r_readyz = await client.get("/readyz")
            assert r_readyz.status_code == 429
            assert r_readyz.headers.get("retry-after") == "6"

            # SingleFlight /api/v1/infer/transcript preserves Retry-After
            r_tr = await client.post(
                "/api/v1/infer/transcript",
                json={
                    "session_id": "11111111-1111-4111-8111-111111111111",
                    "video_id": "dQw4w9WgXcQ",
                    "chunk_start_sec": 0.0,
                    "chunk_end_sec": 8.0,
                    "overlap_sec": 2.0,
                    "is_ad": False,
                    "audio_lang": "vi",
                },
            )
            assert r_tr.status_code == 429
            assert r_tr.headers.get("retry-after") == "9"
