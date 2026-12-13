"""Train Online Causal Multimodal Classifier with Top-K MIL, 2-level Masked BCE, Calibration, and Diagnostics."""

from __future__ import annotations

import argparse
import collections
import json
import random
import tarfile
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn as nn
from safetensors.torch import save_file
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, balanced_accuracy_score, f1_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from torch.utils.data import DataLoader, Dataset

from scripts.training import DEFAULT_WINDOW_SEC, FEATURE_DIM, LABEL_NAMES, NUM_CLASSES
from scripts.training.causal_fusion_model import (
    CausalMultimodalClassifier,
    ModelConfig,
    masked_bce_two_level,
    mil_topk_pooling,
    sparsity_loss,
    temporal_smoothness_loss,
)


def seed_everything(seed: int) -> None:
    """Set deterministic seeds across random, NumPy, and PyTorch."""
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def _seed_worker(worker_id: int) -> None:
    worker_seed = torch.initial_seed() % 2**32
    np.random.seed(worker_seed + worker_id)
    random.seed(worker_seed + worker_id)


def prepare_local_pt_cache(pt_dir: Path, cache_dir: Path | None) -> Path:
    """Extract shard_*.tar safely (filter='data') into local SSD cache_dir if needed."""
    tar_files = sorted(pt_dir.rglob("*.tar"))
    if not tar_files or cache_dir is None or cache_dir.resolve() == pt_dir.resolve():
        return pt_dir

    cache_dir.mkdir(parents=True, exist_ok=True)
    marker = cache_dir / ".extracted_shards.json"
    done_shards = set(json.loads(marker.read_text(encoding="utf-8"))) if marker.exists() else set()

    for tar_path in tar_files:
        key = str(tar_path.relative_to(pt_dir))
        if key in done_shards:
            continue
        with tarfile.open(tar_path, "r") as tf:
            tf.extractall(path=cache_dir, filter="data")
        done_shards.add(key)

    marker.write_text(json.dumps(sorted(done_shards), indent=2), encoding="utf-8")
    return cache_dir


class ExtractedFeatureDataset(Dataset[dict[str, Any]]):
    """Dataset loading pre-extracted .pt files with weights_only=True."""

    def __init__(self, pt_paths: list[Path]) -> None:
        self.samples: list[dict[str, Any]] = []
        for path in pt_paths:
            payload = torch.load(path, map_location="cpu", weights_only=True)
            self.samples.append(payload)

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, idx: int) -> dict[str, Any]:
        return self.samples[idx]


def collate_variable_length(batch: list[dict[str, Any]]) -> dict[str, Any]:
    """Pad variable-T window sequences in a batch and build seq_mask + lengths."""
    bsz = len(batch)
    max_t = max(int(item["V_dyn"].shape[0]) for item in batch)

    v_dyn = torch.zeros((bsz, max_t, FEATURE_DIM), dtype=torch.float32)
    v_stat = torch.zeros((bsz, max_t, FEATURE_DIM), dtype=torch.float32)
    audio = torch.zeros((bsz, max_t, FEATURE_DIM), dtype=torch.float32)
    seq_mask = torch.zeros((bsz, max_t), dtype=torch.bool)
    audio_valid = torch.zeros((bsz, max_t), dtype=torch.bool)
    labels = torch.zeros((bsz, NUM_CLASSES), dtype=torch.float32)
    masks = torch.zeros((bsz, NUM_CLASSES), dtype=torch.float32)
    lengths = torch.zeros((bsz,), dtype=torch.long)
    metas: list[dict[str, Any]] = []

    for i, item in enumerate(batch):
        t_i = int(item["V_dyn"].shape[0])
        v_dyn[i, :t_i] = item["V_dyn"].float()
        v_stat[i, :t_i] = item["V_stat"].float()
        audio[i, :t_i] = item["A"].float()
        seq_mask[i, :t_i] = True
        audio_valid[i, :t_i] = item["audio_valid"].bool()
        labels[i] = item["label"].float()
        masks[i] = item["mask"].float()
        lengths[i] = t_i
        metas.append(dict(item.get("meta", {})))

    return {
        "v_dyn": v_dyn,
        "v_stat": v_stat,
        "audio": audio,
        "seq_mask": seq_mask,
        "audio_valid": audio_valid,
        "label": labels,
        "mask": masks,
        "lengths": lengths,
        "meta": metas,
    }


