"""Unit and end-to-end smoke tests for Causal Fusion model, MIL losses, CV benchmark, and training."""

from __future__ import annotations

import argparse
import json
import tarfile
from pathlib import Path

import numpy as np
import pytest
import torch
from safetensors.torch import load_file

from scripts.crawl_hard_negatives import DEFAULT_SWEEP_CHANNELS, evaluate_candidate, parse_iso8601_duration
from scripts.training import FEATURE_DIM, N_CLIP_FRAME_INDICES
from scripts.training.audit_extracted_pts import audit_pt_directory
from scripts.training.benchmark_w_nclip import (
    compute_composite_score,
    evaluate_5fold_cv_for_w,
)
from scripts.training.causal_fusion_model import (
    CausalMultimodalClassifier,
    ModelConfig,
    SafeCausalCrossModalAttention,
    build_causal_band_mask,
    masked_bce_two_level,
    mil_topk_pooling,
    sparsity_loss,
    temporal_smoothness_loss,
)
from scripts.training.colab_extractor import SUPERSET_8_SUBSETS
from scripts.training.mine_hard_negatives import select_hard_negatives
from scripts.training.train_fusion import (
    LengthBucketBatchSampler,
    SampleRecord,
    _apply_safe_negative_sharing,
    _apply_visual_modality_dropout,
    _discover_and_index_samples,
    _load_extra_train_hard_negatives,
    calibrate_on_validation,
    compute_threshold_sweep,
    evaluate_predictions,
    prepare_local_pt_cache,
    train_and_evaluate,
)


def test_nclip_superset_index_alignment() -> None:
    superset = N_CLIP_FRAME_INDICES[8]
    for n_clip in (1, 2, 4, 8):
        mapped = tuple(superset[i] for i in SUPERSET_8_SUBSETS[n_clip])
        assert mapped == N_CLIP_FRAME_INDICES[n_clip]


def test_causal_invariance_and_history_limit() -> None:
    torch.manual_seed(0)
    model = CausalMultimodalClassifier(ModelConfig(d_model=32, num_heads=4, dropout=0.0, max_history=4))
    model.eval()

    vd = torch.randn(1, 10, FEATURE_DIM)
    vs = torch.randn(1, 10, FEATURE_DIM)
    au = torch.randn(1, 10, FEATURE_DIM)
    sm = torch.ones(1, 10, dtype=torch.bool)
    av = torch.ones(1, 10, dtype=torch.bool)

    with torch.inference_mode():
        out_base = model(vd, vs, au, sm, av, max_history=4)

        # Future perturbations at t >= 5 must not affect t <= 4
        vd_fut = vd.clone()
        vs_fut = vs.clone()
        au_fut = au.clone()
        vd_fut[:, 5:, :] += 10.0
        vs_fut[:, 5:, :] -= 8.0
        au_fut[:, 5:, :] += 5.0
        out_fut = model(vd_fut, vs_fut, au_fut, sm, av, max_history=4)
        assert torch.allclose(out_base[:, :5, :], out_fut[:, :5, :], atol=1e-5)

        # Perturbations at t = 0 are outside max_history=4 AND causal conv k=3 at t >= 6
        vd_past = vd.clone()
        vd_past[:, 0, :] += 15.0
        out_past = model(vd_past, vs, au, sm, av, max_history=4)
        assert torch.allclose(out_base[:, 6:, :], out_past[:, 6:, :], atol=1e-5)


def test_all_masked_silent_audio_no_nan() -> None:
    torch.manual_seed(1)
    model = CausalMultimodalClassifier(ModelConfig(d_model=32, num_heads=4, dropout=0.1, max_history=4))
    model.train()

    vd = torch.randn(2, 6, FEATURE_DIM, requires_grad=True)
    vs = torch.randn(2, 6, FEATURE_DIM)
    au = torch.zeros(2, 6, FEATURE_DIM)
    sm = torch.ones(2, 6, dtype=torch.bool)
    av = torch.zeros(2, 6, dtype=torch.bool)  # 100% silent batch

    logits = model(vd, vs, au, sm, av)
    assert torch.isfinite(logits).all()
    pooled = mil_topk_pooling(logits, torch.tensor([6, 4]))
    loss, _ = masked_bce_two_level(pooled, torch.tensor([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]), torch.tensor([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]))
    assert torch.isfinite(loss)
    loss.backward()
    assert vd.grad is not None and torch.isfinite(vd.grad).all()
    assert model.missing_audio_emb.grad is not None
    assert model.missing_audio_emb.grad.abs().sum().item() > 0.0


