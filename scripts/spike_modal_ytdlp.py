"""Phase 0 Spike 1 (D1): Smoke-test yt-dlp extraction from a Modal cloud IP.

Run after logging in with `modal setup` and installing the `deploy` extra:
    uv sync --extra deploy
    uv run modal run scripts/spike_modal_ytdlp.py
"""

from __future__ import annotations

import re

import modal

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
DEFAULT_VIDEO_IDS = ("aqz-KE-bpKQ", "YE7VzlLtp-4", "jNQXAC9IVRw")

app = modal.App("childsafe-spike-ytdlp")
image = modal.Image.debian_slim(python_version="3.11").pip_install("yt-dlp>=2024.10.22")


@app.function(image=image, timeout=120)
def probe_ytdlp(video_ids: list[str], client: str) -> list[dict[str, object]]:
    import yt_dlp

    results: list[dict[str, object]] = []
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extractor_args": {"youtube": {"player_client": [client]}},
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        for vid in video_ids:
            if not VIDEO_ID_RE.fullmatch(vid):
                results.append({"video_id": vid, "client": client, "ok": False, "error": "invalid_id"})
                continue
            url = f"https://www.youtube.com/watch?v={vid}"
            try:
                info = ydl.extract_info(url, download=False)
                results.append({
                    "video_id": vid,
                    "client": client,
                    "ok": True,
                    "duration": info.get("duration"),
                    "has_formats": bool(info.get("formats")),
                })
            except Exception as exc:
                results.append({"video_id": vid, "client": client, "ok": False, "error": str(exc)[:180]})
    return results


@app.local_entrypoint()
def main() -> None:
    for client in ("android_vr", "tv"):
        print(f"=== client={client} ===")
        for row in probe_ytdlp.remote(list(DEFAULT_VIDEO_IDS), client):
            print(row)
