"""Modal T4 deployment entrypoint for the ChildSafe AVT Classifier backend (Phase 4).

Provisions a single-container (`max_containers=1`) NVIDIA T4 GPU service hosting:
- `CausalFusionAVEngine` (VideoMAE + SigLIP + AST + Causal Fusion FP16) warmed up
  synchronously during `@modal.enter()` so `/readyz` opens (`200 OK`) early.
- `HybridTranscriptEngine` (`faster-whisper` small for EN/auto + `bkai-gipformer-rs`
  INT8 for VI + RoBERTa/ViSoBERT ONNX INT8 on CPU) loaded on a background daemon
  thread with strict SHA-256 verification for the toxicity classifiers.
- `YtDlpMediaFetcher`, `FfmpegMediaDecoder`, `LocalDemoCache`, `MemoryStateStore`,
  and `HybridUrlChecker` wired into `childsafe_api.main.create_app(...)`.

Provisioning commands (replace placeholder values; never commit real secrets):

    modal secret create childsafe-secrets \\
      CHILDSAFE_ENV=production \\
      CHILDSAFE_SERVER_SALT=<32-byte-random-hex> \\
      CHILDSAFE_ALLOWED_EXTENSION_ID=<chrome-extension-id> \\
      CHILDSAFE_DEMO_ACCESS_CODE=<optional-demo-code> \\
      CHILDSAFE_SAFE_BROWSING_API_KEY=<optional-gsb-api-key> \\
      CHILDSAFE_YTDLP_COOKIES_B64=<optional-base64-cookies-txt> \\
      CHILDSAFE_YTDLP_PROXY_URL=<optional-https-or-socks5-proxy-url> \\
      CHILDSAFE_ROBERTA_ONNX_PATH=/demo-cache/models/roberta_toxic/model_quantized.onnx \\
      CHILDSAFE_ROBERTA_ONNX_SHA256=<64-char-lowercase-sha256-hex> \\
      CHILDSAFE_VISOBERT_ONNX_PATH=/demo-cache/models/visobert_toxic/model_quantized.onnx \\
      CHILDSAFE_VISOBERT_ONNX_SHA256=<64-char-lowercase-sha256-hex>

    modal deploy deploy/modal_app.py
"""

from __future__ import annotations

import contextlib
import ctypes
import logging
import os
import site
import threading
from pathlib import Path
from typing import Any

import modal

logger = logging.getLogger(__name__)

_APP_ROOT = Path("/app")
_MODEL_DIR = _APP_ROOT / "runs" / "causal_fusion_v3"
_MODEL_WEIGHTS_PATH = _MODEL_DIR / "model_fp16.safetensors"
_MODEL_CONFIG_PATH = _MODEL_DIR / "model_config.json"
_CALIBRATION_PATH = _MODEL_DIR / "calibration.json"
_BLOCKLIST_PATH = _APP_ROOT / "src" / "childsafe_api" / "assets" / "blocklist_longtail.txt"
_DEMO_CACHE_MOUNT = Path("/demo-cache")
_SIGLIP_PROTOTYPES_PATH = Path("/opt/hf_cache/siglip_zero_shot_prototypes.safetensors")

# Pinned 40-char Hugging Face commit SHAs matching:
# - src/childsafe_api/adapters/av_engine.py
# - src/childsafe_api/adapters/transcript_engine.py
# Update these together with the adapter constants when upgrading checkpoints.
_PINNED_VIDEOMAE_MODEL_ID = "MCG-NJU/videomae-base"
_PINNED_VIDEOMAE_REVISION = "dc740ceda42fce44faed2ea03c6d447db72f6af9"

_PINNED_SIGLIP_MODEL_ID = "google/siglip-base-patch16-224"
_PINNED_SIGLIP_REVISION = "7fd15f0689c79d79e38b1c2e2e2370a7bf2761ed"

_PINNED_AST_MODEL_ID = "MIT/ast-finetuned-audioset-10-10-0.4593"
_PINNED_AST_REVISION = "f826b80d28226b62986cc218e5cec390b1096902"

