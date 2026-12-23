"""Local pre-cached demo pack reader with CWE-22 path traversal protection."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from childsafe_api.core.errors import UnsafeUrlError
from childsafe_api.core.net_guard import safe_resolve_under_dir

_SAFE_DEMO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class LocalDemoCache:
    """Read pre-cached AV windows and transcript chunks from a local directory."""

    def __init__(self, demo_cache_dir: Path) -> None:
        self._base_dir = demo_cache_dir

    def _resolve_video_dir(self, video_id: str) -> Path | None:
        if not isinstance(video_id, str) or not _SAFE_DEMO_ID_RE.fullmatch(video_id):
            return None
        if not self._base_dir.is_dir():
            return None
        try:
            candidate = safe_resolve_under_dir(self._base_dir, self._base_dir / video_id)
        except UnsafeUrlError:
            return None
        return candidate if candidate.is_dir() else None

    def _read_json(self, video_dir: Path, filename: str) -> dict[str, Any] | None:
        try:
            path = safe_resolve_under_dir(self._base_dir, video_dir / filename)
        except UnsafeUrlError:
            return None
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return raw if isinstance(raw, dict) else None

    def has_video(self, video_id: str) -> bool:
        """Return True if a valid demo cache directory exists for ``video_id``."""
        return self._resolve_video_dir(video_id) is not None

    def get_av_window(self, video_id: str, window_idx: int) -> dict[str, Any] | None:
        """Load cached AV result for a specific quantized window index."""
        video_dir = self._resolve_video_dir(video_id)
        if video_dir is None or window_idx < 0:
            return None

        per_window = self._read_json(video_dir, f"av_{window_idx}.json")
        if per_window is not None:
            return per_window

        bundle = self._read_json(video_dir, "av.json")
        if bundle is None:
            return None
        item = bundle.get(str(window_idx))
        return dict(item) if isinstance(item, dict) else None

    def get_transcript_chunk(self, video_id: str, chunk_idx: int) -> dict[str, Any] | None:
        """Load cached transcript result for a specific quantized chunk index."""
        video_dir = self._resolve_video_dir(video_id)
        if video_dir is None or chunk_idx < 0:
            return None

        per_chunk = self._read_json(video_dir, f"tr_{chunk_idx}.json")
        if per_chunk is not None:
            return per_chunk

        bundle = self._read_json(video_dir, "transcript.json")
        if bundle is None:
            return None
        item = bundle.get(str(chunk_idx))
        return dict(item) if isinstance(item, dict) else None
