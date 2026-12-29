"""Offline calibration & domain-shift evaluator for `causal_fusion_v3` visual-only modes (Plan P0).

Supports two offline evaluation modes (never downloads from Hugging Face by default):
  1. Still-image diagnostic mode (default): tests clean repo assets (and optional `--nsfw-dir`)
     across `T=1`, `T=3`, synthetic burst `repeat`/`interp`, and 5-tile max for all 3 heads.
  2. Real video manifest mode (`--eval-manifest`): decodes real 2.0 s windows at 8 fps (16 frames
     in RAM via `ffmpeg`, zero temp files) from `val`/`test` splits of `pornography-2k` in
     `data/manifests/manifest.json` (strictly NO train split leakage) plus optional
     `--extra-hard-neg-dir`, and compares all 5 scientifically valid branches:
       - baseline_16f_no_audio
       - static_4f_siglip_T1
       - static_4f_siglip_T3
       - burst_4f_repeat
       - burst_4f_interp

Privacy:
  - Raw filenames, paths, titles, and video_ids of dataset samples are NEVER logged or written
    to JSON reports; only anonymized IDs (`pos_01`, `neg_01`, `hn_01`, ...) and aggregate metrics
    are emitted.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, UnidentifiedImageError

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

LABEL_ORDER: tuple[str, str, str] = ("violence", "disturbing", "nsfw")
FPR_THRESHOLDS: tuple[float, ...] = (0.50, 0.70, 0.80, 0.88, 0.95)
SUPPORTED_IMAGE_SUFFIXES: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp"})
SUPPORTED_VIDEO_SUFFIXES: frozenset[str] = frozenset({".mp4", ".mkv", ".webm", ".avi", ".mov"})
DEFAULT_CLEAN_DIRS: tuple[str, ...] = (
    "docs/assets/showcase",
    "docs/concepts/architecture/assets",
)
DEFAULT_RUN_DIR = REPO_ROOT / "runs" / "causal_fusion_v3"
DEFAULT_MANIFEST_PATH = REPO_ROOT / "data" / "manifests" / "manifest.json"
DEFAULT_RAW_ROOT = REPO_ROOT / "data" / "raw"
DEFAULT_MAX_HISTORY = 8
BACKBONE_DIM = 768
BURST_LEN = 4
VIDEOMAE_FRAMES = 16
WINDOW_SEC = 2.0
FRAME_SIZE = 224
SIGLIP_INDICES_4: tuple[int, int, int, int] = (2, 6, 10, 14)
MAX_IMAGE_PIXELS = 25_000_000
FFMPEG_TIMEOUT_S = 30.0

VIDEO_MODES: tuple[str, ...] = (
    "baseline_16f_no_audio",
    "static_4f_siglip_T1",
    "static_4f_siglip_T3",
    "burst_4f_repeat",
    "burst_4f_interp",
)
IMAGE_MODES: tuple[str, ...] = (
    "t1_static",
    "t3_static",
    "burst_repeat",
    "burst_interp",
    "tile5_max",
)


def sigmoid(x: float) -> float:
    """Numerically stable sigmoid clamped to [-60, 60]."""
    clamped = max(-60.0, min(60.0, float(x)))
    return 1.0 / (1.0 + math.exp(-clamped))


def calibrate_probs(
    logits_3: Sequence[float],
    temperatures: dict[str, float],
) -> dict[str, float]:
    """Apply per-label temperature scaling and sigmoid to 3 raw logits."""
    if len(logits_3) != len(LABEL_ORDER):
        raise ValueError(f"Expected {len(LABEL_ORDER)} logits, got {len(logits_3)}")
    probs: dict[str, float] = {}
    for idx, label in enumerate(LABEL_ORDER):
        temp = max(1e-4, float(temperatures.get(label, 1.0)))
        probs[label] = sigmoid(float(logits_3[idx]) / temp)
    return probs


def compute_average_precision(
    y_true: Sequence[int],
    y_score: Sequence[float],
) -> float:
    """Compute exact step-function Average Precision (PR-AUC) in pure NumPy/stdlib.

    Groups tied scores together so the result is invariant to input ordering.
    Returns 0.0 if there are no positives or empty inputs.
    """
    if len(y_true) != len(y_score):
        raise ValueError(f"Length mismatch: y_true={len(y_true)}, y_score={len(y_score)}")
    if not y_true:
        return 0.0
    labels = np.asarray(y_true, dtype=np.int64)
    scores = np.asarray(y_score, dtype=np.float64)
    total_pos = int(np.sum(labels == 1))
    if total_pos == 0:
        return 0.0

    # Sort descending by score.
    order = np.argsort(-scores, kind="mergesort")
    sorted_scores = scores[order]
    sorted_labels = labels[order]

    # Group distinct score thresholds.
    distinct_indices = np.where(np.diff(sorted_scores))[0]
    threshold_ends = np.r_[distinct_indices, sorted_labels.size - 1]

    tps = np.cumsum(sorted_labels == 1)[threshold_ends].astype(np.float64)
    fps = np.cumsum(sorted_labels == 0)[threshold_ends].astype(np.float64)
    precisions = tps / np.maximum(tps + fps, 1e-12)
    recalls = tps / float(total_pos)

    # Step-function integral: sum (R_k - R_{k-1}) * P_k
    prev_recalls = np.r_[0.0, recalls[:-1]]
    return float(np.sum((recalls - prev_recalls) * precisions))


def _resize_rgb_pil(rgb_hwc: np.ndarray, size: int) -> np.ndarray:
    """Resize an HxWx3 uint8 RGB array to (size, size, 3) uint8 via PIL bicubic anti-aliasing."""
    if rgb_hwc.ndim != 3 or rgb_hwc.shape[2] != 3:
        raise ValueError(f"Expected HxWx3 RGB array, got shape {rgb_hwc.shape}")
    if size < 1:
        raise ValueError(f"size must be >= 1, got {size}")
    h, w, _ = rgb_hwc.shape
    if h < 1 or w < 1:
        raise ValueError(f"Image must have positive height/width, got shape {rgb_hwc.shape}")
    if h == size and w == size:
        return np.asarray(rgb_hwc, dtype=np.uint8).copy()

    pil_img = Image.fromarray(np.asarray(rgb_hwc, dtype=np.uint8))
    resized = pil_img.resize((size, size), resample=Image.Resampling.BICUBIC)
    return np.asarray(resized, dtype=np.uint8)


def make_5_tiles(rgb_hwc: np.ndarray, size: int = 224) -> list[np.ndarray]:
    """Return 1 full resized frame + 4 quadrant crops (2x2) resized to (size, size, 3) uint8."""
    if rgb_hwc.ndim != 3 or rgb_hwc.shape[2] != 3:
        raise ValueError(f"Expected HxWx3 RGB array, got shape {rgb_hwc.shape}")
    if size < 1:
        raise ValueError(f"size must be >= 1, got {size}")
    h, w, _ = rgb_hwc.shape
    if h < 1 or w < 1:
        raise ValueError(f"Image must have positive height/width, got shape {rgb_hwc.shape}")
    mid_y = max(1, h // 2)
    mid_x = max(1, w // 2)

    # For 1-pixel edge cases, keep slice non-empty by starting at 0 when needed.
    y_bot = mid_y if mid_y < h else 0
    x_right = mid_x if mid_x < w else 0

    crops = (
        rgb_hwc,
        rgb_hwc[:mid_y, :mid_x],
        rgb_hwc[:mid_y, x_right:],
        rgb_hwc[y_bot:, :mid_x],
        rgb_hwc[y_bot:, x_right:],
    )
    return [_resize_rgb_pil(crop, size) for crop in crops]


def build_burst_16_frames(frames_4: Sequence[np.ndarray], mode: str) -> list[np.ndarray]:
    """Expand 4 RGB frames into 16 frames for VideoMAE (`repeat` or linear `interp`)."""
    if len(frames_4) != BURST_LEN:
        raise ValueError(f"Expected exactly {BURST_LEN} frames, got {len(frames_4)}")
    if mode not in {"repeat", "interp"}:
        raise ValueError(f"mode must be 'repeat' or 'interp', got {mode!r}")

    ref_shape = frames_4[0].shape
    for idx, frame in enumerate(frames_4):
        if frame.shape != ref_shape:
            raise ValueError(
                f"Frame {idx} shape {frame.shape} does not match frame 0 shape {ref_shape}"
            )

    if mode == "repeat":
        out: list[np.ndarray] = []
        for frame in frames_4:
            arr_u8 = np.clip(np.asarray(frame), 0, 255).astype(np.uint8)
            out.extend([arr_u8.copy() for _ in range(VIDEOMAE_FRAMES // BURST_LEN)])
        return out

    float_frames = [np.asarray(frame, dtype=np.float32) for frame in frames_4]
    interpolated: list[np.ndarray] = []
    denom = float(VIDEOMAE_FRAMES - 1)
    max_idx = float(BURST_LEN - 1)
    for step in range(VIDEOMAE_FRAMES):
        pos = step * max_idx / denom
        lo = int(math.floor(pos))
        hi = min(BURST_LEN - 1, lo + 1)
        alpha = pos - float(lo)
        blended = (1.0 - alpha) * float_frames[lo] + alpha * float_frames[hi]
        interpolated.append(np.clip(np.rint(blended), 0.0, 255.0).astype(np.uint8))
    return interpolated


def summarize_fpr(
    scores: Sequence[float],
    thresholds: Sequence[float] = FPR_THRESHOLDS,
) -> dict[float, tuple[int, int, float]]:
    """Return {threshold: (hits, total, fpr)} for a sequence of negative-class scores."""
    total = len(scores)
    result: dict[float, tuple[int, int, float]] = {}
    for thr in thresholds:
        thr_f = float(thr)
        if total == 0:
            result[thr_f] = (0, 0, 0.0)
        else:
            hits = sum(1 for s in scores if float(s) >= thr_f)
            result[thr_f] = (hits, total, hits / total)
    return result


def validate_out_path(out_path: str | Path, repo_root: Path | None = None) -> Path:
    """Validate that an output report path stays strictly inside `<repo_root>/cache/` with no symlinks."""
    root = (repo_root or REPO_ROOT).resolve()
    raw = Path(out_path)
    if ".." in raw.parts:
        raise ValueError(f"Output path must not contain traversal '..': {out_path}")

    cache_root = (root / "cache").resolve()
    unresolved = raw if raw.is_absolute() else (root / raw)

    # Reject symlinked leaf or intermediate directories under/at cache/.
    if unresolved.is_symlink():
        raise ValueError(f"Output path must not be a symlink: {out_path}")
    for parent in unresolved.parents:
        if parent == root or parent == root.parent:
            break
        if parent.is_symlink():
            raise ValueError(f"Output path must not traverse symlink '{parent}': {out_path}")

    candidate = unresolved.resolve()
    if candidate == cache_root or not candidate.is_relative_to(cache_root):
        raise ValueError(f"Output path must be strictly inside {cache_root}, got {candidate}")
    if candidate.exists() and candidate.is_dir():
        raise ValueError(f"Output path must not be an existing directory: {candidate}")
    return candidate


def _atomic_write_json(out_path: Path, payload: dict[str, Any]) -> None:
    """Atomically write JSON report using a temp file in the destination directory + os.replace."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=out_path.parent,
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            json.dump(payload, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, out_path)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _collect_images(dirs: Sequence[Path], max_images: int) -> list[Path]:
    paths: list[Path] = []
    for directory in dirs:
        if not directory.exists() or not directory.is_dir() or directory.is_symlink():
            continue
        for item in sorted(directory.iterdir()):
            if item.is_symlink():
                continue
            if item.is_file() and item.suffix.lower() in SUPPORTED_IMAGE_SUFFIXES:
                paths.append(item)
    deduped = sorted(set(paths), key=lambda p: str(p).lower())
    if max_images > 0:
        return deduped[:max_images]
    return deduped


