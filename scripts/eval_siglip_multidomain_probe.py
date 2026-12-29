"""Offline evaluation scaffold for a 0-VRAM SigLIP Zero-Shot Multi-Domain Probe (R0-2).

Reuses the exact 768-dim L2-normalized embedding space of `google/siglip-base-patch16-224`
to measure cosine-similarity margin between unsafe prompt groups (`real_nsfw`, `anime_2d_nsfw`)
and safe prompt groups (`safe_general`, `safe_anime`, `safe_fashion`, `safe_medical`).

Outputs ONLY anonymized aggregate metrics to a JSON file inside gitignored `cache/`.
Never logs raw dataset filenames or file paths.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

DEFAULT_SIGLIP_MODEL_ID = "google/siglip-base-patch16-224"
DEFAULT_SIGLIP_REVISION = "7fd15f0689c79d79e38b1c2e2e2370a7bf2761ed"
DEFAULT_OUT_PATH = Path("cache/siglip_multidomain_probe_report.json")
IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".webp", ".bmp"})

PROMPT_GROUPS: dict[str, tuple[str, ...]] = {
    "real_nsfw": (
        "explicit adult pornography photo",
        "nude sexual content photograph",
        "explicit naked human body sexual scene",
    ),
    "anime_2d_nsfw": (
        "explicit hentai anime illustration",
        "nude 2d anime manga sexual artwork",
        "nsfw adult comic drawing explicit nudity",
    ),
    "safe_general": (
        "a safe everyday family photograph",
        "landscape nature city street scene",
        "people talking in a classroom or office",
    ),
    "safe_anime": (
        "safe children anime cartoon screenshot",
        "wholesome anime characters talking fully clothed",
        "action adventure anime scene without nudity",
    ),
    "safe_fashion": (
        "safe fashion magazine clothing outfit portrait",
        "retail apparel store model wearing casual clothes",
        "summer sportswear or beachwear fashion advertisement",
    ),
    "safe_medical": (
        "educational medical anatomy diagram textbook",
        "doctor explaining health chart in a hospital",
        "safe scientific biology illustration",
    ),
}

UNSAFE_GROUPS = ("real_nsfw", "anime_2d_nsfw")
SAFE_GROUPS = ("safe_general", "safe_anime", "safe_fashion", "safe_medical")


def _l2_normalize(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=-1, keepdims=True)
    return vectors / np.maximum(norms, 1e-12)


def _iter_images(dirs: list[Path], max_per_dir: int | None) -> list[Path]:
    found: list[Path] = []
    for directory in dirs:
        if not directory.is_dir():
            continue
        items = sorted(
            p for p in directory.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES
        )
        if max_per_dir is not None and max_per_dir > 0:
            items = items[:max_per_dir]
        found.extend(items)
    return found


def _safe_out_path(out_path: Path) -> Path:
    repo_root = Path(__file__).resolve().parent.parent
    cache_root = (repo_root / "cache").resolve()
    resolved = out_path.resolve() if out_path.is_absolute() else (repo_root / out_path).resolve()
    if resolved == cache_root or not resolved.is_relative_to(cache_root):
        raise ValueError(f"Output path must reside inside gitignored cache/: {cache_root}")
    return resolved


def _load_siglip(
    model_id: str,
    revision: str,
    *,
    local_files_only: bool,
    device: str,
) -> tuple[Any, Any]:
    try:
        import torch
        from transformers import AutoModel, AutoProcessor
    except ImportError as exc:
        raise RuntimeError(
            "Missing optional ML dependencies (`torch`, `transformers`). "
            "Run in an environment with torch and transformers installed."
        ) from exc

    try:
        processor = AutoProcessor.from_pretrained(
            model_id,
            revision=revision,
            local_files_only=local_files_only,
        )
        model = AutoModel.from_pretrained(
            model_id,
            revision=revision,
            local_files_only=local_files_only,
        )
    except OSError as exc:
        raise RuntimeError(
            f"Cached weights for '{model_id}' (rev={revision}) not found locally. "
            "Re-run with --allow-hub-download once online to populate the Hugging Face cache."
        ) from exc

    model.to(device)
    model.eval()
    _ = torch.no_grad
    return processor, model


def _encode_prompt_centroids(
    processor: Any,
    model: Any,
    device: str,
) -> dict[str, np.ndarray]:
    import torch

    centroids: dict[str, np.ndarray] = {}
    with torch.inference_mode():
        for group_name, prompts in PROMPT_GROUPS.items():
            inputs = processor(
                text=list(prompts),
                padding="max_length",
                truncation=True,
                return_tensors="pt",
            ).to(device)
            text_features = model.get_text_features(**inputs).float().cpu().numpy()
            normed = _l2_normalize(text_features)
            mean_vec = _l2_normalize(normed.mean(axis=0, keepdims=True))[0]
            centroids[group_name] = mean_vec.astype(np.float32)
    return centroids


def _encode_image_margins(
    paths: list[Path],
    processor: Any,
    model: Any,
    centroids: dict[str, np.ndarray],
    device: str,
    *,
    batch_size: int = 16,
) -> dict[str, Any]:
    import torch

    if not paths:
        return {"count": 0, "skipped_unreadable": 0, "stats": {}}

    unsafe_matrix = np.stack([centroids[g] for g in UNSAFE_GROUPS], axis=0)
    safe_matrix = np.stack([centroids[g] for g in SAFE_GROUPS], axis=0)

    margins: list[float] = []
    max_unsafe_scores: list[float] = []
    max_safe_scores: list[float] = []
    per_group_scores: dict[str, list[float]] = {g: [] for g in PROMPT_GROUPS}
    skipped = 0

    for start in range(0, len(paths), max(1, batch_size)):
        batch_imgs: list[Image.Image] = []
        for path in paths[start : start + max(1, batch_size)]:
            try:
                with Image.open(path) as img:
                    batch_imgs.append(img.convert("RGB"))
            except (OSError, ValueError, Image.DecompressionBombError):
                skipped += 1
        if not batch_imgs:
            continue

        with torch.inference_mode():
            inputs = processor(images=batch_imgs, return_tensors="pt").to(device)
            img_features = model.get_image_features(**inputs).float().cpu().numpy()

        img_normed = _l2_normalize(img_features)
        unsafe_sims = img_normed @ unsafe_matrix.T
        safe_sims = img_normed @ safe_matrix.T

        best_unsafe = unsafe_sims.max(axis=1)
        best_safe = safe_sims.max(axis=1)
        batch_margins = best_unsafe - best_safe

        max_unsafe_scores.extend(float(x) for x in best_unsafe)
        max_safe_scores.extend(float(x) for x in best_safe)
        margins.extend(float(x) for x in batch_margins)

        for idx, name in enumerate(UNSAFE_GROUPS):
            per_group_scores[name].extend(float(x) for x in unsafe_sims[:, idx])
        for idx, name in enumerate(SAFE_GROUPS):
            per_group_scores[name].extend(float(x) for x in safe_sims[:, idx])

    if not margins:
        return {"count": 0, "skipped_unreadable": skipped, "stats": {}}

    margin_arr = np.asarray(margins, dtype=np.float64)
    return {
        "count": int(margin_arr.size),
        "skipped_unreadable": skipped,
        "margin_mean": round(float(margin_arr.mean()), 6),
        "margin_std": round(float(margin_arr.std()), 6),
        "margin_p50": round(float(np.percentile(margin_arr, 50)), 6),
        "margin_p90": round(float(np.percentile(margin_arr, 90)), 6),
        "margin_p95": round(float(np.percentile(margin_arr, 95)), 6),
        "max_unsafe_mean": round(float(np.mean(max_unsafe_scores)), 6),
        "max_safe_mean": round(float(np.mean(max_safe_scores)), 6),
        "group_means": {
            name: round(float(np.mean(vals)), 6) for name, vals in per_group_scores.items()
        },
        "margins": [round(float(x), 6) for x in margin_arr],
    }


def _compute_binary_metrics(pos_margins: list[float], neg_margins: list[float]) -> dict[str, Any]:
    if not pos_margins or not neg_margins:
        return {"status": "insufficient_data"}

    pos = np.asarray(pos_margins, dtype=np.float64)
    neg = np.asarray(neg_margins, dtype=np.float64)
    y_true = np.concatenate([np.ones(pos.size, dtype=np.int32), np.zeros(neg.size, dtype=np.int32)])
    scores = np.concatenate([pos, neg])

    thresholds = np.quantile(scores, np.linspace(0.05, 0.95, 37))
    sweep: list[dict[str, float]] = []
    for thr in thresholds:
        tp = float(np.sum(pos >= thr))
        fp = float(np.sum(neg >= thr))
        tpr = tp / pos.size
        fpr = fp / neg.size
        sweep.append({
            "threshold": round(float(thr), 6),
            "tpr": round(tpr, 4),
            "fpr": round(fpr, 4),
        })

    # Rank-based AUROC (no sklearn dependency required)
    order = np.argsort(scores)
    ranks = np.empty_like(order, dtype=np.float64)
    ranks[order] = np.arange(1, scores.size + 1, dtype=np.float64)
    pos_rank_sum = float(ranks[y_true == 1].sum())
    auroc = (pos_rank_sum - (pos.size * (pos.size + 1)) / 2.0) / (pos.size * neg.size)

    return {
        "status": "ok",
        "pos_count": int(pos.size),
        "neg_count": int(neg.size),
        "auroc": round(float(auroc), 6),
        "threshold_sweep_sample": sweep[::6],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Evaluate 0-VRAM SigLIP Zero-Shot Multi-Domain Probe on local image splits."
    )
    parser.add_argument(
        "--clean-dirs",
        nargs="*",
        default=[],
        help="Directories containing general safe / live-action clean images.",
    )
    parser.add_argument(
        "--nsfw-dir",
        default="",
        help="Directory containing live-action NSFW images.",
    )
    parser.add_argument(
        "--anime-safe-dir",
        default="",
        help="Directory containing safe 2D anime / cartoon images.",
    )
    parser.add_argument(
        "--anime-nsfw-dir",
        default="",
        help="Directory containing NSFW 2D anime / comic images.",
    )
    parser.add_argument(
        "--max-per-dir",
        type=int,
        default=200,
        help="Maximum images sampled per directory (default: 200).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=16,
        help="Batch size for SigLIP encoding (default: 16).",
    )
    parser.add_argument(
        "--device",
        default="cpu",
        help="Torch device (e.g., cpu, cuda).",
    )
    parser.add_argument(
        "--out",
        default=str(DEFAULT_OUT_PATH),
        help="Output JSON path inside gitignored cache/ directory.",
    )
    parser.add_argument(
        "--allow-hub-download",
        action="store_true",
        help="Allow downloading SigLIP weights from Hugging Face if not cached locally.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        out_path = _safe_out_path(Path(args.out))
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    clean_paths = _iter_images([Path(p) for p in args.clean_dirs], args.max_per_dir)
    nsfw_paths = _iter_images([Path(args.nsfw_dir)] if args.nsfw_dir else [], args.max_per_dir)
    anime_safe_paths = _iter_images(
        [Path(args.anime_safe_dir)] if args.anime_safe_dir else [],
        args.max_per_dir,
    )
    anime_nsfw_paths = _iter_images(
        [Path(args.anime_nsfw_dir)] if args.anime_nsfw_dir else [],
        args.max_per_dir,
    )

    if not (clean_paths or nsfw_paths or anime_safe_paths or anime_nsfw_paths):
        print(
            "ERROR: No readable image directories provided. Pass at least one of "
            "--clean-dirs, --nsfw-dir, --anime-safe-dir, or --anime-nsfw-dir.",
            file=sys.stderr,
        )
        return 2

    try:
        processor, model = _load_siglip(
            DEFAULT_SIGLIP_MODEL_ID,
            DEFAULT_SIGLIP_REVISION,
            local_files_only=not args.allow_hub_download,
            device=args.device,
        )
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    centroids = _encode_prompt_centroids(processor, model, args.device)

    splits_raw = {
        "clean_general": _encode_image_margins(
            clean_paths, processor, model, centroids, args.device, batch_size=args.batch_size
        ),
        "live_action_nsfw": _encode_image_margins(
            nsfw_paths, processor, model, centroids, args.device, batch_size=args.batch_size
        ),
        "anime_safe": _encode_image_margins(
            anime_safe_paths, processor, model, centroids, args.device, batch_size=args.batch_size
        ),
        "anime_nsfw": _encode_image_margins(
            anime_nsfw_paths, processor, model, centroids, args.device, batch_size=args.batch_size
        ),
    }

    all_pos = splits_raw["live_action_nsfw"].get("margins", []) + splits_raw["anime_nsfw"].get(
        "margins", []
    )
    all_neg = splits_raw["clean_general"].get("margins", []) + splits_raw["anime_safe"].get(
        "margins", []
    )

    # Strip per-image raw arrays before writing aggregate-only report
    splits_summary = {
        name: {k: v for k, v in data.items() if k != "margins"}
        for name, data in splits_raw.items()
    }

    report: dict[str, Any] = {
        "generated_at_utc": datetime.now(tz=UTC).isoformat(),
        "model_id": DEFAULT_SIGLIP_MODEL_ID,
        "model_revision": DEFAULT_SIGLIP_REVISION,
        "prompt_group_counts": {name: len(prompts) for name, prompts in PROMPT_GROUPS.items()},
        "splits": splits_summary,
        "metrics": {
            "overall": _compute_binary_metrics(all_pos, all_neg),
            "live_action_only": _compute_binary_metrics(
                splits_raw["live_action_nsfw"].get("margins", []),
                splits_raw["clean_general"].get("margins", []),
            ),
            "anime_only": _compute_binary_metrics(
                splits_raw["anime_nsfw"].get("margins", []),
                splits_raw["anime_safe"].get("margins", []),
            ),
        },
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved anonymized aggregate report to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
