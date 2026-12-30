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
import array
import asyncio
import base64
import contextlib
import io
import ipaddress
import json
import logging
import logging.handlers
import os
import re
import shutil
import signal
import string
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
import weakref
from collections import OrderedDict
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit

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
from childsafe_api.domain.models import ActionType, PriorityType, VerdictType  # noqa: E402
from childsafe_api.schemas.av import AVInferRequest  # noqa: E402
from childsafe_api.schemas.prepare import VideoPrepareRequest, VideoPrepareResponse  # noqa: E402
from childsafe_api.schemas.text_batch import (  # noqa: E402
    MAX_TEXT_BATCH_PAYLOAD_BYTES,
    TextBatchRequest,
)
from childsafe_api.schemas.transcript import TranscriptInferRequest  # noqa: E402
from childsafe_api.schemas.url_check import URLCheckRequest, URLCheckResponse  # noqa: E402
from childsafe_api.schemas.visual import (  # noqa: E402
    MAX_VIDEO_BURST_TILES,
    MAX_VISUAL_PAYLOAD_BYTES,
    MAX_VISUAL_TILES,
    VisualFrameMeta,
)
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
_ENV_ALLOWLIST = frozenset({
    "CHILDSAFE_MODAL_URL",
    "CHILDSAFE_HELPER_PORT",
    "CHILDSAFE_DEMO_ACCESS_CODE",
    "CHILDSAFE_ALLOWED_EXTENSION_ID",
})
_ENV_MAX_BYTES = 16 * 1024
_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
_LOG_MAX_BYTES = 2 * 1024 * 1024
_LOG_BACKUP_COUNT = 2

_MAX_AV_CHUNK_BYTES = 2 * 1024 * 1024  # 2 MB
_MAX_TR_CHUNK_BYTES = 1 * 1024 * 1024  # 1 MB
_MODAL_WARM_WINDOW_SEC = 285.0
_VISUAL_META_HEADER = "X-ChildSafe-Meta"
_VISUAL_META_MAX_CHARS = 4096
_VISUAL_JPEG_MAGIC = b"\xff\xd8\xff"
_AV_EBML_MAGIC = b"\x1a\x45\xdf\xa3"
_AV_FTYP_MAGIC = b"ftyp"
_BASE64URL_RE = re.compile(r"^[A-Za-z0-9_-]+={0,2}$")
_STREAM_CACHE_TTL_SEC = 15 * 60.0  # 15 minutes
_STREAM_CACHE_MAX_ENTRIES = 64
_LOCAL_BUF_MAX_VIDEOS = 3
_LOCAL_BUF_MAX_FILE_BYTES = 45 * 1024 * 1024  # 45 MB
_LOCAL_BUF_MAX_VIDEO_BYTES = 32 * 1024 * 1024  # 32 MB (split-only video)
_LOCAL_BUF_MAX_AUDIO_BYTES = 13 * 1024 * 1024  # 13 MB (split-only audio)
_LOCAL_BUF_MAX_BYTES_PER_SEC = 512 * 1024  # 512 KB/s (~4.1 Mbps) avoids Wi-Fi bufferbloat
_LOCAL_BUF_SKIPPED_MAX_ENTRIES = 64
_HLS_PREFER_MIN_DURATION_SEC = 1200.0  # 20 min
_FULL_BUF_SKIP_MIN_DURATION_SEC = 900.0  # 15 min
_ULTRA_LONG_DURATION_SEC = 10800.0  # 3 h
_ROLLING_SEG_STEP_SEC = 30.0
_ROLLING_SEG_DURATION_SEC = 32.0
_ROLLING_SEG_PREFETCH_OFFSET_SEC = 10.0
_ROLLING_SEG_MAX_ENTRIES = 3
_ROLLING_SEG_MAX_BYTES = 8 * 1024 * 1024  # 8 MB cap per rolling segment
_ULTRA_LONG_SEG_STEP_SEC = 60.0
_ULTRA_LONG_SEG_DURATION_SEC = 62.0
_ULTRA_LONG_SEG_PREFETCH_OFFSET_SEC = 25.0
_ULTRA_LONG_SEG_MAX_BYTES = 12 * 1024 * 1024  # 12 MB cap per ultra-long segment
_ORPHAN_TEMP_PREFIXES = ("childsafe_buf_", "childsafe_av_", "childsafe_tr_", "childsafe_seg_")
_ORPHAN_TEMP_MAX_AGE_SEC = 1800.0  # 30 minutes
_READYZ_CACHE_TTL_SEC = 10.0
_SILENT_WAV_PEAK_THRESHOLD = 0.002
_ACTIVE_VIDEOS_MAX_ENTRIES = 200
_SCENE_TRACKER_MAX_ENTRIES = 64
_SCENE_THUMB_SIZE = 16
_SCENE_THUMB_BYTES = _SCENE_THUMB_SIZE * _SCENE_THUMB_SIZE
_SCENE_VISUAL_DIFF_THRESHOLD = 3.0
_SCENE_AUDIO_PEAK_THRESHOLD = 0.15
_SCENE_MAX_SAFE_PROB = 0.05
_SCENE_MAX_CONSECUTIVE_SKIPS = 4
_BLOCKLIST_RELATIVE_PATH = (
    Path("src") / "childsafe_api" / "assets" / "blocklist_longtail.txt"
)
_BLOCKLIST_LOCK = threading.Lock()
_BLOCKLIST_CACHE: frozenset[str] | None = None
_RESULT_CACHE_MAX_ENTRIES = 256
_RESULT_CACHE_TTL_SEC = 600.0  # 10 minutes
_AV_BUCKET_SEC = 2.0
_TR_BUCKET_SEC = 6.0
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
_STREAM_CHUNK_BYTES = 64 * 1024  # 64 KB
_YOUTUBE_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_TRUSTED_LANG_SKIP = frozenset({"und", "zxx", "mul", "unknown", ""})
# Strictly Vietnamese-specific letters & tone-combined vowels (excludes FR/DE/ES like é, ü, ñ).
_VI_UNIQUE_CHAR_RE = re.compile(
    r"[ăâđêôơưĂÂĐÊÔƠƯ"
    r"ạảãấầẩẫậắằẳẵặẹẻẽếềểễệịỉĩọỏõốồổỗộớờởỡợụủũứừửữựỳỵỷỹ"
    r"ẠẢÃẤẦẨẪẬẮẰẲẴẶẸẺẼẾỀỂỄỆỊỈĨỌỎÕỐỒỔỖỘỚỜỞỠỢỤỦŨỨỪỬỮỰỲỴỶỸ]"
)
_ALLOWED_LANG_CODES = frozenset({
    "ar", "bn", "cs", "da", "de", "el", "en", "es", "fa", "fi",
    "fr", "he", "hi", "hu", "id", "it", "ja", "ko", "ms", "nl",
    "no", "pl", "pt", "ro", "ru", "sv", "ta", "te", "th", "tl",
    "tr", "uk", "ur", "vi", "zh",
})
_DEFAULT_AV_DURATION_SEC = 2.0
_MAX_TR_DURATION_SEC = 10.0
_FFMPEG_THREADS = "2"
_FFMPEG_MAX_CONCURRENT = 2
_FFMPEG_SEMAPHORE_LOCK = threading.Lock()
_FFMPEG_SEMAPHORES: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, asyncio.Semaphore
] = weakref.WeakKeyDictionary()

_CAPTION_MAX_BYTES = 2 * 1024 * 1024  # 2 MB
_CAPTION_FETCH_TIMEOUT_SEC = 4.0
_CAPTION_MAX_SPANS_PER_VIDEO = 2000
_CAPTION_CACHE_MAX_VIDEOS = 64
_CAPTION_CIRCUIT_BREAKER_SEC = 300.0  # 5 min pause on HTTP 429
_CAPTION_PRE_SHIFT_SEC = 0.35
_CAPTION_ALLOWED_HOSTS = ("youtube.com", "googlevideo.com")
_YT_MASKED_PROFANITY_RE = re.compile(r"(?<!\w)[A-Za-zÀ-ỹđĐ]\*{2,}(?!\w)")
_YT_BRACKET_CENSOR_RE = re.compile(r"\[\s*__+\s*\]")
_CAPTION_STRICT_SINGLE_TERMS = frozenset({
    "fuck",
    "fucking",
    "fucked",
    "fucker",
    "motherfucker",
    "shit",
    "bullshit",
    "bitch",
    "cunt",
    "địt",
    "đụ",
    "lồn",
    "cặc",
    "buồi",
    "đéo",
    "đĩ",
    "chịch",
    "vcl",
    "vkl",
    "đkm",
    "dkm",
    "đcm",
    "dcm",
    "đm",
})
_CAPTION_STRICT_MULTI_TERMS = (
    "địt mẹ",
    "địt con mẹ",
    "địt mẹ mày",
    "đụ má",
    "đụ mẹ",
    "đù má",
    "đù mẹ",
    "vãi lồn",
    "vãi cặc",
    "vãi cứt",
    "vãi đái",
    "vãi cả lồn",
    "hãm lồn",
    "xạo lồn",
    "con cặc",
    "đầu buồi",
    "đĩ mẹ",
    "đĩ mẹ mày",
    "con đĩ",
    "óc chó",
    "mẹ kiếp",
    "chó chết",
    "con mẹ mày",
    "khốn nạn",
    "dit me",
    "du ma",
    "vai lon",
)
_CAPTION_STRICT_MULTI_WORD_SEQUENCES = tuple(
    tuple(phrase.split()) for phrase in _CAPTION_STRICT_MULTI_TERMS
)
_CAPTION_STRIP_CHARS = string.punctuation + "“”‘’…–—«»"

_AGE_RESTRICTED_MARKERS = (
    "age-restricted",
    "age restricted",
    "confirm your age",
    "inappropriate for some users",
    "age verification",
)
_LIVE_MARKERS = (
    "is_live",
    "is_upcoming",
    "is live",
    "live event",
    "live stream",
    "premiere",
)
_UNAVAILABLE_MARKERS = (
    "has_drm",
    "drm",
    "video unavailable",
    "private video",
    "members-only",
    "not available in your country",
    "has been removed",
    "requested format is not available",
    "no playable video stream",
)
_NEG_UNAVAILABLE_TTL_SEC = 60.0
_NEG_UNAVAILABLE_MAX_ENTRIES = 200
_NON_MEDIA_CONTENT_TYPES = (
    "text/html",
    "application/json",
    "mpegurl",
    "dash+xml",
    "text/plain",
)
_URL_EXPIRED_ERROR_MARKERS = (
    "403",
    "404",
    "410",
    "forbidden",
    "not found",
    "expired",
)
_TRANSIENT_STREAM_ERROR_MARKERS = (
    "connection reset",
    "eof",
    "timed out",
)
_RETRYABLE_STREAM_ERROR_MARKERS = (
    _URL_EXPIRED_ERROR_MARKERS + _TRANSIENT_STREAM_ERROR_MARKERS
)


def _is_url_expired_error(err_msg: str) -> bool:
    """Return True when an ffmpeg error indicates an expired/rejected stream URL."""
    lowered = err_msg.lower()
    return any(marker in lowered for marker in _URL_EXPIRED_ERROR_MARKERS)


def _is_transient_stream_error(err_msg: str) -> bool:
    """Return True when an ffmpeg error indicates a transient network interruption."""
    lowered = err_msg.lower()
    return any(marker in lowered for marker in _TRANSIENT_STREAM_ERROR_MARKERS)


def _is_retryable_stream_error(err_msg: str) -> bool:
    """Return True when an ffmpeg error indicates a stale or transient stream error."""
    lowered = err_msg.lower()
    return any(marker in lowered for marker in _RETRYABLE_STREAM_ERROR_MARKERS)


def load_local_blocklist(path: Path | None = None) -> frozenset[str]:
    """Load normalized lowercase domains from the long-tail blocklist (thread-safe cache)."""
    global _BLOCKLIST_CACHE
    target = (
        path
        if path is not None
        else Path(__file__).resolve().parent.parent / _BLOCKLIST_RELATIVE_PATH
    )
    if path is None:
        with _BLOCKLIST_LOCK:
            if _BLOCKLIST_CACHE is not None:
                return _BLOCKLIST_CACHE
    entries: set[str] = set()
    if target.is_file():
        try:
            for line in target.read_text(encoding="utf-8").splitlines():
                cleaned = line.strip().lower().rstrip(".")
                if not cleaned or cleaned.startswith("#"):
                    continue
                entries.add(cleaned)
        except OSError:
            logger.warning("Failed to read local blocklist file: %s", target)
    frozen = frozenset(entries)
    if path is None:
        with _BLOCKLIST_LOCK:
            _BLOCKLIST_CACHE = frozen
    return frozen


def _match_blocklist_domain(hostname: str, blocklist: frozenset[str]) -> bool:
    """Suffix-match a normalized hostname against the local domain blocklist."""
    normalized = hostname.strip().lower().rstrip(".")
    if not normalized:
        return False
    if normalized in blocklist:
        return True
    parts = normalized.split(".")
    return any(".".join(parts[idx:]) in blocklist for idx in range(1, len(parts) - 1))


def cleanup_orphan_temp_dirs(max_age_sec: float = _ORPHAN_TEMP_MAX_AGE_SEC) -> int:
    """Safely remove stale ChildSafe temp directories older than max_age_sec."""
    removed = 0
    temp_root = Path(tempfile.gettempdir()).resolve()
    now = time.time()
    try:
        entries = list(temp_root.iterdir())
    except OSError:
        return 0

    for entry in entries:
        if not entry.name.startswith(_ORPHAN_TEMP_PREFIXES):
            continue
        try:
            if entry.is_symlink() or not entry.is_dir():
                continue
            resolved = entry.resolve()
            if resolved == temp_root or not resolved.is_relative_to(temp_root):
                continue
            st = entry.stat(follow_symlinks=False)
            if (now - st.st_mtime) < max_age_sec:
                continue
            shutil.rmtree(resolved, ignore_errors=True)
            removed += 1
        except OSError:
            continue
    return removed


def _pcm_s16le_peak(pcm_bytes: bytes) -> float:
    """Return normalized peak amplitude in [0.0, 1.0] for raw 16-bit LE PCM bytes."""
    usable_len = len(pcm_bytes) - (len(pcm_bytes) % 2)
    if usable_len <= 0:
        return 0.0
    samples = array.array("h")
    samples.frombytes(pcm_bytes[:usable_len])
    if sys.byteorder != "little":
        samples.byteswap()
    if not samples:
        return 0.0
    max_abs = max(abs(min(samples)), abs(max(samples)))
    return min(1.0, max_abs / 32768.0)


def is_silent_wav_bytes(
    wav_bytes: bytes,
    *,
    peak_threshold: float = _SILENT_WAV_PEAK_THRESHOLD,
) -> bool:
    """Return True when a pcm_s16le WAV chunk is completely silent (below peak_threshold)."""
    if not wav_bytes:
        return False
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            if wf.getsampwidth() != 2:
                return False
            frames = wf.readframes(wf.getnframes())
    except (wave.Error, EOFError, ValueError, OSError):
        return False
    if not frames:
        return False
    return _pcm_s16le_peak(frames) < peak_threshold


