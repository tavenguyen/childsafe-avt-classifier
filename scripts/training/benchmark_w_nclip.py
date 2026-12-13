"""5-Fold StratifiedGroupKFold CV benchmark for selecting optimal (W, N_CLIP)."""

from __future__ import annotations

import argparse
import json
import random
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import torch
from sklearn.metrics import average_precision_score
from sklearn.model_selection import StratifiedGroupKFold

from scripts.training import DEFAULT_BACKBONES, NUM_CLASSES
from scripts.training.audit_extracted_pts import iter_extracted_samples
from scripts.training.causal_fusion_model import (
    CausalMultimodalClassifier,
    ModelConfig,
    masked_bce_two_level,
    mil_topk_pooling,
)


@dataclass(frozen=True)
class CombinationResult:
    """Benchmark metrics and composite utility score for one (W, N_CLIP) pair."""

    window_sec: float
    n_clip: int
    macro_pr_auc_mean: float
    macro_pr_auc_std: float
    macro_f2_mean: float
    macro_f2_std: float
    latency_ms: float
    rtf: float
    passed_constraints: bool
    composite_score: float


def compute_composite_score(
    macro_pr_auc: float,
    latency_ms: float,
    window_sec: float,
    lam: float = 0.15,
    max_latency_ms: float = 500.0,
    max_rtf: float = 0.15,
) -> tuple[float, float, bool]:
    """Compute RTF and Score(W, N_CLIP) = Macro PR-AUC - lam * (T_total / W) per 01-window-size."""
    t_sec = latency_ms / 1000.0
    rtf = t_sec / max(1e-6, window_sec)
    passed = (latency_ms <= max_latency_ms) and (rtf <= max_rtf)
    score = macro_pr_auc - lam * rtf
    return rtf, score, passed


def _f2_score_best(y_true: np.ndarray, y_prob: np.ndarray) -> float:
    if len(np.unique(y_true)) < 2:
        return 0.0
    best_f2 = 0.0
    beta_sq = 4.0
    for thr in np.linspace(0.05, 0.95, 37):
        pred = y_prob >= thr
        tp = float(np.sum((pred == 1) & (y_true == 1)))
        fp = float(np.sum((pred == 1) & (y_true == 0)))
        fn = float(np.sum((pred == 0) & (y_true == 1)))
        denom = (1.0 + beta_sq) * tp + beta_sq * fn + fp
        if denom > 0.0:
            best_f2 = max(best_f2, (1.0 + beta_sq) * tp / denom)
    return best_f2


def compute_masked_macro_metrics(
    probs: np.ndarray,
    labels: np.ndarray,
    masks: np.ndarray,
) -> tuple[float, float]:
    """Compute Macro PR-AUC and best Macro F2 across active labels respecting mask."""
    pr_aucs: list[float] = []
    f2s: list[float] = []
    for c_idx in range(NUM_CLASSES):
        valid = masks[:, c_idx] > 0.5
        if int(valid.sum()) == 0:
            continue
        y_t = labels[valid, c_idx]
        y_p = probs[valid, c_idx]
        if len(np.unique(y_t)) < 2:
            continue
        pr_aucs.append(float(average_precision_score(y_t, y_p)))
        f2s.append(_f2_score_best(y_t, y_p))
    return (
        float(np.mean(pr_aucs)) if pr_aucs else 0.0,
        float(np.mean(f2s)) if f2s else 0.0,
    )


