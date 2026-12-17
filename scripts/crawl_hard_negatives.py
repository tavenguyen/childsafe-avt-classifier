"""Crawl, anti-leakage filter, download (360p+audio), and build manifest for v3 Hard Negatives."""

from __future__ import annotations

import argparse
import collections
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.prepare_disturbed_yt_kids import DEFAULT_YTDLP_DIR, _build_auth_opts, load_yt_dlp  # noqa: E402
from scripts.training.build_manifest import VideoRecord, _make_video_id, _probe_media  # noqa: E402

DEFAULT_RAW_DIR = Path("data/raw")
DEFAULT_HN_DIR = DEFAULT_RAW_DIR / "hard_negatives_v3"
DEFAULT_MANIFEST_PATH = Path("data/manifests/manifest.json")
DEFAULT_GT_PATH = DEFAULT_RAW_DIR / "disturbed-youtube-kids" / "groundtruth_videos.json"
DEFAULT_OUT_MANIFEST = Path("data/manifests/hard_negatives_manifest.json")

DEFAULT_EXCLUDE_KEYWORDS: tuple[str, ...] = (
    "animation",
    "animated",
    "cartoon",
    "episode",
    "full episode",
    "trailer",
    "movie",
    "3d",
    "cgi",
    "compilation",
    "blood",
    "gore",
    "horror",
    "scary prank",
    "kill",
    "gun",
    "dead",
    "18+",
    "shorts",
)

# Verified clean channels (0 overlap with DYTK 86 val/test channels), grouped by failure mode
DEFAULT_GROUP_QUERIES: dict[str, list[str]] = {
    "rescue_toys": [
        "Genevieve's Playhouse ambulance rescue fire truck toy play",
        "Genevieve's Playhouse police emergency hospital pretend play",
        "Play-Doh doctor hospital ambulance toy play",
        "Hot Wheels rescue fire truck police playset track",
        "PLAYMOBIL fire truck ambulance hospital playset toy",
        "LEGO City ambulance fire rescue playset unboxing toy play",
    ],
    "crying_family_vlog": [
        "Kids Diana Show crying pretend play oops doctor",
        "Kids Diana Show hurt sad scared funny kids",
        "Vlad and Niki crying pretend play doctor checkup",
        "Vlad and Niki sad hurt scared pretend play",
        "Like Nastya crying pretend play doctor hospital",
        "Tic Tac Toy crying oops doctor pretend play",
        "Onyx Kids scared pretend play funny kids",
    ],
    "food_slime_challenge": [
        "EvanTubeHD slime challenge food challenge",
        "EvanTubeHD gross food candy challenge",
        "Tic Tac Toy slime challenge food challenge",
        "Onyx Kids food challenge slime challenge",
        "Like Nastya food challenge candy pretend play",
        "Vlad and Niki food challenge candy slime",
        "Kids Diana Show food challenge pretend play",
    ],
}


def normalize_creator_key(channel_id: str | None, channel_title: str | None) -> str:
    """Group related channels (e.g. Kids Diana Show & Diana and Roma EN) under one cap key."""
    title_l = (channel_title or "").strip().lower()
    if "diana" in title_l and ("kids" in title_l or "roma" in title_l):
        return "cluster_diana_family"
    if "vlad" in title_l and "niki" in title_l:
        return "cluster_vlad_and_niki"
    if "nastya" in title_l:
        return "cluster_like_nastya"
    if channel_id:
        return channel_id.strip()
    return re.sub(r"[^a-z0-9]+", "_", title_l).strip("_") or "unknown"


def build_leakage_blocklist(
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    groundtruth_path: Path = DEFAULT_GT_PATH,
    out_path: Path | None = None,
) -> dict[str, Any]:
    """Extract all DYTK video_ids and the 86 val/test channel_ids + titles to prevent split leakage."""
    blocked_video_ids: set[str] = set()
    val_test_ids: set[str] = set()
    if manifest_path.exists():
        rows = json.loads(manifest_path.read_text(encoding="utf-8"))
        for row in rows:
            if row.get("dataset") != "disturbed-youtube-kids":
                continue
            yt_id = Path(str(row["rel_path"])).stem
            blocked_video_ids.add(yt_id)
            if row.get("split") in {"val", "test"}:
                val_test_ids.add(yt_id)

    blocked_channel_ids: set[str] = set()
    blocked_channel_titles: set[str] = set()
    if groundtruth_path.exists() and val_test_ids:
        with groundtruth_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                obj = json.loads(line)
                vid = obj.get("id")
                if vid in val_test_ids:
                    snip = obj.get("snippet") or {}
                    cid = snip.get("channelId")
                    ctitle = snip.get("channelTitle")
                    if isinstance(cid, str) and cid.strip():
                        blocked_channel_ids.add(cid.strip())
                    if isinstance(ctitle, str) and ctitle.strip():
                        blocked_channel_titles.add(ctitle.strip().lower())

    payload = {
        "blocked_video_ids": sorted(blocked_video_ids),
        "blocked_channel_ids": sorted(blocked_channel_ids),
        "blocked_channel_titles": sorted(blocked_channel_titles),
    }
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return payload


