"""SEC-3 tests: SSRF defenses, FFmpeg protocol sandbox, CWE-88, yt-dlp CB and hygiene."""

from __future__ import annotations

import base64
import socket
from pathlib import Path
from typing import Any

import pytest

from childsafe_api.adapters.demo_cache import LocalDemoCache
from childsafe_api.adapters.media_decoder import MAX_REMOTE_DURATION_SEC, build_ffmpeg_cmd
from childsafe_api.adapters.media_fetcher import YtDlpMediaFetcher, _import_yt_dlp
from childsafe_api.adapters.memory_store import MemoryStateStore
from childsafe_api.core.errors import (
    DemoOnlyRestrictedError,
    InvalidVideoError,
    UnsafeUrlError,
    UnsupportedLivestreamError,
    YoutubeBotBlockedError,
)
from childsafe_api.core.security import YOUTUBE_WATCH_PREFIX, build_youtube_watch_url
from childsafe_api.domain.models import SourceMode

_PUBLIC_GOOGLEVIDEO_URL = "https://rr1---sn-abc123.googlevideo.com/videoplayback"
_SHELL_META = (";", "|", "&", "`", "$", "\n", "\r")


def _public_dns_resolver(_host: str, _port: int) -> list[Any]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("142.250.190.46", 443))]


def _private_dns_resolver(_host: str, _port: int) -> list[Any]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]


def _arg_value(cmd: list[str], flag: str) -> str:
    idx = cmd.index(flag)
    return cmd[idx + 1]


def _make_fetcher(
    tmp_path: Path,
    *,
    demo_only_mode: bool = False,
    proxy_url: str = "",
    cookies_b64: str = "",
    cb_threshold: int = 3,
    cb_window_sec: float = 60.0,
    cb_cooldown_sec: float = 120.0,
) -> tuple[YtDlpMediaFetcher, LocalDemoCache, MemoryStateStore]:
    demo_dir = tmp_path / "demo-cache"
    demo_dir.mkdir(parents=True, exist_ok=True)
    demo_cache = LocalDemoCache(demo_dir)
    state_store = MemoryStateStore()
    fetcher = YtDlpMediaFetcher(
        demo_cache=demo_cache,
        state_store=state_store,
        demo_only_mode=demo_only_mode,
        proxy_url=proxy_url,
        cookies_b64=cookies_b64,
        cb_threshold=cb_threshold,
        cb_window_sec=cb_window_sec,
        cb_cooldown_sec=cb_cooldown_sec,
        dns_resolver=_public_dns_resolver,
    )
    return fetcher, demo_cache, state_store


class _FakeYoutubeDL:
    """Minimal context-manager stub for yt_dlp.YoutubeDL."""

    def __init__(
        self,
        opts: dict[str, Any],
        *,
        on_extract: Any,
    ) -> None:
        self.opts = opts
        self._on_extract = on_extract

    def __enter__(self) -> _FakeYoutubeDL:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def extract_info(self, url: str, download: bool = False) -> dict[str, Any]:
        return self._on_extract(self.opts, url, download)


class _FakeYtDlpModule:
    def __init__(self, on_extract: Any) -> None:
        self._on_extract = on_extract

    def YoutubeDL(self, opts: dict[str, Any]) -> _FakeYoutubeDL:  # noqa: N802
        return _FakeYoutubeDL(opts, on_extract=self._on_extract)


# ----------------------------------------------------------------------
# build_ffmpeg_cmd: remote & local sandboxing
# ----------------------------------------------------------------------
@pytest.mark.parametrize("output_mode", ["video", "audio"])
def test_build_ffmpeg_cmd_remote_enforces_whitelist_and_limits(output_mode: str) -> None:
    cmd = build_ffmpeg_cmd(
        _PUBLIC_GOOGLEVIDEO_URL,
        is_local=False,
        start_sec=4.0,
        duration_sec=2.0,
        output_mode=output_mode,  # type: ignore[arg-type]
        dns_resolver=_public_dns_resolver,
    )

    assert "-nostdin" in cmd
    assert _arg_value(cmd, "-protocol_whitelist") == "https,tls,tcp"
    assert _arg_value(cmd, "-tls_verify") == "1"
    assert _arg_value(cmd, "-reconnect") == "0"
    assert _arg_value(cmd, "-t") == str(MAX_REMOTE_DURATION_SEC)
    assert _arg_value(cmd, "-i") == _PUBLIC_GOOGLEVIDEO_URL
    assert not any(ch in arg for arg in cmd for ch in _SHELL_META)


