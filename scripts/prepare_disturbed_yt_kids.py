"""Check availability and download groundtruth videos for disturbed-youtube-kids using local yt-dlp."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any


DEFAULT_RAW_DIR = Path("data/raw/disturbed-youtube-kids")
DEFAULT_YTDLP_DIR = Path(r"D:\Scripting\yt-dlp")
TARGET_LABELS = ("disturbing", "suitable")


def load_yt_dlp(yt_dlp_dir: Path) -> Any:
    """Import yt_dlp from a local clone directory."""
    if not yt_dlp_dir.exists():
        raise FileNotFoundError(f"Khong tim thay thu muc yt-dlp: {yt_dlp_dir}")
    yt_dlp_str = str(yt_dlp_dir.resolve())
    if yt_dlp_str not in sys.path:
        sys.path.insert(0, yt_dlp_str)
    import yt_dlp  # type: ignore[import-not-found]

    return yt_dlp


def load_groundtruth_entries(
    jsonl_path: Path,
    labels: tuple[str, ...] = TARGET_LABELS,
    limit: int | None = None,
) -> list[dict[str, str]]:
    """Read video IDs and labels from groundtruth_videos.json."""
    entries: list[dict[str, str]] = []
    with jsonl_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            obj = json.loads(line)
            label = obj.get("classification_label")
            vid = obj.get("id")
            if label in labels and isinstance(vid, str) and vid:
                entries.append({"id": vid, "label": label})
                if limit is not None and len(entries) >= limit:
                    break
    return entries


def _build_auth_opts(cookies: Path | None, cookies_from_browser: str | None) -> dict[str, Any]:
    opts: dict[str, Any] = {}
    if cookies is not None:
        opts["cookiefile"] = str(cookies)
    if cookies_from_browser is not None:
        opts["cookiesfrombrowser"] = (cookies_from_browser,)
    node_path = shutil.which("node")
    if node_path:
        opts["js_runtimes"] = {"node": {"path": node_path}}
        opts["remote_components"] = ["ejs:github"]
    return opts


def check_one_video(
    yt_dlp: Any,
    entry: dict[str, str],
    auth_opts: dict[str, Any],
    delay: float,
) -> dict[str, Any]:
    """Check if a single YouTube video is still available without downloading."""
    if delay > 0:
        time.sleep(delay)
    vid = entry["id"]
    url = f"https://www.youtube.com/watch?v={vid}"
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "ignoreerrors": False,
        "socket_timeout": 15,
        **auth_opts,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
        return {
            "id": vid,
            "label": entry["label"],
            "available": True,
            "availability": info.get("availability"),
            "duration": info.get("duration"),
            "error": None,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "id": vid,
            "label": entry["label"],
            "available": False,
            "availability": None,
            "duration": None,
            "error": str(exc).splitlines()[0][:160],
        }


def run_check(
    yt_dlp: Any,
    entries: list[dict[str, str]],
    out_manifest: Path,
    workers: int,
    auth_opts: dict[str, Any],
    delay: float,
) -> None:
    """Check availability across all target entries in parallel and write JSONL report."""
    results: list[dict[str, Any]] = []
    counts = {lbl: {"ok": 0, "fail": 0} for lbl in TARGET_LABELS}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(check_one_video, yt_dlp, e, auth_opts, delay) for e in entries]
        for idx, fut in enumerate(as_completed(futures), start=1):
            res = fut.result()
            results.append(res)
            bucket = "ok" if res["available"] else "fail"
            counts[res["label"]][bucket] += 1
            if idx % 50 == 0 or idx == len(entries):
                print(f"[{idx}/{len(entries)}] disturbing={counts['disturbing']} | suitable={counts['suitable']}")

    out_manifest.parent.mkdir(parents=True, exist_ok=True)
    with out_manifest.open("w", encoding="utf-8") as fh:
        for row in results:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"Saved check manifest to: {out_manifest}")


def download_one_video(
    yt_dlp: Any,
    entry: dict[str, str],
    videos_dir: Path,
    max_height: int,
    auth_opts: dict[str, Any],
    delay: float,
) -> str:
    """Download a single video as mp4 (skipping if already present)."""
    vid = entry["id"]
    label_dir = videos_dir / entry["label"]
    label_dir.mkdir(parents=True, exist_ok=True)
    target_file = label_dir / f"{vid}.mp4"
    if target_file.exists() and target_file.stat().st_size > 0:
        return "skipped"

    if delay > 0:
        time.sleep(delay)
    url = f"https://www.youtube.com/watch?v={vid}"
    format_candidates: list[str | None] = [
        f"bestvideo[height<={max_height}]+bestaudio/best[height<={max_height}]",
        "bestvideo+bestaudio/best",
        "18/22/best",
        None,
    ]
    for fmt in format_candidates:
        ydl_opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "merge_output_format": "mp4",
            "outtmpl": str(label_dir / "%(id)s.%(ext)s"),
            "retries": 2,
            "socket_timeout": 20,
            **auth_opts,
        }
        if fmt is not None:
            ydl_opts["format"] = fmt
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])
            return "downloaded"
        except Exception:  # noqa: BLE001
            continue
    return "failed"


def run_download(
    yt_dlp: Any,
    entries: list[dict[str, str]],
    videos_dir: Path,
    workers: int,
    max_height: int,
    auth_opts: dict[str, Any],
    delay: float,
) -> None:
    """Download target videos in parallel into label subfolders."""
    stats = {"downloaded": 0, "skipped": 0, "failed": 0}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(download_one_video, yt_dlp, e, videos_dir, max_height, auth_opts, delay) for e in entries]
        for idx, fut in enumerate(as_completed(futures), start=1):
            status = fut.result()
            stats[status] += 1
            if idx % 20 == 0 or idx == len(entries):
                print(f"[{idx}/{len(entries)}] {stats}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check & download disturbed-youtube-kids using local yt-dlp.")
    parser.add_argument("mode", choices=("check", "download"), help="check availability or download mp4")
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--yt-dlp-dir", type=Path, default=DEFAULT_YTDLP_DIR)
    parser.add_argument("--workers", type=int, default=2, help="Concurrent workers (default: 2)")
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds to sleep per request (default: 1.0)")
    parser.add_argument("--cookies", type=Path, default=None, help="Path to Netscape cookies.txt file")
    parser.add_argument("--cookies-from-browser", type=str, default=None, help="Browser name for cookies (e.g. chrome, edge)")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of videos for quick testing")
    parser.add_argument("--max-height", type=int, default=480, help="Max video height for download (default: 480)")
    return parser.parse_args()


def load_available_entries(check_path: Path, limit: int | None = None) -> list[dict[str, str]]:
    """Read only available video IDs and labels from availability_check.jsonl."""
    entries: list[dict[str, str]] = []
    with check_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            obj = json.loads(line)
            if obj.get("available") is True and obj.get("label") in TARGET_LABELS:
                entries.append({"id": obj["id"], "label": obj["label"]})
                if limit is not None and len(entries) >= limit:
                    break
    return entries


def main() -> None:
    args = parse_args()
    yt_dlp = load_yt_dlp(args.yt_dlp_dir)
    gt_path = args.raw_dir / "groundtruth_videos.json"
    check_path = args.raw_dir / "availability_check.jsonl"

    auth_opts = _build_auth_opts(args.cookies, args.cookies_from_browser)

    if args.mode == "check":
        entries = load_groundtruth_entries(gt_path, limit=args.limit)
        print(f"Loaded {len(entries)} entries ({TARGET_LABELS}) from {gt_path}")
        run_check(yt_dlp, entries, check_path, args.workers, auth_opts, args.delay)
    else:
        if check_path.exists():
            entries = load_available_entries(check_path, limit=args.limit)
            print(f"Loaded {len(entries)} available entries from {check_path}")
        else:
            entries = load_groundtruth_entries(gt_path, limit=args.limit)
            print(f"No {check_path.name} found; loaded {len(entries)} entries from {gt_path}")
        run_download(yt_dlp, entries, args.raw_dir / "videos", args.workers, args.max_height, auth_opts, args.delay)


if __name__ == "__main__":
    main()