def _apply_audio_modality_dropout(
    audio_valid: torch.Tensor,
    drop_prob: float,
    training: bool,
) -> torch.Tensor:
    if not training or drop_prob <= 0.0:
        return audio_valid
    bsz = audio_valid.shape[0]
    keep = (torch.rand((bsz, 1), device=audio_valid.device) >= drop_prob)
    return audio_valid & keep


def _build_adamw_param_groups(model: nn.Module, lr: float, weight_decay: float) -> torch.optim.AdamW:
    decay_params: list[torch.nn.Parameter] = []
    no_decay_params: list[torch.nn.Parameter] = []
    for name, param in model.named_parameters():
        if not param.requires_grad:
            continue
        if param.ndim < 2 or "bias" in name or "norm" in name.lower():
            no_decay_params.append(param)
        else:
            decay_params.append(param)
    return torch.optim.AdamW(
        [
            {"params": decay_params, "weight_decay": weight_decay},
            {"params": no_decay_params, "weight_decay": 0.0},
        ],
        lr=lr,
    )


def _compute_label_and_pos_weights(
    samples: list[dict[str, Any]],
    mode: str = "sqrt_inv",
    use_pos_weight: bool = True,
) -> tuple[torch.Tensor, torch.Tensor | None]:
    valid_counts = np.zeros(NUM_CLASSES, dtype=np.float64)
    pos_counts = np.zeros(NUM_CLASSES, dtype=np.float64)
    for s in samples:
        msk = s["mask"].numpy()
        lbl = s["label"].numpy()
        valid_counts += msk
        pos_counts += msk * lbl

    if mode == "sqrt_inv" and np.all(valid_counts > 0):
        n_ref = float(np.min(valid_counts))
        w = np.minimum(1.0, np.sqrt(n_ref / np.maximum(1.0, valid_counts)))
    else:
        w = np.ones(NUM_CLASSES, dtype=np.float64)
    label_weights = torch.tensor(w, dtype=torch.float32)

    if not use_pos_weight:
        return label_weights, None
    neg_counts = np.maximum(1.0, valid_counts - pos_counts)
    pos_w = np.clip(neg_counts / np.maximum(1.0, pos_counts), 0.5, 5.0)
    return label_weights, torch.tensor(pos_w, dtype=torch.float32)


@torch.inference_mode()
def collect_predictions(
    model: CausalMultimodalClassifier,
    loader: DataLoader[dict[str, Any]],
    device: torch.device,
    max_history: int | None = None,
) -> dict[str, Any]:
    """Run eval pass collecting video_logits, window_logits list, labels, masks, metas, and fused embeddings."""
    model.eval()
    vid_logits_all: list[np.ndarray] = []
    labels_all: list[np.ndarray] = []
    masks_all: list[np.ndarray] = []
    win_logits_list: list[np.ndarray] = []
    pooled_feats_all: list[np.ndarray] = []
    metas_all: list[dict[str, Any]] = []

    for batch in loader:
        vd = batch["v_dyn"].to(device)
        vs = batch["v_stat"].to(device)
        au = batch["audio"].to(device)
        sm = batch["seq_mask"].to(device)
        av = batch["audio_valid"].to(device)
        ln = batch["lengths"].to(device)

        win_logits, fused = model(
            vd, vs, au, seq_mask=sm, audio_valid=av, max_history=max_history, return_features=True
        )
        vid_logits = mil_topk_pooling(win_logits, ln)

        vid_logits_all.append(vid_logits.cpu().numpy())
        labels_all.append(batch["label"].numpy())
        masks_all.append(batch["mask"].numpy())

        for i in range(vd.shape[0]):
            t_i = int(ln[i].item())
            win_logits_list.append(win_logits[i, :t_i, :].cpu().numpy())
            pooled_feats_all.append(fused[i, :t_i, :].mean(dim=0).cpu().numpy())
            metas_all.append(batch["meta"][i])

    return {
        "video_logits": np.concatenate(vid_logits_all, axis=0),
        "labels": np.concatenate(labels_all, axis=0),
        "masks": np.concatenate(masks_all, axis=0),
        "window_logits": win_logits_list,
        "pooled_features": np.stack(pooled_feats_all, axis=0),
        "metas": metas_all,
    }