@pytest.mark.parametrize(
    "bad_input",
    [
        "http://169.254.169.254/latest/meta-data/",
        "https://127.0.0.1/video.mp4",
        "https://evil.com/x.mp4",
        "file:///etc/passwd",
        "concat:https://rr1.googlevideo.com/a|https://rr1.googlevideo.com/b",
        "subfile://start,0,end,10,,file:///etc/passwd",
        "data:text/plain;base64,AAAA",
        "pipe:0",
        "ftp://evil.com/video.mp4",
        "-i",
        "-protocol_whitelist",
    ],
)
def test_build_ffmpeg_cmd_rejects_ssrf_and_forbidden_schemes(bad_input: str) -> None:
    with pytest.raises(UnsafeUrlError):
        build_ffmpeg_cmd(
            bad_input,
            is_local=False,
            start_sec=0.0,
            duration_sec=2.0,
            output_mode="video",
            dns_resolver=_public_dns_resolver,
        )


def test_build_ffmpeg_cmd_rejects_non_global_dns_resolution() -> None:
    with pytest.raises(UnsafeUrlError):
        build_ffmpeg_cmd(
            _PUBLIC_GOOGLEVIDEO_URL,
            is_local=False,
            start_sec=0.0,
            duration_sec=2.0,
            output_mode="audio",
            dns_resolver=_private_dns_resolver,
        )


def test_build_ffmpeg_cmd_local_enforces_file_whitelist_and_blocks_traversal(tmp_path: Path) -> None:
    cache_dir = tmp_path / "demo-cache"
    video_file = cache_dir / "abcDEF12345" / "media.mp4"
    video_file.parent.mkdir(parents=True)
    video_file.write_bytes(b"mp4")

    cmd = build_ffmpeg_cmd(
        str(video_file),
        is_local=True,
        start_sec=0.0,
        duration_sec=2.0,
        output_mode="video",
        demo_cache_dir=cache_dir,
    )
    assert _arg_value(cmd, "-protocol_whitelist") == "file"
    assert Path(_arg_value(cmd, "-i")) == video_file.resolve()

    traversal = cache_dir / ".." / "secret.mp4"
    with pytest.raises(UnsafeUrlError):
        build_ffmpeg_cmd(
            str(traversal),
            is_local=True,
            start_sec=0.0,
            duration_sec=2.0,
            output_mode="video",
            demo_cache_dir=cache_dir,
        )

    with pytest.raises(UnsafeUrlError):
        build_ffmpeg_cmd(
            str(video_file),
            is_local=True,
            start_sec=0.0,
            duration_sec=2.0,
            output_mode="video",
            demo_cache_dir=None,
        )


# ----------------------------------------------------------------------
# build_youtube_watch_url (CWE-88)
# ----------------------------------------------------------------------
def test_build_youtube_watch_url_allows_leading_dash_and_rejects_malformed() -> None:
    vid = "-abcDEF1234"
    assert build_youtube_watch_url(vid) == f"{YOUTUBE_WATCH_PREFIX}{vid}"

    for bad_id in ("--format=best", "short", "../etc/pass", "abcDEF123456", "abc def1234", "abc$ef12345"):
        with pytest.raises(InvalidVideoError):
            build_youtube_watch_url(bad_id)


