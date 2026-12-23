"""SEC-4 tests: body size limits, security headers, validation, error hygiene, SSRF, log redaction, CORS."""

from __future__ import annotations

import logging
import socket
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from childsafe_api.core.config import Settings
from childsafe_api.core.errors import InvalidVideoError, UnsafeUrlError
from childsafe_api.core.logging_hygiene import SecretRedactionFilter
from childsafe_api.core.net_guard import validate_media_stream_url
from childsafe_api.core.security import build_youtube_watch_url
from childsafe_api.main import create_app


def _make_settings(tmp_path: Path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "env": "test",
        "mock_mode": True,
        "demo_cache_dir": tmp_path / "demo-cache",
        "blocklist_longtail_path": tmp_path / "blocklist.txt",
        "calibration_path": tmp_path / "missing-calibration.json",
        "server_salt": SecretStr("sec4-test-salt-0123456789abcdef"),
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def _assert_security_headers(resp: httpx.Response) -> None:
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["referrer-policy"] == "no-referrer"
    assert resp.headers["cache-control"] == "no-store"


async def test_body_size_limit_rejects_content_length_and_chunked(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    oversized = b'{"hostname":"' + (b"a" * 17_000) + b'.com"}'

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        r_cl = await client.post(
            "/api/v1/url/check",
            content=oversized,
            headers={"content-type": "application/json"},
        )
        assert r_cl.status_code == 413
        assert r_cl.json()["error_code"] == "PAYLOAD_TOO_LARGE"
        _assert_security_headers(r_cl)

        async def _chunked_body() -> AsyncIterator[bytes]:
            for i in range(0, len(oversized), 4096):
                yield oversized[i : i + 4096]

        r_chunked = await client.post(
            "/api/v1/url/check",
            content=_chunked_body(),
            headers={"content-type": "application/json"},
        )
        assert r_chunked.status_code == 413
        assert r_chunked.json()["error_code"] == "PAYLOAD_TOO_LARGE"
        _assert_security_headers(r_chunked)


async def test_security_headers_and_extra_forbid_validation(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        r_ok = await client.get("/healthz")
        assert r_ok.status_code == 200
        _assert_security_headers(r_ok)

        r_extra = await client.post(
            "/api/v1/infer/av",
            json={
                "session_id": str(uuid4()),
                "source": "youtube",
                "video_id": "mockSafe001",
                "timestamp_sec": 0.5,
                "unexpected_field": "boom",
            },
        )
        assert r_extra.status_code == 422
        assert r_extra.json() == {
            "error_code": "VALIDATION_ERROR",
            "detail": "Invalid request payload",
        }
        _assert_security_headers(r_extra)


async def test_unhandled_exception_returns_sanitized_500(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))

    @app.get("/_test_boom")
    async def _boom() -> None:
        raise RuntimeError("/internal/path/secret.py traceback leak")

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
        ) as client,
    ):
        resp = await client.get("/_test_boom")
    assert resp.status_code == 500
    assert resp.json() == {
        "error_code": "INTERNAL_ERROR",
        "detail": "Internal server error",
    }
    assert "Traceback" not in resp.text
    assert "/internal/path" not in resp.text
    _assert_security_headers(resp)


@pytest.mark.parametrize(
    "bad_host",
    [
        "127.0.0.1",
        "169.254.169.254",
        "https://example.com/a?b=1",
        "printer.local",
        "metadata.internal",
    ],
)
async def test_url_check_rejects_ips_urls_and_internal_hosts(
    tmp_path: Path,
    bad_host: str,
) -> None:
    app = create_app(_make_settings(tmp_path))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        resp = await client.post("/api/v1/url/check", json={"hostname": bad_host})
    assert resp.status_code == 422
    assert resp.json()["error_code"] == "VALIDATION_ERROR"
    _assert_security_headers(resp)


def test_build_youtube_watch_url_handles_leading_dash_and_rejects_invalid() -> None:
    assert (
        build_youtube_watch_url("-abcDEF1234")
        == "https://www.youtube.com/watch?v=-abcDEF1234"
    )
    for bad_id in ("short", "--exec=id", "abc/def1234", "abc def1234"):
        with pytest.raises(InvalidVideoError):
            build_youtube_watch_url(bad_id)


def test_validate_media_stream_url_ssrf_guard() -> None:
    def _public_resolver(_host: str, _port: int) -> list[tuple[object, ...]]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("142.250.190.46", 443))]

    valid_url = "https://rr1---sn-test.googlevideo.com/videoplayback?id=123"
    assert validate_media_stream_url(valid_url, resolver=_public_resolver) == valid_url

    for bad_url in (
        "http://rr1.googlevideo.com/videoplayback",
        "https://user:pass@rr1.googlevideo.com/videoplayback",
        "https://evil.example.com/videoplayback",
    ):
        with pytest.raises(UnsafeUrlError):
            validate_media_stream_url(bad_url, resolver=_public_resolver)

    for private_ip in ("169.254.169.254", "127.0.0.1", "10.0.0.5"):

        def _private_resolver(
            _host: str,
            _port: int,
            ip: str = private_ip,
        ) -> list[tuple[object, ...]]:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]

        with pytest.raises(UnsafeUrlError):
            validate_media_stream_url(valid_url, resolver=_private_resolver)


def test_secret_redaction_filter_masks_secrets_aiza_and_bearer() -> None:
    configured = "super-sensitive-salt-value"
    filt = SecretRedactionFilter(secrets=[configured])
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="salt=%s key=AIzaSyDummyKeyForUnitTest123456 auth=Bearer abc.def.ghi",
        args=(configured,),
        exc_info=None,
    )
    assert filt.filter(record) is True
    rendered = record.getMessage()
    assert configured not in rendered
    assert "AIzaSyDummyKeyForUnitTest123456" not in rendered
    assert "abc.def.ghi" not in rendered
    assert rendered.count("[REDACTED]") == 3


async def test_cors_locks_origin_to_allowed_extension_id(tmp_path: Path) -> None:
    ext_id = "abcdefghijklmnopabcdefghijklmnop"
    allowed_origin = f"chrome-extension://{ext_id}"
    app = create_app(_make_settings(tmp_path, allowed_extension_id=ext_id))

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        r_ok = await client.get("/healthz", headers={"Origin": allowed_origin})
        assert r_ok.headers.get("access-control-allow-origin") == allowed_origin

        r_denied = await client.get("/healthz", headers={"Origin": "https://evil.example"})
        assert r_denied.headers.get("access-control-allow-origin") is None
