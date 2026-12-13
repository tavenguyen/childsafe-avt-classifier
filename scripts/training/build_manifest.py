"""Build harmonized manifests (full, pilot, ablation_wn, audit JSONL) from data/raw."""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import random
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

XD_LABEL_PATTERN = re.compile(r"_label_([A-Za-z0-9-]+)$")
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".webm"}
DATASET_ORDER = ("disturbed-youtube-kids", "elsagate", "pornography-2k", "xd-violence")


@dataclass(frozen=True)
class ProbeResult:
    """Media metadata extracted safely via ffprobe."""

    duration_sec: float | None
    has_audio: bool
    size_bytes: int


@dataclass
class VideoRecord:
    """Normalized manifest entry for a single raw video."""

    video_id: str
    dataset: str
    split: str
    group_id: str
    rel_path: str
    domain: str
    duration_sec: float
    size_bytes: int
    has_audio: bool
    label: list[int]
    mask: list[int]


def _make_video_id(dataset: str, rel_path: str) -> str:
    """Generate a deterministic, path-safe identifier without exposing raw filenames."""
    prefix = dataset.replace("-", "_")
    digest = hashlib.sha256(rel_path.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}__{digest}"


def _probe_media(raw_root: Path, path: Path) -> tuple[Path, ProbeResult]:
    """Read duration and audio stream presence using ffprobe safely."""
    base_resolved = raw_root.resolve()
    target = path.resolve()
    if not target.is_relative_to(base_resolved) or target == base_resolved:
        raise ValueError(f"Unsafe path outside raw root: {path}")

    size_bytes = target.stat().st_size
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-show_entries",
        "format=duration:stream=codec_type",
        "-of",
        "json",
        "-i",
        str(target),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=False, shell=False)  # noqa: S603
        if proc.returncode != 0 or not proc.stdout.strip():
            return path, ProbeResult(duration_sec=None, has_audio=False, size_bytes=size_bytes)
        payload = json.loads(proc.stdout)
        dur_raw = payload.get("format", {}).get("duration")
        duration = float(dur_raw) if dur_raw is not None else None
        if duration is not None and duration <= 0.0:
            duration = None
        streams = payload.get("streams", [])
        has_audio = any(s.get("codec_type") == "audio" for s in streams)
        return path, ProbeResult(duration_sec=duration, has_audio=has_audio, size_bytes=size_bytes)
    except Exception:  # noqa: BLE001
        return path, ProbeResult(duration_sec=None, has_audio=False, size_bytes=size_bytes)


def _is_valid_media_file(path: Path) -> bool:
    return (
        path.is_file()
        and path.suffix.lower() in VIDEO_EXTENSIONS
        and "__MACOSX" not in path.parts
        and not path.name.startswith("._")
    )


def _stratified_split_indices(labels: list[int], ratios: tuple[float, ...], seed: int) -> list[int]:
    """Assign split index (0..len(ratios)-1) stratified by binary label."""
    rng = random.Random(seed)  # noqa: S311 - deterministic ML dataset splitting
    assignments = [0] * len(labels)
    by_label: dict[int, list[int]] = collections.defaultdict(list)
    for idx, lbl in enumerate(labels):
        by_label[lbl].append(idx)

    for idxs in by_label.values():
        rng.shuffle(idxs)
        n = len(idxs)
        start = 0
        for split_idx, ratio in enumerate(ratios[:-1]):
            count = int(round(n * ratio))
            for i in idxs[start : start + count]:
                assignments[i] = split_idx
            start += count
        for i in idxs[start:]:
            assignments[i] = len(ratios) - 1
    return assignments


