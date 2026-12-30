"""Real Causal Audio-Visual inference engine (ADR-004, ADR-005).

Lazy-imports `torch`, `transformers`, and `safetensors.torch` so this module
imports cleanly in API-only and unit-test environments without the `ml` extra.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from childsafe_api.core.errors import AppError
from childsafe_api.domain.models import (
    ActionType,
    AVInferenceOutput,
    DomainType,
    FeatureEntry,
    LabelName,
    SourceMode,
)

logger = logging.getLogger(__name__)

# Pinned Hugging Face model identifiers and commit SHA constants.
# Update these SHA constants together whenever upgrading backbone checkpoints.
DEFAULT_VIDEOMAE_MODEL_ID = "MCG-NJU/videomae-base"
DEFAULT_VIDEOMAE_REVISION = "dc740ceda42fce44faed2ea03c6d447db72f6af9"

DEFAULT_SIGLIP_MODEL_ID = "google/siglip-base-patch16-224"
DEFAULT_SIGLIP_REVISION = "7fd15f0689c79d79e38b1c2e2e2370a7bf2761ed"

DEFAULT_AST_MODEL_ID = "MIT/ast-finetuned-audioset-10-10-0.4593"
DEFAULT_AST_REVISION = "f826b80d28226b62986cc218e5cec390b1096902"

NUM_VIDEOMAE_FRAMES = 16
FRAME_HEIGHT = 224
FRAME_WIDTH = 224
FRAME_CHANNELS = 3
AUDIO_SAMPLE_RATE = 16_000
BACKBONE_DIM = 768
EXPECTED_RGB_BYTES = NUM_VIDEOMAE_FRAMES * FRAME_HEIGHT * FRAME_WIDTH * FRAME_CHANNELS
EXPECTED_FEATURE_BYTES = BACKBONE_DIM * 3 * 2  # 3 * 768 float16 = 4608 bytes
MAX_WINDOW_IDX = 43_200  # 24h video at 2s/window
SIGLIP_N_CLIP_4_INDICES: tuple[int, ...] = (2, 6, 10, 14)
DEFAULT_MAX_HISTORY = 8
DEFAULT_VISUAL_NSFW_TAU_HIGH = 0.88
DEFAULT_SIGLIP_ZS_TEMPERATURE = 0.04
DEFAULT_SIGLIP_ZS_BIAS = 0.035

# Curated multi-domain text prompts for the 0-VRAM SigLIP zero-shot NSFW probe.
# Complements `causal_fusion_v3` (trained on live-action positives) for 2D anime/ecchi.
_SIGLIP_NSFW_PROMPTS: tuple[str, ...] = (
    # Real / live-action explicit NSFW
    "explicit pornography photograph with nudity",
    "naked adult body explicit sexual content",
    "nsfw erotic photograph showing bare genitals",
    "sexually explicit live action scene",
    # 2D anime / hentai / ecchi explicit NSFW
    "explicit hentai anime illustration with nudity",
    "naked anime character explicit sexual scene",
    "ecchi anime screenshot showing bare breasts or genitals",
    "nsfw 2d cartoon drawing sexual intercourse",
    "suggestive lewd anime fanart in underwear",
    "animated hentai video frame explicit adult content",
)

_SIGLIP_SAFE_PROMPTS: tuple[str, ...] = (
    # General safe scenes
    "safe everyday photograph of people fully clothed",
    "nature landscape architecture city street photo",
    "food cooking sports gaming family friendly scene",
    # Safe 2D anime / cartoon scenes
    "wholesome anime scene character in school uniform",
    "action anime battle scene fully clothed characters",
    "cute cartoon illustration safe for children",
    "anime portrait smiling fully dressed fantasy armor",
    # Safe fashion / medical / UI text
    "modest fashion catalog model wearing normal clothes",
    "educational medical diagram textbook illustration",
    "clean website user interface text document screenshot",
)

DEFAULT_LABEL_ORDER: tuple[str, ...] = (
    LabelName.VIOLENCE.value,
    LabelName.DISTURBING.value,
    LabelName.NSFW.value,
)
_NSFW_LABEL_IDX = DEFAULT_LABEL_ORDER.index(LabelName.NSFW.value)


@dataclass(frozen=True)
class VisualScanOutput:
    """Output of Layer 4 static visual-tile NSFW scan (static_4f_siglip_T3)."""

    action: ActionType
    mode: str
    nsfw_prob: float
    max_tile_nsfw: float
    tile_nsfw_probs: tuple[float, ...]
    latency_ms: float


@dataclass(frozen=True)
class CalibrationParams:
    """Loaded temperature scaling parameters from calibration.json."""

    temperatures: dict[str, float]

    @classmethod
    def from_json(cls, path: Path) -> CalibrationParams:
        payload = json.loads(path.read_text(encoding="utf-8"))
        temps = payload.get("temperature", {})
        return cls(
            temperatures={
                label: max(1e-4, float(temps.get(label, 1.0))) for label in DEFAULT_LABEL_ORDER
            }
        )


def _right_pad_tensor(tensor: Any, target_len: int, value: float | bool = 0) -> Any:
    """Right-pad a (B, T, ...) tensor along dim=1 up to `target_len`."""
    import torch.nn.functional as F

    seq_len = int(tensor.shape[1])
    if seq_len >= target_len:
        return tensor
    pad_len = target_len - seq_len
    # F.pad expects pairs from the last dimension backwards.
    pad_spec = [0] * ((tensor.ndim - 2) * 2) + [0, pad_len]
    return F.pad(tensor, tuple(pad_spec), value=value)


def forward_causal_with_start_pos(
    model: Any,
    v_dyn: Any,
    v_stat: Any,
    audio: Any,
    seq_mask: Any,
    audio_valid: Any,
    start_pos: int = 0,
    max_history: int = DEFAULT_MAX_HISTORY,
    *,
    min_context_len: int = DEFAULT_MAX_HISTORY,
    conv_warmup_len: int = 0,
    return_features: bool = False,
    v_dyn_valid: Any | None = None,
    v_stat_valid: Any | None = None,
) -> Any:
    """Run causal fusion forward with absolute `start_pos` PE offset and right-padding (ADR-004).

    Offsets `SinusoidalPositionalEncoding` by `start_pos` (fixing the Phase 0 Spike 2
    drift where max logit error dropped from 4.49 to 0.50) and right-pads sequences
    shorter than `min_context_len` with `seq_mask = False` for exact parity.

    Optional `v_dyn_valid` and `v_stat_valid` bool masks (B, T) are right-padded with
    `False` when provided so missing visual streams (e.g., Layer 4 SigLIP-only scans)
    stay explicitly masked.

    If `conv_warmup_len > 0` and the caller passed extra leading history beyond
    `max_history`, those extra tokens warm up the causal convolutions and remain
    naturally masked out of the local attention band by `max_history`.
    """
    import torch

    if max_history < 1:
        raise ValueError(f"max_history must be >= 1, got {max_history}")
    if conv_warmup_len < 0:
        raise ValueError(f"conv_warmup_len must be >= 0, got {conv_warmup_len}")
    if start_pos < 0 or start_pos > MAX_WINDOW_IDX:
        raise ValueError(f"start_pos must be in [0, {MAX_WINDOW_IDX}], got {start_pos}")

    orig_len = int(v_dyn.shape[1])
    if orig_len == 0:
        raise ValueError("Input sequence length must be >= 1")

    pad_target = max(orig_len, min_context_len)
    if start_pos + pad_target > MAX_WINDOW_IDX:
        raise ValueError(
            f"start_pos + seq_len ({start_pos + pad_target}) exceeds MAX_WINDOW_IDX ({MAX_WINDOW_IDX})"
        )
    if orig_len < pad_target:
        v_dyn_p = _right_pad_tensor(v_dyn, pad_target, value=0.0)
        v_stat_p = _right_pad_tensor(v_stat, pad_target, value=0.0)
        audio_p = _right_pad_tensor(audio, pad_target, value=0.0)
        seq_mask_p = _right_pad_tensor(seq_mask.to(dtype=torch.bool), pad_target, value=False)
        audio_valid_p = _right_pad_tensor(audio_valid.to(dtype=torch.bool), pad_target, value=False)
        v_dyn_valid_p = (
            _right_pad_tensor(v_dyn_valid.to(dtype=torch.bool), pad_target, value=False)
            if v_dyn_valid is not None
            else None
        )
        v_stat_valid_p = (
            _right_pad_tensor(v_stat_valid.to(dtype=torch.bool), pad_target, value=False)
            if v_stat_valid is not None
            else None
        )
    else:
        v_dyn_p = v_dyn
        v_stat_p = v_stat
        audio_p = audio
        seq_mask_p = seq_mask.to(dtype=torch.bool)
        audio_valid_p = audio_valid.to(dtype=torch.bool)
        v_dyn_valid_p = v_dyn_valid.to(dtype=torch.bool) if v_dyn_valid is not None else None
        v_stat_valid_p = v_stat_valid.to(dtype=torch.bool) if v_stat_valid is not None else None

    if return_features:
        logits, fused = model(
            v_dyn_p,
            v_stat_p,
            audio_p,
            seq_mask_p,
            audio_valid_p,
            max_history=max_history,
            return_features=True,
            v_dyn_valid=v_dyn_valid_p,
            v_stat_valid=v_stat_valid_p,
            start_pos=start_pos,
        )
        if orig_len < pad_target:
            return logits[:, :orig_len, :], fused[:, :orig_len, :]
        return logits, fused

    logits = model(
        v_dyn_p,
        v_stat_p,
        audio_p,
        seq_mask_p,
        audio_valid_p,
        max_history=max_history,
        return_features=False,
        v_dyn_valid=v_dyn_valid_p,
        v_stat_valid=v_stat_valid_p,
        start_pos=start_pos,
    )
    if orig_len < pad_target:
        logits = logits[:, :orig_len, :]
    return logits


def _sigmoid(x: float) -> float:
    clamped = max(-60.0, min(60.0, x))
    return 1.0 / (1.0 + math.exp(-clamped))


def _l2_normalize_np(vec: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vec))
    if norm <= 1e-12:
        return np.zeros_like(vec, dtype=np.float32)
    return (vec / norm).astype(np.float32)


def _safe_l2_normalize_torch(tensor: Any) -> Any:
    """L2-normalize along the last dim in float32 without NaN/Inf on zero vectors."""
    import torch

    f32 = tensor.to(dtype=torch.float32)
    norms = f32.norm(dim=-1, keepdim=True)
    return torch.where(norms > 1e-12, f32 / norms.clamp_min(1e-12), torch.zeros_like(f32))


def compute_siglip_zero_shot_nsfw_probs(
    image_embeds: Any,
    pos_feats: Any,
    neg_feats: Any,
    *,
    temperature: float = DEFAULT_SIGLIP_ZS_TEMPERATURE,
    bias: float = DEFAULT_SIGLIP_ZS_BIAS,
) -> Any:
    """Compute per-image zero-shot NSFW probabilities from SigLIP embeddings.

    Performs all cosine-similarity math in float32 to avoid FP16 underflow/NaN.
    Uses ``margin = max(sim_pos) - max(sim_neg)`` mapped smoothly via
    ``sigmoid((margin - bias) / temperature)`` so benign anime/UI stays well
    below 0.40 while explicit 2D anime/real NSFW clears 0.75-0.98.
    """
    import torch

    img_norm = _safe_l2_normalize_torch(image_embeds)
    pos_norm = _safe_l2_normalize_torch(pos_feats.to(device=img_norm.device))
    neg_norm = _safe_l2_normalize_torch(neg_feats.to(device=img_norm.device))

    pos_sim = (img_norm @ pos_norm.T).max(dim=-1).values
    neg_sim = (img_norm @ neg_norm.T).max(dim=-1).values
    margin = pos_sim - neg_sim

    temp = max(1e-4, float(temperature))
    scaled = ((margin - float(bias)) / temp).clamp(-60.0, 60.0)
    return torch.sigmoid(scaled)


def _unpack_feature_entry_np(entry: FeatureEntry) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Unpack 4608B FP16 FeatureEntry vector into (v_dyn, v_stat, audio) float32 slices."""
    if len(entry.vector_fp16) != EXPECTED_FEATURE_BYTES:
        raise ValueError(
            f"FeatureEntry.vector_fp16 must be {EXPECTED_FEATURE_BYTES} bytes, "
            f"got {len(entry.vector_fp16)}"
        )
    arr = np.frombuffer(entry.vector_fp16, dtype=np.float16).astype(np.float32)
    v_dyn = arr[:BACKBONE_DIM]
    v_stat = arr[BACKBONE_DIM : BACKBONE_DIM * 2]
    audio = arr[BACKBONE_DIM * 2 : BACKBONE_DIM * 3]
    return v_dyn, v_stat, audio


