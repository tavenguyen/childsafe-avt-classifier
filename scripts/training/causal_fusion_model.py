"""Online Causal Multimodal Fusion model, Top-K MIL pooling, and 2-level Masked BCE losses."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import torch
import torch.nn as nn
import torch.nn.functional as F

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
    max_history: int | None = 8
    num_classes: int = NUM_CLASSES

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
    def _build_pe(max_len: int, d_model: int, device: torch.device) -> torch.Tensor:
        position = torch.arange(max_len, dtype=torch.float32, device=device).unsqueeze(1)
        div_term = torch.exp(
            torch.arange(0, d_model, 2, dtype=torch.float32, device=device)
            * (-math.log(10000.0) / d_model)
        )
        pe = torch.zeros(1, max_len, d_model, dtype=torch.float32, device=device)
        pe[0, :, 0::2] = torch.sin(position * div_term)
        pe[0, :, 1::2] = torch.cos(position * div_term[: d_model // 2])
        return pe

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """x: (B, T, d_model)."""
        seq_len = x.shape[1]
        if seq_len > self.pe.shape[1]:
            new_len = max(seq_len, self.pe.shape[1] * 2)
            self.pe = self._build_pe(new_len, self.d_model, device=x.device)
        return x + self.pe[:, :seq_len, :].to(dtype=x.dtype, device=x.device)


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
    """Pre-LN Causal Cross-Modal Attention guarded against all-masked NaN rows."""

    def __init__(self, d_model: int, num_heads: int, dropout: float = 0.2) -> None:
        super().__init__()
        self.num_heads = num_heads
        self.norm_q = nn.LayerNorm(d_model)
        self.norm_kv = nn.LayerNorm(d_model)
        self.attn = nn.MultiheadAttention(
            embed_dim=d_model,
            num_heads=num_heads,
            dropout=dropout,
            batch_first=True,
        )
        self.drop = nn.Dropout(dropout)
        self.norm_ffn = nn.LayerNorm(d_model)
        self.ffn = nn.Sequential(
            nn.Linear(d_model, d_model * 2),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(d_model * 2, d_model),
            nn.Dropout(dropout),
        )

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

        band_allowed = build_causal_band_mask(seq_len, max_history=max_history, device=query.device)
        kv_v = kv_valid.to(dtype=torch.bool)
        q_v = query_valid.to(dtype=torch.bool)

        # allowed: (B, T_q, T_kv), True = attendable
        allowed = band_allowed.unsqueeze(0) & kv_v.unsqueeze(1)
        row_has_kv = allowed.any(dim=-1)  # (B, T_q)

        safe_allowed = allowed.clone()
        if (~row_has_kv).any():
            # Unmask diagonal temporarily so softmax never divides 0/0 -> NaN, then zero-out output.
            diag_mask = torch.eye(seq_len, dtype=torch.bool, device=query.device).unsqueeze(0)
            safe_allowed = torch.where(row_has_kv.unsqueeze(-1), safe_allowed, diag_mask)

        # nn.MultiheadAttention interprets True in boolean attn_mask as IGNORED.
        mha_ignore_mask = (~safe_allowed).repeat_interleave(self.num_heads, dim=0)
        attn_out, _ = self.attn(
            q_norm,
            kv_norm,
            kv_norm,
            attn_mask=mha_ignore_mask,
            need_weights=False,
        )
        attn_out = attn_out * (row_has_kv & q_v).unsqueeze(-1).to(dtype=attn_out.dtype)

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

    def forward(
        self,
        v_dyn: torch.Tensor,
        v_stat: torch.Tensor,
        audio: torch.Tensor,
        seq_mask: torch.Tensor,
        audio_valid: torch.Tensor,
        max_history: int | None = None,
        return_features: bool = False,
    ) -> torch.Tensor | tuple[torch.Tensor, torch.Tensor]:
        """Forward pass returning raw window logits (B, T, 3) and optionally fused features."""
        seq_v = seq_mask.to(dtype=torch.bool)
        aud_v = audio_valid.to(dtype=torch.bool) & seq_v

        v_cat = torch.cat([self.norm_vdyn(v_dyn), self.norm_vstat(v_stat)], dim=-1)
        v_cat = v_cat * seq_v.unsqueeze(-1).to(dtype=v_cat.dtype)

        a_norm = self.norm_audio(audio)
        aud_f = aud_v.unsqueeze(-1).to(dtype=a_norm.dtype)
        missing_tok = self.missing_audio_emb.to(dtype=a_norm.dtype)
        a_clean = a_norm * aud_f + missing_tok * (1.0 - aud_f)
        a_clean = a_clean * seq_v.unsqueeze(-1).to(dtype=a_clean.dtype)

        h_v = self.proj_drop(self.proj_act(self.visual_proj(v_cat)))
        h_a = self.proj_drop(self.proj_act(self.audio_proj(a_clean)))
        h_v = self.pos_enc(h_v) * seq_v.unsqueeze(-1).to(dtype=h_v.dtype)
        h_a = self.pos_enc(h_a) * seq_v.unsqueeze(-1).to(dtype=h_a.dtype)

        hist = self.config.max_history if max_history is None else max_history
        # Keep missing audio tokens attendable via missing_audio_emb or restrict strictly to valid audio;
        # restricting kv_valid to aud_v tests SafeCausalCrossModalAttention under 100% silent videos.
        out_v = self.cross_a_to_v(h_v, h_a, query_valid=seq_v, kv_valid=aud_v, max_history=hist)
        out_a = self.cross_v_to_a(h_a, h_v, query_valid=aud_v, kv_valid=seq_v, max_history=hist)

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
    pooled: list[torch.Tensor] = []
    for i in range(batch_size):
        t_i = max(1, int(lengths[i].item()))
        k_i = min(t_i, t_i // q + 1)
        valid_logits = window_logits[i, :t_i, :]  # (t_i, C)
        topk_vals = torch.topk(valid_logits, k=k_i, dim=0).values
        pooled.append(topk_vals.mean(dim=0))
    return torch.stack(pooled, dim=0).view(batch_size, num_classes)


def masked_bce_two_level(
    video_logits: torch.Tensor,
    targets: torch.Tensor,
    valid_mask: torch.Tensor,
    label_weights: torch.Tensor | None = None,
    pos_weights: torch.Tensor | None = None,
) -> tuple[torch.Tensor, dict[str, float]]:
    """Two-level label-normalized Masked BCE loss per DD-11 of docs/00-idea.md."""
    mask = valid_mask.to(dtype=torch.bool)
    safe_targets = torch.where(mask, targets.to(dtype=video_logits.dtype), 0.0)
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
        loss_c = (per_elem[:, c_idx] * col_mask.to(dtype=per_elem.dtype)).sum() / float(count)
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
    """Mean squared probability difference between consecutive valid windows."""
    probs = torch.sigmoid(window_logits)
    total = window_logits.sum() * 0.0
    valid_pairs = 0
    for i in range(window_logits.shape[0]):
        t_i = int(lengths[i].item())
        if t_i > 1:
            diff = probs[i, 1:t_i, :] - probs[i, : t_i - 1, :]
            total = total + (diff * diff).sum()
            valid_pairs += (t_i - 1) * probs.shape[2]
    if valid_pairs == 0:
        return window_logits.sum() * 0.0
    return total / float(valid_pairs)


def sparsity_loss(window_logits: torch.Tensor, lengths: torch.Tensor) -> torch.Tensor:
    """Mean probability across valid windows to encourage sparse detections."""
    probs = torch.sigmoid(window_logits)
    total = window_logits.sum() * 0.0
    valid_elems = 0
    for i in range(window_logits.shape[0]):
        t_i = int(lengths[i].item())
        if t_i > 0:
            total = total + probs[i, :t_i, :].sum()
            valid_elems += t_i * probs.shape[2]
    if valid_elems == 0:
        return window_logits.sum() * 0.0
    return total / float(valid_elems)
