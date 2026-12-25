"""Lightweight cross-platform Local Helper Service (loopback-only) for ChildSafe AVT.

Runs on the user's machine (residential IP) to:
1. Resolve YouTube stream URLs via yt-dlp without hitting datacenter bot checks.
2. Cut tiny 2.0 s AV (.mp4) and <=10.0 s audio (.wav) chunks locally via ffmpeg.
3. Forward raw binary chunks + base64url JSON metadata to the Modal GPU backend.

Run:
    uv run python scripts/local_helper.py --modal-url https://<app>.modal.run
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import json
import logging
import os
import re
import shutil
import signal
import sys
import tempfile
import time
from collections import OrderedDict
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

# Allow running directly via `uv run python scripts/local_helper.py` with package=false.
_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from childsafe_api.core.errors import InvalidVideoError, UnsafeUrlError  # noqa: E402
from childsafe_api.core.net_guard import DnsResolver, validate_media_stream_url  # noqa: E402
from childsafe_api.core.security import build_youtube_watch_url  # noqa: E402
from childsafe_api.domain.models import VerdictType  # noqa: E402
from childsafe_api.schemas.av import AVInferRequest  # noqa: E402
from childsafe_api.schemas.prepare import VideoPrepareRequest, VideoPrepareResponse  # noqa: E402
from childsafe_api.schemas.transcript import TranscriptInferRequest  # noqa: E402
from childsafe_api.services.single_flight import SingleFlight  # noqa: E402

logger = logging.getLogger("childsafe.local_helper")

DEFAULT_EXTENSION_ID = "doobekkkkfpppkegogiihocbcpihbdbe"
DEFAULT_MODAL_URL = (
    "https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run"
)
DEFAULT_HELPER_PORT = 8000

_ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_ALLOWED_MODAL_SUFFIXES = (".modal.run", ".trycloudflare.com")
_EXTENSION_ID_RE = re.compile(r"^[a-p]{32}$")

_MAX_AV_CHUNK_BYTES = 2 * 1024 * 1024  # 2 MB
_MAX_TR_CHUNK_BYTES = 1 * 1024 * 1024  # 1 MB
_STREAM_CACHE_TTL_SEC = 15 * 60.0  # 15 minutes
_STREAM_CACHE_MAX_ENTRIES = 64
_LOCAL_BUF_MAX_VIDEOS = 3
_LOCAL_BUF_MAX_FILE_BYTES = 120 * 1024 * 1024  # 120 MB
_LOCAL_BUF_SKIPPED_MAX_ENTRIES = 64
_RESULT_CACHE_MAX_ENTRIES = 256
_RESULT_CACHE_TTL_SEC = 600.0  # 10 minutes
_AV_BUCKET_SEC = 2.0
_TR_BUCKET_SEC = 6.0
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
_STREAM_CHUNK_BYTES = 64 * 1024  # 64 KB
_YOUTUBE_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_DEFAULT_AV_DURATION_SEC = 2.0
_MAX_TR_DURATION_SEC = 10.0

_AGE_RESTRICTED_MARKERS = (
    "age-restricted",
    "age restricted",
    "confirm your age",
    "inappropriate for some users",
    "age verification",
)
_LIVE_MARKERS = (
    "is live",
    "live event",
    "live stream",
    "premiere",
)
_RETRYABLE_STREAM_ERROR_MARKERS = (
    "403",
    "404",
    "forbidden",
    "not found",
    "expired",
    "connection reset",
    "eof",
)


def _is_retryable_stream_error(err_msg: str) -> bool:
    """Return True when an ffmpeg error indicates a stale or expired stream URL."""
    lowered = err_msg.lower()
    return any(marker in lowered for marker in _RETRYABLE_STREAM_ERROR_MARKERS)


def validate_loopback_host(host: str) -> str:
    """Ensure the helper binds strictly to a loopback address (never 0.0.0.0 or LAN IP)."""
    if not isinstance(host, str):
        raise ValueError("Host must be a string")
    normalized = host.strip().lower()
    if normalized.startswith("[") and normalized.endswith("]"):
        normalized = normalized[1:-1]
    if normalized not in _ALLOWED_LOOPBACK_HOSTS:
        raise ValueError(
            f"Refusing to bind to non-loopback host {host!r}; "
            "allowed hosts are 127.0.0.1, localhost, ::1"
        )
    return normalized


def validate_modal_url(raw_url: str) -> str:
    """Validate upstream Modal/cloudflared/local-loopback URL (no creds, path, or query)."""
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise ValueError("Modal URL must not be empty")
    candidate = raw_url.strip()
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in candidate):
        raise ValueError("Modal URL must not contain control characters or whitespace")

    parsed = urlsplit(candidate)
    scheme = parsed.scheme.lower()
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Modal URL must not contain embedded credentials")
    if parsed.path not in ("", "/"):
        raise ValueError("Modal URL must not contain a path")
    if parsed.query or parsed.fragment:
        raise ValueError("Modal URL must not contain query parameters or fragments")

    hostname = (parsed.hostname or "").lower().rstrip(".")
    if not hostname:
        raise ValueError("Modal URL must include a hostname")

    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Modal URL contains an invalid port") from exc

    if scheme == "https":
        if not hostname.endswith(_ALLOWED_MODAL_SUFFIXES):
            raise ValueError(
                "HTTPS Modal URL host must end with .modal.run or .trycloudflare.com"
            )
        if port not in (None, 443):
            raise ValueError("HTTPS Modal URL must use default port 443")
        host_part = f"[{hostname}]" if ":" in hostname else hostname
        return f"https://{host_part}"

    if scheme == "http":
        if hostname not in _ALLOWED_LOOPBACK_HOSTS:
            raise ValueError(
                "HTTP Modal URL is allowed only for loopback hosts (127.0.0.1, localhost, ::1)"
            )
        if port is None or not (1 <= port <= 65535):
            raise ValueError("HTTP loopback Modal URL must specify a valid port (1-65535)")
        host_part = f"[{hostname}]" if ":" in hostname else hostname
        return f"http://{host_part}:{port}"

    raise ValueError("Modal URL scheme must be https or http (loopback only)")


def encode_meta_header(payload: dict[str, Any]) -> str:
    """Encode JSON metadata as base64url UTF-8 for the X-ChildSafe-Meta header."""
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _parse_host_header(raw_host: str) -> str:
    """Extract normalized hostname from an HTTP Host header."""
    value = raw_host.strip().lower()
    if value.startswith("["):
        end = value.find("]")
        if end == -1:
            return ""
        return value[1:end]
    return value.split(":", 1)[0]


def build_av_chunk_ffmpeg_cmd(
    video_url: str,
    start_sec: float,
    out_path: str | Path,
    *,
    duration_sec: float = _DEFAULT_AV_DURATION_SEC,
    audio_url: str | None = None,
    ffmpeg_bin: str = "ffmpeg",
    is_local: bool = False,
    stream_copy: bool = False,
    user_agent: str | None = None,
) -> list[str]:
    """Build a safe ffmpeg argv list to cut a 2.0 s 240p/8fps AV MP4 chunk (zero shell=True)."""
    safe_start = max(0.0, float(start_sec))
    safe_dur = max(0.1, min(float(duration_sec), _DEFAULT_AV_DURATION_SEC))
    ua = None if is_local else _sanitize_user_agent(user_agent)
    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
    ]
    if is_local:
        cmd.extend(["-protocol_whitelist", "file"])
    else:
        cmd.extend(
            [
                "-protocol_whitelist",
                "https,tls,tcp",
                "-tls_verify",
                "1",
                "-reconnect",
                "0",
            ]
        )
        if ua:
            cmd.extend(["-user_agent", ua])
    cmd.extend(["-ss", f"{safe_start:.3f}", "-i", video_url])
    if not is_local and audio_url and audio_url != video_url:
        if ua:
            cmd.extend(["-user_agent", ua])
        cmd.extend(
            [
                "-ss",
                f"{safe_start:.3f}",
                "-i",
                audio_url,
                "-map",
                "0:v:0",
                "-map",
                "1:a:0?",
            ]
        )
    if is_local and stream_copy:
        cmd.extend(
            [
                "-t",
                f"{safe_dur:.3f}",
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                "-f",
                "mp4",
                str(out_path),
            ]
        )
        return cmd
    if is_local:
        cmd.extend(
            [
                "-t",
                f"{safe_dur:.3f}",
                "-vf",
                "scale=224:224:flags=bilinear",
                "-r",
                "8",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "32",
                "-threads",
                "2",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-ar",
                "16000",
                "-ac",
                "1",
                "-b:a",
                "32k",
                "-movflags",
                "+faststart",
                "-f",
                "mp4",
                str(out_path),
            ]
        )
        return cmd
    cmd.extend(
        [
            "-t",
            f"{safe_dur:.3f}",
            "-vf",
            "scale=-2:240",
            "-r",
            "8",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "32",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-ar",
            "16000",
            "-ac",
            "1",
            "-b:a",
            "32k",
            "-movflags",
            "+faststart",
            "-f",
            "mp4",
            str(out_path),
        ]
    )
    return cmd


def build_tr_chunk_ffmpeg_cmd(
    audio_url: str,
    start_sec: float,
    end_sec: float,
    out_path: str | Path,
    *,
    ffmpeg_bin: str = "ffmpeg",
    is_local: bool = False,
    user_agent: str | None = None,
) -> list[str]:
    """Build a safe ffmpeg argv list to cut a <=10.0 s 16 kHz mono PCM WAV chunk."""
    safe_start = max(0.0, float(start_sec))
    safe_dur = max(0.1, min(float(end_sec) - safe_start, _MAX_TR_DURATION_SEC))
    ua = None if is_local else _sanitize_user_agent(user_agent)
    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
    ]
    if is_local:
        cmd.extend(["-protocol_whitelist", "file"])
    else:
        cmd.extend(
            [
                "-protocol_whitelist",
                "https,tls,tcp",
                "-tls_verify",
                "1",
                "-reconnect",
                "0",
            ]
        )
        if ua:
            cmd.extend(["-user_agent", ua])
    cmd.extend(
        [
            "-ss",
            f"{safe_start:.3f}",
            "-i",
            audio_url,
            "-t",
            f"{safe_dur:.3f}",
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            "-f",
            "wav",
            str(out_path),
        ]
    )
    return cmd


@dataclass(frozen=True)
class _CachedStream:
    video_url: str | None
    audio_url: str | None
    duration_sec: float | None
    age_restricted: bool
    expires_at: float
    user_agent: str | None = None


class _StreamCache:
    """Bounded LRU+TTL cache of validated YouTube CDN stream URLs."""

    def __init__(
        self,
        *,
        max_entries: int = _STREAM_CACHE_MAX_ENTRIES,
        ttl_sec: float = _STREAM_CACHE_TTL_SEC,
    ) -> None:
        self._max_entries = max(1, max_entries)
        self._ttl_sec = max(1.0, ttl_sec)
        self._entries: OrderedDict[str, _CachedStream] = OrderedDict()
        self._session_videos: dict[str, set[str]] = {}

    def get(self, video_id: str) -> _CachedStream | None:
        entry = self._entries.get(video_id)
        if entry is None:
            return None
        if time.monotonic() >= entry.expires_at:
            self._entries.pop(video_id, None)
            return None
        self._entries.move_to_end(video_id)
        return entry

    def put(
        self,
        video_id: str,
        *,
        session_id: str | None,
        video_url: str | None,
        audio_url: str | None,
        duration_sec: float | None,
        age_restricted: bool,
        user_agent: str | None = None,
    ) -> _CachedStream:
        now = time.monotonic()
        expired = [vid for vid, item in self._entries.items() if item.expires_at <= now]
        for vid in expired:
            self._entries.pop(vid, None)
        self._entries.pop(video_id, None)
        while len(self._entries) >= self._max_entries:
            self._entries.popitem(last=False)
        entry = _CachedStream(
            video_url=video_url,
            audio_url=audio_url,
            duration_sec=duration_sec,
            age_restricted=age_restricted,
            expires_at=now + self._ttl_sec,
            user_agent=user_agent,
        )
        self._entries[video_id] = entry
        if session_id:
            self._session_videos.setdefault(session_id, set()).add(video_id)
        return entry

    def clear(self, *, session_id: str | None = None, video_id: str | None = None) -> None:
        if video_id:
            self._entries.pop(video_id, None)
        if session_id:
            vids = self._session_videos.pop(session_id, set())
            for vid in vids:
                self._entries.pop(vid, None)


class _LocalResultCache:
    """Bounded LRU+TTL cache for quantized AV/transcript JSON responses."""

    def __init__(
        self,
        *,
        max_entries: int = _RESULT_CACHE_MAX_ENTRIES,
        ttl_sec: float = _RESULT_CACHE_TTL_SEC,
    ) -> None:
        self._max_entries = max(1, max_entries)
        self._ttl_sec = max(1.0, ttl_sec)
        self._entries: OrderedDict[tuple[str, str, int], tuple[bytes, float]] = OrderedDict()

    def get(self, key: tuple[str, str, int]) -> bytes | None:
        item = self._entries.get(key)
        if item is None:
            return None
        payload, expires_at = item
        if time.monotonic() >= expires_at:
            self._entries.pop(key, None)
            return None
        self._entries.move_to_end(key)
        return payload

    def put(self, key: tuple[str, str, int], payload: bytes) -> None:
        now = time.monotonic()
        expired = [k for k, (_, exp) in self._entries.items() if exp <= now]
        for k in expired:
            self._entries.pop(k, None)
        self._entries.pop(key, None)
        while len(self._entries) >= self._max_entries:
            self._entries.popitem(last=False)
        self._entries[key] = (payload, now + self._ttl_sec)


def _build_cached_result_response(
    raw_json: bytes,
    t0: float,
    *,
    is_av: bool,
) -> Response | None:
    """Build a 200 JSONResponse from a cached response payload."""
    try:
        parsed = json.loads(raw_json)
    except (ValueError, TypeError):
        return None
    if not isinstance(parsed, dict):
        return None
    if is_av:
        parsed["cache_hit"] = True
    parsed["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)
    return JSONResponse(status_code=200, content=parsed)


def _sanitize_user_agent(raw: object) -> str | None:
    """Strip control characters from a User-Agent header value."""
    if not isinstance(raw, str):
        return None
    cleaned = "".join(ch for ch in raw if 0x20 <= ord(ch) <= 0x7E).strip()
    return cleaned or None


def _validate_buffer_video_id(video_id: str) -> str:
    """Validate that video_id is a strict 11-char YouTube ID (prevents path traversal)."""
    if not isinstance(video_id, str) or not _YOUTUBE_VIDEO_ID_RE.fullmatch(video_id):
        raise ValueError("Invalid video_id for local media buffer")
    return video_id


class _LocalMediaBuffer:
    """Bounded LRU cache of locally downloaded video files in a dedicated temp directory."""

    def __init__(self, *, max_videos: int = _LOCAL_BUF_MAX_VIDEOS) -> None:
        self._max_videos = max(1, max_videos)
        self._tmpdir = tempfile.TemporaryDirectory(prefix="childsafe_buf_")
        self._entries: OrderedDict[str, Path] = OrderedDict()
        self._cleaned = False

    @property
    def directory(self) -> Path:
        return Path(self._tmpdir.name)

    def get(self, video_id: str) -> Path | None:
        if self._cleaned or not isinstance(video_id, str) or not _YOUTUBE_VIDEO_ID_RE.fullmatch(video_id):
            return None
        path = self._entries.get(video_id)
        if path is None:
            return None
        if not path.is_file():
            self._entries.pop(video_id, None)
            return None
        self._entries.move_to_end(video_id)
        return path

    def put(self, video_id: str, path: Path) -> Path:
        vid = _validate_buffer_video_id(video_id)
        existing = self._entries.pop(vid, None)
        if existing is not None and existing != path:
            existing.unlink(missing_ok=True)
        while len(self._entries) >= self._max_videos:
            _, evicted_path = self._entries.popitem(last=False)
            evicted_path.unlink(missing_ok=True)
        self._entries[vid] = path
        return path

    def remove(self, video_id: str) -> None:
        if not isinstance(video_id, str) or not _YOUTUBE_VIDEO_ID_RE.fullmatch(video_id):
            return
        path = self._entries.pop(video_id, None)
        if path is not None:
            path.unlink(missing_ok=True)

    def cleanup(self) -> None:
        if self._cleaned:
            return
        self._cleaned = True
        for path in self._entries.values():
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
        self._entries.clear()
        with contextlib.suppress(OSError):
            self._tmpdir.cleanup()


def _cleanup_video_files(out_dir: Path, video_id: str) -> None:
    """Remove any downloaded or partial files for video_id in out_dir."""
    if not _YOUTUBE_VIDEO_ID_RE.fullmatch(video_id):
        return
    for candidate in out_dir.glob(f"{video_id}.*"):
        if candidate.is_file():
            with contextlib.suppress(OSError):
                candidate.unlink(missing_ok=True)


def _download_video_to_buffer_sync(
    watch_url: str,
    out_dir: Path,
    video_id: str,
    *,
    max_bytes: int,
    timeout_sec: float,
) -> Path | None:
    """Download a <=360p muxed video into out_dir via yt-dlp; return Path or None."""
    vid = _validate_buffer_video_id(video_id)
    import yt_dlp  # type: ignore[import-not-found]

    opts: dict[str, Any] = {
        "format": (
            "best[ext=mp4][height<=360][acodec!=none][vcodec!=none]/"
            "best[height<=360][acodec!=none][vcodec!=none]/"
            "best[height<=240][acodec!=none][vcodec!=none]"
        ),
        "max_filesize": max_bytes,
        "noplaylist": True,
        "allowed_extractors": ["youtube"],
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": timeout_sec,
        "outtmpl": str(out_dir / f"{vid}.%(ext)s"),
    }
    node_path = shutil.which("node")
    if node_path:
        opts["js_runtimes"] = {"node": {"path": node_path}}

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([watch_url])
    except Exception as exc:  # noqa: BLE001
        logger.debug("Local buffer download failed for video_id=%s (%s)", vid, type(exc).__name__)
        _cleanup_video_files(out_dir, vid)
        return None

    candidates = [
        p
        for p in out_dir.glob(f"{vid}.*")
        if p.is_file() and p.suffix.lower() not in (".part", ".ytdl")
    ]
    for candidate in candidates:
        try:
            size = candidate.stat().st_size
        except OSError:
            continue
        if 0 < size <= max_bytes:
            return candidate

    _cleanup_video_files(out_dir, vid)
    return None


async def _download_muxed_stream_async(
    url: str,
    out_dir: Path,
    video_id: str,
    *,
    max_bytes: int = _LOCAL_BUF_MAX_FILE_BYTES,
    timeout_sec: float = 60.0,
    user_agent: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    dns_resolver: DnsResolver | None = None,
    max_redirects: int = 3,
) -> Path | None:
    """Stream a validated muxed MP4 stream to out_dir with SSRF-safe redirects."""
    vid = _validate_buffer_video_id(video_id)
    part_path = out_dir / f"{vid}.mp4.part"
    final_path = out_dir / f"{vid}.mp4"
    headers: dict[str, str] = {}
    safe_ua = _sanitize_user_agent(user_agent)
    if safe_ua is not None:
        headers["User-Agent"] = safe_ua

    current_url = url
    max_hops = max(0, int(max_redirects))
    timeout = httpx.Timeout(timeout_sec, connect=min(10.0, timeout_sec))

    try:
        async with httpx.AsyncClient(
            timeout=timeout,
            transport=transport,
            follow_redirects=False,
        ) as client:
            for hop in range(max_hops + 1):
                try:
                    safe_url = validate_media_stream_url(current_url, resolver=dns_resolver)
                except UnsafeUrlError:
                    logger.debug(
                        "Local buffer download aborted (unsafe URL) for video_id=%s hop=%d",
                        vid,
                        hop,
                    )
                    part_path.unlink(missing_ok=True)
                    return None

                async with client.stream("GET", safe_url, headers=headers) as resp:
                    if resp.status_code in _REDIRECT_STATUS_CODES:
                        location = resp.headers.get("location")
                        if not location or hop >= max_hops:
                            logger.debug(
                                "Local buffer download aborted (redirect limit/missing Location) "
                                "for video_id=%s status=%d hop=%d",
                                vid,
                                resp.status_code,
                                hop,
                            )
                            part_path.unlink(missing_ok=True)
                            return None
                        current_url = urljoin(safe_url, location)
                        continue

                    if resp.status_code != 200:
                        logger.debug(
                            "Local buffer download aborted for video_id=%s status=%d",
                            vid,
                            resp.status_code,
                        )
                        part_path.unlink(missing_ok=True)
                        return None

                    raw_len = resp.headers.get("content-length")
                    if raw_len is not None:
                        try:
                            declared_len = int(raw_len.strip())
                        except ValueError:
                            declared_len = -1
                        if declared_len > max_bytes:
                            logger.debug(
                                "Local buffer download skipped (Content-Length=%d > cap=%d) "
                                "for video_id=%s",
                                declared_len,
                                max_bytes,
                                vid,
                            )
                            part_path.unlink(missing_ok=True)
                            return None

                    total = 0
                    with part_path.open("wb") as fh:
                        async for chunk in resp.aiter_bytes(_STREAM_CHUNK_BYTES):
                            if not chunk:
                                continue
                            total += len(chunk)
                            if total > max_bytes:
                                logger.debug(
                                    "Local buffer download aborted (stream exceeded cap=%d) "
                                    "for video_id=%s",
                                    max_bytes,
                                    vid,
                                )
                                break
                            fh.write(chunk)
                    if total <= 0 or total > max_bytes:
                        part_path.unlink(missing_ok=True)
                        return None
                    os.replace(part_path, final_path)
                    return final_path
    except asyncio.CancelledError:
        part_path.unlink(missing_ok=True)
        raise
    except (TimeoutError, httpx.HTTPError, OSError) as exc:
        logger.debug(
            "Local buffer download failed for video_id=%s (%s)",
            vid,
            type(exc).__name__,
        )
        part_path.unlink(missing_ok=True)
        return None

    part_path.unlink(missing_ok=True)
    return None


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


def _extract_ytdlp_info_sync(watch_url: str, timeout_sec: float) -> dict[str, Any]:
    """Run yt-dlp metadata extraction using the user's residential IP."""
    import yt_dlp  # type: ignore[import-not-found]

    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "ignoreerrors": False,
        "noplaylist": True,
        "allowed_extractors": ["youtube"],
        "socket_timeout": timeout_sec,
        "format": "best[height<=360][acodec!=none][vcodec!=none]/bestvideo[height<=240]+bestaudio/best[height<=480]/best",
    }
    node_path = shutil.which("node")
    if node_path:
        opts["js_runtimes"] = {"node": {"path": node_path}}

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(watch_url, download=False)
    if not isinstance(info, dict):
        raise InvalidVideoError("Failed to extract video metadata")
    return info