def _sigmoid_np(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -40.0, 40.0)))


def _f2_from_counts(tp: float, fp: float, fn: float) -> float:
    beta_sq = 4.0
    denom = (1.0 + beta_sq) * tp + beta_sq * fn + fp
    return ((1.0 + beta_sq) * tp / denom) if denom > 0.0 else 0.0


def calibrate_on_validation(
    val_preds: dict[str, Any],
    max_fpr: float = 0.10,
    q_med: float = 0.97,
    q_high: float = 0.995,
) -> dict[str, Any]:
    """Fit per-label Temperature Scaling, constrained video tau, and negative-quantile Hysteresis thresholds."""
    logits = val_preds["video_logits"]
    labels = val_preds["labels"]
    masks = val_preds["masks"]
    win_logits_list: list[np.ndarray] = val_preds["window_logits"]

    temperatures: dict[str, float] = {}
    taus: dict[str, float] = {}
    tau_meds: dict[str, float] = {}
    tau_highs: dict[str, float] = {}

    for c_idx, cname in enumerate(LABEL_NAMES):
        valid = masks[:, c_idx] > 0.5
        if int(valid.sum()) == 0:
            temperatures[cname] = 1.0
            taus[cname] = 0.5
            tau_meds[cname] = 0.55
            tau_highs[cname] = 0.85
            continue

        z_c = torch.tensor(logits[valid, c_idx], dtype=torch.float32)
        y_c = torch.tensor(labels[valid, c_idx], dtype=torch.float32)
        temp_param = nn.Parameter(torch.ones(1, dtype=torch.float32))
        opt = torch.optim.LBFGS([temp_param], lr=0.05, max_iter=50)

        def _closure() -> torch.Tensor:
            opt.zero_grad()
            t_clamped = temp_param.clamp(0.25, 5.0)
            loss = torch.nn.functional.binary_cross_entropy_with_logits(z_c / t_clamped, y_c)
            loss.backward()
            return loss

        opt.step(_closure)
        t_val = float(temp_param.detach().clamp(0.25, 5.0).item())
        temperatures[cname] = round(t_val, 4)

        probs_c = _sigmoid_np(logits[valid, c_idx] / t_val)
        y_np = labels[valid, c_idx]

        # Sweep video-level threshold maximizing F2 under FPR <= max_fpr
        best_thr = 0.5
        best_f2 = -1.0
        fallback_thr = 0.5
        fallback_fpr = 1.0
        for thr in np.linspace(0.05, 0.95, 91):
            pred = probs_c >= thr
            tp = float(np.sum((pred == 1) & (y_np == 1)))
            fp = float(np.sum((pred == 1) & (y_np == 0)))
            fn = float(np.sum((pred == 0) & (y_np == 1)))
            tn = float(np.sum((pred == 0) & (y_np == 0)))
            fpr = fp / max(1.0, fp + tn)
            f2 = _f2_from_counts(tp, fp, fn)
            if fpr <= max_fpr and f2 > best_f2:
                best_f2 = f2
                best_thr = float(thr)
            if fpr < fallback_fpr:
                fallback_fpr = fpr
                fallback_thr = float(thr)
        taus[cname] = round(best_thr if best_f2 >= 0.0 else fallback_thr, 4)

        # Negative-Class Quantile Hysteresis on clean validation windows (y_c == 0)
        neg_single: list[np.ndarray] = []
        neg_pairs: list[np.ndarray] = []
        for idx in np.where(valid & (labels[:, c_idx] < 0.5))[0]:
            p_win = _sigmoid_np(win_logits_list[idx][:, c_idx] / t_val)
            neg_single.append(p_win)
            if p_win.shape[0] >= 2:
                neg_pairs.append(np.minimum(p_win[:-1], p_win[1:]))

        if neg_single:
            all_neg = np.concatenate(neg_single)
            t_high = float(np.quantile(all_neg, q_high))
            if neg_pairs:
                t_med = float(np.quantile(np.concatenate(neg_pairs), q_med))
            else:
                t_med = float(np.quantile(all_neg, q_med))
            t_med = min(t_med, t_high)
        else:
            t_med, t_high = 0.55, 0.85

        tau_meds[cname] = round(float(np.clip(t_med, 0.05, 0.98)), 4)
        tau_highs[cname] = round(float(np.clip(t_high, tau_meds[cname], 0.99)), 4)

    return {
        "temperature": temperatures,
        "tau": taus,
        "tau_med": tau_meds,
        "tau_high": tau_highs,
        "max_fpr": max_fpr,
        "q_med": q_med,
        "q_high": q_high,
    }


