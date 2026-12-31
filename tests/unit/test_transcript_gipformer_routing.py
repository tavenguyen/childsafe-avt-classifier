"""Unit tests for GipFormer VI ASR routing and local offline loading."""

from __future__ import annotations

import sys
import types
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from childsafe_api.adapters.gipformer_asr import GipFormerAsrModel
from childsafe_api.adapters.transcript_engine import (
    HybridTranscriptEngine,
    TranscriptSegment,
    WordTimestamp,
)
from childsafe_api.core.config import Settings
from childsafe_api.domain.models import ActionType, BeepMode


def test_settings_default_vi_asr_backend_is_gipformer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CHILDSAFE_VI_ASR_BACKEND", raising=False)
    monkeypatch.delenv("CHILDSAFE_GIPFORMER_VARIANT", raising=False)
    monkeypatch.delenv("CHILDSAFE_GIPFORMER_MODEL_DIR", raising=False)
    cfg = Settings(_env_file=None)
    assert cfg.vi_asr_backend == "gipformer"
    assert cfg.gipformer_variant == "int8"
    assert cfg.gipformer_model_dir == ""


def test_hybrid_engine_rejects_invalid_vi_asr_backend_and_variant() -> None:
    with pytest.raises(ValueError, match="Unsupported vi_asr_backend"):
        HybridTranscriptEngine(vi_asr_backend="invalid")
    with pytest.raises(ValueError, match="Unsupported gipformer_variant"):
        HybridTranscriptEngine(vi_asr_backend="gipformer", gipformer_variant="invalid")


def test_hybrid_engine_vi_routes_to_gipformer_lowercase_visobert_and_beep_spans() -> None:
    engine = HybridTranscriptEngine(
        device="cpu",
        whisper_device="cuda",
        vi_asr_backend="gipformer",
        whisper_auto_detect_lang=False,
    )

    class _FailWhisper:
        def transcribe(self, *args: Any, **kwargs: Any) -> Any:
            raise AssertionError("Multilingual Whisper must not be called for VI when GipFormer is ready")

    gipformer_calls: list[dict[str, Any]] = []

    class _FakeGipFormer:
        def transcribe_chunk(
            self,
            audio_np: np.ndarray,
            *,
            chunk_start_sec: float,
            sample_rate: int = 16000,
        ) -> list[TranscriptSegment]:
            gipformer_calls.append(
                {
                    "len": int(audio_np.size),
                    "chunk_start_sec": chunk_start_sec,
                    "sample_rate": sample_rate,
                }
            )
            # Lowercased words matching what GipFormerAsrModel(lowercase=True) emits.
            words = (
                WordTimestamp(word="MÀY".lower(), start_sec=chunk_start_sec + 0.5, end_sec=chunk_start_sec + 0.75),
                WordTimestamp(word="ĐỊT".lower(), start_sec=chunk_start_sec + 0.9, end_sec=chunk_start_sec + 1.15),
                WordTimestamp(word="MẸ".lower(), start_sec=chunk_start_sec + 1.2, end_sec=chunk_start_sec + 1.45),
            )
            return [
                TranscriptSegment(
                    text=" ".join(w.word for w in words),
                    start_sec=words[0].start_sec,
                    end_sec=words[-1].end_sec,
                    words=words,
                )
            ]

    visobert_inputs: list[list[str]] = []

    def _fake_score_vi(texts: list[str]) -> list[float]:
        visobert_inputs.append(list(texts))
        return [0.92 for _ in texts]

    engine._whisper = _FailWhisper()
    engine._gipformer_vi = _FakeGipFormer()
    engine._whisper_vi_device = "cpu"
    engine._vi_ready = True
    engine._score_vi_sync = _fake_score_vi  # type: ignore[method-assign]

    assert engine.vi_asr_ready is True
    assert engine.uses_gpu_for_lang("vi", audio_lang_source="metadata") is False
    assert engine.uses_gpu_for_lang("en", audio_lang_source="metadata") is True

    pcm = np.full(16000 * 4, 0.05, dtype=np.float32).tobytes()
    out = engine._infer_chunk_sync(
        pcm,
        chunk_start_sec=10.0,
        chunk_end_sec=14.0,
        audio_lang="vi",
        audio_lang_source="metadata",
    )

    assert len(gipformer_calls) == 1
    assert gipformer_calls[0]["chunk_start_sec"] == pytest.approx(10.0)
    assert gipformer_calls[0]["sample_rate"] == 16000
    assert visobert_inputs == [["mày địt mẹ"]]
    assert out.language == "vi"
    assert out.action is ActionType.SOFT_INTERVENTION
    assert out.toxic_prob == pytest.approx(0.92)
    assert len(out.beep_spans) >= 1
    assert all(sp.mode is BeepMode.BEEP for sp in out.beep_spans)
    assert all(10.0 <= sp.start_sec < sp.end_sec <= 14.0 for sp in out.beep_spans)