# ----------------------------------------------------------------------
# YtDlpMediaFetcher hardening
# ----------------------------------------------------------------------
async def test_fetcher_demo_cache_bypasses_ytdlp_even_when_circuit_open(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fetcher, _, _ = _make_fetcher(tmp_path)
    cached_id = "demoVid1234"
    (tmp_path / "demo-cache" / cached_id).mkdir(parents=True)

    # Trip the circuit breaker open first.
    for _ in range(3):
        fetcher._record_bot_error()
    assert fetcher.is_circuit_open()

    def _fail_if_called() -> Any:
        raise AssertionError("yt-dlp must not be imported/called for demo cache hit")

    monkeypatch.setattr("childsafe_api.adapters.media_fetcher._import_yt_dlp", _fail_if_called)

    info = await fetcher.prepare("sess-1", "youtube", cached_id)
    assert info.source_mode is SourceMode.DEMO_CACHE
    assert info.video_id == cached_id


async def test_fetcher_enforces_demo_only_mode(tmp_path: Path) -> None:
    fetcher, _, _ = _make_fetcher(tmp_path, demo_only_mode=True)
    with pytest.raises(DemoOnlyRestrictedError):
        await fetcher.prepare("sess-1", "youtube", "liveVid1234")


@pytest.mark.parametrize(
    ("error_msg", "expected_exc", "expected_reason"),
    [
        ("This video is live right now", UnsupportedLivestreamError, "is_live"),
        ("Video unavailable: has been removed", InvalidVideoError, "not_found"),
        ("Private video. Sign in if you've been granted access", InvalidVideoError, "private"),
    ],
)
async def test_fetcher_negative_cache_prevents_repeated_ytdlp_calls(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error_msg: str,
    expected_exc: type[Exception],
    expected_reason: str,
) -> None:
    fetcher, _, state_store = _make_fetcher(tmp_path)
    calls = 0

    def _on_extract(_opts: dict[str, Any], _url: str, _download: bool) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        raise RuntimeError(error_msg)

    monkeypatch.setattr(
        "childsafe_api.adapters.media_fetcher._import_yt_dlp",
        lambda: _FakeYtDlpModule(_on_extract),
    )

    vid = "negTest1234"
    with pytest.raises(expected_exc):
        await fetcher.prepare("sess-1", "youtube", vid)
    assert calls == 1
    assert await state_store.get_negative_cache("youtube", vid) == expected_reason

    with pytest.raises(expected_exc):
        await fetcher.prepare("sess-1", "youtube", vid)
    assert calls == 1


async def test_fetcher_circuit_breaker_opens_on_bot_errors_not_age_restricted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fetcher, _, _ = _make_fetcher(tmp_path, cb_threshold=3, cb_window_sec=60.0)
    calls = 0
    current_error = "Sign in to confirm your age (age-restricted)"

    def _on_extract(_opts: dict[str, Any], _url: str, _download: bool) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        raise RuntimeError(current_error)

    monkeypatch.setattr(
        "childsafe_api.adapters.media_fetcher._import_yt_dlp",
        lambda: _FakeYtDlpModule(_on_extract),
    )

    # Age-restricted errors must NOT trip the circuit breaker.
    for i in range(4):
        with pytest.raises(InvalidVideoError) as exc_info:
            await fetcher.prepare(f"sess-age-{i}", "youtube", f"ageVid0000{i}")
        assert exc_info.value.error_code == "PLATFORM_AGE_RESTRICTED"
    assert not fetcher.is_circuit_open()

    # 3 bot/429 errors within 60s MUST trip the circuit breaker.
    current_error = "HTTP Error 429: Too Many Requests - Sign in to confirm you're not a bot"
    for i in range(3):
        with pytest.raises(YoutubeBotBlockedError):
            await fetcher.prepare(f"sess-bot-{i}", "youtube", f"botVid0000{i}")
    assert fetcher.is_circuit_open()
    calls_before_open = calls

    # Subsequent live call must be rejected immediately without invoking yt-dlp.
    with pytest.raises(YoutubeBotBlockedError):
        await fetcher.prepare("sess-after", "youtube", "afterCb1234")
    assert calls == calls_before_open


@pytest.mark.parametrize("bad_proxy", ["file:///etc/passwd", "ftp://proxy.local:21", "javascript:alert(1)"])
def test_fetcher_rejects_invalid_proxy_schemes(tmp_path: Path, bad_proxy: str) -> None:
    with pytest.raises(UnsafeUrlError):
        _make_fetcher(tmp_path, proxy_url=bad_proxy)


def test_fetcher_cookies_b64_validation_and_temp_cleanup_on_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bad_fetcher, _, _ = _make_fetcher(tmp_path, cookies_b64="!!!not-valid-base64!!!")
    monkeypatch.setattr(
        "childsafe_api.adapters.media_fetcher._import_yt_dlp",
        lambda: _FakeYtDlpModule(lambda *_a: {}),
    )
    with pytest.raises(InvalidVideoError):
        bad_fetcher._extract_sync("https://www.youtube.com/watch?v=abcDEF12345", None)

    valid_b64 = base64.b64encode(b"# Netscape HTTP Cookie File\n").decode("ascii")
    good_fetcher, _, _ = _make_fetcher(tmp_path, cookies_b64=valid_b64)
    seen_cookie_paths: list[Path] = []

    def _on_extract(opts: dict[str, Any], _url: str, _download: bool) -> dict[str, Any]:
        cf = opts.get("cookiefile")
        assert isinstance(cf, str)
        p = Path(cf)
        assert p.is_file()
        seen_cookie_paths.append(p)
        raise RuntimeError("Video unavailable")

    monkeypatch.setattr(
        "childsafe_api.adapters.media_fetcher._import_yt_dlp",
        lambda: _FakeYtDlpModule(_on_extract),
    )
    with pytest.raises(RuntimeError, match="Video unavailable"):
        good_fetcher._extract_sync("https://www.youtube.com/watch?v=abcDEF12345", None)

    assert len(seen_cookie_paths) == 1
    assert not seen_cookie_paths[0].exists()
    assert callable(_import_yt_dlp)
