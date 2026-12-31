"""Application settings loaded from environment variables (CHILDSAFE_*)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime configuration aligned with .env.example and ADR-008/009."""

    model_config = SettingsConfigDict(
        env_prefix="CHILDSAFE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Core Runtime & Mode ---
    env: str = "development"
    log_level: str = "INFO"
    mock_mode: bool = True
    store_backend: str = "memory"
    demo_only_mode: bool = False
    demo_access_code: SecretStr = SecretStr("")

    # --- CORS & Security (ADR-008, SEC-1/SEC-2/SEC-4) ---
    allowed_extension_id: str = ""
    server_salt: SecretStr = SecretStr("dev-only-change-me-32-byte-salt-0000")
    safe_browsing_api_key: SecretStr = SecretStr("")
    max_daily_gsb_calls: int = 500

    # --- Model & Calibration Artifacts (ADR-004, ADR-010) ---
    model_dir: Path = Path("runs/causal_fusion_v3")
    model_weights: Path = Path("runs/causal_fusion_v3/model_fp16.safetensors")
    model_config_path: Path = Field(
        default=Path("runs/causal_fusion_v3/model_config.json"),
        validation_alias=AliasChoices("CHILDSAFE_MODEL_CONFIG", "model_config_path"),
    )
    calibration_path: Path = Path("runs/causal_fusion_v3/calibration.json")
    demo_cache_dir: Path = Path("/demo-cache")

    # --- Media Fetcher & Memory Caps (ADR-001, ADR-008, SEC-2/SEC-3) ---
    video_resolution: str = "240p"
    max_concurrent_prefetch: int = 3
    max_prefetch_bytes: int = 10_485_760
    media_timeout_sec: float = 10.0
    max_media_buffer_bytes: int = 268_435_456
    max_queue_size: int = 32

    # --- Bounded LRU Store Caps & TTLs (STORE_BACKEND=memory) ---
    max_sessions: int = 200
    max_active_sessions_per_ip: int = 5
    max_av_cache: int = 10_000
    max_tr_cache: int = 5_000
    max_feat_cache: int = 1_000
    max_url_cache: int = 5_000
    max_negative_cache: int = 2_000

    max_request_body_bytes: int = 16_384
    max_av_chunk_bytes: int = 2_097_152
    max_tr_chunk_bytes: int = 1_048_576
    quorum_min_voters: int = 3
    session_ttl_sec: int = 300
    av_cache_ttl_sec: int = 3600
    tr_cache_ttl_sec: int = 3600
    feat_cache_ttl_sec: int = 600
    url_cache_ttl_sec: int = 21_600
    negative_cache_ttl_sec: int = 300
    verdict_cache_ttl_sec: int = 3600

    # --- Transcript Pipeline (ADR-006) ---
    transcript_device: str = "cpu"
    whisper_device: str = ""
    whisper_model: str = "small"
    vi_asr_backend: Literal["gipformer", "phowhisper"] = "gipformer"
    gipformer_variant: Literal["int8", "fp32"] = "int8"
    gipformer_model_dir: str = ""
    vi_whisper_model: str = ""
    vi_whisper_revision: str = ""
    roberta_onnx_path: str = ""
    roberta_onnx_sha256: str = ""
    toxic_beep_threshold: float = 0.5
    toxic_mute_threshold: float = 0.7
    visobert_onnx_path: str = ""
    visobert_onnx_sha256: str = ""
    vi_toxic_beep_threshold: float = 0.5
    vi_toxic_mute_threshold: float = 0.65
    whisper_auto_detect_lang: bool = True
    whisper_cpu_threads: int = Field(default=4, ge=1, le=8)

    # --- Optional yt-dlp auth/egress & Redis URL ---
    ytdlp_cookies_b64: SecretStr = SecretStr("")
    ytdlp_proxy_url: SecretStr = SecretStr("")
    redis_url: str = ""

    # --- Static Assets (ADR-010) ---
    blocklist_longtail_path: Path = Path("src/childsafe_api/assets/blocklist_longtail.txt")


@lru_cache
def get_settings() -> Settings:
    """Return a cached singleton Settings instance."""
    return Settings()