def _extract_stream_urls_from_info(
    info: dict[str, Any],
    *,
    dns_resolver: DnsResolver | None = None,
) -> tuple[str | None, str | None]:
    """Prefer muxed <=360p stream (single HTTPS connection), else <=240p video + audio."""
    muxed_candidates: list[dict[str, Any]] = []
    for key in ("formats", "requested_formats"):
        entries = info.get(key)
        if not isinstance(entries, list):
            continue
        for fmt in entries:
            if (
                isinstance(fmt, dict)
                and isinstance(fmt.get("url"), str)
                and fmt["url"]
                and fmt.get("vcodec") not in (None, "none")
                and fmt.get("acodec") not in (None, "none")
                and (fmt.get("height") or 9999) <= 360
            ):
                muxed_candidates.append(fmt)

    if muxed_candidates:
        best_muxed = max(muxed_candidates, key=lambda f: f.get("height") or 0)
        validated_muxed = validate_media_stream_url(str(best_muxed["url"]), resolver=dns_resolver)
        return validated_muxed, validated_muxed

    video_url: str | None = None
    audio_url: str | None = None

    requested = info.get("requested_formats")
    if isinstance(requested, list):
        for fmt in requested:
            if not isinstance(fmt, dict):
                continue
            raw_url = fmt.get("url")
            if not isinstance(raw_url, str) or not raw_url:
                continue
            vcodec = fmt.get("vcodec")
            acodec = fmt.get("acodec")
            if vcodec and vcodec != "none" and video_url is None:
                video_url = validate_media_stream_url(raw_url, resolver=dns_resolver)
            elif acodec and acodec != "none" and audio_url is None:
                audio_url = validate_media_stream_url(raw_url, resolver=dns_resolver)

    if video_url is None or audio_url is None:
        formats = info.get("formats")
        if isinstance(formats, list):
            video_candidates = [
                f
                for f in formats
                if isinstance(f, dict)
                and f.get("url")
                and f.get("vcodec") not in (None, "none")
                and (f.get("height") or 9999) <= 240
            ]
            if video_url is None and video_candidates:
                best_v = max(video_candidates, key=lambda f: f.get("height") or 0)
                video_url = validate_media_stream_url(str(best_v["url"]), resolver=dns_resolver)
            audio_candidates = [
                f
                for f in formats
                if isinstance(f, dict)
                and f.get("url")
                and f.get("acodec") not in (None, "none")
                and f.get("vcodec") in (None, "none")
            ]
            if audio_url is None and audio_candidates:
                best_a = max(audio_candidates, key=lambda f: f.get("abr") or 0)
                audio_url = validate_media_stream_url(str(best_a["url"]), resolver=dns_resolver)

    if video_url is None:
        raw_top = info.get("url")
        if isinstance(raw_top, str) and raw_top:
            validated = validate_media_stream_url(raw_top, resolver=dns_resolver)
            video_url = validated
            if audio_url is None:
                audio_url = validated

    if audio_url is None and video_url is not None:
        audio_url = video_url

    return video_url, audio_url


