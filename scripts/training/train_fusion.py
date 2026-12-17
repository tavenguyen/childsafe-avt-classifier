"""Train Online Causal Multimodal Classifier with Top-K MIL, 2-level Masked BCE, Calibration, and Diagnostics."""

from __future__ import annotations

import argparse
import collections
import json
import os
import random
import tarfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import torch
from safetensors.torch import load_file, save_file
from scipy.optimize import minimize_scalar
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, balanced_accuracy_score, f1_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from torch import nn
from torch.utils.data import DataLoader, Dataset, Sampler

from scripts.training import DEFAULT_WINDOW_SEC, FEATURE_DIM, LABEL_NAMES, NUM_CLASSES
from scripts.training.causal_fusion_model import (
    CausalMultimodalClassifier,
    ModelConfig,
    masked_bce_two_level,
    mil_topk_pooling,
    sparsity_loss,
    temporal_smoothness_loss,
)

OFFICIAL_DATASETS: tuple[str, ...] = (
    "disturbed-youtube-kids",
    "elsagate",
    "pornography-2k",
    "xd-violence",
)
EXCLUDED_TOP_DIRS: frozenset[str] = frozenset({"pilot", "ablation_pts"})


@dataclass(frozen=True)
class SampleRecord:
    """Lightweight index entry for a pre-extracted .pt sample."""

    path: Path
    length: int
    label: np.ndarray
    mask: np.ndarray
    meta: dict[str, Any]
    sample_weight: np.ndarray | None = None


def seed_everything(seed: int) -> None:
    """Set deterministic seeds across Python, NumPy, and PyTorch."""
    os.environ["PYTHONHASHSEED"] = str(seed)
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def _seed_worker(worker_id: int) -> None:
    worker_seed = torch.initial_seed() % 2**32
    np.random.seed(worker_seed + worker_id)
    random.seed(worker_seed + worker_id)


def _resolve_dataset_dirs(pt_dir: Path, datasets: list[str] | None) -> list[Path]:
    """Resolve dataset roots under pt_dir, excluding pilot/ablation_pts by default."""
    if datasets:
        dirs = [pt_dir / name for name in datasets]
        missing = [str(d) for d in dirs if not d.exists()]
        if missing:
            raise FileNotFoundError(f"Requested dataset directories not found: {missing}")
        return dirs

    official_present = [pt_dir / name for name in OFFICIAL_DATASETS if (pt_dir / name).is_dir()]
    if official_present:
        return official_present
    return [pt_dir]


def prepare_local_pt_cache(
    pt_dir: Path,
    cache_dir: Path | None,
    datasets: list[str] | None = None,
) -> list[Path]:
    """Extract shard_*.tar safely (filter='data') per dataset into local SSD cache_dir."""
    source_dirs = _resolve_dataset_dirs(pt_dir, datasets)
    if cache_dir is None or cache_dir.resolve() == pt_dir.resolve():
        return source_dirs

    cache_dir.mkdir(parents=True, exist_ok=True)
    marker = cache_dir / ".extracted_shards.json"
    done_shards = set(json.loads(marker.read_text(encoding="utf-8"))) if marker.exists() else set()
    resolved_roots: list[Path] = []

    for src_dir in source_dirs:
        rel_sub = src_dir.relative_to(pt_dir)
        target_dir = cache_dir / rel_sub if str(rel_sub) != "." else cache_dir
        tar_files = sorted(src_dir.rglob("*.tar"))
        if not tar_files:
            resolved_roots.append(src_dir)
            continue

        target_dir.mkdir(parents=True, exist_ok=True)
        for tar_path in tar_files:
            key = tar_path.relative_to(pt_dir).as_posix()
            if key in done_shards:
                continue
            with tarfile.open(tar_path, "r") as tf:
                tf.extractall(path=target_dir, filter="data")
            done_shards.add(key)
            marker.write_text(json.dumps(sorted(done_shards), indent=2), encoding="utf-8")
        resolved_roots.append(target_dir)

    return resolved_roots