def test_hybrid_engine_en_routes_to_whisper_not_gipformer() -> None:
    engine = HybridTranscriptEngine(
        device="cpu",
        whisper_device="cuda",
        vi_asr_backend="gipformer",
        whisper_auto_detect_lang=False,
    )

    class _FailGipFormer:
        def transcribe_chunk(self, *args: Any, **kwargs: Any) -> Any:
            raise AssertionError("GipFormer must not be called for EN audio")

    whisper_calls: list[str | None] = []

    class _FakeWhisper:
        def transcribe(self, audio_np: np.ndarray, **kwargs: Any) -> tuple[list[Any], Any]:
            whisper_calls.append(kwargs.get("language"))
            seg = SimpleNamespace(
                text="hello world",
                start=0.0,
                end=1.0,
                no_speech_prob=0.0,
                avg_logprob=-0.2,
                compression_ratio=1.0,
                seek=0,
                words=[
                    SimpleNamespace(word="hello", start=0.0, end=0.4),
                    SimpleNamespace(word=" world", start=0.5, end=0.9),
                ],
            )
            info = SimpleNamespace(language="en", language_probability=0.99)
            return [seg], info

    en_inputs: list[list[str]] = []

    def _fake_score_en(texts: list[str]) -> list[float]:
        en_inputs.append(list(texts))
        return [0.05 for _ in texts]

    engine._whisper = _FakeWhisper()
    engine._gipformer_vi = _FailGipFormer()
    engine._en_ready = True
    engine._score_en_sync = _fake_score_en  # type: ignore[method-assign]

    pcm = np.full(16000 * 2, 0.05, dtype=np.float32).tobytes()
    out = engine._infer_chunk_sync(
        pcm,
        chunk_start_sec=0.0,
        chunk_end_sec=2.0,
        audio_lang="en",
        audio_lang_source="metadata",
    )

    assert whisper_calls == ["en"]
    assert en_inputs == [["hello world"]]
    assert out.language == "en"
    assert out.action is ActionType.ALLOW
    assert out.beep_spans == ()


def test_gipformer_load_from_local_model_dir_skips_snapshot_download(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    onnx_dir = tmp_path / "onnx-int8"
    onnx_dir.mkdir(parents=True)
    for fname in ("tokens.txt", "encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx"):
        (onnx_dir / fname).write_bytes(b"stub")

    captured: dict[str, Any] = {}

    class _FakeOfflineRecognizer:
        @staticmethod
        def from_transducer(**kwargs: Any) -> object:
            captured.update(kwargs)
            return object()

    fake_sherpa = types.SimpleNamespace(OfflineRecognizer=_FakeOfflineRecognizer)
    monkeypatch.setitem(sys.modules, "sherpa_onnx", fake_sherpa)

    def _fail_snapshot_download(*args: Any, **kwargs: Any) -> str:
        raise AssertionError("snapshot_download must not be called when local model_dir exists")

    fake_hf = types.SimpleNamespace(snapshot_download=_fail_snapshot_download)
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hf)

    # Works both with parent dir containing onnx-int8/ and directly with onnx-int8/.
    model_parent = GipFormerAsrModel(variant="int8", model_dir=tmp_path, num_threads=2)
    model_parent.load()
    assert Path(captured["tokens"]) == onnx_dir / "tokens.txt"
    assert Path(captured["encoder"]) == onnx_dir / "encoder.int8.onnx"
    assert captured["num_threads"] == 2

    captured.clear()
    model_direct = GipFormerAsrModel(variant="int8", model_dir=onnx_dir, num_threads=3)
    model_direct.load()
    assert Path(captured["tokens"]) == onnx_dir / "tokens.txt"
    assert Path(captured["decoder"]) == onnx_dir / "decoder.int8.onnx"
    assert Path(captured["joiner"]) == onnx_dir / "joiner.int8.onnx"
    assert captured["num_threads"] == 3

    # Also supports the actual HF onnx-int8/ filenames without `.int8` infix.
    plain_dir = tmp_path / "plain" / "onnx-int8"
    plain_dir.mkdir(parents=True)
    for fname in ("tokens.txt", "encoder.onnx", "decoder.onnx", "joiner.onnx"):
        (plain_dir / fname).write_bytes(b"stub")
    captured.clear()
    model_plain = GipFormerAsrModel(variant="int8", model_dir=plain_dir, num_threads=2)
    model_plain.load()
    assert Path(captured["tokens"]) == plain_dir / "tokens.txt"
    assert Path(captured["encoder"]) == plain_dir / "encoder.onnx"
    assert Path(captured["decoder"]) == plain_dir / "decoder.onnx"
    assert Path(captured["joiner"]) == plain_dir / "joiner.onnx"