def evaluate_predictions(
    preds: dict[str, Any],
    calibration: dict[str, Any],
) -> dict[str, Any]:
    """Compute per-label & Macro PR-AUC, F2, Precision/Recall, per-dataset breakdown, and Cross-Domain FPR."""
    logits = preds["video_logits"]
    labels = preds["labels"]
    masks = preds["masks"]
    metas: list[dict[str, Any]] = preds["metas"]

    per_label: dict[str, dict[str, float]] = {}
    pr_aucs: list[float] = []
    f2s: list[float] = []
    scaled_probs = np.zeros_like(logits)

    for c_idx, cname in enumerate(LABEL_NAMES):
        temp = float(calibration["temperature"][cname])
        thr = float(calibration["tau"][cname])
        scaled_probs[:, c_idx] = _sigmoid_np(logits[:, c_idx] / temp)
        valid = masks[:, c_idx] > 0.5
        if int(valid.sum()) == 0:
            continue
        y_t = labels[valid, c_idx]
        y_p = scaled_probs[valid, c_idx]
        pred = (y_p >= thr).astype(np.int32)
        tp = float(np.sum((pred == 1) & (y_t == 1)))
        fp = float(np.sum((pred == 1) & (y_t == 0)))
        fn = float(np.sum((pred == 0) & (y_t == 1)))
        tn = float(np.sum((pred == 0) & (y_t == 0)))
        prec = tp / max(1.0, tp + fp)
        rec = tp / max(1.0, tp + fn)
        fpr = fp / max(1.0, fp + tn)
        f2 = _f2_from_counts(tp, fp, fn)
        pr_auc = float(average_precision_score(y_t, y_p)) if len(np.unique(y_t)) >= 2 else 0.0

        per_label[cname] = {
            "pr_auc": round(pr_auc, 4),
            "f2": round(f2, 4),
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "fpr": round(fpr, 4),
            "support": int(valid.sum()),
            "positives": int(np.sum(y_t)),
        }
        if len(np.unique(y_t)) >= 2:
            pr_aucs.append(pr_auc)
            f2s.append(f2)

    # Per-dataset split breakdown (separating Elsagate vs Disturbed YT Kids, etc.)
    by_dataset: dict[str, dict[str, Any]] = {}
    ds_names = sorted({str(m.get("dataset", "unknown")) for m in metas})
    for ds in ds_names:
        ds_idx = np.array([i for i, m in enumerate(metas) if m.get("dataset") == ds], dtype=np.int64)
        ds_mask = masks[ds_idx]
        active_c = int(np.argmax(ds_mask.sum(axis=0)))
        thr = float(calibration["tau"][LABEL_NAMES[active_c]])
        y_t = labels[ds_idx, active_c]
        y_p = scaled_probs[ds_idx, active_c]
        pred = (y_p >= thr).astype(np.int32)
        tp = float(np.sum((pred == 1) & (y_t == 1)))
        fp = float(np.sum((pred == 1) & (y_t == 0)))
        fn = float(np.sum((pred == 0) & (y_t == 1)))
        by_dataset[ds] = {
            "target_label": LABEL_NAMES[active_c],
            "count": int(len(ds_idx)),
            "pr_auc": round(float(average_precision_score(y_t, y_p)), 4) if len(np.unique(y_t)) >= 2 else None,
            "f2": round(_f2_from_counts(tp, fp, fn), 4),
            "recall": round(tp / max(1.0, tp + fn), 4),
        }

    # Cross-Domain FPR Matrix: false positive rate of every label on safe videos (y == 0) of each dataset
    cross_domain_fpr: dict[str, dict[str, float]] = {}
    for ds in ds_names:
        safe_idx = [
            i for i, m in enumerate(metas)
            if m.get("dataset") == ds and float(labels[i].sum()) < 0.5
        ]
        if not safe_idx:
            continue
        cross_domain_fpr[ds] = {}
        for c_idx, cname in enumerate(LABEL_NAMES):
            thr = float(calibration["tau"][cname])
            rate = float(np.mean(scaled_probs[safe_idx, c_idx] >= thr))
            cross_domain_fpr[ds][f"pred_{cname}_on_safe"] = round(rate, 4)

    return {
        "macro_pr_auc": round(float(np.mean(pr_aucs)) if pr_aucs else 0.0, 4),
        "macro_f2": round(float(np.mean(f2s)) if f2s else 0.0, 4),
        "per_label": per_label,
        "by_dataset": by_dataset,
        "cross_domain_fpr": cross_domain_fpr,
    }