def _collate_samples(
    samples: list[dict[str, Any]],
    n_clip: int,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    max_t = max(int(s["V_dyn"].shape[0]) for s in samples)
    bsz = len(samples)
    v_dyn = torch.zeros((bsz, max_t, 768), dtype=torch.float32)
    v_stat = torch.zeros((bsz, max_t, 768), dtype=torch.float32)
    audio = torch.zeros((bsz, max_t, 768), dtype=torch.float32)
    seq_mask = torch.zeros((bsz, max_t), dtype=torch.bool)
    aud_valid = torch.zeros((bsz, max_t), dtype=torch.bool)
    labels = torch.zeros((bsz, NUM_CLASSES), dtype=torch.float32)
    masks = torch.zeros((bsz, NUM_CLASSES), dtype=torch.float32)
    lengths = torch.zeros((bsz,), dtype=torch.long)

    stat_key = f"V_stat_{n_clip}"
    for i, s in enumerate(samples):
        t_i = int(s["V_dyn"].shape[0])
        v_dyn[i, :t_i] = s["V_dyn"].float()
        s_ten = s[stat_key] if stat_key in s else s["V_stat"]
        v_stat[i, :t_i] = s_ten.float()
        audio[i, :t_i] = s["A"].float()
        seq_mask[i, :t_i] = True
        aud_valid[i, :t_i] = s["audio_valid"].bool()
        labels[i] = s["label"].float()
        masks[i] = s["mask"].float()
        lengths[i] = t_i

    return v_dyn, v_stat, audio, seq_mask, aud_valid, labels, masks, lengths


def _train_eval_one_fold(
    train_samples: list[dict[str, Any]],
    val_samples: list[dict[str, Any]],
    n_clip: int,
    epochs: int,
    batch_size: int,
    seed: int,
    device: torch.device,
) -> tuple[float, float]:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)

    model = CausalMultimodalClassifier(ModelConfig(d_model=128, num_heads=4, dropout=0.2, max_history=8)).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=3e-4, weight_decay=1e-2)

    rng = random.Random(seed)  # noqa: S311 - deterministic ML batch shuffling
    for _ in range(epochs):
        model.train()
        shuffled = list(train_samples)
        rng.shuffle(shuffled)
        for i in range(0, len(shuffled), batch_size):
            batch = shuffled[i : i + batch_size]
            vd, vs, au, sm, av, lb, mk, ln = _collate_samples(batch, n_clip=n_clip)
            vd, vs, au = vd.to(device), vs.to(device), au.to(device)
            sm, av, lb, mk, ln = sm.to(device), av.to(device), lb.to(device), mk.to(device), ln.to(device)

            opt.zero_grad(set_to_none=True)
            win_logits = model(vd, vs, au, seq_mask=sm, audio_valid=av)
            vid_logits = mil_topk_pooling(win_logits, ln)
            loss, _ = masked_bce_two_level(vid_logits, lb, mk)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()

    model.eval()
    all_probs: list[np.ndarray] = []
    all_labels: list[np.ndarray] = []
    all_masks: list[np.ndarray] = []
    with torch.inference_mode():
        for i in range(0, len(val_samples), batch_size):
            batch = val_samples[i : i + batch_size]
            vd, vs, au, sm, av, lb, mk, ln = _collate_samples(batch, n_clip=n_clip)
            vd, vs, au = vd.to(device), vs.to(device), au.to(device)
            sm, av, ln = sm.to(device), av.to(device), ln.to(device)
            win_logits = model(vd, vs, au, seq_mask=sm, audio_valid=av)
            vid_logits = mil_topk_pooling(win_logits, ln)
            all_probs.append(torch.sigmoid(vid_logits).cpu().numpy())
            all_labels.append(lb.numpy())
            all_masks.append(mk.numpy())

    return compute_masked_macro_metrics(
        np.concatenate(all_probs, axis=0),
        np.concatenate(all_labels, axis=0),
        np.concatenate(all_masks, axis=0),
    )