def test_local_band_attention_matches_dense_and_scales_long_seq() -> None:
    torch.manual_seed(7)
    attn = SafeCausalCrossModalAttention(d_model=32, num_heads=4, dropout=0.0)
    attn.eval()

    q = torch.randn(2, 12, 32)
    kv = torch.randn(2, 12, 32)
    q_v = torch.ones(2, 12, dtype=torch.bool)
    q_v[1, 9:] = False
    kv_v = torch.ones(2, 12, dtype=torch.bool)
    kv_v[0, :4] = False  # Early rows have 0 valid KV tokens
    kv_v[1, :] = False   # Entire sample silent

    with torch.inference_mode():
        local_out = attn(q, kv, q_v, kv_v, max_history=4)

        # Reference dense O(T^2) band attention
        q_n = attn.norm_q(q)
        kv_n = attn.norm_kv(kv)
        qh = attn.q_proj(q_n).view(2, 12, 4, 8).transpose(1, 2)
        kh = attn.k_proj(kv_n).view(2, 12, 4, 8).transpose(1, 2)
        vh = attn.v_proj(kv_n).view(2, 12, 4, 8).transpose(1, 2)
        band = build_causal_band_mask(12, max_history=4, device=q.device)
        allowed = band.unsqueeze(0) & kv_v.unsqueeze(1)
        row_has = allowed.any(dim=-1)
        diag = torch.eye(12, dtype=torch.bool).unsqueeze(0)
        safe_allowed = torch.where(row_has.unsqueeze(-1), allowed, diag)
        scores = torch.matmul(qh, kh.transpose(-2, -1)) * attn.scale
        scores = scores.masked_fill(~safe_allowed[:, None, :, :], torch.finfo(scores.dtype).min)
        probs = torch.softmax(scores, dim=-1)
        dense_attn = torch.matmul(probs, vh).transpose(1, 2).contiguous().view(2, 12, 32)
        dense_attn = attn.out_proj(dense_attn) * (row_has & q_v).unsqueeze(-1).float()
        ref = q + dense_attn
        ref = (ref + attn.ffn(attn.norm_ffn(ref))) * q_v.unsqueeze(-1).float()

        assert torch.allclose(local_out, ref, atol=1e-5)

        # Stress test long sequence T=5408 (3h video at W=2s)
        q_long = torch.randn(1, 5408, 32)
        kv_long = torch.randn(1, 5408, 32)
        mask_long = torch.ones(1, 5408, dtype=torch.bool)
        long_out = attn(q_long, kv_long, mask_long, mask_long, max_history=8)
        assert long_out.shape == (1, 5408, 32) and torch.isfinite(long_out).all()


def test_mil_topk_padding_and_masked_bce_nan_targets() -> None:
    win_logits = torch.zeros((2, 5, 3), dtype=torch.float32)
    win_logits[0, :3, 0] = torch.tensor([1.0, 3.0, 2.0])
    win_logits[0, 3:, 0] = 1e5  # Padded positions must be ignored
    pooled = mil_topk_pooling(win_logits, lengths=torch.tensor([3, 2]), q=16)
    assert torch.isclose(pooled[0, 0], torch.tensor(3.0))

    targets = torch.tensor([[1.0, float("nan"), float("nan")], [0.0, float("nan"), float("nan")]])
    masks = torch.tensor([[1.0, 0.0, 0.0], [1.0, 0.0, 0.0]])
    loss, per_lbl = masked_bce_two_level(pooled, targets, masks)
    assert torch.isfinite(loss)
    assert per_lbl["disturbing"] == 0.0
    assert per_lbl["nsfw"] == 0.0

    # Smoothness & sparsity must also ignore padding
    sm_loss = temporal_smoothness_loss(win_logits, torch.tensor([3, 2]))
    sp_loss = sparsity_loss(win_logits, torch.tensor([3, 2]))
    assert torch.isfinite(sm_loss) and torch.isfinite(sp_loss)


def test_composite_score_constraints() -> None:
    rtf, score, ok = compute_composite_score(0.82, latency_ms=230.0, window_sec=4.0, lam=0.15)
    assert ok is True
    assert np.isclose(rtf, 0.0575)
    assert np.isclose(score, 0.82 - 0.15 * 0.0575)

    _, _, fail_lat = compute_composite_score(0.90, latency_ms=520.0, window_sec=4.0)
    assert fail_lat is False

    _, _, fail_rtf = compute_composite_score(0.90, latency_ms=400.0, window_sec=2.0)
    assert fail_rtf is False  # 0.4 / 2.0 = 0.20 > 0.15