async def _run_ffmpeg_to_bytes(
    cmd: list[str],
    out_path: Path,
    *,
    max_bytes: int,
    timeout_sec: float,
) -> bytes:
    """Execute ffmpeg argv safely (no shell), enforce timeout and max byte cap."""
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=(os.name != "nt"),
    )
    try:
        _, stderr_bytes = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
    except (TimeoutError, asyncio.CancelledError):
        _kill_process_group(proc)
        with contextlib.suppress(TimeoutError, OSError, ProcessLookupError):
            await asyncio.wait_for(proc.wait(), timeout=2.0)
        raise

    if proc.returncode != 0:
        err_preview = (stderr_bytes or b"").decode("utf-8", errors="replace").splitlines()
        # Avoid leaking signed URLs in logs.
        msg = err_preview[0][:120] if err_preview else f"exit={proc.returncode}"
        if "http" in msg.lower() or "googlevideo" in msg.lower():
            raw_lower = (stderr_bytes or b"").decode("utf-8", errors="replace").lower()
            matched = next(
                (m for m in _RETRYABLE_STREAM_ERROR_MARKERS if m in raw_lower),
                None,
            )
            msg = (
                f"ffmpeg failed (exit={proc.returncode}, {matched})"
                if matched
                else f"ffmpeg failed (exit={proc.returncode})"
            )
        raise RuntimeError(msg)

    if not out_path.is_file():
        raise RuntimeError("ffmpeg did not produce an output chunk")

    size = out_path.stat().st_size
    if size <= 0:
        raise RuntimeError("ffmpeg produced an empty chunk")
    if size > max_bytes:
        raise ValueError(f"Chunk size {size} exceeds cap {max_bytes}")

    return out_path.read_bytes()