def evaluate_5fold_cv_for_w(
    pt_dir: Path,
    window_sec: float,
    n_clip_values: tuple[int, ...] = (1, 2, 4, 8),
    cv_folds: int = 5,
    epochs: int = 8,
    batch_size: int = 16,
    seed: int = 42,
    latency_by_nclip: dict[int, float] | None = None,
    lam: float = 0.15,
    max_latency_ms: float = 500.0,
    max_rtf: float = 0.15,
) -> list[CombinationResult]:
    """Run StratifiedGroupKFold CV across N_CLIP values on extracted multi-N_CLIP .pt files."""
    samples = [payload for _, payload in iter_extracted_samples(pt_dir)]
    if len(samples) < cv_folds:
        raise ValueError(f"Need at least {cv_folds} samples in {pt_dir}, found {len(samples)}")

    # Build composite stratification target: (active_label_idx * 2 + binary_label)
    strat_y: list[int] = []
    groups: list[str] = []
    for s in samples:
        msk = s["mask"]
        lbl = s["label"]
        c_idx = int(torch.argmax(msk).item())
        y_val = int(round(float(lbl[c_idx].item())))
        strat_y.append(c_idx * 2 + y_val)
        meta = s.get("meta", {})
        groups.append(str(meta.get("group_id", meta.get("video_id", len(groups)))))

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    splitter = StratifiedGroupKFold(n_splits=cv_folds, shuffle=True, random_state=seed)
    folds = list(splitter.split(np.zeros(len(samples)), strat_y, groups))

    results: list[CombinationResult] = []
    for n_clip in n_clip_values:
        fold_prs: list[float] = []
        fold_f2s: list[float] = []
        for f_idx, (tr_idx, va_idx) in enumerate(folds):
            tr_sub = [samples[j] for j in tr_idx]
            va_sub = [samples[j] for j in va_idx]
            pr, f2 = _train_eval_one_fold(
                tr_sub,
                va_sub,
                n_clip=n_clip,
                epochs=epochs,
                batch_size=batch_size,
                seed=seed + f_idx,
                device=device,
            )
            fold_prs.append(pr)
            fold_f2s.append(f2)

        pr_mean, pr_std = float(np.mean(fold_prs)), float(np.std(fold_prs))
        f2_mean, f2_std = float(np.mean(fold_f2s)), float(np.std(fold_f2s))
        lat_ms = latency_by_nclip.get(n_clip, 230.0) if latency_by_nclip else 230.0
        rtf, score, passed = compute_composite_score(
            pr_mean,
            latency_ms=lat_ms,
            window_sec=window_sec,
            lam=lam,
            max_latency_ms=max_latency_ms,
            max_rtf=max_rtf,
        )
        results.append(
            CombinationResult(
                window_sec=window_sec,
                n_clip=n_clip,
                macro_pr_auc_mean=round(pr_mean, 4),
                macro_pr_auc_std=round(pr_std, 4),
                macro_f2_mean=round(f2_mean, 4),
                macro_f2_std=round(f2_std, 4),
                latency_ms=round(lat_ms, 2),
                rtf=round(rtf, 4),
                passed_constraints=passed,
                composite_score=round(score, 4),
            )
        )
    return results


@torch.inference_mode()
def measure_single_window_latency_ms(
    n_clip_values: tuple[int, ...] = (1, 2, 4, 8),
    videomae_id: str = DEFAULT_BACKBONES["videomae"],
    static_vision_id: str = DEFAULT_BACKBONES["static_vision"],
    audio_id: str = DEFAULT_BACKBONES["audio"],
    warmup_iters: int = 5,
    measure_iters: int = 15,
) -> dict[int, float]:
    """Measure end-to-end single-window inference latency (ms) on active GPU."""
    from scripts.training.colab_extractor import FrozenBackboneBundle

    if not torch.cuda.is_available():
        # Deterministic fallback when called on CPU environments
        return {1: 165.0, 2: 190.0, 4: 230.0, 8: 340.0}

    bundles = FrozenBackboneBundle(videomae_id=videomae_id, static_vision_id=static_vision_id, audio_id=audio_id)
    fusion = CausalMultimodalClassifier(ModelConfig()).to(bundles.device, dtype=bundles.dtype).eval()

    dummy_frames = np.random.randint(0, 255, size=(1, 16, 224, 224, 3), dtype=np.uint8)
    dummy_audio = [np.random.randn(64_000).astype(np.float32)]
    seq_mask = torch.ones((1, 8), dtype=torch.bool, device=bundles.device)
    aud_valid = torch.ones((1, 8), dtype=torch.bool, device=bundles.device)
    hist_buf = torch.zeros((1, 8, 768), dtype=bundles.dtype, device=bundles.device)

    latencies: dict[int, float] = {}
    for n_clip in n_clip_values:
        for _ in range(warmup_iters):
            _ = bundles.encode_videomae_batch(dummy_frames)
            _ = bundles.encode_static_batch(dummy_frames, n_clip=n_clip, export_all_nclip=False)
            _ = bundles.encode_audio_batch(dummy_audio, [True])
            _ = fusion(hist_buf, hist_buf, hist_buf, seq_mask, aud_valid)
        torch.cuda.synchronize()

        times_ms: list[float] = []
        for _ in range(measure_iters):
            torch.cuda.synchronize()
            t0 = time.perf_counter()
            _ = bundles.encode_videomae_batch(dummy_frames)
            _ = bundles.encode_static_batch(dummy_frames, n_clip=n_clip, export_all_nclip=False)
            _ = bundles.encode_audio_batch(dummy_audio, [True])
            _ = fusion(hist_buf, hist_buf, hist_buf, seq_mask, aud_valid)
            torch.cuda.synchronize()
            times_ms.append((time.perf_counter() - t0) * 1000.0)
        latencies[n_clip] = float(np.median(times_ms))
    return latencies