def _write_synthetic_pt_dataset(pt_dir: Path, include_all_nclip: bool = False) -> None:
    pt_dir.mkdir(parents=True, exist_ok=True)
    rng = torch.Generator().manual_seed(123)
    specs = [
        ("xd-violence", 0, [1, 0, 0]),
        ("elsagate", 1, [0, 1, 0]),
        ("pornography-2k", 2, [0, 0, 1]),
    ]
    splits = ["train", "train", "train", "train", "val", "val", "test", "test"]
    for ds, c_idx, mask_vec in specs:
        for idx, split in enumerate(splits):
            y_val = idx % 2
            lbl = [0, 0, 0]
            lbl[c_idx] = y_val
            t_len = 6 + (idx % 3)
            signal = 1.2 if y_val == 1 else -1.2
            v_dyn = torch.randn((t_len, FEATURE_DIM), generator=rng) * 0.3 + signal
            v_stat = torch.randn((t_len, FEATURE_DIM), generator=rng) * 0.3 + signal
            audio = torch.randn((t_len, FEATURE_DIM), generator=rng) * 0.3
            vid = f"{ds.replace('-', '_')}__{split}_{idx}"
            payload = {
                "V_dyn": v_dyn.to(torch.float16),
                "V_stat": v_stat.to(torch.float16),
                "A": audio.to(torch.float16),
                "audio_valid": torch.ones(t_len, dtype=torch.bool) if ds != "pornography-2k" else torch.zeros(t_len, dtype=torch.bool),
                "label": torch.tensor(lbl, dtype=torch.float32),
                "mask": torch.tensor(mask_vec, dtype=torch.float32),
                "meta": {
                    "video_id": vid,
                    "dataset": ds,
                    "split": split,
                    "group_id": f"grp_{vid}",
                    "domain": "animation" if ds == "elsagate" else "live_action",
                    "duration_sec": float(t_len * 4.0),
                    "window_sec": 4.0,
                    "n_clip": 4,
                    "num_windows": t_len,
                },
            }
            if include_all_nclip:
                for k in (1, 2, 4, 8):
                    payload[f"V_stat_{k}"] = v_stat.to(torch.float16)
            torch.save(payload, pt_dir / f"{vid}.pt")


def test_end_to_end_audit_cv_and_training(tmp_path: Path) -> None:
    pt_dir = tmp_path / "pts"
    _write_synthetic_pt_dataset(pt_dir, include_all_nclip=True)

    # 1. Audit extracted .pt files
    audit = audit_pt_directory(pt_dir)
    assert audit.total_files == 24
    assert audit.errors == []
    assert audit.leakage_groups == []

    # 2. CV benchmark (2 folds on 24 synthetic samples)
    cv_res = evaluate_5fold_cv_for_w(
        pt_dir=pt_dir,
        window_sec=4.0,
        n_clip_values=(1, 4),
        cv_folds=2,
        epochs=2,
        batch_size=8,
    )
    assert len(cv_res) == 2

    # 3. Full training + Negative-Quantile Hysteresis + Shortcut Probe + L ablation
    out_dir = tmp_path / "run_out"
    args = argparse.Namespace(
        pt_dir=pt_dir,
        cache_dir=pt_dir,
        out_dir=out_dir,
        epochs=2,
        batch_size=8,
        lr=1e-3,
        weight_decay=1e-2,
        d_model=32,
        num_heads=4,
        dropout=0.1,
        max_history=8,
        audio_dropout=0.25,
        smoothness_weight=0.01,
        sparsity_weight=0.01,
        label_weight_mode="sqrt_inv",
        no_pos_weight=False,
        max_fpr=0.20,
        hysteresis_q_med=0.90,
        hysteresis_q_high=0.98,
        xd_annotations=None,
        ablation_L=[4, 8],
        seed=42,
    )
    report = train_and_evaluate(args)

    cal = json.loads((out_dir / "calibration.json").read_text(encoding="utf-8"))
    for cname in ("violence", "disturbing", "nsfw"):
        assert cal["tau_med"][cname] <= cal["tau_high"][cname]

    assert (out_dir / "best_model_fp32.safetensors").exists()
    assert (out_dir / "history.json").exists()
    assert (out_dir / "model_fp16.safetensors").exists()
    loaded_weights = load_file(str(out_dir / "model_fp16.safetensors"))
    assert all(t.dtype == torch.float16 for t in loaded_weights.values())
    assert len(report["ablation_L"]) == 2
    assert "balanced_accuracy" in report["shortcut_probe"]
    assert "by_domain" in report["test_metrics"]

    # Explicit negative-quantile calibration & NaN-safe cross_domain_fpr sanity check
    fake_preds = {
        "video_logits": np.array([[-2.0, 0.0, 0.0], [2.0, 0.0, 0.0]]),
        "labels": np.array([[0.0, float("nan"), float("nan")], [1.0, float("nan"), float("nan")]]),
        "masks": np.array([[1.0, 0.0, 0.0], [1.0, 0.0, 0.0]]),
        "window_logits": [np.array([[-3.0, 0.0, 0.0], [-1.0, 0.0, 0.0], [-2.5, 0.0, 0.0]]), np.array([[4.0, 0.0, 0.0]])],
        "metas": [{"dataset": "xd-violence", "domain": "live_action"}, {"dataset": "xd-violence", "domain": "live_action"}],
    }
    q_cal = calibrate_on_validation(fake_preds)
    assert q_cal["tau_med"]["violence"] <= q_cal["tau_high"]["violence"]
    ev = evaluate_predictions(fake_preds, q_cal)
    assert "xd-violence" in ev["cross_domain_fpr"]


