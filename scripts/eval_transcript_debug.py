"""Per-stage Transcript Recall Diagnostic CLI for ChildSafe AVT.

Pinpoints exactly where profanity is lost across the 5-stage transcript pipeline:
  1. Audio extraction (highpass=80, lowpass=7600, 16 kHz mono WAV)
  2. Silero VAD (threshold=0.20, min_silence=400 ms, pad=500 ms, min_speech=120 ms)
  3. ASR (PhoWhisper-small for VI / faster-whisper-small for EN, pinned HF SHAs)
  4. Post-processing (_merge_subword_timestamps -> filter_hallucinated_segments
     -> split_words_into_sentences)
  5. Redaction (Strict Unambiguous Bypass + LexiconMatcher + live Modal ViSoBERT/RoBERTa)

Also cleanly separates Local Helper's UNIONed YouTube json3 spans from Modal ASR spans.

Usage:
    # Fast mode (~5-15s, no faster-whisper needed):
    uv run --with yt-dlp --with numpy python scripts/eval_transcript_debug.py \
        --video-id kfbiwQ2Hdg8 --check-times 1:00,1:26,1:41,1:48,1:58,2:33

    # Deep mode (~20-40s, runs pinned PhoWhisper-small locally on CPU):
    uv run --with yt-dlp --with numpy --with faster-whisper python scripts/eval_transcript_debug.py \
        --video-id kfbiwQ2Hdg8 --check-times 1:00,1:26,1:41,1:48,1:58,2:33 --local-asr
"""

from __future__ import annotations

import argparse
import contextlib
import gc
import json
import math
import os
import subprocess
import sys
import tempfile
import time
import uuid
import wave
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import numpy as np

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = _REPO_ROOT / "src"
_SCRIPTS_DIR = _REPO_ROOT / "scripts"
for _p in (_SRC_DIR, _SCRIPTS_DIR):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from childsafe_api.adapters.gipformer_asr import (  # noqa: E402
    DEFAULT_GIPFORMER_MODEL_ID,
    DEFAULT_GIPFORMER_REVISION,
    GipFormerAsrModel,
)
from childsafe_api.adapters.transcript_engine import (  # noqa: E402
    _STRICT_LEXICON_MATCHER,
    _VI_SOFT_PHONETIC_MATCHER,
    DEFAULT_MAX_WORDS_PER_SENTENCE,
    DEFAULT_NO_SPEECH_PROB_THRESHOLD,
    DEFAULT_SENTENCE_GAP_SEC,
    DEFAULT_VAD_MIN_SILENCE_MS,
    DEFAULT_VAD_MIN_SPEECH_MS,
    DEFAULT_VAD_SPEECH_PAD_MS,
    DEFAULT_VAD_THRESHOLD,
    DEFAULT_VI_SOFT_PHONETIC_THRESHOLD,
    DEFAULT_VI_TOXIC_BEEP_THRESHOLD,
    DEFAULT_VI_TOXIC_MUTE_THRESHOLD,
    DEFAULT_VI_WHISPER_MODEL_ID,
    DEFAULT_VI_WHISPER_REVISION,
    DEFAULT_VISOBERT_MODEL_ID,
    DEFAULT_VISOBERT_REVISION,
    DEFAULT_WHISPER_COMPRESSION_RATIO_THRESHOLD,
    DEFAULT_WHISPER_MAX_DECODE_SEC_CPU,
    DEFAULT_WHISPER_MAX_SEEK_PASSES,
    DEFAULT_WHISPER_MAX_SEGMENTS,
    DEFAULT_WHISPER_NO_REPEAT_NGRAM_SIZE,
    DEFAULT_WHISPER_REPETITION_PENALTY,
    LexiconMatcher,
    TranscriptSegment,
    WordTimestamp,
    _collect_bounded_segments,
    _compute_max_new_tokens,
    _merge_subword_timestamps,
    _should_use_vad_filter,
    _softmax_prob_toxic,
    build_beep_spans,
    filter_hallucinated_segments,
    split_words_into_sentences,
)
from childsafe_api.core.security import VIDEO_ID_RE, build_youtube_watch_url  # noqa: E402
from local_helper import (  # noqa: E402
    _CAPTION_MAX_BYTES,
    _YT_BRACKET_CENSOR_RE,
    _extract_format_user_agent,
    _extract_native_caption_json3_url,
    _extract_trusted_video_lang,
    _extract_ytdlp_info_sync,
    _hls_audio_sort_key,
    _is_allowed_caption_url,
    _parse_yt_json3_beep_spans,
)

_PINNED_EN_WHISPER_MODEL_ID = "Systran/faster-whisper-small"
_PINNED_EN_WHISPER_REVISION = "536b0662742c02347bc0e980a01041f333bce120"

# Allowlisted pinned CTranslate2 models for --model / --benchmark-models (supply-chain safe).
_BENCHMARK_MODEL_REGISTRY: dict[str, tuple[str, str]] = {
    "phowhisper-small": (DEFAULT_VI_WHISPER_MODEL_ID, DEFAULT_VI_WHISPER_REVISION),
    "phowhisper-medium": (
        "qbsmlabs/PhoWhisper-medium",
        "bcca5d7ad7ef68ab871e771111e4e79e56316e6d",
    ),
    "large-v3-turbo": (
        "dropbox-dash/faster-whisper-large-v3-turbo",
        "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf",
    ),
    "whisper-small": (_PINNED_EN_WHISPER_MODEL_ID, _PINNED_EN_WHISPER_REVISION),
    "bkai-gipformer-int8": (DEFAULT_GIPFORMER_MODEL_ID, DEFAULT_GIPFORMER_REVISION),
    "bkai-gipformer-fp32": (DEFAULT_GIPFORMER_MODEL_ID, DEFAULT_GIPFORMER_REVISION),
}

_ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_CHUNK_DURATION_SEC = 8.0
_CHUNK_STRIDE_SEC = 6.0
_CHUNK_OVERLAP_SEC = 2.0
_SPAN_MATCH_TOL_SEC = 0.05
_SAMPLE_RATE = 16000
_VAD_COMPARE_MIN_CUT_SEC = 0.5
_MAX_TOTAL_AUDIO_WINDOW_SEC = 600.0


@dataclass(frozen=True)
class ChunkSpec:
    """Single 8 s transcript chunk on the production 6 s stride grid."""

    index: int
    start_sec: float
    end_sec: float
    own_start_sec: float
    own_end_sec: float
    check_marks: tuple[float, ...] = ()


@dataclass
class LocalAsrAnalysis:
    """Detailed 5-stage local ASR breakdown for one 8 s chunk."""

    model_id: str
    raw_text: str
    kept_text: str
    dropped_segments: list[str]
    strict_hits: list[str]
    contextual_hits: list[str]
    vad_removed_sec: float
    vad_bypassed: bool = False
    vad_off_checked: bool = False
    vad_off_text: str = ""
    vad_off_strict_hits: list[str] | None = None
    vad_off_contextual_hits: list[str] | None = None
    visobert_max_prob: float | None = None
    soft_phonetic_hits: list[str] | None = None
    local_action: str | None = None
    local_beep_spans: list[tuple[float, float]] | None = None


@dataclass
class ChunkDiagnostic:
    """Combined fast + deep diagnostic result for one 8 s chunk."""

    chunk_index: int
    start_sec: float
    end_sec: float
    check_marks: list[float]
    json3_text: str
    json3_spans: list[tuple[float, float]]
    modal_reachable: bool
    modal_action: str | None
    modal_toxic_prob: float | None
    modal_language: str | None
    modal_latency_ms: float | None
    modal_only_spans: list[tuple[float, float]]
    modal_matched_json3_spans: list[tuple[float, float]]
    local_asr: LocalAsrAnalysis | None
    diagnosis: str