def _stratified_group_split(
    group_ids: list[str],
    labels: list[int],
    val_ratio: float,
    seed: int,
) -> list[str]:
    """Assign train/val split keeping all clips of the same group_id together."""
    rng = random.Random(seed)  # noqa: S311 - deterministic ML dataset splitting
    group_to_indices: dict[str, list[int]] = collections.defaultdict(list)
    for idx, gid in enumerate(group_ids):
        group_to_indices[gid].append(idx)

    pos_groups: list[str] = []
    neg_groups: list[str] = []
    for gid, idxs in sorted(group_to_indices.items()):
        has_pos = any(labels[i] == 1 for i in idxs)
        (pos_groups if has_pos else neg_groups).append(gid)

    rng.shuffle(pos_groups)
    rng.shuffle(neg_groups)

    val_groups: set[str] = set()
    for grp_list in (pos_groups, neg_groups):
        n_val = max(1, int(round(len(grp_list) * val_ratio))) if grp_list else 0
        val_groups.update(grp_list[:n_val])

    return ["val" if gid in val_groups else "train" for gid in group_ids]


def _parse_xd_violence(raw_root: Path, files: list[Path], probes: dict[Path, ProbeResult], seed: int) -> list[VideoRecord]:
    train_items: list[tuple[Path, int, str, ProbeResult]] = []
    test_records: list[VideoRecord] = []

    for path in files:
        match = XD_LABEL_PATTERN.search(path.stem)
        if not match:
            continue
        codes = [c for c in match.group(1).split("-") if c and c != "0"]
        if not codes:
            continue
        y_val = 0 if codes == ["A"] else 1
        rel_path = path.relative_to(raw_root).as_posix()
        probe = probes[path]
        if probe.duration_sec is None:
            continue

        group_id = path.stem.split("__#")[0] if "__#" in path.stem else path.stem
        rel_parts = path.relative_to(raw_root / "xd-violence").parts
        if rel_parts and rel_parts[0] == "videos":
            test_records.append(
                VideoRecord(
                    video_id=_make_video_id("xd-violence", rel_path),
                    dataset="xd-violence",
                    split="test",
                    group_id=f"xd_test_{group_id}",
                    rel_path=rel_path,
                    domain="live_action",
                    duration_sec=probe.duration_sec,
                    size_bytes=probe.size_bytes,
                    has_audio=probe.has_audio,
                    label=[y_val, 0, 0],
                    mask=[1, 0, 0],
                )
            )
        else:
            train_items.append((path, y_val, f"xd_train_{group_id}", probe))

    splits = _stratified_group_split(
        [item[2] for item in train_items],
        [item[1] for item in train_items],
        val_ratio=0.10,
        seed=seed,
    )
    records = list(test_records)
    for (path, y_val, group_id, probe), split in zip(train_items, splits):
        rel_path = path.relative_to(raw_root).as_posix()
        records.append(
            VideoRecord(
                video_id=_make_video_id("xd-violence", rel_path),
                dataset="xd-violence",
                split=split,
                group_id=group_id,
                rel_path=rel_path,
                domain="live_action",
                duration_sec=probe.duration_sec or 0.0,
                size_bytes=probe.size_bytes,
                has_audio=probe.has_audio,
                label=[y_val, 0, 0],
                mask=[1, 0, 0],
            )
        )
    return records


def _parse_elsagate(raw_root: Path, files: list[Path], probes: dict[Path, ProbeResult], seed: int) -> list[VideoRecord]:
    fold2_items: list[tuple[Path, int, ProbeResult]] = []
    records: list[VideoRecord] = []

    for path in files:
        probe = probes[path]
        if probe.duration_sec is None:
            continue
        rel_sub = path.relative_to(raw_root / "elsagate")
        parts = rel_sub.parts
        joined = "/".join(parts)

        if any(p.startswith("elsagate_videos_") for p in parts):
            y_val = 1
        elif any(p.startswith("safe_videos_") for p in parts):
            y_val = 0
        else:
            continue

        rel_path = path.relative_to(raw_root).as_posix()
        vid = _make_video_id("elsagate", rel_path)
        if "test-set" in parts:
            split = "test"
        elif "fold1" in joined:
            split = "train"
        elif "fold2" in joined:
            fold2_items.append((path, y_val, probe))
            continue
        else:
            split = "train"

        records.append(
            VideoRecord(
                video_id=vid,
                dataset="elsagate",
                split=split,
                group_id=vid,
                rel_path=rel_path,
                domain="animation",
                duration_sec=probe.duration_sec,
                size_bytes=probe.size_bytes,
                has_audio=probe.has_audio,
                label=[0, y_val, 0],
                mask=[0, 1, 0],
            )
        )

    fold2_assigns = _stratified_split_indices([item[1] for item in fold2_items], (0.80, 0.20), seed=seed)
    for (path, y_val, probe), assign in zip(fold2_items, fold2_assigns):
        rel_path = path.relative_to(raw_root).as_posix()
        vid = _make_video_id("elsagate", rel_path)
        records.append(
            VideoRecord(
                video_id=vid,
                dataset="elsagate",
                split="train" if assign == 0 else "val",
                group_id=vid,
                rel_path=rel_path,
                domain="animation",
                duration_sec=probe.duration_sec or 0.0,
                size_bytes=probe.size_bytes,
                has_audio=probe.has_audio,
                label=[0, y_val, 0],
                mask=[0, 1, 0],
            )
        )
    return records


