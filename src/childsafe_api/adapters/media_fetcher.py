"""Hardened yt-dlp media resolver with circuit breaker, negative cache, and LRU caps."""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import ipaddress
import logging
import os
import re
import shutil
import signal
import tempfile
import time
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from childsafe_api.core.errors import (
    DemoOnlyRestrictedError,
    InvalidVideoError,
    ServiceBusyError,
    UnsafeUrlError,
    UnsupportedLivestreamError,
    YoutubeBotBlockedError,
)
from childsafe_api.core.net_guard import DnsResolver, validate_media_stream_url
from childsafe_api.core.security import build_youtube_watch_url
from childsafe_api.domain.models import PreparedMediaInfo, SourceMode
from childsafe_api.domain.protocols import DemoCache, StateStore

logger = logging.getLogger(__name__)

_SAFE_LANG_RE = re.compile(r"^[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8})?$")
_RESOLUTION_HEIGHT_RE = re.compile(r"^(\d{2,4})p?$", re.IGNORECASE)
_ALLOWED_PROXY_SCHEMES = frozenset({"http", "https", "socks5", "socks5h"})
_METADATA_IPS = frozenset(
    {
        ipaddress.ip_address("169.254.169.254"),
        ipaddress.ip_address("fd00:ec2::254"),
    }
)
_MAX_COOKIES_B64_LEN = 262_144
_RESOLVED_STREAMS_MAX_ENTRIES = 256
_RESOLVED_STREAMS_TTL_SEC = 3600.0

_BOT_ERROR_MARKERS = (
    "429",
    "too many requests",
    "sign in to confirm you're not a bot",
    "not a bot",
    "captcha",
    "rate limit",
)
_AGE_RESTRICTED_MARKERS = (
    "age-restricted",
    "age restricted",
    "confirm your age",
    "inappropriate for some users",
    "age verification",
)
_PRIVATE_MARKERS = (
    "private video",
    "video is private",
    "members-only",
)
_NOT_FOUND_MARKERS = (
    "video unavailable",
    "has been removed",
    "does not exist",
    "not found",
    "deleted",
)
_LIVE_MARKERS = (
    "is live",
    "live event",
    "live stream",
    "premiere",
)
_DRM_MARKERS = (
    "drm",
    "widevine",
    "playready",
)

DEFAULT_CB_THRESHOLD = 3
DEFAULT_CB_WINDOW_SEC = 60.0
DEFAULT_CB_COOLDOWN_SEC = 120.0
DEFAULT_NEGATIVE_CACHE_TTL_SEC = 300


def _parse_max_height(video_resolution: str) -> int:
    match = _RESOLUTION_HEIGHT_RE.fullmatch(video_resolution.strip())
    if not match:
        return 240
    height = int(match.group(1))
    return max(144, min(height, 1080))


def _validate_proxy_url(proxy_url: str) -> str:
    """Validate optional proxy URL scheme, port, and host without leaking credentials."""
    raw = proxy_url.strip()
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in raw):
        raise UnsafeUrlError("Proxy URL must not contain control characters or whitespace")
    parsed = urlsplit(raw)
    scheme = parsed.scheme.lower()
    if scheme not in _ALLOWED_PROXY_SCHEMES or not parsed.hostname:
        raise UnsafeUrlError("Invalid proxy URL scheme or host")
    try:
        port = parsed.port
    except ValueError as exc:
        raise UnsafeUrlError("Proxy URL contains an invalid port") from exc
    if port is not None and not (1 <= port <= 65535):
        raise UnsafeUrlError("Proxy URL port must be between 1 and 65535")
    try:
        host_ip = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        host_ip = None
    if host_ip is not None and (host_ip.is_link_local or host_ip in _METADATA_IPS):
        raise UnsafeUrlError("Proxy URL must not target link-local or metadata addresses")
    return raw


def _build_node_opts(*, allow_remote_ejs: bool = False) -> dict[str, Any]:
    """Enable Node.js JS runtime for yt-dlp EJS challenges when available on PATH.

    Remote EJS downloads (``ejs:github``) are disabled by default to avoid executing
    unpinned remote code at runtime; pin ``yt-dlp-ejs`` in ``uv.lock`` instead.
    """
    node_path = shutil.which("node")
    if not node_path:
        return {}
    opts: dict[str, Any] = {"js_runtimes": {"node": {"path": node_path}}}
    if allow_remote_ejs:
        opts["remote_components"] = ["ejs:github"]
    return opts


