"""3-Layer False-Negative Diagnostic for Elsagate (Layer 1: window stats, Layer 2: train cosine NN, Layer 3: local mp4 list)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import torch
from safetensors.torch import load_file
from torch.utils.data import DataLoader

from scripts.training.causal_fusion_model import CausalMultimodalClassifier, ModelConfig
from scripts.training.train_fusion import (
    ExtractedFeatureDataset,
    LengthBucketBatchSampler,
    _discover_and_index_samples,
    _sigmoid_np,
    collate_variable_length,
    collect_predictions,
    prepare_local_pt_cache,
)


def _l2_normalize_rows(x: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(x, axis=1, keepdims=True)
    return x / np.maximum(norms, 1e-8)


def _max_cosine_similarity(query: np.ndarray, ref: np.ndarray, top_k: int = 5) -> np.ndarray:
    """Return mean of top-k cosine similarities from each query row to ref rows."""
    if len(query) == 0 or len(ref) == 0:
        return np.zeros((len(query),), dtype=np.float32)
    q_norm = _l2_normalize_rows(query.astype(np.float32))
    r_norm = _l2_normalize_rows(ref.astype(np.float32))
    sim = q_norm @ r_norm.T
    k = min(top_k, sim.shape[1])
    top_vals = np.partition(sim, -k, axis=1)[:, -k:]
    return top_vals.mean(axis=1)


def _extract_contiguous_runs(indices: np.ndarray, window_sec: float) -> list[dict[str, Any]]:
    """Group sorted window indices into contiguous runs with start/end timestamps."""
    if len(indices) == 0:
        return []
    runs: list[dict[str, Any]] = []
    start = int(indices[0])
    prev = start
    for raw_idx in indices[1:]:
        idx = int(raw_idx)
        if idx == prev + 1:
            prev = idx
            continue
        runs.append(
            {
                "t_start": start,
                "t_end": prev,
                "len": prev - start + 1,
                "time_sec": f"{start * window_sec:.0f}s-{(prev + 1) * window_sec:.0f}s",
            }
        )
        start = idx
        prev = idx
    runs.append(
        {
            "t_start": start,
            "t_end": prev,
            "len": prev - start + 1,
            "time_sec": f"{start * window_sec:.0f}s-{(prev + 1) * window_sec:.0f}s",
        }
    )
    return runs


def run_diagnostic(args: argparse.Namespace) -> dict[str, Any]:
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    pt_roots = prepare_local_pt_cache(args.pt_dir, args.cache_dir, datasets=[args.dataset])
    all_records = _discover_and_index_samples(pt_roots, cache_dir=args.cache_dir)

    train_pos_recs = [
        r for r in all_records
        if str(r.meta.get("split", "")) == "train"
        and str(r.meta.get("dataset", "")) == args.dataset
        and float(r.label[1]) > 0.5
    ]
    test_recs = [
        r for r in all_records
        if str(r.meta.get("split", "")) == "test"
        and str(r.meta.get("dataset", "")) == args.dataset
    ]
    if not test_recs:
        raise ValueError(f"No test records found for dataset={args.dataset}")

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

    def _run_split(recs: list[Any]) -> dict[str, Any]:
        ds = ExtractedFeatureDataset(recs, in_memory=False)
        sampler = LengthBucketBatchSampler([r.length for r in recs], batch_size=args.batch_size, shuffle=False)
        loader = DataLoader(ds, batch_sampler=sampler, collate_fn=collate_variable_length, num_workers=2)
        return collect_predictions(model, loader, device, mil_q=args.mil_q)

    test_preds = _run_split(test_recs)
    train_preds = _run_split(train_pos_recs) if train_pos_recs else None

    # Optional manifest mapping video_id -> rel_path for local mp4 inspection
    rel_map: dict[str, str] = {}
    if args.manifest is not None and args.manifest.exists():
        for row in json.loads(args.manifest.read_text(encoding="utf-8")):
            rel_map[str(row["video_id"])] = str(row["rel_path"])

    # Compute audio silent ratio per test record via audio_valid in .pt metadata or length
    rec_by_vid = {str(r.meta.get("video_id", r.path.stem)): r for r in test_recs}

    vid_probs = _sigmoid_np(test_preds["video_logits"][:, 1] / temp_dist)
    y_true = test_preds["labels"][:, 1]
    raw_test = test_preds["raw_pooled_features"]
    raw_train_pos = train_preds["raw_pooled_features"] if train_preds is not None else np.zeros((0, raw_test.shape[1]))

    nn_sim_all = _max_cosine_similarity(raw_test, raw_train_pos, top_k=5)
    mode = getattr(args, "mode", "fn")

    flagged_rows: list[dict[str, Any]] = []
    flagged_sims: list[float] = []
    ref_sims: list[float] = []

    for i, meta in enumerate(test_preds["metas"]):
        y_i = float(y_true[i])
        p_vid = float(vid_probs[i])
        sim_i = float(nn_sim_all[i])

        if mode == "fn":
            if y_i < 0.5:
                continue
            is_flagged = p_vid < args.prob_threshold
        else:  # mode == "fp"
            if y_i >= 0.5:
                continue
            is_flagged = p_vid >= args.prob_threshold

        if not is_flagged:
            ref_sims.append(sim_i)
            continue

        vid = str(meta.get("video_id", f"idx_{i}"))
        win_probs = _sigmoid_np(test_preds["window_logits"][i][:, 1] / temp_dist)
        w_sec = float(meta.get("window_sec", 2.0))
        hit_indices = np.where(win_probs >= args.prob_threshold)[0]
        runs = _extract_contiguous_runs(hit_indices, window_sec=w_sec)
        rec = rec_by_vid.get(vid)
        silent_ratio = 0.0
        if rec is not None:
            payload = torch.load(rec.path, map_location="cpu", weights_only=True)
            av = payload["audio_valid"].bool()
            silent_ratio = float((~av).float().mean().item()) if av.numel() > 0 else 0.0

        flagged_sims.append(sim_i)
        flagged_rows.append(
            {
                "video_id": vid,
                "rel_path": rel_map.get(vid, ""),
                "num_windows": int(win_probs.shape[0]),
                "video_prob": round(p_vid, 4),
                "mean_window_prob": round(float(win_probs.mean()), 4),
                "p90_window_prob": round(float(np.quantile(win_probs, 0.90)), 4),
                "max_window_prob": round(float(win_probs.max()), 4),
                "windows_ge_thr": int(hit_indices.shape[0]),
                "num_runs": len(runs),
                "max_consecutive_run": max((r["len"] for r in runs), default=0),
                "isolated_spikes": sum(1 for r in runs if r["len"] == 1),
                "trigger_runs": runs,
                "silent_ratio": round(silent_ratio, 4),
                "train_top5_cosine": round(sim_i, 4),
            }
        )

    flagged_rows.sort(key=lambda r: r["video_prob"], reverse=(mode == "fp"))

    total_target = int(np.sum(y_true > 0.5)) if mode == "fn" else int(np.sum(y_true < 0.5))
    diluted_count = sum(1 for r in flagged_rows if r["max_window_prob"] >= 0.30)
    spike_count = sum(
        1 for r in flagged_rows if r["max_window_prob"] >= args.prob_threshold and r["mean_window_prob"] < 0.30
    )
    ref_label = "tp" if mode == "fn" else "tn"
    summary = {
        "dataset": args.dataset,
        "mode": mode,
        "prob_threshold": args.prob_threshold,
        "total_target_samples": total_target,
        "flagged_count": len(flagged_rows),
        "fn_with_max_window_prob_ge_0_30_topk_diluted": diluted_count if mode == "fn" else None,
        "fp_spike_only_mean_lt_0_30": spike_count if mode == "fp" else None,
        "layer2_cosine_similarity_to_train_pos": {
            f"{mode}_mean": round(float(np.mean(flagged_sims)), 4) if flagged_sims else None,
            f"{mode}_median": round(float(np.median(flagged_sims)), 4) if flagged_sims else None,
            f"{mode}_p10": round(float(np.quantile(flagged_sims, 0.10)), 4) if flagged_sims else None,
            f"{ref_label}_mean": round(float(np.mean(ref_sims)), 4) if ref_sims else None,
            f"{ref_label}_median": round(float(np.median(ref_sims)), 4) if ref_sims else None,
            f"{ref_label}_p10": round(float(np.quantile(ref_sims, 0.10)), 4) if ref_sims else None,
        },
        "flagged_samples": flagged_rows,
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    op = "<" if mode == "fn" else ">="
    print(f"=== {args.dataset.upper()} {mode.upper()} AUDIT (prob {op} {args.prob_threshold}) ===")
    if mode == "fn":
        print(
            f"FN: {len(flagged_rows)} / {total_target} positives | "
            f"max_window_prob >= 0.30 (Top-K diluted): {diluted_count}"
        )
    else:
        print(
            f"FP: {len(flagged_rows)} / {total_target} negatives | "
            f"spike-only (mean_wp < 0.30): {spike_count}"
        )
    print("Layer 2 (Top-5 Cosine Similarity to Train Positives):", summary["layer2_cosine_similarity_to_train_pos"])
    print("\nTop 15 Flagged Samples (Layer 1 & 3):")
    print("  video_id                             |   T | vid_p  | mean_wp | max_wp | >=thr | runs | max_run | iso | cos_nn | rel_path")
    for r in flagged_rows[:15]:
        print(
            f"  {r['video_id']:<36} | {r['num_windows']:>3} | {r['video_prob']:.4f} | "
            f"{r['mean_window_prob']:.4f}  | {r['max_window_prob']:.4f} | {r['windows_ge_thr']:>5} | "
            f"{r['num_runs']:>4} | {r['max_consecutive_run']:>7} | {r['isolated_spikes']:>3} | "
            f"{r['train_top5_cosine']:.4f} | {r['rel_path']}"
        )
    if mode == "fp":
        print("\nContiguous Trigger Timestamps (first 8 runs per video):")
        for r in flagged_rows[:15]:
            run_str = ", ".join(
                f"t[{x['t_start']}..{x['t_end']}] ({x['time_sec']})"
                if x["t_start"] != x["t_end"]
                else f"t[{x['t_start']}] ({x['time_sec']})"
                for x in r["trigger_runs"][:8]
            )
            print(f"  {r['video_id']}: {run_str}")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="3-Layer False-Negative Diagnostic for Elsagate.")
    parser.add_argument("--pt-dir", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, default=Path("/content/pt_cache"))
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--calibration", type=Path, required=True)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--dataset", default="elsagate")
    parser.add_argument("--mode", choices=("fn", "fp"), default="fn")
    parser.add_argument("--prob-threshold", type=float, default=0.10)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--mil-q", type=int, default=16)
    args = parser.parse_args()
    run_diagnostic(args)


if __name__ == "__main__":
    main()