def evaluate_candidate(
    info: dict[str, Any],
    blocklist: dict[str, Any],
    min_duration: int = 60,
    max_duration: int = 600,
    exclude_keywords: tuple[str, ...] = DEFAULT_EXCLUDE_KEYWORDS,
    seen_ids: set[str] | None = None,
    channel_counts: dict[str, int] | None = None,
    max_per_channel: int = 25,
) -> tuple[bool, str, str]:
    """Fail-closed pre-download filter returning (accepted, drop_reason, creator_key)."""
    vid = str(info.get("id") or "").strip()
    if not vid:
        return False, "missing_video_id", ""
    if seen_ids is not None and vid in seen_ids:
        return False, "duplicate_video_id", ""

    if info.get("is_live") or str(info.get("live_status", "")).lower() == "is_live":
        return False, "livestream", ""

    # Fail-closed when channel_id or duration is missing
    cid_raw = info.get("channel_id") or info.get("uploader_id")
    if not isinstance(cid_raw, str) or not cid_raw.strip():
        return False, "missing_channel_id", ""
    cid = cid_raw.strip()

    duration = info.get("duration")
    if duration is None:
        return False, "missing_duration", ""
    try:
        dur_sec = float(duration)
    except (TypeError, ValueError):
        return False, "missing_duration", ""

    if vid in set(blocklist.get("blocked_video_ids", ())):
        return False, "blocked_video_id", ""

    ctitle = str(info.get("channel") or info.get("uploader") or "").strip()
    ctitle_l = ctitle.lower()
    if cid in set(blocklist.get("blocked_channel_ids", ())) or ctitle_l in set(
        blocklist.get("blocked_channel_titles", ())
    ):
        return False, "blocked_channel", ""

    if dur_sec < min_duration or dur_sec > max_duration:
        return False, "duration_out_of_range", ""

    title_l = str(info.get("title") or "").lower()
    for kw in exclude_keywords:
        kw_l = kw.lower().strip()
        if not kw_l:
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(kw_l)}(?![a-z0-9])", title_l):
            return False, "excluded_keyword", ""

    ckey = normalize_creator_key(cid, ctitle)
    if channel_counts is not None and channel_counts.get(ckey, 0) >= max_per_channel:
        return False, "channel_cap_reached", ckey

    return True, "accepted", ckey


