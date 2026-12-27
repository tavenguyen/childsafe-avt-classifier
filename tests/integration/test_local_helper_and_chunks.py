"""Integration and security tests for Modal chunk endpoints and Local Helper service.

All tests run with 0 GPU, 0 real network calls, and 0 real ffmpeg/yt-dlp execution.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import logging.handlers
import os
import socket
import sys
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

# Ensure scripts/local_helper.py is importable regardless of pytest rootdir settings.
_SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import local_helper  # noqa: E402
from childsafe_api.adapters.mock_engines import MockAVEngine, MockTranscriptEngine  # noqa: E402
from childsafe_api.core.config import Settings  # noqa: E402
from childsafe_api.main import create_app  # noqa: E402
from childsafe_api.schemas.av import AVInferResponse  # noqa: E402
from childsafe_api.schemas.transcript import TranscriptInferResponse  # noqa: E402

_VALID_MP4_BYTES = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 64
_VALID_WEBM_BYTES = b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\xf7\x81\x01" + b"\x00" * 64
_VALID_WAV_BYTES = (
    b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
    b"\x80\x3e\x00\x00\x00\x7d\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00"
)
_FAKE_CDN_URL = "https://rr1---sn-test.googlevideo.com/videoplayback?id=abc123"


def _make_settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "env": "testing",
        "mock_mode": True,
        "demo_only_mode": False,
        "demo_access_code": SecretStr(""),
        "max_request_body_bytes": 16_384,
        "max_av_chunk_bytes": 2_097_152,
        "max_tr_chunk_bytes": 1_048_576,
        "calibration_path": Path("does-not-exist-calibration.json"),
        "demo_cache_dir": Path("does-not-exist-demo-cache"),
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _encode_meta(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _av_meta(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "session_id": str(uuid4()),
        "source": "youtube",
        "video_id": "dQw4w9WgXcQ",
        "timestamp_sec": 4.0,
        "window_sec": 2.0,
        "priority": "normal",
        "is_seek": False,
        "is_ad": False,
        "playback_rate": 1.0,
    }
    payload.update(overrides)
    return payload


def _tr_meta(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "session_id": str(uuid4()),
        "source": "youtube",
        "video_id": "dQw4w9WgXcQ",
        "chunk_start_sec": 0.0,
        "chunk_end_sec": 8.0,
        "overlap_sec": 2.0,
        "is_ad": False,
    }
    payload.update(overrides)
    return payload


class _FakeMediaDecoder:
    """In-memory stub implementing the chunk decode methods used by chunks.py."""

    def __init__(self) -> None:
        self.av_calls = 0
        self.tr_calls = 0

    async def decode_uploaded_av_chunk(
        self,
        tmp_dir: Path,
        chunk_path: Path,
        *,
        window_sec: float = 2.0,
    ) -> tuple[bytes, bytes, bool]:
        _ = (tmp_dir, chunk_path, window_sec)
        self.av_calls += 1
        rgb = b"\x00" * (16 * 224 * 224 * 3)
        pcm = b"\x00" * 32_000
        return rgb, pcm, True

    async def decode_uploaded_audio_chunk(
        self,
        tmp_dir: Path,
        chunk_path: Path,
        *,
        duration_sec: float = 8.0,
    ) -> bytes:
        _ = (tmp_dir, chunk_path, duration_sec)
        self.tr_calls += 1
        return b"\x00" * 32_000


def _fake_public_dns(_host: str, port: int) -> list[Any]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("142.250.190.14", port))]


# ---------------------------------------------------------------------------
# 1. BodySizeLimitMiddleware per-path caps
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_body_size_limit_regular_json_rejects_over_16kb() -> None:
    app = create_app(_make_settings(), media_decoder=_FakeMediaDecoder())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client,
    ):
        oversized = b'{"url":"https://example.com/' + b"a" * 17_000 + b'"}'
        resp = await client.post(
            "/api/v1/url/check",
            content=oversized,
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 413
        assert resp.json()["error_code"] == "PAYLOAD_TOO_LARGE"


@pytest.mark.asyncio
async def test_body_size_limit_av_chunk_allows_up_to_2mb_and_rejects_over() -> None:
    decoder = _FakeMediaDecoder()
    app = create_app(
        _make_settings(),
        av_engine=MockAVEngine(),
        media_decoder=decoder,
    )
    meta_header = _encode_meta(_av_meta())

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client,
    ):
        # Exactly 2 MB (max_av_chunk_bytes) is allowed.
        exact_2mb = _VALID_MP4_BYTES + b"\x00" * (2_097_152 - len(_VALID_MP4_BYTES))
        resp_ok = await client.post(
            "/api/v1/infer/av-chunk",
            content=exact_2mb,
            headers={
                "Content-Type": "application/octet-stream",
                "X-ChildSafe-Meta": meta_header,
            },
        )
        assert resp_ok.status_code == 200

        # 2 MB + 1 byte is rejected with 413.
        over_2mb = exact_2mb + b"\x00"
        resp_413 = await client.post(
            "/api/v1/infer/av-chunk",
            content=over_2mb,
            headers={
                "Content-Type": "application/octet-stream",
                "X-ChildSafe-Meta": meta_header,
            },
        )
        assert resp_413.status_code == 413
        assert resp_413.json()["error_code"] == "PAYLOAD_TOO_LARGE"


@pytest.mark.asyncio
async def test_body_size_limit_transcript_chunk_rejects_over_1mb() -> None:
    app = create_app(
        _make_settings(),
        transcript_engine=MockTranscriptEngine(),
        media_decoder=_FakeMediaDecoder(),
    )
    meta_header = _encode_meta(_tr_meta())

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client,
    ):
        over_1mb = _VALID_WAV_BYTES + b"\x00" * (1_048_576 - len(_VALID_WAV_BYTES) + 1)
        resp = await client.post(
            "/api/v1/infer/transcript-chunk",
            content=over_1mb,
            headers={
                "Content-Type": "application/octet-stream",
                "X-ChildSafe-Meta": meta_header,
            },
        )
        assert resp.status_code == 413
        assert resp.json()["error_code"] == "PAYLOAD_TOO_LARGE"


# ---------------------------------------------------------------------------
# 2. Modal chunk endpoints (/api/v1/infer/av-chunk & /api/v1/infer/transcript-chunk)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("endpoint", "body", "meta"),
    [
        ("/api/v1/infer/av-chunk", _VALID_MP4_BYTES, _av_meta()),
        ("/api/v1/infer/transcript-chunk", _VALID_WAV_BYTES, _tr_meta()),
    ],
)
async def test_chunk_endpoints_require_demo_code_when_configured(
    endpoint: str,
    body: bytes,
    meta: dict[str, Any],
) -> None:
    app = create_app(
        _make_settings(demo_access_code=SecretStr("secret-demo-code")),
        av_engine=MockAVEngine(),
        transcript_engine=MockTranscriptEngine(),
        media_decoder=_FakeMediaDecoder(),
    )
    base_headers = {
        "Content-Type": "application/octet-stream",
        "X-ChildSafe-Meta": _encode_meta(meta),
    }

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client,
    ):
        resp_missing = await client.post(endpoint, content=body, headers=base_headers)
        assert resp_missing.status_code == 403
        assert resp_missing.json()["error_code"] == "INVALID_DEMO_CODE"

        resp_wrong = await client.post(
            endpoint,
            content=body,
            headers={**base_headers, "X-Demo-Code": "wrong-code"},
        )
        assert resp_wrong.status_code == 403
        assert resp_wrong.json()["error_code"] == "INVALID_DEMO_CODE"

        resp_ok = await client.post(
            endpoint,
            content=body,
            headers={**base_headers, "X-Demo-Code": "secret-demo-code"},
        )
        assert resp_ok.status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_header",
    [
        None,
        "",
        "not!valid!base64url",
        base64.urlsafe_b64encode(b"not-json").decode("ascii"),
        base64.urlsafe_b64encode(b"[1,2,3]").decode("ascii"),
        "a" * 4097,
    ],
)
async def test_chunk_endpoints_reject_missing_malformed_or_oversized_meta_header(
    bad_header: str | None,
) -> None:
    decoder = _FakeMediaDecoder()
    app = create_app(_make_settings(), media_decoder=decoder)
    headers = {"Content-Type": "application/octet-stream"}
    if bad_header is not None:
        headers["X-ChildSafe-Meta"] = bad_header

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client,
    ):
        resp_av = await client.post(
            "/api/v1/infer/av-chunk",
            content=_VALID_MP4_BYTES,
            headers=headers,
        )
        resp_tr = await client.post(
            "/api/v1/infer/transcript-chunk",
            content=_VALID_WAV_BYTES,
            headers=headers,
        )
        assert resp_av.status_code == 422
        assert resp_av.json()["error_code"] == "VALIDATION_ERROR"
        assert resp_tr.status_code == 422
        assert resp_tr.json()["error_code"] == "VALIDATION_ERROR"
        assert decoder.av_calls == 0
        assert decoder.tr_calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_meta",
    [
        _av_meta(video_id="short"),
        _av_meta(window_sec=3.0),
    ],
)
async def test_av_chunk_rejects_invalid_metadata_fields(bad_meta: dict[str, Any]) -> None:
    decoder = _FakeMediaDecoder()
    app = create_app(_make_settings(), media_decoder=decoder)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client,
    ):
        resp = await client.post(
            "/api/v1/infer/av-chunk",
            content=_VALID_MP4_BYTES,
            headers={
                "Content-Type": "application/octet-stream",
                "X-ChildSafe-Meta": _encode_meta(bad_meta),
            },
        )
        assert resp.status_code == 422
        assert resp.json()["error_code"] == "VALIDATION_ERROR"
        assert decoder.av_calls == 0


@pytest.mark.asyncio
async def test_chunk_endpoints_reject_empty_body() -> None:
    decoder = _FakeMediaDecoder()
    app = create_app(_make_settings(), media_decoder=decoder)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client,
    ):
        resp_av = await client.post(
            "/api/v1/infer/av-chunk",
            content=b"",
            headers={
                "Content-Type": "application/octet-stream",
                "X-ChildSafe-Meta": _encode_meta(_av_meta()),
            },
        )
        resp_tr = await client.post(
            "/api/v1/infer/transcript-chunk",
            content=b"",
            headers={
                "Content-Type": "application/octet-stream",
                "X-ChildSafe-Meta": _encode_meta(_tr_meta()),
            },
        )
        assert resp_av.status_code == 400
        assert resp_av.json()["error_code"] == "EMPTY_CHUNK"
        assert resp_tr.status_code == 400
        assert resp_tr.json()["error_code"] == "EMPTY_CHUNK"
        assert decoder.av_calls == 0
        assert decoder.tr_calls == 0


@pytest.mark.asyncio
async def test_chunk_endpoints_reject_invalid_magic_bytes_without_calling_decoder() -> None:
    decoder = _FakeMediaDecoder()
    app = create_app(_make_settings(), media_decoder=decoder)
    garbage = b"NOT_A_MEDIA_FILE" * 8

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client,
    ):
        resp_av = await client.post(
            "/api/v1/infer/av-chunk",
            content=garbage,
            headers={
                "Content-Type": "application/octet-stream",
                "X-ChildSafe-Meta": _encode_meta(_av_meta()),
            },
        )
        resp_tr = await client.post(
            "/api/v1/infer/transcript-chunk",
            content=garbage,
            headers={
                "Content-Type": "application/octet-stream",
                "X-ChildSafe-Meta": _encode_meta(_tr_meta()),
            },
        )
        assert resp_av.status_code == 400
        assert resp_av.json()["error_code"] == "INVALID_MEDIA_FORMAT"
        assert resp_tr.status_code == 400
        assert resp_tr.json()["error_code"] == "INVALID_MEDIA_FORMAT"
        assert decoder.av_calls == 0
        assert decoder.tr_calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("av_payload", [_VALID_MP4_BYTES, _VALID_WEBM_BYTES])
async def test_valid_chunks_succeed_even_with_demo_only_mode_true(av_payload: bytes) -> None:
    decoder = _FakeMediaDecoder()
    app = create_app(
        _make_settings(demo_only_mode=True),
        av_engine=MockAVEngine(),
        transcript_engine=MockTranscriptEngine(),
        media_decoder=decoder,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client,
    ):
        av_resp = await client.post(
            "/api/v1/infer/av-chunk",
            content=av_payload,
            headers={
                "Content-Type": "application/octet-stream",
                "X-ChildSafe-Meta": _encode_meta(_av_meta()),
            },
        )
        assert av_resp.status_code == 200
        parsed_av = AVInferResponse.model_validate(av_resp.json())
        assert parsed_av.video_id == "dQw4w9WgXcQ"
        assert decoder.av_calls == 1

        tr_resp = await client.post(
            "/api/v1/infer/transcript-chunk",
            content=_VALID_WAV_BYTES,
            headers={
                "Content-Type": "application/octet-stream",
                "X-ChildSafe-Meta": _encode_meta(_tr_meta()),
            },
        )
        assert tr_resp.status_code == 200
        parsed_tr = TranscriptInferResponse.model_validate(tr_resp.json())
        assert parsed_tr.video_id == "dQw4w9WgXcQ"
        assert decoder.tr_calls == 1


@pytest.mark.asyncio
async def test_chunk_endpoints_return_503_when_media_decoder_unavailable() -> None:
    app = create_app(
        _make_settings(),
        av_engine=MockAVEngine(),
        transcript_engine=MockTranscriptEngine(),
        media_decoder=None,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client,
    ):
        resp_av = await client.post(
            "/api/v1/infer/av-chunk",
            content=_VALID_MP4_BYTES,
            headers={
                "Content-Type": "application/octet-stream",
                "X-ChildSafe-Meta": _encode_meta(_av_meta()),
            },
        )
        resp_tr = await client.post(
            "/api/v1/infer/transcript-chunk",
            content=_VALID_WAV_BYTES,
            headers={
                "Content-Type": "application/octet-stream",
                "X-ChildSafe-Meta": _encode_meta(_tr_meta()),
            },
        )
        assert resp_av.status_code == 503
        assert resp_av.json()["error_code"] == "MEDIA_DECODER_UNAVAILABLE"
        assert resp_tr.status_code == 503
        assert resp_tr.json()["error_code"] == "MEDIA_DECODER_UNAVAILABLE"


# ---------------------------------------------------------------------------
# 3. Local Helper (scripts/local_helper.py)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1", "[::1]"])
def test_validate_loopback_host_accepts_loopback(host: str) -> None:
    assert local_helper.validate_loopback_host(host) in {"127.0.0.1", "localhost", "::1"}


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "example.com"])  # noqa: S104
def test_validate_loopback_host_rejects_non_loopback(host: str) -> None:
    with pytest.raises(ValueError, match="non-loopback"):
        local_helper.validate_loopback_host(host)


@pytest.mark.parametrize(
    ("raw_url", "expected"),
    [
        ("https://demo.modal.run", "https://demo.modal.run"),
        ("https://abc.trycloudflare.com", "https://abc.trycloudflare.com"),
        ("http://127.0.0.1:8000", "http://127.0.0.1:8000"),
    ],
)
def test_validate_modal_url_accepts_allowed_urls(raw_url: str, expected: str) -> None:
    assert local_helper.validate_modal_url(raw_url) == expected


@pytest.mark.parametrize(
    "raw_url",
    [
        "http://evil.com",
        "https://user:pass@demo.modal.run",
        "https://demo.modal.run/extra",
    ],
)
def test_validate_modal_url_rejects_unsafe_urls(raw_url: str) -> None:
    with pytest.raises(ValueError):
        local_helper.validate_modal_url(raw_url)


def test_build_ffmpeg_commands_are_hardened_list_argv() -> None:
    av_cmd = local_helper.build_av_chunk_ffmpeg_cmd(
        _FAKE_CDN_URL,
        start_sec=6.0,
        out_path="out.mp4",
        duration_sec=2.0,
    )
    assert isinstance(av_cmd, list)
    assert av_cmd[av_cmd.index("-protocol_whitelist") + 1] == "https,tls,tcp"
    assert av_cmd[av_cmd.index("-tls_verify") + 1] == "1"
    assert av_cmd[av_cmd.index("-reconnect") + 1] == "0"
    assert av_cmd[av_cmd.index("-t") + 1] == "2.000"
    assert all(not any(ch in arg for ch in (";", "|", "`")) for arg in av_cmd)

    tr_cmd = local_helper.build_tr_chunk_ffmpeg_cmd(
        _FAKE_CDN_URL,
        start_sec=0.0,
        end_sec=25.0,  # should be clamped to 10.000
        out_path="out.wav",
    )
    assert isinstance(tr_cmd, list)
    assert tr_cmd[tr_cmd.index("-protocol_whitelist") + 1] == "https,tls,tcp"
    assert tr_cmd[tr_cmd.index("-tls_verify") + 1] == "1"
    assert tr_cmd[tr_cmd.index("-reconnect") + 1] == "0"
    assert tr_cmd[tr_cmd.index("-t") + 1] == "10.000"
    assert all(not any(ch in arg for ch in (";", "|", "`")) for arg in tr_cmd)


@pytest.mark.asyncio
async def test_local_helper_rejects_non_loopback_host_header() -> None:
    transport = httpx.MockTransport(lambda _req: httpx.Response(200, json={"status": "ok"}))
    app = local_helper.create_helper_app("https://demo.modal.run", transport=transport)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client,
    ):
        resp = await client.get("/healthz", headers={"Host": "evil.example.com"})
        assert resp.status_code == 403
        assert resp.json()["error_code"] == "FORBIDDEN_HOST"


@pytest.mark.asyncio
async def test_local_helper_healthz_and_readyz_proxy() -> None:
    seen_headers: list[httpx.Headers] = []

    def _mock_modal(request: httpx.Request) -> httpx.Response:
        seen_headers.append(request.headers)
        if request.url.path == "/readyz":
            return httpx.Response(200, json={"status": "ready", "av": True, "transcript": True})
        return httpx.Response(404, json={"error_code": "NOT_FOUND"})

    app = local_helper.create_helper_app(
        "https://demo.modal.run",
        demo_code="helper-demo-secret",
        transport=httpx.MockTransport(_mock_modal),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client,
    ):
        health_resp = await client.get("/healthz")
        assert health_resp.status_code == 200
        assert health_resp.json() == {"status": "ok", "mode": "local_helper"}

        ready_resp = await client.get("/readyz")
        assert ready_resp.status_code == 200
        assert ready_resp.json() == {"status": "ready", "av": True, "transcript": True}
        assert len(seen_headers) == 1
        assert seen_headers[0].get("x-demo-code") == "helper-demo-secret"


@pytest.mark.asyncio
async def test_local_helper_forwards_av_and_transcript_chunks_transparently(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_requests: list[tuple[str, bytes, dict[str, str]]] = []
    expected_av = {"source": "youtube", "video_id": "dQw4w9WgXcQ", "action": "allow", "ok": True}
    expected_tr = {"source": "youtube", "video_id": "dQw4w9WgXcQ", "action": "allow", "ok": True}

    def _mock_modal(request: httpx.Request) -> httpx.Response:
        captured_requests.append(
            (
                request.url.path,
                request.content,
                {k.lower(): v for k, v in request.headers.items()},
            )
        )
        if request.url.path == "/api/v1/infer/av-chunk":
            return httpx.Response(200, json=expected_av)
        if request.url.path == "/api/v1/infer/transcript-chunk":
            return httpx.Response(200, json=expected_tr)
        return httpx.Response(404)

    def _fake_ytdlp(watch_url: str, timeout_sec: float) -> dict[str, Any]:
        _ = (watch_url, timeout_sec)
        return {
            "is_live": False,
            "age_limit": 0,
            "duration": 120,
            "url": _FAKE_CDN_URL,
        }

    async def _fake_ffmpeg(
        cmd: list[str],
        out_path: Path,
        *,
        max_bytes: int,
        timeout_sec: float,
    ) -> bytes:
        _ = (out_path, max_bytes, timeout_sec)
        return _VALID_WAV_BYTES if "wav" in cmd else _VALID_MP4_BYTES

    monkeypatch.setattr(local_helper, "_extract_ytdlp_info_sync", _fake_ytdlp)
    monkeypatch.setattr(local_helper, "_run_ffmpeg_to_bytes", _fake_ffmpeg)

    app = local_helper.create_helper_app(
        "https://demo.modal.run",
        demo_code="forward-secret-123",
        transport=httpx.MockTransport(_mock_modal),
        dns_resolver=_fake_public_dns,
    )

    av_payload = _av_meta()
    tr_payload = _tr_meta()

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client,
    ):
        av_resp = await client.post("/api/v1/infer/av", json=av_payload)
        assert av_resp.status_code == 200
        assert av_resp.json() == expected_av

        tr_resp = await client.post("/api/v1/infer/transcript", json=tr_payload)
        assert tr_resp.status_code == 200
        assert tr_resp.json() == expected_tr

    assert len(captured_requests) == 2

    av_path, av_body, av_headers = captured_requests[0]
    assert av_path == "/api/v1/infer/av-chunk"
    assert av_body == _VALID_MP4_BYTES
    assert av_headers["x-demo-code"] == "forward-secret-123"
    assert av_headers["content-type"] == "application/octet-stream"
    decoded_av_meta = json.loads(
        base64.urlsafe_b64decode(av_headers["x-childsafe-meta"] + "===")
    )
    assert decoded_av_meta["video_id"] == av_payload["video_id"]
    assert decoded_av_meta["session_id"] == av_payload["session_id"]

    tr_path, tr_body, tr_headers = captured_requests[1]
    assert tr_path == "/api/v1/infer/transcript-chunk"
    assert tr_body == _VALID_WAV_BYTES
    assert tr_headers["x-demo-code"] == "forward-secret-123"
    assert tr_headers["content-type"] == "application/octet-stream"
    decoded_tr_meta = json.loads(
        base64.urlsafe_b64decode(tr_headers["x-childsafe-meta"] + "===")
    )
    assert decoded_tr_meta["video_id"] == tr_payload["video_id"]
    assert decoded_tr_meta["session_id"] == tr_payload["session_id"]


def test_build_av_chunk_ffmpeg_cmd_uses_optional_audio_map() -> None:
    audio_url = "https://rr2---sn-test.googlevideo.com/videoplayback?id=audio123"
    cmd = local_helper.build_av_chunk_ffmpeg_cmd(
        _FAKE_CDN_URL,
        start_sec=2.0,
        out_path="out.mp4",
        audio_url=audio_url,
    )
    assert "1:a:0?" in cmd
    assert "1:a:0" not in cmd


def test_extract_stream_urls_prefers_muxed_360p_over_separate_240p() -> None:
    muxed_url = "https://rr1---sn-test.googlevideo.com/videoplayback?itag=18"
    video_240_url = "https://rr1---sn-test.googlevideo.com/videoplayback?itag=133"
    audio_only_url = "https://rr1---sn-test.googlevideo.com/videoplayback?itag=140"
    info = {
        "formats": [
            {
                "url": video_240_url,
                "vcodec": "avc1.4d4015",
                "acodec": "none",
                "height": 240,
            },
            {
                "url": audio_only_url,
                "vcodec": "none",
                "acodec": "mp4a.40.2",
                "abr": 128,
            },
            {
                "url": muxed_url,
                "vcodec": "avc1.42001E",
                "acodec": "mp4a.40.2",
                "height": 360,
            },
        ]
    }
    video_url, audio_url = local_helper._extract_stream_urls_from_info(
        info,
        dns_resolver=_fake_public_dns,
    )
    assert (video_url, audio_url) == (muxed_url, muxed_url)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("HTTP error 403 Forbidden", True),
        ("Server returned 404 Not Found", True),
        ("Stream URL expired", True),
        ("Connection reset by peer", True),
        ("Invalid argument", False),
    ],
)
def test_is_retryable_stream_error(message: str, expected: bool) -> None:
    assert local_helper._is_retryable_stream_error(message) is expected


@pytest.mark.asyncio
async def test_session_reset_proxies_and_preserves_stream_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ytdlp_calls = 0
    seen_paths: list[str] = []

    def _mock_modal(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        if request.url.path == "/api/v1/session/reset":
            return httpx.Response(200, json={"reset": True})
        if request.url.path == "/api/v1/infer/av-chunk":
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404)

    def _fake_ytdlp(watch_url: str, timeout_sec: float) -> dict[str, Any]:
        nonlocal ytdlp_calls
        _ = (watch_url, timeout_sec)
        ytdlp_calls += 1
        return {"is_live": False, "age_limit": 0, "duration": 120, "url": _FAKE_CDN_URL}

    async def _fake_ffmpeg(
        cmd: list[str],
        out_path: Path,
        *,
        max_bytes: int,
        timeout_sec: float,
    ) -> bytes:
        _ = (cmd, out_path, max_bytes, timeout_sec)
        return _VALID_MP4_BYTES

    monkeypatch.setattr(local_helper, "_extract_ytdlp_info_sync", _fake_ytdlp)
    monkeypatch.setattr(local_helper, "_run_ffmpeg_to_bytes", _fake_ffmpeg)

    app = local_helper.create_helper_app(
        "https://demo.modal.run",
        transport=httpx.MockTransport(_mock_modal),
        dns_resolver=_fake_public_dns,
    )
    payload = _av_meta()

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client,
    ):
        assert (await client.post("/api/v1/infer/av", json=payload)).status_code == 200
        assert ytdlp_calls == 1

        reset_resp = await client.post(
            "/api/v1/session/reset",
            json={"session_id": payload["session_id"]},
        )
        assert reset_resp.status_code == 200
        assert reset_resp.json() == {"reset": True}

        assert (
            await client.post("/api/v1/infer/av", json={**payload, "timestamp_sec": 6.0})
        ).status_code == 200
        assert ytdlp_calls == 1

    assert seen_paths == [
        "/api/v1/infer/av-chunk",
        "/api/v1/session/reset",
        "/api/v1/infer/av-chunk",
    ]


@pytest.mark.asyncio
async def test_incoming_demo_code_overrides_startup_demo_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_demo_codes: list[tuple[str, str | None]] = []

    def _mock_modal(request: httpx.Request) -> httpx.Response:
        seen_demo_codes.append((request.url.path, request.headers.get("x-demo-code")))
        return httpx.Response(200, json={"ok": True})

    def _fake_ytdlp(watch_url: str, timeout_sec: float) -> dict[str, Any]:
        _ = (watch_url, timeout_sec)
        return {"is_live": False, "age_limit": 0, "duration": 120, "url": _FAKE_CDN_URL}

    async def _fake_ffmpeg(
        cmd: list[str],
        out_path: Path,
        *,
        max_bytes: int,
        timeout_sec: float,
    ) -> bytes:
        _ = (cmd, out_path, max_bytes, timeout_sec)
        return _VALID_MP4_BYTES

    monkeypatch.setattr(local_helper, "_extract_ytdlp_info_sync", _fake_ytdlp)
    monkeypatch.setattr(local_helper, "_run_ffmpeg_to_bytes", _fake_ffmpeg)

    app = local_helper.create_helper_app(
        "https://demo.modal.run",
        demo_code="startup-code",
        transport=httpx.MockTransport(_mock_modal),
        dns_resolver=_fake_public_dns,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client,
    ):
        assert (
            await client.get("/readyz", headers={"X-Demo-Code": "override-code"})
        ).status_code == 200
        assert (
            await client.post(
                "/api/v1/infer/av",
                json=_av_meta(),
                headers={"X-Demo-Code": "override-av-code"},
            )
        ).status_code == 200

    assert seen_demo_codes == [
        ("/readyz", "override-code"),
        ("/api/v1/infer/av-chunk", "override-av-code"),
    ]


def test_local_media_buffer_lru_eviction_cleanup_and_validation() -> None:
    buf = local_helper._LocalMediaBuffer(max_videos=3)
    buf_dir = buf.directory
    assert buf_dir.is_dir()

    video_ids = ["aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc", "ddddddddddd"]
    paths: list[Path] = []
    for vid in video_ids:
        file_path = buf_dir / f"{vid}.mp4"
        file_path.write_bytes(_VALID_MP4_BYTES)
        paths.append(file_path)
        buf.put(vid, file_path)

    # Inserting 4th video evicts the oldest and deletes its file on disk.
    assert not paths[0].exists()
    assert buf.get(video_ids[0]) is None
    for vid, path in zip(video_ids[1:], paths[1:], strict=True):
        assert path.exists()
        assert buf.get(vid) == path

    with pytest.raises(ValueError, match="Invalid video_id"):
        buf.put("../evil", buf_dir / "evil.mp4")

    buf.cleanup()
    assert not buf_dir.exists()


def test_build_av_chunk_ffmpeg_cmd_local_stream_copy() -> None:
    cmd = local_helper.build_av_chunk_ffmpeg_cmd(
        "local_video.mp4",
        start_sec=4.0,
        out_path="out.mp4",
        duration_sec=2.0,
        is_local=True,
        stream_copy=True,
    )
    assert cmd[cmd.index("-protocol_whitelist") + 1] == "file"
    assert cmd[cmd.index("-c") + 1] == "copy"
    assert "-tls_verify" not in cmd
    assert "-reconnect" not in cmd
    assert "libx264" not in cmd


def test_build_tr_chunk_ffmpeg_cmd_local() -> None:
    cmd = local_helper.build_tr_chunk_ffmpeg_cmd(
        "local_video.mp4",
        start_sec=0.0,
        end_sec=8.0,
        out_path="out.wav",
        is_local=True,
    )
    assert cmd[cmd.index("-protocol_whitelist") + 1] == "file"
    assert "-tls_verify" not in cmd
    assert "-reconnect" not in cmd


@pytest.mark.asyncio
async def test_local_helper_av_falls_back_to_remote_when_buffer_download_returns_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    download_calls = 0
    ytdlp_calls = 0
    seen_ffmpeg_cmds: list[list[str]] = []

    def _fake_download(
        watch_url: str,
        out_dir: Path,
        video_id: str,
        *,
        max_bytes: int,
        timeout_sec: float,
    ) -> Path | None:
        nonlocal download_calls
        _ = (watch_url, out_dir, video_id, max_bytes, timeout_sec)
        download_calls += 1
        return None

    def _fake_ytdlp(watch_url: str, timeout_sec: float) -> dict[str, Any]:
        nonlocal ytdlp_calls
        _ = (watch_url, timeout_sec)
        ytdlp_calls += 1
        return {"is_live": False, "age_limit": 0, "duration": 120, "url": _FAKE_CDN_URL}

    async def _fake_ffmpeg(
        cmd: list[str],
        out_path: Path,
        *,
        max_bytes: int,
        timeout_sec: float,
    ) -> bytes:
        _ = (out_path, max_bytes, timeout_sec)
        seen_ffmpeg_cmds.append(cmd)
        return _VALID_MP4_BYTES

    def _mock_modal(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/infer/av-chunk":
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404)

    monkeypatch.setattr(local_helper, "_download_video_to_buffer_sync", _fake_download)
    monkeypatch.setattr(local_helper, "_extract_ytdlp_info_sync", _fake_ytdlp)
    monkeypatch.setattr(local_helper, "_run_ffmpeg_to_bytes", _fake_ffmpeg)

    app = local_helper.create_helper_app(
        "https://demo.modal.run",
        transport=httpx.MockTransport(_mock_modal),
        dns_resolver=_fake_public_dns,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client,
    ):
        resp = await client.post("/api/v1/infer/av", json=_av_meta())
        assert resp.status_code == 200
        assert resp.json() == {"ok": True}

    assert download_calls == 0
    assert ytdlp_calls == 1
    assert len(seen_ffmpeg_cmds) == 1
    cmd = seen_ffmpeg_cmds[0]
    assert cmd[cmd.index("-protocol_whitelist") + 1] == "https,tls,tcp"
    assert cmd[cmd.index("-tls_verify") + 1] == "1"
    assert _FAKE_CDN_URL in cmd


@pytest.mark.asyncio
async def test_download_muxed_stream_async_rejects_oversized_content_length(
    tmp_path: Path,
) -> None:
    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Length": "4096"},
            content=b"\x00" * 16,
        )

    result = await local_helper._download_muxed_stream_async(
        _FAKE_CDN_URL,
        tmp_path,
        "dQw4w9WgXcQ",
        max_bytes=1024,
        transport=httpx.MockTransport(_handler),
        dns_resolver=_fake_public_dns,
    )
    assert result is None
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_download_muxed_stream_async_blocks_ssrf_redirect(
    tmp_path: Path,
) -> None:
    def _ssrf_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            302,
            headers={"Location": "https://127.0.0.1/secret"},
        )

    blocked = await local_helper._download_muxed_stream_async(
        _FAKE_CDN_URL,
        tmp_path,
        "dQw4w9WgXcQ",
        max_bytes=1024,
        transport=httpx.MockTransport(_ssrf_handler),
        dns_resolver=_fake_public_dns,
    )
    assert blocked is None
    assert list(tmp_path.iterdir()) == []

    redirected_url = "https://rr2---sn-test.googlevideo.com/videoplayback?id=ok"
    seen_urls: list[str] = []

    def _valid_redirect_handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if len(seen_urls) == 1:
            return httpx.Response(302, headers={"Location": redirected_url})
        return httpx.Response(200, content=_VALID_MP4_BYTES)

    ok_path = await local_helper._download_muxed_stream_async(
        _FAKE_CDN_URL,
        tmp_path,
        "dQw4w9WgXcQ",
        max_bytes=1024,
        transport=httpx.MockTransport(_valid_redirect_handler),
        dns_resolver=_fake_public_dns,
    )
    assert seen_urls == [_FAKE_CDN_URL, redirected_url]
    assert ok_path == tmp_path / "dQw4w9WgXcQ.mp4"
    assert ok_path.read_bytes() == _VALID_MP4_BYTES
    assert not (tmp_path / "dQw4w9WgXcQ.mp4.part").exists()


@pytest.mark.asyncio
async def test_local_result_cache_hits_with_quantized_key_and_skips_ads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ffmpeg_calls = 0
    modal_calls = 0

    def _fake_ytdlp(watch_url: str, timeout_sec: float) -> dict[str, Any]:
        _ = (watch_url, timeout_sec)
        return {"is_live": False, "age_limit": 0, "duration": 120, "url": _FAKE_CDN_URL}

    async def _fake_ffmpeg(
        cmd: list[str],
        out_path: Path,
        *,
        max_bytes: int,
        timeout_sec: float,
    ) -> bytes:
        nonlocal ffmpeg_calls
        _ = (cmd, out_path, max_bytes, timeout_sec)
        ffmpeg_calls += 1
        return _VALID_MP4_BYTES

    def _mock_modal(request: httpx.Request) -> httpx.Response:
        nonlocal modal_calls
        if request.url.path == "/api/v1/infer/av-chunk":
            modal_calls += 1
            return httpx.Response(200, json={"ok": True, "cache_hit": False})
        return httpx.Response(404)

    monkeypatch.setattr(local_helper, "_extract_ytdlp_info_sync", _fake_ytdlp)
    monkeypatch.setattr(local_helper, "_run_ffmpeg_to_bytes", _fake_ffmpeg)

    app = local_helper.create_helper_app(
        "https://demo.modal.run",
        transport=httpx.MockTransport(_mock_modal),
        dns_resolver=_fake_public_dns,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client,
    ):
        r1 = await client.post("/api/v1/infer/av", json=_av_meta(timestamp_sec=0.1))
        assert r1.status_code == 200
        assert r1.json()["cache_hit"] is False
        assert (ffmpeg_calls, modal_calls) == (1, 1)

        r2 = await client.post("/api/v1/infer/av", json=_av_meta(timestamp_sec=1.9))
        assert r2.status_code == 200
        assert r2.json()["cache_hit"] is True
        assert (ffmpeg_calls, modal_calls) == (1, 1)

        # is_ad=True must bypass existing cache and must not populate cache.
        r_ad_bypass = await client.post(
            "/api/v1/infer/av", json=_av_meta(timestamp_sec=0.1, is_ad=True)
        )
        assert r_ad_bypass.status_code == 200
        assert (ffmpeg_calls, modal_calls) == (2, 2)

        r_ad_new = await client.post(
            "/api/v1/infer/av", json=_av_meta(timestamp_sec=4.0, is_ad=True)
        )
        assert r_ad_new.status_code == 200
        assert (ffmpeg_calls, modal_calls) == (3, 3)

        r_after_ad = await client.post(
            "/api/v1/infer/av", json=_av_meta(timestamp_sec=4.5, is_ad=False)
        )
        assert r_after_ad.status_code == 200
        assert r_after_ad.json()["cache_hit"] is False
        assert (ffmpeg_calls, modal_calls) == (4, 4)


def test_build_av_chunk_ffmpeg_cmd_local_fast_bilinear() -> None:
    cmd = local_helper.build_av_chunk_ffmpeg_cmd(
        "local_video.mp4",
        start_sec=4.0,
        out_path="out.mp4",
        duration_sec=2.0,
        is_local=True,
        stream_copy=False,
    )
    assert cmd[cmd.index("-protocol_whitelist") + 1] == "file"
    assert "scale=224:224:flags=bilinear" in cmd
    assert cmd[cmd.index("-threads") + 1] == "2"


def test_ffmpeg_cmds_include_sanitized_user_agent_on_remote_only() -> None:
    av_remote = local_helper.build_av_chunk_ffmpeg_cmd(
        _FAKE_CDN_URL,
        start_sec=4.0,
        out_path="out.mp4",
        is_local=False,
        user_agent="Mozilla/5.0\r\nEvil: 1",
    )
    av_ua_idx = av_remote.index("-user_agent")
    assert av_ua_idx < av_remote.index("-i")
    assert av_remote[av_ua_idx + 1] == "Mozilla/5.0Evil: 1"
    assert "\r" not in av_remote[av_ua_idx + 1]
    assert "\n" not in av_remote[av_ua_idx + 1]

    av_local = local_helper.build_av_chunk_ffmpeg_cmd(
        "local_video.mp4",
        start_sec=4.0,
        out_path="out.mp4",
        is_local=True,
        user_agent="Mozilla/5.0\r\nEvil: 1",
    )
    assert "-user_agent" not in av_local

    tr_remote = local_helper.build_tr_chunk_ffmpeg_cmd(
        _FAKE_CDN_URL,
        start_sec=0.0,
        end_sec=8.0,
        out_path="out.wav",
        is_local=False,
        user_agent="Mozilla/5.0",
    )
    tr_ua_idx = tr_remote.index("-user_agent")
    assert tr_ua_idx < tr_remote.index("-i")
    assert tr_remote[tr_ua_idx + 1] == "Mozilla/5.0"

    tr_local = local_helper.build_tr_chunk_ffmpeg_cmd(
        "local_video.mp4",
        start_sec=0.0,
        end_sec=8.0,
        out_path="out.wav",
        is_local=True,
        user_agent="Mozilla/5.0",
    )
    assert "-user_agent" not in tr_local


@pytest.mark.asyncio
async def test_local_helper_single_flight_deduplicates_concurrent_prepare_and_av(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ytdlp_calls = 0
    ffmpeg_calls = 0

    def _fake_ytdlp(watch_url: str, timeout_sec: float) -> dict[str, Any]:
        nonlocal ytdlp_calls
        _ = (watch_url, timeout_sec)
        ytdlp_calls += 1
        time.sleep(0.05)
        return {"is_live": False, "age_limit": 0, "duration": 120, "url": _FAKE_CDN_URL}

    async def _fake_ffmpeg(
        cmd: list[str],
        out_path: Path,
        *,
        max_bytes: int,
        timeout_sec: float,
    ) -> bytes:
        nonlocal ffmpeg_calls
        _ = (cmd, out_path, max_bytes, timeout_sec)
        ffmpeg_calls += 1
        await asyncio.sleep(0.05)
        return _VALID_MP4_BYTES

    async def _noop_prefetch(*_args: Any, **_kwargs: Any) -> Path | None:
        return None

    def _mock_modal(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/infer/av-chunk":
            return httpx.Response(200, json={"ok": True, "cache_hit": False})
        return httpx.Response(404)

    monkeypatch.setattr(local_helper, "_extract_ytdlp_info_sync", _fake_ytdlp)
    monkeypatch.setattr(local_helper, "_run_ffmpeg_to_bytes", _fake_ffmpeg)
    monkeypatch.setattr(local_helper, "_download_muxed_stream_async", _noop_prefetch)

    app = local_helper.create_helper_app(
        "https://demo.modal.run",
        transport=httpx.MockTransport(_mock_modal),
        dns_resolver=_fake_public_dns,
    )
    video_id = "dQw4w9WgXcQ"

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client,
    ):
        prepare_resps = await asyncio.gather(
            *(
                client.post(
                    "/api/v1/video/prepare",
                    json={"session_id": str(uuid4()), "source": "youtube", "video_id": video_id},
                )
                for _ in range(3)
            )
        )
        assert all(r.status_code == 200 for r in prepare_resps)
        assert ytdlp_calls == 1

        av_resps = await asyncio.gather(
            *(
                client.post(
                    "/api/v1/infer/av",
                    json=_av_meta(video_id=video_id, timestamp_sec=4.0),
                )
                for _ in range(3)
            )
        )
        assert all(r.status_code == 200 for r in av_resps)
        assert ffmpeg_calls == 1


# ---------------------------------------------------------------------------
# 4. Safe env-file loading & pythonw.exe-safe rotating file logging
# ---------------------------------------------------------------------------


def test_load_env_file_safe_loads_allowlisted_keys_and_ignores_disallowed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in local_helper._ENV_ALLOWLIST:
        monkeypatch.delenv(key, raising=False)
    for key in ("PYTHONPATH", "LD_PRELOAD", "FOO"):
        monkeypatch.delenv(key, raising=False)
    orig_path = os.environ.get("PATH")

    env_file = tmp_path / "helper.env"
    env_file.write_bytes(
        (
            "CHILDSAFE_MODAL_URL=https://test-app.modal.run\n"
            "CHILDSAFE_HELPER_PORT=8123\n"
            "CHILDSAFE_DEMO_ACCESS_CODE=demo-secret-123\n"
            "CHILDSAFE_ALLOWED_EXTENSION_ID=abcdefghijklmnopqrstuvwxyzabcdef\n"
            "PYTHONPATH=/tmp/evil\n"
            "LD_PRELOAD=/tmp/evil.so\n"
            "PATH=/tmp/evil-bin\n"
            "FOO=bar\n"
        ).encode("utf-8")
    )

    loaded = local_helper.load_env_file_safe(env_file)
    assert loaded == {
        "CHILDSAFE_MODAL_URL": "https://test-app.modal.run",
        "CHILDSAFE_HELPER_PORT": "8123",
        "CHILDSAFE_DEMO_ACCESS_CODE": "demo-secret-123",
        "CHILDSAFE_ALLOWED_EXTENSION_ID": "abcdefghijklmnopqrstuvwxyzabcdef",
    }
    for key, expected in loaded.items():
        assert os.environ[key] == expected
    assert "PYTHONPATH" not in os.environ
    assert "LD_PRELOAD" not in os.environ
    assert "FOO" not in os.environ
    assert os.environ.get("PATH") == orig_path


def test_load_env_file_safe_does_not_overwrite_existing_env_var(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CHILDSAFE_HELPER_PORT", "9001")
    monkeypatch.delenv("CHILDSAFE_MODAL_URL", raising=False)

    env_file = tmp_path / "helper.env"
    env_file.write_text(
        "CHILDSAFE_HELPER_PORT=8123\nCHILDSAFE_MODAL_URL=https://override.modal.run\n",
        encoding="utf-8",
    )

    loaded = local_helper.load_env_file_safe(env_file)
    assert loaded["CHILDSAFE_HELPER_PORT"] == "8123"
    assert os.environ["CHILDSAFE_HELPER_PORT"] == "9001"
    assert os.environ["CHILDSAFE_MODAL_URL"] == "https://override.modal.run"


def test_load_env_file_safe_handles_bom_crlf_comments_blanks_and_quotes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in local_helper._ENV_ALLOWLIST:
        monkeypatch.delenv(key, raising=False)

    env_file = tmp_path / "helper_win.env"
    content = (
        "\r\n"
        "# comment line\r\n"
        "NOT_A_PAIR\r\n"
        "CHILDSAFE_MODAL_URL=\"https://quoted.modal.run\"\r\n"
        "CHILDSAFE_DEMO_ACCESS_CODE='single-quoted-code'\r\n"
        "  CHILDSAFE_HELPER_PORT = 8088  \r\n"
    )
    env_file.write_bytes(b"\xef\xbb\xbf" + content.encode("utf-8"))

    loaded = local_helper.load_env_file_safe(env_file)
    assert loaded == {
        "CHILDSAFE_MODAL_URL": "https://quoted.modal.run",
        "CHILDSAFE_DEMO_ACCESS_CODE": "single-quoted-code",
        "CHILDSAFE_HELPER_PORT": "8088",
    }
    assert os.environ["CHILDSAFE_MODAL_URL"] == "https://quoted.modal.run"
    assert os.environ["CHILDSAFE_DEMO_ACCESS_CODE"] == "single-quoted-code"
    assert os.environ["CHILDSAFE_HELPER_PORT"] == "8088"


def test_load_env_file_safe_rejects_oversized_file(tmp_path: Path) -> None:
    env_file = tmp_path / "huge.env"
    env_file.write_bytes(b"#" + b"a" * (16 * 1024))
    with pytest.raises(ValueError, match="maximum allowed size"):
        local_helper.load_env_file_safe(env_file)


def test_load_env_file_safe_rejects_symlink(tmp_path: Path) -> None:
    target = tmp_path / "real.env"
    target.write_text("CHILDSAFE_HELPER_PORT=8080\n", encoding="utf-8")
    link = tmp_path / "link.env"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError, match="symlink"):
        local_helper.load_env_file_safe(link)


def test_load_env_file_safe_rejects_symlink_mocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "mocked_link.env"
    target.write_text("CHILDSAFE_HELPER_PORT=8080\n", encoding="utf-8")
    monkeypatch.setattr(Path, "is_symlink", lambda self: self == target)
    with pytest.raises(ValueError, match="symlink"):
        local_helper.load_env_file_safe(target)


def test_load_env_file_safe_rejects_nul_byte(tmp_path: Path) -> None:
    env_file = tmp_path / "nul.env"
    env_file.write_bytes(b"CHILDSAFE_HELPER_PORT=8080\x00\n")
    with pytest.raises(ValueError, match="NUL"):
        local_helper.load_env_file_safe(env_file)


def test_configure_logging_pythonw_none_stdio_writes_rotating_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)

    log_path = tmp_path / "logs" / "helper.log"
    root = logging.getLogger()
    handler: logging.Handler | None = None
    try:
        handler = local_helper._configure_logging(log_path)
        assert isinstance(handler, logging.handlers.RotatingFileHandler)
        assert handler.maxBytes == 2 * 1024 * 1024
        assert handler.backupCount == 2

        test_logger = logging.getLogger("childsafe.test_pythonw")
        test_logger.info("pythonw log smoke test")
        handler.flush()

        text = log_path.read_text(encoding="utf-8")
        assert "pythonw log smoke test" in text
    finally:
        if handler is not None:
            root.removeHandler(handler)
            handler.close()


def test_windows_no_window_kwargs(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess

    expected_flag = int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    monkeypatch.setattr(local_helper.os, "name", "nt")
    assert local_helper._windows_no_window_kwargs() == {"creationflags": expected_flag}

    monkeypatch.setattr(local_helper.os, "name", "posix")
    assert local_helper._windows_no_window_kwargs() == {}


def test_configure_logging_quiets_httpx_and_httpcore(tmp_path: Path) -> None:
    httpx_logger = logging.getLogger("httpx")
    httpcore_logger = logging.getLogger("httpcore")
    orig_httpx_level = httpx_logger.level
    orig_httpcore_level = httpcore_logger.level
    root = logging.getLogger()
    handler: logging.Handler | None = None
    try:
        httpx_logger.setLevel(logging.INFO)
        httpcore_logger.setLevel(logging.INFO)
        handler = local_helper._configure_logging(tmp_path / "quiet.log")
        assert httpx_logger.level == logging.WARNING
        assert httpcore_logger.level == logging.WARNING
    finally:
        httpx_logger.setLevel(orig_httpx_level)
        httpcore_logger.setLevel(orig_httpcore_level)
        if handler is not None:
            root.removeHandler(handler)
            handler.close()


@pytest.mark.parametrize(
    ("info", "audio_fmt", "expected"),
    [
        # Audio track language overrides info["language"].
        ({"language": "en", "title": "Song"}, {"language": "vi-VN"}, ("vi", "metadata")),
        # Fall back to info["language"] when audio track is missing or skipped.
        ({"language": "en_US", "title": "clip chửi cực gắt"}, {"language": "und"}, ("en", "metadata")),
        # Skip "und", "zxx", "mul" and fall through to title fallback.
        ({"language": "zxx", "title": "clip chửi cực gắt"}, {"language": "mul"}, ("vi", "title")),
        # Vietnamese-only title fallback.
        ({"title": "clip chửi cực gắt"}, None, ("vi", "title")),
        # Non-Vietnamese diacritics and English titles must return (None, None).
        ({"title": "Café déjà vu"}, None, (None, None)),
        ({"title": "English Song 2026"}, None, (None, None)),
    ],
)
def test_extract_trusted_video_lang(
    info: dict[str, Any],
    audio_fmt: dict[str, Any] | None,
    expected: tuple[str | None, str | None],
) -> None:
    assert local_helper._extract_trusted_video_lang(info, audio_fmt) == expected


@pytest.mark.parametrize(
    ("lang_source", "expected_header"),
    [
        ("metadata", "metadata"),
        ("title", "title"),
        (None, None),
    ],
)
def test_upstream_headers_lang_source(
    lang_source: str | None,
    expected_header: str | None,
) -> None:
    headers = local_helper._upstream_headers(
        demo_code="secret",
        lang_source=lang_source,
    )
    assert headers.get("X-ChildSafe-Lang-Source") == expected_header


# ---------------------------------------------------------------------------
# 4. YouTube automatic captions JSON3 union helpers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw_url", "expected"),
    [
        ("https://www.youtube.com/api/timedtext?v=kfbiwQ2Hdg8&lang=vi&fmt=json3", True),
        ("https://rr1---sn-test.googlevideo.com/timedtext?lang=vi&fmt=json3", True),
        ("http://www.youtube.com/api/timedtext?v=kfbiwQ2Hdg8&lang=vi&fmt=json3", False),
        ("https://127.0.0.1/api/timedtext?v=kfbiwQ2Hdg8&lang=vi&fmt=json3", False),
        ("https://evil.example.com/api/timedtext?v=kfbiwQ2Hdg8&lang=vi&fmt=json3", False),
        ("https://user:pass@www.youtube.com/api/timedtext?v=kfbiwQ2Hdg8&lang=vi", False),
        ("https://www.youtube.com/api/timedtext?v=kfbiwQ2Hdg8&lang=en&tlang=vi&fmt=json3", False),
    ],
)
def test_is_allowed_caption_url(raw_url: str, expected: bool) -> None:
    assert local_helper._is_allowed_caption_url(raw_url) is expected


def test_extract_native_caption_json3_url_prefers_native_vi_auto_captions() -> None:
    subtitles_url = "https://www.youtube.com/api/timedtext?v=kfbiwQ2Hdg8&lang=vi&fmt=json3&src=sub"
    translated_url = "https://www.youtube.com/api/timedtext?v=kfbiwQ2Hdg8&lang=en&tlang=vi&fmt=json3"
    native_vi_url = "https://www.youtube.com/api/timedtext?v=kfbiwQ2Hdg8&lang=vi&fmt=json3&src=auto"
    info = {
        "subtitles": {
            "vi": [{"ext": "json3", "url": subtitles_url}],
        },
        "automatic_captions": {
            "vi": [
                {"ext": "vtt", "url": "https://www.youtube.com/api/timedtext?v=kfbiwQ2Hdg8&lang=vi&fmt=vtt"},
                {"ext": "json3", "url": translated_url},
                {"ext": "json3", "url": native_vi_url},
            ],
        },
    }
    assert local_helper._extract_native_caption_json3_url(info, preferred_lang="vi") == native_vi_url
    assert local_helper._extract_native_caption_json3_url({"subtitles": info["subtitles"]}) is None


def test_build_tr_chunk_ffmpeg_cmd_applies_voice_band_filter_only_to_transcript() -> None:
    tr_cmd = local_helper.build_tr_chunk_ffmpeg_cmd(
        _FAKE_CDN_URL,
        start_sec=0.0,
        end_sec=8.0,
        out_path="out.wav",
    )
    assert "-af" in tr_cmd
    af_idx = tr_cmd.index("-af")
    assert tr_cmd[af_idx + 1] == "highpass=f=80,lowpass=f=7600"
    assert af_idx < tr_cmd.index("-ac")

    av_cmd = local_helper.build_av_chunk_ffmpeg_cmd(
        _FAKE_CDN_URL,
        start_sec=0.0,
        out_path="out.mp4",
        duration_sec=2.0,
    )
    assert "-af" not in av_cmd
    assert "highpass=f=80,lowpass=f=7600" not in av_cmd

    rolling_cmd = local_helper.build_rolling_segment_ffmpeg_cmd(
        _FAKE_CDN_URL,
        seg_start=0.0,
        out_path="seg.mp4",
    )
    assert "-af" not in rolling_cmd
    assert "highpass=f=80,lowpass=f=7600" not in rolling_cmd


def test_parse_yt_json3_beep_spans_kfbiwq2hdg8_style() -> None:
    payload = {
        "events": [
            {
                "tStartMs": 200,
                "segs": [
                    {"utf8": "địt"},  # 0.20s - 0.35s -> clamped to 0.0
                ],
            },
            {
                "tStartMs": 16000,
                "segs": [
                    {"utf8": "chào"},
                    {"utf8": "đ*****", "tOffsetMs": 400},
                    {"utf8": "bạn", "tOffsetMs": 600},  # dur 0.20 -> clamped to 0.35
                ],
            },
            {
                "tStartMs": 19000,
                "segs": [
                    {"utf8": "đ*****", "tOffsetMs": 380},
                    {"utf8": "rồi", "tOffsetMs": 2000},  # dur 1.62 -> clamped to 1.00
                ],
            },
            {
                "tStartMs": 50000,
                "segs": [
                    {"utf8": "óc", "tOffsetMs": 0},
                    {"utf8": "chó", "tOffsetMs": 300},  # multi-word pre-shift on first word
                ],
            },
            {
                "tStartMs": 140000,
                "segs": [
                    {"utf8": "địt", "tOffsetMs": 1100},  # last word -> 0.50
                ],
            },
            {
                "tStartMs": 200000,
                "segs": [
                    {"utf8": "bình"},
                    {"utf8": "địt"},  # idx > 0 missing tOffsetMs -> must be skipped
                ],
            },
            {
                "tStartMs": 210000,
                "segs": [
                    {"utf8": "vãi", "tOffsetMs": 0},  # ambiguous single word -> ignored
                    {"utf8": "lắm", "tOffsetMs": 400},
                ],
            },
        ]
    }
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    spans = local_helper._parse_yt_json3_beep_spans(raw)
    assert spans == (
        (0.0, 0.7),
        (16.05, 16.75),
        (19.03, 20.38),
        (49.65, 50.8),
        (140.75, 141.6),
    )


@pytest.mark.asyncio
async def test_caption_span_store_singleflight_429_and_oversize() -> None:
    caption_url = "https://www.youtube.com/api/timedtext?v=kfbiwQ2Hdg8&lang=vi&fmt=json3"
    valid_json3 = json.dumps(
        {"events": [{"tStartMs": 16400, "segs": [{"utf8": "đ*****"}]}]},
        ensure_ascii=False,
    ).encode("utf-8")

    call_count = 0

    async def _singleflight_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        assert str(request.url) == caption_url
        await asyncio.sleep(0.02)
        return httpx.Response(200, content=valid_json3)

    store = local_helper._CaptionSpanStore(transport=httpx.MockTransport(_singleflight_handler))
    res_a, res_b = await asyncio.gather(
        store.get_spans("kfbiwQ2Hdg8", caption_url),
        store.get_spans("kfbiwQ2Hdg8", caption_url),
    )
    assert call_count == 1
    assert res_a == ((16.05, 16.9),)
    assert res_b == res_a

    # 429 opens circuit breaker and prevents subsequent fetches.
    cb_calls = 0

    def _rate_limit_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal cb_calls
        cb_calls += 1
        return httpx.Response(429, text="rate limited")

    cb_store = local_helper._CaptionSpanStore(transport=httpx.MockTransport(_rate_limit_handler))
    assert await cb_store.get_spans("vid11111111", caption_url) == ()
    assert await cb_store.get_spans("vid22222222", caption_url) == ()
    assert cb_calls == 1

    # Payload exceeding 2 MB is rejected.
    huge_bytes = b" " * (local_helper._CAPTION_MAX_BYTES + 10)
    huge_store = local_helper._CaptionSpanStore(
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, content=huge_bytes))
    )
    assert await huge_store.get_spans("vid33333333", caption_url) == ()


def test_merge_caption_spans_into_payload_upgrades_and_dedups() -> None:
    modal_payload = json.dumps(
        {
            "source": "youtube",
            "video_id": "kfbiwQ2Hdg8",
            "chunk_start_sec": 12.0,
            "chunk_end_sec": 22.0,
            "language": "vi",
            "action": "ALLOW",
            "toxic_prob": 0.1,
            "beep_spans": [
                {"start_sec": 16.42, "end_sec": 16.80, "mode": "beep", "word": "[REDACTED]"},
            ],
        },
        separators=(",", ":"),
    ).encode("utf-8")
    merged_bytes = local_helper._merge_caption_spans_into_payload(
        modal_payload,
        ((16.4, 16.75), (19.38, 20.38), (141.1, 141.6)),
        12.0,
        22.0,
    )
    merged = json.loads(merged_bytes)
    assert merged["action"] == "SOFT_INTERVENTION"
    assert len(merged["beep_spans"]) == 2
    assert merged["beep_spans"][0]["start_sec"] == 16.42
    assert merged["beep_spans"][1] == {
        "start_sec": 19.38,
        "end_sec": 20.38,
        "mode": "beep",
        "word": "[REDACTED]",
    }


@pytest.mark.asyncio
async def test_video_captions_invalid_id_returns_400() -> None:
    app = local_helper.create_helper_app(
        "https://demo.modal.run",
        transport=httpx.MockTransport(lambda _req: httpx.Response(200)),
        dns_resolver=_fake_public_dns,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client,
    ):
        resp = await client.get("/api/v1/video/short/captions")
        assert resp.status_code == 400
        assert resp.json()["error_code"] == "INVALID_VIDEO"


@pytest.mark.asyncio
async def test_video_captions_uncached_returns_empty() -> None:
    app = local_helper.create_helper_app(
        "https://demo.modal.run",
        transport=httpx.MockTransport(lambda _req: httpx.Response(200)),
        dns_resolver=_fake_public_dns,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client,
    ):
        resp = await client.get("/api/v1/video/dQw4w9WgXcQ/captions")
        assert resp.status_code == 200
        assert resp.json() == {"video_id": "dQw4w9WgXcQ", "beep_spans": []}


@pytest.mark.asyncio
async def test_video_captions_cached_returns_redacted_beep_spans(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    video_id = "kfbiwQ2Hdg8"
    caption_url = f"https://www.youtube.com/api/timedtext?v={video_id}&lang=vi&fmt=json3"

    def _fake_ytdlp(watch_url: str, timeout_sec: float) -> dict[str, Any]:
        _ = (watch_url, timeout_sec)
        return {
            "is_live": False,
            "age_limit": 0,
            "duration": 120,
            "url": _FAKE_CDN_URL,
            "automatic_captions": {
                "vi": [{"ext": "json3", "url": caption_url}],
            },
        }

    called_args: list[tuple[str, str | None, str | None]] = []

    async def _fake_get_spans(
        _self: local_helper._CaptionSpanStore,
        vid: str,
        url: str | None,
        user_agent: str | None = None,
    ) -> tuple[tuple[float, float], ...]:
        called_args.append((vid, url, user_agent))
        return ((1.25, 1.95), (16.4, 16.9))

    monkeypatch.setattr(local_helper, "_extract_ytdlp_info_sync", _fake_ytdlp)
    monkeypatch.setattr(local_helper._CaptionSpanStore, "get_spans", _fake_get_spans)

    app = local_helper.create_helper_app(
        "https://demo.modal.run",
        transport=httpx.MockTransport(lambda _req: httpx.Response(200)),
        dns_resolver=_fake_public_dns,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client,
    ):
        prep = await client.post(
            "/api/v1/video/prepare",
            json={"video_id": video_id, "session_id": str(uuid4())},
        )
        assert prep.status_code == 200

        resp = await client.get(f"/api/v1/video/{video_id}/captions")
        assert resp.status_code == 200
        body = resp.json()
        assert body["video_id"] == video_id
        assert body["beep_spans"] == [
            {"start_sec": 1.25, "end_sec": 1.95, "mode": "beep", "word": "[REDACTED]"},
            {"start_sec": 16.4, "end_sec": 16.9, "mode": "beep", "word": "[REDACTED]"},
        ]
        assert all(span["mode"] == "beep" and span["word"] == "[REDACTED]" for span in body["beep_spans"])
        assert len(called_args) == 1
        assert called_args[0][0] == video_id
        assert called_args[0][1] == caption_url


def test_parse_yt_json3_cross_event_multi_word_phrase_s1() -> None:
    payload = {
        "events": [
            {
                "tStartMs": 9500,
                "segs": [
                    {"utf8": "nói", "tOffsetMs": 0},
                    {"utf8": "đù", "tOffsetMs": 500},  # 10.0s
                ],
            },
            {
                "tStartMs": 10300,
                "segs": [
                    {"utf8": "má", "tOffsetMs": 0},  # 10.3s (gap 0.3s <= 1.2s -> match)
                ],
            },
            {
                "tStartMs": 20000,
                "segs": [
                    {"utf8": "đù", "tOffsetMs": 0},  # 20.0s
                ],
            },
            {
                "tStartMs": 23000,
                "segs": [
                    {"utf8": "má", "tOffsetMs": 0},  # 23.0s (gap 3.0s > 1.2s -> no match)
                ],
            },
        ]
    }
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    spans = local_helper._parse_yt_json3_beep_spans(raw)
    assert spans == ((9.65, 10.8),)


def test_parse_yt_json3_bracket_censor_nbsp_and_ascii() -> None:
    payload = {
        "events": [
            {
                "tStartMs": 5000,
                "segs": [
                    {"utf8": "vãi [\u00a0__\u00a0]", "tOffsetMs": 0},  # 5.0s, NBSP
                    {"utf8": "tiếp", "tOffsetMs": 600},  # 5.6s -> dur=0.6
                ],
            },
            {
                "tStartMs": 12000,
                "segs": [
                    {"utf8": "[ __ ]", "tOffsetMs": 0},  # 12.0s, ASCII spaces
                ],
            },
        ]
    }
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    spans = local_helper._parse_yt_json3_beep_spans(raw)
    assert spans == ((4.65, 5.6), (11.65, 12.5))


@pytest.mark.asyncio
async def test_transcript_result_cache_dur_bucket_and_caption_timeout_e8(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    video_id = "dQw4w9WgXcQ"
    caption_url = f"https://www.youtube.com/api/timedtext?v={video_id}&lang=vi&fmt=json3"
    modal_calls: list[tuple[float, float]] = []

    def _mock_modal(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/infer/transcript-chunk":
            raw_meta = request.headers["x-childsafe-meta"]
            meta = json.loads(base64.urlsafe_b64decode(raw_meta + "==="))
            start_s = float(meta["chunk_start_sec"])
            end_s = float(meta["chunk_end_sec"])
            modal_calls.append((start_s, end_s))
            return httpx.Response(
                200,
                json={
                    "source": "youtube",
                    "video_id": video_id,
                    "chunk_start_sec": start_s,
                    "chunk_end_sec": end_s,
                    "language": "vi",
                    "action": "ALLOW",
                    "toxic_prob": 0.05,
                    "beep_spans": [],
                },
            )
        return httpx.Response(404)

    def _fake_ytdlp(watch_url: str, timeout_sec: float) -> dict[str, Any]:
        _ = (watch_url, timeout_sec)
        return {
            "is_live": False,
            "age_limit": 0,
            "duration": 120,
            "url": _FAKE_CDN_URL,
            "automatic_captions": {
                "vi": [{"ext": "json3", "url": caption_url}],
            },
        }

    async def _fake_ffmpeg(
        cmd: list[str],
        out_path: Path,
        *,
        max_bytes: int,
        timeout_sec: float,
    ) -> bytes:
        _ = (cmd, out_path, max_bytes, timeout_sec)
        return _VALID_WAV_BYTES

    caption_attempt = 0

    async def _flaky_get_spans(
        _self: local_helper._CaptionSpanStore,
        vid: str,
        url: str | None,
        user_agent: str | None = None,
    ) -> tuple[tuple[float, float], ...]:
        nonlocal caption_attempt
        _ = (vid, url, user_agent)
        caption_attempt += 1
        if caption_attempt == 1:
            await asyncio.sleep(5.0)
            return ()
        return ((1.0, 1.8),)

    monkeypatch.setattr(local_helper, "_CAPTION_FETCH_TIMEOUT_SEC", 0.05)
    monkeypatch.setattr(local_helper, "_extract_ytdlp_info_sync", _fake_ytdlp)
    monkeypatch.setattr(local_helper, "_run_ffmpeg_to_bytes", _fake_ffmpeg)
    monkeypatch.setattr(local_helper, "is_silent_wav_bytes", lambda _b: False)
    monkeypatch.setattr(local_helper, "compress_wav_to_m4a_bytes", lambda *_a, **_kw: asyncio.sleep(0, result=None))
    monkeypatch.setattr(local_helper._CaptionSpanStore, "get_spans", _flaky_get_spans)

    app = local_helper.create_helper_app(
        "https://demo.modal.run",
        transport=httpx.MockTransport(_mock_modal),
        dns_resolver=_fake_public_dns,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client,
    ):
        prep = await client.post(
            "/api/v1/video/prepare",
            json={"video_id": video_id, "session_id": str(uuid4())},
        )
        assert prep.status_code == 200

        # 1) First 0..8s request hits caption timeout -> un-merged Modal payload must NOT be cached.
        resp_timeout = await client.post(
            "/api/v1/infer/transcript",
            json=_tr_meta(video_id=video_id, chunk_start_sec=0.0, chunk_end_sec=8.0),
        )
        assert resp_timeout.status_code == 200
        assert resp_timeout.json()["beep_spans"] == []

        # 2) Short 0..2s request must NOT collide with 0..8s bucket.
        resp_short = await client.post(
            "/api/v1/infer/transcript",
            json=_tr_meta(video_id=video_id, chunk_start_sec=0.0, chunk_end_sec=2.0),
        )
        assert resp_short.status_code == 200
        assert resp_short.json()["chunk_end_sec"] == 2.0
        assert len(resp_short.json()["beep_spans"]) == 1

        # 3) Retry 0..8s request -> must re-hit Modal (not poisoned by timeout or 0..2s) and merge caption spans.
        resp_retry = await client.post(
            "/api/v1/infer/transcript",
            json=_tr_meta(video_id=video_id, chunk_start_sec=0.0, chunk_end_sec=8.0),
        )
        assert resp_retry.status_code == 200
        assert resp_retry.json()["chunk_end_sec"] == 8.0
        assert resp_retry.json()["action"] == "SOFT_INTERVENTION"
        assert len(resp_retry.json()["beep_spans"]) == 1

        # 4) Subsequent 0..8s request hits cache (no extra Modal call).
        resp_cached = await client.post(
            "/api/v1/infer/transcript",
            json=_tr_meta(video_id=video_id, chunk_start_sec=0.0, chunk_end_sec=8.0),
        )
        assert resp_cached.status_code == 200
        assert resp_cached.json()["beep_spans"] == resp_retry.json()["beep_spans"]

    assert modal_calls == [(0.0, 8.0), (0.0, 2.0), (0.0, 8.0)]