def build_format_candidates(
    video_resolution: str = "240p",
    audio_lang: str | None = None,
) -> list[str]:
    """Build ordered yt-dlp format selectors targeting <=240p video-only + original audio-only."""
    max_height = _parse_max_height(video_resolution)
    video_sel = f"bestvideo[height<={max_height}]"

    candidates: list[str] = []
    if audio_lang and _SAFE_LANG_RE.fullmatch(audio_lang.strip()):
        lang = audio_lang.strip().lower()
        candidates.append(
            f"{video_sel}+bestaudio[language={lang}][format_note!*=dubbed]"
            f"/best[height<={max_height}][language={lang}]"
        )
        candidates.append(f"{video_sel}+bestaudio[language={lang}]/best[height<={max_height}]")

    # Prefer original non-dubbed audio track before falling back to generic audio/muxed streams.
    candidates.extend(
        [
            f"{video_sel}+bestaudio[format_note!*=dubbed][language_preference>=0]"
            f"/best[height<={max_height}]",
            f"{video_sel}+bestaudio[format_note!*=dubbed]/best[height<={max_height}]",
            f"{video_sel}+bestaudio/best[height<={max_height}]",
            "bestvideo[height<=360]+bestaudio/bestvideo[height<=480]+bestaudio/bestvideo+bestaudio",
            "18/best",
        ]
    )
    return candidates