def _configure_windows_utf8() -> None:
    """Avoid cp1252 mojibake / UnicodeEncodeError on Windows PowerShell 5.1."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def validate_loopback_helper_url(raw_url: str) -> str:
    """Allow strictly http://<loopback>:<port> URLs (SSRF-safe)."""
    candidate = raw_url.strip()
    if not candidate:
        raise ValueError("--helper-url must not be empty")
    parsed = urlsplit(candidate)
    if parsed.scheme.lower() != "http":
        raise ValueError("--helper-url must use http:// on a loopback host")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("--helper-url must not contain credentials")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("--helper-url must not contain path, query, or fragment")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if host not in _ALLOWED_LOOPBACK_HOSTS:
        raise ValueError(
            f"--helper-url host must be loopback (127.0.0.1/localhost/::1), got {host!r}"
        )
    port = parsed.port
    if port is None or not (1 <= port <= 65535):
        raise ValueError("--helper-url must include a valid port (1-65535)")
    host_part = f"[{host}]" if ":" in host else host
    return f"http://{host_part}:{port}"


def validate_out_path(raw_out: str | None) -> Path | None:
    """Restrict optional --out JSON report strictly inside gitignored cache/."""
    if not raw_out:
        return None
    cache_root = (_REPO_ROOT / "cache").resolve()
    target = Path(raw_out)
    if not target.is_absolute():
        target = _REPO_ROOT / target
    resolved = target.resolve()
    if resolved == cache_root or not resolved.is_relative_to(cache_root):
        raise ValueError(
            f"--out must be a file inside {_REPO_ROOT / 'cache'} (gitignored), got {raw_out!r}"
        )
    if resolved.exists() and resolved.is_symlink():
        raise ValueError(f"--out refuses symlink path: {raw_out!r}")
    return resolved


def parse_timestamp(raw: str) -> float:
    """Parse 'mm:ss', 'hh:mm:ss', or raw seconds string into non-negative float seconds."""
    text = raw.strip()
    if not text:
        raise ValueError("Empty timestamp")
    parts = text.split(":")
    if len(parts) == 1:
        val = float(parts[0])
    elif len(parts) == 2:
        val = int(parts[0]) * 60.0 + float(parts[1])
    elif len(parts) == 3:
        val = int(parts[0]) * 3600.0 + int(parts[1]) * 60.0 + float(parts[2])
    else:
        raise ValueError(f"Unsupported timestamp format: {raw!r}")
    if not math.isfinite(val) or val < 0.0:
        raise ValueError(f"Timestamp must be finite and >= 0: {raw!r}")
    return val