def _mean_abs_diff(frame_a: bytes, frame_b: bytes) -> float:
    """Compute mean absolute byte difference in [0, 255] between two equal-sized frames."""
    if not frame_a or len(frame_a) != len(frame_b):
        return 255.0
    return sum(abs(a - b) for a, b in zip(frame_a, frame_b, strict=True)) / len(frame_a)


def _max_av_prob(payload: dict[str, Any]) -> float:
    """Return max(violence, disturbing, nsfw) from a parsed AV response payload."""
    probs = payload.get("probs")
    if not isinstance(probs, dict):
        return 1.0
    values: list[float] = []
    for key in ("violence", "disturbing", "nsfw"):
        raw = probs.get(key)
        if isinstance(raw, (int, float)):
            values.append(float(raw))
        else:
            return 1.0
    return max(values) if values else 1.0


@dataclass
class _SceneWindowState:
    last_real_window_idx: int
    last_action: str
    last_max_prob: float
    last_thumbs: tuple[bytes, bytes]
    last_payload: dict[str, Any]
    consecutive_skips: int = 0


class _StaticSceneTracker:
    """Bounded LRU tracker for per-video static-scene visual + audio diff skipping."""

    def __init__(self, *, max_entries: int = _SCENE_TRACKER_MAX_ENTRIES) -> None:
        self._max_entries = max(1, max_entries)
        self._entries: OrderedDict[str, _SceneWindowState] = OrderedDict()

    def get(self, video_id: str) -> _SceneWindowState | None:
        state = self._entries.get(video_id)
        if state is not None:
            self._entries.move_to_end(video_id)
        return state

    def put(self, video_id: str, state: _SceneWindowState) -> None:
        self._entries.pop(video_id, None)
        while len(self._entries) >= self._max_entries:
            self._entries.popitem(last=False)
        self._entries[video_id] = state

    def clear(self, video_id: str) -> None:
        self._entries.pop(video_id, None)


_YTDLP_NO_WINDOW_LOCK = threading.Lock()
_YTDLP_NO_WINDOW_INSTALLED = False


def _windows_no_window_kwargs() -> dict[str, int]:
    """Return subprocess creationflags to prevent console flashes on Windows."""
    if os.name == "nt":
        return {"creationflags": int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))}
    return {}


def _install_windows_no_window_for_ytdlp() -> None:
    """Patch yt-dlp's Popen wrapper to pass CREATE_NO_WINDOW under headless pythonw.exe."""
    global _YTDLP_NO_WINDOW_INSTALLED  # noqa: PLW0603
    if os.name != "nt" or sys.stdout is not None:
        return
    with _YTDLP_NO_WINDOW_LOCK:
        if _YTDLP_NO_WINDOW_INSTALLED:
            return
        try:
            from yt_dlp.utils import _utils as ytdlp_utils  # type: ignore[import-not-found]
        except ImportError:
            return
        popen_cls = getattr(ytdlp_utils, "Popen", None)
        if popen_cls is None:
            return
        orig_init = popen_cls.__init__
        create_new_console = int(getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010))
        create_no_window = int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))

        def _patched_popen_init(self: Any, *args: Any, **kwargs: Any) -> Any:
            flags = int(kwargs.get("creationflags", 0) or 0)
            if not (flags & create_new_console):
                kwargs["creationflags"] = flags | create_no_window
            return orig_init(self, *args, **kwargs)

        popen_cls.__init__ = _patched_popen_init
        _YTDLP_NO_WINDOW_INSTALLED = True


def _get_ffmpeg_semaphore() -> asyncio.Semaphore:
    """Return a lazy per-event-loop semaphore capping concurrent ffmpeg subprocesses."""
    loop = asyncio.get_running_loop()
    with _FFMPEG_SEMAPHORE_LOCK:
        sem = _FFMPEG_SEMAPHORES.get(loop)
        if sem is None:
            sem = asyncio.Semaphore(_FFMPEG_MAX_CONCURRENT)
            _FFMPEG_SEMAPHORES[loop] = sem
        return sem


async def _run_ffmpeg_to_stdout(
    cmd: list[str],
    *,
    timeout_sec: float,
) -> tuple[int | None, bytes]:
    """Run ffmpeg argv safely (no shell) and return (returncode, stdout_bytes)."""
    async with _get_ffmpeg_semaphore():
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=(os.name != "nt"),
            **_windows_no_window_kwargs(),
        )
        try:
            stdout_bytes, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
        except (TimeoutError, asyncio.CancelledError):
            _kill_process_group(proc)
            with contextlib.suppress(TimeoutError, OSError, ProcessLookupError):
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            raise
        return proc.returncode, stdout_bytes or b""


async def _extract_local_thumb_pair(
    local_path: Path,
    start_sec: float,
    duration_sec: float,
    *,
    ffmpeg_bin: str = "ffmpeg",
    timeout_sec: float = 5.0,
) -> tuple[bytes, bytes] | None:
    """Extract two 16x16 grayscale raw frames (start & end of window) from a local file."""
    safe_start = max(0.0, float(start_sec))
    end_seek = max(safe_start, safe_start + max(0.0, float(duration_sec) - 0.15))
    frames: list[bytes] = []
    for seek_sec in (safe_start, end_seek):
        cmd = [
            ffmpeg_bin,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-protocol_whitelist",
            "file",
            "-ss",
            f"{seek_sec:.3f}",
            "-i",
            str(local_path),
            "-vf",
            f"scale={_SCENE_THUMB_SIZE}:{_SCENE_THUMB_SIZE}:flags=bilinear",
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "pipe:1",
        ]
        rc, data = await _run_ffmpeg_to_stdout(cmd, timeout_sec=timeout_sec)
        if rc != 0 or len(data) != _SCENE_THUMB_BYTES:
            return None
        frames.append(data)
    return frames[0], frames[1]


async def _extract_local_audio_peak(
    local_path: Path,
    start_sec: float,
    duration_sec: float,
    *,
    ffmpeg_bin: str = "ffmpeg",
    timeout_sec: float = 5.0,
) -> float:
    """Extract normalized audio peak in [0.0, 1.0]; returns 1.0 on decode failure (fail-closed)."""
    safe_start = max(0.0, float(start_sec))
    safe_dur = max(0.1, min(float(duration_sec), _DEFAULT_AV_DURATION_SEC))
    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-protocol_whitelist",
        "file",
        "-ss",
        f"{safe_start:.3f}",
        "-i",
        str(local_path),
        "-t",
        f"{safe_dur:.3f}",
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-f",
        "s16le",
        "pipe:1",
    ]
    try:
        rc, data = await _run_ffmpeg_to_stdout(cmd, timeout_sec=timeout_sec)
    except Exception:  # noqa: BLE001
        return 1.0
    if rc != 0 or not data:
        return 1.0
    return _pcm_s16le_peak(data)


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


def _segment_params(duration_sec: float | None) -> tuple[float, float, float, int]:
    """Return (step_sec, seg_duration_sec, prefetch_offset_sec, max_bytes)."""
    if duration_sec is not None and duration_sec >= _ULTRA_LONG_DURATION_SEC:
        return (
            _ULTRA_LONG_SEG_STEP_SEC,
            _ULTRA_LONG_SEG_DURATION_SEC,
            _ULTRA_LONG_SEG_PREFETCH_OFFSET_SEC,
            _ULTRA_LONG_SEG_MAX_BYTES,
        )
    return (
        _ROLLING_SEG_STEP_SEC,
        _ROLLING_SEG_DURATION_SEC,
        _ROLLING_SEG_PREFETCH_OFFSET_SEC,
        _ROLLING_SEG_MAX_BYTES,
    )


def _remote_ffmpeg_security_args(
    video_url: str,
    audio_url: str | None = None,
) -> list[str]:
    """Return hardened ffmpeg protocol/TLS/timeout flags for remote HTTPS or HLS inputs."""
    is_hls = _is_hls_url(video_url) or (audio_url is not None and _is_hls_url(audio_url))
    if is_hls:
        return [
            "-protocol_whitelist",
            "https,tls,tcp,crypto,data",
            "-tls_verify",
            "1",
            "-rw_timeout",
            "10000000",
        ]
    return [
        "-protocol_whitelist",
        "https,tls,tcp",
        "-tls_verify",
        "1",
        "-reconnect",
        "0",
    ]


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
        cmd.extend(_remote_ffmpeg_security_args(video_url, audio_url))
        if ua:
            cmd.extend(["-user_agent", ua])
    if not (is_local and stream_copy):
        cmd.extend(["-threads", _FFMPEG_THREADS])
    cmd.extend(["-ss", f"{safe_start:.3f}", "-i", video_url])
    if audio_url and audio_url != video_url:
        if not is_local and ua:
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
                _FFMPEG_THREADS,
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
            _FFMPEG_THREADS,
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
            "-f",
            "mp4",
            str(out_path),
        ]
    )
    return cmd


def build_rolling_segment_ffmpeg_cmd(
    video_url: str,
    seg_start: float,
    out_path: str | Path,
    *,
    duration_sec: float = _ROLLING_SEG_DURATION_SEC,
    audio_url: str | None = None,
    ffmpeg_bin: str = "ffmpeg",
    user_agent: str | None = None,
) -> list[str]:
    """Build a safe ffmpeg argv list to transcode a rolling 32 s 224x224/8fps segment."""
    safe_start = max(0.0, float(seg_start))
    safe_dur = max(0.1, float(duration_sec))
    ua = _sanitize_user_agent(user_agent)
    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        *_remote_ffmpeg_security_args(video_url, audio_url),
    ]
    if ua:
        cmd.extend(["-user_agent", ua])
    cmd.extend(["-threads", _FFMPEG_THREADS, "-ss", f"{safe_start:.3f}", "-i", video_url])
    if audio_url and audio_url != video_url:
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
            _FFMPEG_THREADS,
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
            "-af",
            "highpass=f=80,lowpass=f=7600",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            "-threads",
            _FFMPEG_THREADS,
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
    detected_video_lang: str | None = None
    detected_lang_source: str | None = None
    caption_json3_url: str | None = None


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
        detected_video_lang: str | None = None,
        detected_lang_source: str | None = None,
        caption_json3_url: str | None = None,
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
            detected_video_lang=detected_video_lang,
            detected_lang_source=detected_lang_source,
            caption_json3_url=caption_json3_url,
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


class _NegativeUnavailableCache:
    """Bounded LRU+TTL negative cache for unrecoverable VIDEO_UNAVAILABLE results."""

    def __init__(
        self,
        *,
        max_entries: int = _NEG_UNAVAILABLE_MAX_ENTRIES,
        ttl_sec: float = _NEG_UNAVAILABLE_TTL_SEC,
    ) -> None:
        self._max_entries = max(1, max_entries)
        self._ttl_sec = max(1.0, ttl_sec)
        self._entries: OrderedDict[str, tuple[str, float]] = OrderedDict()

    def get(self, video_id: str) -> str | None:
        item = self._entries.get(video_id)
        if item is None:
            return None
        detail, expires_at = item
        if time.monotonic() >= expires_at:
            self._entries.pop(video_id, None)
            return None
        self._entries.move_to_end(video_id)
        return detail

    def put(self, video_id: str, detail: str) -> None:
        now = time.monotonic()
        expired = [k for k, (_, exp) in self._entries.items() if exp <= now]
        for k in expired:
            self._entries.pop(k, None)
        self._entries.pop(video_id, None)
        while len(self._entries) >= self._max_entries:
            self._entries.popitem(last=False)
        self._entries[video_id] = (detail, now + self._ttl_sec)


def _detect_js_runtimes() -> dict[str, dict[str, str]]:
    """Detect installed JS runtimes (deno, node) for yt-dlp without using a shell."""
    runtimes: dict[str, dict[str, str]] = {}
    for runtime in ("deno", "node"):
        path = shutil.which(runtime)
        if path:
            runtimes[runtime] = {"path": path}
    return runtimes


def _is_hls_or_manifest_url(url: str) -> bool:
    """Return True when URL points to an HLS playlist or manifest host."""
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if host == "manifest.googlevideo.com":
        return True
    path_lower = parsed.path.lower()
    query_lower = parsed.query.lower()
    return ".m3u8" in path_lower or ".m3u8" in query_lower


def _is_hls_url(url: str) -> bool:
    """Return True when URL points to an HLS playlist or manifest host."""
    return _is_hls_or_manifest_url(url)


def _is_hls_audio_format(fmt: dict[str, Any]) -> bool:
    """Return True when fmt is an HLS audio-only track (including multi-track 233/234)."""
    proto = str(fmt.get("protocol") or "").strip().lower()
    if proto not in ("m3u8", "m3u8_native"):
        return False
    if fmt.get("vcodec") not in (None, "none"):
        return False
    acodec = fmt.get("acodec")
    audio_ext = fmt.get("audio_ext")
    fmt_id = str(fmt.get("format_id") or "")
    return (
        acodec not in (None, "none")
        or audio_ext not in (None, "none")
        or fmt_id.startswith(("233", "234"))
    )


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
    """Bounded LRU cache of locally downloaded video/audio files in a dedicated temp dir."""

    def __init__(self, *, max_videos: int = _LOCAL_BUF_MAX_VIDEOS) -> None:
        self._max_videos = max(1, max_videos)
        self._tmpdir = tempfile.TemporaryDirectory(prefix="childsafe_buf_")
        self._entries: OrderedDict[str, tuple[Path, Path | None]] = OrderedDict()
        self._cleaned = False

    @property
    def directory(self) -> Path:
        return Path(self._tmpdir.name)

    def get_pair(self, video_id: str) -> tuple[Path, Path | None] | None:
        if (
            self._cleaned
            or not isinstance(video_id, str)
            or not _YOUTUBE_VIDEO_ID_RE.fullmatch(video_id)
        ):
            return None
        pair = self._entries.get(video_id)
        if pair is None:
            return None
        video_path, audio_path = pair
        if not video_path.is_file():
            self._entries.pop(video_id, None)
            if audio_path is not None:
                with contextlib.suppress(OSError):
                    audio_path.unlink(missing_ok=True)
            return None
        if audio_path is not None and not audio_path.is_file():
            audio_path = None
            self._entries[video_id] = (video_path, None)
        self._entries.move_to_end(video_id)
        return (video_path, audio_path)

    def get(self, video_id: str) -> Path | None:
        pair = self.get_pair(video_id)
        return pair[0] if pair is not None else None

    def put_pair(
        self,
        video_id: str,
        video_path: Path,
        audio_path: Path | None = None,
    ) -> tuple[Path, Path | None]:
        vid = _validate_buffer_video_id(video_id)
        existing = self._entries.pop(vid, None)
        keep = {video_path} if audio_path is None else {video_path, audio_path}
        if existing is not None:
            for old_path in existing:
                if old_path is not None and old_path not in keep:
                    with contextlib.suppress(OSError):
                        old_path.unlink(missing_ok=True)
        while len(self._entries) >= self._max_videos:
            _, evicted_pair = self._entries.popitem(last=False)
            for evicted_path in evicted_pair:
                if evicted_path is not None:
                    with contextlib.suppress(OSError):
                        evicted_path.unlink(missing_ok=True)
        pair = (video_path, audio_path)
        self._entries[vid] = pair
        return pair

    def put(self, video_id: str, path: Path) -> Path:
        video_path, _ = self.put_pair(video_id, path, None)
        return video_path

    def remove(self, video_id: str) -> None:
        if not isinstance(video_id, str) or not _YOUTUBE_VIDEO_ID_RE.fullmatch(video_id):
            return
        pair = self._entries.pop(video_id, None)
        if pair is not None:
            for path in pair:
                if path is not None:
                    with contextlib.suppress(OSError):
                        path.unlink(missing_ok=True)

    def cleanup(self) -> None:
        if self._cleaned:
            return
        self._cleaned = True
        for pair in self._entries.values():
            for path in pair:
                if path is not None:
                    with contextlib.suppress(OSError):
                        path.unlink(missing_ok=True)
        self._entries.clear()
        with contextlib.suppress(OSError):
            self._tmpdir.cleanup()