def _write_temp_cookies_file(cookies_b64: str) -> str:
    """Decode base64 cookies into a 0600 file inside a 0700 temp directory."""
    stripped = cookies_b64.strip()
    if len(stripped) > _MAX_COOKIES_B64_LEN:
        raise InvalidVideoError("yt-dlp cookies payload exceeds maximum allowed size")
    try:
        raw_bytes = base64.b64decode(stripped, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise InvalidVideoError("Invalid yt-dlp cookies encoding") from exc

    temp_dir = tempfile.mkdtemp(prefix="childsafe_ckdir_")
    if os.name != "nt":
        os.chmod(temp_dir, 0o700)
    fd: int | None = None
    temp_path: str | None = None
    try:
        fd, temp_path = tempfile.mkstemp(prefix="childsafe_ck_", suffix=".txt", dir=temp_dir)
        if os.name != "nt":
            os.fchmod(fd, 0o600)
        file_obj = os.fdopen(fd, "wb")
        fd = None  # Ownership transferred to file_obj.
        with file_obj as fh:
            fh.write(raw_bytes)
    except BaseException:
        if fd is not None:
            with contextlib.suppress(OSError):
                os.close(fd)
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise
    return temp_path


def _kill_process_group(proc: asyncio.subprocess.Process) -> None:
    """Terminate a subprocess and its process group cleanly across platforms."""
    if proc.returncode is not None:
        return
    try:
        if os.name != "nt":
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        else:
            proc.kill()
    except (OSError, ProcessLookupError):
        pass


def _classify_ytdlp_error(message: str) -> str:
    """Map raw yt-dlp error text into a normalized error category."""
    lowered = message.lower()
    if any(marker in lowered for marker in _AGE_RESTRICTED_MARKERS):
        return "platform_age_restricted"
    if any(marker in lowered for marker in _BOT_ERROR_MARKERS):
        return "bot_blocked"
    if any(marker in lowered for marker in _LIVE_MARKERS):
        return "is_live"
    if any(marker in lowered for marker in _PRIVATE_MARKERS):
        return "private"
    if any(marker in lowered for marker in _NOT_FOUND_MARKERS):
        return "not_found"
    if any(marker in lowered for marker in _DRM_MARKERS):
        return "unavailable"
    return "unavailable"


def _import_yt_dlp() -> Any:
    """Lazy-import yt_dlp so API boots cleanly without the optional ml extra."""
    import yt_dlp  # type: ignore[import-not-found]

    return yt_dlp


_VIDEO_DIM_TIERS = (240, 360, 480)
_MAX_PREFERRED_ABR_KBPS = 192.0


def _is_skipped_format(fmt: dict[str, Any]) -> bool:
    """Return True for non-media, storyboard, or DRM-protected format entries."""
    if fmt.get("has_drm") is True:
        return True
    return str(fmt.get("ext") or "").lower() == "mhtml"


def _protocol_rank(fmt: dict[str, Any]) -> int:
    """Rank stream transport protocols: direct HTTP/HTTPS > HLS > other."""
    proto = str(fmt.get("protocol") or "").lower()
    if proto in ("https", "http"):
        return 0
    if proto in ("m3u8_native", "m3u8"):
        return 1
    return 2


def _min_video_dim(fmt: dict[str, Any]) -> int:
    """Return short-edge pixel dimension for landscape/vertical video ranking."""
    width = fmt.get("width")
    height = fmt.get("height")
    if (
        isinstance(width, (int, float))
        and isinstance(height, (int, float))
        and width > 0
        and height > 0
    ):
        return int(min(width, height))
    if isinstance(height, (int, float)) and height > 0:
        return int(height)
    return 9999


def _video_codec_rank(fmt: dict[str, Any]) -> int:
    vcodec = str(fmt.get("vcodec") or "").lower()
    if vcodec.startswith(("avc1", "h264")):
        return 0
    if vcodec.startswith(("vp9", "vp09")):
        return 1
    if vcodec.startswith(("av01", "av1")):
        return 2
    return 3


def _audio_codec_rank(fmt: dict[str, Any]) -> int:
    acodec = str(fmt.get("acodec") or "").lower()
    if acodec.startswith("mp4a"):
        return 0
    if acodec.startswith("opus"):
        return 1
    return 2


def _audio_sort_key(fmt: dict[str, Any]) -> tuple[int, int, int, float, int, float]:
    format_note = str(fmt.get("format_note") or "").lower()
    format_id = str(fmt.get("format_id") or "").lower()
    lang_pref_raw = fmt.get("language_preference")
    lang_pref = float(lang_pref_raw) if isinstance(lang_pref_raw, (int, float)) else 0.0
    abr_raw = fmt.get("abr")
    abr = min(float(abr_raw), _MAX_PREFERRED_ABR_KBPS) if isinstance(abr_raw, (int, float)) else 0.0
    return (
        _protocol_rank(fmt),
        1 if "dubbed" in format_note else 0,
        1 if "-drc" in format_id else 0,
        -lang_pref,
        _audio_codec_rank(fmt),
        -abr,
    )


def _select_video_format(video_formats: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Choose best video format across (240, 360, 480) short-edge tiers or smallest available."""
    if not video_formats:
        return None
    for tier in _VIDEO_DIM_TIERS:
        tier_matches = [fmt for fmt in video_formats if _min_video_dim(fmt) <= tier]
        if tier_matches:
            return min(
                tier_matches,
                key=lambda fmt: (
                    _protocol_rank(fmt),
                    _video_codec_rank(fmt),
                    0 if fmt.get("acodec") in (None, "none") else 1,
                    _min_video_dim(fmt),
                ),
            )
    return min(
        video_formats,
        key=lambda fmt: (_min_video_dim(fmt), _protocol_rank(fmt), _video_codec_rank(fmt)),
    )


def _extract_stream_urls(info: dict[str, Any], resolver: DnsResolver | None = None) -> tuple[str | None, str | None]:
    """Extract and SSRF-validate video and audio CDN stream URLs from yt-dlp info dict."""
    video_url: str | None = None
    audio_url: str | None = None

    requested = info.get("requested_formats")
    if isinstance(requested, list):
        for fmt in requested:
            if not isinstance(fmt, dict) or _is_skipped_format(fmt):
                continue
            raw_url = fmt.get("url")
            if not isinstance(raw_url, str) or not raw_url:
                continue
            vcodec = fmt.get("vcodec")
            acodec = fmt.get("acodec")
            if vcodec and vcodec != "none" and video_url is None:
                video_url = validate_media_stream_url(raw_url, resolver=resolver)
            elif acodec and acodec != "none" and audio_url is None:
                audio_url = validate_media_stream_url(raw_url, resolver=resolver)

    chosen_muxed_url: str | None = None
    if video_url is None or audio_url is None:
        raw_formats = info.get("formats")
        if isinstance(raw_formats, list):
            video_formats: list[dict[str, Any]] = []
            audio_only_formats: list[dict[str, Any]] = []
            for fmt in raw_formats:
                if not isinstance(fmt, dict) or _is_skipped_format(fmt):
                    continue
                raw_url = fmt.get("url")
                if not isinstance(raw_url, str) or not raw_url:
                    continue
                vcodec = fmt.get("vcodec")
                acodec = fmt.get("acodec")
                if vcodec == "none" and acodec in (None, "none"):
                    continue
                if vcodec not in (None, "none"):
                    video_formats.append(fmt)
                elif acodec not in (None, "none"):
                    audio_only_formats.append(fmt)

            if video_url is None:
                selected_video = _select_video_format(video_formats)
                if selected_video is not None:
                    video_url = validate_media_stream_url(selected_video["url"], resolver=resolver)
                    if selected_video.get("acodec") not in (None, "none"):
                        chosen_muxed_url = video_url

            if audio_url is None and audio_only_formats:
                selected_audio = min(audio_only_formats, key=_audio_sort_key)
                audio_url = validate_media_stream_url(selected_audio["url"], resolver=resolver)

    if video_url is None:
        raw_top = info.get("url")
        if isinstance(raw_top, str) and raw_top:
            validated = validate_media_stream_url(raw_top, resolver=resolver)
            video_url = validated
            if audio_url is None:
                audio_url = validated
    elif audio_url is None and chosen_muxed_url is not None:
        audio_url = chosen_muxed_url

    return video_url, audio_url


class YtDlpMediaFetcher:
    """Resolve YouTube streams safely via yt-dlp with demo bypass, CB, and LRU RAM buffer."""

    def __init__(
        self,
        *,
        demo_cache: DemoCache,
        state_store: StateStore,
        demo_only_mode: bool = False,
        video_resolution: str = "240p",
        max_concurrent_prefetch: int = 3,
        max_media_buffer_bytes: int = 268_435_456,
        media_timeout_sec: float = 10.0,
        negative_cache_ttl_sec: int = DEFAULT_NEGATIVE_CACHE_TTL_SEC,
        cookies_b64: str = "",
        proxy_url: str = "",
        allow_remote_ejs: bool = False,
        cb_threshold: int = DEFAULT_CB_THRESHOLD,
        cb_window_sec: float = DEFAULT_CB_WINDOW_SEC,
        cb_cooldown_sec: float = DEFAULT_CB_COOLDOWN_SEC,
        dns_resolver: DnsResolver | None = None,
    ) -> None:
        self._demo_cache = demo_cache
        self._state_store = state_store
        self._demo_only_mode = demo_only_mode
        self._video_resolution = video_resolution
        self._max_media_buffer_bytes = max(0, max_media_buffer_bytes)
        self._media_timeout_sec = max(1.0, media_timeout_sec)
        self._negative_cache_ttl_sec = max(1, negative_cache_ttl_sec)
        self._cookies_b64 = cookies_b64
        self._proxy_url = _validate_proxy_url(proxy_url) if proxy_url.strip() else ""
        self._allow_remote_ejs = allow_remote_ejs
        self._dns_resolver = dns_resolver

        # Concurrency caps: global semaphore + dedicated executor + max 1 active prefetch/session.
        self._semaphore = asyncio.Semaphore(max(1, max_concurrent_prefetch))
        self._executor = ThreadPoolExecutor(
            max_workers=max(2, max_concurrent_prefetch),
            thread_name_prefix="ytdlp_fetch",
        )
        self._active_sessions: set[str] = set()
        self.active_processes: dict[tuple[str, str], asyncio.subprocess.Process] = {}

        # Global yt-dlp circuit breaker state (bot-check / HTTP 429).
        self._cb_threshold = max(1, cb_threshold)
        self._cb_window_sec = max(1.0, cb_window_sec)
        self._cb_cooldown_sec = max(1.0, cb_cooldown_sec)
        self._bot_error_timestamps: deque[float] = deque()
        self._circuit_open_until: float = 0.0

        # Bounded LRU RAM media buffer and bounded LRU+TTL resolved stream map.
        self._media_buffer: OrderedDict[str, bytes] = OrderedDict()
        self._media_buffer_bytes: int = 0
        self._resolved_streams: OrderedDict[
            tuple[str, str],
            tuple[str | None, str | None, float],
        ] = OrderedDict()

    # ------------------------------------------------------------------
    # Circuit breaker helpers
    # ------------------------------------------------------------------
    def is_circuit_open(self) -> bool:
        """Return True while the global yt-dlp circuit breaker is open."""
        return time.monotonic() < self._circuit_open_until

    def _record_bot_error(self) -> None:
        now = time.monotonic()
        cutoff = now - self._cb_window_sec
        while self._bot_error_timestamps and self._bot_error_timestamps[0] < cutoff:
            self._bot_error_timestamps.popleft()
        self._bot_error_timestamps.append(now)
        if len(self._bot_error_timestamps) >= self._cb_threshold:
            self._circuit_open_until = now + self._cb_cooldown_sec
            self._bot_error_timestamps.clear()
            logger.warning(
                "yt-dlp circuit breaker opened for %.0fs after %d bot/429 errors",
                self._cb_cooldown_sec,
                self._cb_threshold,
            )

    # ------------------------------------------------------------------
    # Bounded LRU RAM buffer helpers
    # ------------------------------------------------------------------
    @property
    def buffer_bytes_used(self) -> int:
        return self._media_buffer_bytes

    def put_buffer(self, key: str, data: bytes) -> None:
        """Insert bytes into the bounded LRU RAM buffer, evicting oldest entries first."""
        size = len(data)
        if self._max_media_buffer_bytes <= 0 or size > self._max_media_buffer_bytes:
            return
        old = self._media_buffer.pop(key, None)
        if old is not None:
            self._media_buffer_bytes -= len(old)
        while (
            self._media_buffer
            and self._media_buffer_bytes + size > self._max_media_buffer_bytes
        ):
            _, evicted = self._media_buffer.popitem(last=False)
            self._media_buffer_bytes -= len(evicted)
        self._media_buffer[key] = data
        self._media_buffer_bytes += size

    def get_buffer(self, key: str) -> bytes | None:
        """Retrieve bytes from the LRU buffer and refresh recency."""
        data = self._media_buffer.get(key)
        if data is not None:
            self._media_buffer.move_to_end(key)
        return data

    def drop_buffer(self, key: str) -> None:
        """Remove a specific entry from the LRU buffer if present."""
        old = self._media_buffer.pop(key, None)
        if old is not None:
            self._media_buffer_bytes -= len(old)

    def _store_stream_urls(
        self,
        key: tuple[str, str],
        video_url: str | None,
        audio_url: str | None,
    ) -> None:
        self._resolved_streams.pop(key, None)
        now = time.monotonic()
        expired_keys = [k for k, (_, _, exp) in self._resolved_streams.items() if exp <= now]
        for expired_key in expired_keys:
            self._resolved_streams.pop(expired_key, None)
        while len(self._resolved_streams) >= _RESOLVED_STREAMS_MAX_ENTRIES:
            self._resolved_streams.popitem(last=False)
        self._resolved_streams[key] = (video_url, audio_url, now + _RESOLVED_STREAMS_TTL_SEC)

    def get_stream_urls(self, session_id: str, video_id: str) -> tuple[str | None, str | None]:
        """Return previously validated (video_url, audio_url) for a session/video pair."""
        key = (session_id, video_id)
        entry = self._resolved_streams.get(key)
        if entry is None:
            return (None, None)
        video_url, audio_url, expires_at = entry
        if time.monotonic() >= expires_at:
            self._resolved_streams.pop(key, None)
            return (None, None)
        self._resolved_streams.move_to_end(key)
        return (video_url, audio_url)

    # ------------------------------------------------------------------
    # yt-dlp metadata extraction
    # ------------------------------------------------------------------
    def _build_ydl_opts(
        self,
        fmt: str | None,
        cookiefile: str | None,
        player_clients: list[str] | None = None,
    ) -> dict[str, Any]:
        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "ignoreerrors": False,
            "noplaylist": True,
            "allowed_extractors": ["youtube"],
            "socket_timeout": self._media_timeout_sec,
            **_build_node_opts(allow_remote_ejs=self._allow_remote_ejs),
        }
        if fmt is not None:
            opts["format"] = fmt
        if player_clients:
            opts["extractor_args"] = {"youtube": {"player_client": player_clients}}
        if cookiefile is not None:
            opts["cookiefile"] = cookiefile
        if self._proxy_url:
            opts["proxy"] = self._proxy_url
        return opts

    def _extract_sync(
        self,
        watch_url: str,
        audio_lang: str | None,
    ) -> dict[str, Any]:
        _ = audio_lang
        yt_dlp = _import_yt_dlp()
        # Omit strict `format` filter so yt-dlp returns all available formats in one round-trip;
        # `_extract_stream_urls` selects <=240p video and original audio downstream.
        attempts: tuple[tuple[str | None, list[str] | None], ...] = (
            (None, None),
            (None, ["tv", "web_safari"]),
            (None, ["mweb"]),
        )
        cookiefile: str | None = None
        last_exc: Exception | None = None
        try:
            if self._cookies_b64.strip():
                cookiefile = _write_temp_cookies_file(self._cookies_b64)
            for fmt, player_clients in attempts:
                opts = self._build_ydl_opts(fmt, cookiefile, player_clients=player_clients)
                try:
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        info = ydl.extract_info(watch_url, download=False)
                    if isinstance(info, dict) and info.get("formats"):
                        logger.info(
                            "yt-dlp resolved %d formats (clients=%s)",
                            len(info["formats"]),
                            player_clients or "default",
                        )
                        return info
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
                    category = _classify_ytdlp_error(str(exc))
                    if category in {
                        "bot_blocked",
                        "platform_age_restricted",
                        "private",
                        "not_found",
                        "is_live",
                    }:
                        raise
                    continue
        finally:
            if cookiefile is not None:
                cookie_dir = Path(cookiefile).parent
                shutil.rmtree(cookie_dir, ignore_errors=True)

        if last_exc is not None:
            raise last_exc
        raise InvalidVideoError("Failed to extract video metadata")

    # ------------------------------------------------------------------
    # MediaFetcher protocol implementation
    # ------------------------------------------------------------------
    async def _raise_from_negative_cache(self, reason: str) -> None:
        if reason == "is_live":
            raise UnsupportedLivestreamError("Livestream content is not supported")
        if reason == "platform_age_restricted":
            raise InvalidVideoError(
                "Video is age-restricted by the platform",
                error_code="PLATFORM_AGE_RESTRICTED",
                status_code=403,
            )
        raise InvalidVideoError(f"Video unavailable: {reason}")

    async def prepare(
        self,
        session_id: str,
        source: str,
        video_id: str,
        start_sec: float = 0.0,
        audio_lang: str | None = None,
    ) -> PreparedMediaInfo:
        """Prepare media metadata and validated CDN URLs (demo cache bypasses yt-dlp)."""
        del start_sec  # Reserved for future range-prefetch tuning.

        # 1. Demo-cache bypass FIRST (0 yt-dlp calls, unaffected by circuit breaker).
        if self._demo_cache.has_video(video_id):
            return PreparedMediaInfo(
                source=source,
                video_id=video_id,
                duration_sec=None,
                source_mode=SourceMode.DEMO_CACHE,
                estimated_ready_ms=0,
            )

        # 2. Enforce demo-only mode when live fetching is disabled.
        if self._demo_only_mode:
            raise DemoOnlyRestrictedError("Server is running in demo-only mode")

        # 3. Defeat leading-'-' argument injection (CWE-88) with fixed watch URL prefix.
        watch_url = build_youtube_watch_url(video_id)

        # 4. Check negative cache before hitting upstream.
        cached_reason = await self._state_store.get_negative_cache(source, video_id)
        if cached_reason is not None:
            await self._raise_from_negative_cache(cached_reason)

        # 5. Global yt-dlp circuit breaker.
        if self.is_circuit_open():
            raise YoutubeBotBlockedError("Upstream video source circuit breaker is open")

        # 6. Per-session cap: max 1 active prefetch per session.
        if session_id in self._active_sessions:
            raise ServiceBusyError("Session already has an active media prefetch")

        self._active_sessions.add(session_id)
        try:
            async with self._semaphore:
                if self.is_circuit_open():
                    raise YoutubeBotBlockedError("Upstream video source circuit breaker is open")
                try:
                    loop = asyncio.get_running_loop()
                    info = await asyncio.wait_for(
                        loop.run_in_executor(
                            self._executor,
                            self._extract_sync,
                            watch_url,
                            audio_lang,
                        ),
                        timeout=self._media_timeout_sec,
                    )
                except TimeoutError as exc:
                    raise YoutubeBotBlockedError("Media metadata extraction timed out") from exc
                except (UnsafeUrlError, InvalidVideoError, UnsupportedLivestreamError, YoutubeBotBlockedError):
                    raise
                except ImportError as exc:
                    raise ServiceBusyError("yt-dlp is not installed on this server") from exc
                except Exception as exc:  # noqa: BLE001
                    category = _classify_ytdlp_error(str(exc))
                    if category == "bot_blocked":
                        self._record_bot_error()
                        raise YoutubeBotBlockedError(
                            "Upstream video source temporarily blocked automated access"
                        ) from exc
                    if category == "platform_age_restricted":
                        raise InvalidVideoError(
                            "Video is age-restricted by the platform",
                            error_code="PLATFORM_AGE_RESTRICTED",
                            status_code=403,
                        ) from exc
                    if category == "is_live":
                        await self._state_store.set_negative_cache(
                            source, video_id, "is_live", self._negative_cache_ttl_sec
                        )
                        raise UnsupportedLivestreamError(
                            "Livestream content is not supported"
                        ) from exc
                    if category in {"private", "not_found"}:
                        await self._state_store.set_negative_cache(
                            source, video_id, category, self._negative_cache_ttl_sec
                        )
                        raise InvalidVideoError(f"Video unavailable: {category}") from exc
                    # Do not cache transient or unknown yt-dlp errors globally.
                    err_line = str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__
                    logger.warning(
                        "yt-dlp unclassified error for video_id=%s: %s (%s)",
                        video_id,
                        type(exc).__name__,
                        err_line,
                    )
                    raise InvalidVideoError("Video unavailable") from exc

            if bool(info.get("is_live")):
                await self._state_store.set_negative_cache(
                    source, video_id, "is_live", self._negative_cache_ttl_sec
                )
                raise UnsupportedLivestreamError("Livestream content is not supported")

            age_limit = info.get("age_limit")
            age_restricted = isinstance(age_limit, (int, float)) and age_limit >= 18

            video_url, audio_url = _extract_stream_urls(info, resolver=self._dns_resolver)
            self._store_stream_urls((session_id, video_id), video_url, audio_url)

            duration_raw = info.get("duration")
            duration_sec = float(duration_raw) if isinstance(duration_raw, (int, float)) else None
            language_raw = info.get("language")
            resolved_lang = language_raw if isinstance(language_raw, str) and language_raw else audio_lang

            return PreparedMediaInfo(
                source=source,
                video_id=video_id,
                duration_sec=duration_sec,
                is_live=False,
                age_restricted=age_restricted,
                audio_lang=resolved_lang,
                stream_url=video_url,
                source_mode=SourceMode.LIVE,
                estimated_ready_ms=2400,
            )
        finally:
            self._active_sessions.discard(session_id)

    async def cancel_session(self, session_id: str, video_id: str) -> None:
        """Cancel active subprocess and clear buffered state for (session_id, video_id)."""
        key = (session_id, video_id)
        proc = self.active_processes.pop(key, None)
        if proc is not None:
            _kill_process_group(proc)
            with contextlib.suppress(TimeoutError, OSError, ProcessLookupError):
                await asyncio.wait_for(proc.wait(), timeout=2.0)
        self._resolved_streams.pop(key, None)
        self.drop_buffer(f"{session_id}:{video_id}")
        self._active_sessions.discard(session_id)