def _discover_and_index_samples(
    pt_roots: list[Path],
    cache_dir: Path | None = None,
) -> list[SampleRecord]:
    """Index .pt files once, verify window_sec/n_clip consistency, and check zero group leakage."""
    all_pts: list[Path] = []
    for root in pt_roots:
        for p in sorted(root.rglob("*.pt")):
            rel_parts = set(p.relative_to(root).parts[:-1])
            if rel_parts & EXCLUDED_TOP_DIRS:
                continue
            all_pts.append(p)

    if not all_pts:
        raise FileNotFoundError(f"No .pt files found in {[str(r) for r in pt_roots]}")

    index_path = (cache_dir / ".pt_index_v1.json") if cache_dir is not None else None
    cached_index: dict[str, dict[str, Any]] = {}
    if index_path is not None and index_path.exists():
        try:
            cached_index = json.loads(index_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            cached_index = {}

    records: list[SampleRecord] = []
    updated_cache = False
    win_secs: set[float] = set()
    n_clips: set[int] = set()
    group_splits: dict[str, set[str]] = collections.defaultdict(set)

    for path in all_pts:
        key = str(path)
        entry = cached_index.get(key)
        if entry is None:
            payload = torch.load(path, map_location="cpu", weights_only=True)
            entry = {
                "length": int(payload["V_dyn"].shape[0]),
                "label": payload["label"].float().tolist(),
                "mask": payload["mask"].float().tolist(),
                "meta": dict(payload.get("meta", {})),
            }
            cached_index[key] = entry
            updated_cache = True

        meta = entry["meta"]
        if "window_sec" in meta:
            win_secs.add(round(float(meta["window_sec"]), 4))
        if "n_clip" in meta:
            n_clips.add(int(meta["n_clip"]))

        split = str(meta.get("split", "train"))
        gid = str(meta.get("group_id", meta.get("video_id", path.stem)))
        group_splits[gid].add(split)

        records.append(
            SampleRecord(
                path=path,
                length=int(entry["length"]),
                label=np.asarray(entry["label"], dtype=np.float32),
                mask=np.asarray(entry["mask"], dtype=np.float32),
                meta=meta,
            )
        )

    if index_path is not None and updated_cache:
        index_path.parent.mkdir(parents=True, exist_ok=True)
        index_path.write_text(json.dumps(cached_index), encoding="utf-8")

    if len(win_secs) > 1:
        raise ValueError(f"Inconsistent window_sec across .pt files: {sorted(win_secs)}")
    if len(n_clips) > 1:
        raise ValueError(f"Inconsistent n_clip across .pt files: {sorted(n_clips)}")

    leaks = [f"{gid}: {sorted(sps)}" for gid, sps in sorted(group_splits.items()) if len(sps) > 1]
    if leaks:
        raise ValueError(f"Detected group_id split leakage (first 5): {leaks[:5]}")

    return records


class ExtractedFeatureDataset(Dataset[dict[str, Any]]):
    """Dataset loading pre-extracted .pt files lazily from SSD or optionally in RAM."""

    def __init__(self, records: list[SampleRecord], in_memory: bool = False) -> None:
        self.records = records
        self.in_memory = in_memory
        self._cache: list[dict[str, Any]] | None = None
        if in_memory:
            keep_keys = ("V_dyn", "V_stat", "A", "audio_valid", "meta")
            self._cache = []
            for rec in records:
                payload = torch.load(rec.path, map_location="cpu", weights_only=True)
                item = {k: payload[k] for k in keep_keys if k in payload}
                self._attach_record_targets(item, rec)
                self._cache.append(item)

    @staticmethod
    def _attach_record_targets(item: dict[str, Any], rec: SampleRecord) -> dict[str, Any]:
        item["label"] = torch.from_numpy(rec.label.copy())
        item["mask"] = torch.from_numpy(rec.mask.copy())
        sw = rec.sample_weight if rec.sample_weight is not None else np.ones(NUM_CLASSES, dtype=np.float32)
        item["sample_weight"] = torch.from_numpy(sw.copy())
        return item

    def __len__(self) -> int:
        return len(self.records)

    def __getitem__(self, idx: int) -> dict[str, Any]:
        if self._cache is not None:
            return self._cache[idx]
        rec = self.records[idx]
        payload = torch.load(rec.path, map_location="cpu", weights_only=True)
        return self._attach_record_targets(payload, rec)


class LengthBucketBatchSampler(Sampler[list[int]]):
    """Group sequences of similar length T into batches capped by max_batch_windows."""

    def __init__(
        self,
        lengths: list[int],
        batch_size: int,
        max_batch_windows: int = 8192,
        shuffle: bool = True,
        seed: int = 42,
    ) -> None:
        self.lengths = lengths
        self.batch_size = max(1, batch_size)
        self.max_batch_windows = max(1, max_batch_windows)
        self.shuffle = shuffle
        self.seed = seed
        self.epoch = 0

    def set_epoch(self, epoch: int) -> None:
        self.epoch = epoch

    def __iter__(self) -> Iterator[list[int]]:
        rng = random.Random(self.seed + self.epoch)
        indices = list(range(len(self.lengths)))
        if self.shuffle:
            # Add small relative jitter so same-length items mix across epochs
            indices.sort(key=lambda i: self.lengths[i] * (1.0 + rng.uniform(-0.1, 0.1)))
        else:
            indices.sort(key=lambda i: self.lengths[i])

        batches: list[list[int]] = []
        cur_batch: list[int] = []
        cur_max_t = 0
        for idx in indices:
            t_i = self.lengths[idx]
            next_max_t = max(cur_max_t, t_i)
            next_len = len(cur_batch) + 1
            if cur_batch and (next_len > self.batch_size or next_len * next_max_t > self.max_batch_windows):
                batches.append(cur_batch)
                cur_batch = [idx]
                cur_max_t = t_i
            else:
                cur_batch.append(idx)
                cur_max_t = next_max_t
        if cur_batch:
            batches.append(cur_batch)

        if self.shuffle:
            rng.shuffle(batches)
        return iter(batches)

    def __len__(self) -> int:
        # Approximate count using deterministic pass
        return sum(1 for _ in self.__iter__())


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
    sample_weights = torch.ones((bsz, NUM_CLASSES), dtype=torch.float32)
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
        if "sample_weight" in item:
            sample_weights[i] = item["sample_weight"].float()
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
        "sample_weight": sample_weights,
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
    keep = torch.rand((bsz, 1), device=audio_valid.device) >= drop_prob
    return audio_valid & keep


def _apply_visual_modality_dropout(
    seq_mask: torch.Tensor,
    drop_prob: float,
    training: bool,
) -> tuple[torch.Tensor | None, torch.Tensor | None]:
    """Randomly drop either V_dyn or V_stat (never both) per sample during training."""
    if not training or drop_prob <= 0.0:
        return None, None
    bsz = seq_mask.shape[0]
    device = seq_mask.device
    trigger = torch.rand((bsz, 1), device=device) < drop_prob
    drop_dyn = trigger & (torch.rand((bsz, 1), device=device) < 0.5)
    drop_stat = trigger & (~drop_dyn)
    v_dyn_valid = seq_mask.bool() & (~drop_dyn)
    v_stat_valid = seq_mask.bool() & (~drop_stat)
    return v_dyn_valid, v_stat_valid


def _apply_safe_negative_sharing(
    records: list[SampleRecord],
    cross_domain_neg_weight: float = 1.0,
    exclude_datasets: set[str] | None = None,
) -> list[SampleRecord]:
    """Share 100%-safe train videos across all 3 heads (label=[0,0,0], mask=[1,1,1]) without modifying .pt files."""
    excluded = exclude_datasets or set()
    updated: list[SampleRecord] = []
    shared_count = 0
    for rec in records:
        ds = str(rec.meta.get("dataset", "unknown"))
        is_safe = bool(rec.mask.sum() > 0.5 and float(np.sum(np.where(rec.mask > 0.5, rec.label, 0.0))) < 0.5)
        if is_safe and ds not in excluded:
            sw = np.where(rec.mask > 0.5, 1.0, float(cross_domain_neg_weight)).astype(np.float32)
            updated.append(
                SampleRecord(
                    path=rec.path,
                    length=rec.length,
                    label=np.zeros(NUM_CLASSES, dtype=np.float32),
                    mask=np.ones(NUM_CLASSES, dtype=np.float32),
                    meta=rec.meta,
                    sample_weight=sw,
                )
            )
            shared_count += 1
        else:
            updated.append(rec)

    valid_counts = np.sum([np.where(r.mask > 0.5, 1, 0) for r in updated], axis=0)
    pos_counts = np.sum([np.where(r.mask > 0.5, r.label, 0) for r in updated], axis=0)
    print(
        f"Safe negative sharing enabled: expanded {shared_count}/{len(updated)} train videos | "
        f"valid={valid_counts.astype(int).tolist()} | pos={pos_counts.astype(int).tolist()}"
    )
    return updated


def _load_extra_train_hard_negatives(
    extra_pt_dir: Path,
    cache_dir: Path | None,
    whitelist_path: Path | None,
    extra_mask_mode: str,
    val_recs: list[SampleRecord],
    test_recs: list[SampleRecord],
) -> list[SampleRecord]:
    """Load Hard-Negative .pt/.tar into train split only, with whitelist and anti-leakage guard."""
    extra_cache = (cache_dir / "extra_train") if cache_dir is not None else None
    extra_roots = prepare_local_pt_cache(extra_pt_dir, extra_cache, datasets=None)
    raw_extra = _discover_and_index_samples(extra_roots, cache_dir=extra_cache)

    whitelist_ids: set[str] | None = None
    if whitelist_path is not None:
        if not whitelist_path.exists():
            raise FileNotFoundError(f"Extra train whitelist not found: {whitelist_path}")
        payload = json.loads(whitelist_path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and "selected" in payload:
            whitelist_ids = {str(item["video_id"]) for item in payload["selected"]}
        else:
            whitelist_ids = {str(x) for x in payload}

    blocked_vids = {str(r.meta.get("video_id", r.path.stem)) for r in val_recs + test_recs}
    blocked_gids = {str(r.meta.get("group_id", r.path.stem)) for r in val_recs + test_recs}

    target_mask = (
        np.array([1.0, 1.0, 1.0], dtype=np.float32)
        if extra_mask_mode == "all"
        else np.array([0.0, 1.0, 0.0], dtype=np.float32)
    )
    target_label = np.zeros(NUM_CLASSES, dtype=np.float32)

    selected: list[SampleRecord] = []
    for rec in raw_extra:
        vid = str(rec.meta.get("video_id", rec.path.stem))
        gid = str(rec.meta.get("group_id", vid))
        if whitelist_ids is not None and vid not in whitelist_ids:
            continue
        if vid in blocked_vids or gid in blocked_gids:
            raise ValueError(f"Leakage detected in extra_train_pt_dir: {vid} (group_id={gid}) overlaps val/test")
        new_meta = {**rec.meta, "split": "train", "domain": "live_action"}
        selected.append(
            SampleRecord(
                path=rec.path,
                length=rec.length,
                label=target_label.copy(),
                mask=target_mask.copy(),
                meta=new_meta,
                sample_weight=np.ones(NUM_CLASSES, dtype=np.float32),
            )
        )

    print(
        f"Added {len(selected)}/{len(raw_extra)} extra Hard-Negative videos to train split "
        f"(mask={extra_mask_mode}, val/test unchanged)."
    )
    return selected


def _build_adamw_param_groups(model: nn.Module, lr: float, weight_decay: float) -> torch.optim.AdamW:
    decay_params: list[torch.nn.Parameter] = []
    no_decay_params: list[torch.nn.Parameter] = []
    for name, param in model.named_parameters():
        if not param.requires_grad:
            continue
        if param.ndim < 2 or "bias" in name or "norm" in name.lower() or "missing_audio_emb" in name:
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
    records: list[SampleRecord],
    mode: str = "sqrt_inv",
    use_pos_weight: bool = True,
) -> tuple[torch.Tensor, torch.Tensor | None]:
    valid_counts = np.zeros(NUM_CLASSES, dtype=np.float64)
    pos_counts = np.zeros(NUM_CLASSES, dtype=np.float64)
    for rec in records:
        msk = (rec.mask > 0.5).astype(np.float64)
        lbl = np.where(msk > 0.5, rec.label.astype(np.float64), 0.0)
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
    mil_q: int = 16,
) -> dict[str, Any]:
    """Run eval pass collecting video_logits, window_logits list, labels, masks, metas, and fused embeddings."""
    model.eval()
    vid_logits_all: list[np.ndarray] = []
    labels_all: list[np.ndarray] = []
    masks_all: list[np.ndarray] = []
    win_logits_list: list[np.ndarray] = []
    pooled_feats_all: list[np.ndarray] = []
    raw_feats_all: list[np.ndarray] = []
    metas_all: list[dict[str, Any]] = []

    for batch in loader:
        vd = batch["v_dyn"].to(device, non_blocking=True)
        vs = batch["v_stat"].to(device, non_blocking=True)
        au = batch["audio"].to(device, non_blocking=True)
        sm = batch["seq_mask"].to(device, non_blocking=True)
        av = batch["audio_valid"].to(device, non_blocking=True)
        ln = batch["lengths"].to(device, non_blocking=True)

        win_logits, fused = model(
            vd, vs, au, seq_mask=sm, audio_valid=av, max_history=max_history, return_features=True
        )
        vid_logits = mil_topk_pooling(win_logits, ln, q=mil_q)

        vid_logits_all.append(vid_logits.cpu().numpy())
        labels_all.append(batch["label"].numpy())
        masks_all.append(batch["mask"].numpy())

        for i in range(vd.shape[0]):
            t_i = int(ln[i].item())
            win_logits_list.append(win_logits[i, :t_i, :].cpu().numpy())
            pooled_feats_all.append(fused[i, :t_i, :].mean(dim=0).cpu().numpy())
            raw_vec = torch.cat(
                [vd[i, :t_i, :].mean(dim=0), vs[i, :t_i, :].mean(dim=0), au[i, :t_i, :].mean(dim=0)],
                dim=0,
            )
            raw_feats_all.append(raw_vec.cpu().numpy())
            metas_all.append(batch["meta"][i])

    return {
        "video_logits": np.concatenate(vid_logits_all, axis=0),
        "labels": np.concatenate(labels_all, axis=0),
        "masks": np.concatenate(masks_all, axis=0),
        "window_logits": win_logits_list,
        "pooled_features": np.stack(pooled_feats_all, axis=0),
        "raw_pooled_features": np.stack(raw_feats_all, axis=0),
        "metas": metas_all,
    }


