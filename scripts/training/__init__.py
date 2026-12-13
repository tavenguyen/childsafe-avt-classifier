"""Shared constants and schema helpers for ChildSafe AVT training pipeline."""

from __future__ import annotations

DEFAULT_WINDOW_SEC: float = 4.0
DEFAULT_N_CLIP: int = 4
NUM_VIDEOMAE_FRAMES: int = 16
AUDIO_SAMPLE_RATE: int = 16_000
FEATURE_DIM: int = 768
NUM_CLASSES: int = 3

LABEL_NAMES: tuple[str, ...] = ("violence", "disturbing", "nsfw")

N_CLIP_FRAME_INDICES: dict[int, tuple[int, ...]] = {
    1: (8,),
    2: (4, 12),
    4: (2, 6, 10, 14),
    8: (0, 2, 4, 6, 8, 10, 12, 14),
}

DEFAULT_BACKBONES: dict[str, str] = {
    "videomae": "MCG-NJU/videomae-base",
    "static_vision": "google/siglip-base-patch16-224",
    "audio": "MIT/ast-finetuned-audioset-10-10-0.4593",
}