def test_cache_excludes_pilot_and_bucket_sampler(tmp_path: Path) -> None:
    pt_dir = tmp_path / "drive_features"
    cache_dir = tmp_path / "local_cache"

    def _make_pt(path: Path, vid: str, split: str, w_sec: float) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        torch.save(
            {
                "V_dyn": torch.zeros((4, FEATURE_DIM), dtype=torch.float16),
                "V_stat": torch.zeros((4, FEATURE_DIM), dtype=torch.float16),
                "A": torch.zeros((4, FEATURE_DIM), dtype=torch.float16),
                "audio_valid": torch.ones(4, dtype=torch.bool),
                "label": torch.tensor([1.0, 0.0, 0.0]),
                "mask": torch.tensor([1.0, 0.0, 0.0]),
                "meta": {
                    "video_id": vid,
                    "dataset": "xd-violence",
                    "split": split,
                    "group_id": f"grp_{vid}",
                    "window_sec": w_sec,
                    "n_clip": 4,
                },
            },
            path,
        )

    # Create official dataset tar (W=2.0) and pilot tar (W=4.0) with same video_id
    tmp_raw = tmp_path / "raw_stage"
    p_off = tmp_raw / "xd.pt"
    _make_pt(p_off, "xd__001", "train", 2.0)
    (pt_dir / "xd-violence").mkdir(parents=True)
    with tarfile.open(pt_dir / "xd-violence" / "shard_0001.tar", "w") as tf:
        tf.add(p_off, arcname="xd__001.pt")

    p_pil = tmp_raw / "pilot.pt"
    _make_pt(p_pil, "xd__001", "train", 4.0)
    (pt_dir / "pilot").mkdir(parents=True)
    with tarfile.open(pt_dir / "pilot" / "shard_0001.tar", "w") as tf:
        tf.add(p_pil, arcname="xd__001.pt")

    roots = prepare_local_pt_cache(pt_dir, cache_dir)
    recs = _discover_and_index_samples(roots, cache_dir=cache_dir)
    assert len(recs) == 1
    assert recs[0].meta["window_sec"] == pytest.approx(2.0)

    sampler = LengthBucketBatchSampler([10, 5000, 12, 4800, 8], batch_size=4, max_batch_windows=6000, shuffle=False)
    batches = list(sampler)
    for b in batches:
        assert len(b) * max([10, 5000, 12, 4800, 8][i] for i in b) <= 6000 or len(b) == 1


def test_masked_bce_label_smoothing_and_sample_weights() -> None:
    logits = torch.tensor([[12.0, -12.0, 0.0], [-12.0, 12.0, -12.0]], dtype=torch.float32)
    targets = torch.tensor([[1.0, float("nan"), 0.0], [0.0, 1.0, float("nan")]], dtype=torch.float32)
    masks = torch.tensor([[1.0, 0.0, 1.0], [1.0, 1.0, 0.0]], dtype=torch.float32)

    raw_loss, _ = masked_bce_two_level(logits, targets, masks, label_smoothing=0.0)
    smooth_loss, _ = masked_bce_two_level(logits, targets, masks, label_smoothing=0.10)
    assert torch.isfinite(smooth_loss)
    assert smooth_loss.item() > raw_loss.item()  # Smoothing keeps loss bounded away from 0.0

    sw = torch.tensor([[1.0, 0.0, 0.5], [1.0, 1.0, 0.0]], dtype=torch.float32)
    weighted_loss, _ = masked_bce_two_level(logits, targets, masks, label_smoothing=0.10, sample_weights=sw)
    assert torch.isfinite(weighted_loss)