def run_dataset_shortcut_probe(
    train_preds: dict[str, Any],
    val_preds: dict[str, Any],
    seed: int = 42,
) -> dict[str, Any]:
    """Train a linear probe predicting source dataset from fused embeddings (A-13)."""
    y_tr = [str(m.get("dataset", "unknown")) for m in train_preds["metas"]]
    y_va = [str(m.get("dataset", "unknown")) for m in val_preds["metas"]]
    if len(set(y_tr)) < 2 or len(set(y_va)) < 2:
        return {"status": "skipped", "reason": "fewer than 2 datasets"}

    pipe = Pipeline([
        ("scaler", StandardScaler()),
        ("clf", LogisticRegression(max_iter=500, random_state=seed)),
    ])
    pipe.fit(train_preds["pooled_features"], y_tr)
    pred_va = pipe.predict(val_preds["pooled_features"])
    bal_acc = float(balanced_accuracy_score(y_va, pred_va))
    macro_f1 = float(f1_score(y_va, pred_va, average="macro"))
    return {
        "balanced_accuracy": round(bal_acc, 4),
        "macro_f1": round(macro_f1, 4),
        "warning_high_shortcut": bal_acc > 0.70,
    }


def evaluate_xd_window_level(
    preds: dict[str, Any],
    annotations_path: Path,
    calibration: dict[str, Any],
    window_sec: float = DEFAULT_WINDOW_SEC,
    fps_assumed: float = 24.0,
) -> dict[str, Any] | None:
    """Optional window-level XD-Violence evaluation when annotations.txt is provided (A-08)."""
    if not annotations_path.exists():
        return None
    ann_map: dict[str, list[tuple[int, int]]] = {}
    for line in annotations_path.read_text(encoding="utf-8").splitlines():
        parts = line.strip().split()
        if len(parts) < 3:
            continue
        stem = Path(parts[0]).stem
        coords = [int(x) for x in parts[1:]]
        intervals = [(coords[i], coords[i + 1]) for i in range(0, len(coords) - 1, 2)]
        ann_map[stem] = intervals

    temp = float(calibration["temperature"]["violence"])
    tau = float(calibration["tau"]["violence"])
    t_med = float(calibration["tau_med"]["violence"])
    t_high = float(calibration["tau_high"]["violence"])

    y_true_all: list[int] = []
    y_prob_all: list[float] = []
    hyst_pred_all: list[int] = []
    for idx, meta in enumerate(preds["metas"]):
        if meta.get("dataset") != "xd-violence":
            continue
        win_probs = _sigmoid_np(preds["window_logits"][idx][:, 0] / temp)
        t_len = win_probs.shape[0]
        # Match by optional stem if preserved, else treat normal videos (label=0) as all-zero windows
        is_pos_vid = float(preds["labels"][idx, 0]) > 0.5
        if not is_pos_vid:
            gt = np.zeros(t_len, dtype=np.int32)
        else:
            # Without explicit original filename stem in meta, skip positive video unless matched
            stem = str(meta.get("source_stem", ""))
            if stem not in ann_map:
                continue
            gt = np.zeros(t_len, dtype=np.int32)
            for t in range(t_len):
                f_start = t * window_sec * fps_assumed
                f_end = (t + 1) * window_sec * fps_assumed
                if any(max(f_start, s) < min(f_end, e) for s, e in ann_map[stem]):
                    gt[t] = 1

        hyst = np.zeros(t_len, dtype=np.int32)
        for t in range(t_len):
            if win_probs[t] >= t_high or (t > 0 and win_probs[t] >= t_med and win_probs[t - 1] >= t_med):
                hyst[t] = 1
        y_true_all.extend(gt.tolist())
        y_prob_all.extend(win_probs.tolist())
        hyst_pred_all.extend(hyst.tolist())

    if len(set(y_true_all)) < 2:
        return {"status": "insufficient_matched_annotations", "matched_windows": len(y_true_all)}
    y_t = np.array(y_true_all)
    y_p = np.array(y_prob_all)
    single_pred = (y_p >= tau).astype(np.int32)
    hyst_pred = np.array(hyst_pred_all)
    return {
        "matched_windows": int(len(y_t)),
        "window_pr_auc": round(float(average_precision_score(y_t, y_p)), 4),
        "single_thr_f2": round(
            _f2_from_counts(
                float(np.sum((single_pred == 1) & (y_t == 1))),
                float(np.sum((single_pred == 1) & (y_t == 0))),
                float(np.sum((single_pred == 0) & (y_t == 1))),
            ),
            4,
        ),
        "hysteresis_f2": round(
            _f2_from_counts(
                float(np.sum((hyst_pred == 1) & (y_t == 1))),
                float(np.sum((hyst_pred == 1) & (y_t == 0))),
                float(np.sum((hyst_pred == 0) & (y_t == 1))),
            ),
            4,
        ),
    }


