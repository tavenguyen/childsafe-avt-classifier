"""Unit & integration tests for the 0-VRAM SigLIP zero-shot NSFW probe."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from childsafe_api.adapters.av_engine import (  # noqa: E402
    _SIGLIP_NSFW_PROMPTS,
    _SIGLIP_SAFE_PROMPTS,
    BACKBONE_DIM,
    CalibrationParams,
    CausalFusionAVEngine,
    compute_siglip_zero_shot_nsfw_probs,
)
from childsafe_api.domain.models import ActionType, LabelName  # noqa: E402


def _basis(dim: int, idx: int) -> torch.Tensor:
    vec = torch.zeros(dim, dtype=torch.float32)
    vec[idx] = 1.0
    return vec


class _FakeSiglipProc:
    def __call__(self, images: list[np.ndarray], return_tensors: str = "pt") -> dict[str, Any]:
        batch = torch.stack(
            [torch.from_numpy(img.astype(np.float32)).mean() for img in images],
            dim=0,
        )
        return {"pixel_values": batch}


class _FakeSiglipModel:
    def __init__(self, embeddings: torch.Tensor) -> None:
        self._embeddings = embeddings
        self.image_feature_calls = 0

    def get_image_features(self, pixel_values: torch.Tensor) -> torch.Tensor:
        self.image_feature_calls += 1
        return self._embeddings[: int(pixel_values.shape[0])]


class _FakeFusionModel:
    """Returns a fixed NSFW logit at index 2 (violence=0, disturbing=1, nsfw=2)."""

    def __init__(self, nsfw_logit: float) -> None:
        self._nsfw_logit = nsfw_logit

    def __call__(
        self,
        v_dyn: torch.Tensor,
        v_stat: torch.Tensor,
        audio: torch.Tensor,
        seq_mask: torch.Tensor,
        audio_valid: torch.Tensor,
        **_: Any,
    ) -> torch.Tensor:
        bsz, seq_len, _ = v_stat.shape
        logits = torch.zeros((bsz, seq_len, 3), dtype=torch.float32)
        logits[:, :, 2] = self._nsfw_logit
        return logits


def _make_engine(
    embeddings: torch.Tensor,
    nsfw_logit: float,
    pos_feats: torch.Tensor | None,
    neg_feats: torch.Tensor | None,
) -> tuple[CausalFusionAVEngine, _FakeSiglipModel]:
    engine = CausalFusionAVEngine(
        weights_path=Path("unused.safetensors"),
        model_config_path=Path("unused.json"),
        calibration_path=Path("unused_cal.json"),
        device="cpu",
    )
    fake_siglip = _FakeSiglipModel(embeddings)
    engine._device = torch.device("cpu")
    engine._dtype = torch.float32
    engine._calibration = CalibrationParams(
        temperatures={
            LabelName.VIOLENCE.value: 1.0,
            LabelName.DISTURBING.value: 1.0,
            LabelName.NSFW.value: 1.0,
        }
    )
    engine._stat_proc = _FakeSiglipProc()
    engine._stat_model = fake_siglip
    engine._fusion_model = _FakeFusionModel(nsfw_logit)
    engine._siglip_nsfw_text_feats = pos_feats
    engine._siglip_safe_text_feats = neg_feats
    return engine, fake_siglip


def test_prompt_sets_cover_real_and_anime_domains() -> None:
    assert len(_SIGLIP_NSFW_PROMPTS) >= 4
    assert len(_SIGLIP_SAFE_PROMPTS) >= 4
    joined_nsfw = " ".join(_SIGLIP_NSFW_PROMPTS).lower()
    joined_safe = " ".join(_SIGLIP_SAFE_PROMPTS).lower()
    assert "anime" in joined_nsfw and "hentai" in joined_nsfw
    assert "anime" in joined_safe and ("ui" in joined_safe or "interface" in joined_safe)


def test_zero_shot_probs_high_for_anime_and_real_nsfw_prototypes() -> None:
    pos_feats = torch.stack([_basis(16, 0), _basis(16, 1)], dim=0)  # real_nsfw, anime_2d_nsfw
    neg_feats = torch.stack(
        [_basis(16, 2), _basis(16, 3), _basis(16, 4)], dim=0
    )  # safe_anime, safe_general, safe_ui

    images = torch.stack([_basis(16, 0), _basis(16, 1)], dim=0)
    probs = compute_siglip_zero_shot_nsfw_probs(images, pos_feats, neg_feats)

    assert probs.shape == (2,)
    assert float(probs[0]) >= 0.85  # real_nsfw
    assert float(probs[1]) >= 0.85  # anime_2d_nsfw


def test_zero_shot_probs_low_for_safe_prototypes() -> None:
    pos_feats = torch.stack([_basis(16, 0), _basis(16, 1)], dim=0)
    neg_feats = torch.stack([_basis(16, 2), _basis(16, 3), _basis(16, 4)], dim=0)

    safe_images = torch.stack([_basis(16, 2), _basis(16, 3), _basis(16, 4)], dim=0)
    probs = compute_siglip_zero_shot_nsfw_probs(safe_images, pos_feats, neg_feats)

    assert probs.shape == (3,)
    for p in probs.tolist():
        assert p <= 0.15


def test_zero_shot_probs_handles_zero_unnormalized_and_fp16_safely() -> None:
    pos_feats = (_basis(16, 0) * 5.0).unsqueeze(0).to(dtype=torch.float16)
    neg_feats = (_basis(16, 2) * 3.0).unsqueeze(0).to(dtype=torch.float16)

    images = torch.stack(
        [
            torch.zeros(16, dtype=torch.float16),
            (_basis(16, 0) * 100.0).to(dtype=torch.float16),
            (_basis(16, 2) * 0.01).to(dtype=torch.float16),
        ],
        dim=0,
    )
    probs = compute_siglip_zero_shot_nsfw_probs(images, pos_feats, neg_feats)

    assert probs.dtype == torch.float32
    assert torch.isfinite(probs).all()
    assert 0.0 <= float(probs[0]) < 0.40  # zero vector stays safely below block threshold
    assert float(probs[1]) >= 0.85
    assert float(probs[2]) <= 0.15


def test_infer_static_tiles_max_combines_fusion_and_zero_shot_probe() -> None:
    pos_feats = torch.stack([_basis(BACKBONE_DIM, 0), _basis(BACKBONE_DIM, 1)], dim=0)
    neg_feats = torch.stack([_basis(BACKBONE_DIM, 2), _basis(BACKBONE_DIM, 3)], dim=0)
    dummy_tile = np.zeros((224, 224, 3), dtype=np.uint8)

    # Case 1: real NSFW hit from causal_fusion_v3 (logit=3.0 -> ~0.953), safe zero-shot vector
    # must NOT be lowered by the probe.
    engine_real, siglip_real = _make_engine(
        _basis(BACKBONE_DIM, 2).unsqueeze(0),
        nsfw_logit=3.0,
        pos_feats=pos_feats,
        neg_feats=neg_feats,
    )
    out_real = engine_real.infer_static_tiles([dummy_tile], mode="static_tiles")
    assert out_real.action == ActionType.HARD_BLOCK
    assert out_real.nsfw_prob >= 0.95
    assert siglip_real.image_feature_calls == 1

    # Case 2: 2D anime NSFW caught by SigLIP probe while causal_fusion_v3 scores low (logit=-1.4 -> ~0.20)
    # must NOT be suppressed by low fusion score.
    engine_anime, siglip_anime = _make_engine(
        _basis(BACKBONE_DIM, 1).unsqueeze(0),
        nsfw_logit=-1.4,
        pos_feats=pos_feats,
        neg_feats=neg_feats,
    )
    out_anime = engine_anime.infer_static_tiles([dummy_tile], mode="static_tiles")
    assert out_anime.action == ActionType.HARD_BLOCK
    assert out_anime.nsfw_prob >= 0.95
    assert out_anime.max_tile_nsfw == out_anime.nsfw_prob
    assert siglip_anime.image_feature_calls == 1

    # Case 3: safe anime scene with low fusion score remains ALLOW.
    engine_safe, siglip_safe = _make_engine(
        _basis(BACKBONE_DIM, 2).unsqueeze(0),
        nsfw_logit=-2.5,
        pos_feats=pos_feats,
        neg_feats=neg_feats,
    )
    out_safe = engine_safe.infer_static_tiles([dummy_tile], mode="static_tiles")
    assert out_safe.action == ActionType.ALLOW
    assert out_safe.nsfw_prob <= 0.15
    assert siglip_safe.image_feature_calls == 1


def test_infer_static_tiles_video_burst_and_disabled_probe() -> None:
    pos_feats = torch.stack([_basis(BACKBONE_DIM, 0)], dim=0)
    neg_feats = torch.stack([_basis(BACKBONE_DIM, 2)], dim=0)
    tiles = [np.zeros((224, 224, 3), dtype=np.uint8) for _ in range(2)]
    # Both tiles aligned with anime/real NSFW prototype
    embs = torch.stack([_basis(BACKBONE_DIM, 0), _basis(BACKBONE_DIM, 0)], dim=0)

    engine_burst, fake_siglip = _make_engine(
        embs, nsfw_logit=-2.0, pos_feats=pos_feats, neg_feats=neg_feats
    )
    out_burst = engine_burst.infer_static_tiles(tiles, mode="video_burst")
    assert out_burst.action == ActionType.HARD_BLOCK
    assert out_burst.nsfw_prob >= 0.95
    assert len(out_burst.tile_nsfw_probs) == 2
    assert fake_siglip.image_feature_calls == 1

    # When probe features are None, falls back strictly to fusion score.
    engine_no_probe, _ = _make_engine(
        embs, nsfw_logit=-2.0, pos_feats=None, neg_feats=None
    )
    out_no_probe = engine_no_probe.infer_static_tiles(tiles, mode="video_burst")
    assert out_no_probe.action == ActionType.ALLOW
    assert out_no_probe.nsfw_prob < 0.20