def test_safe_negative_sharing_preserves_positives_and_excludes() -> None:
    recs = [
        SampleRecord(
            path=Path("safe_porn.pt"),
            length=4,
            label=np.array([0.0, 0.0, 0.0], dtype=np.float32),
            mask=np.array([0.0, 0.0, 1.0], dtype=np.float32),
            meta={"dataset": "pornography-2k", "split": "train"},
        ),
        SampleRecord(
            path=Path("pos_xd.pt"),
            length=4,
            label=np.array([1.0, 0.0, 0.0], dtype=np.float32),
            mask=np.array([1.0, 0.0, 0.0], dtype=np.float32),
            meta={"dataset": "xd-violence", "split": "train"},
        ),
        SampleRecord(
            path=Path("safe_excl.pt"),
            length=4,
            label=np.array([0.0, 0.0, 0.0], dtype=np.float32),
            mask=np.array([0.0, 1.0, 0.0], dtype=np.float32),
            meta={"dataset": "elsagate", "split": "train"},
        ),
    ]
    shared = _apply_safe_negative_sharing(recs, cross_domain_neg_weight=0.5, exclude_datasets={"elsagate"})
    assert np.allclose(shared[0].label, [0.0, 0.0, 0.0])
    assert np.allclose(shared[0].mask, [1.0, 1.0, 1.0])
    assert shared[0].sample_weight is not None
    assert np.allclose(shared[0].sample_weight, [0.5, 0.5, 1.0])

    # Positive & excluded samples keep original 1-hot mask
    assert np.allclose(shared[1].mask, [1.0, 0.0, 0.0])
    assert np.allclose(shared[2].mask, [0.0, 1.0, 0.0])


def test_feature_regularization_and_visual_modality_dropout() -> None:
    torch.manual_seed(0)
    model = CausalMultimodalClassifier(
        ModelConfig(d_model=32, num_heads=4, dropout=0.0, feature_dropout=0.5, feature_noise_std=0.1, max_history=4)
    )
    vd = torch.randn(4, 5, FEATURE_DIM)
    vs = torch.randn(4, 5, FEATURE_DIM)
    au = torch.randn(4, 5, FEATURE_DIM)
    sm = torch.ones(4, 5, dtype=torch.bool)
    av = torch.ones(4, 5, dtype=torch.bool)

    model.eval()
    with torch.inference_mode():
        out1 = model(vd, vs, au, sm, av)
        out2 = model(vd, vs, au, sm, av)
    assert torch.allclose(out1, out2)

    vd_valid, vs_valid = _apply_visual_modality_dropout(sm, drop_prob=1.0, training=True)
    assert vd_valid is not None and vs_valid is not None
    # Never drop both visual streams simultaneously
    assert torch.all(vd_valid | vs_valid)


def test_v2_end_to_end_training_and_cross_domain_calibration(tmp_path: Path) -> None:
    pt_dir = tmp_path / "pts_v2"
    _write_synthetic_pt_dataset(pt_dir, include_all_nclip=False)
    out_dir = tmp_path / "run_v2"
    args = argparse.Namespace(
        pt_dir=pt_dir,
        cache_dir=pt_dir,
        out_dir=out_dir,
        epochs=2,
        warmup_epochs=1,
        early_stopping_patience=2,
        batch_size=8,
        lr=2e-4,
        weight_decay=3e-2,
        d_model=32,
        num_heads=4,
        dropout=0.3,
        feature_dropout=0.2,
        feature_noise_std=0.02,
        max_history=8,
        audio_dropout=0.25,
        visual_modality_dropout=0.15,
        label_smoothing=0.10,
        smoothness_weight=0.01,
        sparsity_weight=0.01,
        share_safe_negatives=True,
        safe_share_exclude=[],
        cross_domain_neg_weight=1.0,
        calibrate_cross_domain_fpr=True,
        label_weight_mode="sqrt_inv",
        no_pos_weight=False,
        max_fpr=0.20,
        hysteresis_q_med=0.90,
        hysteresis_q_high=0.98,
        xd_annotations=None,
        ablation_L=[4],
        seed=42,
    )
    report = train_and_evaluate(args)
    assert report["train_config"]["share_safe_negatives"] is True
    assert report["train_config"]["label_smoothing"] == 0.10
    assert "raw_input" in report["shortcut_probe"]
    assert "fused_embedding" in report["shortcut_probe"]
    assert "val_cross_domain_fpr_max" in report["history"][0]