def train_and_evaluate(args: argparse.Namespace) -> dict[str, Any]:
    """Full training, validation calibration, test evaluation, shortcut probe, and L ablation."""
    seed_everything(args.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    use_amp = device.type == "cuda"

    pt_root = prepare_local_pt_cache(args.pt_dir, args.cache_dir)
    all_pts = sorted(pt_root.rglob("*.pt"))
    if not all_pts:
        raise FileNotFoundError(f"No .pt files found in {pt_root}")

    split_paths: dict[str, list[Path]] = collections.defaultdict(list)
    for p in all_pts:
        meta = torch.load(p, map_location="cpu", weights_only=True)["meta"]
        split_paths[str(meta.get("split", "train"))].append(p)

    train_ds = ExtractedFeatureDataset(split_paths["train"])
    val_ds = ExtractedFeatureDataset(split_paths["val"] if split_paths["val"] else split_paths["train"])
    test_ds = ExtractedFeatureDataset(split_paths["test"] if split_paths["test"] else split_paths["val"])

    gen = torch.Generator().manual_seed(args.seed)
    train_loader = DataLoader(
        train_ds,
        batch_size=args.batch_size,
        shuffle=True,
        collate_fn=collate_variable_length,
        worker_init_fn=_seed_worker,
        generator=gen,
    )
    val_loader = DataLoader(val_ds, batch_size=args.batch_size, shuffle=False, collate_fn=collate_variable_length)
    test_loader = DataLoader(test_ds, batch_size=args.batch_size, shuffle=False, collate_fn=collate_variable_length)

    label_weights, pos_weights = _compute_label_and_pos_weights(
        train_ds.samples, mode=args.label_weight_mode, use_pos_weight=not args.no_pos_weight
    )
    label_weights = label_weights.to(device)
    if pos_weights is not None:
        pos_weights = pos_weights.to(device)

    cfg = ModelConfig(
        d_model=args.d_model,
        num_heads=args.num_heads,
        dropout=args.dropout,
        max_history=args.max_history,
    )
    model = CausalMultimodalClassifier(cfg).to(device)
    optimizer = _build_adamw_param_groups(model, lr=args.lr, weight_decay=args.weight_decay)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(1, args.epochs))
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    best_val_pr = -1.0
    best_state: dict[str, torch.Tensor] | None = None
    history: list[dict[str, Any]] = []

    for epoch in range(1, args.epochs + 1):
        model.train()
        epoch_losses: list[float] = []
        per_lbl_accum: collections.Counter[str] = collections.Counter()

        for batch in train_loader:
            vd = batch["v_dyn"].to(device)
            vs = batch["v_stat"].to(device)
            au = batch["audio"].to(device)
            sm = batch["seq_mask"].to(device)
            av = _apply_audio_modality_dropout(batch["audio_valid"].to(device), args.audio_dropout, training=True)
            lb = batch["label"].to(device)
            mk = batch["mask"].to(device)
            ln = batch["lengths"].to(device)

            optimizer.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", dtype=torch.float16, enabled=use_amp):
                win_logits = model(vd, vs, au, seq_mask=sm, audio_valid=av)
                vid_logits = mil_topk_pooling(win_logits, ln)
                bce_loss, per_lbl = masked_bce_two_level(
                    vid_logits, lb, mk, label_weights=label_weights, pos_weights=pos_weights
                )
                loss = bce_loss
                if args.smoothness_weight > 0.0:
                    loss = loss + args.smoothness_weight * temporal_smoothness_loss(win_logits, ln)
                if args.sparsity_weight > 0.0:
                    loss = loss + args.sparsity_weight * sparsity_loss(win_logits, ln)

            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(optimizer)
            scaler.update()

            epoch_losses.append(float(loss.detach().item()))
            for k, v in per_lbl.items():
                per_lbl_accum[k] += v

        scheduler.step()
        val_preds = collect_predictions(model, val_loader, device)
        val_cal = calibrate_on_validation(val_preds, max_fpr=args.max_fpr)
        val_metrics = evaluate_predictions(val_preds, val_cal)

        row = {
            "epoch": epoch,
            "train_loss": round(float(np.mean(epoch_losses)), 4),
            "val_macro_pr_auc": val_metrics["macro_pr_auc"],
            "val_macro_f2": val_metrics["macro_f2"],
        }
        history.append(row)
        print(f"Epoch {epoch:02d}/{args.epochs} | loss={row['train_loss']:.4f} | val_PR-AUC={row['val_macro_pr_auc']:.4f} | val_F2={row['val_macro_f2']:.4f}")

        if val_metrics["macro_pr_auc"] >= best_val_pr:
            best_val_pr = val_metrics["macro_pr_auc"]
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

    if best_state is None:
        raise RuntimeError("Training completed without producing a valid checkpoint")
    model.load_state_dict({k: v.to(device) for k, v in best_state.items()})

    # Final validation calibration + single-pass test evaluation
    train_eval_loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=False, collate_fn=collate_variable_length)
    train_preds = collect_predictions(model, train_eval_loader, device)
    val_preds = collect_predictions(model, val_loader, device)
    calibration = calibrate_on_validation(
        val_preds, max_fpr=args.max_fpr, q_med=args.hysteresis_q_med, q_high=args.hysteresis_q_high
    )
    test_preds = collect_predictions(model, test_loader, device)
    test_metrics = evaluate_predictions(test_preds, calibration)
    shortcut_probe = run_dataset_shortcut_probe(train_preds, val_preds, seed=args.seed)

    xd_win_metrics = (
        evaluate_xd_window_level(test_preds, args.xd_annotations, calibration)
        if args.xd_annotations is not None
        else None
    )

    ablation_l: list[dict[str, Any]] = []
    if args.ablation_L:
        for l_val in args.ablation_L:
            p_l = collect_predictions(model, test_loader, device, max_history=l_val)
            m_l = evaluate_predictions(p_l, calibration)
            ablation_l.append({"L": l_val, "macro_pr_auc": m_l["macro_pr_auc"], "macro_f2": m_l["macro_f2"]})
        (args.out_dir / "ablation_L_report.json").write_text(json.dumps(ablation_l, indent=2), encoding="utf-8")

    # Export FP16 safetensors + config + calibration + report
    fp16_state = {k: v.to(dtype=torch.float16).contiguous() for k, v in best_state.items()}
    save_file(fp16_state, str(args.out_dir / "model_fp16.safetensors"))
    (args.out_dir / "model_config.json").write_text(json.dumps(cfg.to_dict(), indent=2), encoding="utf-8")
    (args.out_dir / "calibration.json").write_text(json.dumps(calibration, indent=2), encoding="utf-8")

    full_report = {
        "history": history,
        "calibration": calibration,
        "test_metrics": test_metrics,
        "shortcut_probe": shortcut_probe,
        "xd_window_level": xd_win_metrics,
        "ablation_L": ablation_l,
    }
    (args.out_dir / "training_report.json").write_text(json.dumps(full_report, indent=2), encoding="utf-8")
    print("\n=== TEST EVALUATION SUMMARY ===")
    print(json.dumps(test_metrics, indent=2, ensure_ascii=False))
    print("\n=== DATASET SHORTCUT PROBE ===")
    print(json.dumps(shortcut_probe, indent=2))
    return full_report