def _sigmoid_np(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -40.0, 40.0)))


def _f2_from_counts(tp: float, fp: float, fn: float) -> float:
    beta_sq = 4.0
    denom = (1.0 + beta_sq) * tp + beta_sq * fn + fp
    return ((1.0 + beta_sq) * tp / denom) if denom > 0.0 else 0.0


def _sweep_best_threshold(
    probs_target: np.ndarray,
    y_target: np.ndarray,
    ds_safe_prob_groups: list[np.ndarray],
    max_fpr: float,
) -> float:
    """Find threshold maximizing F2 subject to max(in_fpr, max_dataset_safe_fpr) <= max_fpr."""
    best_thr = 0.5
    best_f2 = -1.0
    fallback_thr = 0.5
    fallback_fpr = 1.0
    fallback_f2 = -1.0

    for thr in np.linspace(0.05, 0.95, 91):
        pred = probs_target >= thr
        tp = float(np.sum((pred == 1) & (y_target == 1)))
        fp = float(np.sum((pred == 1) & (y_target == 0)))
        fn = float(np.sum((pred == 0) & (y_target == 1)))
        tn = float(np.sum((pred == 0) & (y_target == 0)))
        in_fpr = fp / max(1.0, fp + tn)
        ds_fpr = max((float(np.mean(arr >= thr)) for arr in ds_safe_prob_groups), default=0.0)
        worst_fpr = max(in_fpr, ds_fpr)
        f2 = _f2_from_counts(tp, fp, fn)
        if worst_fpr <= max_fpr and f2 > best_f2:
            best_f2 = f2
            best_thr = float(thr)
        if (worst_fpr < fallback_fpr - 1e-9) or (abs(worst_fpr - fallback_fpr) <= 1e-9 and f2 > fallback_f2):
            fallback_fpr = worst_fpr
            fallback_f2 = f2
            fallback_thr = float(thr)
    return round(best_thr if best_f2 >= 0.0 else fallback_thr, 4)


def _compute_hysteresis_bounds(
    win_logits_list: list[np.ndarray],
    neg_indices: np.ndarray,
    c_idx: int,
    t_val: float,
    q_med: float,
    q_high: float,
    tau_floor_ref: float | None = None,
) -> tuple[float, float]:
    """Compute Negative-Class Quantile Hysteresis bounds with optional domain safety floor."""
    neg_single: list[np.ndarray] = []
    neg_pairs: list[np.ndarray] = []
    for idx in neg_indices:
        p_win = _sigmoid_np(win_logits_list[int(idx)][:, c_idx] / t_val)
        neg_single.append(p_win)
        if p_win.shape[0] >= 2:
            neg_pairs.append(np.minimum(p_win[:-1], p_win[1:]))

    if neg_single:
        all_neg = np.concatenate(neg_single)
        t_high = float(np.quantile(all_neg, q_high))
        t_med = float(np.quantile(np.concatenate(neg_pairs), q_med)) if neg_pairs else float(np.quantile(all_neg, q_med))
        t_med = min(t_med, t_high)
    else:
        t_med, t_high = 0.55, 0.85

    if tau_floor_ref is not None:
        t_med = max(t_med, 0.5 * tau_floor_ref, 0.10)
        t_med_clipped = round(float(np.clip(t_med, 0.10, 0.98)), 4)
        t_high = max(t_high, tau_floor_ref, t_med_clipped)
        t_high_clipped = round(float(np.clip(t_high, t_med_clipped, 0.99)), 4)
        return t_med_clipped, t_high_clipped

    t_med_clipped = round(float(np.clip(t_med, 0.05, 0.98)), 4)
    t_high_clipped = round(float(np.clip(t_high, t_med_clipped, 0.99)), 4)
    return t_med_clipped, t_high_clipped


