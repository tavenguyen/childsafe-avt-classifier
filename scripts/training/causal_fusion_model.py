"""Online Causal Multimodal Fusion model, Top-K MIL pooling, and 2-level Masked BCE losses."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import torch
import torch.nn.functional as F
from torch import nn

from scripts.training import FEATURE_DIM, LABEL_NAMES, NUM_CLASSES


@dataclass(frozen=True)
class ModelConfig:
    """Architecture hyperparameters serialized alongside model weights."""

    visual_dim: int = FEATURE_DIM * 2
    audio_dim: int = FEATURE_DIM
    d_model: int = 256
    num_heads: int = 4
    conv_kernel_size: int = 3
    dropout: float = 0.2
    feature_dropout: float = 0.0
    feature_noise_std: float = 0.0
    max_history: int | None = 8
    num_classes: int = NUM_CLASSES
    window_sec: float | None = None
    n_clip: int | None = None

    def to_dict(self) -> dict[str, int | float | None]:
        return asdict(self)


class CausalConv1d(nn.Module):
    """1D Causal Convolution with left-only zero padding (never leaks future steps)."""

    def __init__(
        self,
        in_channels: int,
        out_channels: int,
        kernel_size: int = 3,
        bias: bool = True,
    ) -> None:
        super().__init__()
        if kernel_size < 1:
            raise ValueError(f"kernel_size must be >= 1, got {kernel_size}")
        self.pad = kernel_size - 1
        self.conv = nn.Conv1d(in_channels, out_channels, kernel_size, padding=self.pad, bias=bias)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """x: (B, T, C_in) -> (B, T, C_out)."""
        out = self.conv(x.transpose(1, 2))
        if self.pad > 0:
            out = out[:, :, : -self.pad]
        return out.transpose(1, 2)


class SinusoidalPositionalEncoding(nn.Module):
    """Dynamic sinusoidal positional encoding expanding safely for long videos."""

    def __init__(self, d_model: int, initial_max_len: int = 1024) -> None:
        super().__init__()
        self.d_model = d_model
        pe = self._build_pe(initial_max_len, d_model, device=torch.device("cpu"))
        self.register_buffer("pe", pe, persistent=False)

    @staticmethod
    def _build_pe(
        max_len: int,
        d_model: int,
        device: torch.device,
        start_pos: int = 0,
    ) -> torch.Tensor:
        position = torch.arange(
            start_pos,
            start_pos + max_len,
            dtype=torch.float32,
            device=device,
        ).unsqueeze(1)
        div_term = torch.exp(
            torch.arange(0, d_model, 2, dtype=torch.float32, device=device)
            * (-math.log(10000.0) / d_model)
        )
        pe = torch.zeros(1, max_len, d_model, dtype=torch.float32, device=device)
        pe[0, :, 0::2] = torch.sin(position * div_term)
        pe[0, :, 1::2] = torch.cos(position * div_term[: d_model // 2])
        return pe

    def forward(self, x: torch.Tensor, start_pos: int = 0) -> torch.Tensor:
        """x: (B, T, d_model); slice buffer or compute on-the-fly without mutating `self.pe`."""
        if start_pos < 0:
            raise ValueError(f"start_pos must be >= 0, got {start_pos}")
        seq_len = x.shape[1]
        if seq_len == 0:
            return x
        end_pos = start_pos + seq_len
        if end_pos <= self.pe.shape[1]:
            pe_slice = self.pe[:, start_pos:end_pos, :].to(dtype=x.dtype, device=x.device)
        else:
            pe_slice = self._build_pe(
                seq_len,
                self.d_model,
                device=x.device,
                start_pos=start_pos,
            ).to(dtype=x.dtype)
        return x + pe_slice


def build_causal_band_mask(
    seq_len: int,
    max_history: int | None,
    device: torch.device,
) -> torch.Tensor:
    """Return bool mask of shape (T, T) where True means ALLOWED (0 <= i - j < L)."""
    idx = torch.arange(seq_len, device=device)
    diff = idx.unsqueeze(1) - idx.unsqueeze(0)  # diff[i, j] = i - j
    allowed = diff >= 0
    if max_history is not None:
        if max_history < 1:
            raise ValueError(f"max_history must be >= 1 or None, got {max_history}")
        allowed = allowed & (diff < max_history)
    return allowed


class SafeCausalCrossModalAttention(nn.Module):
    """Pre-LN Local Causal Cross-Modal Attention with O(B*H*T*L) memory and all-masked NaN guard."""

    def __init__(self, d_model: int, num_heads: int, dropout: float = 0.2) -> None:
        super().__init__()
        if d_model % num_heads != 0:
            raise ValueError(f"d_model ({d_model}) must be divisible by num_heads ({num_heads})")
        self.d_model = d_model
        self.num_heads = num_heads
        self.head_dim = d_model // num_heads
        self.scale = 1.0 / math.sqrt(self.head_dim)

        self.norm_q = nn.LayerNorm(d_model)
        self.norm_kv = nn.LayerNorm(d_model)
        self.q_proj = nn.Linear(d_model, d_model)
        self.k_proj = nn.Linear(d_model, d_model)
        self.v_proj = nn.Linear(d_model, d_model)
        self.out_proj = nn.Linear(d_model, d_model)
        self.attn_drop = nn.Dropout(dropout)
        self.drop = nn.Dropout(dropout)
        self.norm_ffn = nn.LayerNorm(d_model)
        self.ffn = nn.Sequential(
            nn.Linear(d_model, d_model * 2),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(d_model * 2, d_model),
            nn.Dropout(dropout),
        )

    def _local_band_attention(
        self,
        q: torch.Tensor,
        k: torch.Tensor,
        v: torch.Tensor,
        q_v: torch.Tensor,
        kv_v: torch.Tensor,
        max_history: int,
    ) -> torch.Tensor:
        """Compute O(B*H*T*L) causal band attention without materializing (T, T) matrices."""
        if max_history < 1:
            raise ValueError(f"max_history must be >= 1 or None, got {max_history}")
        batch_size, _, seq_len, _ = q.shape
        win_len = min(max_history, seq_len)

        k_pad = F.pad(k, (0, 0, win_len - 1, 0))
        v_pad = F.pad(v, (0, 0, win_len - 1, 0))
        # unfold -> (B, H, T, D_h, L) -> (B, H, T, L, D_h)
        k_win = k_pad.unfold(dimension=2, size=win_len, step=1).permute(0, 1, 2, 4, 3)
        v_win = v_pad.unfold(dimension=2, size=win_len, step=1).permute(0, 1, 2, 4, 3)

        kv_pad = F.pad(kv_v, (win_len - 1, 0), value=False)
        kv_win = kv_pad.unfold(dimension=1, size=win_len, step=1)  # (B, T, L)
        row_has_kv = kv_win.any(dim=-1)  # (B, T)

        safe_kv_win = kv_win
        if (~row_has_kv).any():
            # Unmask self-position (last slot in window) temporarily to prevent softmax(-inf) -> NaN
            safe_kv_win = kv_win.clone()
            safe_kv_win[:, :, -1] = safe_kv_win[:, :, -1] | (~row_has_kv)

        scores = torch.einsum("bhtd,bhtld->bhtl", q, k_win) * self.scale
        neg_inf = torch.finfo(scores.dtype).min
        scores = scores.masked_fill(~safe_kv_win[:, None, :, :], neg_inf)

        probs = F.softmax(scores.float(), dim=-1).to(dtype=q.dtype)
        probs = self.attn_drop(probs)
        attn_out = torch.einsum("bhtl,bhtld->bhtd", probs, v_win)
        attn_out = attn_out.transpose(1, 2).contiguous().view(batch_size, seq_len, self.d_model)
        attn_out = self.out_proj(attn_out)
        valid_out = (row_has_kv & q_v).unsqueeze(-1)
        return torch.where(valid_out, attn_out, torch.zeros_like(attn_out))

    def _full_causal_attention(
        self,
        q: torch.Tensor,
        k: torch.Tensor,
        v: torch.Tensor,
        q_v: torch.Tensor,
        kv_v: torch.Tensor,
    ) -> torch.Tensor:
        """Fallback O(B*H*T^2) causal attention when max_history is None."""
        batch_size, _, seq_len, _ = q.shape
        band_allowed = build_causal_band_mask(seq_len, max_history=None, device=q.device)
        allowed = band_allowed.unsqueeze(0) & kv_v.unsqueeze(1)  # (B, T, T)
        row_has_kv = allowed.any(dim=-1)  # (B, T)

        safe_allowed = allowed
        if (~row_has_kv).any():
            diag_mask = torch.eye(seq_len, dtype=torch.bool, device=q.device).unsqueeze(0)
            safe_allowed = torch.where(row_has_kv.unsqueeze(-1), allowed, diag_mask)

        scores = torch.matmul(q, k.transpose(-2, -1)) * self.scale
        neg_inf = torch.finfo(scores.dtype).min
        scores = scores.masked_fill(~safe_allowed[:, None, :, :], neg_inf)

        probs = F.softmax(scores.float(), dim=-1).to(dtype=q.dtype)
        probs = self.attn_drop(probs)
        attn_out = torch.matmul(probs, v)
        attn_out = attn_out.transpose(1, 2).contiguous().view(batch_size, seq_len, self.d_model)
        attn_out = self.out_proj(attn_out)
        valid_out = (row_has_kv & q_v).unsqueeze(-1)
        return torch.where(valid_out, attn_out, torch.zeros_like(attn_out))

    def forward(
        self,
        query: torch.Tensor,
        kv: torch.Tensor,
        query_valid: torch.Tensor,
        kv_valid: torch.Tensor,
        max_history: int | None = 8,
    ) -> torch.Tensor:
        """query/kv: (B, T, D); query_valid/kv_valid: bool (B, T) where True = valid token."""
        batch_size, seq_len, _ = query.shape
        if seq_len == 0:
            return query

        q_norm = self.norm_q(query)
        kv_norm = self.norm_kv(kv)
        q_v = query_valid.to(dtype=torch.bool)
        kv_v = kv_valid.to(dtype=torch.bool)

        q = self.q_proj(q_norm).view(batch_size, seq_len, self.num_heads, self.head_dim).transpose(1, 2)
        k = self.k_proj(kv_norm).view(batch_size, seq_len, self.num_heads, self.head_dim).transpose(1, 2)
        v = self.v_proj(kv_norm).view(batch_size, seq_len, self.num_heads, self.head_dim).transpose(1, 2)

        if max_history is not None:
            attn_out = self._local_band_attention(q, k, v, q_v, kv_v, max_history=max_history)
        else:
            attn_out = self._full_causal_attention(q, k, v, q_v, kv_v)

        x = query + self.drop(attn_out)
        x = x + self.ffn(self.norm_ffn(x))
        return x * q_v.unsqueeze(-1).to(dtype=x.dtype)


class CausalMultimodalClassifier(nn.Module):
    """Online Causal Audio-Visual Fusion Network for 3-class multi-label classification."""

    def __init__(self, config: ModelConfig | None = None) -> None:
        super().__init__()
        self.config = config or ModelConfig()
        cfg = self.config

        self.norm_vdyn = nn.LayerNorm(FEATURE_DIM)
        self.norm_vstat = nn.LayerNorm(FEATURE_DIM)
        self.norm_audio = nn.LayerNorm(FEATURE_DIM)
        self.feat_drop = nn.Dropout(cfg.feature_dropout)
        self.missing_audio_emb = nn.Parameter(torch.zeros(1, 1, FEATURE_DIM))
        nn.init.normal_(self.missing_audio_emb, mean=0.0, std=0.02)

        self.visual_proj = CausalConv1d(cfg.visual_dim, cfg.d_model, kernel_size=cfg.conv_kernel_size)
        self.audio_proj = CausalConv1d(cfg.audio_dim, cfg.d_model, kernel_size=cfg.conv_kernel_size)
        self.pos_enc = SinusoidalPositionalEncoding(cfg.d_model)
        self.proj_act = nn.GELU()
        self.proj_drop = nn.Dropout(cfg.dropout)

        self.cross_a_to_v = SafeCausalCrossModalAttention(cfg.d_model, cfg.num_heads, cfg.dropout)
        self.cross_v_to_a = SafeCausalCrossModalAttention(cfg.d_model, cfg.num_heads, cfg.dropout)

        fused_dim = cfg.d_model * 2
        self.temporal_norm = nn.LayerNorm(fused_dim)
        self.temporal_conv = CausalConv1d(fused_dim, fused_dim, kernel_size=cfg.conv_kernel_size)
        self.temporal_act = nn.GELU()
        self.temporal_drop = nn.Dropout(cfg.dropout)

        self.classifier = nn.Linear(fused_dim, cfg.num_classes)

    def _regularize_features(self, x: torch.Tensor) -> torch.Tensor:
        if not self.training:
            return x
        noise_std = self.config.feature_noise_std
        if noise_std > 0.0:
            x = x + torch.randn_like(x) * noise_std
        if self.config.feature_dropout > 0.0:
            x = self.feat_drop(x)
        return x

    def forward(
        self,
        v_dyn: torch.Tensor,
        v_stat: torch.Tensor,
        audio: torch.Tensor,
        seq_mask: torch.Tensor,
        audio_valid: torch.Tensor,
        max_history: int | None = None,
        return_features: bool = False,
        v_dyn_valid: torch.Tensor | None = None,
        v_stat_valid: torch.Tensor | None = None,
        start_pos: int = 0,
    ) -> torch.Tensor | tuple[torch.Tensor, torch.Tensor]:
        """Forward pass returning raw window logits (B, T, 3) and optionally fused features."""
        seq_v = seq_mask.to(dtype=torch.bool)
        aud_v = audio_valid.to(dtype=torch.bool) & seq_v

        vd_n = self._regularize_features(self.norm_vdyn(v_dyn))
        vs_n = self._regularize_features(self.norm_vstat(v_stat))
        if v_dyn_valid is not None:
            vd_n = vd_n * (v_dyn_valid.to(dtype=torch.bool) & seq_v).unsqueeze(-1).to(dtype=vd_n.dtype)
        if v_stat_valid is not None:
            vs_n = vs_n * (v_stat_valid.to(dtype=torch.bool) & seq_v).unsqueeze(-1).to(dtype=vs_n.dtype)

        v_cat = torch.cat([vd_n, vs_n], dim=-1)
        v_cat = v_cat * seq_v.unsqueeze(-1).to(dtype=v_cat.dtype)

        a_norm = self._regularize_features(self.norm_audio(audio))
        aud_f = aud_v.unsqueeze(-1).to(dtype=a_norm.dtype)
        missing_tok = self.missing_audio_emb.to(dtype=a_norm.dtype)
        a_clean = a_norm * aud_f + missing_tok * (1.0 - aud_f)
        a_clean = a_clean * seq_v.unsqueeze(-1).to(dtype=a_clean.dtype)

        h_v = self.proj_drop(self.proj_act(self.visual_proj(v_cat)))
        h_a = self.proj_drop(self.proj_act(self.audio_proj(a_clean)))
        h_v = self.pos_enc(h_v, start_pos=start_pos) * seq_v.unsqueeze(-1).to(dtype=h_v.dtype)
        h_a = self.pos_enc(h_a, start_pos=start_pos) * seq_v.unsqueeze(-1).to(dtype=h_a.dtype)

        hist = self.config.max_history if max_history is None else max_history
        # Keep Visual from attending to missing audio tokens (kv_valid=aud_v), while allowing
        # the audio stream carrying missing_audio_emb to query Visual (query_valid=seq_v) so
        # missing_audio_emb receives gradients and distinguishes silent vs missing-audio tracks.
        out_v = self.cross_a_to_v(h_v, h_a, query_valid=seq_v, kv_valid=aud_v, max_history=hist)
        out_a = self.cross_v_to_a(h_a, h_v, query_valid=seq_v, kv_valid=seq_v, max_history=hist)

        fused = torch.cat([out_v, out_a], dim=-1)
        temporal = self.temporal_drop(self.temporal_act(self.temporal_conv(self.temporal_norm(fused))))
        fused = (fused + temporal) * seq_v.unsqueeze(-1).to(dtype=fused.dtype)

        logits = self.classifier(fused)
        if return_features:
            return logits, fused
        return logits


def mil_topk_pooling(
    window_logits: torch.Tensor,
    lengths: torch.Tensor,
    q: int = 16,
) -> torch.Tensor:
    """Aggregate window logits (B, T, C) into video logits (B, C) using Top-K mean pooling."""
    batch_size, _, num_classes = window_logits.shape
    lengths_list = lengths.tolist()
    pooled: list[torch.Tensor] = []
    for i, raw_len in enumerate(lengths_list):
        t_i = max(1, int(raw_len))
        k_i = min(t_i, t_i // q + 1)
        valid_logits = window_logits[i, :t_i, :]  # (t_i, C)
        topk_vals = torch.topk(valid_logits, k=k_i, dim=0).values
        pooled.append(topk_vals.float().mean(dim=0))
    return torch.stack(pooled, dim=0).view(batch_size, num_classes)


def masked_bce_two_level(
    video_logits: torch.Tensor,
    targets: torch.Tensor,
    valid_mask: torch.Tensor,
    label_weights: torch.Tensor | None = None,
    pos_weights: torch.Tensor | None = None,
    label_smoothing: float = 0.0,
    sample_weights: torch.Tensor | None = None,
) -> tuple[torch.Tensor, dict[str, float]]:
    """Two-level label-normalized Masked BCE loss with optional label smoothing (y*(1-eps)+0.5*eps) and sample weights."""
    if not (0.0 <= label_smoothing < 1.0):
        raise ValueError(f"label_smoothing must be in [0.0, 1.0), got {label_smoothing}")
    mask = valid_mask.to(dtype=torch.bool)
    safe_targets = torch.where(mask, targets.to(dtype=video_logits.dtype), 0.0)
    if label_smoothing > 0.0:
        safe_targets = safe_targets * (1.0 - label_smoothing) + 0.5 * label_smoothing
    per_elem = F.binary_cross_entropy_with_logits(
        video_logits,
        safe_targets,
        reduction="none",
        pos_weight=pos_weights.to(dtype=video_logits.dtype, device=video_logits.device)
        if pos_weights is not None
        else None,
    )

    num_classes = video_logits.shape[1]
    if label_weights is None:
        w = torch.ones(num_classes, dtype=video_logits.dtype, device=video_logits.device)
    else:
        w = label_weights.to(dtype=video_logits.dtype, device=video_logits.device)

    sw = (
        sample_weights.to(dtype=per_elem.dtype, device=per_elem.device)
        if sample_weights is not None
        else None
    )

    total_weighted = video_logits.sum() * 0.0
    active_weight_sum = 0.0
    per_label_dict: dict[str, float] = {}

    for c_idx in range(num_classes):
        col_mask = mask[:, c_idx]
        count = int(col_mask.sum().item())
        name = LABEL_NAMES[c_idx] if c_idx < len(LABEL_NAMES) else f"label_{c_idx}"
        if count == 0:
            per_label_dict[name] = 0.0
            continue
        elem_w = col_mask.to(dtype=per_elem.dtype)
        if sw is not None:
            elem_w = elem_w * sw[:, c_idx]
        denom = elem_w.sum().clamp_min(1e-6)
        loss_c = (per_elem[:, c_idx] * elem_w).sum() / denom
        w_c = float(w[c_idx].item())
        total_weighted = total_weighted + w[c_idx] * loss_c
        active_weight_sum += w_c
        per_label_dict[name] = float(loss_c.detach().item())

    if active_weight_sum > 0.0:
        total_loss = total_weighted / active_weight_sum
    else:
        total_loss = video_logits.sum() * 0.0
    return total_loss, per_label_dict


def temporal_smoothness_loss(window_logits: torch.Tensor, lengths: torch.Tensor) -> torch.Tensor:
    """Mean squared probability difference between consecutive valid windows (FP32-safe)."""
    seq_len = window_logits.shape[1]
    if seq_len <= 1:
        return window_logits.sum().float() * 0.0
    probs = torch.sigmoid(window_logits.float())
    pos = torch.arange(seq_len, device=window_logits.device).unsqueeze(0)
    pair_valid = (pos[:, 1:] < lengths.unsqueeze(1)).unsqueeze(-1)  # (B, T-1, 1)
    valid_elems = int(pair_valid.sum().item()) * probs.shape[2]
    if valid_elems == 0:
        return window_logits.sum().float() * 0.0
    diff = (probs[:, 1:, :] - probs[:, :-1, :]) * pair_valid.to(dtype=probs.dtype)
    return (diff * diff).sum() / float(valid_elems)


def sparsity_loss(window_logits: torch.Tensor, lengths: torch.Tensor) -> torch.Tensor:
    """Mean probability across valid windows to encourage sparse detections (FP32-safe)."""
    seq_len = window_logits.shape[1]
    if seq_len == 0:
        return window_logits.sum().float() * 0.0
    probs = torch.sigmoid(window_logits.float())
    pos = torch.arange(seq_len, device=window_logits.device).unsqueeze(0)
    valid_mask = (pos < lengths.unsqueeze(1)).unsqueeze(-1)  # (B, T, 1)
    valid_elems = int(valid_mask.sum().item()) * probs.shape[2]
    if valid_elems == 0:
        return window_logits.sum().float() * 0.0
    return (probs * valid_mask.to(dtype=probs.dtype)).sum() / float(valid_elems)