class _RollingSegmentCache:
    """Bounded LRU cache of rolling transcoded 32 s MP4 segments in a dedicated temp dir."""

    def __init__(self, *, max_entries: int = _ROLLING_SEG_MAX_ENTRIES) -> None:
        self._max_entries = max(1, max_entries)
        self._dir = Path(tempfile.mkdtemp(prefix="childsafe_seg_"))
        self._entries: OrderedDict[tuple[str, int], Path] = OrderedDict()
        self._cleaned = False

    @property
    def directory(self) -> Path:
        return self._dir

    def get(self, video_id: str, seg_idx: int) -> Path | None:
        if self._cleaned:
            return None
        try:
            vid = _validate_buffer_video_id(video_id)
        except ValueError:
            return None
        if not isinstance(seg_idx, int) or isinstance(seg_idx, bool) or seg_idx < 0:
            return None
        key = (vid, seg_idx)
        path = self._entries.get(key)
        if path is None:
            return None
        if not path.is_file():
            self._entries.pop(key, None)
            return None
        self._entries.move_to_end(key)
        return path

    def put(self, video_id: str, seg_idx: int, path: Path) -> Path:
        vid = _validate_buffer_video_id(video_id)
        if not isinstance(seg_idx, int) or isinstance(seg_idx, bool) or seg_idx < 0:
            raise ValueError("Invalid seg_idx for rolling segment cache")
        key = (vid, seg_idx)
        existing = self._entries.pop(key, None)
        if existing is not None and existing != path:
            with contextlib.suppress(OSError):
                existing.unlink(missing_ok=True)
        while len(self._entries) >= self._max_entries:
            _, evicted_path = self._entries.popitem(last=False)
            with contextlib.suppress(OSError):
                evicted_path.unlink(missing_ok=True)
        self._entries[key] = path
        return path

    def remove_video(self, video_id: str) -> None:
        try:
            vid = _validate_buffer_video_id(video_id)
        except ValueError:
            return
        matching_keys = [key for key in self._entries if key[0] == vid]
        for key in matching_keys:
            path = self._entries.pop(key, None)
            if path is not None:
                with contextlib.suppress(OSError):
                    path.unlink(missing_ok=True)
        for candidate in self._dir.glob(f"{vid}_*"):
            if candidate.is_file():
                with contextlib.suppress(OSError):
                    candidate.unlink(missing_ok=True)

    def cleanup(self) -> None:
        if self._cleaned:
            return
        self._cleaned = True
        for path in self._entries.values():
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
        self._entries.clear()
        with contextlib.suppress(OSError):
            shutil.rmtree(self._dir, ignore_errors=True)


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
    js_runtimes = _detect_js_runtimes()
    if js_runtimes:
        opts["js_runtimes"] = js_runtimes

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
    filename_suffix: str = ".mp4",
) -> Path | None:
    """Stream a validated media stream to out_dir with SSRF-safe redirects."""
    vid = _validate_buffer_video_id(video_id)
    part_path = out_dir / f"{vid}{filename_suffix}.part"
    final_path = out_dir / f"{vid}{filename_suffix}"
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

                if _is_hls_or_manifest_url(safe_url):
                    logger.debug(
                        "Local buffer download skipped (HLS/manifest URL) for video_id=%s hop=%d",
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

                    content_type = resp.headers.get("content-type", "").lower()
                    if any(marker in content_type for marker in _NON_MEDIA_CONTENT_TYPES):
                        logger.debug(
                            "Local buffer download aborted (non-media content-type=%r) "
                            "for video_id=%s",
                            content_type,
                            vid,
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
                    dl_start = time.monotonic()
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
                            if _LOCAL_BUF_MAX_BYTES_PER_SEC > 0:
                                expected_elapsed = total / _LOCAL_BUF_MAX_BYTES_PER_SEC
                                actual_elapsed = time.monotonic() - dl_start
                                if expected_elapsed > actual_elapsed:
                                    await asyncio.sleep(expected_elapsed - actual_elapsed)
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


async def compress_wav_to_m4a_bytes(
    wav_bytes: bytes,
    tmp_dir: Path,
    *,
    ffmpeg_bin: str = "ffmpeg",
    timeout_sec: float = 10.0,
) -> bytes | None:
    """Compress PCM WAV bytes into fragmented M4A/AAC (24 kbps mono 16 kHz).

    Returns compressed bytes only when valid (``ftyp`` magic) and strictly smaller
    than ``wav_bytes``; otherwise returns ``None`` so callers fall back to WAV.
    """
    if not wav_bytes:
        return None
    in_path = tmp_dir / "in.wav"
    out_path = tmp_dir / "out.m4a"
    try:
        in_path.write_bytes(wav_bytes)
        cmd = [
            ffmpeg_bin,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-protocol_whitelist",
            "file",
            "-i",
            str(in_path),
            "-c:a",
            "aac",
            "-threads",
            _FFMPEG_THREADS,
            "-ar",
            "16000",
            "-ac",
            "1",
            "-b:a",
            "24k",
            "-f",
            "mp4",
            "-movflags",
            "+frag_keyframe+empty_moov",
            str(out_path),
        ]
        compressed = await _run_ffmpeg_to_bytes(
            cmd,
            out_path,
            max_bytes=_MAX_TR_CHUNK_BYTES,
            timeout_sec=timeout_sec,
        )
    except (TimeoutError, FileNotFoundError, OSError, RuntimeError, ValueError) as exc:
        logger.debug("Transcript WAV->M4A compression failed (%s); using WAV", type(exc).__name__)
        return None
    finally:
        with contextlib.suppress(OSError):
            in_path.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            out_path.unlink(missing_ok=True)

    if len(compressed) >= 8 and compressed[4:8] == b"ftyp" and len(compressed) < len(wav_bytes):
        return compressed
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
        "format": None,
    }
    js_runtimes = _detect_js_runtimes()
    if js_runtimes:
        opts["js_runtimes"] = js_runtimes

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(watch_url, download=False)
    if not isinstance(info, dict):
        raise InvalidVideoError("Failed to extract video metadata")
    return info


def _is_usable_format(fmt: Any) -> bool:
    """Return True when a yt-dlp format entry is a playable, non-DRM media stream."""
    if not isinstance(fmt, dict):
        return False
    raw_url = fmt.get("url")
    if not isinstance(raw_url, str) or not raw_url:
        return False
    if fmt.get("has_drm") is True:
        return False
    if str(fmt.get("ext") or "").lower() == "mhtml":
        return False
    if fmt.get("vcodec") == "none" and fmt.get("acodec") in (None, "none"):
        return _is_hls_audio_format(fmt)
    return True


def _protocol_rank(fmt: dict[str, Any]) -> int:
    """Rank format protocol: 0=direct HTTP(S), 1=HLS (m3u8), 2=other."""
    proto = str(fmt.get("protocol") or "").strip().lower()
    if proto in ("https", "http"):
        return 0
    if proto in ("m3u8_native", "m3u8"):
        return 1
    if not proto:
        raw_url = str(fmt.get("url") or "")
        if urlsplit(raw_url).scheme.lower() in ("https", "http"):
            return 1 if _is_hls_or_manifest_url(raw_url) else 0
    return 2


def _min_video_dim(fmt: dict[str, Any]) -> int:
    """Return the shortest video side (handles vertical/Shorts) or 9999 if unknown."""
    width = fmt.get("width")
    height = fmt.get("height")
    has_w = isinstance(width, (int, float)) and not isinstance(width, bool) and width > 0
    has_h = isinstance(height, (int, float)) and not isinstance(height, bool) and height > 0
    if has_w and has_h:
        return min(int(width), int(height))
    if has_h:
        return int(height)
    return 9999


def _video_codec_rank(fmt: dict[str, Any]) -> int:
    """Rank video codecs for ffmpeg decode compatibility and speed (lower is better)."""
    vcodec = str(fmt.get("vcodec") or "").lower()
    if vcodec.startswith(("avc1", "h264")):
        return 0
    if vcodec.startswith(("vp9", "vp09")):
        return 1
    if vcodec.startswith(("av01", "av1")):
        return 2
    return 3


def _audio_sort_key(fmt: dict[str, Any]) -> tuple[int, int, int, int, int, float]:
    """Sort key for audio-only candidates (lower is better)."""
    proto = _protocol_rank(fmt)
    is_dubbed = 1 if "dubbed" in str(fmt.get("format_note") or "").lower() else 0
    is_drc = 1 if str(fmt.get("format_id") or "").lower().endswith("-drc") else 0
    raw_lang_pref = fmt.get("language_preference")
    try:
        lang_pref = int(raw_lang_pref) if raw_lang_pref is not None else 0
    except (TypeError, ValueError):
        lang_pref = 0
    is_non_mp4a = 0 if str(fmt.get("acodec") or "").lower().startswith("mp4a") else 1
    raw_abr = fmt.get("abr")
    try:
        abr = float(raw_abr) if raw_abr is not None else 0.0
    except (TypeError, ValueError):
        abr = 0.0
    abr_score = abs(abr - 128.0) if abr > 192.0 else -abr
    return (proto, is_dubbed, is_drc, -lang_pref, is_non_mp4a, abr_score)


def _extract_format_user_agent(
    selected_fmts: tuple[dict[str, Any] | None, ...],
    info: dict[str, Any],
) -> str | None:
    """Prefer User-Agent from selected format headers, falling back to info headers."""
    for fmt in selected_fmts:
        if isinstance(fmt, dict):
            hdrs = fmt.get("http_headers")
            if isinstance(hdrs, dict):
                ua = _sanitize_user_agent(hdrs.get("User-Agent"))
                if ua:
                    return ua
    info_hdrs = info.get("http_headers")
    if isinstance(info_hdrs, dict):
        return _sanitize_user_agent(info_hdrs.get("User-Agent"))
    return None


def _hls_audio_sort_key(fmt: dict[str, Any]) -> tuple[int, int, int, int, float]:
    """Sort key for HLS audio-only candidates (lower is better)."""
    note = str(fmt.get("format_note") or "").lower()
    is_dubbed = 1 if "dubbed" in note else 0
    is_not_primary = 0 if ("default" in note or "original" in note) else 1
    is_drc = 1 if str(fmt.get("format_id") or "").lower().endswith("-drc") else 0
    raw_lang_pref = fmt.get("language_preference")
    try:
        lang_pref = int(raw_lang_pref) if raw_lang_pref is not None else 0
    except (TypeError, ValueError):
        lang_pref = 0
    raw_abr = fmt.get("abr")
    try:
        abr = float(raw_abr) if raw_abr is not None else 0.0
    except (TypeError, ValueError):
        abr = 0.0
    abr_score = abs(abr - 128.0) if abr > 192.0 else -abr
    return (is_dubbed, is_not_primary, is_drc, -lang_pref, abr_score)


def _extract_trusted_video_lang(
    info: dict[str, Any],
    selected_audio_fmt: dict[str, Any] | None = None,
) -> tuple[str | None, str | None]:
    """Return (lang_code, source) from trusted yt-dlp metadata or Vietnamese title."""

    def _norm_lang(raw: Any) -> str | None:
        if not isinstance(raw, str):
            return None
        code = re.split(r"[-_]", raw.strip().lower(), maxsplit=1)[0]
        if code in _TRUSTED_LANG_SKIP or code not in _ALLOWED_LANG_CODES:
            return None
        return code

    if selected_audio_fmt is not None:
        audio_lang = _norm_lang(selected_audio_fmt.get("language"))
        if audio_lang is not None:
            return audio_lang, "metadata"

    info_lang = _norm_lang(info.get("language"))
    if info_lang is not None:
        return info_lang, "metadata"

    title = info.get("title")
    if isinstance(title, str) and len(_VI_UNIQUE_CHAR_RE.findall(title)) >= 2:
        return "vi", "title"

    return None, None


def _is_allowed_caption_url(raw_url: str) -> bool:
    """Strictly validate YouTube timedtext caption URL (SSRF-safe, no tlang)."""
    if not isinstance(raw_url, str) or not raw_url:
        return False
    if any(ch in raw_url for ch in ("\r", "\n", "\0")) or any(
        ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw_url
    ):
        return False
    try:
        parsed = urlsplit(raw_url)
    except ValueError:
        return False
    if parsed.scheme.lower() != "https":
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return False
    if not any(host == allowed or host.endswith("." + allowed) for allowed in _CAPTION_ALLOWED_HOSTS):
        return False
    query_params = parse_qs(parsed.query, keep_blank_values=True)
    return "tlang" not in query_params


def _extract_native_caption_json3_url(
    info: dict[str, Any],
    preferred_lang: str | None = None,
) -> str | None:
    """Extract a native (non-translated) json3 URL strictly from automatic_captions."""
    auto_caps = info.get("automatic_captions")
    if not isinstance(auto_caps, dict):
        return None

    lower_caps: dict[str, Any] = {}
    for key, val in auto_caps.items():
        if isinstance(key, str):
            lower_caps[key.strip().lower()] = val

    priority: list[str] = []
    for lang in (preferred_lang, "vi", "en"):
        if not isinstance(lang, str):
            continue
        cleaned = lang.strip().lower()
        if cleaned and cleaned not in priority:
            priority.append(cleaned)

    for lang in priority:
        for candidate_key in (lang, f"{lang}-orig"):
            formats = lower_caps.get(candidate_key)
            if not isinstance(formats, list):
                continue
            for fmt in formats:
                if not isinstance(fmt, dict):
                    continue
                if str(fmt.get("ext") or "").strip().lower() != "json3":
                    continue
                url = fmt.get("url")
                if isinstance(url, str) and _is_allowed_caption_url(url):
                    return url
    return None


def _normalize_caption_token(token: str) -> str:
    """Lowercase and strip outer punctuation from a caption word token."""
    return token.lower().strip(_CAPTION_STRIP_CHARS)


def _parse_yt_json3_beep_spans(raw_bytes: bytes) -> tuple[tuple[float, float], ...]:
    """Parse YouTube json3 automatic captions into merged (start_sec, end_sec) beep spans."""
    if not raw_bytes or len(raw_bytes) > _CAPTION_MAX_BYTES:
        return ()
    try:
        data = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    except (ValueError, TypeError):
        return ()
    if not isinstance(data, dict):
        return ()

    events = data.get("events")
    if not isinstance(events, list):
        return ()

    all_tokens: list[tuple[float, str, str, int]] = []
    for ev_idx, ev in enumerate(events):
        if not isinstance(ev, dict):
            continue
        base_ms = ev.get("tStartMs")
        if not isinstance(base_ms, (int, float)) or isinstance(base_ms, bool) or base_ms < 0:
            continue
        segs = ev.get("segs")
        if not isinstance(segs, list) or not segs:
            continue

        for idx, seg in enumerate(segs):
            if not isinstance(seg, dict):
                continue
            utf8_text = seg.get("utf8")
            if not isinstance(utf8_text, str) or not utf8_text.strip():
                continue
            if idx == 0:
                offset_ms = seg.get("tOffsetMs", 0)
            else:
                if "tOffsetMs" not in seg:
                    continue
                offset_ms = seg.get("tOffsetMs")
            if (
                not isinstance(offset_ms, (int, float))
                or isinstance(offset_ms, bool)
                or offset_ms < 0
            ):
                continue
            start_sec = (float(base_ms) + float(offset_ms)) / 1000.0
            sanitized = _YT_BRACKET_CENSOR_RE.sub(" [__] ", utf8_text)
            for raw_tok in sanitized.split():
                if raw_tok:
                    all_tokens.append(
                        (start_sec, raw_tok, _normalize_caption_token(raw_tok), ev_idx)
                    )

    if not all_tokens:
        return ()

    all_tokens.sort(key=lambda item: item[0])
    num_tokens = len(all_tokens)

    def _next_start_after(tok_idx: int, tokens: list[tuple[float, str, str, int]]) -> float | None:
        cur_s = tokens[tok_idx][0]
        cur_ev = tokens[tok_idx][3]
        for j in range(tok_idx + 1, len(tokens)):
            if tokens[j][3] == cur_ev and tokens[j][0] > cur_s:
                return tokens[j][0]
        return None

    raw_spans: list[tuple[float, float]] = []
    for i in range(num_tokens):
        start_sec, raw_tok, norm_tok, _ev_idx = all_tokens[i]
        if (
            raw_tok == "[__]"
            or _YT_MASKED_PROFANITY_RE.search(raw_tok)
            or norm_tok in _CAPTION_STRICT_SINGLE_TERMS
        ):
            next_start = _next_start_after(i, all_tokens)
            dur = (
                max(0.35, min(1.00, next_start - start_sec))
                if next_start is not None
                else 0.50
            )
            shifted_start = round(max(0.0, start_sec - _CAPTION_PRE_SHIFT_SEC), 3)
            end_sec = round(start_sec + dur, 3)
            raw_spans.append((shifted_start, end_sec))

        if not norm_tok:
            continue
        for seq in _CAPTION_STRICT_MULTI_WORD_SEQUENCES:
            seq_len = len(seq)
            if i + seq_len > num_tokens:
                continue
            if all(all_tokens[i + j][2] == seq[j] for j in range(seq_len)) and all(
                all_tokens[i + j][0] - all_tokens[i + j - 1][0] <= 1.2
                for j in range(1, seq_len)
            ):
                last_idx = i + seq_len - 1
                last_start = all_tokens[last_idx][0]
                next_start = _next_start_after(last_idx, all_tokens)
                last_dur = (
                    max(0.35, min(1.00, next_start - last_start))
                    if next_start is not None
                    else 0.50
                )
                shifted_start = round(max(0.0, start_sec - _CAPTION_PRE_SHIFT_SEC), 3)
                end_sec = round(last_start + last_dur, 3)
                raw_spans.append((shifted_start, end_sec))

    if not raw_spans:
        return ()

    raw_spans.sort()
    merged: list[tuple[float, float]] = [raw_spans[0]]
    for start_s, end_s in raw_spans[1:]:
        prev_s, prev_e = merged[-1]
        if start_s <= prev_e + 0.05:
            merged[-1] = (prev_s, max(prev_e, end_s))
        else:
            merged.append((start_s, end_s))
            if len(merged) >= _CAPTION_MAX_SPANS_PER_VIDEO:
                break
    return tuple(merged[:_CAPTION_MAX_SPANS_PER_VIDEO])


class _CaptionSpanStore:
    """Bounded LRU + SingleFlight lazy fetcher for YouTube native json3 beep spans."""

    def __init__(
        self,
        *,
        max_videos: int = _CAPTION_CACHE_MAX_VIDEOS,
        timeout_sec: float = _CAPTION_FETCH_TIMEOUT_SEC,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._max_videos = max(1, max_videos)
        self._timeout_sec = timeout_sec
        self._transport = transport
        self._cache: OrderedDict[str, tuple[tuple[float, float], ...]] = OrderedDict()
        self._inflight: dict[str, asyncio.Task[tuple[tuple[float, float], ...]]] = {}
        self._circuit_open_until: float = 0.0

    def _put_cache(self, video_id: str, spans: tuple[tuple[float, float], ...]) -> None:
        self._cache.pop(video_id, None)
        while len(self._cache) >= self._max_videos:
            self._cache.popitem(last=False)
        self._cache[video_id] = spans

    async def get_spans(
        self,
        video_id: str,
        url: str | None,
        user_agent: str | None = None,
    ) -> tuple[tuple[float, float], ...]:
        if not url or time.monotonic() < self._circuit_open_until:
            return ()
        if not _is_allowed_caption_url(url):
            return ()
        if video_id in self._cache:
            self._cache.move_to_end(video_id)
            return self._cache[video_id]

        existing_task = self._inflight.get(video_id)
        if existing_task is not None:
            return await existing_task

        task = asyncio.create_task(self._fetch_and_parse(video_id, url, user_agent))
        self._inflight[video_id] = task
        try:
            return await task
        finally:
            if self._inflight.get(video_id) is task:
                self._inflight.pop(video_id, None)

    async def _fetch_and_parse(
        self,
        video_id: str,
        url: str,
        user_agent: str | None,
    ) -> tuple[tuple[float, float], ...]:
        headers: dict[str, str] = {}
        safe_ua = _sanitize_user_agent(user_agent)
        if safe_ua is not None:
            headers["User-Agent"] = safe_ua

        try:
            async with (
                httpx.AsyncClient(
                    follow_redirects=False,
                    timeout=httpx.Timeout(self._timeout_sec),
                    trust_env=False,
                    transport=self._transport,
                ) as client,
                client.stream("GET", url, headers=headers) as resp,
            ):
                if resp.status_code == 429:
                    self._circuit_open_until = time.monotonic() + _CAPTION_CIRCUIT_BREAKER_SEC
                    logger.warning(
                        "YouTube caption fetch hit HTTP 429; circuit breaker open for %.0fs",
                        _CAPTION_CIRCUIT_BREAKER_SEC,
                    )
                    self._put_cache(video_id, ())
                    return ()
                if resp.status_code != 200:
                    self._put_cache(video_id, ())
                    return ()

                buf = bytearray()
                async for chunk in resp.aiter_bytes(_STREAM_CHUNK_BYTES):
                    if not chunk:
                        continue
                    buf.extend(chunk)
                    if len(buf) > _CAPTION_MAX_BYTES:
                        self._put_cache(video_id, ())
                        return ()

            spans = _parse_yt_json3_beep_spans(bytes(buf))
            self._put_cache(video_id, spans)
            logger.info("Cached yt caption spans: video_id=%s count=%d", video_id, len(spans))
            return spans
        except (TimeoutError, httpx.HTTPError, OSError):
            self._put_cache(video_id, ())
            return ()


def _merge_caption_spans_into_payload(
    payload_bytes: bytes,
    caption_spans: tuple[tuple[float, float], ...],
    chunk_start_sec: float,
    chunk_end_sec: float,
) -> bytes:
    """Merge overlapping YouTube caption beep spans into a Modal transcript JSON payload."""
    if not caption_spans:
        return payload_bytes
    overlapping = [
        (s, e)
        for s, e in caption_spans
        if e >= chunk_start_sec and s <= chunk_end_sec
    ]
    if not overlapping:
        return payload_bytes

    try:
        data = json.loads(payload_bytes)
    except (ValueError, TypeError):
        return payload_bytes
    if not isinstance(data, dict):
        return payload_bytes

    existing_raw = data.get("beep_spans")
    beep_spans: list[dict[str, Any]] = list(existing_raw) if isinstance(existing_raw, list) else []
    existing_ranges: list[tuple[float, float]] = []
    for item in beep_spans:
        if not isinstance(item, dict):
            continue
        es = item.get("start_sec")
        ee = item.get("end_sec")
        if (
            isinstance(es, (int, float))
            and not isinstance(es, bool)
            and isinstance(ee, (int, float))
            and not isinstance(ee, bool)
        ):
            existing_ranges.append((float(es), float(ee)))

    added = 0
    for s, e in overlapping:
        s_clamped = round(max(chunk_start_sec, s), 3)
        e_clamped = round(max(s_clamped, min(chunk_end_sec, e)), 3)
        if e_clamped <= s_clamped:
            continue
        if any(abs(ex_s - s_clamped) < 0.10 or (ex_s <= s_clamped <= ex_e) for ex_s, ex_e in existing_ranges):
            continue
        beep_spans.append(
            {
                "start_sec": s_clamped,
                "end_sec": e_clamped,
                "mode": "beep",
                "word": "[REDACTED]",
            }
        )
        existing_ranges.append((s_clamped, e_clamped))
        added += 1

    if added == 0:
        return payload_bytes

    beep_spans.sort(key=lambda sp: float(sp.get("start_sec", 0.0)))
    data["beep_spans"] = beep_spans
    if data.get("action") == ActionType.ALLOW.value:
        data["action"] = ActionType.SOFT_INTERVENTION.value
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _extract_stream_details_from_info(
    info: dict[str, Any],
    *,
    dns_resolver: DnsResolver | None = None,
) -> tuple[str | None, str | None, str | None, dict[str, Any] | None]:
    """Select best playable (video_url, audio_url, user_agent, audio_fmt) from yt-dlp info."""
    if info.get("live_status") in ("is_live", "is_upcoming") or info.get("is_live") is True:
        raise ValueError("UNSUPPORTED_LIVESTREAM")

    all_usable: list[dict[str, Any]] = []
    for key in ("formats", "requested_formats"):
        entries = info.get(key)
        if not isinstance(entries, list):
            continue
        for fmt in entries:
            if _is_usable_format(fmt):
                all_usable.append(fmt)

    duration_raw = info.get("duration")
    is_long = (
        isinstance(duration_raw, (int, float))
        and not isinstance(duration_raw, bool)
        and duration_raw >= _HLS_PREFER_MIN_DURATION_SEC
    )
    if is_long:
        hls_video_candidates = [
            f
            for f in all_usable
            if str(f.get("protocol") or "").strip().lower() in ("m3u8", "m3u8_native")
            and f.get("vcodec") not in (None, "none")
            and _min_video_dim(f) <= 360
        ]
        if hls_video_candidates:
            best_hls_video = min(
                hls_video_candidates,
                key=lambda f: (_video_codec_rank(f), -_min_video_dim(f)),
            )
            hls_audio_candidates = [f for f in all_usable if _is_hls_audio_format(f)]
            best_hls_audio: dict[str, Any] | None = None
            if hls_audio_candidates:
                best_hls_audio = min(hls_audio_candidates, key=_hls_audio_sort_key)
            else:
                direct_audio_candidates = [
                    f
                    for f in all_usable
                    if f.get("acodec") not in (None, "none")
                    and f.get("vcodec") in (None, "none")
                    and _protocol_rank(f) == 0
                ]
                if direct_audio_candidates:
                    best_hls_audio = min(direct_audio_candidates, key=_audio_sort_key)
            hls_video_url = validate_media_stream_url(
                str(best_hls_video["url"]), resolver=dns_resolver
            )
            hls_audio_url = (
                validate_media_stream_url(
                    str(best_hls_audio["url"]), resolver=dns_resolver
                )
                if best_hls_audio is not None
                else hls_video_url
            )
            hls_ua = _extract_format_user_agent((best_hls_video, best_hls_audio), info)
            return hls_video_url, hls_audio_url, hls_ua, (best_hls_audio or best_hls_video)

    muxed_candidates = [
        f
        for f in all_usable
        if f.get("vcodec") not in (None, "none")
        and f.get("acodec") not in (None, "none")
        and _protocol_rank(f) == 0
        and _min_video_dim(f) <= 360
    ]
    if muxed_candidates:
        best_muxed = min(
            muxed_candidates,
            key=lambda f: (_video_codec_rank(f), -_min_video_dim(f)),
        )
        validated_muxed = validate_media_stream_url(str(best_muxed["url"]), resolver=dns_resolver)
        ua = _extract_format_user_agent((best_muxed,), info)
        return validated_muxed, validated_muxed, ua, best_muxed

    best_video_fmt: dict[str, Any] | None = None
    best_audio_fmt: dict[str, Any] | None = None
    video_url: str | None = None
    audio_url: str | None = None

    split_video_candidates = [
        f
        for f in all_usable
        if f.get("vcodec") not in (None, "none") and _protocol_rank(f) <= 1
    ]
    if split_video_candidates:
        min_proto = min(_protocol_rank(f) for f in split_video_candidates)
        proto_pool = [f for f in split_video_candidates if _protocol_rank(f) == min_proto]
        for max_h in (240, 360, 480):
            tier = [f for f in proto_pool if _min_video_dim(f) <= max_h]
            if tier:
                best_video_fmt = min(
                    tier,
                    key=lambda f: (_video_codec_rank(f), -_min_video_dim(f)),
                )
                break
        if best_video_fmt is None:
            best_video_fmt = min(
                proto_pool,
                key=lambda f: (_min_video_dim(f), _video_codec_rank(f)),
            )
        video_url = validate_media_stream_url(str(best_video_fmt["url"]), resolver=dns_resolver)

    audio_candidates = [
        f
        for f in all_usable
        if (
            f.get("acodec") not in (None, "none")
            and f.get("vcodec") in (None, "none")
            and _protocol_rank(f) <= 1
        )
        or _is_hls_audio_format(f)
    ]
    if audio_candidates:
        best_audio_fmt = min(audio_candidates, key=_audio_sort_key)
        audio_url = validate_media_stream_url(str(best_audio_fmt["url"]), resolver=dns_resolver)

    if video_url is None:
        raw_top = info.get("url")
        if isinstance(raw_top, str) and raw_top and info.get("has_drm") is not True:
            validated = validate_media_stream_url(raw_top, resolver=dns_resolver)
            video_url = validated
            if audio_url is None:
                audio_url = validated

    if video_url is None:
        raise InvalidVideoError("No playable video stream available")

    if audio_url is None:
        audio_url = video_url

    ua = _extract_format_user_agent((best_video_fmt, best_audio_fmt), info)
    return video_url, audio_url, ua, best_audio_fmt


def _extract_stream_selection_from_info(
    info: dict[str, Any],
    *,
    dns_resolver: DnsResolver | None = None,
) -> tuple[str | None, str | None, str | None]:
    """Select best playable (video_url, audio_url, user_agent) from yt-dlp info dict."""
    video_url, audio_url, ua, _audio_fmt = _extract_stream_details_from_info(
        info, dns_resolver=dns_resolver
    )
    return video_url, audio_url, ua


def _extract_stream_urls_from_info(
    info: dict[str, Any],
    *,
    dns_resolver: DnsResolver | None = None,
) -> tuple[str | None, str | None]:
    """Backwards-compatible wrapper returning (video_url, audio_url)."""
    video_url, audio_url, _ua = _extract_stream_selection_from_info(
        info, dns_resolver=dns_resolver
    )
    return video_url, audio_url


async def _run_ffmpeg_to_bytes(
    cmd: list[str],
    out_path: Path,
    *,
    max_bytes: int,
    timeout_sec: float,
    proc_registry: set[asyncio.subprocess.Process] | None = None,
) -> bytes:
    """Execute ffmpeg argv safely (no shell), enforce timeout and max byte cap."""
    async with _get_ffmpeg_semaphore():
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=(os.name != "nt"),
            **_windows_no_window_kwargs(),
        )
        if proc_registry is not None:
            proc_registry.add(proc)
        try:
            try:
                _, stderr_bytes = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
            except (TimeoutError, asyncio.CancelledError):
                _kill_process_group(proc)
                with contextlib.suppress(TimeoutError, OSError, ProcessLookupError):
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                raise
        finally:
            if proc_registry is not None:
                proc_registry.discard(proc)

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


async def _run_ffmpeg_to_file(
    cmd: list[str],
    out_path: Path,
    *,
    max_bytes: int,
    timeout_sec: float,
    proc_registry: set[asyncio.subprocess.Process] | None = None,
    raise_on_error: bool = False,
) -> bool:
    """Execute ffmpeg argv safely (no shell) into out_path; return True if size is valid."""
    async with _get_ffmpeg_semaphore():
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=(os.name != "nt"),
            **_windows_no_window_kwargs(),
        )
        if proc_registry is not None:
            proc_registry.add(proc)
        try:
            try:
                _, stderr_bytes = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
            except (TimeoutError, asyncio.CancelledError):
                _kill_process_group(proc)
                with contextlib.suppress(TimeoutError, OSError, ProcessLookupError):
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                raise
        finally:
            if proc_registry is not None:
                proc_registry.discard(proc)

    if proc.returncode != 0:
        err_preview = (stderr_bytes or b"").decode("utf-8", errors="replace").splitlines()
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
        logger.debug("Rolling segment ffmpeg failed: %s", msg)
        if raise_on_error:
            raise RuntimeError(msg)
        return False

    try:
        size = out_path.stat().st_size if out_path.is_file() else 0
    except OSError:
        return False
    return 0 < size <= max_bytes


