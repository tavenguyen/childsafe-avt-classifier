"""Temporal window quantization and canonical cache key builders."""

from __future__ import annotations

import math


def quantize_window_idx(timestamp_sec: float, window_sec: float = 2.0) -> int:
    """Map a playback timestamp in seconds to a discrete window index."""
    if window_sec <= 0.0:
        raise ValueError("window_sec must be positive")
    if timestamp_sec < 0.0:
        raise ValueError("timestamp_sec must be non-negative")
    return math.floor(timestamp_sec / window_sec)


def window_bounds(window_idx: int, window_sec: float = 2.0) -> tuple[float, float]:
    """Return (start_sec, end_sec) for a discrete window index."""
    if window_sec <= 0.0:
        raise ValueError("window_sec must be positive")
    if window_idx < 0:
        raise ValueError("window_idx must be non-negative")
    start_sec = float(window_idx) * window_sec
    return start_sec, start_sec + window_sec


def quantize_chunk_idx(chunk_start_sec: float, stride_sec: float = 6.0) -> int:
    """Map a transcript chunk start timestamp to a discrete chunk index."""
    if stride_sec <= 0.0:
        raise ValueError("stride_sec must be positive")
    if chunk_start_sec < 0.0:
        raise ValueError("chunk_start_sec must be non-negative")
    return math.floor(chunk_start_sec / stride_sec)


def build_av_cache_key(
    source: str,
    video_id: str,
    window_idx: int,
    version: str = "av_v3",
    window_sec: int = 2,
) -> str:
    """Build canonical AV shared cache key: av_v3:{source}:{video_id}:w2:{idx}."""
    return f"{version}:{source}:{video_id}:w{window_sec}:{window_idx}"


def build_tr_cache_key(
    source: str,
    video_id: str,
    chunk_idx: int,
    version: str = "tr_v1",
    chunk_sec: int = 8,
) -> str:
    """Build canonical Transcript shared cache key: tr_v1:{source}:{video_id}:c8:{chunk_idx}."""
    return f"{version}:{source}:{video_id}:c{chunk_sec}:{chunk_idx}"