def calibrate_on_validation(
    val_preds: dict[str, Any],
    max_fpr: float = 0.10,
    q_med: float = 0.97,
    q_high: float = 0.995,
    enforce_cross_domain_fpr: bool = False,
    domain_calibration: bool = False,
) -> dict[str, Any]:
    """Fit per-label Temperature Scaling, global/per-domain video tau (with per-dataset FPR cap), and Hysteresis."""
    logits = val_preds["video_logits"]
    labels = val_preds["labels"]
    masks = val_preds["masks"]
    metas: list[dict[str, Any]] = val_preds["metas"]
    win_logits_list: list[np.ndarray] = val_preds["window_logits"]

    safe_all_mask = (masks.sum(axis=1) > 0.5) & (np.sum(np.where(masks > 0.5, labels, 0.0), axis=1) < 0.5)
    ds_arr = np.array([str(m.get("dataset", "unknown")) for m in metas], dtype=object)
    dom_arr = np.array([str(m.get("domain", "unknown")) for m in metas], dtype=object)
    all_datasets = sorted(set(ds_arr.tolist()))
    all_domains = sorted(set(dom_arr.tolist()))

    temperatures: dict[str, float] = {}
    taus: dict[str, float] = {}
    tau_meds: dict[str, float] = {}
    tau_highs: dict[str, float] = {}
    tau_by_domain: dict[str, dict[str, float]] = {}
    tau_med_by_domain: dict[str, dict[str, float]] = {}
    tau_high_by_domain: dict[str, dict[str, float]] = {}

    for c_idx, cname in enumerate(LABEL_NAMES):
        valid = masks[:, c_idx] > 0.5
        if int(valid.sum()) == 0:
            temperatures[cname] = 1.0
            taus[cname] = 0.5
            tau_meds[cname] = 0.55
            tau_highs[cname] = 0.85
            if domain_calibration:
                tau_by_domain[cname] = {dom: 0.5 for dom in all_domains}
                tau_med_by_domain[cname] = {dom: 0.55 for dom in all_domains}
                tau_high_by_domain[cname] = {dom: 0.85 for dom in all_domains}
            continue

        # Step 1: Fit per-label Temperature Scaling first
        z_np = logits[valid, c_idx].astype(np.float64)
        y_np = labels[valid, c_idx].astype(np.float64)

        def _nll(temp: float, logits_arr: np.ndarray = z_np, labels_arr: np.ndarray = y_np) -> float:
            scaled = logits_arr / temp
            # Numerically stable BCE with logits: max(x, 0) - x*y + log(1 + exp(-|x|))
            return float(np.mean(np.maximum(scaled, 0.0) - scaled * labels_arr + np.log1p(np.exp(-np.abs(scaled)))))

        res = minimize_scalar(_nll, bounds=(0.25, 5.0), method="bounded")
        t_val = float(np.clip(res.x, 0.25, 5.0))
        temperatures[cname] = round(t_val, 4)

        probs_all = _sigmoid_np(logits[:, c_idx].astype(np.float64) / t_val)
        probs_c = probs_all[valid]

        # Step 2a: Global threshold with optional per-dataset cross-domain FPR cap
        global_ds_safe_groups: list[np.ndarray] = []
        if enforce_cross_domain_fpr:
            for ds in all_datasets:
                m_safe_ds = safe_all_mask & (~valid) & (ds_arr == ds)
                if np.any(m_safe_ds):
                    global_ds_safe_groups.append(probs_all[m_safe_ds])
        taus[cname] = _sweep_best_threshold(probs_c, y_np, global_ds_safe_groups, max_fpr=max_fpr)

        # Global Negative-Class Quantile Hysteresis
        neg_idx_global = np.where(valid & (labels[:, c_idx] < 0.5))[0]
        t_med_g, t_high_g = _compute_hysteresis_bounds(
            win_logits_list, neg_idx_global, c_idx, t_val, q_med, q_high, tau_floor_ref=None
        )
        tau_meds[cname] = t_med_g
        tau_highs[cname] = t_high_g

        # Step 2b & 3: Per-domain threshold (enforcing max_dataset_fpr <= max_fpr per dataset in domain) & Hysteresis
        if domain_calibration:
            tau_by_domain[cname] = {}
            tau_med_by_domain[cname] = {}
            tau_high_by_domain[cname] = {}
            for dom in all_domains:
                dom_mask = dom_arr == dom
                valid_dom = valid & dom_mask
                y_dom = labels[valid_dom, c_idx].astype(np.float64)
                has_both = bool(np.any(y_dom >= 0.5) and np.any(y_dom < 0.5))
                if not has_both:
                    tau_dom = taus[cname]
                    t_med_d = round(float(np.clip(max(t_med_g, 0.5 * tau_dom, 0.10), 0.10, 0.98)), 4)
                    t_high_d = round(float(np.clip(max(t_high_g, tau_dom, t_med_d), t_med_d, 0.99)), 4)
                    tau_by_domain[cname][dom] = tau_dom
                    tau_med_by_domain[cname][dom] = t_med_d
                    tau_high_by_domain[cname][dom] = t_high_d
                    continue

                # Guard against safe-pooling trap: enforce FPR <= max_fpr per dataset inside this domain
                ds_safe_groups_dom: list[np.ndarray] = []
                for ds in all_datasets:
                    m_in_neg_ds = valid_dom & (labels[:, c_idx] < 0.5) & (ds_arr == ds)
                    if np.any(m_in_neg_ds):
                        ds_safe_groups_dom.append(probs_all[m_in_neg_ds])
                    elif enforce_cross_domain_fpr:
                        m_cross_safe_ds = safe_all_mask & dom_mask & (~valid) & (ds_arr == ds)
                        if np.any(m_cross_safe_ds):
                            ds_safe_groups_dom.append(probs_all[m_cross_safe_ds])

                tau_dom = _sweep_best_threshold(
                    probs_all[valid_dom], y_dom, ds_safe_groups_dom, max_fpr=max_fpr
                )
                neg_idx_dom = np.where(valid_dom & (labels[:, c_idx] < 0.5))[0]
                t_med_d, t_high_d = _compute_hysteresis_bounds(
                    win_logits_list,
                    neg_idx_dom,
                    c_idx,
                    t_val,
                    q_med,
                    q_high,
                    tau_floor_ref=tau_dom,
                )
                tau_by_domain[cname][dom] = tau_dom
                tau_med_by_domain[cname][dom] = t_med_d
                tau_high_by_domain[cname][dom] = t_high_d

    out: dict[str, Any] = {
        "temperature": temperatures,
        "tau": taus,
        "tau_med": tau_meds,
        "tau_high": tau_highs,
        "max_fpr": max_fpr,
        "q_med": q_med,
        "q_high": q_high,
    }
    if domain_calibration:
        out["domain_calibration"] = True
        out["tau_by_domain"] = tau_by_domain
        out["tau_med_by_domain"] = tau_med_by_domain
        out["tau_high_by_domain"] = tau_high_by_domain
    return out


def _resolve_sample_thresholds(
    calibration: dict[str, Any],
    metas: list[dict[str, Any]],
    cname: str,
) -> np.ndarray:
    """Return per-sample threshold vector using domain-specific tau when enabled."""
    default_thr = float(calibration["tau"][cname])
    if calibration.get("domain_calibration") and cname in calibration.get("tau_by_domain", {}):
        dom_map = calibration["tau_by_domain"][cname]
        return np.array(
            [float(dom_map.get(str(m.get("domain", "unknown")), default_thr)) for m in metas],
            dtype=np.float64,
        )
    return np.full(len(metas), default_thr, dtype=np.float64)