async def _call_run_ffmpeg_to_bytes(
    cmd: list[str],
    out_path: Path,
    *,
    max_bytes: int,
    timeout_sec: float,
    proc_registry: set[asyncio.subprocess.Process] | None = None,
) -> bytes:
    """Call _run_ffmpeg_to_bytes, staying compatible with stubs lacking proc_registry."""
    if proc_registry is not None:
        try:
            return await _run_ffmpeg_to_bytes(
                cmd,
                out_path,
                max_bytes=max_bytes,
                timeout_sec=timeout_sec,
                proc_registry=proc_registry,
            )
        except TypeError as exc:
            if "proc_registry" not in str(exc):
                raise
    return await _run_ffmpeg_to_bytes(
        cmd,
        out_path,
        max_bytes=max_bytes,
        timeout_sec=timeout_sec,
    )


def _error_response(status_code: int, error_code: str, detail: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error_code": error_code, "detail": detail},
    )


def _error_payload(
    status_code: int, error_code: str, detail: str
) -> tuple[int, bytes, str, str | None]:
    body = json.dumps(
        {"error_code": error_code, "detail": detail},
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return status_code, body, "application/json", None


def _httpx_response_payload(resp: httpx.Response) -> tuple[int, bytes, str, str | None]:
    content_type = resp.headers.get("content-type", "application/json")
    media_type = content_type.split(";", 1)[0].strip() or "application/json"
    retry_after = resp.headers.get("retry-after")
    return resp.status_code, resp.content, media_type, retry_after


def _upstream_headers(
    *,
    demo_code: str,
    incoming_demo_code: str | None = None,
    meta_payload: dict[str, Any] | None = None,
    content_type: str | None = None,
    lang_source: str | None = None,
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
    if lang_source in {"metadata", "title"}:
        headers["X-ChildSafe-Lang-Source"] = lang_source
    return headers


def _validate_visual_binary_batch_basic(payload: bytes, *, max_tiles: int) -> bool:
    """Validate `[u8 count][count * (u32_be len + jpeg)]` framing and JPEG magic without Pillow."""
    if not payload:
        return False
    count = payload[0]
    if count < 1 or count > max_tiles:
        return False
    offset = 1
    total_len = len(payload)
    for _ in range(count):
        if offset + 4 > total_len:
            return False
        (jpeg_len,) = struct.unpack_from(">I", payload, offset)
        offset += 4
        if jpeg_len == 0 or offset + jpeg_len > total_len:
            return False
        if not payload[offset : offset + len(_VISUAL_JPEG_MAGIC)].startswith(_VISUAL_JPEG_MAGIC):
            return False
        offset += jpeg_len
    return offset == total_len


def _has_valid_av_magic(payload: bytes) -> bool:
    """Return True when payload starts with EBML (WebM/MKV) or ISO BMFF (ftyp) magic."""
    if len(payload) >= 4 and payload[:4] == _AV_EBML_MAGIC:
        return True
    return len(payload) >= 8 and payload[4:8] == _AV_FTYP_MAGIC


def _relay_httpx_response(resp: httpx.Response) -> Response:
    content_type = resp.headers.get("content-type", "application/json")
    headers: dict[str, str] = {}
    retry_after = resp.headers.get("retry-after")
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return Response(
        content=resp.content,
        status_code=resp.status_code,
        media_type=content_type.split(";", 1)[0].strip() or "application/json",
        headers=headers or None,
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
    neg_unavailable_cache = _NegativeUnavailableCache()
    result_cache = _LocalResultCache()
    caption_store = _CaptionSpanStore()
    local_buffer = _LocalMediaBuffer()
    rolling_segments = _RollingSegmentCache()
    scene_tracker = _StaticSceneTracker()
    local_blocklist = load_local_blocklist()
    single_flight = SingleFlight()
    seek_av_sem = asyncio.Semaphore(1)
    bg_av_sem = asyncio.Semaphore(1)
    tr_sem = asyncio.Semaphore(1)
    seg_sem = asyncio.Semaphore(1)
    visual_sem = asyncio.Semaphore(2)
    av_chunk_sem = asyncio.Semaphore(2)
    text_batch_sem = asyncio.Semaphore(4)
    active_bg_procs: dict[str, set[asyncio.subprocess.Process]] = {}
    video_locks: dict[str, asyncio.Lock] = {}
    skipped_buffer_videos: OrderedDict[str, None] = OrderedDict()
    active_av_videos: OrderedDict[str, None] = OrderedDict()
    readyz_cache: dict[str, tuple[float, int, bytes, str]] = {}
    prefetch_tasks: dict[str, asyncio.Task[Path | None]] = {}
    segment_tasks: dict[tuple[str, int], asyncio.Task[Path | None]] = {}
    executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="helper_ytdlp")
    client_holder: dict[str, httpx.AsyncClient] = {}
    last_modal_warm_at: float | None = None

    def _mark_modal_warm() -> None:
        nonlocal last_modal_warm_at
        last_modal_warm_at = time.monotonic()

    def _mark_modal_cold() -> None:
        nonlocal last_modal_warm_at
        last_modal_warm_at = None
        readyz_cache.clear()

    def _is_modal_warm() -> bool:
        return (
            last_modal_warm_at is not None
            and (time.monotonic() - last_modal_warm_at) <= _MODAL_WARM_WINDOW_SEC
        )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        cleaned = cleanup_orphan_temp_dirs()
        if cleaned > 0:
            logger.info("Cleaned up %d orphan ChildSafe temp director(ies)", cleaned)
        client_holder["client"] = httpx.AsyncClient(
            base_url=validated_modal_url,
            timeout=httpx.Timeout(30.0, connect=10.0),
            transport=transport,
            follow_redirects=False,
        )
        try:
            yield
        finally:
            pending = list(prefetch_tasks.values()) + list(segment_tasks.values())
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            local_buffer.cleanup()
            rolling_segments.cleanup()
            await client_holder["client"].aclose()
            executor.shutdown(wait=False)

    app = FastAPI(title="ChildSafe Local Helper", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[f"chrome-extension://{ext_id}"],
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-Demo-Code", "X-Request-Id", "X-ChildSafe-Meta"],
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

    def _kill_bg_procs(video_id: str) -> None:
        procs = active_bg_procs.pop(video_id, set())
        for proc in procs:
            _kill_process_group(proc)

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

    def _mark_av_video_active(video_id: str) -> None:
        active_av_videos.pop(video_id, None)
        while len(active_av_videos) >= _ACTIVE_VIDEOS_MAX_ENTRIES:
            active_av_videos.popitem(last=False)
        active_av_videos[video_id] = None

    async def _prefetch_muxed_stream(video_id: str, stream: _CachedStream) -> Path | None:
        if not stream.video_url:
            return None
        if local_buffer.get(video_id) is not None or video_id in skipped_buffer_videos:
            return None

        audio_url = stream.audio_url
        is_split = bool(audio_url and audio_url != stream.video_url)
        lock = _get_video_lock(video_id)
        async with lock:
            cached_path = local_buffer.get(video_id)
            if cached_path is not None:
                return cached_path
            if video_id in skipped_buffer_videos:
                return None

            download_timeout = max(ytdlp_timeout_sec * 4.0, 60.0)
            try:
                if not is_split or audio_url is None:
                    downloaded = await asyncio.wait_for(
                        _download_muxed_stream_async(
                            stream.video_url,
                            local_buffer.directory,
                            video_id,
                            max_bytes=_LOCAL_BUF_MAX_FILE_BYTES,
                            timeout_sec=download_timeout,
                            user_agent=stream.user_agent,
                            dns_resolver=dns_resolver,
                            filename_suffix=".mp4",
                        ),
                        timeout=download_timeout,
                    )
                    if downloaded is None:
                        _mark_buffer_skipped(video_id)
                        return None
                    return local_buffer.put(video_id, downloaded)

                v_path = await asyncio.wait_for(
                    _download_muxed_stream_async(
                        stream.video_url,
                        local_buffer.directory,
                        video_id,
                        max_bytes=_LOCAL_BUF_MAX_VIDEO_BYTES,
                        timeout_sec=download_timeout,
                        user_agent=stream.user_agent,
                        dns_resolver=dns_resolver,
                        filename_suffix=".video.mp4",
                    ),
                    timeout=download_timeout,
                )
                if v_path is None:
                    _cleanup_video_files(local_buffer.directory, video_id)
                    _mark_buffer_skipped(video_id)
                    return None
                a_path = await asyncio.wait_for(
                    _download_muxed_stream_async(
                        audio_url,
                        local_buffer.directory,
                        video_id,
                        max_bytes=_LOCAL_BUF_MAX_AUDIO_BYTES,
                        timeout_sec=download_timeout,
                        user_agent=stream.user_agent,
                        dns_resolver=dns_resolver,
                        filename_suffix=".audio.m4a",
                    ),
                    timeout=download_timeout,
                )
                if a_path is None:
                    _cleanup_video_files(local_buffer.directory, video_id)
                    _mark_buffer_skipped(video_id)
                    return None
                stored_video, _ = local_buffer.put_pair(video_id, v_path, a_path)
                return stored_video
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

    def _schedule_prefetch(video_id: str, stream: _CachedStream | None = None) -> None:
        if not isinstance(video_id, str) or not _YOUTUBE_VIDEO_ID_RE.fullmatch(video_id):
            return
        if stream is None or not stream.video_url:
            return
        if (
            stream.duration_sec is not None
            and stream.duration_sec >= _FULL_BUF_SKIP_MIN_DURATION_SEC
        ):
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

    async def _prefetch_rolling_segment(
        video_id: str,
        seg_idx: int,
        stream: _CachedStream,
    ) -> Path | None:
        if not stream.video_url:
            return None
        if local_buffer.get_pair(video_id) is not None:
            return None
        existing = rolling_segments.get(video_id, seg_idx)
        if existing is not None:
            return existing
        try:
            vid = _validate_buffer_video_id(video_id)
        except ValueError:
            return None
        if seg_idx < 0:
            return None

        step_sec, seg_duration_sec, _prefetch_offset_sec, seg_max_bytes = _segment_params(
            stream.duration_sec
        )
        seg_start = seg_idx * step_sec
        part_path = rolling_segments.directory / f"{vid}_{seg_idx}.mp4.part"
        final_path = rolling_segments.directory / f"{vid}_{seg_idx}.mp4"
        seg_timeout = max(ffmpeg_timeout_sec * 2.0, 45.0)
        proc_registry = active_bg_procs.setdefault(vid, set())

        cur_stream = stream
        for attempt in range(2):
            if not cur_stream.video_url:
                return None
            try:
                safe_video_url = validate_media_stream_url(
                    cur_stream.video_url, resolver=dns_resolver
                )
                safe_audio_url = (
                    validate_media_stream_url(cur_stream.audio_url, resolver=dns_resolver)
                    if cur_stream.audio_url and cur_stream.audio_url != cur_stream.video_url
                    else None
                )
            except UnsafeUrlError:
                return None

            cmd = build_rolling_segment_ffmpeg_cmd(
                safe_video_url,
                seg_start,
                part_path,
                duration_sec=seg_duration_sec,
                audio_url=safe_audio_url,
                user_agent=cur_stream.user_agent,
            )
            try:
                async with seg_sem:
                    if local_buffer.get_pair(vid) is not None:
                        return None
                    cached_again = rolling_segments.get(vid, seg_idx)
                    if cached_again is not None:
                        return cached_again
                    ok = await _run_ffmpeg_to_file(
                        cmd,
                        part_path,
                        max_bytes=seg_max_bytes,
                        timeout_sec=seg_timeout,
                        proc_registry=proc_registry,
                        raise_on_error=True,
                    )
                    if not ok:
                        with contextlib.suppress(OSError):
                            part_path.unlink(missing_ok=True)
                        return None
                    os.replace(part_path, final_path)
                    return rolling_segments.put(vid, seg_idx, final_path)
            except asyncio.CancelledError:
                with contextlib.suppress(OSError):
                    part_path.unlink(missing_ok=True)
                raise
            except RuntimeError as exc:
                with contextlib.suppress(OSError):
                    part_path.unlink(missing_ok=True)
                if attempt == 0 and _is_url_expired_error(str(exc)):
                    logger.info(
                        "Rolling segment ffmpeg hit expired stream URL for video_id=%s seg=%d; refreshing once",
                        vid,
                        seg_idx,
                    )
                    cache.clear(video_id=vid)
                    try:
                        cur_stream = await _resolve_stream(vid, force_refresh=True)
                    except Exception as refresh_exc:  # noqa: BLE001
                        logger.debug(
                            "Rolling segment URL refresh failed for video_id=%s seg=%d (%s)",
                            vid,
                            seg_idx,
                            type(refresh_exc).__name__,
                        )
                        return None
                    continue
                logger.debug(
                    "Rolling segment prefetch failed for video_id=%s seg=%d (%s)",
                    vid,
                    seg_idx,
                    type(exc).__name__,
                )
                return None
            except (TimeoutError, FileNotFoundError, OSError, ValueError) as exc:
                logger.debug(
                    "Rolling segment prefetch failed for video_id=%s seg=%d (%s)",
                    vid,
                    seg_idx,
                    type(exc).__name__,
                )
                with contextlib.suppress(OSError):
                    part_path.unlink(missing_ok=True)
                return None
        return None

    def _schedule_segment_prefetch(
        video_id: str,
        seg_idx: int,
        stream: _CachedStream | None = None,
    ) -> None:
        if not isinstance(video_id, str) or not _YOUTUBE_VIDEO_ID_RE.fullmatch(video_id):
            return
        if not isinstance(seg_idx, int) or isinstance(seg_idx, bool) or seg_idx < 0:
            return
        if stream is None or not stream.video_url:
            return
        if local_buffer.get_pair(video_id) is not None:
            return
        if rolling_segments.get(video_id, seg_idx) is not None:
            return

        key = (video_id, seg_idx)
        existing = segment_tasks.get(key)
        if existing is not None and not existing.done():
            return

        task = asyncio.create_task(_prefetch_rolling_segment(video_id, seg_idx, stream))
        segment_tasks[key] = task

        def _on_seg_done(t: asyncio.Task[Path | None]) -> None:
            if segment_tasks.get(key) is t:
                segment_tasks.pop(key, None)
            if not t.cancelled():
                exc = t.exception()
                if exc is not None:
                    logger.debug(
                        "Rolling segment task failed for video_id=%s seg=%d (%s)",
                        video_id,
                        seg_idx,
                        type(exc).__name__,
                    )

        task.add_done_callback(_on_seg_done)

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
            if info.get("live_status") in ("is_live", "is_upcoming") or bool(info.get("is_live")):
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

            video_url, audio_url, user_agent, selected_audio_fmt = _extract_stream_details_from_info(
                info, dns_resolver=dns_resolver
            )
            detected_video_lang, detected_lang_source = _extract_trusted_video_lang(
                info, selected_audio_fmt
            )
            caption_json3_url = _extract_native_caption_json3_url(
                info, preferred_lang=detected_video_lang
            )
            duration_raw = info.get("duration")
            duration_sec = float(duration_raw) if isinstance(duration_raw, (int, float)) else None
            return cache.put(
                video_id,
                session_id=session_id,
                video_url=video_url,
                audio_url=audio_url,
                duration_sec=duration_sec,
                age_restricted=False,
                user_agent=user_agent,
                detected_video_lang=detected_video_lang,
                detected_lang_source=detected_lang_source,
                caption_json3_url=caption_json3_url,
            )

        if force_refresh:
            return await _do_resolve()
        return await single_flight.run(f"prepare:{video_id}", _do_resolve)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "mode": "local_helper"}

    @app.get("/readyz")
    async def readyz(request: Request) -> Response:
        now = time.monotonic()
        cached = readyz_cache.get("readyz")
        if cached is not None and now < cached[0]:
            _, status_code, body, media_type = cached
            return Response(content=body, status_code=status_code, media_type=media_type)

        incoming_demo_code = request.headers.get("X-Demo-Code")

        async def _fetch_readyz() -> tuple[int, bytes, str, str | None]:
            cached_inner = readyz_cache.get("readyz")
            if cached_inner is not None and time.monotonic() < cached_inner[0]:
                _, sc, body_bytes, mt = cached_inner
                return sc, body_bytes, mt, None
            try:
                resp = await _get_client().get(
                    "/readyz",
                    headers=_upstream_headers(
                        demo_code=demo_code,
                        incoming_demo_code=incoming_demo_code,
                    ),
                )
            except httpx.HTTPError:
                _mark_modal_cold()
                return _error_payload(502, "UPSTREAM_UNREACHABLE", "Backend is unreachable")

            status_code, body_bytes, media_type, retry_after = _httpx_response_payload(resp)
            if status_code == 200:
                _mark_modal_warm()
                try:
                    parsed = json.loads(body_bytes)
                except (ValueError, TypeError):
                    parsed = None
                if (
                    isinstance(parsed, dict)
                    and parsed.get("av_ready") is True
                    and parsed.get("transcript_ready") is True
                ):
                    readyz_cache["readyz"] = (
                        time.monotonic() + _READYZ_CACHE_TTL_SEC,
                        status_code,
                        body_bytes,
                        media_type,
                    )
            elif status_code in (502, 503):
                _mark_modal_cold()
            return status_code, body_bytes, media_type, retry_after

        status_code, content, media_type, retry_after = await single_flight.run(
            "readyz", _fetch_readyz
        )
        headers = {"Retry-After": retry_after} if retry_after is not None else None
        return Response(
            content=content,
            status_code=status_code,
            media_type=media_type,
            headers=headers,
        )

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
            if resp.status_code in (502, 503):
                _mark_modal_cold()
            return _relay_httpx_response(resp)
        except httpx.HTTPError:
            _mark_modal_cold()
            return _error_response(502, "UPSTREAM_UNREACHABLE", "Backend is unreachable")

    @app.get("/api/v1/video/{video_id}/captions")
    async def get_video_captions(video_id: str) -> Response:
        try:
            build_youtube_watch_url(video_id)
        except InvalidVideoError as exc:
            return _error_response(400, exc.error_code, exc.detail)
        cached_entry = cache.get(video_id)
        if cached_entry is None or not cached_entry.caption_json3_url:
            return JSONResponse({"video_id": video_id, "beep_spans": []})
        caption_spans = await caption_store.get_spans(
            video_id,
            cached_entry.caption_json3_url,
            cached_entry.user_agent,
        )
        spans_payload = [
            {"start_sec": s, "end_sec": e, "mode": "beep", "word": "[REDACTED]"}
            for s, e in caption_spans
        ]
        return JSONResponse({"video_id": video_id, "beep_spans": spans_payload})

    @app.post("/api/v1/url/check", response_model=URLCheckResponse)
    async def url_check(req: URLCheckRequest) -> URLCheckResponse:
        blocked = _match_blocklist_domain(req.hostname, local_blocklist)
        return URLCheckResponse(
            hostname=req.hostname,
            blocked=blocked,
            category="blocklist_longtail" if blocked else None,
            cache_hit=True,
        )

    @app.post("/api/v1/session/reset")
    async def session_reset(request: Request) -> Response:
        body = await request.body()
        video_id: str | None = None
        try:
            parsed = json.loads(body) if body else None
        except (ValueError, TypeError):
            parsed = None
        if isinstance(parsed, dict) and isinstance(parsed.get("video_id"), str):
            video_id = parsed["video_id"]
            reason = parsed.get("reason")
            if reason == "tab_closed":
                task = prefetch_tasks.pop(video_id, None)
                if task is not None and not task.done():
                    task.cancel()
                for seg_key in [k for k in segment_tasks if k[0] == video_id]:
                    seg_task = segment_tasks.pop(seg_key, None)
                    if seg_task is not None and not seg_task.done():
                        seg_task.cancel()
                rolling_segments.remove_video(video_id)
            _kill_bg_procs(video_id)
            scene_tracker.clear(video_id)
            # Instant local return for seeks/tab closes (backend inline-resets on is_seek=True).
            # Keep _StreamCache across seeks so scrubbing does not re-run yt-dlp.
            if reason in ("seek", "tab_closed") or video_id not in active_av_videos:
                return JSONResponse(status_code=200, content={"status": "reset_ok"})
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
            if resp.status_code in (502, 503):
                _mark_modal_cold()
            return _relay_httpx_response(resp)
        except httpx.HTTPError:
            _mark_modal_cold()
            return _error_response(502, "UPSTREAM_UNREACHABLE", "Backend is unreachable")

    @app.post("/api/v1/video/prepare", response_model=VideoPrepareResponse)
    async def video_prepare(req: VideoPrepareRequest) -> Response:
        cached_unavail = neg_unavailable_cache.get(req.video_id)
        if cached_unavail is not None:
            return _error_response(422, "VIDEO_UNAVAILABLE", cached_unavail)

        try:
            stream = await _resolve_stream(req.video_id, session_id=str(req.session_id))
        except InvalidVideoError as exc:
            lowered = exc.detail.lower()
            if any(marker in lowered for marker in _UNAVAILABLE_MARKERS):
                neg_unavailable_cache.put(req.video_id, exc.detail)
                return _error_response(422, "VIDEO_UNAVAILABLE", exc.detail)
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
                    422, "UNSUPPORTED_LIVESTREAM", "Livestream content is not supported"
                )
            return _error_response(400, "INVALID_VIDEO", str(exc))
        except Exception as exc:  # noqa: BLE001
            lowered = str(exc).lower()
            if any(marker in lowered for marker in _LIVE_MARKERS):
                return _error_response(
                    422, "UNSUPPORTED_LIVESTREAM", "Livestream content is not supported"
                )
            if any(marker in lowered for marker in _AGE_RESTRICTED_MARKERS):
                resp_model = VideoPrepareResponse(
                    status="blocked",
                    verdict=VerdictType.HARD_BLOCK,
                    reason="platform_age_restricted",
                    estimated_ready_ms=0,
                )
                return JSONResponse(content=resp_model.model_dump())
            if any(marker in lowered for marker in _UNAVAILABLE_MARKERS):
                detail = "Video stream is unavailable"
                neg_unavailable_cache.put(req.video_id, detail)
                return _error_response(422, "VIDEO_UNAVAILABLE", detail)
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

        if (
            stream.duration_sec is not None
            and stream.duration_sec >= _FULL_BUF_SKIP_MIN_DURATION_SEC
        ) or req.video_id in skipped_buffer_videos:
            _schedule_segment_prefetch(req.video_id, 0, stream)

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

        if req.is_seek:
            _kill_bg_procs(req.video_id)

        av_win_idx = int(req.timestamp_sec // _AV_BUCKET_SEC)
        cache_key = ("av", req.video_id, av_win_idx)
        if not req.is_ad:
            cached_json = result_cache.get(cache_key)
            if cached_json is not None:
                hit_resp = _build_cached_result_response(cached_json, t0, is_av=True)
                if hit_resp is not None:
                    return hit_resp

        incoming_demo_code = request.headers.get("X-Demo-Code")
        is_high_priority_av = req.priority == PriorityType.SAFE_START or req.is_seek
        av_sem = seek_av_sem if is_high_priority_av else bg_av_sem
        av_proc_registry = (
            None if is_high_priority_av else active_bg_procs.setdefault(req.video_id, set())
        )

        async def _run_av_once() -> tuple[int, bytes, str, str | None]:
            if not req.is_ad:
                cached_inner = result_cache.get(cache_key)
                if cached_inner is not None:
                    hit_inner = _build_cached_result_response(cached_inner, t0, is_av=True)
                    if hit_inner is not None:
                        return (
                            hit_inner.status_code,
                            bytes(hit_inner.body),
                            hit_inner.media_type or "application/json",
                            None,
                        )

            chunk_bytes = b""
            resolved_stream: _CachedStream | None = None
            current_thumbs: tuple[bytes, bytes] | None = None
            local_pair = local_buffer.get_pair(req.video_id) if req.source == "youtube" else None
            local_path = local_pair[0] if local_pair is not None else None
            local_audio = local_pair[1] if local_pair is not None else None
            local_start = req.timestamp_sec
            if local_pair is None and req.source == "youtube":
                seg_stream_lookup = cache.get(req.video_id)
                seg_step, _seg_dur, _seg_offset, _seg_max = _segment_params(
                    seg_stream_lookup.duration_sec if seg_stream_lookup is not None else None
                )
                seg_idx = int(req.timestamp_sec // seg_step)
                seg_path = rolling_segments.get(req.video_id, seg_idx)
                if seg_path is not None:
                    local_path = seg_path
                    local_audio = None
                    local_start = max(0.0, req.timestamp_sec - seg_idx * seg_step)
            if local_path is not None:
                is_static_eligible = (
                    not req.is_ad
                    and not req.is_seek
                    and req.priority != PriorityType.SAFE_START
                    and av_win_idx > 0
                )
                prev_state = scene_tracker.get(req.video_id) if is_static_eligible else None
                if (
                    prev_state is not None
                    and (prev_state.last_real_window_idx + prev_state.consecutive_skips)
                    == (av_win_idx - 1)
                    and prev_state.last_action == ActionType.ALLOW.value
                    and prev_state.last_max_prob < _SCENE_MAX_SAFE_PROB
                    and prev_state.consecutive_skips < _SCENE_MAX_CONSECUTIVE_SKIPS
                ):
                    try:
                        async with av_sem:
                            current_thumbs = await _extract_local_thumb_pair(
                                local_path,
                                local_start,
                                req.window_sec,
                                timeout_sec=min(5.0, ffmpeg_timeout_sec),
                            )
                            if current_thumbs is not None:
                                diff_start = _mean_abs_diff(
                                    current_thumbs[0], prev_state.last_thumbs[0]
                                )
                                diff_end = _mean_abs_diff(
                                    current_thumbs[1], prev_state.last_thumbs[1]
                                )
                                if (
                                    diff_start < _SCENE_VISUAL_DIFF_THRESHOLD
                                    and diff_end < _SCENE_VISUAL_DIFF_THRESHOLD
                                ):
                                    audio_peak = await _extract_local_audio_peak(
                                        local_audio or local_path,
                                        local_start,
                                        req.window_sec,
                                        timeout_sec=min(5.0, ffmpeg_timeout_sec),
                                    )
                                    if audio_peak < _SCENE_AUDIO_PEAK_THRESHOLD:
                                        prev_state.consecutive_skips += 1
                                        skip_payload = dict(prev_state.last_payload)
                                        skip_payload["window_idx"] = av_win_idx
                                        skip_payload["window_start_sec"] = round(
                                            av_win_idx * _AV_BUCKET_SEC, 3
                                        )
                                        skip_payload["window_end_sec"] = round(
                                            (av_win_idx + 1) * _AV_BUCKET_SEC, 3
                                        )
                                        skip_payload["cache_hit"] = True
                                        skip_payload["source_mode"] = "static_scene_skip"
                                        skip_payload["latency_ms"] = round(
                                            (time.perf_counter() - t0) * 1000.0, 3
                                        )
                                        skip_bytes = json.dumps(
                                            skip_payload,
                                            separators=(",", ":"),
                                            ensure_ascii=False,
                                        ).encode("utf-8")
                                        result_cache.put(cache_key, skip_bytes)
                                        return 200, skip_bytes, "application/json", None
                    except Exception as exc:  # noqa: BLE001
                        logger.debug(
                            "Static-scene check failed for video_id=%s (%s); falling back",
                            req.video_id,
                            type(exc).__name__,
                        )
                        current_thumbs = None

                with tempfile.TemporaryDirectory(prefix="childsafe_av_") as tmpdir:
                    out_path = Path(tmpdir) / "chunk.mp4"
                    cmd = build_av_chunk_ffmpeg_cmd(
                        str(local_path),
                        local_start,
                        out_path,
                        duration_sec=req.window_sec,
                        audio_url=str(local_audio) if local_audio is not None else None,
                        is_local=True,
                        stream_copy=False,
                    )
                    try:
                        async with av_sem:
                            chunk_bytes = await _call_run_ffmpeg_to_bytes(
                                cmd,
                                out_path,
                                max_bytes=_MAX_AV_CHUNK_BYTES,
                                timeout_sec=ffmpeg_timeout_sec,
                                proc_registry=av_proc_registry,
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
                need_url_refresh = False
                for attempt in range(2):
                    try:
                        stream = await _resolve_stream(
                            req.video_id,
                            session_id=str(req.session_id),
                            force_refresh=(attempt > 0 and need_url_refresh),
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
                            async with av_sem:
                                chunk_bytes = await _call_run_ffmpeg_to_bytes(
                                    cmd,
                                    out_path,
                                    max_bytes=_MAX_AV_CHUNK_BYTES,
                                    timeout_sec=ffmpeg_timeout_sec,
                                    proc_registry=av_proc_registry,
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
                            if attempt == 0 and _is_url_expired_error(str(exc)):
                                logger.info(
                                    "AV ffmpeg hit expired stream URL for video_id=%s; refreshing once",
                                    req.video_id,
                                )
                                need_url_refresh = True
                                cache.clear(video_id=req.video_id)
                                continue
                            if attempt == 0 and _is_transient_stream_error(str(exc)):
                                logger.info(
                                    "AV ffmpeg hit transient stream error for video_id=%s; retrying same URL once",
                                    req.video_id,
                                )
                                need_url_refresh = False
                                continue
                            logger.warning(
                                "AV ffmpeg failed for video_id=%s: %s", req.video_id, exc
                            )
                            return _error_payload(502, "FFMPEG_ERROR", "Failed to extract AV chunk")

            meta = req.model_dump(mode="json")
            _mark_av_video_active(req.video_id)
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
                if resp.status_code == 200:
                    _mark_modal_warm()
                elif resp.status_code in (502, 503):
                    _mark_modal_cold()
                if not req.is_ad and resp.status_code == 200:
                    content_type = resp.headers.get("content-type", "")
                    if "json" in content_type.lower():
                        result_cache.put(cache_key, resp.content)
                        if local_path is not None:
                            try:
                                parsed_av = json.loads(resp.content)
                            except (ValueError, TypeError):
                                parsed_av = None
                            if isinstance(parsed_av, dict):
                                action_val = str(parsed_av.get("action", ""))
                                max_prob = _max_av_prob(parsed_av)
                                if (
                                    action_val == ActionType.ALLOW.value
                                    and max_prob < _SCENE_MAX_SAFE_PROB
                                ):
                                    thumbs_to_store = current_thumbs
                                    if thumbs_to_store is None:
                                        try:
                                            async with av_sem:
                                                thumbs_to_store = await _extract_local_thumb_pair(
                                                    local_path,
                                                    local_start,
                                                    req.window_sec,
                                                    timeout_sec=min(5.0, ffmpeg_timeout_sec),
                                                )
                                        except Exception:  # noqa: BLE001
                                            thumbs_to_store = None
                                    if thumbs_to_store is not None:
                                        scene_tracker.put(
                                            req.video_id,
                                            _SceneWindowState(
                                                last_real_window_idx=av_win_idx,
                                                last_action=action_val,
                                                last_max_prob=max_prob,
                                                last_thumbs=thumbs_to_store,
                                                last_payload=parsed_av,
                                                consecutive_skips=0,
                                            ),
                                        )
                                    else:
                                        scene_tracker.clear(req.video_id)
                                else:
                                    scene_tracker.clear(req.video_id)
                if resp.status_code == 200 and req.source == "youtube":
                    if resolved_stream is not None and resolved_stream.video_url is not None:
                        _schedule_prefetch(req.video_id, resolved_stream)
                    seg_stream = resolved_stream or cache.get(req.video_id)
                    if (
                        seg_stream is not None
                        and seg_stream.video_url is not None
                        and local_buffer.get_pair(req.video_id) is None
                    ):
                        seg_step, _seg_dur, seg_offset, _seg_max = _segment_params(
                            seg_stream.duration_sec
                        )
                        cur_seg_idx = int(req.timestamp_sec // seg_step)
                        seg_start = cur_seg_idx * seg_step
                        if rolling_segments.get(req.video_id, cur_seg_idx) is None:
                            _schedule_segment_prefetch(req.video_id, cur_seg_idx, seg_stream)
                        if req.timestamp_sec - seg_start >= seg_offset:
                            _schedule_segment_prefetch(req.video_id, cur_seg_idx + 1, seg_stream)
                return _httpx_response_payload(resp)
            except httpx.HTTPError:
                _mark_modal_cold()
                return _error_payload(502, "UPSTREAM_UNREACHABLE", "Backend is unreachable")

        status_code, content, media_type, retry_after = (
            await _run_av_once()
            if req.is_ad
            else await single_flight.run(f"av:{req.video_id}:{av_win_idx}", _run_av_once)
        )
        headers = {"Retry-After": retry_after} if retry_after is not None else None
        return Response(
            content=content,
            status_code=status_code,
            media_type=media_type,
            headers=headers,
        )

    @app.post("/api/v1/infer/transcript")
    async def infer_transcript(req: TranscriptInferRequest, request: Request) -> Response:
        t0 = time.perf_counter()
        if req.source == "youtube":
            try:
                build_youtube_watch_url(req.video_id)
            except InvalidVideoError as exc:
                return _error_response(400, exc.error_code, exc.detail)

        tr_chunk_idx = int(req.chunk_start_sec // _TR_BUCKET_SEC)
        tr_dur_bucket = round(req.chunk_end_sec - req.chunk_start_sec)
        cache_key = ("tr", req.video_id, tr_chunk_idx, tr_dur_bucket)
        if not req.is_ad:
            cached_json = result_cache.get(cache_key)
            if cached_json is not None:
                hit_resp = _build_cached_result_response(cached_json, t0, is_av=False)
                if hit_resp is not None:
                    return hit_resp

        incoming_demo_code = request.headers.get("X-Demo-Code")
        tr_proc_registry = active_bg_procs.setdefault(req.video_id, set())

        async def _run_tr_once() -> tuple[int, bytes, str, str | None]:
            if not req.is_ad:
                cached_inner = result_cache.get(cache_key)
                if cached_inner is not None:
                    hit_inner = _build_cached_result_response(cached_inner, t0, is_av=False)
                    if hit_inner is not None:
                        return (
                            hit_inner.status_code,
                            bytes(hit_inner.body),
                            hit_inner.media_type or "application/json",
                            None,
                        )

            chunk_bytes = b""
            caption_task: asyncio.Task[tuple[tuple[float, float], ...]] | None = None
            pre_cached_entry = cache.get(req.video_id)
            if (
                req.source == "youtube"
                and pre_cached_entry is not None
                and pre_cached_entry.caption_json3_url
            ):
                caption_task = asyncio.create_task(
                    caption_store.get_spans(
                        req.video_id,
                        pre_cached_entry.caption_json3_url,
                        pre_cached_entry.user_agent,
                    )
                )

            local_pair = local_buffer.get_pair(req.video_id) if req.source == "youtube" else None
            local_path = (local_pair[1] or local_pair[0]) if local_pair is not None else None
            local_start = req.chunk_start_sec
            local_end = req.chunk_end_sec
            if local_pair is None and req.source == "youtube":
                seg_stream_lookup = cache.get(req.video_id)
                seg_step, seg_dur, _seg_offset, _seg_max = _segment_params(
                    seg_stream_lookup.duration_sec if seg_stream_lookup is not None else None
                )
                seg_idx = int(req.chunk_start_sec // seg_step)
                seg_start = seg_idx * seg_step
                seg_end = seg_start + seg_dur
                seg_path = rolling_segments.get(req.video_id, seg_idx)
                if seg_path is not None and req.chunk_end_sec <= seg_end:
                    local_path = seg_path
                    local_start = max(0.0, req.chunk_start_sec - seg_start)
                    local_end = max(local_start + 0.1, req.chunk_end_sec - seg_start)
            if local_path is not None:
                with tempfile.TemporaryDirectory(prefix="childsafe_tr_") as tmpdir:
                    out_path = Path(tmpdir) / "chunk.wav"
                    cmd = build_tr_chunk_ffmpeg_cmd(
                        str(local_path),
                        local_start,
                        local_end,
                        out_path,
                        is_local=True,
                    )
                    try:
                        async with tr_sem:
                            chunk_bytes = await _call_run_ffmpeg_to_bytes(
                                cmd,
                                out_path,
                                max_bytes=_MAX_TR_CHUNK_BYTES,
                                timeout_sec=ffmpeg_timeout_sec,
                                proc_registry=tr_proc_registry,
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
                need_url_refresh = False
                for attempt in range(2):
                    try:
                        stream = await _resolve_stream(
                            req.video_id,
                            session_id=str(req.session_id),
                            force_refresh=(attempt > 0 and need_url_refresh),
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
                            async with tr_sem:
                                chunk_bytes = await _call_run_ffmpeg_to_bytes(
                                    cmd,
                                    out_path,
                                    max_bytes=_MAX_TR_CHUNK_BYTES,
                                    timeout_sec=ffmpeg_timeout_sec,
                                    proc_registry=tr_proc_registry,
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
                            if attempt == 0 and _is_url_expired_error(str(exc)):
                                logger.info(
                                    "Transcript ffmpeg hit expired stream URL for video_id=%s; refreshing once",
                                    req.video_id,
                                )
                                need_url_refresh = True
                                cache.clear(video_id=req.video_id)
                                continue
                            if attempt == 0 and _is_transient_stream_error(str(exc)):
                                logger.info(
                                    "Transcript ffmpeg hit transient stream error for video_id=%s; retrying same URL once",
                                    req.video_id,
                                )
                                need_url_refresh = False
                                continue
                            logger.warning(
                                "Transcript ffmpeg failed for video_id=%s: %s", req.video_id, exc
                            )
                            return _error_payload(
                                502, "FFMPEG_ERROR", "Failed to extract audio chunk"
                            )

            if is_silent_wav_bytes(chunk_bytes):
                silent_payload = {
                    "source": req.source,
                    "video_id": req.video_id,
                    "chunk_start_sec": req.chunk_start_sec,
                    "chunk_end_sec": req.chunk_end_sec,
                    "language": req.audio_lang or "unknown",
                    "action": ActionType.ALLOW.value,
                    "toxic_prob": 0.0,
                    "beep_spans": [],
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                }
                silent_bytes = json.dumps(
                    silent_payload, separators=(",", ":"), ensure_ascii=False
                ).encode("utf-8")
                return 200, silent_bytes, "application/json", None

            upload_bytes = chunk_bytes
            upload_content_type = "application/octet-stream"
            with tempfile.TemporaryDirectory(prefix="childsafe_tr_m4a_") as m4a_tmpdir:
                compressed = await compress_wav_to_m4a_bytes(
                    chunk_bytes,
                    Path(m4a_tmpdir),
                    timeout_sec=min(10.0, ffmpeg_timeout_sec),
                )
            if compressed is not None:
                upload_bytes = compressed
                upload_content_type = "audio/mp4"

            meta = req.model_dump(mode="json")
            cached_entry = cache.get(req.video_id)
            if (
                caption_task is None
                and req.source == "youtube"
                and cached_entry is not None
                and cached_entry.caption_json3_url
            ):
                caption_task = asyncio.create_task(
                    caption_store.get_spans(
                        req.video_id,
                        cached_entry.caption_json3_url,
                        cached_entry.user_agent,
                    )
                )
            lang_source: str | None = None
            if (
                cached_entry is not None
                and cached_entry.detected_video_lang
                and cached_entry.detected_lang_source in {"metadata", "title"}
            ):
                meta["audio_lang"] = cached_entry.detected_video_lang
                lang_source = cached_entry.detected_lang_source
            try:
                resp = await _get_client().post(
                    "/api/v1/infer/transcript-chunk",
                    content=upload_bytes,
                    headers=_upstream_headers(
                        demo_code=demo_code,
                        incoming_demo_code=incoming_demo_code,
                        meta_payload=meta,
                        content_type=upload_content_type,
                        lang_source=lang_source,
                    ),
                )
                status_code, final_content, media_type, retry_after = _httpx_response_payload(resp)
                if resp.status_code == 200:
                    _mark_modal_warm()
                elif resp.status_code in (502, 503):
                    _mark_modal_cold()
                if resp.status_code == 200 and "json" in media_type.lower():
                    caption_timed_out = False
                    if caption_task is not None:
                        try:
                            caption_spans = await asyncio.wait_for(
                                asyncio.shield(caption_task),
                                timeout=_CAPTION_FETCH_TIMEOUT_SEC,
                            )
                        except TimeoutError:
                            caption_timed_out = True
                            caption_spans = ()
                        except Exception:  # noqa: BLE001
                            caption_spans = ()
                        if caption_spans:
                            final_content = _merge_caption_spans_into_payload(
                                final_content,
                                caption_spans,
                                req.chunk_start_sec,
                                req.chunk_end_sec,
                            )
                    if not req.is_ad and not caption_timed_out:
                        result_cache.put(cache_key, final_content)
                return status_code, final_content, media_type, retry_after
            except httpx.HTTPError:
                _mark_modal_cold()
                return _error_payload(502, "UPSTREAM_UNREACHABLE", "Backend is unreachable")

        status_code, content, media_type, retry_after = (
            await _run_tr_once()
            if req.is_ad
            else await single_flight.run(f"tr:{req.video_id}:{tr_chunk_idx}", _run_tr_once)
        )
        headers = {"Retry-After": retry_after} if retry_after is not None else None
        return Response(
            content=content,
            status_code=status_code,
            media_type=media_type,
            headers=headers,
        )

    @app.post("/api/v1/infer/av-chunk")
    async def infer_av_chunk_passthrough(request: Request) -> Response:
        content_type_raw = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
        if content_type_raw != "application/octet-stream":
            return _error_response(
                415,
                "UNSUPPORTED_MEDIA_TYPE",
                "Expected Content-Type: application/octet-stream",
            )

        raw_cl = request.headers.get("content-length")
        if raw_cl is not None:
            try:
                parsed_cl = int(raw_cl.strip())
            except ValueError:
                return _error_response(400, "INVALID_REQUEST", "Invalid Content-Length header")
            if parsed_cl < 0:
                return _error_response(400, "INVALID_REQUEST", "Invalid Content-Length header")
            if parsed_cl > _MAX_AV_CHUNK_BYTES:
                return _error_response(
                    413,
                    "PAYLOAD_TOO_LARGE",
                    "AV chunk payload exceeds maximum allowed size",
                )

        raw_meta = request.headers.get(_VISUAL_META_HEADER)
        if not raw_meta or len(raw_meta) > _VISUAL_META_MAX_CHARS:
            return _error_response(
                422, "VALIDATION_ERROR", "Missing or invalid X-ChildSafe-Meta header"
            )
        token = raw_meta.strip()
        if not token or not _BASE64URL_RE.fullmatch(token):
            return _error_response(422, "VALIDATION_ERROR", "Malformed X-ChildSafe-Meta encoding")
        padded = token + "=" * (-len(token) % 4)
        try:
            meta_obj = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return _error_response(422, "VALIDATION_ERROR", "Malformed X-ChildSafe-Meta JSON")
        if not isinstance(meta_obj, dict):
            return _error_response(422, "VALIDATION_ERROR", "X-ChildSafe-Meta must be a JSON object")
        try:
            meta = AVInferRequest.model_validate(meta_obj)
        except Exception:  # noqa: BLE001
            return _error_response(422, "VALIDATION_ERROR", "Invalid X-ChildSafe-Meta fields")

        body_buf = bytearray()
        async for chunk in request.stream():
            if not chunk:
                continue
            body_buf.extend(chunk)
            if len(body_buf) > _MAX_AV_CHUNK_BYTES:
                return _error_response(
                    413,
                    "PAYLOAD_TOO_LARGE",
                    "AV chunk payload exceeds maximum allowed size",
                )

        payload_bytes = bytes(body_buf)
        if not _has_valid_av_magic(payload_bytes):
            return _error_response(
                400,
                "INVALID_AV_PAYLOAD",
                "Invalid AV chunk container magic",
            )

        forward_headers = _upstream_headers(
            demo_code=demo_code,
            incoming_demo_code=request.headers.get("X-Demo-Code"),
            meta_payload=meta.model_dump(mode="json"),
            content_type="application/octet-stream",
        )

        try:
            async with av_chunk_sem:
                resp = await _get_client().post(
                    "/api/v1/infer/av-chunk",
                    content=payload_bytes,
                    headers=forward_headers,
                    timeout=20.0,
                )
        except httpx.HTTPError:
            _mark_modal_cold()
            return _error_response(502, "UPSTREAM_UNREACHABLE", "Backend is unreachable")

        if resp.status_code == 200:
            _mark_modal_warm()
        elif resp.status_code in (502, 503):
            _mark_modal_cold()
        return _relay_httpx_response(resp)

    @app.post("/api/v1/infer/visual-frame")
    async def infer_visual_frame(request: Request) -> Response:
        content_type_raw = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
        if content_type_raw != "application/octet-stream":
            return _error_response(
                415,
                "UNSUPPORTED_MEDIA_TYPE",
                "Expected Content-Type: application/octet-stream",
            )

        raw_cl = request.headers.get("content-length")
        if raw_cl is not None:
            try:
                parsed_cl = int(raw_cl.strip())
            except ValueError:
                return _error_response(400, "INVALID_REQUEST", "Invalid Content-Length header")
            if parsed_cl < 0:
                return _error_response(400, "INVALID_REQUEST", "Invalid Content-Length header")
            if parsed_cl > MAX_VISUAL_PAYLOAD_BYTES:
                return _error_response(
                    413,
                    "PAYLOAD_TOO_LARGE",
                    "Visual payload exceeds maximum allowed size",
                )

        raw_meta = request.headers.get(_VISUAL_META_HEADER)
        if not raw_meta or len(raw_meta) > _VISUAL_META_MAX_CHARS:
            return _error_response(422, "VALIDATION_ERROR", "Missing or invalid X-ChildSafe-Meta header")
        token = raw_meta.strip()
        if not token or not _BASE64URL_RE.fullmatch(token):
            return _error_response(422, "VALIDATION_ERROR", "Malformed X-ChildSafe-Meta encoding")
        padded = token + "=" * (-len(token) % 4)
        try:
            meta_obj = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return _error_response(422, "VALIDATION_ERROR", "Malformed X-ChildSafe-Meta JSON")
        if not isinstance(meta_obj, dict):
            return _error_response(422, "VALIDATION_ERROR", "X-ChildSafe-Meta must be a JSON object")
        try:
            meta = VisualFrameMeta.model_validate(meta_obj)
        except Exception:  # noqa: BLE001
            return _error_response(422, "VALIDATION_ERROR", "Invalid X-ChildSafe-Meta fields")

        body_buf = bytearray()
        async for chunk in request.stream():
            if not chunk:
                continue
            body_buf.extend(chunk)
            if len(body_buf) > MAX_VISUAL_PAYLOAD_BYTES:
                return _error_response(
                    413,
                    "PAYLOAD_TOO_LARGE",
                    "Visual payload exceeds maximum allowed size",
                )

        payload_bytes = bytes(body_buf)
        max_tiles = MAX_VIDEO_BURST_TILES if meta.mode == "video_burst" else MAX_VISUAL_TILES
        if not _validate_visual_binary_batch_basic(payload_bytes, max_tiles=max_tiles):
            return _error_response(
                400,
                "INVALID_VISUAL_PAYLOAD",
                "Invalid visual batch framing or JPEG magic",
            )

        # Warm-Only policy: only gate speculative low-score static_tiles when Modal is cold.
        # Active video scans (video_burst, wake_if_audible=True, or score >= 2) always forward.
        if (
            meta.mode == "static_tiles"
            and meta.score < 2
            and not meta.wake_if_audible
            and not _is_modal_warm()
        ):
            return JSONResponse(
                status_code=200,
                content={
                    "action": "SKIPPED_COLD",
                    "mode": meta.mode,
                    "nsfw_prob": 0.0,
                    "max_tile_nsfw": 0.0,
                    "tile_nsfw_probs": [],
                    "latency_ms": 0.0,
                },
            )

        # Allowlist only Content-Type, canonical X-ChildSafe-Meta, and optional X-Demo-Code (P1-W4).
        forward_headers = _upstream_headers(
            demo_code=demo_code,
            incoming_demo_code=request.headers.get("X-Demo-Code"),
            meta_payload=meta.model_dump(mode="json"),
            content_type="application/octet-stream",
        )

        try:
            async with visual_sem:
                resp = await _get_client().post(
                    "/api/v1/infer/visual-frame",
                    content=payload_bytes,
                    headers=forward_headers,
                )
        except httpx.HTTPError:
            _mark_modal_cold()
            return _error_response(502, "UPSTREAM_UNREACHABLE", "Backend is unreachable")

        if resp.status_code == 200:
            _mark_modal_warm()
        elif resp.status_code in (502, 503):
            _mark_modal_cold()
        return _relay_httpx_response(resp)

    @app.post("/api/v1/infer/text-batch")
    async def infer_text_batch(request: Request) -> Response:
        content_type_raw = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
        if content_type_raw != "application/json":
            return _error_response(
                415,
                "UNSUPPORTED_MEDIA_TYPE",
                "Expected Content-Type: application/json",
            )

        raw_cl = request.headers.get("content-length")
        if raw_cl is not None:
            try:
                parsed_cl = int(raw_cl.strip())
            except ValueError:
                return _error_response(400, "INVALID_REQUEST", "Invalid Content-Length header")
            if parsed_cl < 0:
                return _error_response(400, "INVALID_REQUEST", "Invalid Content-Length header")
            if parsed_cl > MAX_TEXT_BATCH_PAYLOAD_BYTES:
                return _error_response(
                    413,
                    "PAYLOAD_TOO_LARGE",
                    "Text batch payload exceeds maximum allowed size",
                )

        body_buf = bytearray()
        async for chunk in request.stream():
            if not chunk:
                continue
            body_buf.extend(chunk)
            if len(body_buf) > MAX_TEXT_BATCH_PAYLOAD_BYTES:
                return _error_response(
                    413,
                    "PAYLOAD_TOO_LARGE",
                    "Text batch payload exceeds maximum allowed size",
                )

        try:
            payload_obj = json.loads(body_buf.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return _error_response(422, "VALIDATION_ERROR", "Malformed JSON payload")

        try:
            req = TextBatchRequest.model_validate(payload_obj)
        except Exception:  # noqa: BLE001
            return _error_response(422, "VALIDATION_ERROR", "Invalid text batch request payload")

        # Strict Warm-Only policy: never wake cold Modal for forum text comments.
        if not _is_modal_warm():
            return JSONResponse(
                status_code=200,
                content={
                    "probs": [],
                    "langs": [],
                    "latency_ms": 0.0,
                    "skipped": True,
                    "reason": "cold_modal",
                },
            )

        forward_headers = _upstream_headers(
            demo_code=demo_code,
            incoming_demo_code=request.headers.get("X-Demo-Code"),
            content_type="application/json",
        )

        try:
            async with text_batch_sem:
                resp = await _get_client().post(
                    "/api/v1/infer/text-batch",
                    content=req.model_dump_json().encode("utf-8"),
                    headers=forward_headers,
                    timeout=5.0,
                )
        except httpx.HTTPError:
            _mark_modal_cold()
            return _error_response(502, "UPSTREAM_UNREACHABLE", "Backend is unreachable")

        if resp.status_code == 200:
            _mark_modal_warm()
        elif resp.status_code in (502, 503):
            _mark_modal_cold()
        return _relay_httpx_response(resp)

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


def load_env_file_safe(path: Path) -> dict[str, str]:
    """Parse an allowlisted KEY=VALUE env file safely without eval or shell execution."""
    if path.is_symlink():
        raise ValueError(f"Refusing to load env file via symlink: {path}")
    if not path.is_file():
        raise FileNotFoundError(f"Env file not found: {path}")
    if path.stat().st_size > _ENV_MAX_BYTES:
        raise ValueError(f"Env file exceeds maximum allowed size ({_ENV_MAX_BYTES} bytes)")

    raw_bytes = path.read_bytes()
    if len(raw_bytes) > _ENV_MAX_BYTES:
        raise ValueError(f"Env file exceeds maximum allowed size ({_ENV_MAX_BYTES} bytes)")
    if b"\x00" in raw_bytes:
        raise ValueError("Env file must not contain NUL bytes")

    text = raw_bytes.decode("utf-8-sig")
    if "\0" in text:
        raise ValueError("Env file must not contain NUL bytes")

    loaded: dict[str, str] = {}
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            continue
        key_raw, val_raw = stripped.split("=", 1)
        key = key_raw.strip()
        value = val_raw.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key not in _ENV_ALLOWLIST:
            logger.debug("Ignoring disallowed env key in env file: %s", key)
            continue
        if "\r" in value or "\n" in value or "\0" in value:
            raise ValueError(f"Invalid control character in env value for key {key}")
        loaded[key] = value
        if key not in os.environ:
            os.environ[key] = value
    return loaded


def _configure_logging(log_file: Path | None = None) -> logging.Handler | None:
    """Configure root and uvicorn loggers safely (handles pythonw.exe where stdio is None)."""
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    formatter = logging.Formatter(_LOG_FORMAT)

    selected_handler: logging.Handler | None = None
    if log_file is not None:
        target = log_file.expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        resolved_target = target.resolve()
        for existing in root.handlers:
            if (
                isinstance(existing, logging.handlers.RotatingFileHandler)
                and Path(existing.baseFilename).resolve() == resolved_target
            ):
                selected_handler = existing
                break
        if selected_handler is None:
            file_handler = logging.handlers.RotatingFileHandler(
                target,
                maxBytes=_LOG_MAX_BYTES,
                backupCount=_LOG_BACKUP_COUNT,
                encoding="utf-8",
            )
            file_handler.setFormatter(formatter)
            root.addHandler(file_handler)
            selected_handler = file_handler
    else:
        stream = sys.stderr if sys.stderr is not None else sys.stdout
        if not root.handlers:
            if stream is not None:
                stream_handler = logging.StreamHandler(stream)
                stream_handler.setFormatter(formatter)
                root.addHandler(stream_handler)
                selected_handler = stream_handler
            else:
                root.addHandler(logging.NullHandler())

    for uv_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(uv_name)
        uv_logger.handlers.clear()
        uv_logger.propagate = True
        uv_logger.setLevel(logging.INFO)

    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    return selected_handler


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ChildSafe AVT Local Helper Service")
    parser.add_argument(
        "--env-file",
        type=Path,
        default=None,
        help="Optional path to allowlisted KEY=VALUE env file loaded before config resolution",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        default=None,
        help="Optional path to rotating log file (safe for pythonw.exe with no console)",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Loopback host to bind (default: 127.0.0.1; non-loopback hosts are rejected)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Port to listen on (default: $CHILDSAFE_HELPER_PORT or 8000)",
    )
    parser.add_argument(
        "--modal-url",
        default=None,
        help="Modal GPU backend URL (default: $CHILDSAFE_MODAL_URL)",
    )
    parser.add_argument(
        "--demo-code",
        default=None,
        help="Optional X-Demo-Code forwarded to Modal (default: $CHILDSAFE_DEMO_ACCESS_CODE)",
    )
    parser.add_argument(
        "--extension-id",
        default=None,
        help="Allowed Chrome extension ID for CORS (default: $CHILDSAFE_ALLOWED_EXTENSION_ID)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    _configure_logging(args.log_file)
    _install_windows_no_window_for_ytdlp()

    if args.env_file is not None:
        try:
            load_env_file_safe(args.env_file)
        except (FileNotFoundError, ValueError, OSError) as exc:
            logger.error("Failed to load env file %s: %s", args.env_file, exc)
            raise SystemExit(2) from exc

    raw_port = (
        str(args.port)
        if args.port is not None
        else os.environ.get("CHILDSAFE_HELPER_PORT", str(DEFAULT_HELPER_PORT))
    )
    raw_modal_url = (
        args.modal_url
        if args.modal_url is not None
        else os.environ.get("CHILDSAFE_MODAL_URL", DEFAULT_MODAL_URL)
    )
    demo_code = (
        args.demo_code
        if args.demo_code is not None
        else os.environ.get("CHILDSAFE_DEMO_ACCESS_CODE", "")
    )
    extension_id = (
        args.extension_id
        if args.extension_id is not None
        else os.environ.get("CHILDSAFE_ALLOWED_EXTENSION_ID", DEFAULT_EXTENSION_ID)
    )

    try:
        port = int(raw_port)
        host = validate_loopback_host(args.host)
        modal_url = validate_modal_url(raw_modal_url)
    except ValueError as exc:
        logger.error("Configuration error: %s", exc)
        raise SystemExit(2) from exc

    if not (1024 <= port <= 65535):
        logger.error("Port must be between 1024 and 65535")
        raise SystemExit(2)

    _check_local_dependencies()
    app = create_helper_app(
        modal_url,
        demo_code=demo_code,
        allowed_extension_id=extension_id,
    )
    logger.info("Starting ChildSafe Local Helper on http://%s:%d -> %s", host, port, modal_url)
    uvicorn.run(app, host=host, port=port, log_level="info", log_config=None)


if __name__ == "__main__":
    main()