def test_domain_calibration_prevents_safe_pooling_trap_and_hysteresis_floor() -> None:
    logits_rows: list[list[float]] = []
    labels_rows: list[list[float]] = []
    masks_rows: list[list[float]] = []
    win_logits: list[np.ndarray] = []
    metas: list[dict[str, str]] = []

    # 1. elsagate (animation): clean at logit -3.0, positive at logit -0.3 -> prefers lower tau
    for _ in range(20):
        logits_rows.append([-3.0, -3.0, -3.0])
        labels_rows.append([0.0, 0.0, 0.0])
        masks_rows.append([0.0, 1.0, 0.0])
        win_logits.append(np.full((4, 3), -4.0, dtype=np.float32))
        metas.append({"dataset": "elsagate", "domain": "animation"})
    for _ in range(20):
        logits_rows.append([-3.0, -0.3, -3.0])
        labels_rows.append([0.0, 1.0, 0.0])
        masks_rows.append([0.0, 1.0, 0.0])
        win_logits.append(np.full((4, 3), -0.3, dtype=np.float32))
        metas.append({"dataset": "elsagate", "domain": "animation"})

    # 2. disturbed-youtube-kids (live_action): 20 clean at logit 0.0 (prob == 0.50 for any T), 20 pos at +2.0
    for _ in range(20):
        logits_rows.append([-3.0, 0.0, -3.0])
        labels_rows.append([0.0, 0.0, 0.0])
        masks_rows.append([0.0, 1.0, 0.0])
        win_logits.append(np.full((4, 3), 0.0, dtype=np.float32))
        metas.append({"dataset": "disturbed-youtube-kids", "domain": "live_action"})
    for _ in range(20):
        logits_rows.append([-3.0, 2.0, -3.0])
        labels_rows.append([0.0, 1.0, 0.0])
        masks_rows.append([0.0, 1.0, 0.0])
        win_logits.append(np.full((4, 3), 2.0, dtype=np.float32))
        metas.append({"dataset": "disturbed-youtube-kids", "domain": "live_action"})

    # 3. xd-violence (live_action): 200 clean samples with very low disturbing score (would mask DYTK FPR if pooled)
    for _ in range(200):
        logits_rows.append([-3.0, -4.0, -3.0])
        labels_rows.append([0.0, 0.0, 0.0])
        masks_rows.append([1.0, 0.0, 0.0])
        win_logits.append(np.full((4, 3), -4.0, dtype=np.float32))
        metas.append({"dataset": "xd-violence", "domain": "live_action"})

    preds = {
        "video_logits": np.array(logits_rows, dtype=np.float32),
        "labels": np.array(labels_rows, dtype=np.float32),
        "masks": np.array(masks_rows, dtype=np.float32),
        "window_logits": win_logits,
        "metas": metas,
    }
    cal = calibrate_on_validation(
        preds,
        max_fpr=0.10,
        enforce_cross_domain_fpr=True,
        domain_calibration=True,
    )
    assert cal["domain_calibration"] is True
    tau_anim = cal["tau_by_domain"]["disturbing"]["animation"]
    tau_live = cal["tau_by_domain"]["disturbing"]["live_action"]
    assert tau_live > 0.50  # Must cap DYTK FPR <= 0.10 despite 200 low-score xd-violence safe samples
    assert tau_anim < tau_live

    for dom in ("animation", "live_action"):
        t_med = cal["tau_med_by_domain"]["disturbing"][dom]
        t_high = cal["tau_high_by_domain"]["disturbing"][dom]
        assert 0.10 <= t_med <= t_high <= 0.99

    ev = evaluate_predictions(preds, cal)
    assert ev["by_dataset"]["elsagate"]["recall"] == 1.0
    assert ev["by_dataset"]["disturbed-youtube-kids"]["fpr"] == 0.0

    sweep = compute_threshold_sweep(preds, cal)
    assert len(sweep["disturbed-youtube-kids"]) == 9
    assert len(sweep["elsagate"]) == 9