def main() -> None:
    parser = argparse.ArgumentParser(description="Train Online Causal Multimodal Classifier.")
    parser.add_argument("--pt-dir", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, default=Path("/content/pt_cache"))
    parser.add_argument("--out-dir", type=Path, default=Path("runs/causal_fusion"))
    parser.add_argument("--epochs", type=int, default=20)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--weight-decay", type=float, default=1e-2)
    parser.add_argument("--d-model", type=int, default=256)
    parser.add_argument("--num-heads", type=int, default=4)
    parser.add_argument("--dropout", type=float, default=0.2)
    parser.add_argument("--max-history", type=int, default=8)
    parser.add_argument("--audio-dropout", type=float, default=0.25)
    parser.add_argument("--smoothness-weight", type=float, default=0.0)
    parser.add_argument("--sparsity-weight", type=float, default=0.0)
    parser.add_argument("--label-weight-mode", choices=("sqrt_inv", "uniform"), default="sqrt_inv")
    parser.add_argument("--no-pos-weight", action="store_true")
    parser.add_argument("--max-fpr", type=float, default=0.10)
    parser.add_argument("--hysteresis-q-med", type=float, default=0.97)
    parser.add_argument("--hysteresis-q-high", type=float, default=0.995)
    parser.add_argument("--xd-annotations", type=Path, default=None)
    parser.add_argument("--ablation-L", nargs="*", type=int, default=[4, 8, 16, 32])
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    train_and_evaluate(args)


if __name__ == "__main__":
    main()