def format_mmss(sec: float) -> str:
    """Format seconds as M:SS.s for compact terminal output."""
    total = max(0.0, float(sec))
    mins = int(total // 60)
    rem = total - mins * 60
    return f"{mins}:{rem:04.1f}"


def build_chunk_plan(
    *,
    start_sec: float,
    end_sec: float,
    check_times: list[float],
    duration_sec: float | None,
) -> list[ChunkSpec]:
    """Build ordered list of 8 s chunks on the production 6 s stride grid."""
    chunks_by_idx: dict[int, list[float]] = {}
    if check_times:
        for t in check_times:
            idx = max(0, int(t // _CHUNK_STRIDE_SEC))
            chunks_by_idx.setdefault(idx, []).append(t)
    else:
        s = max(0.0, start_sec)
        e = max(s + 0.1, end_sec)
        if duration_sec is not None and duration_sec > 0:
            e = min(e, duration_sec)
        first_idx = int(s // _CHUNK_STRIDE_SEC)
        last_idx = int(max(s, e - 0.01) // _CHUNK_STRIDE_SEC)
        for idx in range(first_idx, last_idx + 1):
            chunks_by_idx.setdefault(idx, [])

    specs: list[ChunkSpec] = []
    for idx in sorted(chunks_by_idx):
        c_start = idx * _CHUNK_STRIDE_SEC
        c_end = c_start + _CHUNK_DURATION_SEC
        if duration_sec is not None and duration_sec > 0:
            c_end = min(c_end, duration_sec)
        if c_end <= c_start:
            continue
        own_start = c_start
        own_end = min(c_end, c_start + _CHUNK_STRIDE_SEC)
        specs.append(
            ChunkSpec(
                index=idx,
                start_sec=round(c_start, 3),
                end_sec=round(c_end, 3),
                own_start_sec=round(own_start, 3),
                own_end_sec=round(own_end, 3),
                check_marks=tuple(sorted(chunks_by_idx[idx])),
            )
        )
    return specs


def _split_modal_vs_json3_spans(
    returned_spans: list[tuple[float, float]],
    chunk_json3_spans: list[tuple[float, float]],
    *,
    tol_sec: float = _SPAN_MATCH_TOL_SEC,
) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Separate Local Helper UNIONed response spans into (modal_only, matched_json3)."""
    modal_only: list[tuple[float, float]] = []
    matched_json3: list[tuple[float, float]] = []
    for rs, re_ in returned_spans:
        is_json3 = any(
            abs(rs - js) < tol_sec and abs(re_ - je) < tol_sec
            for js, je in chunk_json3_spans
        )
        if is_json3:
            matched_json3.append((rs, re_))
        else:
            modal_only.append((rs, re_))
    return modal_only, matched_json3


def _extract_json3_tokens(raw_bytes: bytes) -> list[tuple[float, str]]:
    """Extract (start_sec, token_text) from YouTube json3 for local terminal inspection."""
    if not raw_bytes or len(raw_bytes) > _CAPTION_MAX_BYTES:
        return []
    try:
        data = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    except (ValueError, TypeError):
        return []
    events = data.get("events") if isinstance(data, dict) else None
    if not isinstance(events, list):
        return []

    tokens: list[tuple[float, str]] = []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        base_ms = ev.get("tStartMs")
        if not isinstance(base_ms, (int, float)) or isinstance(base_ms, bool) or base_ms < 0:
            continue
        segs = ev.get("segs")
        if not isinstance(segs, list):
            continue
        for idx, seg in enumerate(segs):
            if not isinstance(seg, dict):
                continue
            text = seg.get("utf8")
            if not isinstance(text, str) or not text.strip():
                continue
            offset_ms = seg.get("tOffsetMs", 0) if idx == 0 else seg.get("tOffsetMs")
            if (
                not isinstance(offset_ms, (int, float))
                or isinstance(offset_ms, bool)
                or offset_ms < 0
            ):
                continue
            ts = (float(base_ms) + float(offset_ms)) / 1000.0
            cleaned = _YT_BRACKET_CENSOR_RE.sub(" [__] ", text).strip()
            if cleaned:
                tokens.append((ts, cleaned))
    tokens.sort(key=lambda item: item[0])
    return tokens


def _slice_json3_text(
    tokens: list[tuple[float, str]],
    start_sec: float,
    end_sec: float,
) -> str:
    """Join json3 tokens falling inside [start_sec, end_sec]."""
    words = [tok for ts, tok in tokens if start_sec <= ts <= end_sec]
    return " ".join(words).strip()


def _resolve_youtube_metadata(video_id: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Fetch yt-dlp metadata using local_helper's JS-runtime setup and pick best audio."""
    watch_url = build_youtube_watch_url(video_id)
    info = _extract_ytdlp_info_sync(watch_url, timeout_sec=20.0)

    formats = info.get("formats") or []
    audio_candidates = [
        f
        for f in formats
        if isinstance(f, dict)
        and f.get("url")
        and f.get("acodec") not in (None, "none")
        and f.get("vcodec") in (None, "none")
    ]
    selected_audio: dict[str, Any] | None = None
    if audio_candidates:
        non_visionos = [
            f for f in audio_candidates if "c=VISIONOS" not in str(f.get("url") or "")
        ]
        pool = non_visionos if non_visionos else audio_candidates
        pool.sort(key=_hls_audio_sort_key)
        selected_audio = pool[0]
    return info, selected_audio


def _fetch_json3_bytes(url: str | None, user_agent: str | None) -> bytes:
    """Download YouTube json3 captions safely (SSRF-validated, no redirects, 2 MB cap)."""
    if not url or not _is_allowed_caption_url(url):
        return b""
    headers = {"User-Agent": user_agent} if user_agent else {}
    try:
        with (
            httpx.Client(follow_redirects=False, timeout=8.0, trust_env=False) as client,
            client.stream("GET", url, headers=headers) as resp,
        ):
            if resp.status_code != 200:
                return b""
            buf = bytearray()
            for chunk in resp.iter_bytes(65536):
                if not chunk:
                    continue
                buf.extend(chunk)
                if len(buf) > _CAPTION_MAX_BYTES:
                    return b""
            return bytes(buf)
    except (httpx.HTTPError, OSError):
        return b""


def _call_local_helper_transcript(
    helper_url: str,
    *,
    video_id: str,
    chunk: ChunkSpec,
    session_id: str,
    audio_lang: str | None,
) -> dict[str, Any] | None:
    """Call POST /api/v1/infer/transcript on loopback Local Helper (fail-open on error)."""
    payload: dict[str, Any] = {
        "session_id": session_id,
        "source": "youtube",
        "video_id": video_id,
        "chunk_start_sec": chunk.start_sec,
        "chunk_end_sec": chunk.end_sec,
        "overlap_sec": _CHUNK_OVERLAP_SEC,
        "is_ad": False,
        "audio_lang": audio_lang,
    }
    try:
        with httpx.Client(follow_redirects=False, timeout=30.0, trust_env=False) as client:
            resp = client.post(f"{helper_url}/api/v1/infer/transcript", json=payload)
            if resp.status_code != 200:
                return {"_error": f"HTTP {resp.status_code}: {resp.text[:160]}"}
            data = resp.json()
            return data if isinstance(data, dict) else None
    except (httpx.HTTPError, OSError, ValueError) as exc:
        return {"_error": str(exc)}


def _download_audio_window_to_numpy(
    audio_url: str,
    *,
    video_id: str,
    window_start_sec: float,
    window_end_sec: float,
    user_agent: str | None,
) -> np.ndarray:
    """Download [window_start_sec, window_end_sec] once via ffmpeg (or yt-dlp fallback) into float32 PCM."""
    dur = max(0.5, window_end_sec - window_start_sec)
    if dur > _MAX_TOTAL_AUDIO_WINDOW_SEC:
        raise ValueError(
            f"Requested audio window {dur:.1f}s exceeds safety limit {_MAX_TOTAL_AUDIO_WINDOW_SEC:.0f}s. "
            "Narrow --start/--end or --check-times."
        )
    is_hls = ".m3u8" in audio_url.lower()
    proto = "https,tls,tcp,crypto,data" if is_hls else "https,tls,tcp"
    with tempfile.TemporaryDirectory(prefix="childsafe_eval_tr_") as tmpdir:
        tmp_root = Path(tmpdir)
        wav_path = tmp_root / "window.wav"
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-protocol_whitelist",
            proto,
            "-tls_verify",
            "1",
        ]
        if not is_hls:
            cmd.extend(["-reconnect", "0"])
        if user_agent:
            cmd.extend(["-user_agent", user_agent])
        cmd.extend(
            [
                "-ss",
                f"{window_start_sec:.3f}",
                "-i",
                audio_url,
                "-t",
                f"{dur:.3f}",
                "-vn",
                "-af",
                "highpass=f=80,lowpass=f=7600",
                "-ac",
                "1",
                "-ar",
                str(_SAMPLE_RATE),
                "-c:a",
                "pcm_s16le",
                "-f",
                "wav",
                str(wav_path),
            ]
        )
        proc = subprocess.run(  # noqa: S603
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=120,
            check=False,
        )
        if proc.returncode != 0 or not wav_path.is_file():
            # Fallback: let yt-dlp download the exact time section safely, then filter locally.
            import yt_dlp  # type: ignore[import-not-found]
            from yt_dlp.utils import download_range_func  # type: ignore[import-not-found]

            raw_tpl = str(tmp_root / "raw_section.%(ext)s")
            ydl_opts: dict[str, Any] = {
                "quiet": True,
                "no_warnings": True,
                "noplaylist": True,
                "format": "bestaudio/best",
                "outtmpl": raw_tpl,
                "download_ranges": download_range_func(None, [(window_start_sec, window_end_sec)]),
                "allowed_extractors": ["youtube"],
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([build_youtube_watch_url(video_id)])
            downloaded = [p for p in tmp_root.glob("raw_section.*") if p.is_file()]
            if not downloaded:
                err = proc.stderr.decode("utf-8", errors="replace").strip()
                raise RuntimeError(f"ffmpeg + yt-dlp fallback failed (rc={proc.returncode}): {err}")
            local_cmd = [
                "ffmpeg",
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-protocol_whitelist",
                "file",
                "-i",
                str(downloaded[0]),
                "-vn",
                "-af",
                "highpass=f=80,lowpass=f=7600",
                "-ac",
                "1",
                "-ar",
                str(_SAMPLE_RATE),
                "-c:a",
                "pcm_s16le",
                "-f",
                "wav",
                str(wav_path),
            ]
            proc2 = subprocess.run(  # noqa: S603
                local_cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=120,
                check=False,
            )
            if proc2.returncode != 0 or not wav_path.is_file():
                err2 = proc2.stderr.decode("utf-8", errors="replace").strip()
                raise RuntimeError(f"local ffmpeg filter failed (rc={proc2.returncode}): {err2}")

        with wave.open(str(wav_path), "rb") as wf:
            raw_pcm = wf.readframes(wf.getnframes())
    samples = np.frombuffer(raw_pcm, dtype=np.int16).astype(np.float32) / 32768.0
    return samples


def _get_rss_mb() -> float | None:
    """Best-effort current process RSS in MiB without mandatory extra dependencies."""
    with contextlib.suppress(Exception):
        import psutil  # type: ignore[import-not-found]

        return float(psutil.Process().memory_info().rss) / (1024.0 * 1024.0)

    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class _ProcessMemoryCounters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = _ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi.GetProcessMemoryInfo.argtypes = [
                wintypes.HANDLE,
                ctypes.c_void_p,
                wintypes.DWORD,
            ]
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
            handle = kernel32.GetCurrentProcess()
            if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return float(counters.WorkingSetSize) / (1024.0 * 1024.0)
        except Exception:
            return None

    if sys.platform.startswith("linux"):
        with contextlib.suppress(Exception):
            parts = Path("/proc/self/statm").read_text(encoding="ascii").split()
            if len(parts) >= 2:
                rss_pages = int(parts[1])
                page_size = int(os.sysconf("SC_PAGE_SIZE"))
                return (rss_pages * page_size) / (1024.0 * 1024.0)

    try:
        import resource

        rss_raw = float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        if sys.platform == "darwin":
            return rss_raw / (1024.0 * 1024.0)
        return rss_raw / 1024.0
    except Exception:
        return None


def _percentile(values: list[float], q: float) -> float | None:
    """Linear-interpolated percentile for q in [0, 100]."""
    if not values:
        return None
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    pos = (max(0.0, min(100.0, q)) / 100.0) * (len(s) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(s) - 1)
    frac = pos - lo
    return s[lo] * (1.0 - frac) + s[hi] * frac


def _match_delta_starts(
    ref_spans: list[tuple[float, float]],
    cand_spans: list[tuple[float, float]],
    *,
    max_diff_sec: float = 1.5,
) -> list[float]:
    """Return (cand_start - ref_start) using closest-pair-first 1-to-1 matching."""
    if not ref_spans or not cand_spans:
        return []
    pairs: list[tuple[float, int, int, float]] = []
    for r_idx, (rs, _re) in enumerate(ref_spans):
        for c_idx, (cs, _ce) in enumerate(cand_spans):
            delta = cs - rs
            abs_d = abs(delta)
            if abs_d <= max_diff_sec:
                pairs.append((abs_d, r_idx, c_idx, delta))
    pairs.sort(key=lambda item: (item[0], item[1], item[2]))

    used_ref: set[int] = set()
    used_cand: set[int] = set()
    deltas: list[float] = []
    for _abs_d, r_idx, c_idx, delta in pairs:
        if r_idx in used_ref or c_idx in used_cand:
            continue
        used_ref.add(r_idx)
        used_cand.add(c_idx)
        deltas.append(round(delta, 3))
    return deltas


def _load_local_whisper_model(
    lang: str | None,
    *,
    model_preset: str | None = None,
) -> tuple[Any, str]:
    """Load an allowlisted pinned ASR model (CTranslate2 Whisper or GipFormer-RS ONNX)."""
    if model_preset:
        key = model_preset.strip().lower()
        if key not in _BENCHMARK_MODEL_REGISTRY:
            raise ValueError(
                f"Unknown --model preset {model_preset!r}; allowed: {sorted(_BENCHMARK_MODEL_REGISTRY)}"
            )
        if key in ("bkai-gipformer-int8", "bkai-gipformer-fp32"):
            repo_id, revision = _BENCHMARK_MODEL_REGISTRY[key]
            variant = "int8" if key.endswith("-int8") else "fp32"
            gip_model = GipFormerAsrModel(
                variant=variant,
                model_id=repo_id,
                revision=revision,
                num_threads=4,
                beam_size=4,
            )
            gip_model.load()
            return gip_model, f"{repo_id}:{variant}@{revision[:8]}"
        repo_id, revision = _BENCHMARK_MODEL_REGISTRY[key]
    elif (lang or "").lower().startswith("vi"):
        repo_id = DEFAULT_VI_WHISPER_MODEL_ID
        revision = DEFAULT_VI_WHISPER_REVISION
    else:
        repo_id = _PINNED_EN_WHISPER_MODEL_ID
        revision = _PINNED_EN_WHISPER_REVISION

    from faster_whisper import WhisperModel  # type: ignore[import-not-found]
    from huggingface_hub import snapshot_download  # type: ignore[import-not-found]

    local_dir = snapshot_download(repo_id=repo_id, revision=revision)
    model = WhisperModel(local_dir, device="cpu", compute_type="int8", cpu_threads=4)
    return model, f"{repo_id}@{revision[:8]}"


def _load_local_visobert() -> tuple[Any, Any]:
    """Load pinned ViSoBERT toxicity classifier locally on CPU (supply-chain safe)."""
    from transformers import (  # type: ignore[import-not-found]
        AutoModelForSequenceClassification,
        AutoTokenizer,
    )

    tokenizer = AutoTokenizer.from_pretrained(
        DEFAULT_VISOBERT_MODEL_ID,
        revision=DEFAULT_VISOBERT_REVISION,
        trust_remote_code=False,
    )
    model = AutoModelForSequenceClassification.from_pretrained(
        DEFAULT_VISOBERT_MODEL_ID,
        revision=DEFAULT_VISOBERT_REVISION,
        trust_remote_code=False,
    )
    model.to("cpu")
    model.eval()
    return tokenizer, model


def _score_sentences_visobert(
    tokenizer: Any,
    model: Any,
    texts: list[str],
) -> list[float]:
    """Score sentences with local ViSoBERT using torch.inference_mode + _softmax_prob_toxic."""
    if not texts:
        return []
    import torch  # type: ignore[import-not-found]

    encoded = tokenizer(
        texts,
        padding=True,
        truncation=True,
        max_length=256,
        return_tensors="pt",
    )
    with torch.inference_mode():
        outputs = model(**encoded)
        logits_batch = outputs.logits.detach().cpu().tolist()
    return [_softmax_prob_toxic(row) for row in logits_batch]


def _run_asr_pass(
    model: Any,
    audio_slice: np.ndarray,
    *,
    lang: str | None,
    chunk_start_sec: float,
    vad_filter: bool,
    matcher: LexiconMatcher,
    beam_size: int = 1,
) -> tuple[str, str, list[str], list[str], list[str], float, list[Any]]:
    """Run Whisper or GipFormer-RS + exact production post-processing on one float32 chunk."""
    raw_segments: list[TranscriptSegment]
    vad_removed: float

    if isinstance(model, GipFormerAsrModel):
        raw_segments = model.transcribe_chunk(
            audio_slice,
            chunk_start_sec=chunk_start_sec,
            sample_rate=_SAMPLE_RATE,
        )
        vad_removed = 0.0
    else:
        kwargs: dict[str, Any] = {
            "language": lang if lang else None,
            "word_timestamps": True,
            "vad_filter": vad_filter,
            "beam_size": max(1, int(beam_size)),
            "best_of": 1,
            "temperature": 0.0,
            "max_new_tokens": _compute_max_new_tokens(len(audio_slice) / _SAMPLE_RATE),
            "repetition_penalty": DEFAULT_WHISPER_REPETITION_PENALTY,
            "no_repeat_ngram_size": DEFAULT_WHISPER_NO_REPEAT_NGRAM_SIZE,
            "compression_ratio_threshold": DEFAULT_WHISPER_COMPRESSION_RATIO_THRESHOLD,
            "condition_on_previous_text": False,
        }
        if vad_filter:
            kwargs["vad_parameters"] = {
                "threshold": DEFAULT_VAD_THRESHOLD,
                "min_silence_duration_ms": DEFAULT_VAD_MIN_SILENCE_MS,
                "speech_pad_ms": DEFAULT_VAD_SPEECH_PAD_MS,
                "min_speech_duration_ms": DEFAULT_VAD_MIN_SPEECH_MS,
            }

        segments_iter, info = model.transcribe(audio_slice, **kwargs)
        segments = _collect_bounded_segments(
            segments_iter,
            max_seek_passes=DEFAULT_WHISPER_MAX_SEEK_PASSES,
            max_segments=DEFAULT_WHISPER_MAX_SEGMENTS,
            max_decode_sec=DEFAULT_WHISPER_MAX_DECODE_SEC_CPU,
        )
        raw_segments = []
        for seg in segments:
            raw_words: list[WordTimestamp] = []
            for w in getattr(seg, "words", None) or ():
                raw_words.append(
                    WordTimestamp(
                        word=str(getattr(w, "word", "")),
                        start_sec=chunk_start_sec + float(getattr(w, "start", 0.0)),
                        end_sec=chunk_start_sec + float(getattr(w, "end", 0.0)),
                    )
                )
            merged_words = _merge_subword_timestamps(raw_words)
            raw_segments.append(
                TranscriptSegment(
                    text=str(getattr(seg, "text", "")).strip(),
                    start_sec=chunk_start_sec + float(getattr(seg, "start", 0.0)),
                    end_sec=chunk_start_sec + float(getattr(seg, "end", 0.0)),
                    no_speech_prob=float(getattr(seg, "no_speech_prob", 0.0)),
                    avg_logprob=float(getattr(seg, "avg_logprob", 0.0)),
                    compression_ratio=float(getattr(seg, "compression_ratio", 0.0)),
                    words=merged_words,
                )
            )

        duration = float(getattr(info, "duration", len(audio_slice) / _SAMPLE_RATE))
        duration_after_vad = float(getattr(info, "duration_after_vad", duration))
        vad_removed = max(0.0, duration - duration_after_vad) if vad_filter else 0.0

    kept = filter_hallucinated_segments(
        raw_segments,
        no_speech_prob_threshold=DEFAULT_NO_SPEECH_PROB_THRESHOLD,
    )
    kept_set = set(kept)
    dropped = [
        f"{s.text!r} (no_speech={s.no_speech_prob:.2f})"
        for s in raw_segments
        if s not in kept_set and any(ch.isalnum() for ch in s.text)
    ]

    all_words = [w for seg in kept for w in seg.words]
    sentences = split_words_into_sentences(
        all_words,
        gap_sec=DEFAULT_SENTENCE_GAP_SEC,
        max_words=DEFAULT_MAX_WORDS_PER_SENTENCE,
    )

    strict_hits: list[str] = []
    contextual_hits: list[str] = []
    for sent in sentences:
        tokens = [w.word for w in sent.words]
        s_idx = _STRICT_LEXICON_MATCHER.find_matched_indices(tokens)
        c_idx = matcher.find_matched_indices(tokens) - s_idx
        for idx in sorted(s_idx):
            strict_hits.append(sent.words[idx].word.strip())
        for idx in sorted(c_idx):
            contextual_hits.append(sent.words[idx].word.strip())

    raw_text = " ".join(s.text for s in raw_segments if s.text).strip()
    kept_text = " ".join(s.text for s in kept if s.text).strip()
    return (
        raw_text,
        kept_text,
        dropped,
        strict_hits,
        contextual_hits,
        round(vad_removed, 2),
        sentences,
    )


def _diagnose_chunk(
    *,
    chunk: ChunkSpec,
    json3_spans: list[tuple[float, float]],
    modal_only_spans: list[tuple[float, float]],
    modal_toxic_prob: float | None,
    local_asr: LocalAsrAnalysis | None,
) -> str:
    """Assign an honest, evidence-based funnel diagnosis label."""
    if modal_only_spans and json3_spans:
        return "CAUGHT_BOTH"
    if modal_only_spans:
        return "CAUGHT_MODAL"
    if local_asr is not None and local_asr.local_action == "SOFT_INTERVENTION":
        return "CAUGHT_JSON3_AND_LOCAL_L2B" if json3_spans else "LOCAL_L2B_HIT"
    if json3_spans:
        if local_asr is not None:
            if (
                local_asr.vad_off_checked
                and (local_asr.vad_off_strict_hits or local_asr.vad_off_contextual_hits)
                and not local_asr.strict_hits
            ):
                return "CAUGHT_JSON3_ONLY|DROPPED_BY_VAD"
            if local_asr.dropped_segments and not local_asr.strict_hits:
                return "CAUGHT_JSON3_ONLY|DROPPED_BY_FILTER"
            if local_asr.contextual_hits and (modal_toxic_prob or 0.0) < 0.5:
                return "CAUGHT_JSON3_ONLY|CONTEXTUAL_BELOW_0.5"
        return "CAUGHT_JSON3_ONLY"

    if local_asr is not None:
        if local_asr.strict_hits:
            return "LOCAL_STRICT_HIT_MODAL_MISSED"
        if local_asr.vad_off_checked and (
            local_asr.vad_off_strict_hits or local_asr.vad_off_contextual_hits
        ):
            return "DROPPED_BY_VAD"
        if local_asr.dropped_segments:
            return "DROPPED_BY_FILTER"
        if local_asr.contextual_hits and (modal_toxic_prob or 0.0) < 0.5:
            return "CONTEXTUAL_BELOW_0.5"

    if chunk.check_marks or (modal_toxic_prob is not None and 0.15 <= modal_toxic_prob < 0.50):
        return "NEEDS_HUMAN_REVIEW"
    return "CLEAN"


def _fmt_spans(spans: list[tuple[float, float]]) -> str:
    if not spans:
        return "-"
    return ", ".join(f"[{format_mmss(s)}-{format_mmss(e)}]" for s, e in spans)


def _print_report(
    *,
    video_id: str,
    title: str,
    lang: str | None,
    lang_source: str | None,
    has_json3: bool,
    local_asr_enabled: bool,
    results: list[ChunkDiagnostic],
) -> None:
    print("=" * 100)
    print(f"ChildSafe Transcript Recall Diagnostic | video_id={video_id}")
    print(f"Title      : {title}")
    print(f"Lang hint  : {lang or 'auto'} (source={lang_source or 'none'}) | json3={has_json3}")
    print(f"Mode       : {'DEEP (--local-asr + live helper)' if local_asr_enabled else 'FAST (live helper + json3)'}")
    print("=" * 100)

    funnel: dict[str, int] = {}
    for item in results:
        funnel[item.diagnosis] = funnel.get(item.diagnosis, 0) + 1
        marks = (
            " | CHECK=" + ",".join(format_mmss(m) for m in item.check_marks)
            if item.check_marks
            else ""
        )
        tox_str = f"{item.modal_toxic_prob:.3f}" if item.modal_toxic_prob is not None else "n/a"
        lat_str = f"{item.modal_latency_ms:.0f}ms" if item.modal_latency_ms is not None else "n/a"
        print(
            f"\n[Chunk #{item.chunk_index} {format_mmss(item.start_sec)}-{format_mmss(item.end_sec)}{marks}] "
            f"=> {item.diagnosis}"
        )
        print(
            f"  Modal live : action={item.modal_action or 'n/a'} tox={tox_str} "
            f"lang={item.modal_language or 'n/a'} lat={lat_str} "
            f"modal_only={_fmt_spans(item.modal_only_spans)} "
            f"union_json3={_fmt_spans(item.modal_matched_json3_spans)}"
        )
        print(f"  YT json3   : spans={_fmt_spans(item.json3_spans)}")
        if item.json3_text:
            print(f"  YT text    : {item.json3_text}")
        if item.local_asr is not None:
            la = item.local_asr
            vad_str = "bypassed(clipped)" if la.vad_bypassed else f"{la.vad_removed_sec:.2f}s"
            print(
                f"  Local ASR  : model={la.model_id} vad_cut={vad_str} "
                f"strict={la.strict_hits or '-'} ctx={la.contextual_hits or '-'}"
            )
            print(f"  ASR text   : {la.kept_text or '(empty)'}")
            if la.dropped_segments:
                print(f"  T3 dropped : {'; '.join(la.dropped_segments)}")
            if la.visobert_max_prob is not None:
                print(
                    f"  ViSoBERT   : max_tox={la.visobert_max_prob:.4f} "
                    f"action={la.local_action} "
                    f"soft_hits={la.soft_phonetic_hits or '-'} "
                    f"spans={_fmt_spans(la.local_beep_spans or [])}"
                )
            if la.vad_off_checked:
                print(
                    f"  VAD=OFF    : strict={la.vad_off_strict_hits or '-'} "
                    f"ctx={la.vad_off_contextual_hits or '-'} | text={la.vad_off_text or '(empty)'}"
                )

    print("\n" + "=" * 100)
    print("FUNNEL SUMMARY")
    for label, count in sorted(funnel.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"  {label:<36} : {count}")
    print("=" * 100)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Per-stage Transcript Recall Diagnostic for ChildSafe AVT.",
    )
    parser.add_argument("--video-id", required=True, help="11-char YouTube video ID")
    parser.add_argument("--start", type=float, default=0.0, help="Start time in seconds (default: 0)")
    parser.add_argument("--end", type=float, default=60.0, help="End time in seconds (default: 60)")
    parser.add_argument(
        "--check-times",
        default="",
        help="Comma-separated timestamps (mm:ss or seconds), e.g. 1:00,1:26,1:48",
    )
    parser.add_argument(
        "--local-asr",
        action="store_true",
        help="Run pinned PhoWhisper-small / faster-whisper-small locally on CPU to inspect raw ASR",
    )
    parser.add_argument(
        "--local-visobert",
        action="store_true",
        help="Load pinned ViSoBERT locally to score ASR sentences and run full Layer 2B build_beep_spans",
    )
    parser.add_argument(
        "--model",
        default=None,
        choices=sorted(_BENCHMARK_MODEL_REGISTRY),
        help="Optional pinned Whisper model preset for --local-asr",
    )
    parser.add_argument(
        "--beam-size",
        type=int,
        default=1,
        help="Whisper beam_size for --local-asr / --benchmark-models (default: 1)",
    )
    parser.add_argument(
        "--benchmark-models",
        default="",
        help=(
            "Comma-separated model presets to A/B benchmark on the same downloaded audio, "
            "e.g. phowhisper-small,phowhisper-medium,large-v3-turbo"
        ),
    )
    parser.add_argument(
        "--helper-url",
        default="http://127.0.0.1:8000",
        help="Loopback Local Helper URL (default: http://127.0.0.1:8000)",
    )
    parser.add_argument(
        "--skip-helper",
        action="store_true",
        help="Skip live Local Helper / Modal calls (useful when inspecting local ASR only)",
    )
    parser.add_argument(
        "--lang",
        default=None,
        help="Optional ISO-639-1 language override (e.g. vi, en) for ASR/lexicon benchmarking",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Optional JSON report path (must be inside gitignored cache/ directory)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    _configure_windows_utf8()
    args = parse_args(argv)

    video_id = args.video_id.strip()
    if not VIDEO_ID_RE.fullmatch(video_id):
        print(f"ERROR: invalid YouTube video_id: {video_id!r}", file=sys.stderr)
        return 2

    try:
        helper_url = validate_loopback_helper_url(args.helper_url)
        out_path = validate_out_path(args.out)
        check_times = [
            parse_timestamp(part)
            for part in args.check_times.split(",")
            if part.strip()
        ]
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(f"[1/4] Fetching yt-dlp metadata for {video_id} ...")
    info, selected_audio = _resolve_youtube_metadata(video_id)
    title = str(info.get("title") or "")
    duration_raw = info.get("duration")
    duration_sec = float(duration_raw) if isinstance(duration_raw, (int, float)) else None
    lang, lang_source = _extract_trusted_video_lang(info, selected_audio)
    if args.lang:
        lang = args.lang.strip().lower()
        lang_source = "cli_override"
    json3_url = _extract_native_caption_json3_url(info, preferred_lang=lang)

    user_agent = _extract_format_user_agent((selected_audio,), info)

    print(f"[2/4] Fetching YouTube json3 captions (available={bool(json3_url)}) ...")
    json3_bytes = _fetch_json3_bytes(json3_url, user_agent)
    all_json3_spans = _parse_yt_json3_beep_spans(json3_bytes)
    all_json3_tokens = _extract_json3_tokens(json3_bytes)

    chunks = build_chunk_plan(
        start_sec=args.start,
        end_sec=args.end,
        check_times=check_times,
        duration_sec=duration_sec,
    )
    if not chunks:
        print("ERROR: no chunks to inspect in the requested range.", file=sys.stderr)
        return 2

    bench_models = [
        m.strip().lower()
        for m in args.benchmark_models.split(",")
        if m.strip()
    ]
    for bm in bench_models:
        if bm not in _BENCHMARK_MODEL_REGISTRY:
            print(
                f"ERROR: unknown benchmark model {bm!r}; allowed: {sorted(_BENCHMARK_MODEL_REGISTRY)}",
                file=sys.stderr,
            )
            return 2

    if bench_models:
        if not selected_audio or not isinstance(selected_audio.get("url"), str):
            print("ERROR: no playable audio stream found for --benchmark-models", file=sys.stderr)
            return 2
        audio_window_start = chunks[0].start_sec
        audio_window_end = chunks[-1].end_sec
        print(
            f"[3/4] Downloading audio window {format_mmss(audio_window_start)}-"
            f"{format_mmss(audio_window_end)} once for {len(bench_models)} model(s) ..."
        )
        audio_samples = _download_audio_window_to_numpy(
            selected_audio["url"],
            video_id=video_id,
            window_start_sec=audio_window_start,
            window_end_sec=audio_window_end,
            user_agent=user_agent,
        )
        is_vi_lang = (lang or "").lower().startswith("vi")
        matcher = LexiconMatcher.default(lang or "en")
        visobert_tok: Any = None
        visobert_mod: Any = None
        if args.local_visobert and is_vi_lang:
            print(
                f"      Loading pinned local ViSoBERT ({DEFAULT_VISOBERT_MODEL_ID}@{DEFAULT_VISOBERT_REVISION[:8]}) ..."
            )
            visobert_tok, visobert_mod = _load_local_visobert()
        print(
            f"[4/4] Benchmarking {bench_models} on {len(chunks)} chunk(s) "
            f"(whisper_beam_size={args.beam_size}, lang={lang or 'auto'}) ..."
        )
        per_model_rows: dict[str, list[dict[str, Any]]] = {}
        per_model_rss: dict[str, float | None] = {}
        for bm in bench_models:
            gc.collect()
            rss_before = _get_rss_mb()
            print(f"\n>>> Loading {bm} ...")
            model_obj, model_id = _load_local_whisper_model(lang, model_preset=bm)
            rss_after = _get_rss_mb()
            peak_rss = rss_after
            rows: list[dict[str, Any]] = []
            for chunk in chunks:
                rel_start = max(
                    0, int(round((chunk.start_sec - audio_window_start) * _SAMPLE_RATE))
                )
                rel_end = max(
                    rel_start + 1,
                    int(round((chunk.end_sec - audio_window_start) * _SAMPLE_RATE)),
                )
                chunk_audio = audio_samples[rel_start:rel_end]
                chunk_dur_ms = max(1e-3, (len(chunk_audio) / float(_SAMPLE_RATE)) * 1000.0)
                use_vad = _should_use_vad_filter(chunk_audio)
                t0 = time.perf_counter()
                _rt, kept_t, _dr, s_hits, c_hits, vad_cut, sentences = _run_asr_pass(
                    model_obj,
                    chunk_audio,
                    lang=lang,
                    chunk_start_sec=chunk.start_sec,
                    vad_filter=use_vad,
                    matcher=matcher,
                    beam_size=args.beam_size,
                )
                lat_ms = (time.perf_counter() - t0) * 1000.0
                rtf = lat_ms / chunk_dur_ms
                cur_rss = _get_rss_mb()
                if cur_rss is not None:
                    peak_rss = cur_rss if peak_rss is None else max(peak_rss, cur_rss)

                if visobert_tok is not None and visobert_mod is not None and sentences:
                    sent_texts = [
                        " ".join(w.word.strip() for w in s.words).strip() for s in sentences
                    ]
                    toxic_probs = _score_sentences_visobert(visobert_tok, visobert_mod, sent_texts)
                else:
                    toxic_probs = [0.0] * len(sentences)
                l2b_spans, max_tox, l2b_action = build_beep_spans(
                    sentences,
                    toxic_probs,
                    matcher,
                    own_start=chunk.start_sec,
                    own_end=chunk.end_sec,
                    toxic_beep_threshold=DEFAULT_VI_TOXIC_BEEP_THRESHOLD,
                    toxic_mute_threshold=DEFAULT_VI_TOXIC_MUTE_THRESHOLD,
                    strict_matcher=_STRICT_LEXICON_MATCHER,
                    soft_phonetic_matcher=_VI_SOFT_PHONETIC_MATCHER if is_vi_lang else None,
                    soft_phonetic_threshold=DEFAULT_VI_SOFT_PHONETIC_THRESHOLD,
                )
                beep_spans = [(round(sp.start_sec, 3), round(sp.end_sec, 3)) for sp in l2b_spans]
                rows.append(
                    {
                        "chunk_index": chunk.index,
                        "start_sec": chunk.start_sec,
                        "end_sec": chunk.end_sec,
                        "range": f"{format_mmss(chunk.start_sec)}-{format_mmss(chunk.end_sec)}",
                        "model_id": model_id,
                        "beam_size": (
                            model_obj.beam_size
                            if isinstance(model_obj, GipFormerAsrModel)
                            else max(1, int(args.beam_size))
                        ),
                        "lat_ms": round(lat_ms, 1),
                        "rtf": round(rtf, 4),
                        "vad_cut": vad_cut,
                        "strict_hits": s_hits,
                        "contextual_hits": c_hits,
                        "visobert_max_prob": round(float(max_tox), 4)
                        if visobert_mod is not None
                        else None,
                        "action": l2b_action.value,
                        "beep_spans": beep_spans,
                        "text": kept_t,
                    }
                )
            delta_rss_mb = (
                round(peak_rss - rss_before, 1)
                if rss_before is not None and peak_rss is not None
                else None
            )
            per_model_rss[bm] = delta_rss_mb
            per_model_rows[bm] = rows
            del model_obj
            gc.collect()

        ref_model = bench_models[0]
        chunk_meta_list: list[dict[str, Any]] = []
        print("\n" + "=" * 100)
        print(
            f"A/B BENCHMARK | video_id={video_id} | lang={lang or 'auto'} "
            f"(source={lang_source or 'none'}) | whisper_beam_size={args.beam_size} | "
            f"local_visobert={bool(visobert_mod is not None)}"
        )
        print(f"Title: {title}")
        print("=" * 100)
        for idx_pos, chunk in enumerate(chunks):
            yt_text = _slice_json3_text(all_json3_tokens, chunk.start_sec, chunk.end_sec)
            yt_spans = [
                (round(max(chunk.start_sec, s), 3), round(min(chunk.end_sec, e), 3))
                for s, e in all_json3_spans
                if e > chunk.start_sec and s < chunk.end_sec
            ]
            chunk_meta_list.append(
                {
                    "chunk_index": chunk.index,
                    "start_sec": chunk.start_sec,
                    "end_sec": chunk.end_sec,
                    "json3_spans": yt_spans,
                    "json3_text": yt_text,
                }
            )
            print(
                f"\n[Chunk #{chunk.index} {format_mmss(chunk.start_sec)}-{format_mmss(chunk.end_sec)}] "
                f"YT json3={_fmt_spans(yt_spans)}"
            )
            if yt_text:
                print(f"  YT json3          : {yt_text}")
            for bm in bench_models:
                row = per_model_rows[bm][idx_pos]
                spans_fmt = _fmt_spans(row["beep_spans"])
                viso_str = (
                    f" tox={row['visobert_max_prob']:.4f} act={row['action']}"
                    if row.get("visobert_max_prob") is not None
                    else ""
                )
                print(
                    f"  {bm:<19} : lat={row['lat_ms']:>6.0f}ms rtf={row['rtf']:.3f}"
                    f"{viso_str} strict={row['strict_hits'] or '-'} ctx={row['contextual_hits'] or '-'} "
                    f"spans={spans_fmt}"
                )
                print(f"    text              : {row['text'] or '(empty)'}")

        summary_by_model: dict[str, dict[str, Any]] = {}
        print("\n" + "=" * 100)
        print("BENCHMARK SUMMARY")
        for bm in bench_models:
            rows = per_model_rows[bm]
            lats = [float(r["lat_ms"]) for r in rows]
            rtfs = [float(r["rtf"]) for r in rows]
            strict_total = sum(len(r["strict_hits"]) for r in rows)
            ctx_total = sum(len(r["contextual_hits"]) for r in rows)
            strict_chunks = sum(1 for r in rows if r["strict_hits"])
            any_lex_chunks = sum(1 for r in rows if r["strict_hits"] or r["contextual_hits"])
            triggered_chunks = sum(1 for r in rows if r.get("action") != "ALLOW")
            total_beep_spans = sum(len(r["beep_spans"]) for r in rows)
            med_lat = _percentile(lats, 50.0)
            p95_lat = _percentile(lats, 95.0)
            avg_rtf = sum(rtfs) / max(1, len(rtfs))
            delta_rss = per_model_rss[bm]

            deltas_vs_json3: list[float] = []
            deltas_vs_ref: list[float] = []
            for idx_pos, row in enumerate(rows):
                deltas_vs_json3.extend(
                    _match_delta_starts(
                        chunk_meta_list[idx_pos]["json3_spans"],
                        row["beep_spans"],
                    )
                )
                if bm != ref_model:
                    deltas_vs_ref.extend(
                        _match_delta_starts(
                            per_model_rows[ref_model][idx_pos]["beep_spans"],
                            row["beep_spans"],
                        )
                    )

            abs_json3 = [abs(d) for d in deltas_vs_json3]
            abs_ref = [abs(d) for d in deltas_vs_ref]
            med_dj = _percentile(deltas_vs_json3, 50.0)
            p95_dj = _percentile(abs_json3, 95.0)
            med_dr = _percentile(deltas_vs_ref, 50.0)
            p95_dr = _percentile(abs_ref, 95.0)

            summary_by_model[bm] = {
                "model_id": rows[0]["model_id"] if rows else bm,
                "beam_size": rows[0]["beam_size"] if rows else None,
                "chunks": len(rows),
                "median_lat_ms": round(med_lat, 1) if med_lat is not None else None,
                "p95_lat_ms": round(p95_lat, 1) if p95_lat is not None else None,
                "avg_rtf": round(avg_rtf, 4),
                "delta_rss_mb": delta_rss,
                "strict_hits_total": strict_total,
                "contextual_hits_total": ctx_total,
                "strict_chunks": strict_chunks,
                "any_lex_chunks": any_lex_chunks,
                "triggered_chunks": triggered_chunks,
                "beep_spans_total": total_beep_spans,
                "delta_start_vs_json3": {
                    "matched": len(deltas_vs_json3),
                    "deltas_sec": deltas_vs_json3,
                    "median_sec": round(med_dj, 3) if med_dj is not None else None,
                    "p95_abs_sec": round(p95_dj, 3) if p95_dj is not None else None,
                },
                "delta_start_vs_ref": {
                    "ref_model": ref_model,
                    "matched": len(deltas_vs_ref),
                    "deltas_sec": deltas_vs_ref,
                    "median_sec": round(med_dr, 3) if med_dr is not None else None,
                    "p95_abs_sec": round(p95_dr, 3) if p95_dr is not None else None,
                }
                if bm != ref_model
                else None,
            }

            rss_str = f"{delta_rss:.1f}MB" if delta_rss is not None else "n/a"
            med_lat_str = f"{med_lat:.0f}ms" if med_lat is not None else "n/a"
            p95_lat_str = f"{p95_lat:.0f}ms" if p95_lat is not None else "n/a"
            dj_str = (
                f"n={len(deltas_vs_json3)} med={med_dj:+.3f}s p95|Δ|={p95_dj:.3f}s"
                if med_dj is not None and p95_dj is not None
                else "n=0"
            )
            dr_str = (
                f" | vs_{ref_model}: n={len(deltas_vs_ref)} med={med_dr:+.3f}s p95|Δ|={p95_dr:.3f}s"
                if bm != ref_model and med_dr is not None and p95_dr is not None
                else (f" | vs_{ref_model}: n=0" if bm != ref_model else "")
            )
            print(
                f"  {bm:<20} | med_lat={med_lat_str} p95_lat={p95_lat_str} "
                f"| avg_rtf={avg_rtf:.3f} | ΔRSS={rss_str} "
                f"| strict={strict_total} ({strict_chunks}/{len(rows)} ch) "
                f"| ctx={ctx_total} (any={any_lex_chunks}/{len(rows)} ch) "
                f"| trig={triggered_chunks}/{len(rows)} spans={total_beep_spans} "
                f"| Δstart_vs_json3: {dj_str}{dr_str}"
            )
        print("=" * 100)

        if out_path is not None:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            report_payload = {
                "mode": "benchmark_models",
                "video_id": video_id,
                "title": title,
                "lang": lang,
                "lang_source": lang_source,
                "has_json3": bool(json3_bytes),
                "whisper_beam_size": args.beam_size,
                "local_visobert": bool(visobert_mod is not None),
                "chunks": chunk_meta_list,
                "models": per_model_rows,
                "summary": summary_by_model,
            }
            out_path.write_text(
                json.dumps(report_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            print(f"Saved benchmark JSON report to {out_path}")
        return 0

    audio_samples = None
    audio_window_start = chunks[0].start_sec
    whisper_model: Any = None
    whisper_model_id = ""
    visobert_tokenizer: Any = None
    visobert_model: Any = None
    is_vi_lang = (lang or "").lower().startswith("vi")
    matcher = LexiconMatcher.default(lang or "en")

    if args.local_asr:
        if not selected_audio or not isinstance(selected_audio.get("url"), str):
            print("ERROR: no playable audio stream found for --local-asr", file=sys.stderr)
            return 2
        audio_window_end = chunks[-1].end_sec
        print(
            f"[3/4] Downloading audio window {format_mmss(audio_window_start)}-"
            f"{format_mmss(audio_window_end)} once via ffmpeg (highpass=80,lowpass=7600) ..."
        )
        audio_samples = _download_audio_window_to_numpy(
            selected_audio["url"],
            video_id=video_id,
            window_start_sec=audio_window_start,
            window_end_sec=audio_window_end,
            user_agent=user_agent,
        )
        print(f"      Loading pinned local Whisper model for lang={lang or 'auto'} ...")
        whisper_model, whisper_model_id = _load_local_whisper_model(lang, model_preset=args.model)
        if args.local_visobert and is_vi_lang:
            print(
                f"      Loading pinned local ViSoBERT ({DEFAULT_VISOBERT_MODEL_ID}@{DEFAULT_VISOBERT_REVISION[:8]}) ..."
            )
            visobert_tokenizer, visobert_model = _load_local_visobert()
    else:
        print("[3/4] Skipping local ASR (pass --local-asr for deep 5-stage inspection).")

    print(f"[4/4] Inspecting {len(chunks)} chunk(s) ...")
    session_id = str(uuid.uuid4())
    results: list[ChunkDiagnostic] = []

    for chunk in chunks:
        chunk_json3_spans = [
            (round(max(chunk.start_sec, s), 3), round(min(chunk.end_sec, e), 3))
            for s, e in all_json3_spans
            if e > chunk.start_sec and s < chunk.end_sec
        ]
        chunk_json3_text = _slice_json3_text(all_json3_tokens, chunk.start_sec, chunk.end_sec)

        modal_reachable = False
        modal_action: str | None = None
        modal_toxic_prob: float | None = None
        modal_language: str | None = None
        modal_latency_ms: float | None = None
        modal_only_spans: list[tuple[float, float]] = []
        modal_matched_json3: list[tuple[float, float]] = []

        if not args.skip_helper:
            resp = _call_local_helper_transcript(
                helper_url,
                video_id=video_id,
                chunk=chunk,
                session_id=session_id,
                audio_lang=lang,
            )
            if resp and "_error" not in resp:
                modal_reachable = True
                modal_action = str(resp.get("action") or "")
                raw_tox = resp.get("toxic_prob")
                modal_toxic_prob = float(raw_tox) if isinstance(raw_tox, (int, float)) else None
                modal_language = str(resp.get("language") or "")
                raw_lat = resp.get("latency_ms")
                modal_latency_ms = float(raw_lat) if isinstance(raw_lat, (int, float)) else None
                returned = [
                    (float(sp["start_sec"]), float(sp["end_sec"]))
                    for sp in (resp.get("beep_spans") or [])
                    if isinstance(sp, dict) and "start_sec" in sp and "end_sec" in sp
                ]
                modal_only_spans, modal_matched_json3 = _split_modal_vs_json3_spans(
                    returned, chunk_json3_spans
                )
            elif resp and "_error" in resp:
                modal_action = f"ERR({resp['_error'][:60]})"

        local_analysis: LocalAsrAnalysis | None = None
        if args.local_asr and audio_samples is not None and whisper_model is not None:
            rel_start = max(0, int(round((chunk.start_sec - audio_window_start) * _SAMPLE_RATE)))
            rel_end = max(rel_start + 1, int(round((chunk.end_sec - audio_window_start) * _SAMPLE_RATE)))
            chunk_audio = audio_samples[rel_start:rel_end]
            use_vad = _should_use_vad_filter(chunk_audio)
            raw_t, kept_t, dropped, s_hits, c_hits, vad_cut, sentences = _run_asr_pass(
                whisper_model,
                chunk_audio,
                lang=lang,
                chunk_start_sec=chunk.start_sec,
                vad_filter=use_vad,
                matcher=matcher,
                beam_size=args.beam_size,
            )
            local_analysis = LocalAsrAnalysis(
                model_id=whisper_model_id,
                raw_text=raw_t,
                kept_text=kept_t,
                dropped_segments=dropped,
                strict_hits=s_hits,
                contextual_hits=c_hits,
                vad_removed_sec=vad_cut,
                vad_bypassed=not use_vad,
            )
            if (
                args.local_visobert
                and is_vi_lang
                and visobert_tokenizer is not None
                and visobert_model is not None
            ):
                sent_texts = [" ".join(w.word.strip() for w in s.words).strip() for s in sentences]
                toxic_probs = _score_sentences_visobert(
                    visobert_tokenizer,
                    visobert_model,
                    sent_texts,
                )
                soft_hits: list[str] = []
                for sent, prob in zip(sentences, toxic_probs, strict=True):
                    if prob >= DEFAULT_VI_SOFT_PHONETIC_THRESHOLD:
                        tokens = [w.word for w in sent.words]
                        sp_idx = _VI_SOFT_PHONETIC_MATCHER.find_matched_indices(tokens)
                        for idx in sorted(sp_idx):
                            soft_hits.append(sent.words[idx].word.strip())
                l2b_spans, max_tox, l2b_action = build_beep_spans(
                    sentences,
                    toxic_probs,
                    matcher,
                    own_start=chunk.start_sec,
                    own_end=chunk.end_sec,
                    toxic_beep_threshold=DEFAULT_VI_TOXIC_BEEP_THRESHOLD,
                    toxic_mute_threshold=DEFAULT_VI_TOXIC_MUTE_THRESHOLD,
                    strict_matcher=_STRICT_LEXICON_MATCHER,
                    soft_phonetic_matcher=_VI_SOFT_PHONETIC_MATCHER,
                    soft_phonetic_threshold=DEFAULT_VI_SOFT_PHONETIC_THRESHOLD,
                )
                local_analysis.visobert_max_prob = round(float(max_tox), 4)
                local_analysis.soft_phonetic_hits = soft_hits
                local_analysis.local_action = l2b_action.value
                local_analysis.local_beep_spans = [
                    (round(sp.start_sec, 3), round(sp.end_sec, 3)) for sp in l2b_spans
                ]
            need_vad_off = (
                not isinstance(whisper_model, GipFormerAsrModel)
                and use_vad
                and bool(
                    (chunk.check_marks or vad_cut > _VAD_COMPARE_MIN_CUT_SEC)
                    and not s_hits
                    and not c_hits
                )
            )
            if need_vad_off:
                _rt2, kept_t2, _dr2, s_hits2, c_hits2, _vc2, _sents2 = _run_asr_pass(
                    whisper_model,
                    chunk_audio,
                    lang=lang,
                    chunk_start_sec=chunk.start_sec,
                    vad_filter=False,
                    matcher=matcher,
                    beam_size=args.beam_size,
                )
                local_analysis.vad_off_checked = True
                local_analysis.vad_off_text = kept_t2
                local_analysis.vad_off_strict_hits = s_hits2
                local_analysis.vad_off_contextual_hits = c_hits2

        diagnosis = _diagnose_chunk(
            chunk=chunk,
            json3_spans=chunk_json3_spans,
            modal_only_spans=modal_only_spans,
            modal_toxic_prob=modal_toxic_prob,
            local_asr=local_analysis,
        )
        results.append(
            ChunkDiagnostic(
                chunk_index=chunk.index,
                start_sec=chunk.start_sec,
                end_sec=chunk.end_sec,
                check_marks=list(chunk.check_marks),
                json3_text=chunk_json3_text,
                json3_spans=chunk_json3_spans,
                modal_reachable=modal_reachable,
                modal_action=modal_action,
                modal_toxic_prob=modal_toxic_prob,
                modal_language=modal_language,
                modal_latency_ms=modal_latency_ms,
                modal_only_spans=modal_only_spans,
                modal_matched_json3_spans=modal_matched_json3,
                local_asr=local_analysis,
                diagnosis=diagnosis,
            )
        )

    _print_report(
        video_id=video_id,
        title=title,
        lang=lang,
        lang_source=lang_source,
        has_json3=bool(json3_bytes),
        local_asr_enabled=args.local_asr,
        results=results,
    )

    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        report_payload = {
            "video_id": video_id,
            "title": title,
            "lang": lang,
            "lang_source": lang_source,
            "has_json3": bool(json3_bytes),
            "local_asr": args.local_asr,
            "chunks": [asdict(r) for r in results],
        }
        out_path.write_text(
            json.dumps(report_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"Saved JSON report to {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