def test_eval_checkpoint_domain_calibration_smoke(tmp_path: Path) -> None:
    pt_dir = tmp_path / "pts_eval_ckpt"
    _write_synthetic_pt_dataset(pt_dir, include_all_nclip=False)
    train_out = tmp_path / "train_run"
    base_args = argparse.Namespace(
        pt_dir=pt_dir,
        cache_dir=pt_dir,
        out_dir=train_out,
        epochs=1,
        warmup_epochs=0,
        early_stopping_patience=0,
        batch_size=8,
        lr=1e-3,
        weight_decay=1e-2,
        d_model=32,
        num_heads=4,
        dropout=0.1,
        max_history=8,
        audio_dropout=0.25,
        smoothness_weight=0.0,
        sparsity_weight=0.0,
        label_weight_mode="sqrt_inv",
        no_pos_weight=False,
        max_fpr=0.20,
        hysteresis_q_med=0.90,
        hysteresis_q_high=0.98,
        xd_annotations=None,
        ablation_L=[],
        seed=42,
    )
    train_and_evaluate(base_args)

    eval_out = tmp_path / "eval_domain_run"
    eval_args = argparse.Namespace(
        **{
            **vars(base_args),
            "out_dir": eval_out,
            "eval_checkpoint": train_out / "best_model_fp32.safetensors",
            "domain_calibration": True,
            "calibrate_cross_domain_fpr": True,
        }
    )
    report = train_and_evaluate(eval_args)
    assert report["history"] == []
    assert report["calibration"]["domain_calibration"] is True
    assert "tau_by_domain" in report["calibration"]
    assert "threshold_sweep" in report
    assert "val" in report["threshold_sweep"] and "test" in report["threshold_sweep"]
    assert (eval_out / "calibration.json").exists()
    assert not (eval_out / "model_fp16.safetensors").exists()


def test_crawl_filters_fail_closed_cgi_and_channel_cap() -> None:
    blocklist = {
        "blocked_video_ids": ["vid_old"],
        "blocked_channel_ids": ["UCKqx9r4mrFglauNBJc1L_eg"],
        "blocked_channel_titles": ["[토이푸딩] toypudding tv"],
    }
    assert evaluate_candidate({"id": "v1", "duration": 120}, blocklist)[1] == "missing_channel_id"
    assert evaluate_candidate({"id": "v1", "channel_id": "UC1", "duration": None}, blocklist)[1] == "missing_duration"
    assert (
        evaluate_candidate(
            {"id": "v1", "channel_id": "UCKqx9r4mrFglauNBJc1L_eg", "channel": "ToyPudding TV", "duration": 120},
            blocklist,
        )[1]
        == "blocked_channel"
    )
    assert (
        evaluate_candidate(
            {"id": "v1", "channel_id": "UC_LEGO", "channel": "LEGO", "title": "LEGO 3D Cartoon Episode", "duration": 120},
            blocklist,
        )[1]
        == "excluded_keyword"
    )
    counts = {"cluster_diana_family": 12}
    assert (
        evaluate_candidate(
            {"id": "v2", "channel_id": "UC_DIANA2", "channel": "Diana and Roma EN", "title": "Pretend Play", "duration": 180},
            blocklist,
            channel_counts=counts,
            max_per_channel=12,
        )[1]
        == "channel_cap_reached"
    )
    assert (
        evaluate_candidate(
            {"id": "v3", "channel_id": "UC_X", "channel": "X", "title": "A | B | C | D", "duration": 200},
            blocklist,
        )[1]
        == "multi_segment_compilation"
    )
    assert (
        evaluate_candidate(
            {"id": "v4", "channel_id": "UC_X", "channel": "X", "title": "Best of Nursery Rhymes", "duration": 200},
            blocklist,
        )[1]
        == "excluded_keyword"
    )
    assert sum(len(v) for v in DEFAULT_SWEEP_CHANNELS.values()) >= 20
    assert parse_iso8601_duration("PT5M12S") == 312.0