def compute_threshold_sweep(
    preds: dict[str, Any],
    calibration: dict[str, Any],
    thresholds: tuple[float, ...] = (0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90),
) -> dict[str, list[dict[str, float]]]:
    """Compute per-dataset Recall/FPR/Precision/F2 sweep over fixed temperature-scaled thresholds."""
    logits = preds["video_logits"]
    labels = preds["labels"]
    masks = preds["masks"]
    metas: list[dict[str, Any]] = preds["metas"]

    ds_names = sorted({str(m.get("dataset", "unknown")) for m in metas})
    sweep_by_ds: dict[str, list[dict[str, float]]] = {}
    for ds in ds_names:
        ds_idx = np.array([i for i, m in enumerate(metas) if m.get("dataset") == ds], dtype=np.int64)
        ds_mask = masks[ds_idx]
        active_c = int(np.argmax(ds_mask.sum(axis=0)))
        valid_ds = ds_mask[:, active_c] > 0.5
        if not np.any(valid_ds):
            continue
        cname = LABEL_NAMES[active_c]
        temp = float(calibration["temperature"][cname])
        y_t = labels[ds_idx[valid_ds], active_c]
        y_p = _sigmoid_np(logits[ds_idx[valid_ds], active_c] / temp)

        rows: list[dict[str, float]] = []
        for thr in thresholds:
            pred = (y_p >= thr).astype(np.int32)
            tp = float(np.sum((pred == 1) & (y_t == 1)))
            fp = float(np.sum((pred == 1) & (y_t == 0)))
            fn = float(np.sum((pred == 0) & (y_t == 1)))
            tn = float(np.sum((pred == 0) & (y_t == 0)))
            rows.append(
                {
                    "tau": round(float(thr), 2),
                    "precision": round(tp / max(1.0, tp + fp), 4),
                    "recall": round(tp / max(1.0, tp + fn), 4),
                    "f2": round(_f2_from_counts(tp, fp, fn), 4),
                    "fpr": round(fp / max(1.0, fp + tn), 4),
                }
            )
        sweep_by_ds[ds] = rows
    return sweep_by_ds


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
    thr_matrix = np.zeros_like(logits, dtype=np.float64)

    for c_idx, cname in enumerate(LABEL_NAMES):
        temp = float(calibration["temperature"][cname])
        thr_vec = _resolve_sample_thresholds(calibration, metas, cname)
        thr_matrix[:, c_idx] = thr_vec
        scaled_probs[:, c_idx] = _sigmoid_np(logits[:, c_idx] / temp)
        valid = masks[:, c_idx] > 0.5
        if int(valid.sum()) == 0:
            continue
        y_t = labels[valid, c_idx]
        y_p = scaled_probs[valid, c_idx]
        pred = (y_p >= thr_vec[valid]).astype(np.int32)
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
        valid_ds = ds_mask[:, active_c] > 0.5
        if not np.any(valid_ds):
            continue
        sel = ds_idx[valid_ds]
        y_t = labels[sel, active_c]
        y_p = scaled_probs[sel, active_c]
        pred = (y_p >= thr_matrix[sel, active_c]).astype(np.int32)
        tp = float(np.sum((pred == 1) & (y_t == 1)))
        fp = float(np.sum((pred == 1) & (y_t == 0)))
        fn = float(np.sum((pred == 0) & (y_t == 1)))
        tn = float(np.sum((pred == 0) & (y_t == 0)))
        by_dataset[ds] = {
            "target_label": LABEL_NAMES[active_c],
            "count": int(np.sum(valid_ds)),
            "pr_auc": round(float(average_precision_score(y_t, y_p)), 4) if len(np.unique(y_t)) >= 2 else None,
            "f2": round(_f2_from_counts(tp, fp, fn), 4),
            "precision": round(tp / max(1.0, tp + fp), 4),
            "recall": round(tp / max(1.0, tp + fn), 4),
            "fpr": round(fp / max(1.0, fp + tn), 4),
        }

    # Per-domain breakdown (live_action vs animation vs etc.)
    by_domain: dict[str, dict[str, Any]] = {}
    domain_names = sorted({str(m.get("domain", "unknown")) for m in metas})
    for dom in domain_names:
        dom_idx = np.array([i for i, m in enumerate(metas) if m.get("domain", "unknown") == dom], dtype=np.int64)
        dom_metrics: dict[str, Any] = {"count": len(dom_idx), "labels": {}}
        for c_idx, cname in enumerate(LABEL_NAMES):
            valid_dom = masks[dom_idx, c_idx] > 0.5
            if not np.any(valid_dom):
                continue
            sel = dom_idx[valid_dom]
            y_t = labels[sel, c_idx]
            y_p = scaled_probs[sel, c_idx]
            pred = (y_p >= thr_matrix[sel, c_idx]).astype(np.int32)
            tp = float(np.sum((pred == 1) & (y_t == 1)))
            fp = float(np.sum((pred == 1) & (y_t == 0)))
            fn = float(np.sum((pred == 0) & (y_t == 1)))
            tn = float(np.sum((pred == 0) & (y_t == 0)))
            dom_metrics["labels"][cname] = {
                "support": int(np.sum(valid_dom)),
                "pr_auc": round(float(average_precision_score(y_t, y_p)), 4) if len(np.unique(y_t)) >= 2 else None,
                "f2": round(_f2_from_counts(tp, fp, fn), 4),
                "fpr": round(fp / max(1.0, fp + tn), 4),
            }
        by_domain[dom] = dom_metrics

    # Cross-Domain FPR Matrix: false positive rate of every label on safe videos (y == 0) of each dataset
    cross_domain_fpr: dict[str, dict[str, float]] = {}
    for ds in ds_names:
        safe_idx = [
            i for i, m in enumerate(metas)
            if m.get("dataset") == ds
            and float(masks[i].sum()) > 0.5
            and float(np.sum(np.where(masks[i] > 0.5, labels[i], 0.0))) < 0.5
        ]
        if not safe_idx:
            continue
        cross_domain_fpr[ds] = {}
        for c_idx, cname in enumerate(LABEL_NAMES):
            rate = float(np.mean(scaled_probs[safe_idx, c_idx] >= thr_matrix[safe_idx, c_idx]))
            cross_domain_fpr[ds][f"pred_{cname}_on_safe"] = round(rate, 4)

    return {
        "macro_pr_auc": round(float(np.mean(pr_aucs)) if pr_aucs else 0.0, 4),
        "macro_f2": round(float(np.mean(f2s)) if f2s else 0.0, 4),
        "per_label": per_label,
        "by_dataset": by_dataset,
        "by_domain": by_domain,
        "cross_domain_fpr": cross_domain_fpr,
    }


def _fit_probe(x_tr: np.ndarray, y_tr: list[str], x_va: np.ndarray, y_va: list[str], seed: int) -> dict[str, Any]:
    pipe = Pipeline([
        ("scaler", StandardScaler()),
        ("clf", LogisticRegression(max_iter=500, random_state=seed)),
    ])
    pipe.fit(x_tr, y_tr)
    pred_va = pipe.predict(x_va)
    bal_acc = float(balanced_accuracy_score(y_va, pred_va))
    macro_f1 = float(f1_score(y_va, pred_va, average="macro"))
    return {
        "balanced_accuracy": round(bal_acc, 4),
        "macro_f1": round(macro_f1, 4),
        "warning_high_shortcut": bal_acc > 0.70,
    }


def run_dataset_shortcut_probe(
    train_preds: dict[str, Any],
    val_preds: dict[str, Any],
    seed: int = 42,
) -> dict[str, Any]:
    """Train linear probes predicting source dataset from raw input and fused embeddings (A-13)."""
    y_tr = [str(m.get("dataset", "unknown")) for m in train_preds["metas"]]
    y_va = [str(m.get("dataset", "unknown")) for m in val_preds["metas"]]
    if len(set(y_tr)) < 2 or len(set(y_va)) < 2:
        return {"status": "skipped", "reason": "fewer than 2 datasets"}

    fused_res = _fit_probe(train_preds["pooled_features"], y_tr, val_preds["pooled_features"], y_va, seed)
    result: dict[str, Any] = {
        **fused_res,
        "fused_embedding": fused_res,
    }
    if "raw_pooled_features" in train_preds and "raw_pooled_features" in val_preds:
        result["raw_input"] = _fit_probe(
            train_preds["raw_pooled_features"], y_tr, val_preds["raw_pooled_features"], y_va, seed
        )
    return result