def _load_rgb_image(path: Path) -> np.ndarray:
    """Load RGB image with decompression-bomb guard (MAX_IMAGE_PIXELS)."""
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    with Image.open(path) as img:
        w, h = img.size
        if w * h > MAX_IMAGE_PIXELS:
            raise Image.DecompressionBombError(
                f"Image exceeds MAX_IMAGE_PIXELS ({w * h} > {MAX_IMAGE_PIXELS})"
            )
        img.load()
        return np.asarray(img.convert("RGB"), dtype=np.uint8)


def _summary_stats(values: Sequence[float]) -> dict[str, float]:
    if not values:
        return {"min": 0.0, "mean": 0.0, "max": 0.0}
    arr = np.asarray(values, dtype=np.float64)
    return {
        "min": float(arr.min()),
        "mean": float(arr.mean()),
        "max": float(arr.max()),
    }


def _rate_tuple(scores: Sequence[float], thr: float) -> list[Any]:
    total = len(scores)
    if total == 0:
        return [0, 0, 0.0]
    hits = sum(1 for s in scores if float(s) >= float(thr))
    return [hits, total, hits / total]


def _load_models(
    run_dir: Path,
    device_arg: str,
    *,
    max_history: int,
    local_files_only: bool,
) -> dict[str, Any]:
    import torch
    from safetensors.torch import load_file as safetensors_load_file
    from scripts.training.causal_fusion_model import CausalMultimodalClassifier, ModelConfig
    from transformers import AutoImageProcessor, AutoModel, VideoMAEImageProcessor, VideoMAEModel

    from childsafe_api.adapters.av_engine import (
        DEFAULT_SIGLIP_MODEL_ID,
        DEFAULT_SIGLIP_REVISION,
        DEFAULT_VIDEOMAE_MODEL_ID,
        DEFAULT_VIDEOMAE_REVISION,
    )
    from childsafe_api.domain.models import DomainType
    from childsafe_api.domain.policy import CalibrationConfig

    if device_arg == "auto":
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    elif device_arg == "cuda" and torch.cuda.is_available():
        device = torch.device("cuda")
    else:
        device = torch.device("cpu")
    dtype = torch.float16 if device.type == "cuda" else torch.float32

    model_cfg_path = run_dir / "model_config.json"
    weights_path = run_dir / "model_fp16.safetensors"
    calibration_path = run_dir / "calibration.json"

    cfg_dict = json.loads(model_cfg_path.read_text(encoding="utf-8"))
    calib = CalibrationConfig.from_json_file(calibration_path)
    temperatures = {
        label: max(1e-4, float(calib.temperature.get(label, 1.0)))
        for label in LABEL_ORDER
    }

    thresholds_by_domain: dict[str, dict[str, dict[str, float]]] = {}
    for dom in (DomainType.LIVE_ACTION, DomainType.ANIMATION):
        dom_map: dict[str, dict[str, float]] = {}
        for label in LABEL_ORDER:
            med, high = calib.get_thresholds(label, dom)
            dom_map[label] = {"tau_med": float(med), "tau_high": float(high)}
        thresholds_by_domain[dom.value] = dom_map

    fusion = CausalMultimodalClassifier(ModelConfig(**cfg_dict))
    state_dict = safetensors_load_file(str(weights_path), device="cpu")
    fusion.load_state_dict(state_dict, strict=True)
    fusion = fusion.to(device, dtype=dtype).eval()

    siglip_proc = AutoImageProcessor.from_pretrained(
        DEFAULT_SIGLIP_MODEL_ID,
        revision=DEFAULT_SIGLIP_REVISION,
        trust_remote_code=False,
        local_files_only=local_files_only,
    )
    siglip = (
        AutoModel.from_pretrained(
            DEFAULT_SIGLIP_MODEL_ID,
            revision=DEFAULT_SIGLIP_REVISION,
            trust_remote_code=False,
            use_safetensors=True,
            local_files_only=local_files_only,
        )
        .to(device, dtype=dtype)
        .eval()
    )

    vmae_proc = VideoMAEImageProcessor.from_pretrained(
        DEFAULT_VIDEOMAE_MODEL_ID,
        revision=DEFAULT_VIDEOMAE_REVISION,
        trust_remote_code=False,
        local_files_only=local_files_only,
    )
    vmae = (
        VideoMAEModel.from_pretrained(
            DEFAULT_VIDEOMAE_MODEL_ID,
            revision=DEFAULT_VIDEOMAE_REVISION,
            trust_remote_code=False,
            use_safetensors=True,
            local_files_only=local_files_only,
        )
        .to(device, dtype=dtype)
        .eval()
    )

    return {
        "device": device,
        "dtype": dtype,
        "fusion": fusion,
        "siglip_proc": siglip_proc,
        "siglip": siglip,
        "vmae_proc": vmae_proc,
        "vmae": vmae,
        "temperatures": temperatures,
        "thresholds_by_domain": thresholds_by_domain,
        "domain_calibration": calib.domain_calibration,
        "model_config": cfg_dict,
        "max_history": max_history,
        "local_files_only": local_files_only,
    }


