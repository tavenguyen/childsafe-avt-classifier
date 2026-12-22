"""Phase 0 Risk Spikes: Online Causal Fusion parity (PE sliding) & animation FPR check.

Spike 2 (ADR-004):
    Quantifies logit/probability divergence when running CausalMultimodalClassifier on a
    sliding window of length L=8 (relative positional indices 0..7) versus the full sequence
    at t > 60 s (window index >= 30, W=2.0 s). Also checks right-padding with seq_mask=False
    for startup windows k < 8 and audio_valid=False masking parity.

Spike 3 (ADR-004):
    Optional window-level FPR audit for disturbing (animation) at tau_high=0.10 on real
    pre-extracted feature files passed via --features-dir (.npz / .safetensors / .pt with
    weights_only=True). Skipped honestly when no feature directory is provided.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import torch
from safetensors.torch import load_file

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.training import FEATURE_DIM, LABEL_NAMES  # noqa: E402
from scripts.training.causal_fusion_model import (  # noqa: E402
    CausalMultimodalClassifier,
    ModelConfig,
)

DEFAULT_MODEL_DIR = REPO_ROOT / "runs" / "causal_fusion_v3"
LOGIT_DIFF_THRESHOLD = 0.02
FPR_THRESHOLD = 0.10


def _load_model(model_dir: Path, weights_name: str, device: torch.device) -> tuple[CausalMultimodalClassifier, dict[str, Any]]:
    config_path = model_dir / "model_config.json"
    calib_path = model_dir / "calibration.json"
    weights_path = model_dir / weights_name

    raw_cfg = json.loads(config_path.read_text(encoding="utf-8"))
    calibration = json.loads(calib_path.read_text(encoding="utf-8"))

    cfg = ModelConfig(**raw_cfg)
    model = CausalMultimodalClassifier(cfg)
    state_dict = load_file(str(weights_path), device="cpu")
    model.load_state_dict(state_dict, strict=True)
    model = model.to(device=device, dtype=torch.float32)
    model.eval()
    return model, calibration


def _forward_with_start_pos(
    model: CausalMultimodalClassifier,
    v_dyn: torch.Tensor,
    v_stat: torch.Tensor,
    audio: torch.Tensor,
    seq_mask: torch.Tensor,
    audio_valid: torch.Tensor,
    start_pos: int,
    max_history: int,
) -> torch.Tensor:
    """Mirror CausalMultimodalClassifier.forward while offsetting SinusoidalPositionalEncoding."""
    seq_v = seq_mask.to(dtype=torch.bool)
    aud_v = audio_valid.to(dtype=torch.bool) & seq_v

    vd_n = model.norm_vdyn(v_dyn)
    vs_n = model.norm_vstat(v_stat)
    v_cat = torch.cat([vd_n, vs_n], dim=-1) * seq_v.unsqueeze(-1).to(dtype=vd_n.dtype)

    a_norm = model.norm_audio(audio)
    aud_f = aud_v.unsqueeze(-1).to(dtype=a_norm.dtype)
    missing_tok = model.missing_audio_emb.to(dtype=a_norm.dtype)
    a_clean = (a_norm * aud_f + missing_tok * (1.0 - aud_f)) * seq_v.unsqueeze(-1).to(dtype=a_norm.dtype)

    h_v = model.proj_act(model.visual_proj(v_cat))
    h_a = model.proj_act(model.audio_proj(a_clean))

    seq_len = h_v.shape[1]
    end_pos = start_pos + seq_len
    if end_pos > model.pos_enc.pe.shape[1]:
        new_len = max(end_pos, model.pos_enc.pe.shape[1] * 2)
        model.pos_enc.pe = model.pos_enc._build_pe(new_len, model.pos_enc.d_model, device=h_v.device)
    pe_slice = model.pos_enc.pe[:, start_pos:end_pos, :].to(dtype=h_v.dtype, device=h_v.device)

    h_v = (h_v + pe_slice) * seq_v.unsqueeze(-1).to(dtype=h_v.dtype)
    h_a = (h_a + pe_slice) * seq_v.unsqueeze(-1).to(dtype=h_a.dtype)

    out_v = model.cross_a_to_v(h_v, h_a, query_valid=seq_v, kv_valid=aud_v, max_history=max_history)
    out_a = model.cross_v_to_a(h_a, h_v, query_valid=seq_v, kv_valid=seq_v, max_history=max_history)

    fused = torch.cat([out_v, out_a], dim=-1)
    temporal = model.temporal_act(model.temporal_conv(model.temporal_norm(fused)))
    fused = (fused + temporal) * seq_v.unsqueeze(-1).to(dtype=fused.dtype)
    return model.classifier(fused)


def _apply_temperature(logits: torch.Tensor, calibration: dict[str, Any]) -> torch.Tensor:
    temps = torch.tensor(
        [float(calibration["temperature"][name]) for name in LABEL_NAMES],
        dtype=logits.dtype,
        device=logits.device,
    )
    return torch.sigmoid(logits / temps)


@torch.inference_mode()
def run_spike_2_pe_and_padding(
    model: CausalMultimodalClassifier,
    calibration: dict[str, Any],
    device: torch.device,
    history_len: int = 8,
    seq_len: int = 60,
    batch_size: int = 4,
    seed: int = 42,
) -> dict[str, Any]:
    gen = torch.Generator(device=device).manual_seed(seed)
    v_dyn = torch.randn(batch_size, seq_len, FEATURE_DIM, generator=gen, device=device)
    v_stat = torch.randn(batch_size, seq_len, FEATURE_DIM, generator=gen, device=device)
    audio = torch.randn(batch_size, seq_len, FEATURE_DIM, generator=gen, device=device)
    seq_mask = torch.ones(batch_size, seq_len, dtype=torch.bool, device=device)
    # Include mixed missing-audio windows to match production conditions
    audio_valid = torch.rand(batch_size, seq_len, generator=gen, device=device) > 0.2

    full_logits = model(
        v_dyn, v_stat, audio, seq_mask, audio_valid, max_history=history_len
    )
    full_probs = _apply_temperature(full_logits, calibration)

    # Check windows at t > 60 s (window index >= 30 with W=2.0 s)
    start_check = 30
    rel_logit_diffs: list[float] = []
    rel_prob_diffs: list[float] = []
    offset_logit_diffs: list[float] = []

    for t in range(start_check, seq_len):
        win_start = t - history_len + 1
        win_end = t + 1
        sl_vd = v_dyn[:, win_start:win_end, :]
        sl_vs = v_stat[:, win_start:win_end, :]
        sl_au = audio[:, win_start:win_end, :]
        sl_sm = seq_mask[:, win_start:win_end]
        sl_av = audio_valid[:, win_start:win_end]

        rel_logits = model(sl_vd, sl_vs, sl_au, sl_sm, sl_av, max_history=history_len)[:, -1, :]
        rel_probs = _apply_temperature(rel_logits, calibration)
        offset_logits = _forward_with_start_pos(
            model, sl_vd, sl_vs, sl_au, sl_sm, sl_av, start_pos=win_start, max_history=history_len
        )[:, -1, :]

        rel_logit_diffs.append(float((rel_logits - full_logits[:, t, :]).abs().max().item()))
        rel_prob_diffs.append(float((rel_probs - full_probs[:, t, :]).abs().max().item()))
        offset_logit_diffs.append(float((offset_logits - full_logits[:, t, :]).abs().max().item()))

    # Verify right-pad (seq_mask=False on right) parity for startup k < history_len
    right_pad_diffs: list[float] = []
    for k in range(1, history_len):
        pad_len = history_len - k
        rp_vd = torch.cat([v_dyn[:, :k, :], torch.zeros(batch_size, pad_len, FEATURE_DIM, device=device)], dim=1)
        rp_vs = torch.cat([v_stat[:, :k, :], torch.zeros(batch_size, pad_len, FEATURE_DIM, device=device)], dim=1)
        rp_au = torch.cat([audio[:, :k, :], torch.zeros(batch_size, pad_len, FEATURE_DIM, device=device)], dim=1)
        rp_sm = torch.cat([seq_mask[:, :k], torch.zeros(batch_size, pad_len, dtype=torch.bool, device=device)], dim=1)
        rp_av = torch.cat([audio_valid[:, :k], torch.zeros(batch_size, pad_len, dtype=torch.bool, device=device)], dim=1)

        rp_logits = model(rp_vd, rp_vs, rp_au, rp_sm, rp_av, max_history=history_len)[:, k - 1, :]
        right_pad_diffs.append(float((rp_logits - full_logits[:, k - 1, :]).abs().max().item()))

    max_rel_logit_diff = max(rel_logit_diffs)
    mean_rel_logit_diff = float(np.mean(rel_logit_diffs))
    max_rel_prob_diff = max(rel_prob_diffs)
    max_offset_logit_diff = max(offset_logit_diffs)
    max_right_pad_diff = max(right_pad_diffs)

    needs_start_pos = max_rel_logit_diff > LOGIT_DIFF_THRESHOLD
    return {
        "status": "PASS",
        "history_len": history_len,
        "windows_checked": f"[{start_check}..{seq_len - 1}] (t={start_check * 2}s..{(seq_len - 1) * 2}s)",
        "max_abs_logit_diff_relative_pe": round(max_rel_logit_diff, 6),
        "mean_abs_logit_diff_relative_pe": round(mean_rel_logit_diff, 6),
        "max_abs_prob_diff_relative_pe": round(max_rel_prob_diff, 6),
        "max_abs_logit_diff_with_start_pos": round(max_offset_logit_diff, 6),
        "max_abs_logit_diff_right_pad_k_lt_L": round(max_right_pad_diff, 6),
        "threshold": LOGIT_DIFF_THRESHOLD,
        "recommendation": (
            "ADD start_pos offset to SinusoidalPositionalEncoding in av_engine.py"
            if needs_start_pos
            else "relative PE (0..L-1) is within threshold"
        ),
    }


def _load_feature_file(path: Path) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor] | None:
    """Load (v_dyn, v_stat, audio, audio_valid) safely without pickle."""
    if path.suffix == ".safetensors":
        data = load_file(str(path), device="cpu")
        if not {"v_dyn", "v_stat", "audio"}.issubset(data):
            return None
        vd, vs, au = data["v_dyn"].float(), data["v_stat"].float(), data["audio"].float()
        av = data["audio_valid"].bool() if "audio_valid" in data else torch.ones(vd.shape[0], dtype=torch.bool)
        return vd, vs, au, av
    if path.suffix == ".npz":
        with np.load(path, allow_pickle=False) as npz:
            if not {"v_dyn", "v_stat", "audio"}.issubset(npz.files):
                return None
            vd = torch.from_numpy(npz["v_dyn"]).float()
            vs = torch.from_numpy(npz["v_stat"]).float()
            au = torch.from_numpy(npz["audio"]).float()
            av = (
                torch.from_numpy(npz["audio_valid"]).bool()
                if "audio_valid" in npz.files
                else torch.ones(vd.shape[0], dtype=torch.bool)
            )
            return vd, vs, au, av
    if path.suffix == ".pt":
        obj = torch.load(path, map_location="cpu", weights_only=True)
        if not isinstance(obj, dict) or not {"v_dyn", "v_stat", "audio"}.issubset(obj):
            return None
        vd, vs, au = obj["v_dyn"].float(), obj["v_stat"].float(), obj["audio"].float()
        av = obj["audio_valid"].bool() if "audio_valid" in obj else torch.ones(vd.shape[0], dtype=torch.bool)
        return vd, vs, au, av
    return None


@torch.inference_mode()
def run_spike_3_animation_fpr(
    model: CausalMultimodalClassifier,
    calibration: dict[str, Any],
    features_dir: Path | None,
    device: torch.device,
    history_len: int = 8,
) -> dict[str, Any]:
    tau_high_anim = float(calibration["tau_high_by_domain"]["disturbing"]["animation"])
    tau_med_anim = float(calibration["tau_med_by_domain"]["disturbing"]["animation"])

    if features_dir is None:
        return {
            "status": "SKIPPED",
            "reason": "No --features-dir provided (no pre-extracted clean animation features available locally).",
            "tau_med_animation": tau_med_anim,
            "tau_high_animation": tau_high_anim,
        }
    if not features_dir.is_dir():
        return {
            "status": "SKIPPED",
            "reason": f"Directory not found: {features_dir}",
            "tau_med_animation": tau_med_anim,
            "tau_high_animation": tau_high_anim,
        }

    candidates = sorted(
        p for p in features_dir.rglob("*") if p.suffix in {".safetensors", ".npz", ".pt"}
    )
    total_windows = 0
    fp_high = 0
    fp_med = 0
    files_used = 0
    disturbing_idx = LABEL_NAMES.index("disturbing")

    for path in candidates:
        loaded = _load_feature_file(path)
        if loaded is None:
            continue
        vd, vs, au, av = (t.unsqueeze(0).to(device) for t in loaded)
        seq_mask = torch.ones(1, vd.shape[1], dtype=torch.bool, device=device)
        logits = model(vd, vs, au, seq_mask, av, max_history=history_len)
        probs = _apply_temperature(logits, calibration)[0, :, disturbing_idx]
        total_windows += int(probs.numel())
        fp_high += int((probs >= tau_high_anim).sum().item())
        fp_med += int((probs >= tau_med_anim).sum().item())
        files_used += 1

    if total_windows == 0:
        return {
            "status": "SKIPPED",
            "reason": f"No valid feature files (keys: v_dyn, v_stat, audio) found in {features_dir}",
            "tau_med_animation": tau_med_anim,
            "tau_high_animation": tau_high_anim,
        }

    fpr_high = fp_high / total_windows
    fpr_med = fp_med / total_windows
    return {
        "status": "PASS",
        "files_used": files_used,
        "total_windows": total_windows,
        "tau_med_animation": tau_med_anim,
        "tau_high_animation": tau_high_anim,
        "fpr_med_window": round(fpr_med, 4),
        "fpr_high_window": round(fpr_high, 4),
        "recommendation": (
            "Generate calibration_online.json for serving (keep calibration.json for offline report)"
            if fpr_high > FPR_THRESHOLD
            else "tau_high_animation is within 10% window FPR threshold"
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify causal_fusion_v3 online parity spikes.")
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--weights", type=str, default="model_fp16.safetensors")
    parser.add_argument("--features-dir", type=Path, default=None)
    parser.add_argument("--history-len", type=int, default=8)
    args = parser.parse_args()

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model, calibration = _load_model(args.model_dir, args.weights, device)

    report = {
        "device": str(device),
        "weights": str(args.model_dir / args.weights),
        "spike_2_pe_and_padding": run_spike_2_pe_and_padding(
            model, calibration, device=device, history_len=args.history_len
        ),
        "spike_3_animation_fpr": run_spike_3_animation_fpr(
            model, calibration, features_dir=args.features_dir, device=device, history_len=args.history_len
        ),
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