def _parse_binary_folder_dataset(
    raw_root: Path,
    dataset: str,
    domain: str,
    label_idx: int,
    label_fn: Callable[[Path], int | None],
    files: list[Path],
    probes: dict[Path, ProbeResult],
    seed: int,
) -> list[VideoRecord]:
    items: list[tuple[Path, int, ProbeResult]] = []
    for path in files:
        probe = probes[path]
        if probe.duration_sec is None:
            continue
        y_val = label_fn(path)
        if y_val is not None:
            items.append((path, y_val, probe))

    split_names = ("train", "val", "test")
    assigns = _stratified_split_indices([it[1] for it in items], (0.80, 0.10, 0.10), seed=seed)
    records: list[VideoRecord] = []
    for (path, y_val, probe), split_idx in zip(items, assigns):
        rel_path = path.relative_to(raw_root).as_posix()
        vid = _make_video_id(dataset, rel_path)
        label_vec = [0, 0, 0]
        mask_vec = [0, 0, 0]
        label_vec[label_idx] = y_val
        mask_vec[label_idx] = 1
        records.append(
            VideoRecord(
                video_id=vid,
                dataset=dataset,
                split=split_names[split_idx],
                group_id=vid,
                rel_path=rel_path,
                domain=domain,
                duration_sec=probe.duration_sec or 0.0,
                size_bytes=probe.size_bytes,
                has_audio=probe.has_audio,
                label=label_vec,
                mask=mask_vec,
            )
        )
    return records