def evaluate_xd_window_level(
    preds: dict[str, Any],
    annotations_path: Path,
    calibration: dict[str, Any],
    manifest_path: Path | None = None,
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

    vid_to_stem: dict[str, str] = {}
    if manifest_path is not None and manifest_path.exists():
        for row in json.loads(manifest_path.read_text(encoding="utf-8")):
            vid_to_stem[str(row["video_id"])] = Path(str(row["rel_path"])).stem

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
        w_sec = float(meta.get("window_sec", window_sec))
        is_pos_vid = float(preds["labels"][idx, 0]) > 0.5
        if not is_pos_vid:
            gt = np.zeros(t_len, dtype=np.int32)
        else:
            vid = str(meta.get("video_id", ""))
            stem = str(meta.get("source_stem") or vid_to_stem.get(vid, ""))
            if stem not in ann_map:
                continue
            gt = np.zeros(t_len, dtype=np.int32)
            for t in range(t_len):
                f_start = t * w_sec * fps_assumed
                f_end = (t + 1) * w_sec * fps_assumed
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
        "matched_windows": len(y_t),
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


def _build_scheduler(
    optimizer: torch.optim.Optimizer,
    epochs: int,
    warmup_epochs: int,
) -> torch.optim.lr_scheduler.LRScheduler:
    if warmup_epochs > 0 and epochs > warmup_epochs:
        warmup = torch.optim.lr_scheduler.LinearLR(
            optimizer, start_factor=0.1, end_factor=1.0, total_iters=warmup_epochs
        )
        cosine = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(1, epochs - warmup_epochs))
        return torch.optim.lr_scheduler.SequentialLR(optimizer, schedulers=[warmup, cosine], milestones=[warmup_epochs])
    return torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(1, epochs))