def _error_response(status_code: int, error_code: str, detail: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error_code": error_code, "detail": detail},
    )


def _error_payload(status_code: int, error_code: str, detail: str) -> tuple[int, bytes, str]:
    body = json.dumps(
        {"error_code": error_code, "detail": detail},
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return status_code, body, "application/json"


def _httpx_response_payload(resp: httpx.Response) -> tuple[int, bytes, str]:
    content_type = resp.headers.get("content-type", "application/json")
    media_type = content_type.split(";", 1)[0].strip() or "application/json"
    return resp.status_code, resp.content, media_type


def _upstream_headers(
    *,
    demo_code: str,
    incoming_demo_code: str | None = None,
    meta_payload: dict[str, Any] | None = None,
    content_type: str | None = None,
) -> dict[str, str]:
    headers: dict[str, str] = {}
    if content_type:
        headers["Content-Type"] = content_type
    effective_code = (
        incoming_demo_code.strip()
        if incoming_demo_code and incoming_demo_code.strip()
        else demo_code
    )
    if effective_code:
        headers["X-Demo-Code"] = effective_code
    if meta_payload is not None:
        headers["X-ChildSafe-Meta"] = encode_meta_header(meta_payload)
    return headers


def _relay_httpx_response(resp: httpx.Response) -> Response:
    content_type = resp.headers.get("content-type", "application/json")
    return Response(
        content=resp.content,
        status_code=resp.status_code,
        media_type=content_type.split(";", 1)[0].strip() or "application/json",
    )


def create_helper_app(
    modal_url: str,
    *,
    demo_code: str = "",
    allowed_extension_id: str = DEFAULT_EXTENSION_ID,
    transport: httpx.AsyncBaseTransport | None = None,
    dns_resolver: DnsResolver | None = None,
    ffmpeg_timeout_sec: float = 20.0,
    ytdlp_timeout_sec: float = 15.0,
) -> FastAPI:
    """Create the FastAPI Local Helper application."""
    validated_modal_url = validate_modal_url(modal_url)
    ext_id = (allowed_extension_id or "").strip().lower()
    if not _EXTENSION_ID_RE.fullmatch(ext_id):
        raise ValueError("allowed_extension_id must be a 32-char Chrome extension ID (a-p)")

    cache = _StreamCache()
    result_cache = _LocalResultCache()
    local_buffer = _LocalMediaBuffer()
    single_flight = SingleFlight()
    ffmpeg_sem = asyncio.Semaphore(2)
    video_locks: dict[str, asyncio.Lock] = {}
    skipped_buffer_videos: OrderedDict[str, None] = OrderedDict()
    prefetch_tasks: dict[str, asyncio.Task[Path | None]] = {}
    executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="helper_ytdlp")
    client_holder: dict[str, httpx.AsyncClient] = {}

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        client_holder["client"] = httpx.AsyncClient(
            base_url=validated_modal_url,
            timeout=httpx.Timeout(30.0, connect=10.0),
            transport=transport,
            follow_redirects=False,
        )
        try:
            yield
        finally:
            pending = list(prefetch_tasks.values())
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            local_buffer.cleanup()
            await client_holder["client"].aclose()
            executor.shutdown(wait=False)

    app = FastAPI(title="ChildSafe Local Helper", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[f"chrome-extension://{ext_id}"],
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-Demo-Code", "X-Request-Id"],
    )

    @app.middleware("http")
    async def _guard_host_header(request: Request, call_next: Any) -> Response:
        raw_host = request.headers.get("host")
        if raw_host is not None:
            parsed_host = _parse_host_header(raw_host)
            if parsed_host not in _ALLOWED_LOOPBACK_HOSTS:
                return _error_response(403, "FORBIDDEN_HOST", "Non-loopback Host header rejected")
        return await call_next(request)

    def _get_client() -> httpx.AsyncClient:
        return client_holder["client"]

    def _get_video_lock(video_id: str) -> asyncio.Lock:
        lock = video_locks.get(video_id)
        if lock is None:
            lock = asyncio.Lock()
            video_locks[video_id] = lock
        return lock

    def _mark_buffer_skipped(video_id: str) -> None:
        skipped_buffer_videos.pop(video_id, None)
        while len(skipped_buffer_videos) >= _LOCAL_BUF_SKIPPED_MAX_ENTRIES:
            skipped_buffer_videos.popitem(last=False)
        skipped_buffer_videos[video_id] = None

    async def _prefetch_muxed_stream(video_id: str, stream: _CachedStream) -> Path | None:
        if not stream.video_url or stream.video_url != stream.audio_url:
            return None
        if local_buffer.get(video_id) is not None or video_id in skipped_buffer_videos:
            return None

        lock = _get_video_lock(video_id)
        async with lock:
            cached_path = local_buffer.get(video_id)
            if cached_path is not None:
                return cached_path
            if video_id in skipped_buffer_videos:
                return None

            download_timeout = max(ytdlp_timeout_sec * 4.0, 60.0)
            try:
                downloaded = await asyncio.wait_for(
                    _download_muxed_stream_async(
                        stream.video_url,
                        local_buffer.directory,
                        video_id,
                        max_bytes=_LOCAL_BUF_MAX_FILE_BYTES,
                        timeout_sec=download_timeout,
                        user_agent=stream.user_agent,
                        dns_resolver=dns_resolver,
                    ),
                    timeout=download_timeout,
                )
            except asyncio.CancelledError:
                _cleanup_video_files(local_buffer.directory, video_id)
                raise
            except TimeoutError:
                logger.info(
                    "Local buffer prefetch timed out for video_id=%s",
                    video_id,
                )
                _cleanup_video_files(local_buffer.directory, video_id)
                _mark_buffer_skipped(video_id)
                return None

            if downloaded is None:
                _mark_buffer_skipped(video_id)
                return None

            return local_buffer.put(video_id, downloaded)

    def _schedule_prefetch(video_id: str, stream: _CachedStream | None = None) -> None:
        if not isinstance(video_id, str) or not _YOUTUBE_VIDEO_ID_RE.fullmatch(video_id):
            return
        if stream is None or not stream.video_url or stream.video_url != stream.audio_url:
            return
        if local_buffer.get(video_id) is not None or video_id in skipped_buffer_videos:
            return

        # Cancel any running prefetch for an older video when tab-surfing.
        for other_vid, other_task in list(prefetch_tasks.items()):
            if other_vid != video_id and not other_task.done():
                other_task.cancel()

        existing = prefetch_tasks.get(video_id)
        if existing is not None and not existing.done():
            return

        task = asyncio.create_task(_prefetch_muxed_stream(video_id, stream))
        prefetch_tasks[video_id] = task

        def _on_done(t: asyncio.Task[Path | None]) -> None:
            if prefetch_tasks.get(video_id) is t:
                prefetch_tasks.pop(video_id, None)
            if not t.cancelled():
                exc = t.exception()
                if exc is not None:
                    logger.debug(
                        "Prefetch task failed for video_id=%s (%s)",
                        video_id,
                        type(exc).__name__,
                    )

        task.add_done_callback(_on_done)

    async def _resolve_stream(
        video_id: str,
        *,
        session_id: str | None = None,
        force_refresh: bool = False,
    ) -> _CachedStream:
        watch_url = build_youtube_watch_url(video_id)
        if not force_refresh:
            cached = cache.get(video_id)
            if cached is not None:
                return cached

        async def _do_resolve() -> _CachedStream:
            if not force_refresh:
                cached_inner = cache.get(video_id)
                if cached_inner is not None:
                    return cached_inner

            loop = asyncio.get_running_loop()
            info = await asyncio.wait_for(
                loop.run_in_executor(
                    executor, _extract_ytdlp_info_sync, watch_url, ytdlp_timeout_sec
                ),
                timeout=ytdlp_timeout_sec,
            )
            if bool(info.get("is_live")):
                raise ValueError("UNSUPPORTED_LIVESTREAM")

            age_limit = info.get("age_limit")
            age_restricted = isinstance(age_limit, (int, float)) and age_limit >= 18
            if age_restricted:
                return cache.put(
                    video_id,
                    session_id=session_id,
                    video_url=None,
                    audio_url=None,
                    duration_sec=float(info["duration"])
                    if isinstance(info.get("duration"), (int, float))
                    else None,
                    age_restricted=True,
                )

            video_url, audio_url = _extract_stream_urls_from_info(info, dns_resolver=dns_resolver)
            duration_raw = info.get("duration")
            duration_sec = float(duration_raw) if isinstance(duration_raw, (int, float)) else None
            http_headers = info.get("http_headers")
            user_agent = (
                _sanitize_user_agent(http_headers.get("User-Agent"))
                if isinstance(http_headers, dict)
                else None
            )
            return cache.put(
                video_id,
                session_id=session_id,
                video_url=video_url,
                audio_url=audio_url,
                duration_sec=duration_sec,
                age_restricted=False,
                user_agent=user_agent,
            )

        if force_refresh:
            return await _do_resolve()
        return await single_flight.run(f"prepare:{video_id}", _do_resolve)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "mode": "local_helper"}

    @app.get("/readyz")
    async def readyz(request: Request) -> Response:
        try:
            resp = await _get_client().get(
                "/readyz",
                headers=_upstream_headers(
                    demo_code=demo_code,
                    incoming_demo_code=request.headers.get("X-Demo-Code"),
                ),
            )
            return _relay_httpx_response(resp)
        except httpx.HTTPError:
            return _error_response(502, "UPSTREAM_UNREACHABLE", "Backend is unreachable")

    @app.get("/api/v1/video/{video_id}/status")
    async def video_status(video_id: str, request: Request) -> Response:
        try:
            build_youtube_watch_url(video_id)
        except InvalidVideoError as exc:
            return _error_response(400, exc.error_code, exc.detail)
        try:
            resp = await _get_client().get(
                f"/api/v1/video/{video_id}/status",
                headers=_upstream_headers(
                    demo_code=demo_code,
                    incoming_demo_code=request.headers.get("X-Demo-Code"),
                ),
            )
            return _relay_httpx_response(resp)
        except httpx.HTTPError:
            return _error_response(502, "UPSTREAM_UNREACHABLE", "Backend is unreachable")

    @app.post("/api/v1/url/check")
    async def url_check(request: Request) -> Response:
        body = await request.body()
        try:
            resp = await _get_client().post(
                "/api/v1/url/check",
                content=body,
                headers=_upstream_headers(
                    demo_code=demo_code,
                    incoming_demo_code=request.headers.get("X-Demo-Code"),
                    content_type="application/json",
                ),
            )
            return _relay_httpx_response(resp)
        except httpx.HTTPError:
            return _error_response(502, "UPSTREAM_UNREACHABLE", "Backend is unreachable")

    @app.post("/api/v1/session/reset")
    async def session_reset(request: Request) -> Response:
        body = await request.body()
        # Keep _StreamCache across seeks so scrubbing does not re-run yt-dlp.
        try:
            resp = await _get_client().post(
                "/api/v1/session/reset",
                content=body,
                headers=_upstream_headers(
                    demo_code=demo_code,
                    incoming_demo_code=request.headers.get("X-Demo-Code"),
                    content_type="application/json",
                ),
            )
            return _relay_httpx_response(resp)
        except httpx.HTTPError:
            return _error_response(502, "UPSTREAM_UNREACHABLE", "Backend is unreachable")

    @app.post("/api/v1/video/prepare", response_model=VideoPrepareResponse)
    async def video_prepare(req: VideoPrepareRequest) -> Response:
        try:
            stream = await _resolve_stream(req.video_id, session_id=str(req.session_id))
        except InvalidVideoError as exc:
            return _error_response(400, exc.error_code, exc.detail)
        except UnsafeUrlError as exc:
            return _error_response(400, exc.error_code, exc.detail)
        except TimeoutError:
            return _error_response(504, "PREPARE_TIMEOUT", "yt-dlp metadata extraction timed out")
        except ImportError:
            return _error_response(503, "YTDLP_MISSING", "yt-dlp is not installed locally")
        except ValueError as exc:
            if str(exc) == "UNSUPPORTED_LIVESTREAM":
                return _error_response(
                    400, "UNSUPPORTED_LIVESTREAM", "Livestream content is not supported"
                )
            return _error_response(400, "INVALID_VIDEO", str(exc))
        except Exception as exc:  # noqa: BLE001
            lowered = str(exc).lower()
            if any(marker in lowered for marker in _LIVE_MARKERS):
                return _error_response(
                    400, "UNSUPPORTED_LIVESTREAM", "Livestream content is not supported"
                )
            if any(marker in lowered for marker in _AGE_RESTRICTED_MARKERS):
                resp_model = VideoPrepareResponse(
                    status="blocked",
                    verdict=VerdictType.HARD_BLOCK,
                    reason="platform_age_restricted",
                    estimated_ready_ms=0,
                )
                return JSONResponse(content=resp_model.model_dump())
            logger.warning("yt-dlp prepare failed for video_id=%s (%s)", req.video_id, type(exc).__name__)
            return _error_response(502, "PREPARE_FAILED", "Failed to prepare video stream")

        if stream.age_restricted:
            resp_model = VideoPrepareResponse(
                status="blocked",
                verdict=VerdictType.HARD_BLOCK,
                reason="platform_age_restricted",
                estimated_ready_ms=0,
            )
            return JSONResponse(content=resp_model.model_dump())

        resp_model = VideoPrepareResponse(
            status="ready",
            verdict=VerdictType.UNKNOWN,
            estimated_ready_ms=2400,
        )
        return JSONResponse(content=resp_model.model_dump())

    @app.post("/api/v1/infer/av")
    async def infer_av(req: AVInferRequest, request: Request) -> Response:
        t0 = time.perf_counter()
        if req.source == "youtube":
            try:
                build_youtube_watch_url(req.video_id)
            except InvalidVideoError as exc:
                return _error_response(400, exc.error_code, exc.detail)

        av_win_idx = int(req.timestamp_sec // _AV_BUCKET_SEC)
        cache_key = ("av", req.video_id, av_win_idx)
        if not req.is_ad:
            cached_json = result_cache.get(cache_key)
            if cached_json is not None:
                hit_resp = _build_cached_result_response(cached_json, t0, is_av=True)
                if hit_resp is not None:
                    return hit_resp

        incoming_demo_code = request.headers.get("X-Demo-Code")

        async def _run_av_once() -> tuple[int, bytes, str]:
            if not req.is_ad:
                cached_inner = result_cache.get(cache_key)
                if cached_inner is not None:
                    hit_inner = _build_cached_result_response(cached_inner, t0, is_av=True)
                    if hit_inner is not None:
                        return (
                            hit_inner.status_code,
                            bytes(hit_inner.body),
                            hit_inner.media_type or "application/json",
                        )

            chunk_bytes = b""
            resolved_stream: _CachedStream | None = None
            local_path = local_buffer.get(req.video_id) if req.source == "youtube" else None
            if local_path is not None:
                with tempfile.TemporaryDirectory(prefix="childsafe_av_") as tmpdir:
                    out_path = Path(tmpdir) / "chunk.mp4"
                    cmd = build_av_chunk_ffmpeg_cmd(
                        str(local_path),
                        req.timestamp_sec,
                        out_path,
                        duration_sec=req.window_sec,
                        is_local=True,
                        stream_copy=False,
                    )
                    try:
                        async with ffmpeg_sem:
                            chunk_bytes = await _run_ffmpeg_to_bytes(
                                cmd,
                                out_path,
                                max_bytes=_MAX_AV_CHUNK_BYTES,
                                timeout_sec=ffmpeg_timeout_sec,
                            )
                    except TimeoutError:
                        return _error_payload(
                            504, "FFMPEG_TIMEOUT", "AV chunk extraction timed out"
                        )
                    except FileNotFoundError:
                        return _error_payload(
                            503, "FFMPEG_MISSING", "ffmpeg is not installed locally"
                        )
                    except ValueError as exc:
                        return _error_payload(413, "CHUNK_TOO_LARGE", str(exc))
                    except RuntimeError as exc:
                        logger.warning(
                            "AV local ffmpeg failed for video_id=%s: %s", req.video_id, exc
                        )
                        return _error_payload(502, "FFMPEG_ERROR", "Failed to extract AV chunk")
            else:
                for attempt in range(2):
                    try:
                        stream = await _resolve_stream(
                            req.video_id,
                            session_id=str(req.session_id),
                            force_refresh=(attempt > 0),
                        )
                        resolved_stream = stream
                    except UnsafeUrlError as exc:
                        return _error_payload(400, exc.error_code, exc.detail)
                    except ValueError as exc:
                        if str(exc) == "UNSUPPORTED_LIVESTREAM":
                            return _error_payload(
                                400,
                                "UNSUPPORTED_LIVESTREAM",
                                "Livestream content is not supported",
                            )
                        return _error_payload(400, "INVALID_VIDEO", str(exc))
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "AV stream resolve failed for video_id=%s (%s)",
                            req.video_id,
                            type(exc).__name__,
                        )
                        return _error_payload(
                            502, "PREPARE_FAILED", "Failed to resolve video stream"
                        )

                    if not stream.video_url:
                        return _error_payload(
                            403, "PLATFORM_AGE_RESTRICTED", "Video stream unavailable"
                        )

                    try:
                        safe_video_url = validate_media_stream_url(
                            stream.video_url, resolver=dns_resolver
                        )
                        safe_audio_url = (
                            validate_media_stream_url(stream.audio_url, resolver=dns_resolver)
                            if stream.audio_url
                            else None
                        )
                    except UnsafeUrlError as exc:
                        return _error_payload(400, exc.error_code, exc.detail)

                    with tempfile.TemporaryDirectory(prefix="childsafe_av_") as tmpdir:
                        out_path = Path(tmpdir) / "chunk.mp4"
                        cmd = build_av_chunk_ffmpeg_cmd(
                            safe_video_url,
                            req.timestamp_sec,
                            out_path,
                            duration_sec=req.window_sec,
                            audio_url=safe_audio_url,
                            user_agent=stream.user_agent,
                        )
                        try:
                            async with ffmpeg_sem:
                                chunk_bytes = await _run_ffmpeg_to_bytes(
                                    cmd,
                                    out_path,
                                    max_bytes=_MAX_AV_CHUNK_BYTES,
                                    timeout_sec=ffmpeg_timeout_sec,
                                )
                            break
                        except TimeoutError:
                            return _error_payload(
                                504, "FFMPEG_TIMEOUT", "AV chunk extraction timed out"
                            )
                        except ValueError as exc:
                            return _error_payload(413, "CHUNK_TOO_LARGE", str(exc))
                        except FileNotFoundError:
                            return _error_payload(
                                503, "FFMPEG_MISSING", "ffmpeg is not installed locally"
                            )
                        except RuntimeError as exc:
                            if attempt == 0 and _is_retryable_stream_error(str(exc)):
                                logger.info(
                                    "AV ffmpeg hit retryable stream error for video_id=%s; refreshing stream URL once",
                                    req.video_id,
                                )
                                cache.clear(video_id=req.video_id)
                                continue
                            logger.warning(
                                "AV ffmpeg failed for video_id=%s: %s", req.video_id, exc
                            )
                            return _error_payload(502, "FFMPEG_ERROR", "Failed to extract AV chunk")

            meta = req.model_dump(mode="json")
            try:
                resp = await _get_client().post(
                    "/api/v1/infer/av-chunk",
                    content=chunk_bytes,
                    headers=_upstream_headers(
                        demo_code=demo_code,
                        incoming_demo_code=incoming_demo_code,
                        meta_payload=meta,
                        content_type="application/octet-stream",
                    ),
                )
                if not req.is_ad and resp.status_code == 200:
                    content_type = resp.headers.get("content-type", "")
                    if "json" in content_type.lower():
                        result_cache.put(cache_key, resp.content)
                if (
                    resp.status_code == 200
                    and req.source == "youtube"
                    and resolved_stream is not None
                    and resolved_stream.video_url is not None
                    and resolved_stream.video_url == resolved_stream.audio_url
                ):
                    _schedule_prefetch(req.video_id, resolved_stream)
                return _httpx_response_payload(resp)
            except httpx.HTTPError:
                return _error_payload(502, "UPSTREAM_UNREACHABLE", "Backend is unreachable")

        status_code, content, media_type = (
            await _run_av_once()
            if req.is_ad
            else await single_flight.run(f"av:{req.video_id}:{av_win_idx}", _run_av_once)
        )
        return Response(content=content, status_code=status_code, media_type=media_type)

    @app.post("/api/v1/infer/transcript")
    async def infer_transcript(req: TranscriptInferRequest, request: Request) -> Response:
        t0 = time.perf_counter()
        if req.source == "youtube":
            try:
                build_youtube_watch_url(req.video_id)
            except InvalidVideoError as exc:
                return _error_response(400, exc.error_code, exc.detail)

        tr_chunk_idx = int(req.chunk_start_sec // _TR_BUCKET_SEC)
        cache_key = ("tr", req.video_id, tr_chunk_idx)
        if not req.is_ad:
            cached_json = result_cache.get(cache_key)
            if cached_json is not None:
                hit_resp = _build_cached_result_response(cached_json, t0, is_av=False)
                if hit_resp is not None:
                    return hit_resp

        incoming_demo_code = request.headers.get("X-Demo-Code")

        async def _run_tr_once() -> tuple[int, bytes, str]:
            if not req.is_ad:
                cached_inner = result_cache.get(cache_key)
                if cached_inner is not None:
                    hit_inner = _build_cached_result_response(cached_inner, t0, is_av=False)
                    if hit_inner is not None:
                        return (
                            hit_inner.status_code,
                            bytes(hit_inner.body),
                            hit_inner.media_type or "application/json",
                        )

            chunk_bytes = b""
            local_path = local_buffer.get(req.video_id) if req.source == "youtube" else None
            if local_path is not None:
                with tempfile.TemporaryDirectory(prefix="childsafe_tr_") as tmpdir:
                    out_path = Path(tmpdir) / "chunk.wav"
                    cmd = build_tr_chunk_ffmpeg_cmd(
                        str(local_path),
                        req.chunk_start_sec,
                        req.chunk_end_sec,
                        out_path,
                        is_local=True,
                    )
                    try:
                        async with ffmpeg_sem:
                            chunk_bytes = await _run_ffmpeg_to_bytes(
                                cmd,
                                out_path,
                                max_bytes=_MAX_TR_CHUNK_BYTES,
                                timeout_sec=ffmpeg_timeout_sec,
                            )
                    except TimeoutError:
                        return _error_payload(
                            504, "FFMPEG_TIMEOUT", "Audio chunk extraction timed out"
                        )
                    except ValueError as exc:
                        return _error_payload(413, "CHUNK_TOO_LARGE", str(exc))
                    except FileNotFoundError:
                        return _error_payload(
                            503, "FFMPEG_MISSING", "ffmpeg is not installed locally"
                        )
                    except RuntimeError as exc:
                        logger.warning(
                            "Transcript local ffmpeg failed for video_id=%s: %s",
                            req.video_id,
                            exc,
                        )
                        return _error_payload(
                            502, "FFMPEG_ERROR", "Failed to extract audio chunk"
                        )
            else:
                for attempt in range(2):
                    try:
                        stream = await _resolve_stream(
                            req.video_id,
                            session_id=str(req.session_id),
                            force_refresh=(attempt > 0),
                        )
                    except UnsafeUrlError as exc:
                        return _error_payload(400, exc.error_code, exc.detail)
                    except ValueError as exc:
                        if str(exc) == "UNSUPPORTED_LIVESTREAM":
                            return _error_payload(
                                400,
                                "UNSUPPORTED_LIVESTREAM",
                                "Livestream content is not supported",
                            )
                        return _error_payload(400, "INVALID_VIDEO", str(exc))
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "Transcript stream resolve failed for video_id=%s (%s)",
                            req.video_id,
                            type(exc).__name__,
                        )
                        return _error_payload(
                            502, "PREPARE_FAILED", "Failed to resolve audio stream"
                        )

                    raw_audio_url = stream.audio_url or stream.video_url
                    if not raw_audio_url:
                        return _error_payload(
                            403, "PLATFORM_AGE_RESTRICTED", "Audio stream unavailable"
                        )

                    try:
                        safe_audio_url = validate_media_stream_url(
                            raw_audio_url, resolver=dns_resolver
                        )
                    except UnsafeUrlError as exc:
                        return _error_payload(400, exc.error_code, exc.detail)

                    with tempfile.TemporaryDirectory(prefix="childsafe_tr_") as tmpdir:
                        out_path = Path(tmpdir) / "chunk.wav"
                        cmd = build_tr_chunk_ffmpeg_cmd(
                            safe_audio_url,
                            req.chunk_start_sec,
                            req.chunk_end_sec,
                            out_path,
                            user_agent=stream.user_agent,
                        )
                        try:
                            async with ffmpeg_sem:
                                chunk_bytes = await _run_ffmpeg_to_bytes(
                                    cmd,
                                    out_path,
                                    max_bytes=_MAX_TR_CHUNK_BYTES,
                                    timeout_sec=ffmpeg_timeout_sec,
                                )
                            break
                        except TimeoutError:
                            return _error_payload(
                                504, "FFMPEG_TIMEOUT", "Audio chunk extraction timed out"
                            )
                        except ValueError as exc:
                            return _error_payload(413, "CHUNK_TOO_LARGE", str(exc))
                        except FileNotFoundError:
                            return _error_payload(
                                503, "FFMPEG_MISSING", "ffmpeg is not installed locally"
                            )
                        except RuntimeError as exc:
                            if attempt == 0 and _is_retryable_stream_error(str(exc)):
                                logger.info(
                                    "Transcript ffmpeg hit retryable stream error for video_id=%s; refreshing stream URL once",
                                    req.video_id,
                                )
                                cache.clear(video_id=req.video_id)
                                continue
                            logger.warning(
                                "Transcript ffmpeg failed for video_id=%s: %s", req.video_id, exc
                            )
                            return _error_payload(
                                502, "FFMPEG_ERROR", "Failed to extract audio chunk"
                            )

            meta = req.model_dump(mode="json")
            try:
                resp = await _get_client().post(
                    "/api/v1/infer/transcript-chunk",
                    content=chunk_bytes,
                    headers=_upstream_headers(
                        demo_code=demo_code,
                        incoming_demo_code=incoming_demo_code,
                        meta_payload=meta,
                        content_type="application/octet-stream",
                    ),
                )
                if not req.is_ad and resp.status_code == 200:
                    content_type = resp.headers.get("content-type", "")
                    if "json" in content_type.lower():
                        result_cache.put(cache_key, resp.content)
                return _httpx_response_payload(resp)
            except httpx.HTTPError:
                return _error_payload(502, "UPSTREAM_UNREACHABLE", "Backend is unreachable")

        status_code, content, media_type = (
            await _run_tr_once()
            if req.is_ad
            else await single_flight.run(f"tr:{req.video_id}:{tr_chunk_idx}", _run_tr_once)
        )
        return Response(content=content, status_code=status_code, media_type=media_type)

    return app


