"""Score candidate Hard Negatives with v2 checkpoint and select balanced top-K per group."""

from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import torch
from safetensors.torch import load_file
from torch.utils.data import DataLoader

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.training.causal_fusion_model import CausalMultimodalClassifier, ModelConfig  # noqa: E402
from scripts.training.train_fusion import (
    ExtractedFeatureDataset,
    LengthBucketBatchSampler,
    _discover_and_index_samples,
    _sigmoid_np,
    collate_variable_length,
    collect_predictions,
    prepare_local_pt_cache,
)


def _parse_hn_group_id(group_id: str) -> tuple[str, str, str]:
    """Parse 'hn3__<group>__<creator_key>__<yt_id>' emitted by crawl_hard_negatives.py."""
    parts = group_id.split("__")
    if len(parts) >= 4 and parts[0] == "hn3":
        return parts[1], parts[2], "__".join(parts[3:])
    return "unknown", "unknown", group_id


def select_hard_negatives(
    scored_rows: list[dict[str, Any]],
    top_k_per_group: int = 45,
    min_per_group: int = 35,
    min_prob: float = 0.10,
    fallback_min_prob: float = 0.05,
    max_per_channel: int = 10,
    exclude_ids: set[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Select group-balanced Hard Negatives with creator cap and soft per-group fallback."""
    excluded = exclude_ids or set()
    by_group: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for row in scored_rows:
        if str(row["video_id"]) in excluded or str(row.get("yt_id", "")) in excluded:
            continue
        by_group[str(row["group"])].append(row)

    selected: list[dict[str, Any]] = []
    channel_counts: collections.Counter[str] = collections.Counter()
    group_stats: dict[str, dict[str, Any]] = {}

    for group_name in sorted(by_group.keys()):
        pool = sorted(by_group[group_name], key=lambda r: float(r["vid_p"]), reverse=True)
        ge_primary = sum(1 for r in pool if float(r["vid_p"]) >= min_prob)
        ge_fallback = sum(1 for r in pool if float(r["vid_p"]) >= fallback_min_prob)

        picked_group: list[dict[str, Any]] = []
        picked_ids: set[str] = set()

        # Pass 1: primary threshold >= min_prob up to top_k_per_group
        for row in pool:
            if len(picked_group) >= top_k_per_group:
                break
            if float(row["vid_p"]) < min_prob:
                continue
            ckey = str(row["creator_key"])
            if channel_counts[ckey] >= max_per_channel:
                continue
            picked_group.append({**row, "tier": "primary"})
            picked_ids.add(str(row["video_id"]))
            channel_counts[ckey] += 1

        # Pass 2: soft fallback to [fallback_min_prob, min_prob) if group has fewer than min_per_group
        used_fallback = False
        if len(picked_group) < min_per_group and fallback_min_prob < min_prob:
            for row in pool:
                if len(picked_group) >= min_per_group:
                    break
                vid = str(row["video_id"])
                if vid in picked_ids or float(row["vid_p"]) < fallback_min_prob:
                    continue
                ckey = str(row["creator_key"])
                if channel_counts[ckey] >= max_per_channel:
                    continue
                picked_group.append({**row, "tier": "fallback"})
                picked_ids.add(vid)
                channel_counts[ckey] += 1
                used_fallback = True

        selected.extend(picked_group)
        group_stats[group_name] = {
            "total_scored": len(pool),
            "ge_min_prob": ge_primary,
            "ge_fallback_min_prob": ge_fallback,
            "selected": len(picked_group),
            "used_fallback": used_fallback,
            "below_min_per_group": len(picked_group) < min_per_group,
        }

    selected.sort(key=lambda r: float(r["vid_p"]), reverse=True)
    return selected, group_stats


def run_mining(args: argparse.Namespace) -> dict[str, Any]:
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    pt_roots = prepare_local_pt_cache(args.pt_dir, args.cache_dir)
    records = _discover_and_index_samples(pt_roots, cache_dir=args.cache_dir)

    cfg_path = args.checkpoint.parent / "model_config.json"
    if cfg_path.exists():
        cfg_data = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg = ModelConfig(**{k: v for k, v in cfg_data.items() if k in ModelConfig.__dataclass_fields__})
    else:
        cfg = ModelConfig()

    model = CausalMultimodalClassifier(cfg).to(device)
    model.load_state_dict(load_file(str(args.checkpoint), device=str(device)))

    cal = json.loads(args.calibration.read_text(encoding="utf-8"))
    temp_dist = float(cal["temperature"]["disturbing"])

    ds = ExtractedFeatureDataset(records, in_memory=False)
    sampler = LengthBucketBatchSampler([r.length for r in records], batch_size=args.batch_size, shuffle=False)
    loader = DataLoader(ds, batch_sampler=sampler, collate_fn=collate_variable_length, num_workers=2)
    preds = collect_predictions(model, loader, device, mil_q=args.mil_q)

    manifest_meta: dict[str, dict[str, Any]] = {}
    if args.manifest is not None and args.manifest.exists():
        for row in json.loads(args.manifest.read_text(encoding="utf-8")):
            manifest_meta[str(row["video_id"])] = row

    vid_probs = _sigmoid_np(preds["video_logits"][:, 1] / temp_dist)
    scored_rows: list[dict[str, Any]] = []
    for i, meta in enumerate(preds["metas"]):
        vid = str(meta.get("video_id", f"idx_{i}"))
        gid = str(meta.get("group_id", vid))
        parsed_group, parsed_ckey, parsed_yt = _parse_hn_group_id(gid)
        m_extra = manifest_meta.get(vid, {})
        group_name = str(m_extra.get("hn_group") or parsed_group)
        ckey = str(m_extra.get("creator_key") or parsed_ckey)
        yt_id = str(m_extra.get("yt_id") or parsed_yt)
        win_probs = _sigmoid_np(preds["window_logits"][i][:, 1] / temp_dist)
        scored_rows.append(
            {
                "video_id": vid,
                "yt_id": yt_id,
                "group": group_name,
                "creator_key": ckey,
                "title": str(m_extra.get("title") or ""),
                "channel": str(m_extra.get("channel") or ""),
                "url": f"https://www.youtube.com/watch?v={yt_id}" if yt_id else "",
                "num_windows": int(win_probs.shape[0]),
                "vid_p": round(float(vid_probs[i]), 4),
                "max_wp": round(float(win_probs.max()), 4),
                "mean_wp": round(float(win_probs.mean()), 4),
            }
        )

    exclude_set = set(args.exclude_ids or ())
    selected, group_stats = select_hard_negatives(
        scored_rows,
        top_k_per_group=args.top_k_per_group,
        min_per_group=args.min_per_group,
        min_prob=args.min_prob,
        fallback_min_prob=args.fallback_min_prob,
        max_per_channel=args.max_per_channel,
        exclude_ids=exclude_set,
    )

    args.out_dir.mkdir(parents=True, exist_ok=True)
    selected_ids = [r["video_id"] for r in selected]
    (args.out_dir / "selected_ids.json").write_text(
        json.dumps(selected_ids, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    unique_creators = len({str(r["creator_key"]) for r in selected})
    report = {
        "total_candidates_scored": len(scored_rows),
        "total_selected": len(selected),
        "unique_creators": unique_creators,
        "min_prob": args.min_prob,
        "fallback_min_prob": args.fallback_min_prob,
        "max_per_channel": args.max_per_channel,
        "group_stats": group_stats,
        "selected": selected,
    }
    (args.out_dir / "mining_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(
        f"=== HARD-NEGATIVE MINING REPORT (scored={len(scored_rows)}, "
        f"selected={len(selected)}, unique_creators={unique_creators}) ==="
    )
    print("Group breakdown:")
    for gname, st in group_stats.items():
        warn = " [WARN: < min_per_group]" if st["below_min_per_group"] else ""
        fb = " [fallback used]" if st["used_fallback"] else ""
        print(
            f"  {gname:<22} | scored={st['total_scored']:>3} | >={args.min_prob:.2f}: {st['ge_min_prob']:>3} | "
            f">={args.fallback_min_prob:.2f}: {st['ge_fallback_min_prob']:>3} | selected={st['selected']:>3}{fb}{warn}"
        )

    print("\nTop 30 Selected Hard Negatives (Sanity Check Title/URL):")
    print("  video_id                     | group                 | vid_p  | max_wp | channel | title | url")
    for r in selected[:30]:
        print(
            f"  {r['video_id']:<28} | {r['group']:<21} | {r['vid_p']:.4f} | {r['max_wp']:.4f} | "
            f"{r['channel'][:18]:<18} | {r['title'][:40]} | {r['url']}"
        )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Mine Hard Negatives using v2 checkpoint.")
    parser.add_argument("--pt-dir", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, default=Path("/content/hn_pt_cache"))
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--calibration", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--top-k-per-group", type=int, default=45)
    parser.add_argument("--min-per-group", type=int, default=35)
    parser.add_argument("--min-prob", type=float, default=0.10)
    parser.add_argument("--fallback-min-prob", type=float, default=0.05)
    parser.add_argument("--max-per-channel", type=int, default=10)
    parser.add_argument("--exclude-ids", nargs="*", default=[])
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--mil-q", type=int, default=16)
    args = parser.parse_args()
    run_mining(args)


if __name__ == "__main__":
    main()