def train_and_evaluate(args: argparse.Namespace) -> dict[str, Any]:
    """Full training, validation calibration, test evaluation, shortcut probe, and L ablation."""
    seed_everything(args.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    use_amp = device.type == "cuda"

    datasets = getattr(args, "datasets", None)
    pt_roots = prepare_local_pt_cache(args.pt_dir, args.cache_dir, datasets=datasets)
    all_records = _discover_and_index_samples(pt_roots, cache_dir=args.cache_dir)

    split_records: dict[str, list[SampleRecord]] = collections.defaultdict(list)
    for rec in all_records:
        split_records[str(rec.meta.get("split", "train"))].append(rec)

    allow_missing = bool(getattr(args, "allow_missing_splits", False))
    for req_split in ("train", "val", "test"):
        if not split_records[req_split] and not allow_missing:
            raise ValueError(f"Missing or empty split '{req_split}' in {pt_roots}")

    train_recs = split_records["train"]
    val_recs = split_records["val"] if split_records["val"] else train_recs
    test_recs = split_records["test"] if split_records["test"] else val_recs

    share_safe = bool(getattr(args, "share_safe_negatives", False))
    safe_share_exclude = set(getattr(args, "safe_share_exclude", None) or ())
    cross_domain_neg_weight = float(getattr(args, "cross_domain_neg_weight", 1.0))
    if share_safe:
        train_recs = _apply_safe_negative_sharing(
            train_recs,
            cross_domain_neg_weight=cross_domain_neg_weight,
            exclude_datasets=safe_share_exclude,
        )

    extra_train_dir_raw = getattr(args, "extra_train_pt_dir", None)
    extra_train_pt_dir = Path(extra_train_dir_raw) if extra_train_dir_raw is not None else None
    extra_whitelist_raw = getattr(args, "extra_train_whitelist", None)
    extra_train_whitelist = Path(extra_whitelist_raw) if extra_whitelist_raw is not None else None
    extra_train_mask = str(getattr(args, "extra_train_mask", "all"))
    extra_train_count = 0
    if extra_train_pt_dir is not None:
        extra_recs = _load_extra_train_hard_negatives(
            extra_pt_dir=extra_train_pt_dir,
            cache_dir=args.cache_dir,
            whitelist_path=extra_train_whitelist,
            extra_mask_mode=extra_train_mask,
            val_recs=val_recs,
            test_recs=test_recs,
        )
        extra_train_count = len(extra_recs)
        train_recs = train_recs + extra_recs

    in_memory = bool(getattr(args, "in_memory", False))
    num_workers = int(getattr(args, "num_workers", 2)) if not in_memory else 0
    pin_memory = device.type == "cuda"
    max_batch_windows = int(getattr(args, "max_batch_windows", 8192))
    mil_q = int(getattr(args, "mil_q", 16))
    warmup_epochs = int(getattr(args, "warmup_epochs", 2))
    patience = int(getattr(args, "early_stopping_patience", 0))

    train_ds = ExtractedFeatureDataset(train_recs, in_memory=in_memory)
    val_ds = ExtractedFeatureDataset(val_recs, in_memory=in_memory)
    test_ds = ExtractedFeatureDataset(test_recs, in_memory=in_memory)

    train_sampler = LengthBucketBatchSampler(
        [r.length for r in train_recs],
        batch_size=args.batch_size,
        max_batch_windows=max_batch_windows,
        shuffle=True,
        seed=args.seed,
    )
    val_sampler = LengthBucketBatchSampler(
        [r.length for r in val_recs],
        batch_size=args.batch_size,
        max_batch_windows=max_batch_windows,
        shuffle=False,
        seed=args.seed,
    )
    test_sampler = LengthBucketBatchSampler(
        [r.length for r in test_recs],
        batch_size=args.batch_size,
        max_batch_windows=max_batch_windows,
        shuffle=False,
        seed=args.seed,
    )

    loader_kwargs: dict[str, Any] = {
        "collate_fn": collate_variable_length,
        "num_workers": num_workers,
        "pin_memory": pin_memory,
        "persistent_workers": num_workers > 0,
    }
    train_loader = DataLoader(train_ds, batch_sampler=train_sampler, worker_init_fn=_seed_worker, **loader_kwargs)
    val_loader = DataLoader(val_ds, batch_sampler=val_sampler, **loader_kwargs)
    test_loader = DataLoader(test_ds, batch_sampler=test_sampler, **loader_kwargs)

    label_weights, pos_weights = _compute_label_and_pos_weights(
        train_recs, mode=args.label_weight_mode, use_pos_weight=not args.no_pos_weight
    )
    label_weights = label_weights.to(device)
    if pos_weights is not None:
        pos_weights = pos_weights.to(device)

    sample_meta = train_recs[0].meta
    feature_dropout = float(getattr(args, "feature_dropout", 0.0))
    feature_noise_std = float(getattr(args, "feature_noise_std", 0.0))
    visual_modality_dropout = float(getattr(args, "visual_modality_dropout", 0.0))
    label_smoothing = float(getattr(args, "label_smoothing", 0.0))
    enforce_cross_domain_fpr = bool(getattr(args, "calibrate_cross_domain_fpr", False))
    domain_calibration = bool(getattr(args, "domain_calibration", False))
    eval_checkpoint_raw = getattr(args, "eval_checkpoint", None)
    eval_checkpoint = Path(eval_checkpoint_raw) if eval_checkpoint_raw is not None else None

    if eval_checkpoint is not None:
        if not eval_checkpoint.exists():
            raise FileNotFoundError(f"Evaluation checkpoint not found: {eval_checkpoint}")
        cfg_path = eval_checkpoint.parent / "model_config.json"
        if cfg_path.exists():
            cfg_data = json.loads(cfg_path.read_text(encoding="utf-8"))
            cfg = ModelConfig(**{k: v for k, v in cfg_data.items() if k in ModelConfig.__dataclass_fields__})
        else:
            cfg = ModelConfig(
                d_model=args.d_model,
                num_heads=args.num_heads,
                dropout=args.dropout,
                feature_dropout=feature_dropout,
                feature_noise_std=feature_noise_std,
                max_history=args.max_history,
                window_sec=float(sample_meta["window_sec"]) if "window_sec" in sample_meta else None,
                n_clip=int(sample_meta["n_clip"]) if "n_clip" in sample_meta else None,
            )
    else:
        cfg = ModelConfig(
            d_model=args.d_model,
            num_heads=args.num_heads,
            dropout=args.dropout,
            feature_dropout=feature_dropout,
            feature_noise_std=feature_noise_std,
            max_history=args.max_history,
            window_sec=float(sample_meta["window_sec"]) if "window_sec" in sample_meta else None,
            n_clip=int(sample_meta["n_clip"]) if "n_clip" in sample_meta else None,
        )
    model = CausalMultimodalClassifier(cfg).to(device)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    history: list[dict[str, Any]] = []

    if eval_checkpoint is not None:
        loaded_state = load_file(str(eval_checkpoint), device=str(device))
        model.load_state_dict(loaded_state)
        best_state: dict[str, torch.Tensor] | None = {k: v.detach().cpu().clone() for k, v in loaded_state.items()}
        print(f"Loaded checkpoint for eval-only calibration: {eval_checkpoint}")
    else:
        optimizer = _build_adamw_param_groups(model, lr=args.lr, weight_decay=args.weight_decay)
        scheduler = _build_scheduler(optimizer, epochs=args.epochs, warmup_epochs=warmup_epochs)
        scaler = torch.amp.GradScaler(device.type, enabled=use_amp)

        best_val_pr = -1.0
        best_state = None
        no_improve_epochs = 0

        for epoch in range(1, args.epochs + 1):
            train_sampler.set_epoch(epoch)
            model.train()
            epoch_losses: list[float] = []
            per_lbl_accum: collections.Counter[str] = collections.Counter()
            per_lbl_steps: collections.Counter[str] = collections.Counter()

            for batch in train_loader:
                vd = batch["v_dyn"].to(device, non_blocking=True)
                vs = batch["v_stat"].to(device, non_blocking=True)
                au = batch["audio"].to(device, non_blocking=True)
                sm = batch["seq_mask"].to(device, non_blocking=True)
                av = _apply_audio_modality_dropout(
                    batch["audio_valid"].to(device, non_blocking=True), args.audio_dropout, training=True
                )
                lb = batch["label"].to(device, non_blocking=True)
                mk = batch["mask"].to(device, non_blocking=True)
                sw = batch["sample_weight"].to(device, non_blocking=True)
                ln = batch["lengths"].to(device, non_blocking=True)
                vd_valid, vs_valid = _apply_visual_modality_dropout(sm, visual_modality_dropout, training=True)

                optimizer.zero_grad(set_to_none=True)
                with torch.amp.autocast(device.type, dtype=torch.float16, enabled=use_amp):
                    win_logits = model(
                        vd,
                        vs,
                        au,
                        seq_mask=sm,
                        audio_valid=av,
                        v_dyn_valid=vd_valid,
                        v_stat_valid=vs_valid,
                    )
                    vid_logits = mil_topk_pooling(win_logits, ln, q=mil_q)
                    bce_loss, per_lbl = masked_bce_two_level(
                        vid_logits,
                        lb,
                        mk,
                        label_weights=label_weights,
                        pos_weights=pos_weights,
                        label_smoothing=label_smoothing,
                        sample_weights=sw,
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
                for c_idx, cname in enumerate(LABEL_NAMES):
                    if bool((mk[:, c_idx] > 0.5).any().item()):
                        per_lbl_accum[cname] += per_lbl[cname]
                        per_lbl_steps[cname] += 1

            scheduler.step()
            val_preds = collect_predictions(model, val_loader, device, mil_q=mil_q)
            val_cal = calibrate_on_validation(
                val_preds,
                max_fpr=args.max_fpr,
                enforce_cross_domain_fpr=enforce_cross_domain_fpr,
                domain_calibration=domain_calibration,
            )
            val_metrics = evaluate_predictions(val_preds, val_cal)

            cd_fpr_vals = [
                v
                for ds_dict in val_metrics.get("cross_domain_fpr", {}).values()
                for v in ds_dict.values()
            ]
            val_cd_fpr_max = round(max(cd_fpr_vals), 4) if cd_fpr_vals else 0.0

            train_per_lbl = {
                cname: round(per_lbl_accum[cname] / per_lbl_steps[cname], 4)
                for cname in LABEL_NAMES
                if per_lbl_steps[cname] > 0
            }
            row = {
                "epoch": epoch,
                "lr": round(float(optimizer.param_groups[0]["lr"]), 6),
                "train_loss": round(float(np.mean(epoch_losses)), 4),
                "train_loss_per_label": train_per_lbl,
                "val_macro_pr_auc": val_metrics["macro_pr_auc"],
                "val_macro_f2": val_metrics["macro_f2"],
                "val_cross_domain_fpr_max": val_cd_fpr_max,
            }
            history.append(row)
            lbl_msg = " ".join(f"{k}={v:.4f}" for k, v in train_per_lbl.items())
            print(
                f"Epoch {epoch:02d}/{args.epochs} | loss={row['train_loss']:.4f} ({lbl_msg}) | "
                f"val_PR-AUC={row['val_macro_pr_auc']:.4f} | val_F2={row['val_macro_f2']:.4f} | "
                f"val_max_CDFPR={val_cd_fpr_max:.4f}"
            )

            if best_state is None or val_metrics["macro_pr_auc"] > best_val_pr:
                best_val_pr = val_metrics["macro_pr_auc"]
                best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
                save_file(
                    {k: v.contiguous() for k, v in best_state.items()},
                    str(args.out_dir / "best_model_fp32.safetensors"),
                )
                no_improve_epochs = 0
            else:
                no_improve_epochs += 1

            (args.out_dir / "history.json").write_text(json.dumps(history, indent=2), encoding="utf-8")
            if patience > 0 and no_improve_epochs >= patience:
                print(f"Early stopping at epoch {epoch} (no val_PR-AUC improvement for {patience} epochs).")
                break

        if best_state is None:
            raise RuntimeError("Training completed without producing a valid checkpoint")
        model.load_state_dict({k: v.to(device) for k, v in best_state.items()})

    # Final validation calibration + single-pass test evaluation
    val_preds = collect_predictions(model, val_loader, device, mil_q=mil_q)
    calibration = calibrate_on_validation(
        val_preds,
        max_fpr=args.max_fpr,
        q_med=args.hysteresis_q_med,
        q_high=args.hysteresis_q_high,
        enforce_cross_domain_fpr=enforce_cross_domain_fpr,
        domain_calibration=domain_calibration,
    )
    test_preds = collect_predictions(model, test_loader, device, mil_q=mil_q)
    test_metrics = evaluate_predictions(test_preds, calibration)
    threshold_sweep = {
        "val": compute_threshold_sweep(val_preds, calibration),
        "test": compute_threshold_sweep(test_preds, calibration),
    }

    if eval_checkpoint is None:
        train_eval_sampler = LengthBucketBatchSampler(
            [r.length for r in train_recs],
            batch_size=args.batch_size,
            max_batch_windows=max_batch_windows,
            shuffle=False,
            seed=args.seed,
        )
        train_eval_loader = DataLoader(train_ds, batch_sampler=train_eval_sampler, **loader_kwargs)
        train_preds = collect_predictions(model, train_eval_loader, device, mil_q=mil_q)
        shortcut_probe = run_dataset_shortcut_probe(train_preds, val_preds, seed=args.seed)
    else:
        shortcut_probe = {"status": "skipped_in_eval_checkpoint_mode"}

    manifest_path = getattr(args, "manifest", None)
    xd_win_metrics = (
        evaluate_xd_window_level(test_preds, args.xd_annotations, calibration, manifest_path=manifest_path)
        if args.xd_annotations is not None
        else None
    )

    ablation_l: list[dict[str, Any]] = []
    if args.ablation_L:
        for l_val in args.ablation_L:
            p_l = collect_predictions(model, test_loader, device, max_history=l_val, mil_q=mil_q)
            m_l = evaluate_predictions(p_l, calibration)
            ablation_l.append(
                {
                    "L": l_val,
                    "macro_pr_auc": m_l["macro_pr_auc"],
                    "macro_f2": m_l["macro_f2"],
                    "per_label": m_l["per_label"],
                    "by_dataset": m_l["by_dataset"],
                }
            )
        (args.out_dir / "ablation_L_report.json").write_text(json.dumps(ablation_l, indent=2), encoding="utf-8")

    # Export FP16 safetensors (only when trained, after finite check) + config + calibration + report
    if eval_checkpoint is None and best_state is not None:
        for name, ten in best_state.items():
            if not torch.isfinite(ten).all():
                raise ValueError(f"Non-finite parameter detected in best_state: {name}")
        fp16_state = {k: v.to(dtype=torch.float16).contiguous() for k, v in best_state.items()}
        save_file(fp16_state, str(args.out_dir / "model_fp16.safetensors"))
    (args.out_dir / "model_config.json").write_text(json.dumps(cfg.to_dict(), indent=2), encoding="utf-8")
    (args.out_dir / "calibration.json").write_text(json.dumps(calibration, indent=2), encoding="utf-8")

    train_config = {
        "eval_checkpoint": str(eval_checkpoint) if eval_checkpoint is not None else None,
        "epochs": args.epochs,
        "warmup_epochs": warmup_epochs,
        "early_stopping_patience": patience,
        "batch_size": args.batch_size,
        "lr": args.lr,
        "weight_decay": args.weight_decay,
        "dropout": args.dropout,
        "feature_dropout": feature_dropout,
        "feature_noise_std": feature_noise_std,
        "audio_dropout": args.audio_dropout,
        "visual_modality_dropout": visual_modality_dropout,
        "label_smoothing": label_smoothing,
        "smoothness_weight": args.smoothness_weight,
        "sparsity_weight": args.sparsity_weight,
        "share_safe_negatives": share_safe,
        "safe_share_exclude": sorted(safe_share_exclude),
        "cross_domain_neg_weight": cross_domain_neg_weight,
        "calibrate_cross_domain_fpr": enforce_cross_domain_fpr,
        "domain_calibration": domain_calibration,
        "extra_train_pt_dir": str(extra_train_pt_dir) if extra_train_pt_dir is not None else None,
        "extra_train_mask": extra_train_mask if extra_train_pt_dir is not None else None,
        "extra_train_count": extra_train_count,
        "max_history": args.max_history,
        "mil_q": mil_q,
        "seed": args.seed,
    }
    full_report = {
        "train_config": train_config,
        "history": history,
        "calibration": calibration,
        "test_metrics": test_metrics,
        "threshold_sweep": threshold_sweep,
        "shortcut_probe": shortcut_probe,
        "xd_window_level": xd_win_metrics,
        "ablation_L": ablation_l,
    }
    (args.out_dir / "training_report.json").write_text(json.dumps(full_report, indent=2), encoding="utf-8")
    print("\n=== CALIBRATION SUMMARY ===")
    print(json.dumps(calibration, indent=2, ensure_ascii=False))
    print("\n=== TEST EVALUATION SUMMARY ===")
    print(json.dumps(test_metrics, indent=2, ensure_ascii=False))
    print("\n=== THRESHOLD SWEEP (disturbed-youtube-kids & elsagate) ===")
    for split_name in ("val", "test"):
        for ds_name in ("disturbed-youtube-kids", "elsagate"):
            rows = threshold_sweep[split_name].get(ds_name)
            if not rows:
                continue
            print(f"[{split_name}] {ds_name}:")
            print("  tau  |  prec  | recall |   f2   |  fpr")
            for r in rows:
                print(f"  {r['tau']:.2f} | {r['precision']:.4f} | {r['recall']:.4f} | {r['f2']:.4f} | {r['fpr']:.4f}")
    print("\n=== DATASET SHORTCUT PROBE ===")
    print(json.dumps(shortcut_probe, indent=2))
    return full_report


def main() -> None:
    parser = argparse.ArgumentParser(description="Train Online Causal Multimodal Classifier.")
    parser.add_argument("--pt-dir", type=Path, required=True)
    parser.add_argument("--datasets", nargs="*", default=None, help="Optional dataset subdirs under --pt-dir")
    parser.add_argument("--manifest", type=Path, default=None, help="Optional manifest.json for XD source_stem lookup")
    parser.add_argument("--cache-dir", type=Path, default=Path("/content/pt_cache"))
    parser.add_argument("--out-dir", type=Path, default=Path("runs/causal_fusion"))
    parser.add_argument("--epochs", type=int, default=20)
    parser.add_argument("--warmup-epochs", type=int, default=2)
    parser.add_argument("--early-stopping-patience", type=int, default=0)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--max-batch-windows", type=int, default=8192)
    parser.add_argument("--num-workers", type=int, default=2)
    parser.add_argument("--in-memory", action="store_true")
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--weight-decay", type=float, default=1e-2)
    parser.add_argument("--d-model", type=int, default=256)
    parser.add_argument("--num-heads", type=int, default=4)
    parser.add_argument("--dropout", type=float, default=0.2)
    parser.add_argument("--feature-dropout", type=float, default=0.0)
    parser.add_argument("--feature-noise-std", type=float, default=0.0)
    parser.add_argument("--max-history", type=int, default=16, help="Causal history windows L (16 * 2s = 32s)")
    parser.add_argument("--mil-q", type=int, default=16)
    parser.add_argument("--audio-dropout", type=float, default=0.25)
    parser.add_argument("--visual-modality-dropout", type=float, default=0.0)
    parser.add_argument("--label-smoothing", type=float, default=0.0)
    parser.add_argument("--smoothness-weight", type=float, default=0.0)
    parser.add_argument("--sparsity-weight", type=float, default=0.0)
    parser.add_argument("--share-safe-negatives", action="store_true")
    parser.add_argument("--safe-share-exclude", nargs="*", default=[])
    parser.add_argument("--cross-domain-neg-weight", type=float, default=1.0)
    parser.add_argument("--calibrate-cross-domain-fpr", action="store_true")
    parser.add_argument("--domain-calibration", action="store_true")
    parser.add_argument("--eval-checkpoint", type=Path, default=None, help="Load .safetensors checkpoint for eval/calibration only")
    parser.add_argument("--extra-train-pt-dir", type=Path, default=None, help="Extra Hard-Negative .pt/.tar dir added to train only")
    parser.add_argument("--extra-train-whitelist", type=Path, default=None, help="selected_ids.json whitelist for --extra-train-pt-dir")
    parser.add_argument("--extra-train-mask", choices=("all", "disturbing_only"), default="all")
    parser.add_argument("--label-weight-mode", choices=("sqrt_inv", "uniform"), default="sqrt_inv")
    parser.add_argument("--no-pos-weight", action="store_true")
    parser.add_argument("--max-fpr", type=float, default=0.10)
    parser.add_argument("--hysteresis-q-med", type=float, default=0.97)
    parser.add_argument("--hysteresis-q-high", type=float, default=0.995)
    parser.add_argument("--xd-annotations", type=Path, default=None)
    parser.add_argument("--ablation-L", nargs="*", type=int, default=[4, 8, 16, 32])
    parser.add_argument("--allow-missing-splits", action="store_true")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    train_and_evaluate(args)


if __name__ == "__main__":
    main()