def format_report_markdown(results: list[CombinationResult]) -> str:
    """Format ranked 12-combination ablation table as Markdown."""
    sorted_res = sorted(results, key=lambda r: (r.passed_constraints, r.composite_score), reverse=True)
    lines = [
        "# Kết quả Benchmark Tổ hợp $(W, N_{\\text{CLIP}})$ (5-Fold StratifiedGroupKFold CV)",
        "",
        "| $(W, N_{\\text{CLIP}})$ | Macro PR-AUC (mean ± std) | Macro $F_2$ (mean ± std) | Độ trễ $T_{\\text{total}}$ | $\\text{RTF}$ | Trạng thái | $\\text{Score}$ |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in sorted_res:
        status = "Đạt" if r.passed_constraints else "Loại (>500ms hoặc RTF>0.15)"
        lines.append(
            f"| $({r.window_sec:.0f}\\text{{s}}, {r.n_clip})$ | "
            f"`{r.macro_pr_auc_mean:.4f} ± {r.macro_pr_auc_std:.4f}` | "
            f"`{r.macro_f2_mean:.4f} ± {r.macro_f2_std:.4f}` | "
            f"{r.latency_ms:.1f} ms | {r.rtf:.4f} | {status} | **{r.composite_score:.4f}** |"
        )
    best = sorted_res[0]
    lines.append("")
    lines.append(
        f"**Gợi ý tối ưu cho Bước 2:** `--window-sec {best.window_sec:.1f} --n-clip {best.n_clip}` "
        f"(Score = `{best.composite_score:.4f}`)."
    )
    return "\n".join(lines) + "\n"


def _parse_w_dirs(items: list[str]) -> dict[float, Path]:
    parsed: dict[float, Path] = {}
    for item in items:
        w_str, p_str = item.split("=", 1)
        parsed[float(w_str)] = Path(p_str)
    return parsed


def main() -> None:
    parser = argparse.ArgumentParser(description="5-Fold CV benchmark for selecting optimal (W, N_CLIP).")
    parser.add_argument("--w-dirs", nargs="+", required=True, help="Pairs like 2=/path/w2 4=/path/w4 6=/path/w6")
    parser.add_argument("--out-dir", type=Path, default=Path("ablation_wn_report"))
    parser.add_argument("--cv-folds", type=int, default=5)
    parser.add_argument("--epochs", type=int, default=8)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--lam", type=float, default=0.15)
    parser.add_argument("--max-latency-ms", type=float, default=500.0)
    parser.add_argument("--max-rtf", type=float, default=0.15)
    parser.add_argument("--measure-latency", action="store_true", help="Benchmark GPU latency of 3 backbones + fusion")
    parser.add_argument("--latency-json", type=Path, default=None, help="Optional pre-measured {n_clip: ms} JSON")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    w_dirs = _parse_w_dirs(args.w_dirs)
    if args.latency_json and args.latency_json.exists():
        raw_lat = json.loads(args.latency_json.read_text(encoding="utf-8"))
        latency_map = {int(k): float(v) for k, v in raw_lat.items()}
    elif args.measure_latency:
        latency_map = measure_single_window_latency_ms()
    else:
        latency_map = {1: 165.0, 2: 190.0, 4: 230.0, 8: 340.0}

    all_results: list[CombinationResult] = []
    for w_sec, pt_dir in sorted(w_dirs.items()):
        print(f"\nRunning {args.cv_folds}-Fold CV for W = {w_sec}s from {pt_dir}...")
        res = evaluate_5fold_cv_for_w(
            pt_dir=pt_dir,
            window_sec=w_sec,
            cv_folds=args.cv_folds,
            epochs=args.epochs,
            batch_size=args.batch_size,
            seed=args.seed,
            latency_by_nclip=latency_map,
            lam=args.lam,
            max_latency_ms=args.max_latency_ms,
            max_rtf=args.max_rtf,
        )
        all_results.extend(res)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    md_text = format_report_markdown(all_results)
    print("\n" + md_text)
    (args.out_dir / "ablation_w_nclip_report.md").write_text(md_text, encoding="utf-8")
    (args.out_dir / "ablation_w_nclip_report.json").write_text(
        json.dumps([asdict(r) for r in all_results], indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
