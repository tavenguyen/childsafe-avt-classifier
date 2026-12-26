"""Hardened FFmpeg subprocess decoder for AV windows and 16 kHz PCM audio chunks."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import os
import re
import signal
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from childsafe_api.core.errors import AppError, PayloadTooLargeError, UnsafeUrlError
from childsafe_api.core.net_guard import (
    DnsResolver,
    safe_resolve_under_dir,
    validate_media_stream_url,
)

logger = logging.getLogger(__name__)

FRAME_WIDTH = 224
FRAME_HEIGHT = 224
FRAME_CHANNELS = 3
NUM_AV_FRAMES = 16
MAX_NUM_FRAMES = 64
BYTES_PER_FRAME = FRAME_WIDTH * FRAME_HEIGHT * FRAME_CHANNELS  # 150,528 bytes
EXPECTED_FRAMES_BYTES = NUM_AV_FRAMES * BYTES_PER_FRAME  # 2,408,448 bytes

AUDIO_SAMPLE_RATE = 16_000
AUDIO_BYTES_PER_SAMPLE = 4  # f32le mono
MAX_REMOTE_DURATION_SEC = 30
_READ_CHUNK_BYTES = 65_536
_MAX_STDERR_BYTES = 16_384

_SAFE_DEMO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_FORBIDDEN_INPUT_PREFIXES = ("concat:", "subfile:", "http:", "data:", "pipe:", "ftp:", "-")

OutputMode = Literal["video", "audio"]
SourceResolver = Callable[[str, str, str], tuple[str | None, str | None, bool]]


def _kill_process_group(proc: asyncio.subprocess.Process) -> None:
    """Force-terminate an ffmpeg subprocess and its process group."""
    if proc.returncode is not None:
        return
    try:
        if os.name != "nt":
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        else:
            proc.kill()
    except (OSError, ProcessLookupError):
        pass


def build_ffmpeg_cmd(
    source_input: str,
    *,
    is_local: bool,
    start_sec: float,
    duration_sec: float,
    output_mode: OutputMode,
    demo_cache_dir: Path | None = None,
    num_frames: int = NUM_AV_FRAMES,
    ffmpeg_bin: str = "ffmpeg",
    dns_resolver: DnsResolver | None = None,
) -> list[str]:
    """Build a safe ffmpeg argv list (pure function for unit-test inspection).

    Remote CDN inputs are validated with ``validate_media_stream_url`` and restricted
    to ``https,tls,tcp`` with ``-tls_verify 1 -reconnect 0 -t 30``. Local demo-cache inputs
    are validated with ``safe_resolve_under_dir`` and restricted to ``file``.
    """
    if not isinstance(source_input, str) or not source_input.strip():
        raise UnsafeUrlError("FFmpeg input must not be empty")

    raw_input = source_input.strip()
    lowered = raw_input.lower()
    if any(lowered.startswith(prefix) for prefix in _FORBIDDEN_INPUT_PREFIXES):
        raise UnsafeUrlError("FFmpeg input uses a forbidden scheme or leading dash")

    if not math.isfinite(start_sec) or not math.isfinite(duration_sec):
        raise UnsafeUrlError("FFmpeg timing parameters must be finite")
    safe_start = max(0.0, float(start_sec))
    safe_duration = max(0.1, min(float(duration_sec), float(MAX_REMOTE_DURATION_SEC)))
    safe_num_frames = max(1, min(int(num_frames), MAX_NUM_FRAMES))

    cmd: list[str] = [
        ffmpeg_bin,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
    ]

    if is_local:
        if demo_cache_dir is None:
            raise UnsafeUrlError("demo_cache_dir is required for local FFmpeg inputs")
        raw_path = Path(raw_input)
        target = raw_path if raw_path.is_absolute() else (demo_cache_dir / raw_path)
        validated_path = safe_resolve_under_dir(demo_cache_dir, target, allow_base=False)
        if not validated_path.is_file():
            raise UnsafeUrlError("Local FFmpeg input does not exist or is not a file")
        cmd.extend(
            [
                "-protocol_whitelist",
                "file",
                "-ss",
                f"{safe_start:.3f}",
                "-i",
                str(validated_path),
            ]
        )
    else:
        validated_url = validate_media_stream_url(raw_input, resolver=dns_resolver)
        cmd.extend(
            [
                "-protocol_whitelist",
                "https,tls,tcp",
                "-tls_verify",
                "1",
                "-reconnect",
                "0",
                "-t",
                str(MAX_REMOTE_DURATION_SEC),
                "-ss",
                f"{safe_start:.3f}",
                "-i",
                validated_url,
            ]
        )

    cmd.extend(["-t", f"{safe_duration:.3f}"])

    if output_mode == "video":
        fps_expr = f"{safe_num_frames}/{safe_duration:.3f}"
        cmd.extend(
            [
                "-an",
                "-vf",
                f"fps={fps_expr},scale={FRAME_WIDTH}:{FRAME_HEIGHT}:flags=bilinear",
                "-frames:v",
                str(safe_num_frames),
                "-pix_fmt",
                "rgb24",
                "-f",
                "rawvideo",
                "pipe:1",
            ]
        )
    else:
        cmd.extend(
            [
                "-vn",
                "-ac",
                "1",
                "-ar",
                str(AUDIO_SAMPLE_RATE),
                "-f",
                "f32le",
                "pipe:1",
            ]
        )

    return cmd


def _pad_or_trim_frames(raw_frames: bytes, num_frames: int = NUM_AV_FRAMES) -> bytes:
    """Ensure exact ``num_frames`` RGB24 frames by repeating the last frame if short."""
    target_bytes = num_frames * BYTES_PER_FRAME
    if len(raw_frames) >= target_bytes:
        return raw_frames[:target_bytes]
    complete_count = len(raw_frames) // BYTES_PER_FRAME
    if complete_count <= 0:
        return b""
    trimmed = raw_frames[: complete_count * BYTES_PER_FRAME]
    last_frame = trimmed[-BYTES_PER_FRAME:]
    missing = num_frames - complete_count
    return trimmed + (last_frame * missing)


def _zero_pcm(duration_sec: float) -> bytes:
    num_samples = max(1, int(round(max(0.0, duration_sec) * AUDIO_SAMPLE_RATE)))
    return b"\x00" * (num_samples * AUDIO_BYTES_PER_SAMPLE)


class FfmpegMediaDecoder:
    """Async FFmpeg decoder enforcing protocol whitelists, timeouts, and stdout caps."""

    def __init__(
        self,
        *,
        demo_cache_dir: Path,
        max_prefetch_bytes: int = 10_485_760,
        timeout_sec: float = 10.0,
        ffmpeg_bin: str = "ffmpeg",
        dns_resolver: DnsResolver | None = None,
        source_resolver: SourceResolver | None = None,
        max_concurrent_decodes: int = 4,
    ) -> None:
        self._demo_cache_dir = demo_cache_dir
        self._max_prefetch_bytes = max(1, max_prefetch_bytes)
        self._timeout_sec = max(0.5, timeout_sec)
        self._ffmpeg_bin = ffmpeg_bin
        self._dns_resolver = dns_resolver
        self._source_resolver = source_resolver
        self._max_concurrent_decodes = max(1, max_concurrent_decodes)
        self._decode_sem_state: tuple[asyncio.AbstractEventLoop, asyncio.Semaphore] | None = None

    def _get_decode_sem(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._decode_sem_state is None or self._decode_sem_state[0] is not loop:
            self._decode_sem_state = (loop, asyncio.Semaphore(self._max_concurrent_decodes))
        return self._decode_sem_state[1]

    def _resolve_inputs(
        self,
        session_id: str,
        source: str,
        video_id: str,
    ) -> tuple[str | None, str | None, bool]:
        if self._source_resolver is not None:
            return self._source_resolver(session_id, source, video_id)
        if not isinstance(video_id, str) or not _SAFE_DEMO_ID_RE.fullmatch(video_id):
            return None, None, True
        candidate = self._demo_cache_dir / video_id / "media.mp4"
        try:
            resolved = safe_resolve_under_dir(self._demo_cache_dir, candidate, allow_base=False)
        except UnsafeUrlError:
            return None, None, True
        if resolved.is_file():
            path_str = str(resolved)
            return path_str, path_str, True
        return None, None, True

    async def _read_stdout_capped(self, proc: asyncio.subprocess.Process) -> bytes:
        if proc.stdout is None:
            return b""
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = await proc.stdout.read(_READ_CHUNK_BYTES)
            if not chunk:
                break
            total += len(chunk)
            if total > self._max_prefetch_bytes:
                _kill_process_group(proc)
                raise PayloadTooLargeError("Decoded media output exceeded max_prefetch_bytes")
            chunks.append(chunk)
        return b"".join(chunks)

    async def _read_stderr_capped(
        self,
        proc: asyncio.subprocess.Process,
        max_bytes: int = _MAX_STDERR_BYTES,
    ) -> bytes:
        if proc.stderr is None:
            return b""
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = await proc.stderr.read(_READ_CHUNK_BYTES)
            if not chunk:
                break
            remaining = max_bytes - total
            if remaining > 0:
                chunks.append(chunk[:remaining])
                total += min(len(chunk), remaining)
        return b"".join(chunks)

    async def _run_ffmpeg(self, cmd: list[str]) -> bytes:
        async with self._get_decode_sem():
            # create_subprocess_exec never invokes a shell; cmd is built by build_ffmpeg_cmd.
            proc = await asyncio.create_subprocess_exec(  # noqa: S603
                *cmd,
                start_new_session=(os.name != "nt"),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                async def _collect() -> tuple[bytes, bytes]:
                    stdout_data, stderr_data = await asyncio.gather(
                        self._read_stdout_capped(proc),
                        self._read_stderr_capped(proc),
                    )
                    await proc.wait()
                    return stdout_data, stderr_data

                stdout_data, stderr_data = await asyncio.wait_for(
                    _collect(),
                    timeout=self._timeout_sec,
                )
            except TimeoutError as exc:
                raise AppError(
                    "FFmpeg decoding timed out",
                    error_code="MEDIA_DECODE_TIMEOUT",
                    status_code=504,
                ) from exc
            finally:
                if proc.returncode is None:
                    _kill_process_group(proc)
                    with contextlib.suppress(TimeoutError, OSError, ProcessLookupError):
                        await asyncio.wait_for(proc.wait(), timeout=2.0)

        if proc.returncode != 0:
            err_lines = stderr_data.decode("utf-8", errors="replace").strip().splitlines()
            err_preview = err_lines[0][:240] if err_lines else "no stderr output"
            logger.warning("FFmpeg decode failed (rc=%s): %s", proc.returncode, err_preview)
            raise AppError("FFmpeg decode failed", error_code="MEDIA_DECODE_FAILED", status_code=502)
        return stdout_data

    async def decode_av_window(
        self,
        session_id: str,
        source: str,
        video_id: str,
        window_start_sec: float,
        window_sec: float = 2.0,
    ) -> tuple[bytes, bytes, bool]:
        """Extract 16 RGB24 224x224 frames and 16 kHz mono f32le PCM for one AV window.

        Returns ``(frames_rgb24, pcm_f32le, audio_valid)``. Missing or failed audio
        degrades gracefully to zero-filled PCM with ``audio_valid=False``.
        """
        if not math.isfinite(window_start_sec) or not math.isfinite(window_sec):
            raise UnsafeUrlError("FFmpeg window timing parameters must be finite")
        if window_sec <= 0.0 or window_sec > float(MAX_REMOTE_DURATION_SEC):
            raise UnsafeUrlError(
                f"window_sec must be in (0, {MAX_REMOTE_DURATION_SEC}]"
            )

        video_input, audio_input, is_local = self._resolve_inputs(session_id, source, video_id)
        if not video_input:
            raise AppError(
                "No media source available for decoding",
                error_code="MEDIA_SOURCE_MISSING",
                status_code=404,
            )

        video_cmd = build_ffmpeg_cmd(
            video_input,
            is_local=is_local,
            start_sec=window_start_sec,
            duration_sec=window_sec,
            output_mode="video",
            demo_cache_dir=self._demo_cache_dir if is_local else None,
            num_frames=NUM_AV_FRAMES,
            ffmpeg_bin=self._ffmpeg_bin,
            dns_resolver=self._dns_resolver,
        )
        raw_frames = await self._run_ffmpeg(video_cmd)
        frames = _pad_or_trim_frames(raw_frames, num_frames=NUM_AV_FRAMES)
        if not frames:
            raise AppError(
                "FFmpeg produced zero video frames",
                error_code="MEDIA_DECODE_EMPTY",
                status_code=502,
            )

        audio_valid = False
        pcm_bytes = _zero_pcm(window_sec)
        if audio_input:
            try:
                audio_cmd = build_ffmpeg_cmd(
                    audio_input,
                    is_local=is_local,
                    start_sec=window_start_sec,
                    duration_sec=window_sec,
                    output_mode="audio",
                    demo_cache_dir=self._demo_cache_dir if is_local else None,
                    ffmpeg_bin=self._ffmpeg_bin,
                    dns_resolver=self._dns_resolver,
                )
                decoded_pcm = await self._run_ffmpeg(audio_cmd)
                if decoded_pcm:
                    pcm_bytes = decoded_pcm
                    audio_valid = True
            except AppError:
                audio_valid = False
                pcm_bytes = _zero_pcm(window_sec)

        return frames, pcm_bytes, audio_valid

    async def decode_audio_chunk(
        self,
        session_id: str,
        source: str,
        video_id: str,
        chunk_start_sec: float,
        chunk_end_sec: float,
    ) -> bytes:
        """Extract 16 kHz mono f32le PCM bytes for a transcript chunk (default 8.0 s)."""
        _, audio_input, is_local = self._resolve_inputs(session_id, source, video_id)
        if not audio_input:
            raise AppError(
                "No audio source available for decoding",
                error_code="MEDIA_SOURCE_MISSING",
                status_code=404,
            )

        duration_sec = max(0.1, chunk_end_sec - chunk_start_sec)
        audio_cmd = build_ffmpeg_cmd(
            audio_input,
            is_local=is_local,
            start_sec=chunk_start_sec,
            duration_sec=duration_sec,
            output_mode="audio",
            demo_cache_dir=self._demo_cache_dir if is_local else None,
            ffmpeg_bin=self._ffmpeg_bin,
            dns_resolver=self._dns_resolver,
        )
        return await self._run_ffmpeg(audio_cmd)

    async def decode_uploaded_av_chunk(
        self,
        chunk_dir: Path,
        chunk_path: Path,
        window_sec: float = 2.0,
    ) -> tuple[bytes, bytes, bool]:
        """Decode an uploaded local AV chunk strictly confined to ``chunk_dir``.

        Returns ``(frames_rgb24, pcm_f32le, audio_valid)`` with duration capped at 3.0 s.
        """
        if not math.isfinite(window_sec) or window_sec <= 0.0:
            raise UnsafeUrlError("window_sec must be finite and positive")
        safe_duration = min(float(window_sec), 3.0)
        validated_path = safe_resolve_under_dir(chunk_dir, chunk_path, allow_base=False)
        if not validated_path.is_file():
            raise UnsafeUrlError("Uploaded AV chunk does not exist or is not a file")

        video_cmd = build_ffmpeg_cmd(
            str(validated_path),
            is_local=True,
            start_sec=0.0,
            duration_sec=safe_duration,
            output_mode="video",
            demo_cache_dir=chunk_dir,
            num_frames=NUM_AV_FRAMES,
            ffmpeg_bin=self._ffmpeg_bin,
            dns_resolver=self._dns_resolver,
        )
        raw_frames = await self._run_ffmpeg(video_cmd)
        frames = _pad_or_trim_frames(raw_frames, num_frames=NUM_AV_FRAMES)
        if not frames:
            raise AppError(
                "FFmpeg produced zero video frames",
                error_code="MEDIA_DECODE_EMPTY",
                status_code=502,
            )

        audio_valid = False
        pcm_bytes = _zero_pcm(safe_duration)
        try:
            audio_cmd = build_ffmpeg_cmd(
                str(validated_path),
                is_local=True,
                start_sec=0.0,
                duration_sec=safe_duration,
                output_mode="audio",
                demo_cache_dir=chunk_dir,
                ffmpeg_bin=self._ffmpeg_bin,
                dns_resolver=self._dns_resolver,
            )
            decoded_pcm = await self._run_ffmpeg(audio_cmd)
            if decoded_pcm:
                pcm_bytes = decoded_pcm
                audio_valid = True
        except AppError:
            audio_valid = False
            pcm_bytes = _zero_pcm(safe_duration)

        return frames, pcm_bytes, audio_valid

    async def decode_uploaded_audio_chunk(
        self,
        chunk_dir: Path,
        chunk_path: Path,
        duration_sec: float = 8.0,
    ) -> bytes:
        """Decode an uploaded local audio chunk strictly confined to ``chunk_dir``.

        Returns 16 kHz mono f32le PCM bytes with duration capped at 10.0 s.
        """
        if not math.isfinite(duration_sec) or duration_sec <= 0.0:
            raise UnsafeUrlError("duration_sec must be finite and positive")
        safe_duration = min(float(duration_sec), 10.0)
        validated_path = safe_resolve_under_dir(chunk_dir, chunk_path, allow_base=False)
        if not validated_path.is_file():
            raise UnsafeUrlError("Uploaded audio chunk does not exist or is not a file")

        audio_cmd = build_ffmpeg_cmd(
            str(validated_path),
            is_local=True,
            start_sec=0.0,
            duration_sec=safe_duration,
            output_mode="audio",
            demo_cache_dir=chunk_dir,
            ffmpeg_bin=self._ffmpeg_bin,
            dns_resolver=self._dns_resolver,
        )
        return await self._run_ffmpeg(audio_cmd)