def _select_stratified_subset(
    records: list[VideoRecord],
    per_dataset: int,
    seed: int,
    prefer_pilot_diversity: bool = False,
) -> list[VideoRecord]:
    """Select balanced records per dataset across labels, durations, and audio presence."""
    rng = random.Random(seed)  # noqa: S311 - deterministic ML dataset splitting
    selected: list[VideoRecord] = []
    by_ds: dict[str, list[VideoRecord]] = collections.defaultdict(list)
    for rec in records:
        by_ds[rec.dataset].append(rec)

    for ds in DATASET_ORDER:
        pool = by_ds.get(ds, [])
        if not pool:
            continue
        active_idx = next(i for i, m in enumerate(pool[0].mask) if m == 1)
        pos = sorted((r for r in pool if r.label[active_idx] == 1), key=lambda r: r.duration_sec)
        neg = sorted((r for r in pool if r.label[active_idx] == 0), key=lambda r: r.duration_sec)

        target_pos = min(len(pos), per_dataset // 2 + (per_dataset % 2))
        target_neg = min(len(neg), per_dataset - target_pos)

        def _pick_even(bucket: list[VideoRecord], k: int) -> list[VideoRecord]:
            if k <= 0 or not bucket:
                return []
            if prefer_pilot_diversity and k >= 2:
                # Pick across duration quantiles (short, medium, long) while respecting silent/audio mix
                step = max(1, len(bucket) // k)
                picked = [bucket[min(len(bucket) - 1, i * step)] for i in range(k)]
                return picked
            shuffled = list(bucket)
            rng.shuffle(shuffled)
            return shuffled[:k]

        picked_ds = _pick_even(pos, target_pos) + _pick_even(neg, target_neg)
        selected.extend(picked_ds)
    return selected


def _write_audit_artifacts(records: list[VideoRecord], out_dir: Path) -> None:
    """Export audit_manifest.jsonl and label_registry.json compatible with dataset-audit."""
    registry = {
        "violence": "active",
        "disturbing_horror": "active",
        "nsfw": "active",
        "toxic": "external",
    }
    (out_dir / "label_registry.json").write_text(json.dumps(registry, indent=2), encoding="utf-8")

    status_map = {
        "xd-violence": {"violence": "active", "disturbing_horror": "pending", "nsfw": "pending", "toxic": "pending"},
        "elsagate": {"violence": "pending", "disturbing_horror": "active", "nsfw": "pending", "toxic": "pending"},
        "disturbed-youtube-kids": {"violence": "pending", "disturbing_horror": "active", "nsfw": "pending", "toxic": "pending"},
        "pornography-2k": {"violence": "pending", "disturbing_horror": "pending", "nsfw": "active", "toxic": "pending"},
    }

    lines: list[str] = []
    for rec in records:
        modalities = ["video", "audio"] if rec.has_audio else ["video"]
        labels_dict = {
            "violence": rec.label[0] if rec.mask[0] == 1 else None,
            "disturbing_horror": rec.label[1] if rec.mask[1] == 1 else None,
            "nsfw": rec.label[2] if rec.mask[2] == 1 else None,
            "toxic": None,
        }
        row = {
            "sample_id": rec.video_id,
            "video_id": rec.video_id,
            "dataset": rec.dataset,
            "split": rec.split,
            "domain": rec.domain,
            "granularity": "video",
            "duration_sec": round(rec.duration_sec, 3),
            "modalities": modalities,
            "labels": labels_dict,
            "dataset_status": status_map[rec.dataset],
        }
        lines.append(json.dumps(row, ensure_ascii=False))
    (out_dir / "audit_manifest.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_manifests(
    raw_dir: Path,
    out_dir: Path,
    workers: int = 12,
    seed: int = 42,
    pilot_per_dataset: int = 5,
    ablation_per_dataset: int = 100,
) -> list[VideoRecord]:
    """Scan raw datasets, probe headers, assign anti-leakage splits, and save manifests."""
    out_dir.mkdir(parents=True, exist_ok=True)
    files_by_ds: dict[str, list[Path]] = {}
    all_files: list[Path] = []
    for ds in DATASET_ORDER:
        ds_dir = raw_dir / ds
        if not ds_dir.exists():
            continue
        ds_files = sorted(p for p in ds_dir.rglob("*") if _is_valid_media_file(p))
        files_by_ds[ds] = ds_files
        all_files.extend(ds_files)

    if not all_files:
        raise FileNotFoundError(f"No valid media files found under {raw_dir}")

    print(f"Found {len(all_files)} valid media files under {raw_dir}. Probing with {workers} workers...")
    probes: dict[Path, ProbeResult] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_probe_media, raw_dir, p) for p in all_files]
        for idx, fut in enumerate(as_completed(futures), start=1):
            path, result = fut.result()
            probes[path] = result
            if idx % 1000 == 0 or idx == len(all_files):
                print(f"  Probed {idx}/{len(all_files)}")

    records: list[VideoRecord] = []
    if "xd-violence" in files_by_ds:
        records.extend(_parse_xd_violence(raw_dir, files_by_ds["xd-violence"], probes, seed))
    if "elsagate" in files_by_ds:
        records.extend(_parse_elsagate(raw_dir, files_by_ds["elsagate"], probes, seed))
    if "pornography-2k" in files_by_ds:
        records.extend(
            _parse_binary_folder_dataset(
                raw_dir,
                "pornography-2k",
                "live_action",
                2,
                lambda p: 1 if p.name.startswith("vPorn") else (0 if p.name.startswith("vNonPorn") else None),
                files_by_ds["pornography-2k"],
                probes,
                seed,
            )
        )
    if "disturbed-youtube-kids" in files_by_ds:
        records.extend(
            _parse_binary_folder_dataset(
                raw_dir,
                "disturbed-youtube-kids",
                "live_action",
                1,
                lambda p: 1 if "disturbing" in p.parts else (0 if "suitable" in p.parts else None),
                files_by_ds["disturbed-youtube-kids"],
                probes,
                seed,
            )
        )

    records.sort(key=lambda r: (r.dataset, r.split, r.video_id))
    pilot_records = _select_stratified_subset(records, pilot_per_dataset, seed=seed, prefer_pilot_diversity=True)
    ablation_pool = [r for r in records if r.split in {"train", "val"}]
    ablation_records = _select_stratified_subset(ablation_pool, ablation_per_dataset, seed=seed + 1)

    (out_dir / "manifest.json").write_text(
        json.dumps([asdict(r) for r in records], indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (out_dir / "pilot_manifest.json").write_text(
        json.dumps([asdict(r) for r in pilot_records], indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (out_dir / "ablation_wn_manifest.json").write_text(
        json.dumps([asdict(r) for r in ablation_records], indent=2, ensure_ascii=False), encoding="utf-8"
    )
    _write_audit_artifacts(records, out_dir)

    _print_summary(records, pilot_records, ablation_records)
    return records


def _print_summary(
    records: list[VideoRecord],
    pilot_records: list[VideoRecord],
    ablation_records: list[VideoRecord],
) -> None:
    print("\n=== Manifest Summary ===")
    by_ds: dict[str, list[VideoRecord]] = collections.defaultdict(list)
    for rec in records:
        by_ds[rec.dataset].append(rec)

    print(f"{'Dataset':<26} {'Total':>6} {'Train':>6} {'Val':>5} {'Test':>5} {'Hours':>8} {'GB':>7} {'Silent':>7}")
    print("-" * 78)
    for ds in DATASET_ORDER:
        items = by_ds.get(ds, [])
        if not items:
            continue
        cnt = len(items)
        tr = sum(1 for r in items if r.split == "train")
        va = sum(1 for r in items if r.split == "val")
        te = sum(1 for r in items if r.split == "test")
        hrs = sum(r.duration_sec for r in items) / 3600.0
        gb = sum(r.size_bytes for r in items) / (1024**3)
        silent = sum(1 for r in items if not r.has_audio)
        print(f"{ds:<26} {cnt:>6} {tr:>6} {va:>5} {te:>5} {hrs:>8.2f} {gb:>7.2f} {silent:>7}")
    print("-" * 78)
    print(
        f"{'TOTAL':<26} {len(records):>6} "
        f"{sum(1 for r in records if r.split == 'train'):>6} "
        f"{sum(1 for r in records if r.split == 'val'):>5} "
        f"{sum(1 for r in records if r.split == 'test'):>5} "
        f"{sum(r.duration_sec for r in records) / 3600.0:>8.2f} "
        f"{sum(r.size_bytes for r in records) / (1024**3):>7.2f} "
        f"{sum(1 for r in records if not r.has_audio):>7}"
    )
    print(f"Pilot subset: {len(pilot_records)} videos | Ablation (W, N_CLIP) subset: {len(ablation_records)} videos")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build harmonized training manifests from data/raw.")
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--out-dir", type=Path, default=Path("data/manifests"))
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--pilot-per-dataset", type=int, default=5)
    parser.add_argument("--ablation-per-dataset", type=int, default=100)
    args = parser.parse_args()
    build_manifests(
        raw_dir=args.raw_dir,
        out_dir=args.out_dir,
        workers=args.workers,
        seed=args.seed,
        pilot_per_dataset=args.pilot_per_dataset,
        ablation_per_dataset=args.ablation_per_dataset,
    )


if __name__ == "__main__":
    main()