def test_mine_hard_negatives_group_balance_and_channel_cap() -> None:
    rows = []
    # rescue_toys: 5 candidates >= 0.10 from 1 channel -> capped at 3
    for i in range(5):
        rows.append({"video_id": f"rt_{i}", "yt_id": f"y_rt_{i}", "group": "rescue_toys", "creator_key": "ch_a", "vid_p": 0.8 - i * 0.05})
    # crying_family_vlog: 1 >= 0.10 + 3 in [0.05, 0.10) -> triggers soft fallback to meet min_per_group=3
    rows.append({"video_id": "cr_0", "yt_id": "y_cr_0", "group": "crying_family_vlog", "creator_key": "ch_b", "vid_p": 0.40})
    rows.append({"video_id": "cr_1", "yt_id": "y_cr_1", "group": "crying_family_vlog", "creator_key": "ch_c", "vid_p": 0.08})
    rows.append({"video_id": "cr_2", "yt_id": "y_cr_2", "group": "crying_family_vlog", "creator_key": "ch_c", "vid_p": 0.06})
    rows.append({"video_id": "cr_excl", "yt_id": "y_cr_x", "group": "crying_family_vlog", "creator_key": "ch_c", "vid_p": 0.99})

    selected, stats = select_hard_negatives(
        rows,
        top_k_per_group=4,
        min_per_group=3,
        min_prob=0.10,
        fallback_min_prob=0.05,
        max_per_channel=3,
        exclude_ids={"cr_excl"},
    )
    sel_ids = {r["video_id"] for r in selected}
    assert "cr_excl" not in sel_ids
    assert stats["rescue_toys"]["selected"] == 3  # Capped by max_per_channel=3
    assert stats["crying_family_vlog"]["used_fallback"] is True
    assert stats["crying_family_vlog"]["selected"] == 3


def test_extra_train_hard_negatives_whitelist_and_leakage_guard(tmp_path: Path) -> None:
    pt_dir = tmp_path / "base_pts"
    _write_synthetic_pt_dataset(pt_dir, include_all_nclip=False)

    extra_dir = tmp_path / "extra_pts"
    extra_dir.mkdir(parents=True, exist_ok=True)
    for vid, gid in (("hn__keep", "grp_hn_1"), ("hn__drop", "grp_hn_2")):
        torch.save(
            {
                "V_dyn": torch.zeros((4, FEATURE_DIM), dtype=torch.float16),
                "V_stat": torch.zeros((4, FEATURE_DIM), dtype=torch.float16),
                "A": torch.zeros((4, FEATURE_DIM), dtype=torch.float16),
                "audio_valid": torch.ones(4, dtype=torch.bool),
                "label": torch.tensor([0.0, 0.0, 0.0]),
                "mask": torch.tensor([1.0, 1.0, 1.0]),
                "meta": {"video_id": vid, "dataset": "hard-negatives-v3", "split": "train", "group_id": gid, "window_sec": 4.0, "n_clip": 4},
            },
            extra_dir / f"{vid}.pt",
        )

    wl_path = tmp_path / "selected_ids.json"
    wl_path.write_text(json.dumps(["hn__keep"]), encoding="utf-8")

    # Verify disturbing_only mask [0, 1, 0] + whitelist
    val_dummy = [SampleRecord(Path("v.pt"), 4, np.zeros(3, dtype=np.float32), np.ones(3, dtype=np.float32), {"video_id": "v_val", "group_id": "grp_val"})]
    loaded = _load_extra_train_hard_negatives(extra_dir, tmp_path / "cache", wl_path, "disturbing_only", val_dummy, [])
    assert len(loaded) == 1
    assert loaded[0].meta["video_id"] == "hn__keep"
    assert np.allclose(loaded[0].mask, [0.0, 1.0, 0.0])

    # Leakage guard raises if group_id overlaps val/test
    val_overlap = [SampleRecord(Path("v.pt"), 4, np.zeros(3, dtype=np.float32), np.ones(3, dtype=np.float32), {"video_id": "other", "group_id": "grp_hn_1"})]
    with pytest.raises(ValueError, match="Leakage detected"):
        _load_extra_train_hard_negatives(extra_dir, tmp_path / "cache", wl_path, "all", val_overlap, [])

    out_dir = tmp_path / "run_v3_smoke"
    args = argparse.Namespace(
        pt_dir=pt_dir,
        cache_dir=pt_dir,
        out_dir=out_dir,
        epochs=1,
        warmup_epochs=0,
        early_stopping_patience=0,
        batch_size=8,
        lr=1e-3,
        weight_decay=1e-2,
        d_model=32,
        num_heads=4,
        dropout=0.1,
        max_history=8,
        audio_dropout=0.25,
        smoothness_weight=0.0,
        sparsity_weight=0.0,
        share_safe_negatives=True,
        extra_train_pt_dir=extra_dir,
        extra_train_whitelist=wl_path,
        extra_train_mask="disturbing_only",
        label_weight_mode="sqrt_inv",
        no_pos_weight=False,
        max_fpr=0.20,
        hysteresis_q_med=0.90,
        hysteresis_q_high=0.98,
        xd_annotations=None,
        ablation_L=[],
        seed=42,
    )
    rep = train_and_evaluate(args)
    assert rep["train_config"]["extra_train_count"] == 1
    assert rep["train_config"]["extra_train_mask"] == "disturbing_only"