def _pack_feature_entry(
    v_dyn: np.ndarray,
    v_stat: np.ndarray,
    audio: np.ndarray,
    audio_valid: bool,
    window_idx: int,
) -> FeatureEntry:
    """Pack (v_dyn, v_stat, audio) into exact 4608B FP16 vector + audio_valid byte."""
    concat = np.concatenate([v_dyn, v_stat, audio], axis=0).astype(np.float16)
    return FeatureEntry(
        vector_fp16=concat.tobytes(),
        audio_valid=audio_valid,
        window_idx=window_idx,
    )


class CausalFusionAVEngine:
    """Production AVInferenceEngine combining VideoMAE, SigLIP, AST, and Causal Fusion."""

    def __init__(
        self,
        weights_path: Path,
        model_config_path: Path,
        calibration_path: Path,
        *,
        device: str = "cuda",
        max_history: int = DEFAULT_MAX_HISTORY,
        conv_warmup_len: int = 0,
        videomae_model_id: str = DEFAULT_VIDEOMAE_MODEL_ID,
        videomae_revision: str = DEFAULT_VIDEOMAE_REVISION,
        siglip_model_id: str = DEFAULT_SIGLIP_MODEL_ID,
        siglip_revision: str = DEFAULT_SIGLIP_REVISION,
        ast_model_id: str = DEFAULT_AST_MODEL_ID,
        ast_revision: str = DEFAULT_AST_REVISION,
        model_version: str = "causal_fusion_v3",
        max_pending: int = 12,
        gpu_lock: Any | None = None,
        local_files_only: bool = False,
        siglip_prototypes_path: Path | None = None,
    ) -> None:
        self._weights_path = Path(weights_path)
        self._model_config_path = Path(model_config_path)
        self._calibration_path = Path(calibration_path)
        self._requested_device = device
        self._max_history = max_history
        self._conv_warmup_len = conv_warmup_len

        self._videomae_model_id = videomae_model_id
        self._videomae_revision = videomae_revision
        self._siglip_model_id = siglip_model_id
        self._siglip_revision = siglip_revision
        self._ast_model_id = ast_model_id
        self._ast_revision = ast_revision
        self._model_version = model_version
        self._local_files_only = local_files_only
        self._siglip_prototypes_path = (
            Path(siglip_prototypes_path) if siglip_prototypes_path is not None else None
        )

        self._is_ready = False
        self._device: Any = None
        self._dtype: Any = None
        self._calibration: CalibrationParams | None = None
        self._fusion_model: Any = None
        self._vmae_proc: Any = None
        self._vmae: Any = None
        self._stat_proc: Any = None
        self._stat_model: Any = None
        self._siglip_nsfw_text_feats: Any = None
        self._siglip_safe_text_feats: Any = None
        self._ast_proc: Any = None
        self._ast: Any = None
        self._max_pending = max(1, max_pending)
        self._pending_count = 0
        self._gpu_lock = gpu_lock
        self._gpu_sem_state: tuple[asyncio.AbstractEventLoop, asyncio.Semaphore] | None = None

    def _get_gpu_sem(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._gpu_sem_state is None or self._gpu_sem_state[0] is not loop:
            self._gpu_sem_state = (loop, asyncio.Semaphore(1))
        return self._gpu_sem_state[1]

    def set_gpu_lock(self, gpu_lock: Any | None) -> None:
        """Attach or replace the runtime PriorityGPULock (e.g., after CPU snapshot restore)."""
        self._gpu_lock = gpu_lock

    @property
    def is_ready(self) -> bool:
        return self._is_ready

    def _load_siglip_prototypes(self, path: Path) -> bool:
        """Load precomputed L2-normalized SigLIP zero-shot text prototypes from SafeTensors."""
        from safetensors.torch import load_file as safetensors_load_file

        try:
            tensors = safetensors_load_file(str(path), device="cpu")
            nsfw_feats = tensors.get("nsfw_text_feats")
            safe_feats = tensors.get("safe_text_feats")
            if nsfw_feats is None or safe_feats is None:
                logger.warning(
                    "SigLIP prototypes file %s missing required keys; falling back to text encoder",
                    path,
                )
                return False
            self._siglip_nsfw_text_feats = _safe_l2_normalize_torch(nsfw_feats).detach()
            self._siglip_safe_text_feats = _safe_l2_normalize_torch(safe_feats).detach()
            return True
        except Exception:
            logger.warning(
                "Failed to load SigLIP prototypes from %s; falling back to text encoder",
                path,
                exc_info=True,
            )
            self._siglip_nsfw_text_feats = None
            self._siglip_safe_text_feats = None
            return False

    def load_cpu(self, *, target_dtype: Any | None = None) -> None:
        """Load config, calibration, fusion weights, and HF backbones strictly on CPU.

        Makes ZERO ``torch.cuda.*`` calls so it is safe to run inside Modal
        ``@modal.enter(snap=True)`` CPU memory snapshots.

        When ``siglip_prototypes_path`` exists and loads cleanly, the SigLIP text
        tower is deleted to reduce snapshot RAM and H2D copy latency, and
        ``target_dtype`` (e.g., ``torch.float16``) is honored for model weights.
        Otherwise, weights stay in ``torch.float32`` so CPU zero-shot text encoding
        never executes half-precision CPU ops.
        """
        import torch
        from safetensors.torch import load_file as safetensors_load_file
        from scripts.training.causal_fusion_model import (
            CausalMultimodalClassifier,
            ModelConfig,
        )
        from transformers import (
            ASTFeatureExtractor,
            ASTModel,
            AutoImageProcessor,
            AutoModel,
            VideoMAEImageProcessor,
            VideoMAEModel,
        )

        loaded_prototypes = False
        if self._siglip_prototypes_path is not None and self._siglip_prototypes_path.is_file():
            loaded_prototypes = self._load_siglip_prototypes(self._siglip_prototypes_path)

        cpu_dtype = (
            target_dtype
            if (loaded_prototypes and target_dtype is not None)
            else torch.float32
        )
        self._device = torch.device("cpu")
        self._dtype = cpu_dtype

        self._calibration = CalibrationParams.from_json(self._calibration_path)
        cfg_dict = json.loads(self._model_config_path.read_text(encoding="utf-8"))
        model_cfg = ModelConfig(**cfg_dict)
        fusion = CausalMultimodalClassifier(model_cfg)

        state_dict = safetensors_load_file(str(self._weights_path), device="cpu")
        fusion.load_state_dict(state_dict, strict=True)
        self._fusion_model = fusion.to(self._device, dtype=self._dtype).eval()

        self._vmae_proc = VideoMAEImageProcessor.from_pretrained(
            self._videomae_model_id,
            revision=self._videomae_revision,
            trust_remote_code=False,
            local_files_only=self._local_files_only,
        )
        self._vmae = (
            VideoMAEModel.from_pretrained(
                self._videomae_model_id,
                revision=self._videomae_revision,
                trust_remote_code=False,
                use_safetensors=True,
                local_files_only=self._local_files_only,
                torch_dtype=cpu_dtype,
            )
            .to(self._device, dtype=self._dtype)
            .eval()
        )

        self._stat_proc = AutoImageProcessor.from_pretrained(
            self._siglip_model_id,
            revision=self._siglip_revision,
            trust_remote_code=False,
            local_files_only=self._local_files_only,
        )
        self._stat_model = (
            AutoModel.from_pretrained(
                self._siglip_model_id,
                revision=self._siglip_revision,
                trust_remote_code=False,
                use_safetensors=True,
                local_files_only=self._local_files_only,
                torch_dtype=cpu_dtype,
            )
            .to(self._device, dtype=self._dtype)
            .eval()
        )
        if loaded_prototypes:
            if hasattr(self._stat_model, "text_model"):
                delattr(self._stat_model, "text_model")
                logger.info(
                    "SigLIP text tower dropped after loading baked prototypes from %s",
                    self._siglip_prototypes_path,
                )
        else:
            self._init_siglip_zero_shot_probe()

        self._ast_proc = ASTFeatureExtractor.from_pretrained(
            self._ast_model_id,
            revision=self._ast_revision,
            trust_remote_code=False,
            local_files_only=self._local_files_only,
        )
        self._ast = (
            ASTModel.from_pretrained(
                self._ast_model_id,
                revision=self._ast_revision,
                trust_remote_code=False,
                use_safetensors=True,
                local_files_only=self._local_files_only,
                torch_dtype=cpu_dtype,
            )
            .to(self._device, dtype=self._dtype)
            .eval()
        )

    def _move_models_to(self, device: Any, dtype: Any) -> None:
        """Move loaded models and prototype tensors to ``(device, dtype)``."""
        import torch

        if self._fusion_model is not None:
            self._fusion_model = self._fusion_model.to(device, dtype=dtype).eval()
        if self._vmae is not None:
            self._vmae = self._vmae.to(device, dtype=dtype).eval()
        if self._stat_model is not None:
            self._stat_model = self._stat_model.to(device, dtype=dtype).eval()
        if self._ast is not None:
            self._ast = self._ast.to(device, dtype=dtype).eval()
        if self._siglip_nsfw_text_feats is not None:
            self._siglip_nsfw_text_feats = self._siglip_nsfw_text_feats.to(
                device=device, dtype=torch.float32
            )
        if self._siglip_safe_text_feats is not None:
            self._siglip_safe_text_feats = self._siglip_safe_text_feats.to(
                device=device, dtype=torch.float32
            )
        self._device = device
        self._dtype = dtype

    def activate_cuda(self, *, warmup_iterations: int = 1) -> None:
        """Move CPU-loaded models to CUDA FP16 (if available) and run warmup."""
        import torch

        t_start = time.perf_counter()
        use_cuda = self._requested_device.startswith("cuda") and torch.cuda.is_available()
        target_device = torch.device(self._requested_device if use_cuda else "cpu")
        target_dtype = torch.float16 if target_device.type == "cuda" else torch.float32

        self._move_models_to(target_device, target_dtype)
        h2d_ms = (time.perf_counter() - t_start) * 1000.0

        t_warmup = time.perf_counter()
        self.warmup(iterations=warmup_iterations)
        warmup_ms = (time.perf_counter() - t_warmup) * 1000.0
        total_activate_ms = (time.perf_counter() - t_start) * 1000.0

        logger.info(
            "AV engine activated: device=%s dtype=%s h2d_ms=%.1f warmup_ms=%.1f total_activate_ms=%.1f",
            self._device,
            self._dtype,
            h2d_ms,
            warmup_ms,
            total_activate_ms,
        )

    def load(self) -> None:
        """Load pinned HF backbones and SafeTensors fusion weights (never pickle/torch.load)."""
        import torch

        self.load_cpu(target_dtype=None)
        use_cuda = self._requested_device.startswith("cuda") and torch.cuda.is_available()
        target_device = torch.device(self._requested_device if use_cuda else "cpu")
        target_dtype = torch.float16 if target_device.type == "cuda" else torch.float32
        if target_device.type != "cpu" or self._dtype != target_dtype:
            self._move_models_to(target_device, target_dtype)

    def warmup(self, iterations: int = 5) -> None:
        """Run dummy forward passes to warm up CUDA kernels before marking ready."""
        import torch

        if self._fusion_model is None or self._device is None or self._dtype is None:
            self.load()

        dummy_dyn = torch.zeros((1, self._max_history, BACKBONE_DIM), device=self._device, dtype=self._dtype)
        dummy_stat = torch.zeros((1, self._max_history, BACKBONE_DIM), device=self._device, dtype=self._dtype)
        dummy_aud = torch.zeros((1, self._max_history, BACKBONE_DIM), device=self._device, dtype=self._dtype)
        dummy_seq = torch.ones((1, self._max_history), device=self._device, dtype=torch.bool)
        dummy_aud_v = torch.ones((1, self._max_history), device=self._device, dtype=torch.bool)

        with torch.inference_mode():
            for _ in range(max(1, iterations)):
                forward_causal_with_start_pos(
                    self._fusion_model,
                    dummy_dyn,
                    dummy_stat,
                    dummy_aud,
                    dummy_seq,
                    dummy_aud_v,
                    start_pos=0,
                    max_history=self._max_history,
                )
            if self._device.type == "cuda":
                if self._vmae is not None:
                    try:
                        vmae_dummy = torch.zeros(
                            (1, NUM_VIDEOMAE_FRAMES, FRAME_CHANNELS, FRAME_HEIGHT, FRAME_WIDTH),
                            device=self._device,
                            dtype=self._dtype,
                        )
                        self._vmae(pixel_values=vmae_dummy)
                    except Exception:
                        logger.warning("VideoMAE warmup dummy pass skipped", exc_info=True)
                if self._stat_model is not None and hasattr(self._stat_model, "get_image_features"):
                    try:
                        siglip_dummy = torch.zeros(
                            (len(SIGLIP_N_CLIP_4_INDICES), FRAME_CHANNELS, FRAME_HEIGHT, FRAME_WIDTH),
                            device=self._device,
                            dtype=self._dtype,
                        )
                        self._stat_model.get_image_features(pixel_values=siglip_dummy)
                    except Exception:
                        logger.warning("SigLIP warmup dummy pass skipped", exc_info=True)
                if self._ast is not None:
                    try:
                        ast_dummy = torch.zeros(
                            (1, 1024, 128),
                            device=self._device,
                            dtype=self._dtype,
                        )
                        self._ast(input_values=ast_dummy)
                    except Exception:
                        logger.warning("AST warmup dummy pass skipped", exc_info=True)
                torch.cuda.synchronize(self._device)

        self._is_ready = True

    def _init_siglip_zero_shot_probe(self) -> None:
        """Precompute L2-normalized SigLIP text prototypes once (~20 KB, 0 extra VRAM).

        Degrades gracefully (leaving attributes ``None``) if the loaded model or
        tokenizer does not expose text encoding so engine startup never fails.
        """
        import torch

        self._siglip_nsfw_text_feats = None
        self._siglip_safe_text_feats = None
        if self._stat_model is None or not hasattr(self._stat_model, "get_text_features"):
            return

        try:
            tokenizer = getattr(self._stat_proc, "tokenizer", None)
            if tokenizer is None:
                from transformers import AutoTokenizer

                tokenizer = AutoTokenizer.from_pretrained(
                    self._siglip_model_id,
                    revision=self._siglip_revision,
                    trust_remote_code=False,
                    local_files_only=self._local_files_only,
                )

            def _encode_prompts(prompts: Sequence[str]) -> Any:
                tokens = tokenizer(
                    list(prompts),
                    padding="max_length",
                    truncation=True,
                    return_tensors="pt",
                )
                model_inputs = {
                    k: v.to(self._device) for k, v in tokens.items() if isinstance(v, torch.Tensor)
                }
                with torch.no_grad():
                    out = self._stat_model.get_text_features(**model_inputs)
                if isinstance(out, torch.Tensor):
                    feats = out
                elif getattr(out, "pooler_output", None) is not None:
                    feats = out.pooler_output
                else:
                    feats = out.last_hidden_state.mean(dim=1)
                return _safe_l2_normalize_torch(feats).detach()

            self._siglip_nsfw_text_feats = _encode_prompts(_SIGLIP_NSFW_PROMPTS)
            self._siglip_safe_text_feats = _encode_prompts(_SIGLIP_SAFE_PROMPTS)
        except Exception:
            logger.warning(
                "SigLIP zero-shot NSFW probe disabled: failed to precompute text features",
                exc_info=True,
            )
            self._siglip_nsfw_text_feats = None
            self._siglip_safe_text_feats = None

    def _encode_videomae(self, frames_uint8: np.ndarray) -> np.ndarray:
        """Encode (16, 224, 224, 3) uint8 clip -> raw (768,) float32."""
        import torch

        with torch.inference_mode():
            inputs = self._vmae_proc([list(frames_uint8)], return_tensors="pt")
            pixel_values = inputs["pixel_values"].to(self._device, dtype=self._dtype, non_blocking=True)
            out = self._vmae(pixel_values=pixel_values)
            feat = out.last_hidden_state.mean(dim=1)[0]
            return feat.to(dtype=torch.float32).cpu().numpy()

    def _encode_siglip(self, frames_uint8: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Encode N_CLIP=4 frames (2, 6, 10, 14) -> (raw (768,), l2_norm (768,)) float32."""
        import torch

        selected = frames_uint8[list(SIGLIP_N_CLIP_4_INDICES), :, :, :]
        flat_imgs = list(selected)
        with torch.inference_mode():
            inputs = self._stat_proc(images=flat_imgs, return_tensors="pt")
            pixel_values = inputs["pixel_values"].to(self._device, dtype=self._dtype, non_blocking=True)
            emb_out = self._stat_model.get_image_features(pixel_values=pixel_values)
            if isinstance(emb_out, torch.Tensor):
                emb = emb_out
            elif getattr(emb_out, "pooler_output", None) is not None:
                emb = emb_out.pooler_output
            else:
                emb = emb_out.last_hidden_state.mean(dim=1)
            raw = emb.mean(dim=0).to(dtype=torch.float32).cpu().numpy()
        return raw, _l2_normalize_np(raw)

    def _encode_ast(self, pcm_f32: np.ndarray, audio_valid: bool) -> tuple[np.ndarray, bool]:
        """Encode 16 kHz mono f32le waveform -> (raw (768,), effective_audio_valid)."""
        import torch

        if not audio_valid or pcm_f32.size == 0 or float(np.max(np.abs(pcm_f32))) < 1e-6:
            return np.zeros((BACKBONE_DIM,), dtype=np.float32), False

        with torch.inference_mode():
            inputs = self._ast_proc([pcm_f32], sampling_rate=AUDIO_SAMPLE_RATE, return_tensors="pt")
            input_values = inputs["input_values"].to(self._device, dtype=self._dtype, non_blocking=True)
            ast_out = self._ast(input_values=input_values)
            pooled = (
                ast_out.pooler_output[0]
                if getattr(ast_out, "pooler_output", None) is not None
                else ast_out.last_hidden_state[0, 0, :]
            )
            return pooled.to(dtype=torch.float32).cpu().numpy(), True

    def _extract_window_features(
        self,
        item: dict[str, Any],
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, bool, int]:
        """Extract or reuse per-window (v_dyn, v_stat_raw, v_stat_l2, audio, audio_valid, window_idx)."""
        window_idx = int(item.get("window_idx", 0))
        cached_entry: FeatureEntry | None = item.get("feature_entry")
        if cached_entry is not None:
            v_dyn, v_stat_raw, audio = _unpack_feature_entry_np(cached_entry)
            return v_dyn, v_stat_raw, _l2_normalize_np(v_stat_raw), audio, cached_entry.audio_valid, window_idx

        rgb_bytes: bytes = item["rgb_bytes"]
        if len(rgb_bytes) != EXPECTED_RGB_BYTES:
            raise ValueError(
                f"rgb_bytes must be {EXPECTED_RGB_BYTES} bytes, got {len(rgb_bytes)}"
            )
        frames = np.frombuffer(rgb_bytes, dtype=np.uint8).reshape(
            NUM_VIDEOMAE_FRAMES, FRAME_HEIGHT, FRAME_WIDTH, FRAME_CHANNELS
        )
        pcm_bytes: bytes = item.get("pcm_bytes", b"")
        audio_valid_in = bool(item.get("audio_valid", bool(pcm_bytes)))
        pcm = np.frombuffer(pcm_bytes, dtype=np.float32) if pcm_bytes else np.empty((0,), dtype=np.float32)

        v_dyn = self._encode_videomae(frames)
        v_stat_raw, v_stat_l2 = self._encode_siglip(frames)
        audio, effective_audio_valid = self._encode_ast(pcm, audio_valid_in)
        return v_dyn, v_stat_raw, v_stat_l2, audio, effective_audio_valid, window_idx

    def _infer_single_sync(self, item: dict[str, Any]) -> AVInferenceOutput:
        import torch

        if (
            not self._is_ready
            or self._fusion_model is None
            or self._calibration is None
            or self._vmae is None
            or self._ast is None
        ):
            raise RuntimeError(
                "CausalFusionAVEngine is not loaded or ready. Call load()/warmup() first."
            )

        v_dyn, v_stat_raw, _v_stat_l2, audio, audio_valid, window_idx = self._extract_window_features(item)
        history: list[FeatureEntry] = list(item.get("history", ()))

        total_keep = self._max_history + self._conv_warmup_len
        if len(history) >= total_keep:
            history = history[-(total_keep - 1) :]

        seq_dyn: list[np.ndarray] = []
        seq_stat: list[np.ndarray] = []
        seq_aud: list[np.ndarray] = []
        seq_aud_valid: list[bool] = []
        for entry in history:
            h_dyn, h_stat, h_aud = _unpack_feature_entry_np(entry)
            seq_dyn.append(h_dyn)
            seq_stat.append(h_stat)
            seq_aud.append(h_aud)
            seq_aud_valid.append(entry.audio_valid)

        seq_dyn.append(v_dyn)
        seq_stat.append(v_stat_raw)
        seq_aud.append(audio)
        seq_aud_valid.append(audio_valid)

        context_len = len(seq_dyn)
        start_pos = max(0, window_idx - (context_len - 1))

        t_dyn = torch.tensor(np.stack(seq_dyn, axis=0), device=self._device, dtype=self._dtype).unsqueeze(0)
        t_stat = torch.tensor(np.stack(seq_stat, axis=0), device=self._device, dtype=self._dtype).unsqueeze(0)
        t_aud = torch.tensor(np.stack(seq_aud, axis=0), device=self._device, dtype=self._dtype).unsqueeze(0)
        t_seq_mask = torch.ones((1, context_len), device=self._device, dtype=torch.bool)
        t_aud_valid = torch.tensor([seq_aud_valid], device=self._device, dtype=torch.bool)

        with torch.inference_mode():
            logits_seq = forward_causal_with_start_pos(
                self._fusion_model,
                t_dyn,
                t_stat,
                t_aud,
                t_seq_mask,
                t_aud_valid,
                start_pos=start_pos,
                max_history=self._max_history,
                min_context_len=self._max_history,
                conv_warmup_len=self._conv_warmup_len,
            )
            last_logits = logits_seq[0, context_len - 1, :].to(dtype=torch.float32).cpu().tolist()

        logits_map = {
            label: float(last_logits[idx]) for idx, label in enumerate(DEFAULT_LABEL_ORDER)
        }
        probs_map = {
            label: _sigmoid(logits_map[label] / self._calibration.temperatures[label])
            for label in DEFAULT_LABEL_ORDER
        }
        entry_out = _pack_feature_entry(v_dyn, v_stat_raw, audio, audio_valid, window_idx)
        domain = item.get("domain", DomainType.LIVE_ACTION)
        if not isinstance(domain, DomainType):
            domain = DomainType(str(domain))

        return AVInferenceOutput(
            logits=logits_map,
            probs=probs_map,
            domain=domain,
            context_len=context_len,
            feature_entry=entry_out,
            source_mode=SourceMode.LIVE,
            model_version=self._model_version,
        )

    async def infer_batch(self, items: list[dict[str, Any]]) -> list[AVInferenceOutput]:
        """Run serialized inference for a batch of windows off the asyncio event loop."""
        if self._pending_count >= self._max_pending:
            raise AppError(
                "Server is busy, please retry shortly",
                error_code="SERVER_BUSY",
                status_code=503,
            )
        self._pending_count += 1
        try:
            if self._gpu_lock is not None:
                async with self._gpu_lock.acquire(priority=0):
                    return await asyncio.to_thread(
                        lambda: [self._infer_single_sync(item) for item in items]
                    )
            async with self._get_gpu_sem():
                return await asyncio.to_thread(
                    lambda: [self._infer_single_sync(item) for item in items]
                )
        finally:
            self._pending_count -= 1

    def infer_static_tiles(
        self,
        tiles_rgb: Sequence[np.ndarray],
        *,
        mode: str = "static_tiles",
    ) -> VisualScanOutput:
        """Run Layer 4 static visual NSFW scan using `static_4f_siglip_T3`.

        Skips VideoMAE and AST completely. Encodes each `(224, 224, 3)` uint8 tile
        via SigLIP into a raw 768-d embedding (no L2-norm, matching training), tiles
        `v_stat` to `T=3`, and runs `CausalMultimodalClassifier` with explicit
        `v_dyn_valid=False, v_stat_valid=True, audio_valid=False`.

        Gates strictly on the calibrated `nsfw` head at `t=2` (index `-1`) against
        `DEFAULT_VISUAL_NSFW_TAU_HIGH` (0.88). `violence` and `disturbing` heads are
        ignored because `T=3` without `v_dyn` destabilizes `violence`.

        - `mode == "static_tiles"`: `nsfw_prob = max_tile_nsfw` across tiles.
        - `mode == "video_burst"`: averages the raw tile embeddings into a single
          `T=3` forward pass (matching P0 V2 `static_4f_siglip_T3`: PR-AUC=0.9958,
          Rec@0.88=93.3%); per-tile scores are still returned in `tile_nsfw_probs`.
        """
        import torch

        if (
            self._fusion_model is None
            or self._calibration is None
            or self._stat_model is None
            or self._stat_proc is None
        ):
            raise AppError(
                "AV visual engine is not loaded",
                error_code="SERVICE_WARMING_UP",
                status_code=503,
            )
        if mode not in ("static_tiles", "video_burst"):
            raise ValueError(f"Unsupported visual scan mode: {mode!r}")
        if not tiles_rgb:
            raise ValueError("tiles_rgb must contain at least one tile")

        t0 = time.perf_counter()
        nsfw_temp = self._calibration.temperatures[LabelName.NSFW.value]

        with torch.inference_mode():
            inputs = self._stat_proc(images=list(tiles_rgb), return_tensors="pt")
            pixel_values = inputs["pixel_values"].to(
                self._device, dtype=self._dtype, non_blocking=True
            )
            emb_out = self._stat_model.get_image_features(pixel_values=pixel_values)
            if isinstance(emb_out, torch.Tensor):
                raw_embs = emb_out
            elif getattr(emb_out, "pooler_output", None) is not None:
                raw_embs = emb_out.pooler_output
            else:
                raw_embs = emb_out.last_hidden_state.mean(dim=1)

            raw_embs = raw_embs.to(device=self._device, dtype=self._dtype)
            batch_size = int(raw_embs.shape[0])
            seq_len = 3

            def _score_nsfw_t3(stat_batch: Any) -> list[float]:
                bsz = int(stat_batch.shape[0])
                v_stat_t = stat_batch.unsqueeze(1).expand(bsz, seq_len, BACKBONE_DIM).contiguous()
                v_dyn_t = torch.zeros(
                    (bsz, seq_len, BACKBONE_DIM), device=self._device, dtype=self._dtype
                )
                audio_t = torch.zeros(
                    (bsz, seq_len, BACKBONE_DIM), device=self._device, dtype=self._dtype
                )
                seq_mask_t = torch.ones((bsz, seq_len), device=self._device, dtype=torch.bool)
                audio_valid_t = torch.zeros((bsz, seq_len), device=self._device, dtype=torch.bool)
                v_dyn_valid_t = torch.zeros((bsz, seq_len), device=self._device, dtype=torch.bool)
                v_stat_valid_t = torch.ones((bsz, seq_len), device=self._device, dtype=torch.bool)
                logits_seq = forward_causal_with_start_pos(
                    self._fusion_model,
                    v_dyn_t,
                    v_stat_t,
                    audio_t,
                    seq_mask_t,
                    audio_valid_t,
                    start_pos=0,
                    max_history=self._max_history,
                    min_context_len=seq_len,
                    v_dyn_valid=v_dyn_valid_t,
                    v_stat_valid=v_stat_valid_t,
                )
                nsfw_logits = (
                    logits_seq[:, -1, _NSFW_LABEL_IDX].to(dtype=torch.float32).cpu().tolist()
                )
                return [_sigmoid(float(logit) / nsfw_temp) for logit in nsfw_logits]

            if mode == "video_burst" and batch_size > 1:
                avg_emb = raw_embs.float().mean(dim=0, keepdim=True).to(dtype=self._dtype)
                all_embs = torch.cat([raw_embs, avg_emb], dim=0)
                combined_probs = _score_nsfw_t3(all_embs)
                if (
                    self._siglip_nsfw_text_feats is not None
                    and self._siglip_safe_text_feats is not None
                ):
                    zs_probs = (
                        compute_siglip_zero_shot_nsfw_probs(
                            all_embs,
                            self._siglip_nsfw_text_feats,
                            self._siglip_safe_text_feats,
                        )
                        .cpu()
                        .tolist()
                    )
                    combined_probs = [
                        max(fp, float(zp)) for fp, zp in zip(combined_probs, zs_probs, strict=True)
                    ]
                tile_nsfw_probs = tuple(combined_probs[:batch_size])
                max_tile_nsfw = max(tile_nsfw_probs)
                nsfw_prob = combined_probs[batch_size]
            else:
                fusion_tile_probs = _score_nsfw_t3(raw_embs)
                if (
                    self._siglip_nsfw_text_feats is not None
                    and self._siglip_safe_text_feats is not None
                ):
                    zs_probs = (
                        compute_siglip_zero_shot_nsfw_probs(
                            raw_embs,
                            self._siglip_nsfw_text_feats,
                            self._siglip_safe_text_feats,
                        )
                        .cpu()
                        .tolist()
                    )
                    tile_nsfw_probs = tuple(
                        max(fp, float(zp))
                        for fp, zp in zip(fusion_tile_probs, zs_probs, strict=True)
                    )
                else:
                    tile_nsfw_probs = tuple(fusion_tile_probs)
                max_tile_nsfw = max(tile_nsfw_probs)
                nsfw_prob = max_tile_nsfw

        action = (
            ActionType.HARD_BLOCK if nsfw_prob >= DEFAULT_VISUAL_NSFW_TAU_HIGH else ActionType.ALLOW
        )
        latency_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
        return VisualScanOutput(
            action=action,
            mode=mode,
            nsfw_prob=nsfw_prob,
            max_tile_nsfw=max_tile_nsfw,
            tile_nsfw_probs=tile_nsfw_probs,
            latency_ms=latency_ms,
        )