_PINNED_ROBERTA_MODEL_ID = "s-nlp/roberta_toxicity_classifier"
_PINNED_ROBERTA_REVISION = "048c25bb1e199b98802784f96325f4840f22145d"

_PINNED_VISOBERT_MODEL_ID = "nd-khoa/vihsd-uit-visobert"
_PINNED_VISOBERT_REVISION = "2996d7495edae8e963581fb90985706035656475"

_PINNED_WHISPER_MODEL_ID = "Systran/faster-whisper-small"
_PINNED_WHISPER_REVISION = "536b0662742c02347bc0e980a01041f333bce120"
_WHISPER_LOCAL_DIR = Path("/opt/hf_cache/faster-whisper-small-ct2")

_PINNED_GIPFORMER_MODEL_ID = "bkai-foundation-models/bkai-gipformer-rs"
_PINNED_GIPFORMER_REVISION = "130795a0ec4410b7b88c248db27506dd73e3971e"
_GIPFORMER_LOCAL_DIR = Path("/opt/hf_cache/bkai-gipformer-int8")

_PINNED_VI_WHISPER_MODEL_ID = "qbsmlabs/PhoWhisper-medium"
_PINNED_VI_WHISPER_REVISION = "bcca5d7ad7ef68ab871e771111e4e79e56316e6d"
_VI_WHISPER_LOCAL_DIR = Path("/opt/hf_cache/phowhisper-medium-ct2")

