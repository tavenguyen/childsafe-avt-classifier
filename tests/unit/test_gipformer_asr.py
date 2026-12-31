"""Unit tests for GipFormer-RS ASR adapter (zero network, zero model download)."""

from __future__ import annotations

import re

import numpy as np
import pytest

from childsafe_api.adapters.gipformer_asr import (
    DEFAULT_GIPFORMER_MODEL_ID,
    DEFAULT_GIPFORMER_REVISION,
    GipFormerAsrModel,
    tokens_to_word_timestamps,
)
from childsafe_api.adapters.transcript_engine import (
    _STRICT_LEXICON_MATCHER,
    LexiconMatcher,
    build_beep_spans,
    split_words_into_sentences,
)


def test_default_constants_pinned() -> None:
    assert DEFAULT_GIPFORMER_MODEL_ID == "bkai-foundation-models/bkai-gipformer-rs"
    assert re.fullmatch(r"[0-9a-f]{40}", DEFAULT_GIPFORMER_REVISION)


def test_tokens_to_word_timestamps_space_and_sp_prefix_vietnamese() -> None:
    # Mix of no-prefix first token, ASCII space prefix, SentencePiece '▁' prefix,
    # Vietnamese subwords with diacritics, and empty/boundary-only tokens.
    tokens = ["M", "ày", " ", " đ", "ịt", "▁m", "ẹ", " ", "▁", "▁r", "ồi"]
    timestamps = [0.20, 0.28, 0.40, 0.52, 0.60, 0.90, 0.98, 1.10, 1.20, 1.32, 1.40]

    words = tokens_to_word_timestamps(
        tokens,
        timestamps,
        chunk_start_sec=60.0,
        chunk_duration_sec=8.0,
        emission_delay_sec=0.0,
        min_word_span_sec=0.25,
    )

    assert [w.word for w in words] == ["mày", "địt", "mẹ", "rồi"]
    assert words[0].start_sec == pytest.approx(60.20)
    assert words[0].end_sec == pytest.approx(60.52)
    assert words[1].start_sec == pytest.approx(60.52)
    assert words[1].end_sec == pytest.approx(60.85)
    assert words[2].start_sec == pytest.approx(60.90)
    assert words[2].end_sec == pytest.approx(61.23)
    assert words[3].start_sec == pytest.approx(61.32)
    assert words[3].end_sec == pytest.approx(61.65)


def test_tokens_to_word_timestamps_emission_delay_and_clamp() -> None:
    tokens = [" chào", " bạn"]
    timestamps = [0.10, 7.90]

    words = tokens_to_word_timestamps(
        tokens,
        timestamps,
        chunk_start_sec=10.0,
        chunk_duration_sec=8.0,
        emission_delay_sec=0.25,
        min_word_span_sec=0.25,
    )

    assert len(words) == 2
    # 0.10 - 0.25 clamps to 0.0 relative -> 10.0
    assert words[0].start_sec == pytest.approx(10.0)
    assert words[0].end_sec >= words[0].start_sec + 0.25
    # 7.90 - 0.25 = 7.65 -> 17.65; +0.25 = 17.90 <= 18.0
    assert words[1].start_sec == pytest.approx(17.65)
    assert words[1].end_sec == pytest.approx(17.90)
    assert all(10.0 <= w.start_sec <= w.end_sec <= 18.0 for w in words)


def test_tokens_to_word_timestamps_clamps_end_to_chunk_end() -> None:
    tokens = [" cuối"]
    timestamps = [7.95]

    words = tokens_to_word_timestamps(
        tokens,
        timestamps,
        chunk_start_sec=12.0,
        chunk_duration_sec=8.0,
        min_word_span_sec=0.25,
    )

    assert len(words) == 1
    assert words[0].start_sec == pytest.approx(19.95)
    assert words[0].end_sec == pytest.approx(20.0)


def test_pipeline_compatibility_with_sentence_split_and_strict_beep_spans() -> None:
    tokens = [" ơi", " đ", "ịt", " m", "ẹ", " m", "ày"]
    timestamps = [1.00, 1.40, 1.48, 1.80, 1.88, 2.20, 2.28]

    words = tokens_to_word_timestamps(
        tokens,
        timestamps,
        chunk_start_sec=60.0,
        chunk_duration_sec=8.0,
    )
    sentences = split_words_into_sentences(words)
    assert len(sentences) == 1
    matcher = LexiconMatcher.default("vi")
    spans, max_tox, action = build_beep_spans(
        sentences,
        [0.0] * len(sentences),
        matcher,
        own_start=60.0,
        own_end=68.0,
        strict_matcher=_STRICT_LEXICON_MATCHER,
    )
    assert max_tox == 0.0
    assert action.value == "SOFT_INTERVENTION"
    assert len(spans) >= 1
    assert spans[0].start_sec <= 61.40
    assert spans[0].end_sec == pytest.approx(61.73)
    assert any(s.start_sec <= 61.80 <= s.end_sec for s in spans)