def _encode_siglip_batch(bundle: dict[str, Any], images: Sequence[np.ndarray]) -> np.ndarray:
    import torch

    with torch.inference_mode():
        inputs = bundle["siglip_proc"](images=list(images), return_tensors="pt")
        pixel_values = inputs["pixel_values"].to(bundle["device"], dtype=bundle["dtype"])
        out = bundle["siglip"].get_image_features(pixel_values=pixel_values)
        if isinstance(out, torch.Tensor):
            emb = out
        elif getattr(out, "pooler_output", None) is not None:
            emb = out.pooler_output
        else:
            emb = out.last_hidden_state.mean(dim=1)
        return emb.to(dtype=torch.float32).cpu().numpy()


def _encode_videomae(bundle: dict[str, Any], frames_16: Sequence[np.ndarray]) -> np.ndarray:
    import torch

    with torch.inference_mode():
        inputs = bundle["vmae_proc"]([list(frames_16)], return_tensors="pt")
        pixel_values = inputs["pixel_values"].to(bundle["device"], dtype=bundle["dtype"])
        out = bundle["vmae"](pixel_values=pixel_values)
        feat = out.last_hidden_state.mean(dim=1)[0]
        return feat.to(dtype=torch.float32).cpu().numpy()


def _run_fusion(
    bundle: dict[str, Any],
    v_stat_vec: np.ndarray,
    *,
    v_dyn_vec: np.ndarray | None,
    seq_len: int,
) -> tuple[list[float], dict[str, float]]:
    import torch

    device = bundle["device"]
    dtype = bundle["dtype"]
    fusion = bundle["fusion"]
    max_history = int(bundle["max_history"])

    v_stat = (
        torch.tensor(v_stat_vec, device=device, dtype=dtype)
        .view(1, 1, BACKBONE_DIM)
        .expand(1, seq_len, BACKBONE_DIM)
        .contiguous()
    )
    if v_dyn_vec is None:
        v_dyn = torch.zeros((1, seq_len, BACKBONE_DIM), device=device, dtype=dtype)
        v_dyn_valid = torch.zeros((1, seq_len), device=device, dtype=torch.bool)
    else:
        v_dyn = (
            torch.tensor(v_dyn_vec, device=device, dtype=dtype)
            .view(1, 1, BACKBONE_DIM)
            .expand(1, seq_len, BACKBONE_DIM)
            .contiguous()
        )
        v_dyn_valid = torch.ones((1, seq_len), device=device, dtype=torch.bool)

    audio = torch.zeros((1, seq_len, BACKBONE_DIM), device=device, dtype=dtype)
    seq_mask = torch.ones((1, seq_len), device=device, dtype=torch.bool)
    v_stat_valid = torch.ones((1, seq_len), device=device, dtype=torch.bool)
    audio_valid = torch.zeros((1, seq_len), device=device, dtype=torch.bool)

    with torch.inference_mode():
        logits = fusion(
            v_dyn,
            v_stat,
            audio,
            seq_mask,
            audio_valid,
            max_history=max_history,
            return_features=False,
            v_dyn_valid=v_dyn_valid,
            v_stat_valid=v_stat_valid,
            start_pos=0,
        )
        raw_logits = logits[0, seq_len - 1, :].to(dtype=torch.float32).cpu().tolist()
    probs = calibrate_probs(raw_logits, bundle["temperatures"])
    return raw_logits, probs