_LOCAL_REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_siglip_prompt_sets() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Read exact SigLIP zero-shot prompt tuples from av_engine.py without duplicating them."""
    import ast

    av_engine_file = _LOCAL_REPO_ROOT / "src" / "childsafe_api" / "adapters" / "av_engine.py"
    if not av_engine_file.is_file():
        return (), ()
    tree = ast.parse(av_engine_file.read_text(encoding="utf-8"))
    found: dict[str, tuple[str, ...]] = {}
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id in ("_SIGLIP_NSFW_PROMPTS", "_SIGLIP_SAFE_PROMPTS") and node.value:
                found[node.target.id] = tuple(ast.literal_eval(node.value))
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in (
                    "_SIGLIP_NSFW_PROMPTS",
                    "_SIGLIP_SAFE_PROMPTS",
                ):
                    found[target.id] = tuple(ast.literal_eval(node.value))
    return found.get("_SIGLIP_NSFW_PROMPTS", ()), found.get("_SIGLIP_SAFE_PROMPTS", ())


_BAKED_SIGLIP_NSFW_PROMPTS, _BAKED_SIGLIP_SAFE_PROMPTS = _load_siglip_prompt_sets()


def _bake_hf_weights(
    nsfw_prompts: tuple[str, ...] = (),
    safe_prompts: tuple[str, ...] = (),
) -> None:
    """Download pinned Hugging Face backbones and bake SigLIP zero-shot prototypes."""
    import torch
    from safetensors.torch import save_file as safetensors_save_file
    from transformers import (
        ASTFeatureExtractor,
        ASTModel,
        AutoImageProcessor,
        AutoModel,
        AutoTokenizer,
        VideoMAEImageProcessor,
        VideoMAEModel,
    )

    VideoMAEImageProcessor.from_pretrained(
        _PINNED_VIDEOMAE_MODEL_ID,
        revision=_PINNED_VIDEOMAE_REVISION,
        trust_remote_code=False,
    )
    VideoMAEModel.from_pretrained(
        _PINNED_VIDEOMAE_MODEL_ID,
        revision=_PINNED_VIDEOMAE_REVISION,
        trust_remote_code=False,
        use_safetensors=True,
    )

    AutoImageProcessor.from_pretrained(
        _PINNED_SIGLIP_MODEL_ID,
        revision=_PINNED_SIGLIP_REVISION,
        trust_remote_code=False,
    )
    siglip_tok = AutoTokenizer.from_pretrained(
        _PINNED_SIGLIP_MODEL_ID,
        revision=_PINNED_SIGLIP_REVISION,
        trust_remote_code=False,
    )
    siglip_model = AutoModel.from_pretrained(
        _PINNED_SIGLIP_MODEL_ID,
        revision=_PINNED_SIGLIP_REVISION,
        trust_remote_code=False,
        use_safetensors=True,
    ).eval()

    if nsfw_prompts and safe_prompts:
        def _encode_prompts(
            prompts: tuple[str, ...],
            tok: Any,
            model: Any,
        ) -> torch.Tensor:
            tokens = tok(
                list(prompts),
                padding="max_length",
                truncation=True,
                return_tensors="pt",
            )
            with torch.no_grad():
                out = model.get_text_features(**tokens)
            if isinstance(out, torch.Tensor):
                feats = out
            elif getattr(out, "pooler_output", None) is not None:
                feats = out.pooler_output
            else:
                feats = out.last_hidden_state.mean(dim=1)
            f32 = feats.to(dtype=torch.float32)
            norms = f32.norm(dim=-1, keepdim=True)
            return (
                torch.where(norms > 1e-12, f32 / norms.clamp_min(1e-12), torch.zeros_like(f32))
                .detach()
                .cpu()
                .contiguous()
            )

        _SIGLIP_PROTOTYPES_PATH.parent.mkdir(parents=True, exist_ok=True)
        safetensors_save_file(
            {
                "nsfw_text_feats": _encode_prompts(nsfw_prompts, siglip_tok, siglip_model),
                "safe_text_feats": _encode_prompts(safe_prompts, siglip_tok, siglip_model),
            },
            str(_SIGLIP_PROTOTYPES_PATH),
        )
    del siglip_model, siglip_tok

    ASTFeatureExtractor.from_pretrained(
        _PINNED_AST_MODEL_ID,
        revision=_PINNED_AST_REVISION,
        trust_remote_code=False,
    )
    ASTModel.from_pretrained(
        _PINNED_AST_MODEL_ID,
        revision=_PINNED_AST_REVISION,
        trust_remote_code=False,
        use_safetensors=True,
    )

    # Bake the pinned EN RoBERTa and VI ViSoBERT tokenizers used with SHA-256 verified ONNX exports.
    AutoTokenizer.from_pretrained(
        _PINNED_ROBERTA_MODEL_ID,
        revision=_PINNED_ROBERTA_REVISION,
        trust_remote_code=False,
    )
    AutoTokenizer.from_pretrained(
        _PINNED_VISOBERT_MODEL_ID,
        revision=_PINNED_VISOBERT_REVISION,
        trust_remote_code=False,
    )

    # Bake faster-whisper-small (EN/auto) and bkai-gipformer-int8 (VI) offline and smoke-load GipFormer.
    import gc

    import sherpa_onnx
    from huggingface_hub import snapshot_download

    snapshot_download(
        repo_id=_PINNED_WHISPER_MODEL_ID,
        revision=_PINNED_WHISPER_REVISION,
        local_dir=str(_WHISPER_LOCAL_DIR),
    )
    snapshot_download(
        repo_id=_PINNED_GIPFORMER_MODEL_ID,
        revision=_PINNED_GIPFORMER_REVISION,
        allow_patterns=["onnx-int8/*"],
        local_dir=str(_GIPFORMER_LOCAL_DIR),
    )
    def _pick_onnx(base: Path, *names: str) -> str:
        for name in names:
            candidate = base / name
            if candidate.is_file():
                return str(candidate)
        raise FileNotFoundError(f"Missing ONNX file in {base}; tried {names}")

    gipformer_onnx_dir = _GIPFORMER_LOCAL_DIR / "onnx-int8"
    probe_model = sherpa_onnx.OfflineRecognizer.from_transducer(
        tokens=_pick_onnx(gipformer_onnx_dir, "tokens.txt"),
        encoder=_pick_onnx(gipformer_onnx_dir, "encoder.int8.onnx", "encoder.onnx"),
        decoder=_pick_onnx(gipformer_onnx_dir, "decoder.int8.onnx", "decoder.onnx"),
        joiner=_pick_onnx(gipformer_onnx_dir, "joiner.int8.onnx", "joiner.onnx"),
        num_threads=2,
        sample_rate=16000,
        feature_dim=80,
        decoding_method="modified_beam_search",
        max_active_paths=4,
        model_type="",
    )
    del probe_model
    gc.collect()


app = modal.App("childsafe-avt-backend")
demo_volume = modal.Volume.from_name("childsafe-demo-cache", create_if_missing=True)

childsafe_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "nodejs")
    .pip_install(
        "fastapi>=0.115,<1.0",
        "uvicorn[standard]>=0.32,<1.0",
        "pydantic>=2.9,<3.0",
        "pydantic-settings>=2.6,<3.0",
        "httpx>=0.27,<1.0",
        "numpy>=1.26,<3.0",
        "torch>=2.4,<3.0",
        "safetensors>=0.4.5,<1.0",
        "transformers>=4.46,<5.0",
        "sentencepiece>=0.2,<1.0",
        "yt-dlp>=2024.10.22",
        "yt-dlp-ejs",
        "faster-whisper>=1.0.3,<2.0",
        "sherpa-onnx>=1.10,<2.0",
        "onnxruntime>=1.19,<2.0",
        "optimum>=1.23,<2.0",
        "Pillow>=10.4,<12.0",
        "huggingface_hub>=0.26,<1.0",
    )
    .env(
        {
            "PYTHONPATH": "/app/src:/app",
            "HF_HOME": "/opt/hf_cache",
            "HF_HUB_DISABLE_TELEMETRY": "1",
        }
    )
    .run_function(
        _bake_hf_weights,
        kwargs={
            "nsfw_prompts": _BAKED_SIGLIP_NSFW_PROMPTS,
            "safe_prompts": _BAKED_SIGLIP_SAFE_PROMPTS,
        },
    )
    .env(
        {
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
        }
    )
    .pip_install("nvidia-cublas-cu12")
    .run_commands(
        "find /usr/local/lib/python3.11/site-packages/nvidia -maxdepth 2 -type d -name lib "
        "> /etc/ld.so.conf.d/nvidia-pip.conf && ldconfig"
    )
    .add_local_dir(
        _LOCAL_REPO_ROOT / "src" / "childsafe_api",
        remote_path="/app/src/childsafe_api",
    )
    .add_local_dir(
        _LOCAL_REPO_ROOT / "scripts" / "training",
        remote_path="/app/scripts/training",
    )
    .add_local_file(
        _LOCAL_REPO_ROOT / "runs" / "causal_fusion_v3" / "model_fp16.safetensors",
        remote_path=_MODEL_WEIGHTS_PATH.as_posix(),
    )
    .add_local_file(
        _LOCAL_REPO_ROOT / "runs" / "causal_fusion_v3" / "model_config.json",
        remote_path=_MODEL_CONFIG_PATH.as_posix(),
    )
    .add_local_file(
        _LOCAL_REPO_ROOT / "runs" / "causal_fusion_v3" / "calibration.json",
        remote_path=_CALIBRATION_PATH.as_posix(),
    )
)


def _preload_nvidia_cuda_libs() -> None:
    """Ensure pip-installed cuBLAS/cuDNN shared libraries are visible to CTranslate2."""
    lib_dirs: list[str] = []
    for sp in site.getsitepackages():
        sp_path = Path(sp)
        for sub in ("cublas", "cudnn"):
            candidate = sp_path / "nvidia" / sub / "lib"
            if candidate.is_dir():
                lib_dirs.append(str(candidate))
    if not lib_dirs:
        return

    existing_ld = os.environ.get("LD_LIBRARY_PATH", "")
    parts = [p for p in existing_ld.split(":") if p]
    for d in reversed(lib_dirs):
        if d not in parts:
            parts.insert(0, d)
    os.environ["LD_LIBRARY_PATH"] = ":".join(parts)

    for lib_dir in lib_dirs:
        base = Path(lib_dir)
        for pattern in ("libcublasLt.so.12*", "libcublas.so.12*", "libcudnn*.so.9*"):
            for so_path in sorted(base.glob(pattern)):
                with contextlib.suppress(OSError):
                    ctypes.CDLL(str(so_path), mode=ctypes.RTLD_GLOBAL)


@app.cls(
    image=childsafe_image,
    gpu="T4",
    cpu=4.0,
    memory=8192,
    max_containers=1,
    scaledown_window=300,
    enable_memory_snapshot=True,
    secrets=[modal.Secret.from_name("childsafe-secrets")],
    volumes={_DEMO_CACHE_MOUNT.as_posix(): demo_volume},
)
@modal.concurrent(max_inputs=64)
class ChildSafeBackend:
    """Single-container Modal T4 service exposing the ChildSafe FastAPI app."""

    _app: Any
    _av_engine: Any
    _transcript_engine: Any
    _transcript_loader_thread: threading.Thread | None

    def _load_transcript_background(self, onnx_path: str, onnx_sha256: str) -> None:
        """Load faster-whisper small + SHA-256 verified EN/VI ONNX models off the startup path."""
        _preload_nvidia_cuda_libs()
        if not onnx_path.strip() or not onnx_sha256.strip():
            logger.warning(
                "Transcript engine not loaded: CHILDSAFE_ROBERTA_ONNX_PATH and "
                "CHILDSAFE_ROBERTA_ONNX_SHA256 must both be set (refusing to bypass SHA-256)."
            )
            return
        try:
            self._transcript_engine.load()
            whisper_device = str(getattr(self._transcript_engine, "whisper_device", "cpu"))
            en_ready = bool(
                getattr(
                    self._transcript_engine,
                    "en_ready",
                    getattr(self._transcript_engine, "is_ready", False),
                )
            )
            vi_ready = bool(
                getattr(
                    self._transcript_engine,
                    "vi_ready",
                    getattr(self._transcript_engine, "_vi_onnx_session", None) is not None,
                )
            )
            vi_asr_ready = bool(getattr(self._transcript_engine, "vi_asr_ready", False))
            logger.info(
                "Transcript engine load finished: whisper_device=%s, en_ready=%s, "
                "vi_ready=%s, vi_asr_ready=%s",
                whisper_device,
                en_ready,
                vi_ready,
                vi_asr_ready,
            )
        except Exception as exc:  # noqa: BLE001
            short_msg = str(exc).replace("\n", " ")[:180]
            logger.warning(
                "Transcript engine failed to load cleanly (%s: %s); AV service remains ready.",
                type(exc).__name__,
                short_msg,
            )

    @modal.enter(snap=True)
    def snapshot_cpu_models(self) -> None:
        """Load AV models & static non-secret files on CPU for Modal Memory Snapshot.

        Strict invariants:
        - ZERO ``torch.cuda.*`` calls
        - ZERO ``_preload_nvidia_cuda_libs()`` calls
        - ZERO ``modal.Secret`` / ``Settings()`` reads
        - ZERO ``/demo-cache`` Volume I/O
        - ZERO ``threading.Thread`` spawns
        """
        import safetensors  # noqa: F401
        import torch
        import transformers  # noqa: F401

        from childsafe_api.adapters.av_engine import CausalFusionAVEngine
        from childsafe_api.adapters.demo_cache import LocalDemoCache  # noqa: F401
        from childsafe_api.adapters.media_decoder import FfmpegMediaDecoder  # noqa: F401
        from childsafe_api.adapters.media_fetcher import YtDlpMediaFetcher  # noqa: F401
        from childsafe_api.adapters.memory_store import MemoryStateStore  # noqa: F401
        from childsafe_api.adapters.transcript_engine import HybridTranscriptEngine  # noqa: F401
        from childsafe_api.adapters.url_checker import HybridUrlChecker  # noqa: F401
        from childsafe_api.main import create_app  # noqa: F401
        from childsafe_api.services.gpu_lock import PriorityGPULock  # noqa: F401

        os.environ.setdefault("HF_HOME", "/opt/hf_cache")
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

        # Warm OS page cache for static non-secret files.
        for static_path in (_BLOCKLIST_PATH, _MODEL_CONFIG_PATH, _CALIBRATION_PATH):
            if static_path.is_file():
                _ = static_path.read_bytes()

        av_engine = CausalFusionAVEngine(
            weights_path=_MODEL_WEIGHTS_PATH,
            model_config_path=_MODEL_CONFIG_PATH,
            calibration_path=_CALIBRATION_PATH,
            device="cuda",
            videomae_model_id=_PINNED_VIDEOMAE_MODEL_ID,
            videomae_revision=_PINNED_VIDEOMAE_REVISION,
            siglip_model_id=_PINNED_SIGLIP_MODEL_ID,
            siglip_revision=_PINNED_SIGLIP_REVISION,
            ast_model_id=_PINNED_AST_MODEL_ID,
            ast_revision=_PINNED_AST_REVISION,
            local_files_only=True,
            siglip_prototypes_path=_SIGLIP_PROTOTYPES_PATH,
        )
        av_engine.load_cpu(target_dtype=torch.float16)
        self._av_engine = av_engine

    @modal.enter(snap=False)
    def activate_cuda_and_app(self) -> None:
        """Activate CUDA after snapshot restore, warm up kernels, and wire FastAPI app."""
        from childsafe_api.adapters.demo_cache import LocalDemoCache
        from childsafe_api.adapters.media_decoder import FfmpegMediaDecoder
        from childsafe_api.adapters.media_fetcher import YtDlpMediaFetcher
        from childsafe_api.adapters.memory_store import MemoryStateStore
        from childsafe_api.adapters.transcript_engine import HybridTranscriptEngine
        from childsafe_api.adapters.url_checker import HybridUrlChecker
        from childsafe_api.core.config import Settings
        from childsafe_api.main import create_app
        from childsafe_api.services.gpu_lock import PriorityGPULock

        _preload_nvidia_cuda_libs()
        gpu_lock = PriorityGPULock()

        cfg = Settings(
            mock_mode=False,
            demo_cache_dir=_DEMO_CACHE_MOUNT,
            transcript_device="cpu",
            whisper_device="cuda",
            model_dir=_MODEL_DIR,
            model_weights=_MODEL_WEIGHTS_PATH,
            model_config_path=_MODEL_CONFIG_PATH,
            calibration_path=_CALIBRATION_PATH,
            blocklist_longtail_path=_BLOCKLIST_PATH,
        )

        # 1. Move snapshotted CPU models to CUDA T4 and warm up kernels (1 iter).
        av_engine = self._av_engine
        av_engine.set_gpu_lock(gpu_lock)
        av_engine.activate_cuda(warmup_iterations=1)

        # 2. Construct HybridTranscriptEngine (Whisper on CUDA, ONNX INT8 classifiers on CPU).
        transcript_engine = HybridTranscriptEngine(
            device="cpu",
            whisper_device="cuda",
            whisper_model=(
                str(_WHISPER_LOCAL_DIR) if _WHISPER_LOCAL_DIR.is_dir() else cfg.whisper_model
            ),
            vi_asr_backend=cfg.vi_asr_backend,
            gipformer_variant=cfg.gipformer_variant,
            gipformer_model_dir=(
                cfg.gipformer_model_dir
                or (
                    str(_GIPFORMER_LOCAL_DIR / "onnx-int8")
                    if cfg.gipformer_variant == "int8"
                    and (_GIPFORMER_LOCAL_DIR / "onnx-int8").is_dir()
                    else ""
                )
            ),
            vi_whisper_model=(
                (
                    str(_VI_WHISPER_LOCAL_DIR)
                    if _VI_WHISPER_LOCAL_DIR.is_dir()
                    else cfg.vi_whisper_model
                )
                if cfg.vi_asr_backend == "phowhisper"
                else ""
            ),
            vi_whisper_revision=cfg.vi_whisper_revision,
            whisper_auto_detect_lang=cfg.whisper_auto_detect_lang,
            whisper_cpu_threads=cfg.whisper_cpu_threads,
            roberta_onnx_path=cfg.roberta_onnx_path,
            roberta_onnx_sha256=cfg.roberta_onnx_sha256,
            allow_unverified_onnx=False,
            roberta_model_id=_PINNED_ROBERTA_MODEL_ID,
            roberta_revision=_PINNED_ROBERTA_REVISION,
            visobert_onnx_path=cfg.visobert_onnx_path,
            visobert_onnx_sha256=cfg.visobert_onnx_sha256,
            visobert_model_id=_PINNED_VISOBERT_MODEL_ID,
            visobert_revision=_PINNED_VISOBERT_REVISION,
            toxic_beep_threshold=cfg.toxic_beep_threshold,
            toxic_mute_threshold=cfg.toxic_mute_threshold,
            vi_toxic_beep_threshold=cfg.vi_toxic_beep_threshold,
            vi_toxic_mute_threshold=cfg.vi_toxic_mute_threshold,
        )
        self._transcript_engine = transcript_engine
        self._transcript_loader_thread = threading.Thread(
            target=self._load_transcript_background,
            args=(cfg.roberta_onnx_path, cfg.roberta_onnx_sha256),
            name="transcript_model_loader",
            daemon=True,
        )
        self._transcript_loader_thread.start()

        # 3. Wire state store, demo cache, URL checker, yt-dlp fetcher, and FFmpeg decoder.
        state_store = MemoryStateStore(
            max_sessions=cfg.max_sessions,
            max_active_sessions_per_ip=cfg.max_active_sessions_per_ip,
            session_ttl_sec=cfg.session_ttl_sec,
            max_av_cache=cfg.max_av_cache,
            max_tr_cache=cfg.max_tr_cache,
            max_feat_cache=cfg.max_feat_cache,
            max_url_cache=cfg.max_url_cache,
            max_negative_cache=cfg.max_negative_cache,
            verdict_ttl_sec=cfg.verdict_cache_ttl_sec,
        )
        demo_cache = LocalDemoCache(cfg.demo_cache_dir)
        url_checker = HybridUrlChecker(
            state_store=state_store,
            blocklist_path=cfg.blocklist_longtail_path,
            safe_browsing_api_key=cfg.safe_browsing_api_key.get_secret_value(),
            max_daily_gsb_calls=cfg.max_daily_gsb_calls,
            cache_ttl_sec=cfg.url_cache_ttl_sec,
        )
        media_fetcher = YtDlpMediaFetcher(
            demo_cache=demo_cache,
            state_store=state_store,
            demo_only_mode=cfg.demo_only_mode,
            video_resolution=cfg.video_resolution,
            max_concurrent_prefetch=cfg.max_concurrent_prefetch,
            max_media_buffer_bytes=cfg.max_media_buffer_bytes,
            media_timeout_sec=max(cfg.media_timeout_sec, 25.0),
            negative_cache_ttl_sec=cfg.negative_cache_ttl_sec,
            cookies_b64=cfg.ytdlp_cookies_b64.get_secret_value(),
            proxy_url=cfg.ytdlp_proxy_url.get_secret_value(),
        )

        def _resolve_media_source(
            session_id: str,
            _source: str,
            video_id: str,
        ) -> tuple[str | None, str | None, bool]:
            if demo_cache.has_video(video_id):
                local_media = cfg.demo_cache_dir / video_id / "media.mp4"
                if local_media.is_file():
                    path_str = str(local_media)
                    return path_str, path_str, True
                return None, None, True
            video_url, audio_url = media_fetcher.get_stream_urls(session_id, video_id)
            return video_url, audio_url, False

        media_decoder = FfmpegMediaDecoder(
            demo_cache_dir=cfg.demo_cache_dir,
            max_prefetch_bytes=cfg.max_prefetch_bytes,
            timeout_sec=cfg.media_timeout_sec,
            source_resolver=_resolve_media_source,
        )

        fastapi_app = create_app(
            cfg,
            av_engine=av_engine,
            transcript_engine=transcript_engine,
            media_fetcher=media_fetcher,
            media_decoder=media_decoder,
            state_store=state_store,
            url_checker=url_checker,
            demo_cache=demo_cache,
            gpu_lock=gpu_lock,
        )
        self._app = fastapi_app

    @modal.asgi_app()
    def web(self) -> Any:
        """Serve the wired FastAPI application over Modal ASGI."""
        return self._app