def run_search(args: argparse.Namespace) -> list[dict[str, Any]]:
    """Search YouTube candidates per group using yt-dlp and write filtered candidates.jsonl."""
    yt_dlp = load_yt_dlp(args.yt_dlp_dir)
    auth_opts = _build_auth_opts(args.cookies, args.cookies_from_browser)
    blocklist_path = args.hn_dir / "leakage_blocklist.json"
    blocklist = build_leakage_blocklist(args.manifest, args.groundtruth, out_path=blocklist_path)
    print(
        f"Leakage blocklist ready: {len(blocklist['blocked_video_ids'])} video_ids, "
        f"{len(blocklist['blocked_channel_ids'])} val/test channel_ids"
    )

    candidates_path = args.hn_dir / "candidates.jsonl"
    existing_candidates: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    channel_counts: collections.Counter[str] = collections.Counter()
    group_counts: collections.Counter[str] = collections.Counter()

    if candidates_path.exists() and not args.overwrite_search:
        for line in candidates_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            existing_candidates.append(row)
            seen_ids.add(str(row["id"]))
            channel_counts[str(row["creator_key"])] += 1
            group_counts[str(row["group"])] += 1

    drop_reasons: collections.Counter[str] = collections.Counter()
    exclude_kws = tuple(args.exclude_keywords)

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "ignoreerrors": True,
        "extract_flat": False,
        "socket_timeout": 20,
        **auth_opts,
    }

    new_candidates: list[dict[str, Any]] = []
    for group_name, queries in DEFAULT_GROUP_QUERIES.items():
        print(f"\n=== Searching group: {group_name} (current={group_counts[group_name]}/{args.per_group_target}) ===")
        for query in queries:
            if group_counts[group_name] >= args.per_group_target:
                break
            search_spec = f"ytsearch{args.results_per_query}:{query}"
            try:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    res = ydl.extract_info(search_spec, download=False)
            except Exception as exc:  # noqa: BLE001
                print(f"  Query failed '{query}': {exc}")
                continue
            entries = (res or {}).get("entries") or []
            for entry in entries:
                if group_counts[group_name] >= args.per_group_target:
                    break
                if not isinstance(entry, dict):
                    continue
                ok, reason, ckey = evaluate_candidate(
                    entry,
                    blocklist=blocklist,
                    min_duration=args.min_duration,
                    max_duration=args.max_duration,
                    exclude_keywords=exclude_kws,
                    seen_ids=seen_ids,
                    channel_counts=channel_counts,
                    max_per_channel=args.max_per_channel,
                )
                if not ok:
                    drop_reasons[reason] += 1
                    continue
                vid = str(entry["id"]).strip()
                seen_ids.add(vid)
                channel_counts[ckey] += 1
                group_counts[group_name] += 1
                new_candidates.append(
                    {
                        "id": vid,
                        "group": group_name,
                        "query": query,
                        "title": str(entry.get("title") or "").strip(),
                        "channel": str(entry.get("channel") or entry.get("uploader") or "").strip(),
                        "channel_id": str(entry.get("channel_id") or entry.get("uploader_id") or "").strip(),
                        "creator_key": ckey,
                        "duration": float(entry["duration"]),
                        "url": f"https://www.youtube.com/watch?v={vid}",
                        "thumbnail": str(entry.get("thumbnail") or ""),
                    }
                )
            if args.delay > 0:
                time.sleep(args.delay)

    all_candidates = existing_candidates + new_candidates
    args.hn_dir.mkdir(parents=True, exist_ok=True)
    candidates_path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in all_candidates),
        encoding="utf-8",
    )
    summary = {
        "total_candidates": len(all_candidates),
        "new_candidates": len(new_candidates),
        "by_group": dict(group_counts),
        "by_creator": dict(channel_counts.most_common()),
        "drop_reasons": dict(drop_reasons),
    }
    (args.hn_dir / "search_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print("\n=== SEARCH SUMMARY ===")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return all_candidates


def _download_and_probe_one(
    yt_dlp: Any,
    cand: dict[str, Any],
    raw_dir: Path,
    hn_dir: Path,
    max_height: int,
    auth_opts: dict[str, Any],
    delay: float,
) -> tuple[str, str]:
    """Download single 360p mp4 (VP9/H264+audio) and verify audio+duration via ffprobe."""
    vid = str(cand["id"])
    group = str(cand["group"])
    group_dir = hn_dir / "videos" / group
    group_dir.mkdir(parents=True, exist_ok=True)
    out_mp4 = group_dir / f"{vid}.mp4"
    if out_mp4.exists() and out_mp4.stat().st_size > 0:
        _, probe = _probe_media(raw_dir, out_mp4)
        if probe.duration_sec is not None and probe.has_audio:
            return "skipped", "ok"
        out_mp4.unlink(missing_ok=True)

    if delay > 0:
        time.sleep(delay)

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "format": f"bestvideo[height<={max_height}]+bestaudio/best[height<={max_height}]",
        "merge_output_format": "mp4",
        "outtmpl": str(group_dir / "%(id)s.%(ext)s"),
        "retries": 2,
        "socket_timeout": 25,
        **auth_opts,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([str(cand["url"])])
    except Exception:  # noqa: BLE001
        return "failed", "download_error"

    if not out_mp4.exists() or out_mp4.stat().st_size == 0:
        return "failed", "missing_output_mp4"

    _, probe = _probe_media(raw_dir, out_mp4)
    if probe.duration_sec is None or not probe.has_audio:
        out_mp4.unlink(missing_ok=True)
        return "failed", "no_audio_or_corrupt"
    return "downloaded", "ok"


def run_download(args: argparse.Namespace) -> None:
    """Download filtered candidates at <=360p and drop videos missing audio or corrupt headers."""
    candidates_path = args.hn_dir / "candidates.jsonl"
    if not candidates_path.exists():
        raise FileNotFoundError(f"Candidates file not found: {candidates_path}. Run --step search first.")
    cands = [json.loads(l) for l in candidates_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    if args.limit is not None:
        cands = cands[: args.limit]

    yt_dlp = load_yt_dlp(args.yt_dlp_dir)
    auth_opts = _build_auth_opts(args.cookies, args.cookies_from_browser)
    stats: collections.Counter[str] = collections.Counter()
    drop_reasons: collections.Counter[str] = collections.Counter()

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [
            pool.submit(
                _download_and_probe_one,
                yt_dlp,
                c,
                args.raw_dir,
                args.hn_dir,
                args.max_height,
                auth_opts,
                args.delay,
            )
            for c in cands
        ]
        for idx, fut in enumerate(as_completed(futs), start=1):
            status, reason = fut.result()
            stats[status] += 1
            if reason != "ok":
                drop_reasons[reason] += 1
            if idx % 20 == 0 or idx == len(cands):
                print(f"[{idx}/{len(cands)}] {dict(stats)} drops={dict(drop_reasons)}")


def run_manifest(args: argparse.Namespace) -> list[dict[str, Any]]:
    """Probe downloaded Hard-Negative mp4s and emit hard_negatives_manifest.json (split=train only)."""
    candidates_path = args.hn_dir / "candidates.jsonl"
    cand_map: dict[str, dict[str, Any]] = {}
    if candidates_path.exists():
        for line in candidates_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                cand_map[str(row["id"])] = row

    videos_root = args.hn_dir / "videos"
    mp4s = sorted(videos_root.rglob("*.mp4"))
    if not mp4s:
        raise FileNotFoundError(f"No downloaded .mp4 files found under {videos_root}")

    records: list[dict[str, Any]] = []
    skipped_no_audio = 0
    for mp4 in mp4s:
        _, probe = _probe_media(args.raw_dir, mp4)
        if probe.duration_sec is None or not probe.has_audio:
            skipped_no_audio += 1
            continue
        yt_id = mp4.stem
        cand = cand_map.get(yt_id, {})
        group_name = str(cand.get("group") or mp4.parent.name)
        ckey = str(cand.get("creator_key") or "unknown")
        rel_path = mp4.relative_to(args.raw_dir).as_posix()
        vid = _make_video_id("hard-negatives-v3", rel_path)
        rec = VideoRecord(
            video_id=vid,
            dataset="hard-negatives-v3",
            split="train",
            group_id=f"hn3__{group_name}__{ckey}__{yt_id}",
            rel_path=rel_path,
            domain="live_action",
            duration_sec=float(probe.duration_sec),
            size_bytes=probe.size_bytes,
            has_audio=probe.has_audio,
            label=[0, 0, 0],
            mask=[1, 1, 1],
        )
        row = asdict(rec)
        row["yt_id"] = yt_id
        row["hn_group"] = group_name
        row["creator_key"] = ckey
        row["title"] = str(cand.get("title") or "")
        row["channel"] = str(cand.get("channel") or "")
        records.append(row)

    args.out_manifest.parent.mkdir(parents=True, exist_ok=True)
    args.out_manifest.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"Saved {len(records)} Hard-Negative records to {args.out_manifest} "
        f"(skipped_no_audio_or_corrupt={skipped_no_audio})"
    )
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description="Leakage-safe Hard-Negative crawler & manifest builder for v3.")
    parser.add_argument("--step", choices=("search", "download", "manifest", "all"), required=True)
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--hn-dir", type=Path, default=DEFAULT_HN_DIR)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument("--groundtruth", type=Path, default=DEFAULT_GT_PATH)
    parser.add_argument("--out-manifest", type=Path, default=DEFAULT_OUT_MANIFEST)
    parser.add_argument("--yt-dlp-dir", type=Path, default=DEFAULT_YTDLP_DIR)
    parser.add_argument("--cookies", type=Path, default=None)
    parser.add_argument("--cookies-from-browser", type=str, default=None)
    parser.add_argument("--per-group-target", type=int, default=95)
    parser.add_argument("--results-per-query", type=int, default=20)
    parser.add_argument("--min-duration", type=int, default=60)
    parser.add_argument("--max-duration", type=int, default=600)
    parser.add_argument("--max-per-channel", type=int, default=25)
    parser.add_argument("--max-height", type=int, default=360)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--delay", type=float, default=1.0)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--overwrite-search", action="store_true")
    parser.add_argument("--exclude-keywords", nargs="*", default=list(DEFAULT_EXCLUDE_KEYWORDS))
    args = parser.parse_args()

    if args.step in {"search", "all"}:
        run_search(args)
    if args.step in {"download", "all"}:
        run_download(args)
    if args.step in {"manifest", "all"}:
        run_manifest(args)


if __name__ == "__main__":
    main()
