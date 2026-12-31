"""Sherpa-ONNX GipFormer-RS ASR adapter for Vietnamese speech recognition.

All heavy dependencies (`sherpa_onnx`, `huggingface_hub`, `numpy`) are imported
lazily inside `load()` / `transcribe_chunk()` so importing this module and
running unit tests on `tokens_to_word_timestamps()` stays lightweight.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from childsafe_api.adapters.transcript_engine import (
    TranscriptSegment,
    WordTimestamp,
)

if TYPE_CHECKING:
    import numpy as np

DEFAULT_GIPFORMER_MODEL_ID = "bkai-foundation-models/bkai-gipformer-rs"
DEFAULT_GIPFORMER_REVISION = "130795a0ec4410b7b88c248db27506dd73e3971e"

_BOUNDARY_CHARS: tuple[str, ...] = (" ", "\u2581")
_SILENCE_PEAK_THRESHOLD = 1e-4
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")


def tokens_to_word_timestamps(
    tokens: Sequence[str],
    timestamps: Sequence[float],
    *,
    chunk_start_sec: float,
    chunk_duration_sec: float,
    emission_delay_sec: float = 0.0,
    min_word_span_sec: float = 0.25,
    lowercase: bool = True,
) -> tuple[WordTimestamp, ...]:
    """Merge BPE/SentencePiece subword tokens into word-level timestamps.

    Tokens beginning with ASCII space (`' '`) or SentencePiece marker (`'▁'`,
    U+2581) start a new word. The first non-empty token always opens a word even
    when it lacks a boundary prefix. Empty or whitespace/boundary-only tokens
    are skipped while still flagging a boundary for the next token.
    """
    n = min(len(tokens), len(timestamps))
    if n == 0:
        return ()

    grouped: list[tuple[str, float, float]] = []
    cur_parts: list[str] = []
    cur_first_ts: float = 0.0
    cur_last_ts: float = 0.0
    pending_boundary = True

    for idx in range(n):
        raw = str(tokens[idx])
        if not raw:
            continue

        starts_word = raw.startswith(_BOUNDARY_CHARS)
        piece = raw.lstrip(" \u2581").strip()
        if not piece:
            if starts_word:
                pending_boundary = True
            continue

        ts = float(timestamps[idx])
        if not math.isfinite(ts):
            continue
        if not cur_parts or starts_word or pending_boundary:
            if cur_parts:
                grouped.append(("".join(cur_parts), cur_first_ts, cur_last_ts))
            cur_parts = [piece]
            cur_first_ts = ts
            cur_last_ts = ts
        else:
            cur_parts.append(piece)
            cur_last_ts = ts
        pending_boundary = False

    if cur_parts:
        grouped.append(("".join(cur_parts), cur_first_ts, cur_last_ts))

    if not grouped:
        return ()

    delay = max(0.0, float(emission_delay_sec))
    min_span = max(0.0, float(min_word_span_sec))
    dur = max(0.0, float(chunk_duration_sec))
    chunk_start = float(chunk_start_sec)
    chunk_end = chunk_start + dur

    words: list[WordTimestamp] = []
    for idx, (word_text, first_ts, last_ts) in enumerate(grouped):
        start_sec = chunk_start + max(0.0, first_ts - delay)
        if dur > 0.0:
            start_sec = min(max(start_sec, chunk_start), chunk_end)

        natural_end = chunk_start + max(0.0, last_ts - delay) + min_span
        if idx + 1 < len(grouped):
            next_start = chunk_start + max(0.0, grouped[idx + 1][1] - delay)
            candidate_end = min(next_start, natural_end)
        else:
            candidate_end = natural_end

        end_sec = max(candidate_end, start_sec + min_span)
        if dur > 0.0:
            end_sec = min(max(end_sec, chunk_start), chunk_end)
            if start_sec > end_sec:
                start_sec = end_sec

        if lowercase:
            word_text = word_text.lower()
        words.append(
            WordTimestamp(
                word=word_text,
                start_sec=round(start_sec, 4),
                end_sec=round(end_sec, 4),
            )
        )
    return tuple(words)


def _resolve_model_file(model_dir: Path, candidates: Sequence[str]) -> str:
    for name in candidates:
        path = model_dir / name
        if path.is_file():
            return str(path)
    raise FileNotFoundError(
        f"Missing required GipFormer ONNX artifact in {model_dir}; tried {list(candidates)}"
    )


class GipFormerAsrModel:
    """Offline transducer wrapper around `bkai-foundation-models/bkai-gipformer-rs`."""

    def __init__(
        self,
        *,
        variant: Literal["int8", "fp32"] = "int8",
        model_id: str = DEFAULT_GIPFORMER_MODEL_ID,
        revision: str = DEFAULT_GIPFORMER_REVISION,
        model_dir: str | Path | None = None,
        num_threads: int = 4,
        beam_size: int = 4,
        emission_delay_sec: float = 0.0,
    ) -> None:
        if variant not in ("int8", "fp32"):
            raise ValueError(f"Unsupported GipFormer variant: {variant!r}; expected 'int8' or 'fp32'")
        if not _HEX40_RE.fullmatch(revision):
            raise ValueError(
                f"GipFormer revision must be a pinned 40-char lowercase hex SHA, got {revision!r}"
            )
        self.variant: Literal["int8", "fp32"] = variant
        self.model_id = model_id
        self.revision = revision
        self._model_dir: Path | None = (
            Path(model_dir) if model_dir is not None and str(model_dir).strip() else None
        )
        self.num_threads = max(1, int(num_threads))
        self.beam_size = max(1, int(beam_size))
        self.emission_delay_sec = max(0.0, float(emission_delay_sec))
        self._recognizer: Any = None

    def load(self) -> None:
        """Load local baked ONNX artifacts or download pinned HF artifacts."""
        import sherpa_onnx  # type: ignore[import-not-found]

        subdir = "onnx-int8" if self.variant == "int8" else "onnx"
        if self._model_dir is not None:
            if not self._model_dir.is_dir():
                raise FileNotFoundError(f"GipFormer model_dir not found: {self._model_dir}")
            if (self._model_dir / "tokens.txt").is_file():
                model_dir = self._model_dir
            elif (self._model_dir / subdir).is_dir():
                model_dir = self._model_dir / subdir
            else:
                model_dir = self._model_dir
        else:
            from huggingface_hub import snapshot_download  # type: ignore[import-not-found]

            local_dir = snapshot_download(
                repo_id=self.model_id,
                revision=self.revision,
                allow_patterns=[f"{subdir}/*"],
            )
            model_dir = Path(local_dir) / subdir
        tokens_path = _resolve_model_file(model_dir, ("tokens.txt",))
        if self.variant == "int8":
            encoder_path = _resolve_model_file(model_dir, ("encoder.int8.onnx", "encoder.onnx"))
            decoder_path = _resolve_model_file(model_dir, ("decoder.int8.onnx", "decoder.onnx"))
            joiner_path = _resolve_model_file(model_dir, ("joiner.int8.onnx", "joiner.onnx"))
        else:
            encoder_path = _resolve_model_file(model_dir, ("encoder.onnx",))
            decoder_path = _resolve_model_file(model_dir, ("decoder.onnx",))
            joiner_path = _resolve_model_file(model_dir, ("joiner.onnx",))

        # Leave model_type="" so sherpa-onnx auto-detects without emitting
        # "Invalid model_type: zipformer2" warnings.
        self._recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            tokens=tokens_path,
            encoder=encoder_path,
            decoder=decoder_path,
            joiner=joiner_path,
            num_threads=self.num_threads,
            sample_rate=16000,
            feature_dim=80,
            decoding_method="modified_beam_search",
            max_active_paths=self.beam_size,
            model_type="",
        )

    def transcribe_chunk(
        self,
        audio_np: np.ndarray,
        *,
        chunk_start_sec: float,
        sample_rate: int = 16000,
    ) -> list[TranscriptSegment]:
        """Decode one float32 mono PCM chunk into a single TranscriptSegment.

        Applies a silence/finiteness guard because GipFormer emits hallucinated
        tokens (e.g. `'À'`) on all-zero waveforms.
        """
        if self._recognizer is None:
            raise RuntimeError("GipFormerAsrModel.load() must be called before transcribe_chunk()")
        if sample_rate <= 0:
            raise ValueError(f"sample_rate must be positive, got {sample_rate!r}")

        import numpy as np

        arr = np.asarray(audio_np, dtype=np.float32).reshape(-1)
        if arr.size == 0 or not bool(np.all(np.isfinite(arr))):
            return []
        if float(np.max(np.abs(arr))) < _SILENCE_PEAK_THRESHOLD:
            return []

        stream = self._recognizer.create_stream()
        stream.accept_waveform(int(sample_rate), arr)
        self._recognizer.decode_stream(stream)

        result = stream.result
        tokens = list(getattr(result, "tokens", ()) or ())
        timestamps = list(getattr(result, "timestamps", ()) or ())
        if not tokens or not timestamps:
            return []

        chunk_duration_sec = arr.size / float(sample_rate)
        words = tokens_to_word_timestamps(
            tokens,
            timestamps,
            chunk_start_sec=chunk_start_sec,
            chunk_duration_sec=chunk_duration_sec,
            emission_delay_sec=self.emission_delay_sec,
        )
        if not words:
            return []

        text = " ".join(w.word for w in words).strip()
        return [
            TranscriptSegment(
                text=text,
                start_sec=words[0].start_sec,
                end_sec=words[-1].end_sec,
                no_speech_prob=0.0,
                avg_logprob=0.0,
                compression_ratio=1.0,
                words=words,
            )
        ]