def test_tokens_to_word_timestamps_lowercases_uppercase_gipformer_output() -> None:
    tokens = [" ", "ĐIÊN", " ", "MẸ", " ", "MÀY"]
    timestamps = [0.20, 0.28, 0.60, 0.68, 1.00, 1.08]

    words_lower = tokens_to_word_timestamps(
        tokens,
        timestamps,
        chunk_start_sec=0.0,
        chunk_duration_sec=8.0,
    )
    assert [w.word for w in words_lower] == ["điên", "mẹ", "mày"]

    words_raw = tokens_to_word_timestamps(
        tokens,
        timestamps,
        chunk_start_sec=0.0,
        chunk_duration_sec=8.0,
        lowercase=False,
    )
    assert [w.word for w in words_raw] == ["ĐIÊN", "MẸ", "MÀY"]


def test_long_silence_not_swallowed_and_splits_sentences() -> None:
    tokens = [" chào", " bạn"]
    timestamps = [1.0, 4.0]

    words = tokens_to_word_timestamps(
        tokens,
        timestamps,
        chunk_start_sec=0.0,
        chunk_duration_sec=8.0,
        min_word_span_sec=0.25,
    )

    assert len(words) == 2
    assert words[0].start_sec == pytest.approx(1.0)
    assert words[0].end_sec == pytest.approx(1.25)
    assert words[1].start_sec == pytest.approx(4.0)
    assert words[1].end_sec == pytest.approx(4.25)

    sentences = split_words_into_sentences(words, gap_sec=0.5)
    assert len(sentences) == 2
    assert [s.text for s in sentences] == ["chào", "bạn"]


def test_tokens_to_word_timestamps_skips_nonfinite_timestamp() -> None:
    tokens = [" tốt", " lỗi", " xong"]
    timestamps = [1.0, float("nan"), 1.5]

    words = tokens_to_word_timestamps(
        tokens,
        timestamps,
        chunk_start_sec=0.0,
        chunk_duration_sec=8.0,
    )
    assert [w.word for w in words] == ["tốt", "xong"]


def test_silence_and_nan_inf_guard_returns_empty() -> None:
    model = GipFormerAsrModel(variant="int8")

    class _FailRecognizer:
        def create_stream(self) -> object:
            raise AssertionError("Recognizer must not be called on silence/NaN/Inf/empty audio")

    model._recognizer = _FailRecognizer()

    assert model.transcribe_chunk(np.array([], dtype=np.float32), chunk_start_sec=0.0) == []
    assert model.transcribe_chunk(np.zeros(16000, dtype=np.float32), chunk_start_sec=0.0) == []
    assert model.transcribe_chunk(np.full(16000, 5e-5, dtype=np.float32), chunk_start_sec=0.0) == []
    nan_audio = np.zeros(16000, dtype=np.float32)
    nan_audio[10] = np.nan
    assert model.transcribe_chunk(nan_audio, chunk_start_sec=0.0) == []
    pos_inf_audio = np.full(16000, 0.1, dtype=np.float32)
    pos_inf_audio[5] = np.inf
    assert model.transcribe_chunk(pos_inf_audio, chunk_start_sec=0.0) == []
    neg_inf_audio = np.full(16000, 0.1, dtype=np.float32)
    neg_inf_audio[5] = -np.inf
    assert model.transcribe_chunk(neg_inf_audio, chunk_start_sec=0.0) == []


def test_transcribe_chunk_happy_path_fake_recognizer() -> None:
    class _FakeResult:
        tokens = [" đ", "ịt", " m", "ẹ"]
        timestamps = [0.40, 0.48, 0.80, 0.88]

    class _FakeStream:
        def __init__(self) -> None:
            self.accepted_sr: int | None = None
            self.accepted_len: int = 0
            self.result = _FakeResult()

        def accept_waveform(self, sample_rate: int, samples: np.ndarray) -> None:
            self.accepted_sr = sample_rate
            self.accepted_len = int(samples.size)

    class _FakeRecognizer:
        def __init__(self) -> None:
            self.stream = _FakeStream()
            self.decoded = False

        def create_stream(self) -> _FakeStream:
            return self.stream

        def decode_stream(self, stream: _FakeStream) -> None:
            assert stream is self.stream
            self.decoded = True

    model = GipFormerAsrModel(variant="int8")
    fake = _FakeRecognizer()
    model._recognizer = fake

    audio = np.full(16000, 0.05, dtype=np.float32)
    segments = model.transcribe_chunk(audio, chunk_start_sec=10.0, sample_rate=16000)

    assert fake.decoded is True
    assert fake.stream.accepted_sr == 16000
    assert fake.stream.accepted_len == 16000
    assert len(segments) == 1
    assert segments[0].text == "địt mẹ"
    assert [w.word for w in segments[0].words] == ["địt", "mẹ"]
    assert segments[0].start_sec == pytest.approx(10.40)


def test_model_validation_guards() -> None:
    with pytest.raises(ValueError, match="Unsupported GipFormer variant"):
        GipFormerAsrModel(variant="fp16")  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="40-char lowercase hex SHA"):
        GipFormerAsrModel(revision="main")

    model = GipFormerAsrModel(variant="int8")
    with pytest.raises(RuntimeError, match="load\\(\\) must be called"):
        model.transcribe_chunk(np.full(100, 0.1, dtype=np.float32), chunk_start_sec=0.0)

    model._recognizer = object()
    with pytest.raises(ValueError, match="sample_rate must be positive"):
        model.transcribe_chunk(
            np.full(100, 0.1, dtype=np.float32),
            chunk_start_sec=0.0,
            sample_rate=0,
        )