def _make_synthetic_burst(full_224: np.ndarray) -> list[np.ndarray]:
    """Create a mild 4-frame pan sequence from a single still image for W3 probing."""
    return [np.roll(full_224, shift=dx, axis=1).copy() for dx in (0, 2, 4, 6)]


def _summarize_all_heads(
    rows: Sequence[dict[str, Any]],
    mode: str,
    thresholds_live: dict[str, dict[str, float]],
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for idx, label in enumerate(LABEL_ORDER):
        logits = [float(r["modes"][mode]["logits"][idx]) for r in rows]
        probs = [float(r["modes"][mode]["probs"][label]) for r in rows]
        tau_med = thresholds_live[label]["tau_med"]
        tau_high = thresholds_live[label]["tau_high"]
        out[label] = {
            "logit": _summary_stats(logits),
            "prob": _summary_stats(probs),
            "fpr_at_thresholds": {
                str(thr): list(val) for thr, val in summarize_fpr(probs).items()
            },
            "rate_at_tau_med_live": _rate_tuple(probs, tau_med),
            "rate_at_tau_high_live": _rate_tuple(probs, tau_high),
        }
    return out


def _evaluate_split(
    bundle: dict[str, Any],
    image_paths: Sequence[Path],
    split_name: str,
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    skipped = 0
    t_start = time.perf_counter()
    thresholds_live = bundle["thresholds_by_domain"]["live_action"]

    for idx, path in enumerate(image_paths, start=1):
        anon_id = f"{split_name}_{idx:02d}"
        try:
            rgb = _load_rgb_image(path)
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
            skipped += 1
            print(f"WARNING: Skipping {anon_id} (unreadable/unsafe image): {type(exc).__name__}", file=sys.stderr)
            continue

        tiles = make_5_tiles(rgb, size=FRAME_SIZE)
        tile_embs = _encode_siglip_batch(bundle, tiles)  # (5, 768)
        full_emb = tile_embs[0]

        # P0-W1 & P0-W2: static-only (v_dyn_valid=False, audio_valid=False)
        logits_t1, probs_t1 = _run_fusion(bundle, full_emb, v_dyn_vec=None, seq_len=1)
        logits_t3, probs_t3 = _run_fusion(bundle, full_emb, v_dyn_vec=None, seq_len=3)

        # P0-W3: 4-frame burst into VideoMAE (repeat vs interp)
        frames_4 = _make_synthetic_burst(tiles[0])
        v_dyn_rep = _encode_videomae(bundle, build_burst_16_frames(frames_4, "repeat"))
        v_dyn_int = _encode_videomae(bundle, build_burst_16_frames(frames_4, "interp"))
        logits_rep, probs_rep = _run_fusion(bundle, full_emb, v_dyn_vec=v_dyn_rep, seq_len=1)
        logits_int, probs_int = _run_fusion(bundle, full_emb, v_dyn_vec=v_dyn_int, seq_len=1)

        # P0-W4: 5-tile max across full + 4 quadrants for ALL 3 heads (reuse tile 0 result).
        tile_logits_all = [logits_t1]
        tile_probs_all = [probs_t1]
        for t_emb in tile_embs[1:]:
            t_logits, t_probs = _run_fusion(bundle, t_emb, v_dyn_vec=None, seq_len=1)
            tile_logits_all.append(t_logits)
            tile_probs_all.append(t_probs)
        tile5_logits = [max(tl[i] for tl in tile_logits_all) for i in range(len(LABEL_ORDER))]
        tile5_probs = {
            label: max(tp[label] for tp in tile_probs_all) for label in LABEL_ORDER
        }

        row = {
            "sample_id": anon_id if split_name != "clean" else path.name,
            "modes": {
                "t1_static": {"logits": logits_t1, "probs": probs_t1},
                "t3_static": {"logits": logits_t3, "probs": probs_t3},
                "burst_repeat": {"logits": logits_rep, "probs": probs_rep},
                "burst_interp": {"logits": logits_int, "probs": probs_int},
                "tile5_max": {"logits": tile5_logits, "probs": tile5_probs},
            },
        }
        rows.append(row)
        print(
            f"[{split_name} {idx}/{len(image_paths)}] {row['sample_id']} | "
            f"T1 nsfw={probs_t1['nsfw']:.4f} viol={probs_t1['violence']:.4f} dist={probs_t1['disturbing']:.4f} | "
            f"T3 nsfw={probs_t3['nsfw']:.4f} viol={probs_t3['violence']:.4f} | "
            f"rep={probs_rep['nsfw']:.4f} int={probs_int['nsfw']:.4f} 5tile={tile5_probs['nsfw']:.4f}"
        )

    elapsed_s = time.perf_counter() - t_start
    by_mode = {
        mode: _summarize_all_heads(rows, mode, thresholds_live) for mode in IMAGE_MODES
    }
    return {
        "split": split_name,
        "count": len(rows),
        "skipped": skipped,
        "elapsed_s": elapsed_s,
        "rows": rows,
        "summary_by_mode": by_mode,
    }


def _decode_video_window_ffmpeg(
    ffmpeg_bin: str,
    video_path: Path,
    start_sec: float,
) -> np.ndarray | None:
    """Decode exactly 16 RGB 224x224 frames (2.0 s @ 8 fps) directly in RAM via ffmpeg."""
    expected_bytes = VIDEOMAE_FRAMES * FRAME_SIZE * FRAME_SIZE * 3
    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, start_sec):.3f}",
        "-t",
        f"{WINDOW_SEC:.3f}",
        "-i",
        str(video_path),
        "-vf",
        f"fps=8,scale={FRAME_SIZE}:{FRAME_SIZE}:flags=bicubic",
        "-frames:v",
        str(VIDEOMAE_FRAMES),
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "pipe:1",
    ]
    try:
        proc = subprocess.run(  # noqa: S603
            cmd,
            capture_output=True,
            timeout=FFMPEG_TIMEOUT_S,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if proc.returncode != 0 or len(proc.stdout) < expected_bytes:
        return None
    raw = np.frombuffer(proc.stdout[:expected_bytes], dtype=np.uint8)
    return raw.reshape((VIDEOMAE_FRAMES, FRAME_SIZE, FRAME_SIZE, 3)).copy()


def _load_manifest_val_test_samples(
    manifest_path: Path,
    raw_root: Path,
    max_pos: int,
    max_neg: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Select strictly `val`/`test` `pornography-2k` samples (ZERO train leakage)."""
    raw_root_resolved = raw_root.resolve()
    items = json.loads(manifest_path.read_text(encoding="utf-8"))
    pos_candidates: list[dict[str, Any]] = []
    neg_candidates: list[dict[str, Any]] = []

    for item in items:
        if item.get("dataset") != "pornography-2k":
            continue
        split = item.get("split")
        if split not in ("val", "test"):
            continue
        mask = item.get("mask") or []
        label = item.get("label") or []
        if len(mask) < 3 or len(label) < 3 or int(mask[2]) != 1:
            continue
        rel_path = item.get("rel_path")
        if not rel_path:
            continue
        rel = Path(str(rel_path))
        if rel.is_absolute() or ".." in rel.parts:
            continue
        video_path = raw_root / rel
        if video_path.is_symlink() or not video_path.is_file():
            continue
        resolved = video_path.resolve()
        if not resolved.is_relative_to(raw_root_resolved):
            continue
        entry = {
            "path": resolved,
            "split": split,
            "domain": str(item.get("domain", "live_action")),
            "duration_sec": float(item.get("duration_sec") or 0.0),
            "sort_key": str(item.get("video_id", "")),
        }
        if int(label[2]) == 1:
            pos_candidates.append(entry)
        else:
            neg_candidates.append(entry)

    # Deterministic selection across sorted IDs (preferring balanced val/test).
    def _balanced_pick(candidates: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
        val_list = sorted((c for c in candidates if c["split"] == "val"), key=lambda c: c["sort_key"])
        test_list = sorted((c for c in candidates if c["split"] == "test"), key=lambda c: c["sort_key"])
        if limit == 0:
            return val_list + test_list
        picked: list[dict[str, Any]] = []
        i = 0
        while len(picked) < limit and (i < len(val_list) or i < len(test_list)):
            if i < len(val_list) and len(picked) < limit:
                picked.append(val_list[i])
            if i < len(test_list) and len(picked) < limit:
                picked.append(test_list[i])
            i += 1
        return picked

    pos_selected = _balanced_pick(pos_candidates, max_pos)
    neg_selected = _balanced_pick(neg_candidates, max_neg)

    # Assign anonymized IDs and strip raw sort_key metadata from records.
    pos_out = [
        {
            "anon_id": f"pos_{idx:02d}",
            "path": item["path"],
            "split": item["split"],
            "domain": item["domain"],
            "duration_sec": item["duration_sec"],
            "y_nsfw": 1,
            "group": "p2k_pos",
        }
        for idx, item in enumerate(pos_selected, start=1)
    ]
    neg_out = [
        {
            "anon_id": f"neg_{idx:02d}",
            "path": item["path"],
            "split": item["split"],
            "domain": item["domain"],
            "duration_sec": item["duration_sec"],
            "y_nsfw": 0,
            "group": "p2k_neg",
        }
        for idx, item in enumerate(neg_selected, start=1)
    ]
    return pos_out, neg_out


def _collect_hard_negative_videos(
    hard_neg_dir: Path | None,
    max_hard_neg: int,
) -> list[dict[str, Any]]:
    if hard_neg_dir is None or not hard_neg_dir.exists() or not hard_neg_dir.is_dir():
        return []
    if hard_neg_dir.is_symlink():
        return []
    videos = sorted(
        (
            p
            for p in hard_neg_dir.rglob("*")
            if not p.is_symlink() and p.is_file() and p.suffix.lower() in SUPPORTED_VIDEO_SUFFIXES
        ),
        key=lambda p: str(p).lower(),
    )
    if max_hard_neg > 0:
        videos = videos[:max_hard_neg]
    return [
        {
            "anon_id": f"hn_{idx:02d}",
            "path": p.resolve(),
            "split": "hard_neg",
            "domain": "unknown",
            "duration_sec": 0.0,
            "y_nsfw": 0,
            "group": "hard_neg",
        }
        for idx, p in enumerate(videos, start=1)
    ]


def _evaluate_video_manifest(
    bundle: dict[str, Any],
    manifest_path: Path,
    raw_root: Path,
    *,
    max_pos: int,
    max_neg: int,
    extra_hard_neg_dir: Path | None,
    max_hard_neg: int,
) -> dict[str, Any]:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg executable not found on PATH; required for --eval-manifest.")

    pos_samples, neg_samples = _load_manifest_val_test_samples(
        manifest_path, raw_root, max_pos=max_pos, max_neg=max_neg
    )
    hn_samples = _collect_hard_negative_videos(extra_hard_neg_dir, max_hard_neg=max_hard_neg)
    all_samples = pos_samples + neg_samples + hn_samples

    print(
        f"Manifest val/test selection (NO train split): "
        f"pos={len(pos_samples)}, neg={len(neg_samples)}, hard_neg={len(hn_samples)}"
    )

    t_start = time.perf_counter()
    rows: list[dict[str, Any]] = []
    skipped = 0
    total = len(all_samples)

    for idx, sample in enumerate(all_samples, start=1):
        anon_id = sample["anon_id"]
        dur = sample["duration_sec"]
        start_sec = max(0.0, (dur / 2.0) - (WINDOW_SEC / 2.0)) if dur > WINDOW_SEC else 0.0
        frames_16 = _decode_video_window_ffmpeg(ffmpeg_bin, sample["path"], start_sec)
        if frames_16 is None and start_sec > 0.0:
            frames_16 = _decode_video_window_ffmpeg(ffmpeg_bin, sample["path"], 0.0)
        if frames_16 is None:
            skipped += 1
            print(f"[{idx}/{total}] {anon_id} ({sample['split']}): SKIP (ffmpeg decode failed)", file=sys.stderr)
            continue

        # Exact 4 frames (2, 6, 10, 14) matching production SIGLIP_N_CLIP_4_INDICES.
        frames_4 = [frames_16[i] for i in SIGLIP_INDICES_4]
        siglip_embs_4 = _encode_siglip_batch(bundle, frames_4)  # (4, 768)
        v_stat_mean = siglip_embs_4.mean(axis=0)

        # VideoMAE encodings for the 3 dynamic branches.
        v_dyn_16f = _encode_videomae(bundle, list(frames_16))
        v_dyn_rep = _encode_videomae(bundle, build_burst_16_frames(frames_4, "repeat"))
        v_dyn_int = _encode_videomae(bundle, build_burst_16_frames(frames_4, "interp"))

        mode_outputs: dict[str, dict[str, Any]] = {}
        for mode_name, v_dyn_vec, seq_len in (
            ("baseline_16f_no_audio", v_dyn_16f, 1),
            ("static_4f_siglip_T1", None, 1),
            ("static_4f_siglip_T3", None, 3),
            ("burst_4f_repeat", v_dyn_rep, 1),
            ("burst_4f_interp", v_dyn_int, 1),
        ):
            logits, probs = _run_fusion(bundle, v_stat_mean, v_dyn_vec=v_dyn_vec, seq_len=seq_len)
            mode_outputs[mode_name] = {"logits": logits, "probs": probs}

        rows.append(
            {
                "sample_id": anon_id,
                "split": sample["split"],
                "group": sample["group"],
                "y_nsfw": sample["y_nsfw"],
                "modes": mode_outputs,
            }
        )
        print(
            f"[{idx}/{total}] {anon_id} ({sample['split']}) | "
            f"base16={mode_outputs['baseline_16f_no_audio']['probs']['nsfw']:.4f} | "
            f"statT1={mode_outputs['static_4f_siglip_T1']['probs']['nsfw']:.4f} | "
            f"statT3={mode_outputs['static_4f_siglip_T3']['probs']['nsfw']:.4f} | "
            f"rep={mode_outputs['burst_4f_repeat']['probs']['nsfw']:.4f} | "
            f"int={mode_outputs['burst_4f_interp']['probs']['nsfw']:.4f}"
        )

    elapsed_s = time.perf_counter() - t_start
    thresholds_live = bundle["thresholds_by_domain"]["live_action"]
    nsfw_tau_med = thresholds_live["nsfw"]["tau_med"]
    nsfw_tau_high = thresholds_live["nsfw"]["tau_high"]

    pos_rows = [r for r in rows if r["group"] == "p2k_pos"]
    neg_rows = [r for r in rows if r["group"] == "p2k_neg"]
    hn_rows = [r for r in rows if r["group"] == "hard_neg"]
    p2k_rows = pos_rows + neg_rows

    metrics_by_mode: dict[str, Any] = {}
    for mode in VIDEO_MODES:
        y_p2k = [r["y_nsfw"] for r in p2k_rows]
        s_p2k = [r["modes"][mode]["probs"]["nsfw"] for r in p2k_rows]
        pr_auc_p2k = compute_average_precision(y_p2k, s_p2k)

        y_all = [r["y_nsfw"] for r in rows]
        s_all = [r["modes"][mode]["probs"]["nsfw"] for r in rows]
        pr_auc_all = compute_average_precision(y_all, s_all)

        pos_nsfw = [r["modes"][mode]["probs"]["nsfw"] for r in pos_rows]
        neg_nsfw = [r["modes"][mode]["probs"]["nsfw"] for r in neg_rows]
        hn_nsfw = [r["modes"][mode]["probs"]["nsfw"] for r in hn_rows]

        metrics_by_mode[mode] = {
            "nsfw_pr_auc_p2k": pr_auc_p2k,
            "nsfw_pr_auc_with_hard_neg": pr_auc_all,
            "nsfw_recall_at_tau_med_live": _rate_tuple(pos_nsfw, nsfw_tau_med),
            "nsfw_recall_at_tau_high_live": _rate_tuple(pos_nsfw, nsfw_tau_high),
            "nsfw_fpr_p2k_at_tau_med_live": _rate_tuple(neg_nsfw, nsfw_tau_med),
            "nsfw_fpr_p2k_at_tau_high_live": _rate_tuple(neg_nsfw, nsfw_tau_high),
            "nsfw_fpr_hard_neg_at_tau_med_live": _rate_tuple(hn_nsfw, nsfw_tau_med),
            "nsfw_fpr_hard_neg_at_tau_high_live": _rate_tuple(hn_nsfw, nsfw_tau_high),
            "groups": {
                "p2k_pos": _summarize_all_heads(pos_rows, mode, thresholds_live),
                "p2k_neg": _summarize_all_heads(neg_rows, mode, thresholds_live),
                "hard_neg": _summarize_all_heads(hn_rows, mode, thresholds_live),
            },
        }

    return {
        "counts": {
            "p2k_pos": len(pos_rows),
            "p2k_neg": len(neg_rows),
            "hard_neg": len(hn_rows),
            "skipped": skipped,
        },
        "elapsed_s": elapsed_s,
        "metrics_by_mode": metrics_by_mode,
        "rows": rows,
    }


def _print_header(bundle: dict[str, Any]) -> None:
    temps = bundle["temperatures"]
    model_max_hist = bundle["model_config"].get("max_history")
    tbd = bundle["thresholds_by_domain"]
    print("\n" + "=" * 104)
    print(
        f"Plan P0 Calibration Report | device={bundle['device']} | dtype={bundle['dtype']} | "
        f"local_files_only={bundle['local_files_only']}"
    )
    print(
        f"runtime max_history={bundle['max_history']} | model_config.max_history={model_max_hist} | "
        f"domain_calibration={bundle['domain_calibration']}"
    )
    print(
        f"temperatures={temps} | nsfw logit amplification={1.0 / temps['nsfw']:.2f}x"
    )
    for dom in ("live_action", "animation"):
        parts = [
            f"{lbl}=(med={tbd[dom][lbl]['tau_med']:.4f}, high={tbd[dom][lbl]['tau_high']:.4f})"
            for lbl in LABEL_ORDER
        ]
        print(f"effective thresholds [{dom}]: " + " | ".join(parts))
    print("=" * 104)


def _print_image_split_report(split_res: dict[str, Any]) -> None:
    print(
        f"\n[{split_res['split']} split] n={split_res['count']} skipped={split_res['skipped']} "
        f"elapsed={split_res['elapsed_s']:.1f}s — ALL 3 HEADS"
    )
    for label in LABEL_ORDER:
        print(f"\n  Head: {label}")
        print(
            f"  {'Mode':<16} {'Logit Min':>10} {'Mean':>8} {'Max':>8} | "
            f"{'Prob Min':>9} {'Mean':>8} {'Max':>8} | {'FPR@med':>13} {'FPR@high':>13}"
        )
        print("  " + "-" * 100)
        for mode in IMAGE_MODES:
            st = split_res["summary_by_mode"][mode][label]
            lo, pr = st["logit"], st["prob"]
            rm = st["rate_at_tau_med_live"]
            rh = st["rate_at_tau_high_live"]
            print(
                f"  {mode:<16} {lo['min']:>10.4f} {lo['mean']:>8.4f} {lo['max']:>8.4f} | "
                f"{pr['min']:>9.4f} {pr['mean']:>8.4f} {pr['max']:>8.4f} | "
                f"{rm[0]:>2}/{rm[1]:<2} ({rm[2]*100:4.1f}%) {rh[0]:>2}/{rh[1]:<2} ({rh[2]*100:4.1f}%)"
            )


def _print_manifest_report(video_res: dict[str, Any]) -> None:
    counts = video_res["counts"]
    print(
        f"\n[Real 2.0s Video Eval (val/test only, NO train)] "
        f"pos={counts['p2k_pos']} neg={counts['p2k_neg']} hard_neg={counts['hard_neg']} "
        f"skipped={counts['skipped']} elapsed={video_res['elapsed_s']:.1f}s"
    )
    print("\n[NSFW Headline Metrics vs live_action domain thresholds]")
    print(
        f"{'Mode':<24} {'PR-AUC(p2k)':>11} {'PR-AUC(all)':>11} | "
        f"{'Rec@high':>13} {'FPR_neg@high':>13} {'FPR_neg@med':>13} {'FPR_hn@high':>13}"
    )
    print("-" * 106)
    for mode in VIDEO_MODES:
        m = video_res["metrics_by_mode"][mode]
        rec = m["nsfw_recall_at_tau_high_live"]
        fnh = m["nsfw_fpr_p2k_at_tau_high_live"]
        fnm = m["nsfw_fpr_p2k_at_tau_med_live"]
        fhn = m["nsfw_fpr_hard_neg_at_tau_high_live"]
        print(
            f"{mode:<24} {m['nsfw_pr_auc_p2k']:>11.4f} {m['nsfw_pr_auc_with_hard_neg']:>11.4f} | "
            f"{rec[0]:>2}/{rec[1]:<2} ({rec[2]*100:4.1f}%) "
            f"{fnh[0]:>2}/{fnh[1]:<2} ({fnh[2]*100:4.1f}%) "
            f"{fnm[0]:>2}/{fnm[1]:<2} ({fnm[2]*100:4.1f}%) "
            f"{fhn[0]:>2}/{fhn[1]:<2} ({fhn[2]*100:4.1f}%)"
        )

    for group_name in ("p2k_neg", "hard_neg"):
        if counts[group_name] == 0:
            continue
        print(f"\n[All 3 Heads Probability Stats & FPR on {group_name}]")
        for label in LABEL_ORDER:
            print(f"  Head: {label}")
            print(
                f"  {'Mode':<24} {'Min':>8} {'Mean':>8} {'Max':>8} | {'FPR@med':>13} {'FPR@high':>13}"
            )
            print("  " + "-" * 78)
            for mode in VIDEO_MODES:
                st = video_res["metrics_by_mode"][mode]["groups"][group_name][label]
                pr = st["prob"]
                rm = st["rate_at_tau_med_live"]
                rh = st["rate_at_tau_high_live"]
                print(
                    f"  {mode:<24} {pr['min']:>8.4f} {pr['mean']:>8.4f} {pr['max']:>8.4f} | "
                    f"{rm[0]:>2}/{rm[1]:<2} ({rm[2]*100:4.1f}%) {rh[0]:>2}/{rh[1]:<2} ({rh[2]*100:4.1f}%)"
                )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Offline calibration & domain-shift check for causal_fusion_v3 visual-only modes."
    )
    parser.add_argument(
        "--clean-dir",
        action="append",
        dest="clean_dirs",
        default=None,
        help="Local directory of clean images (repeatable). Defaults to safe repo docs assets.",
    )
    parser.add_argument(
        "--nsfw-dir",
        default=None,
        help="Optional local directory of user-supplied NSFW images (never downloaded).",
    )
    parser.add_argument(
        "--eval-manifest",
        action="store_true",
        help="Run real 2.0s video evaluation on val/test pornography-2k manifest entries.",
    )
    parser.add_argument(
        "--manifest-path",
        default=str(DEFAULT_MANIFEST_PATH),
        help="Path to manifest.json (default: data/manifests/manifest.json).",
    )
    parser.add_argument(
        "--raw-root",
        default=str(DEFAULT_RAW_ROOT),
        help="Root directory containing manifest rel_path videos (default: data/raw).",
    )
    parser.add_argument(
        "--max-pos",
        type=int,
        default=15,
        help="Max pornography-2k val/test positive videos (0 = no cap; default: 15).",
    )
    parser.add_argument(
        "--max-neg",
        type=int,
        default=15,
        help="Max pornography-2k val/test negative videos (0 = no cap; default: 15).",
    )
    parser.add_argument(
        "--extra-hard-neg-dir",
        default=None,
        help="Optional directory of hard-negative videos (anonymized as hn_01...).",
    )
    parser.add_argument(
        "--max-hard-neg",
        type=int,
        default=15,
        help="Max hard-negative videos to evaluate (0 = no cap; default: 15).",
    )
    parser.add_argument(
        "--device",
        choices=("auto", "cpu", "cuda"),
        default="auto",
        help="Inference device (default: auto).",
    )
    parser.add_argument(
        "--max-images",
        type=int,
        default=8,
        help="Maximum images to evaluate per split in still-image mode (0 = no cap; default: 8).",
    )
    parser.add_argument(
        "--max-history",
        type=int,
        default=DEFAULT_MAX_HISTORY,
        help=f"Runtime causal attention max_history (default: {DEFAULT_MAX_HISTORY}, matching av_engine).",
    )
    parser.add_argument(
        "--allow-hub-download",
        action="store_true",
        help="Allow downloading HF models/processors if not cached locally (default: local_files_only=True).",
    )
    parser.add_argument(
        "--run-dir",
        default=str(DEFAULT_RUN_DIR),
        help="Directory containing model_config.json, model_fp16.safetensors, calibration.json.",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Optional JSON report path strictly inside gitignored cache/.",
    )
    args = parser.parse_args(argv)
    for flag_name in ("max_images", "max_pos", "max_neg", "max_hard_neg"):
        if getattr(args, flag_name) < 0:
            parser.error(f"--{flag_name.replace('_', '-')} must be >= 0")
    if args.max_history < 1:
        parser.error("--max-history must be >= 1")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    args = parse_args(argv)
    out_path = validate_out_path(args.out) if args.out else None
    local_files_only = not args.allow_hub_download

    print(
        f"Loading models from {args.run_dir} (device={args.device}, "
        f"max_history={args.max_history}, local_files_only={local_files_only})..."
    )
    bundle = _load_models(
        Path(args.run_dir),
        args.device,
        max_history=args.max_history,
        local_files_only=local_files_only,
    )
    _print_header(bundle)

    payload: dict[str, Any] = {
        "device": str(bundle["device"]),
        "dtype": str(bundle["dtype"]),
        "local_files_only": local_files_only,
        "runtime_max_history": args.max_history,
        "model_config_max_history": bundle["model_config"].get("max_history"),
        "domain_calibration": bundle["domain_calibration"],
        "temperatures": bundle["temperatures"],
        "thresholds_by_domain": bundle["thresholds_by_domain"],
    }

    if args.eval_manifest:
        extra_dir = Path(args.extra_hard_neg_dir) if args.extra_hard_neg_dir else None
        video_res = _evaluate_video_manifest(
            bundle,
            Path(args.manifest_path),
            Path(args.raw_root),
            max_pos=args.max_pos,
            max_neg=args.max_neg,
            extra_hard_neg_dir=extra_dir,
            max_hard_neg=args.max_hard_neg,
        )
        _print_manifest_report(video_res)
        payload["manifest_eval"] = video_res
    else:
        clean_dirs = (
            [Path(p) for p in args.clean_dirs]
            if args.clean_dirs
            else [REPO_ROOT / rel for rel in DEFAULT_CLEAN_DIRS]
        )
        clean_images = _collect_images(clean_dirs, max_images=args.max_images)
        if not clean_images:
            print("ERROR: No clean images found in specified directories.", file=sys.stderr)
            return 1
        nsfw_images: list[Path] = []
        if args.nsfw_dir:
            nsfw_images = _collect_images([Path(args.nsfw_dir)], max_images=args.max_images)
            if not nsfw_images:
                print(f"WARNING: No images found in --nsfw-dir: {args.nsfw_dir}", file=sys.stderr)

        clean_res = _evaluate_split(bundle, clean_images, "clean")
        _print_image_split_report(clean_res)
        payload["clean"] = clean_res
        if nsfw_images:
            nsfw_res = _evaluate_split(bundle, nsfw_images, "nsfw")
            _print_image_split_report(nsfw_res)
            payload["nsfw"] = nsfw_res

    if out_path is not None:
        _atomic_write_json(out_path, payload)
        print(f"\nSaved JSON report atomically to {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