def _check_local_dependencies() -> None:
    """Verify ffmpeg and yt-dlp are available and print clear install hints if missing."""
    missing: list[str] = []
    if shutil.which("ffmpeg") is None:
        missing.append(
            "ffmpeg not found. Install via: winget install Gyan.FFmpeg (Windows), "
            "sudo apt install ffmpeg (Linux), or brew install ffmpeg (macOS)."
        )
    try:
        import yt_dlp  # noqa: F401
    except ImportError:
        missing.append("yt-dlp not found. Install via: uv sync --extra helper")

    if missing:
        for msg in missing:
            logger.error("%s", msg)
        raise SystemExit(1)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ChildSafe AVT Local Helper Service")
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Loopback host to bind (default: 127.0.0.1; non-loopback hosts are rejected)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("CHILDSAFE_HELPER_PORT", str(DEFAULT_HELPER_PORT))),
        help="Port to listen on (default: $CHILDSAFE_HELPER_PORT or 8000)",
    )
    parser.add_argument(
        "--modal-url",
        default=os.environ.get("CHILDSAFE_MODAL_URL", DEFAULT_MODAL_URL),
        help="Modal GPU backend URL (default: $CHILDSAFE_MODAL_URL)",
    )
    parser.add_argument(
        "--demo-code",
        default=os.environ.get("CHILDSAFE_DEMO_ACCESS_CODE", ""),
        help="Optional X-Demo-Code forwarded to Modal (default: $CHILDSAFE_DEMO_ACCESS_CODE)",
    )
    parser.add_argument(
        "--extension-id",
        default=os.environ.get("CHILDSAFE_ALLOWED_EXTENSION_ID", DEFAULT_EXTENSION_ID),
        help="Allowed Chrome extension ID for CORS (default: $CHILDSAFE_ALLOWED_EXTENSION_ID)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = _parse_args(argv)

    try:
        host = validate_loopback_host(args.host)
        modal_url = validate_modal_url(args.modal_url)
    except ValueError as exc:
        logger.error("Configuration error: %s", exc)
        raise SystemExit(2) from exc

    if not (1024 <= args.port <= 65535):
        logger.error("Port must be between 1024 and 65535")
        raise SystemExit(2)

    _check_local_dependencies()
    app = create_helper_app(
        modal_url,
        demo_code=args.demo_code,
        allowed_extension_id=args.extension_id,
    )
    logger.info("Starting ChildSafe Local Helper on http://%s:%d -> %s", host, args.port, modal_url)
    uvicorn.run(app, host=host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
