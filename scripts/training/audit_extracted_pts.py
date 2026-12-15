"""Audit extracted .pt tensors (directory or .tar shards) for integrity and zero split leakage."""

from __future__ import annotations

import argparse
import collections
import io
import json
import tarfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import torch

from scripts.training import FEATURE_DIM, LABEL_NAMES, NUM_CLASSES

OFFICIAL_DATASETS: tuple[str, ...] = (
    "disturbed-youtube-kids",
    "elsagate",
    "pornography-2k",
    "xd-violence",
)
EXCLUDED_TOP_DIRS: frozenset[str] = frozenset({"pilot", "ablation_pts"})


@dataclass
class AuditSummary:
    """Aggregated integrity and leakage statistics for extracted .pt features."""

    total_files: int = 0
    total_windows: int = 0
    errors: list[str] = field(default_factory=list)
    leakage_groups: list[str] = field(default_factory=list)
    dataset_counts: dict[str, int] = field(default_factory=dict)
    split_counts: dict[str, int] = field(default_factory=dict)
    silent_window_ratio_by_dataset: dict[str, float] = field(default_factory=dict)
    label_positive_counts: dict[str, int] = field(default_factory=dict)
    label_valid_counts: dict[str, int] = field(default_factory=dict)
    window_secs: list[float] = field(default_factory=list)
    n_clips: list[int] = field(default_factory=list)


def _resolve_scan_roots(pt_root: Path, datasets: list[str] | None = None) -> list[Path]:
    if datasets:
        return [pt_root / d for d in datasets if (pt_root / d).exists()]
    official = [pt_root / d for d in OFFICIAL_DATASETS if (pt_root / d).is_dir()]
    return official if official else [pt_root]