def test_gipformer_load_missing_local_model_dir_raises_file_not_found(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_sherpa = types.SimpleNamespace(OfflineRecognizer=object)
    monkeypatch.setitem(sys.modules, "sherpa_onnx", fake_sherpa)

    def _fail_snapshot_download(*args: Any, **kwargs: Any) -> str:
        raise AssertionError("snapshot_download must not be called when model_dir is explicitly set")

    fake_hf = types.SimpleNamespace(snapshot_download=_fail_snapshot_download)
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hf)

    missing_dir = tmp_path / "does-not-exist"
    model = GipFormerAsrModel(variant="int8", model_dir=missing_dir)
    with pytest.raises(FileNotFoundError, match="GipFormer model_dir not found"):
        model.load()


def test_hybrid_engine_load_gipformer_success_and_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import hashlib

    import childsafe_api.adapters.gipformer_asr as gipformer_mod

    # Minimal stubs for faster_whisper, transformers, onnxruntime, and a dummy SHA-verified ONNX file.
    class _FakeWhisperModel:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def transcribe(self, *args: Any, **kwargs: Any) -> tuple[list[Any], Any]:
            return [], SimpleNamespace(language="en", language_probability=1.0)

    class _FakeTokenizer:
        @classmethod
        def from_pretrained(cls, *args: Any, **kwargs: Any) -> _FakeTokenizer:
            return cls()

    class _FakeOrtSession:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

    class _FakeSessionOptions:
        intra_op_num_threads: int = 1
        inter_op_num_threads: int = 1
        enable_mem_pattern: bool = False

    monkeypatch.setitem(
        sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=_FakeWhisperModel)
    )
    monkeypatch.setitem(
        sys.modules, "transformers", types.SimpleNamespace(AutoTokenizer=_FakeTokenizer)
    )
    monkeypatch.setitem(
        sys.modules,
        "onnxruntime",
        types.SimpleNamespace(
            InferenceSession=_FakeOrtSession,
            SessionOptions=_FakeSessionOptions,
        ),
    )

    onnx_file = tmp_path / "model.onnx"
    onnx_bytes = b"dummy-onnx"
    onnx_file.write_bytes(onnx_bytes)
    (tmp_path / "tokenizer.json").write_text("{}", encoding="utf-8")
    onnx_sha = hashlib.sha256(onnx_bytes).hexdigest()

    # 1. Success path
    init_kwargs: dict[str, Any] = {}

    class _GoodGipFormer:
        def __init__(self, **kwargs: Any) -> None:
            init_kwargs.update(kwargs)

        def load(self) -> None:
            pass

    monkeypatch.setattr(gipformer_mod, "GipFormerAsrModel", _GoodGipFormer)
    engine_ok = HybridTranscriptEngine(
        device="cpu",
        whisper_device="cuda",
        vi_asr_backend="gipformer",
        gipformer_variant="int8",
        gipformer_model_dir=str(tmp_path),
        roberta_onnx_path=str(onnx_file),
        roberta_onnx_sha256=onnx_sha,
        whisper_auto_detect_lang=False,
    )
    engine_ok.load()
    assert engine_ok.vi_asr_ready is True
    assert engine_ok._gipformer_vi is not None
    assert engine_ok._whisper_vi is None
    assert engine_ok.uses_gpu_for_lang("vi", audio_lang_source="metadata") is False
    assert init_kwargs["variant"] == "int8"
    assert init_kwargs["model_dir"] == str(tmp_path)

    # 2. Failure path -> falls back cleanly to multilingual Whisper
    class _BrokenGipFormer:
        def __init__(self, **kwargs: Any) -> None:
            pass

        def load(self) -> None:
            raise RuntimeError("boom loading gipformer")

    monkeypatch.setattr(gipformer_mod, "GipFormerAsrModel", _BrokenGipFormer)
    engine_fb = HybridTranscriptEngine(
        device="cpu",
        whisper_device="cuda",
        vi_asr_backend="gipformer",
        gipformer_model_dir=str(tmp_path),
        roberta_onnx_path=str(onnx_file),
        roberta_onnx_sha256=onnx_sha,
        whisper_auto_detect_lang=False,
    )
    engine_fb.load()
    assert engine_fb.vi_asr_ready is False
    assert engine_fb._gipformer_vi is None
    assert engine_fb._whisper_vi is None
    assert engine_fb.uses_gpu_for_lang("vi", audio_lang_source="metadata") is True