def iter_extracted_samples(
    pt_root: Path,
    datasets: list[str] | None = None,
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield (sample_name, loaded_dict) safely from standalone .pt files and shard_*.tar archives."""
    scan_roots = _resolve_scan_roots(pt_root, datasets=datasets)
    for root in scan_roots:
        for pt_path in sorted(root.rglob("*.pt")):
            if set(pt_path.relative_to(root).parts[:-1]) & EXCLUDED_TOP_DIRS:
                continue
            payload = torch.load(pt_path, map_location="cpu", weights_only=True)
            yield pt_path.stem, payload

        for tar_path in sorted(root.rglob("*.tar")):
            if set(tar_path.relative_to(root).parts[:-1]) & EXCLUDED_TOP_DIRS:
                continue
            with tarfile.open(tar_path, "r") as tf:
                for member in tf.getmembers():
                    if not member.isfile() or not member.name.endswith(".pt"):
                        continue
                    fh = tf.extractfile(member)
                    if fh is None:
                        continue
                    buf = io.BytesIO(fh.read())
                    payload = torch.load(buf, map_location="cpu", weights_only=True)
                    yield Path(member.name).stem, payload


def _validate_sample_schema(name: str, data: dict[str, Any]) -> str | None:
    required = {"V_dyn", "V_stat", "A", "audio_valid", "label", "mask", "meta"}
    missing = required - set(data.keys())
    if missing:
        return f"{name}: missing keys {sorted(missing)}"

    v_dyn = data["V_dyn"]
    v_stat = data["V_stat"]
    audio = data["A"]
    audio_valid = data["audio_valid"]
    label = data["label"]
    mask = data["mask"]

    if v_dyn.ndim != 2 or v_dyn.shape[1] != FEATURE_DIM or v_dyn.shape[0] < 1:
        return f"{name}: invalid V_dyn shape {tuple(v_dyn.shape)}"
    t_len = v_dyn.shape[0]
    if tuple(v_stat.shape) != (t_len, FEATURE_DIM):
        return f"{name}: V_stat shape {tuple(v_stat.shape)} != ({t_len}, {FEATURE_DIM})"
    if tuple(audio.shape) != (t_len, FEATURE_DIM):
        return f"{name}: A shape {tuple(audio.shape)} != ({t_len}, {FEATURE_DIM})"
    if tuple(audio_valid.shape) != (t_len,):
        return f"{name}: audio_valid shape {tuple(audio_valid.shape)} != ({t_len},)"
    if tuple(label.shape) != (NUM_CLASSES,) or tuple(mask.shape) != (NUM_CLASSES,):
        return f"{name}: label/mask shape invalid"
    if not (torch.isfinite(v_dyn).all() and torch.isfinite(v_stat).all() and torch.isfinite(audio).all()):
        return f"{name}: contains NaN or Inf"
    if float(mask.sum().item()) <= 0.0:
        return f"{name}: all-zero mask"
    return None


def audit_pt_directory(
    pt_root: Path,
    manifest_path: Path | None = None,
    datasets: list[str] | None = None,
) -> AuditSummary:
    """Validate all .pt features under pt_root and check split/group leakage."""
    summary = AuditSummary()
    ds_counts: collections.Counter[str] = collections.Counter()
    split_counts: collections.Counter[str] = collections.Counter()
    ds_total_win: collections.Counter[str] = collections.Counter()
    ds_silent_win: collections.Counter[str] = collections.Counter()
    pos_counts: collections.Counter[str] = collections.Counter()
    valid_counts: collections.Counter[str] = collections.Counter()

    seen_ids: set[str] = set()
    group_splits: dict[str, set[str]] = collections.defaultdict(set)
    win_secs: set[float] = set()
    n_clips: set[int] = set()

    for sample_name, data in iter_extracted_samples(pt_root, datasets=datasets):
        err = _validate_sample_schema(sample_name, data)
        if err is not None:
            summary.errors.append(err)
            continue

        meta = data["meta"]
        if "window_sec" in meta:
            win_secs.add(round(float(meta["window_sec"]), 4))
        if "n_clip" in meta:
            n_clips.add(int(meta["n_clip"]))
        vid = str(meta.get("video_id", sample_name))
        ds = str(meta.get("dataset", "unknown"))
        split = str(meta.get("split", "unknown"))
        gid = str(meta.get("group_id", vid))

        if vid in seen_ids:
            summary.errors.append(f"Duplicate video_id: {vid}")
        seen_ids.add(vid)
        group_splits[gid].add(split)

        t_len = int(data["V_dyn"].shape[0])
        summary.total_files += 1
        summary.total_windows += t_len
        ds_counts[ds] += 1
        split_counts[split] += 1
        ds_total_win[ds] += t_len
        ds_silent_win[ds] += int((~data["audio_valid"].bool()).sum().item())

        lbl = data["label"]
        msk = data["mask"]
        for c_idx, cname in enumerate(LABEL_NAMES):
            if float(msk[c_idx].item()) > 0.5:
                valid_counts[cname] += 1
                if float(lbl[c_idx].item()) > 0.5:
                    pos_counts[cname] += 1

    for gid, splits in sorted(group_splits.items()):
        # Ignore xd_test_ vs xd_train_ which already have distinct prefixes; any shared group across splits fails.
        if len(splits) > 1:
            summary.leakage_groups.append(f"{gid}: {sorted(splits)}")

    if manifest_path is not None and manifest_path.exists():
        expected = {row["video_id"] for row in json.loads(manifest_path.read_text(encoding="utf-8"))}
        missing = sorted(expected - seen_ids)
        if missing:
            summary.errors.append(f"Missing {len(missing)} videos from manifest (sample: {missing[:5]})")

    summary.dataset_counts = dict(sorted(ds_counts.items()))
    summary.split_counts = dict(sorted(split_counts.items()))
    summary.silent_window_ratio_by_dataset = {
        ds: round(ds_silent_win[ds] / max(1, ds_total_win[ds]), 4) for ds in sorted(ds_total_win)
    }
    summary.label_positive_counts = {name: pos_counts[name] for name in LABEL_NAMES}
    summary.label_valid_counts = {name: valid_counts[name] for name in LABEL_NAMES}
    summary.window_secs = sorted(win_secs)
    summary.n_clips = sorted(n_clips)
    if len(win_secs) > 1:
        summary.errors.append(f"Mixed window_sec detected: {summary.window_secs}")
    if len(n_clips) > 1:
        summary.errors.append(f"Mixed n_clip detected: {summary.n_clips}")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit extracted .pt tensors and shard archives.")
    parser.add_argument("--pt-dir", type=Path, required=True)
    parser.add_argument("--datasets", nargs="*", default=None)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--out-json", type=Path, default=None)
    args = parser.parse_args()

    summary = audit_pt_directory(args.pt_dir, manifest_path=args.manifest, datasets=args.datasets)
    report = {
        "total_files": summary.total_files,
        "total_windows": summary.total_windows,
        "window_secs": summary.window_secs,
        "n_clips": summary.n_clips,
        "dataset_counts": summary.dataset_counts,
        "split_counts": summary.split_counts,
        "silent_window_ratio_by_dataset": summary.silent_window_ratio_by_dataset,
        "label_valid_counts": summary.label_valid_counts,
        "label_positive_counts": summary.label_positive_counts,
        "leakage_groups": summary.leakage_groups,
        "errors": summary.errors,
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if args.out_json is not None:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    if summary.errors or summary.leakage_groups:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
