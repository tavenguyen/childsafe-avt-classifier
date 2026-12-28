"""Integration & parity tests for AV engine causal inference and Transcript T1-T6 guards."""

from __future__ import annotations

import hashlib
import json
import math
import struct
import sys
import threading
import types
from pathlib import Path

import pytest
from scripts.export_roberta_onnx import verify_label_order_sanity

from childsafe_api.adapters.av_engine import forward_causal_with_start_pos
from childsafe_api.adapters.transcript_engine import (
    _STRICT_LEXICON_MATCHER,
    _VI_SOFT_PHONETIC_MATCHER,
    DEFAULT_STICKY_LANG_MAX_VIDEOS,
    DEFAULT_VAD_MIN_SILENCE_MS,
    DEFAULT_VAD_MIN_SPEECH_MS,
    DEFAULT_VAD_SPEECH_PAD_MS,
    DEFAULT_VAD_THRESHOLD,
    DEFAULT_VI_LEXICON_PATH,
    DEFAULT_VI_SOFT_PHONETIC_THRESHOLD,
    DEFAULT_VI_TOXIC_MUTE_THRESHOLD,
    DEFAULT_WHISPER_MAX_DECODE_SEC_CPU,
    DEFAULT_WHISPER_MAX_DECODE_SEC_CUDA,
    HybridTranscriptEngine,
    LexiconMatcher,
    SentenceGroup,
    TranscriptSegment,
    WordTimestamp,
    _build_ort_session_options,
    _collect_bounded_segments,
    _compute_max_new_tokens,
    _merge_subword_timestamps,
    _scan_strict_cross_boundary,
    _should_use_vad_filter,
    _softmax_prob_toxic,
    build_beep_spans,
    clip_spans_to_range,
    filter_hallucinated_segments,
    split_words_into_sentences,
    verify_file_sha256,
)
from childsafe_api.domain.models import ActionType, BeepMode, BeepSpanDomain
from childsafe_api.services.transcript_orchestrator import _TR_VERSION

REPO_ROOT = Path(__file__).resolve().parents[2]
RUN_DIR = REPO_ROOT / "runs" / "causal_fusion_v3"
MODEL_CONFIG_PATH = RUN_DIR / "model_config.json"
MODEL_FP16_PATH = RUN_DIR / "model_fp16.safetensors"


def _load_real_causal_model() -> tuple[object, object]:
    import torch
    from safetensors.torch import load_file as safetensors_load_file
    from scripts.training.causal_fusion_model import CausalMultimodalClassifier, ModelConfig

    cfg_dict = json.loads(MODEL_CONFIG_PATH.read_text(encoding="utf-8"))
    cfg = ModelConfig(**cfg_dict)
    model = CausalMultimodalClassifier(cfg)
    state_dict = safetensors_load_file(str(MODEL_FP16_PATH), device="cpu")
    model.load_state_dict(state_dict, strict=True)
    return model.to(device="cpu", dtype=torch.float32).eval(), cfg


# ----------------------------------------------------------------------
# AV Engine parity tests on real causal_fusion_v3 safetensors weights
# ----------------------------------------------------------------------
@pytest.mark.skipif(not MODEL_FP16_PATH.is_file(), reason="causal_fusion_v3 weights not present")
@pytest.mark.parametrize("k", [1, 3, 5, 7])
def test_av_engine_right_padding_matches_full_sequence(k: int) -> None:
    import torch

    model, cfg = _load_real_causal_model()
    torch.manual_seed(42)
    full_len = 8
    v_dyn = torch.randn((1, full_len, 768), dtype=torch.float32)
    v_stat = torch.randn((1, full_len, 768), dtype=torch.float32)
    audio = torch.randn((1, full_len, 768), dtype=torch.float32)
    seq_mask_full = torch.ones((1, full_len), dtype=torch.bool)
    aud_valid_full = torch.ones((1, full_len), dtype=torch.bool)

    with torch.inference_mode():
        logits_full = forward_causal_with_start_pos(
            model,
            v_dyn,
            v_stat,
            audio,
            seq_mask_full,
            aud_valid_full,
            start_pos=0,
            max_history=8,
            min_context_len=8,
        )
        logits_prefix = forward_causal_with_start_pos(
            model,
            v_dyn[:, :k, :],
            v_stat[:, :k, :],
            audio[:, :k, :],
            torch.ones((1, k), dtype=torch.bool),
            torch.ones((1, k), dtype=torch.bool),
            start_pos=0,
            max_history=8,
            min_context_len=8,
        )

    assert cfg is not None
    max_diff = float((logits_full[:, :k, :] - logits_prefix).abs().max().item())
    assert max_diff < 1e-4, f"Right-pad parity failed for k={k}: max_diff={max_diff:.6f}"


@pytest.mark.skipif(not MODEL_FP16_PATH.is_file(), reason="causal_fusion_v3 weights not present")
def test_av_engine_start_pos_reduces_error_at_t_ge_30() -> None:
    import torch

    model, _ = _load_real_causal_model()
    torch.manual_seed(7)
    total_len = 40
    t_idx = 35
    max_history = 8
    start_pos = t_idx - (max_history - 1)  # 28

    v_dyn = torch.randn((1, total_len, 768), dtype=torch.float32)
    v_stat = torch.randn((1, total_len, 768), dtype=torch.float32)
    audio = torch.randn((1, total_len, 768), dtype=torch.float32)
    seq_mask_full = torch.ones((1, total_len), dtype=torch.bool)
    aud_valid_full = torch.ones((1, total_len), dtype=torch.bool)

    with torch.inference_mode():
        logits_full = forward_causal_with_start_pos(
            model,
            v_dyn,
            v_stat,
            audio,
            seq_mask_full,
            aud_valid_full,
            start_pos=0,
            max_history=max_history,
            min_context_len=max_history,
        )
        ref = logits_full[0, t_idx, :]

        # Relative PE (start_pos=0) drifts significantly at t >= 30.
        logits_rel = forward_causal_with_start_pos(
            model,
            v_dyn[:, start_pos : t_idx + 1, :],
            v_stat[:, start_pos : t_idx + 1, :],
            audio[:, start_pos : t_idx + 1, :],
            torch.ones((1, max_history), dtype=torch.bool),
            torch.ones((1, max_history), dtype=torch.bool),
            start_pos=0,
            max_history=max_history,
            min_context_len=max_history,
        )[0, -1, :]

        # Offset PE (start_pos=28) without extra conv warmup stays < 0.6.
        logits_offset = forward_causal_with_start_pos(
            model,
            v_dyn[:, start_pos : t_idx + 1, :],
            v_stat[:, start_pos : t_idx + 1, :],
            audio[:, start_pos : t_idx + 1, :],
            torch.ones((1, max_history), dtype=torch.bool),
            torch.ones((1, max_history), dtype=torch.bool),
            start_pos=start_pos,
            max_history=max_history,
            min_context_len=max_history,
        )[0, -1, :]

        # With conv_warmup_len=4 extra leading tokens, error drops below 1e-4.
        warmup = 4
        w_start = start_pos - warmup
        logits_warmup = forward_causal_with_start_pos(
            model,
            v_dyn[:, w_start : t_idx + 1, :],
            v_stat[:, w_start : t_idx + 1, :],
            audio[:, w_start : t_idx + 1, :],
            torch.ones((1, max_history + warmup), dtype=torch.bool),
            torch.ones((1, max_history + warmup), dtype=torch.bool),
            start_pos=w_start,
            max_history=max_history,
            min_context_len=max_history,
            conv_warmup_len=warmup,
        )[0, -1, :]

    err_rel = float((ref - logits_rel).abs().max().item())
    err_offset = float((ref - logits_offset).abs().max().item())
    err_warmup = float((ref - logits_warmup).abs().max().item())

    assert err_offset < err_rel, f"Expected offset err ({err_offset}) < relative err ({err_rel})"
    assert err_offset < 0.6, f"Expected offset err < 0.6, got {err_offset:.6f}"
    assert err_warmup < 1e-4, f"Expected warmup err < 1e-4, got {err_warmup:.6f}"


# ----------------------------------------------------------------------
# Transcript Engine pure T1-T6 tests (no heavy ML imports)
# ----------------------------------------------------------------------
def test_t1_lexicon_matcher_exact_leet_masked_vi_and_scunthorpe() -> None:
    en_matcher = LexiconMatcher.default("en")
    assert en_matcher.matches_word("fuck")
    assert en_matcher.matches_word("sh1t")
    assert en_matcher.matches_word("f***")
    assert en_matcher.matches_word("s**t")
    assert en_matcher.matches_word("b!tch")
    assert en_matcher.matches_text("you are a \uff46\uff55\uff43\uff4b idiot")  # fullwidth Unicode

    # Scunthorpe guard: benign words containing profane substrings must NOT match.
    for safe_word in ("class", "assassin", "cocktail", "document", "butter"):
        assert not en_matcher.matches_word(safe_word), f"False positive on {safe_word!r}"

    # Vietnamese lexicon file check.
    assert DEFAULT_VI_LEXICON_PATH.is_file()
    vi_matcher = LexiconMatcher.default("vi")
    assert vi_matcher.matches_text("do ngu si")
    assert vi_matcher.matches_text("dit me")
    assert not vi_matcher.matches_word("class")


def test_t2_clip_spans_to_range() -> None:
    spans = [
        BeepSpanDomain(start_sec=0.5, end_sec=3.0, mode=BeepMode.BEEP, word="raw1"),
        BeepSpanDomain(start_sec=7.5, end_sec=9.5, mode=BeepMode.SILENT_MUTE, word="raw2"),
        BeepSpanDomain(start_sec=10.0, end_sec=12.0, mode=BeepMode.BEEP, word="outside_after"),
        BeepSpanDomain(start_sec=0.0, end_sec=1.0, mode=BeepMode.BEEP, word="outside_before"),
    ]
    clipped = clip_spans_to_range(spans, own_start=2.0, own_end=8.0)
    assert len(clipped) == 2
    assert (clipped[0].start_sec, clipped[0].end_sec) == (2.0, 3.0)
    assert clipped[0].mode is BeepMode.BEEP
    assert clipped[0].word == "[REDACTED]"
    assert (clipped[1].start_sec, clipped[1].end_sec) == (7.5, 8.0)
    assert clipped[1].mode is BeepMode.SILENT_MUTE
    assert clipped[1].word == "[REDACTED]"


def test_t3_filter_hallucinated_segments() -> None:
    segments = [
        TranscriptSegment(text="Thank you for watching.", start_sec=0.0, end_sec=1.5, no_speech_prob=0.1),
        TranscriptSegment(text="Please subscribe!", start_sec=1.5, end_sec=2.5, no_speech_prob=0.1),
        TranscriptSegment(text="Normal speech here", start_sec=2.5, end_sec=4.0, no_speech_prob=0.9),
        TranscriptSegment(text="We are playing outside today", start_sec=4.0, end_sec=6.0, no_speech_prob=0.1),
    ]
    kept = filter_hallucinated_segments(segments)
    assert [s.text for s in kept] == ["We are playing outside today"]


def test_t4_split_words_into_sentences_on_gap() -> None:
    words = [
        WordTimestamp("Hello", 0.0, 0.4),
        WordTimestamp("world", 0.5, 0.9),
        WordTimestamp("Next", 1.6, 1.9),  # gap = 0.7 > 0.5
        WordTimestamp("sentence", 2.0, 2.5),
    ]
    groups = split_words_into_sentences(words, gap_sec=0.5)
    assert len(groups) == 2
    assert groups[0].text == "Hello world"
    assert (groups[0].start_sec, groups[0].end_sec) == (0.0, 0.9)
    assert groups[1].text == "Next sentence"
    assert (groups[1].start_sec, groups[1].end_sec) == (1.6, 2.5)


def test_t5_verify_file_sha256(tmp_path: Path) -> None:
    artifact = tmp_path / "model.onnx"
    payload = b"childsafe-onnx-bytes"
    artifact.write_bytes(payload)
    expected = hashlib.sha256(payload).hexdigest()

    assert verify_file_sha256(artifact, expected) is True
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        verify_file_sha256(artifact, "0" * 64)


def test_t6_build_beep_spans_beep_mute_and_allow() -> None:
    matcher = LexiconMatcher(["fuck", "shit"])
    words_beep = (
        WordTimestamp("you", 2.0, 2.3),
        WordTimestamp("fuck", 2.4, 2.8),
    )
    sent_beep = SentenceGroup(text="you fuck", start_sec=2.0, end_sec=2.8, words=words_beep)
    spans_b, max_p_b, action_b = build_beep_spans(
        [sent_beep],
        [0.85],
        matcher,
        own_start=0.0,
        own_end=8.0,
    )
    assert action_b is ActionType.SOFT_INTERVENTION
    assert max_p_b == pytest.approx(0.85)
    assert len(spans_b) == 1
    assert spans_b[0].mode is BeepMode.BEEP
    assert spans_b[0].word == "[REDACTED]"

    # Implicit toxicity without lexicon match >= toxic_mute_threshold -> SILENT_MUTE (DD-16).
    words_mute = (
        WordTimestamp("go", 3.0, 3.2),
        WordTimestamp("away", 3.3, 3.7),
    )
    sent_mute = SentenceGroup(text="go away", start_sec=3.0, end_sec=3.7, words=words_mute)
    spans_m, _, action_m = build_beep_spans(
        [sent_mute],
        [0.8],
        matcher,
        own_start=0.0,
        own_end=8.0,
        toxic_mute_threshold=0.7,
    )
    assert action_m is ActionType.SOFT_INTERVENTION
    assert len(spans_m) == 1
    assert spans_m[0].mode is BeepMode.SILENT_MUTE
    assert spans_m[0].word == "[REDACTED]"

    # Below threshold -> empty list / ALLOW.
    spans_low, _, action_low = build_beep_spans(
        [sent_mute],
        [0.2],
        matcher,
        own_start=0.0,
        own_end=8.0,
        toxic_mute_threshold=0.7,
    )
    assert action_low is ActionType.ALLOW
    assert spans_low == ()


# ----------------------------------------------------------------------
# Vietnamese Transcript unit & dual-language routing tests (0 GPU/network)
# ----------------------------------------------------------------------
def _make_nonzero_pcm(num_samples: int = 1600, amplitude: float = 0.25) -> bytes:
    """Create deterministic float32 PCM bytes above the silence gate."""
    samples = [amplitude if idx % 2 == 0 else -amplitude for idx in range(num_samples)]
    return struct.pack(f"<{num_samples}f", *samples)


class _FakeWhisper:
    """Minimal faster-whisper stub recording kwargs and returning scripted outputs."""

    def __init__(self, responses: list[tuple[list[object], object]]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, object]] = []

    def transcribe(self, audio: object, **kwargs: object) -> tuple[list[object], object]:
        assert audio is not None
        self.calls.append(dict(kwargs))
        if not self._responses:
            raise AssertionError("Unexpected extra call to _FakeWhisper.transcribe")
        return self._responses.pop(0)


def _make_segment(
    text: str,
    words: list[tuple[str, float, float]],
    *,
    start: float = 0.0,
    end: float = 2.0,
    no_speech_prob: float = 0.05,
    avg_logprob: float = -0.2,
) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        text=text,
        start=start,
        end=end,
        no_speech_prob=no_speech_prob,
        avg_logprob=avg_logprob,
        words=[types.SimpleNamespace(word=w, start=s, end=e) for w, s, e in words],
    )


def _make_info(language: str, language_probability: float) -> types.SimpleNamespace:
    return types.SimpleNamespace(language=language, language_probability=language_probability)


def test_softmax_prob_toxic_2class_and_3class() -> None:
    # 2-class [neutral, toxic]
    logits_2 = [0.2, 1.8]
    exp_0, exp_1 = math.exp(0.2 - 1.8), math.exp(0.0)
    expected_2 = exp_1 / (exp_0 + exp_1)
    assert _softmax_prob_toxic(logits_2) == pytest.approx(expected_2, rel=1e-6)

    # 3-class [CLEAN, OFFENSIVE, HATE] -> P(OFFENSIVE) + P(HATE)
    logits_3 = [0.0, 1.0, 2.0]
    exps_3 = [math.exp(v - 2.0) for v in logits_3]
    expected_3 = (exps_3[1] + exps_3[2]) / sum(exps_3)
    assert _softmax_prob_toxic(logits_3) == pytest.approx(expected_3, rel=1e-6)
    assert _softmax_prob_toxic([5.0, -5.0, -5.0]) < 1e-3


def test_t1_vi_lexicon_diacritics_teencode_masked_whisper_and_scunthorpe() -> None:
    assert DEFAULT_VI_LEXICON_PATH.is_file()
    vi_matcher = LexiconMatcher.default("vi")

    # Full-diacritic Vietnamese phrases
    for phrase in ("địt mẹ", "vãi lồn", "khốn nạn", "mất dạy", "óc chó"):
        assert vi_matcher.matches_text(phrase), f"Expected VI match for {phrase!r}"

    # Vetted teencode & masked forms with đ
    for term in ("vcl", "đkm", "dm", "đ*t", "l*n"):
        assert vi_matcher.matches_word(term), f"Expected VI match for {term!r}"

    # Real faster-whisper token format (leading space / trailing punctuation)
    whisper_words = (
        WordTimestamp(" khốn", 1.0, 1.3),
        WordTimestamp(" nạn!", 1.3, 1.7),
        WordTimestamp(" fuck!", 1.8, 2.2),
    )
    assert vi_matcher.find_matched_indices([w.word for w in whisper_words]) == {0, 1, 2}

    sentence = SentenceGroup(
        text="khốn nạn! fuck!",
        start_sec=1.0,
        end_sec=2.2,
        words=whisper_words,
    )
    spans, _, action = build_beep_spans(
        [sentence],
        [0.9],
        vi_matcher,
        own_start=0.0,
        own_end=5.0,
    )
    assert action is ActionType.SOFT_INTERVENTION
    assert len(spans) == 3
    assert all(sp.mode is BeepMode.BEEP and sp.word == "[REDACTED]" for sp in spans)

    # Internal `! -> i` leetspeak substitution must remain active
    assert vi_matcher.matches_word("b!tch")
    assert vi_matcher.matches_word("sh!t")

    # Scunthorpe VI guard: single-word and multi-word benign traps -> 0 false positives
    safe_vi_phrases = (
        "các bạn ơi",
        "buổi sáng vui vẻ",
        "lớn rồi",
        "đủ rồi",
        "dù sao đi nữa",
        "cắt giấy thủ công",
        "vài cái bánh",
        "bờ vai",
        "con bưởi",
        "bộ máy tính mới",
        "ba mấy tuổi rồi",
        "con chờ mẹ ở nhà",
        "dì mẹ em đi chợ",
    )
    for safe_phrase in safe_vi_phrases:
        assert not vi_matcher.matches_text(safe_phrase), (
            f"False positive on benign VI phrase {safe_phrase!r}"
        )


def test_t3_vi_filter_hallucinated_segments_and_conflict3_guard() -> None:
    segments = [
        TranscriptSegment(
            text="Hãy subscribe cho kênh Ghiền Mì Gõ để không bỏ lỡ video",
            start_sec=0.0,
            end_sec=2.5,
            no_speech_prob=0.1,
        ),
        TranscriptSegment(
            text="Cảm ơn các bạn đã theo dõi video này nhé",
            start_sec=2.5,
            end_sec=4.5,
            no_speech_prob=0.1,
        ),
        TranscriptSegment(
            text="Hôm nay cả nhà mình đi công viên chơi rất vui",
            start_sec=4.5,
            end_sec=6.5,
            no_speech_prob=0.1,
        ),
        # Conflict #3 guard: unambiguous profanity + boilerplate substring MUST be kept
        TranscriptSegment(
            text="Đồ khốn nạn, cảm ơn các bạn đã theo dõi",
            start_sec=6.5,
            end_sec=8.5,
            no_speech_prob=0.1,
        ),
    ]
    kept = filter_hallucinated_segments(segments)
    assert [seg.text for seg in kept] == [
        "Hôm nay cả nhà mình đi công viên chơi rất vui",
        "Đồ khốn nạn, cảm ơn các bạn đã theo dõi",
    ]


def test_t6_vi_build_beep_spans_beep_mute_and_threshold() -> None:
    vi_matcher = LexiconMatcher.default("vi")

    sent_profane = SentenceGroup(
        text="Đồ khốn nạn",
        start_sec=1.0,
        end_sec=2.0,
        words=(
            WordTimestamp("Đồ", 1.0, 1.2),
            WordTimestamp(" khốn", 1.2, 1.6),
            WordTimestamp(" nạn", 1.6, 2.0),
        ),
    )
    spans_b, _, action_b = build_beep_spans(
        [sent_profane],
        [0.85],
        vi_matcher,
        own_start=0.0,
        own_end=5.0,
        toxic_mute_threshold=DEFAULT_VI_TOXIC_MUTE_THRESHOLD,
    )
    assert action_b is ActionType.SOFT_INTERVENTION
    assert len(spans_b) == 2
    assert all(sp.mode is BeepMode.BEEP and sp.word == "[REDACTED]" for sp in spans_b)

    sent_implicit = SentenceGroup(
        text="Cút đi cho khuất mắt tao",
        start_sec=2.0,
        end_sec=3.5,
        words=(
            WordTimestamp("Cút", 2.0, 2.3),
            WordTimestamp("đi", 2.3, 2.5),
            WordTimestamp("cho", 2.5, 2.8),
            WordTimestamp("khuất", 2.8, 3.1),
            WordTimestamp("mắt", 3.1, 3.3),
            WordTimestamp("tao", 3.3, 3.5),
        ),
    )
    spans_m, max_p_m, action_m = build_beep_spans(
        [sent_implicit],
        [0.88],
        vi_matcher,
        own_start=0.0,
        own_end=5.0,
        toxic_mute_threshold=0.8,
    )
    assert action_m is ActionType.SOFT_INTERVENTION
    assert max_p_m == pytest.approx(0.88)
    assert len(spans_m) == 1
    assert spans_m[0].mode is BeepMode.SILENT_MUTE
    assert spans_m[0].word == "[REDACTED]"

    spans_allow, max_p_a, action_allow = build_beep_spans(
        [sent_implicit],
        [0.75],
        vi_matcher,
        own_start=0.0,
        own_end=5.0,
        toxic_mute_threshold=0.8,
    )
    assert action_allow is ActionType.ALLOW
    assert max_p_a == pytest.approx(0.75)
    assert spans_allow == ()


def test_dual_language_routing_vi_not_ready_and_low_confidence_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pcm = _make_nonzero_pcm()

    # 1. detected_lang="en" (0.95) calls _score_en_sync and NOT _score_vi_sync
    engine_en = HybridTranscriptEngine(device="cpu")
    engine_en._en_ready = True
    engine_en._vi_ready = True
    engine_en._whisper = _FakeWhisper(
        [
            (
                [_make_segment("hello world", [("hello", 0.1, 0.4), (" world", 0.4, 0.8)])],
                _make_info("en", 0.95),
            )
        ]
    )
    calls_en: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(
        engine_en, "_score_en_sync", lambda texts: calls_en.append(("en", list(texts))) or [0.1]
    )
    monkeypatch.setattr(
        engine_en, "_score_vi_sync", lambda texts: calls_en.append(("vi", list(texts))) or [0.9]
    )
    out_en = engine_en._infer_chunk_sync(pcm, 0.0, 2.0)
    assert out_en.language == "en"
    assert calls_en == [("en", ["hello world"])]

    # 2. detected_lang="vi" (0.95, vi_ready=True) calls _score_vi_sync with mute threshold 0.8
    engine_vi = HybridTranscriptEngine(device="cpu", vi_toxic_mute_threshold=0.8)
    engine_vi._en_ready = True
    engine_vi._vi_ready = True
    engine_vi._whisper = _FakeWhisper(
        [
            (
                [_make_segment("cút đi ngay", [("cút", 0.1, 0.4), (" đi", 0.4, 0.6), (" ngay", 0.6, 0.9)])],
                _make_info("vi", 0.95),
            ),
            (
                [_make_segment("cút đi ngay", [("cút", 0.1, 0.4), (" đi", 0.4, 0.6), (" ngay", 0.6, 0.9)])],
                _make_info("vi", 0.95),
            ),
        ]
    )
    vi_scores = iter([[0.75], [0.85]])
    calls_vi: list[str] = []
    monkeypatch.setattr(
        engine_vi, "_score_en_sync", lambda texts: pytest.fail("EN scorer must not be called for VI")
    )
    monkeypatch.setattr(
        engine_vi,
        "_score_vi_sync",
        lambda texts: calls_vi.extend(texts) or next(vi_scores),
    )
    out_vi_low = engine_vi._infer_chunk_sync(pcm, 0.0, 2.0)
    out_vi_high = engine_vi._infer_chunk_sync(pcm, 2.0, 4.0)
    assert out_vi_low.action is ActionType.ALLOW
    assert out_vi_high.action is ActionType.SOFT_INTERVENTION
    assert out_vi_high.beep_spans[0].mode is BeepMode.SILENT_MUTE
    assert len(calls_vi) == 2

    # 3. detected_lang="vi" (vi_ready=False): no crash, no EN scorer, no Silent Mute, Beeps unambiguous
    engine_vi_off = HybridTranscriptEngine(device="cpu")
    engine_vi_off._en_ready = True
    engine_vi_off._vi_ready = False
    engine_vi_off._whisper = _FakeWhisper(
        [
            (
                [
                    _make_segment(
                        "địt mẹ vcl",
                        [("địt", 0.1, 0.4), (" mẹ", 0.4, 0.7), (" vcl", 0.8, 1.1)],
                    )
                ],
                _make_info("vi", 0.95),
            )
        ]
    )
    monkeypatch.setattr(
        engine_vi_off,
        "_score_en_sync",
        lambda texts: pytest.fail("EN scorer must not be called when vi_ready=False"),
    )
    out_vi_off = engine_vi_off._infer_chunk_sync(pcm, 0.0, 2.0)
    assert out_vi_off.action is ActionType.SOFT_INTERVENTION
    assert out_vi_off.beep_spans
    assert all(sp.mode is BeepMode.BEEP for sp in out_vi_off.beep_spans)
    assert out_vi_off.toxic_prob == pytest.approx(0.0)

    # 4. Unsupported lang ("ja") or low confidence (0.35): skips both classifiers,
    #    no Silent Mute, Beeps unambiguous ("fuck", "vcl"), ignores benign ambiguous ("con chó", "hell")
    engine_fb = HybridTranscriptEngine(device="cpu")
    engine_fb._en_ready = True
    engine_fb._vi_ready = True
    engine_fb._whisper = _FakeWhisper(
        [
            (
                [
                    _make_segment(
                        "fuck vcl hell",
                        [("fuck", 0.1, 0.4), (" vcl", 0.5, 0.8), (" hell", 0.9, 1.2)],
                    )
                ],
                _make_info("ja", 0.92),
            ),
            (
                [
                    _make_segment(
                        "con chó đang chạy hell",
                        [
                            ("con", 0.1, 0.3),
                            (" chó", 0.3, 0.5),
                            (" đang", 0.5, 0.7),
                            (" chạy", 0.7, 0.9),
                            (" hell", 1.0, 1.2),
                        ],
                    )
                ],
                _make_info("vi", 0.35),
            ),
        ]
    )
    monkeypatch.setattr(
        engine_fb, "_score_en_sync", lambda texts: pytest.fail("EN scorer must be skipped")
    )
    monkeypatch.setattr(
        engine_fb, "_score_vi_sync", lambda texts: pytest.fail("VI scorer must be skipped")
    )
    out_ja = engine_fb._infer_chunk_sync(pcm, 0.0, 2.0)
    assert out_ja.action is ActionType.SOFT_INTERVENTION
    assert len(out_ja.beep_spans) == 2
    assert all(sp.mode is BeepMode.BEEP for sp in out_ja.beep_spans)
    assert out_ja.beep_spans[0].start_sec == pytest.approx(0.1)
    assert out_ja.beep_spans[1].start_sec == pytest.approx(0.5)

    out_low_conf = engine_fb._infer_chunk_sync(pcm, 2.0, 4.0)
    assert out_low_conf.action is ActionType.ALLOW
    assert out_low_conf.beep_spans == ()


def test_sticky_language_cache_consensus_reset_and_thread_safety(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pcm = _make_nonzero_pcm()
    whisper = _FakeWhisper(
        [
            # Chunk 1: clean EN (0.92) -> pending EN (1), NOT locked yet
            (
                [_make_segment("hello friend", [("hello", 0.1, 0.4), (" friend", 0.4, 0.8)])],
                _make_info("en", 0.92),
            ),
            # Chunk 2: hallucinated VI (0.95) -> clean_segments == 0, must NOT vote
            (
                [
                    _make_segment(
                        "Cảm ơn các bạn đã theo dõi",
                        [("Cảm", 0.1, 0.3), (" ơn", 0.3, 0.5)],
                    )
                ],
                _make_info("vi", 0.95),
            ),
            # Chunk 3: clean VI (0.91) -> pending VI (1)
            (
                [_make_segment("xin chào bạn", [("xin", 0.1, 0.3), (" chào", 0.3, 0.6), (" bạn", 0.6, 0.9)])],
                _make_info("vi", 0.91),
            ),
            # Chunk 4: clean VI (0.88) -> 2nd consecutive clean VI -> LOCKS "vi"
            (
                [_make_segment("hôm nay trời đẹp", [("hôm", 0.1, 0.3), (" nay", 0.3, 0.5), (" trời", 0.5, 0.7), (" đẹp", 0.7, 0.9)])],
                _make_info("vi", 0.88),
            ),
            # Chunk 5: sticky "vi" with avg_logprob=-1.95 and >=6 words -> streak=1, NOT reset yet
            (
                [
                    _make_segment(
                        "nhiễu quá rồi không nghe rõ nữa",
                        [
                            ("nhiễu", 0.1, 0.2),
                            (" quá", 0.2, 0.3),
                            (" rồi", 0.3, 0.4),
                            (" không", 0.4, 0.5),
                            (" nghe", 0.5, 0.6),
                            (" rõ", 0.6, 0.7),
                            (" nữa", 0.7, 0.8),
                        ],
                        avg_logprob=-1.95,
                    )
                ],
                _make_info("vi", 0.99),
            ),
            # Chunk 6: 2nd consecutive low-logprob (>=6 words) -> resets sticky
            (
                [
                    _make_segment(
                        "vẫn nhiễu quá rồi không nghe được",
                        [
                            ("vẫn", 0.1, 0.2),
                            (" nhiễu", 0.2, 0.3),
                            (" quá", 0.3, 0.4),
                            (" rồi", 0.4, 0.5),
                            (" không", 0.5, 0.6),
                            (" nghe", 0.6, 0.7),
                            (" được", 0.7, 0.8),
                        ],
                        avg_logprob=-1.95,
                    )
                ],
                _make_info("vi", 0.99),
            ),
            # Chunk 7: sticky was reset -> language=None
            (
                [_make_segment("hello again", [("hello", 0.1, 0.4), (" again", 0.4, 0.8)])],
                _make_info("en", 0.90),
            ),
        ]
    )

    engine = HybridTranscriptEngine(device="cpu", whisper_auto_detect_lang=True)
    engine._whisper = whisper
    engine._en_ready = True
    engine._vi_ready = True
    monkeypatch.setattr(engine, "_score_en_sync", lambda texts: [0.05] * len(texts))
    monkeypatch.setattr(engine, "_score_vi_sync", lambda texts: [0.05] * len(texts))

    vid = "vid-sticky-1"
    for idx in range(7):
        engine._infer_chunk_sync(pcm, float(idx * 2), float(idx * 2 + 2), video_id=vid)

    assert [c["language"] for c in whisper.calls] == [None, None, None, None, "vi", "vi", None]
    for call in whisper.calls:
        assert call["beam_size"] == 1
        assert call["best_of"] == 1
        assert call["condition_on_previous_text"] is False

    # Thread safety and max=512 boundedness
    errors: list[Exception] = []

    def _worker(worker_id: int) -> None:
        try:
            for j in range(120):
                key = f"video-{worker_id}-{j}"
                engine._record_lang_observation(key, "vi", 0.95, True)
                engine._record_lang_observation(key, "vi", 0.95, True)
                _ = engine._get_sticky_lang(key)
        except Exception as exc:  # pragma: no cover - test assertion
            errors.append(exc)

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    assert len(engine._sticky_langs) <= DEFAULT_STICKY_LANG_MAX_VIDEOS


def test_load_fail_closed_visobert_sha256_and_ort_options(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    en_onnx = tmp_path / "en_model.onnx"
    en_onnx.write_bytes(b"fake-en-onnx-bytes")
    en_sha = hashlib.sha256(b"fake-en-onnx-bytes").hexdigest()

    vi_onnx = tmp_path / "vi_model.onnx"
    vi_onnx.write_bytes(b"fake-vi-onnx-bytes")

    class _FakeSessionOptions:
        def __init__(self) -> None:
            self.intra_op_num_threads = 0
            self.inter_op_num_threads = 0
            self.enable_mem_pattern = False

    fake_ort = types.SimpleNamespace(
        SessionOptions=_FakeSessionOptions,
        InferenceSession=lambda *args, **kwargs: types.SimpleNamespace(args=args, kwargs=kwargs),
    )
    fake_faster_whisper = types.SimpleNamespace(
        WhisperModel=lambda *args, **kwargs: types.SimpleNamespace(args=args, kwargs=kwargs),
    )
    fake_transformers = types.SimpleNamespace(
        AutoTokenizer=types.SimpleNamespace(
            from_pretrained=lambda *args, **kwargs: types.SimpleNamespace()
        )
    )
    monkeypatch.setitem(sys.modules, "onnxruntime", fake_ort)
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_faster_whisper)
    monkeypatch.setitem(sys.modules, "transformers", fake_transformers)

    # _build_ort_session_options(2, 1)
    opts = _build_ort_session_options(2, 1)
    assert opts.intra_op_num_threads == 2
    assert opts.inter_op_num_threads == 1
    assert opts.enable_mem_pattern is True

    # Missing SHA-256 for visobert_onnx_path must fail closed
    engine_missing = HybridTranscriptEngine(
        device="cpu",
        roberta_onnx_path=str(en_onnx),
        roberta_onnx_sha256=en_sha,
        visobert_onnx_path=str(vi_onnx),
        visobert_onnx_sha256="",
    )
    with pytest.raises(ValueError, match="expected_sha256"):
        engine_missing.load()

    # Wrong SHA-256 for visobert_onnx_path must fail closed
    engine_wrong = HybridTranscriptEngine(
        device="cpu",
        roberta_onnx_path=str(en_onnx),
        roberta_onnx_sha256=en_sha,
        visobert_onnx_path=str(vi_onnx),
        visobert_onnx_sha256="f" * 64,
    )
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        engine_wrong.load()


def test_verify_label_order_sanity_and_tr_version() -> None:
    mean_clean, mean_toxic = verify_label_order_sanity([0.05, 0.1], [0.9, 0.85])
    assert mean_clean == pytest.approx(0.075)
    assert mean_toxic == pytest.approx(0.875)

    with pytest.raises(RuntimeError, match="Label order sanity check failed"):
        verify_label_order_sanity([0.9], [0.1])

    assert _TR_VERSION == "tr_v7"


def test_split_words_into_sentences_punctuation_and_max_words() -> None:
    punct_words = [
        WordTimestamp("Hello.", 0.0, 0.2),
        WordTimestamp("Wait!", 0.3, 0.5),
        WordTimestamp("Really?", 0.6, 0.8),
        WordTimestamp("Yes", 0.9, 1.1),
    ]
    punct_groups = split_words_into_sentences(punct_words, gap_sec=0.5)
    assert [g.text for g in punct_groups] == ["Hello.", "Wait!", "Really?", "Yes"]

    # 30-word rapid-fire monologue with zero silence gap and overlap_words=2 -> 12, 12, 10
    rapid_words = [
        WordTimestamp(f"w{i}", round(i * 0.1, 2), round((i + 1) * 0.1, 2)) for i in range(30)
    ]
    rapid_groups = split_words_into_sentences(rapid_words, gap_sec=0.5, max_words=12)
    assert [len(g.words) for g in rapid_groups] == [12, 12, 10]
    assert [w.word for w in rapid_groups[1].words[:2]] == ["w10", "w11"]
    assert [w.word for w in rapid_groups[2].words[:2]] == ["w20", "w21"]


def test_build_beep_spans_strict_bypass_vs_contextual_terms() -> None:
    vi_matcher = LexiconMatcher.default("vi")
    sent_strict = SentenceGroup(
        text="fuck vãi cả lồn",
        start_sec=0.0,
        end_sec=2.0,
        words=(
            WordTimestamp("fuck", 0.0, 0.4),
            WordTimestamp(" vãi", 0.5, 0.9),
            WordTimestamp(" cả", 0.9, 1.2),
            WordTimestamp(" lồn", 1.2, 1.7),
        ),
    )
    spans_s, _, action_s = build_beep_spans(
        [sent_strict],
        [0.05],
        vi_matcher,
        own_start=0.0,
        own_end=5.0,
    )
    assert action_s is ActionType.SOFT_INTERVENTION
    assert len(spans_s) == 4
    assert all(sp.mode is BeepMode.BEEP for sp in spans_s)

    # Contextual terms like "vãi" / "ngu" stay unflagged when toxic_prob < beep threshold.
    sent_ctx = SentenceGroup(
        text="vãi thật ngu quá",
        start_sec=0.0,
        end_sec=2.0,
        words=(
            WordTimestamp("vãi", 0.0, 0.4),
            WordTimestamp(" thật", 0.4, 0.8),
            WordTimestamp(" ngu", 0.9, 1.3),
            WordTimestamp(" quá", 1.3, 1.7),
        ),
    )
    spans_c, _, action_c = build_beep_spans(
        [sent_ctx],
        [0.10],
        vi_matcher,
        own_start=0.0,
        own_end=5.0,
    )
    assert action_c is ActionType.ALLOW
    assert spans_c == ()


def test_filter_hallucinated_segments_keeps_profane_rap_chorus() -> None:
    segments = [
        TranscriptSegment(
            text="địt mẹ địt mẹ địt mẹ địt mẹ địt mẹ",
            start_sec=0.0,
            end_sec=3.0,
            no_speech_prob=0.1,
        ),
        TranscriptSegment(
            text="la la la la la la la la la la",
            start_sec=3.0,
            end_sec=6.0,
            no_speech_prob=0.1,
        ),
    ]
    kept = filter_hallucinated_segments(segments)
    assert [s.text for s in kept] == ["địt mẹ địt mẹ địt mẹ địt mẹ địt mẹ"]


def test_metadata_lang_hint_escape_hatch() -> None:
    engine = HybridTranscriptEngine(device="cpu", whisper_auto_detect_lang=True)
    vid = "vid-meta-1"

    # < 6 words MUST NEVER reject a metadata hint even with very low avg_logprob.
    for _ in range(5):
        triggered = engine._update_lang_escape_hatch(
            vid,
            mean_logprob=-3.5,
            word_count=5,
            sticky_lang=None,
            hint_allowed=True,
            audio_lang_source="metadata",
            normalized_lang="vi",
        )
        assert triggered is False
        assert not engine._is_hint_rejected(vid, "vi")

    # 3 consecutive chunks with >= 6 words and avg_logprob < -2.0 reject the metadata hint.
    assert (
        engine._update_lang_escape_hatch(
            vid,
            mean_logprob=-2.1,
            word_count=6,
            sticky_lang=None,
            hint_allowed=True,
            audio_lang_source="metadata",
            normalized_lang="vi",
        )
        is False
    )
    assert (
        engine._update_lang_escape_hatch(
            vid,
            mean_logprob=-2.2,
            word_count=8,
            sticky_lang=None,
            hint_allowed=True,
            audio_lang_source="metadata",
            normalized_lang="vi",
        )
        is False
    )
    assert not engine._is_hint_rejected(vid, "vi")

    assert (
        engine._update_lang_escape_hatch(
            vid,
            mean_logprob=-2.5,
            word_count=6,
            sticky_lang=None,
            hint_allowed=True,
            audio_lang_source="metadata",
            normalized_lang="vi",
        )
        is True
    )
    assert engine._is_hint_rejected(vid, "vi")


def test_dual_asr_routing_and_vad_parameters(monkeypatch: pytest.MonkeyPatch) -> None:
    pcm = _make_nonzero_pcm()
    whisper_multi = _FakeWhisper(
        [
            (
                [_make_segment("hello world", [("hello", 0.1, 0.4), (" world", 0.4, 0.8)])],
                _make_info("en", 0.95),
            ),
            (
                [_make_segment("auto detect", [("auto", 0.1, 0.4), (" detect", 0.4, 0.8)])],
                _make_info("en", 0.91),
            ),
        ]
    )
    whisper_vi = _FakeWhisper(
        [
            (
                [_make_segment("xin chào bạn", [("xin", 0.1, 0.3), (" chào", 0.3, 0.6), (" bạn", 0.6, 0.9)])],
                _make_info("vi", 0.99),
            )
        ]
    )

    engine = HybridTranscriptEngine(device="cpu", whisper_auto_detect_lang=True)
    engine._whisper = whisper_multi
    engine._whisper_vi = whisper_vi
    engine._en_ready = True
    engine._vi_ready = True
    assert engine.vi_asr_ready is True

    monkeypatch.setattr(engine, "_score_en_sync", lambda texts: [0.05] * len(texts))
    monkeypatch.setattr(engine, "_score_vi_sync", lambda texts: [0.05] * len(texts))

    expected_vad = {
        "threshold": DEFAULT_VAD_THRESHOLD,
        "min_silence_duration_ms": DEFAULT_VAD_MIN_SILENCE_MS,
        "speech_pad_ms": DEFAULT_VAD_SPEECH_PAD_MS,
        "min_speech_duration_ms": DEFAULT_VAD_MIN_SPEECH_MS,
    }
    assert expected_vad["threshold"] == pytest.approx(0.20)
    assert expected_vad["speech_pad_ms"] == 500
    assert expected_vad["min_speech_duration_ms"] == 120

    # 1. whisper_lang == "vi" (metadata hint) routes to _whisper_vi with updated VAD params
    out_vi = engine._infer_chunk_sync(
        pcm,
        0.0,
        2.0,
        audio_lang="vi",
        video_id="vid-dual-vi",
        audio_lang_source="metadata",
    )
    assert out_vi.language == "vi"
    assert len(whisper_vi.calls) == 1
    assert len(whisper_multi.calls) == 0
    assert whisper_vi.calls[0]["language"] == "vi"
    assert whisper_vi.calls[0]["vad_parameters"] == expected_vad

    # 2. audio_lang == "en" routes to _whisper (multilingual), never _whisper_vi
    out_en = engine._infer_chunk_sync(
        pcm,
        0.0,
        2.0,
        audio_lang="en",
        video_id="vid-dual-en",
        audio_lang_source="metadata",
    )
    assert out_en.language == "en"
    assert len(whisper_multi.calls) == 1
    assert len(whisper_vi.calls) == 1
    assert whisper_multi.calls[0]["language"] == "en"
    assert whisper_multi.calls[0]["vad_parameters"] == expected_vad

    # 3. audio_lang is None (auto-detect) routes to _whisper (multilingual)
    out_none = engine._infer_chunk_sync(
        pcm,
        0.0,
        2.0,
        audio_lang=None,
        video_id="vid-dual-none",
    )
    assert out_none.language == "en"
    assert len(whisper_multi.calls) == 2
    assert len(whisper_vi.calls) == 1
    assert whisper_multi.calls[1]["language"] is None
    assert whisper_multi.calls[1]["vad_parameters"] == expected_vad


def test_dual_asr_fallback_when_vi_asr_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    pcm = _make_nonzero_pcm()
    whisper_multi = _FakeWhisper(
        [
            (
                [_make_segment("xin chào bạn", [("xin", 0.1, 0.3), (" chào", 0.3, 0.6), (" bạn", 0.6, 0.9)])],
                _make_info("vi", 0.96),
            )
        ]
    )

    engine = HybridTranscriptEngine(device="cpu", whisper_auto_detect_lang=True)
    engine._whisper = whisper_multi
    engine._whisper_vi = None
    engine._en_ready = True
    engine._vi_ready = True
    assert engine.vi_asr_ready is False

    monkeypatch.setattr(engine, "_score_vi_sync", lambda texts: [0.05] * len(texts))

    out = engine._infer_chunk_sync(
        pcm,
        0.0,
        2.0,
        audio_lang="vi",
        video_id="vid-fallback-vi",
        audio_lang_source="metadata",
    )
    assert out.language == "vi"
    assert len(whisper_multi.calls) == 1
    assert whisper_multi.calls[0]["language"] == "vi"
    assert whisper_multi.calls[0]["vad_parameters"]["threshold"] == pytest.approx(0.20)
    assert whisper_multi.calls[0]["vad_parameters"]["speech_pad_ms"] == 500
    assert whisper_multi.calls[0]["vad_parameters"]["min_speech_duration_ms"] == 120


def test_load_vi_asr_local_dir_and_fail_open(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    en_onnx = tmp_path / "en_model.onnx"
    en_onnx.write_bytes(b"fake-en-onnx-bytes")
    en_sha = hashlib.sha256(b"fake-en-onnx-bytes").hexdigest()

    vi_asr_dir = tmp_path / "phowhisper-small-ct2"
    vi_asr_dir.mkdir()

    class _FakeSessionOptions:
        def __init__(self) -> None:
            self.intra_op_num_threads = 0
            self.inter_op_num_threads = 0
            self.enable_mem_pattern = False

    fake_ort = types.SimpleNamespace(
        SessionOptions=_FakeSessionOptions,
        InferenceSession=lambda *args, **kwargs: types.SimpleNamespace(args=args, kwargs=kwargs),
    )
    fake_transformers = types.SimpleNamespace(
        AutoTokenizer=types.SimpleNamespace(
            from_pretrained=lambda *args, **kwargs: types.SimpleNamespace()
        )
    )
    monkeypatch.setitem(sys.modules, "onnxruntime", fake_ort)
    monkeypatch.setitem(sys.modules, "transformers", fake_transformers)

    # 1. Baked local directory loads _whisper_vi without network calls
    loaded_targets: list[str] = []

    def _ok_whisper(target: str, **kwargs: object) -> object:
        loaded_targets.append(target)
        return types.SimpleNamespace(target=target, kwargs=kwargs)

    monkeypatch.setitem(
        sys.modules,
        "faster_whisper",
        types.SimpleNamespace(WhisperModel=_ok_whisper),
    )
    engine_ok = HybridTranscriptEngine(
        device="cpu",
        roberta_onnx_path=str(en_onnx),
        roberta_onnx_sha256=en_sha,
        vi_whisper_model=str(vi_asr_dir),
    )
    engine_ok.load()
    assert engine_ok.is_ready is True
    assert engine_ok.vi_asr_ready is True
    assert loaded_targets == ["small", str(vi_asr_dir)]

    # 2. Broken VI ASR artifact fails open to multilingual Whisper (never crashes)
    def _fail_on_vi(target: str, **kwargs: object) -> object:
        if target == str(vi_asr_dir):
            raise RuntimeError("corrupt ct2 weights")
        return types.SimpleNamespace(target=target, kwargs=kwargs)

    monkeypatch.setitem(
        sys.modules,
        "faster_whisper",
        types.SimpleNamespace(WhisperModel=_fail_on_vi),
    )
    engine_fail_open = HybridTranscriptEngine(
        device="cpu",
        roberta_onnx_path=str(en_onnx),
        roberta_onnx_sha256=en_sha,
        vi_whisper_model=str(vi_asr_dir),
    )
    engine_fail_open.load()
    assert engine_fail_open.is_ready is True
    assert engine_fail_open.vi_asr_ready is False


@pytest.mark.asyncio
async def test_priority_gpu_lock_av_preempts_whisper() -> None:
    import asyncio

    from childsafe_api.services.gpu_lock import PriorityGPULock

    lock = PriorityGPULock()
    order: list[str] = []
    holder_entered = asyncio.Event()
    release_holder = asyncio.Event()

    async def _holder() -> None:
        async with lock.acquire(priority=1):
            holder_entered.set()
            await release_holder.wait()

    async def _whisper() -> None:
        async with lock.acquire(priority=1):
            order.append("whisper")

    async def _av() -> None:
        async with lock.acquire(priority=0):
            order.append("av")

    async def _cancelled_waiter() -> None:
        async with lock.acquire(priority=0):
            order.append("cancelled")

    t_holder = asyncio.create_task(_holder())
    await holder_entered.wait()

    t_whisper = asyncio.create_task(_whisper())
    await asyncio.sleep(0)
    t_cancelled = asyncio.create_task(_cancelled_waiter())
    await asyncio.sleep(0)
    t_av = asyncio.create_task(_av())
    await asyncio.sleep(0)

    t_cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t_cancelled

    release_holder.set()
    await asyncio.gather(t_holder, t_whisper, t_av)

    assert order == ["av", "whisper"]
    assert lock.locked is False


def test_hybrid_transcript_engine_whisper_device_split_and_cpu_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    en_onnx = tmp_path / "en_model.onnx"
    en_onnx.write_bytes(b"fake-en-onnx-bytes")
    en_sha = hashlib.sha256(b"fake-en-onnx-bytes").hexdigest()

    class _FakeSessionOptions:
        def __init__(self) -> None:
            self.intra_op_num_threads = 0
            self.inter_op_num_threads = 0
            self.enable_mem_pattern = False

    fake_ort = types.SimpleNamespace(
        SessionOptions=_FakeSessionOptions,
        InferenceSession=lambda *args, **kwargs: types.SimpleNamespace(args=args, kwargs=kwargs),
    )
    fake_transformers = types.SimpleNamespace(
        AutoTokenizer=types.SimpleNamespace(
            from_pretrained=lambda *args, **kwargs: types.SimpleNamespace()
        )
    )
    whisper_calls: list[dict[str, object]] = []

    def _cuda_fail_then_cpu(target: str, **kwargs: object) -> object:
        whisper_calls.append({"target": target, **kwargs})
        if kwargs.get("device") == "cuda":
            raise RuntimeError("cuDNN library not found")
        return types.SimpleNamespace(target=target, kwargs=kwargs)

    monkeypatch.setitem(sys.modules, "onnxruntime", fake_ort)
    monkeypatch.setitem(sys.modules, "transformers", fake_transformers)
    monkeypatch.setitem(
        sys.modules,
        "faster_whisper",
        types.SimpleNamespace(WhisperModel=_cuda_fail_then_cpu),
    )

    vi_asr_dir = tmp_path / "phowhisper-small-ct2"
    vi_asr_dir.mkdir()

    engine = HybridTranscriptEngine(
        device="cpu",
        whisper_device="cuda",
        roberta_onnx_path=str(en_onnx),
        roberta_onnx_sha256=en_sha,
        vi_whisper_model=str(vi_asr_dir),
    )
    assert engine._device == "cpu"
    assert engine.whisper_device == "cuda"

    engine.load()
    assert engine.is_ready is True
    assert engine.en_ready is True
    assert engine.vi_asr_ready is True
    assert engine._device == "cpu"
    assert engine.whisper_device == "cpu"
    assert engine._onnx_session is not None
    assert engine._roberta_torch is None

    # First call tried CUDA and fell back to CPU; subsequent VI load went straight to CPU.
    assert whisper_calls[0]["device"] == "cuda"
    assert whisper_calls[0]["compute_type"] == "int8_float16"
    assert whisper_calls[1]["device"] == "cpu"
    assert whisper_calls[1]["compute_type"] == "int8"
    assert whisper_calls[2]["target"] == str(vi_asr_dir)
    assert whisper_calls[2]["device"] == "cpu"
    assert whisper_calls[2]["compute_type"] == "int8"


def test_s2_merge_subword_timestamps_and_keep_punctuation() -> None:
    raw = [
        WordTimestamp(" mother", 0.0, 0.2),
        WordTimestamp("fucker", 0.2, 0.5),
        WordTimestamp("!", 0.5, 0.6),
        WordTimestamp(" đ", 1.0, 1.2),
        WordTimestamp("ịt", 1.25, 1.45),
        WordTimestamp(" đị", 2.0, 2.2),
        WordTimestamp("t", 2.25, 2.45),
    ]
    merged = _merge_subword_timestamps(raw)
    assert [w.word for w in merged] == [" motherfucker", "!", " địt", " địt"]
    assert (merged[0].start_sec, merged[0].end_sec) == (0.0, 0.5)
    assert (merged[1].start_sec, merged[1].end_sec) == (0.5, 0.6)
    assert (merged[2].start_sec, merged[2].end_sec) == (1.0, 1.45)
    assert (merged[3].start_sec, merged[3].end_sec) == (2.0, 2.45)


def test_merge_subword_timestamps_does_not_glue_complete_vi_words() -> None:
    raw = [
        WordTimestamp("ơ", 0.0, 0.15),
        WordTimestamp("địt", 0.16, 0.40),
        WordTimestamp("mẹ", 0.41, 0.65),
        WordTimestamp("hoá", 0.66, 0.85),
        WordTimestamp("ra", 0.86, 1.05),
    ]
    merged = _merge_subword_timestamps(raw)
    assert [w.word for w in merged] == ["ơ", "địt", "mẹ", "hoá", "ra"]
    assert _STRICT_LEXICON_MATCHER.find_matched_indices([w.word for w in merged]) == {1, 2}


def test_build_beep_spans_deduplicates_overlap_words() -> None:
    vi_matcher = LexiconMatcher.default("vi")
    overlap_word_a = WordTimestamp("địt", 2.0, 2.3)
    overlap_word_b = WordTimestamp("mẹ", 2.31, 2.6)
    g1 = SentenceGroup(
        text="địt mẹ",
        start_sec=0.0,
        end_sec=2.6,
        words=(WordTimestamp("nói", 0.0, 0.3), overlap_word_a, overlap_word_b),
    )
    g2 = SentenceGroup(
        text="địt mẹ ơi",
        start_sec=2.0,
        end_sec=3.0,
        words=(overlap_word_a, overlap_word_b, WordTimestamp("ơi", 2.61, 3.0)),
    )
    spans, _, action = build_beep_spans(
        [g1, g2],
        [0.1, 0.1],
        vi_matcher,
        own_start=0.0,
        own_end=5.0,
    )
    assert action is ActionType.SOFT_INTERVENTION
    assert len(spans) == 2
    assert [(round(sp.start_sec, 2), round(sp.end_sec, 2)) for sp in spans] == [
        (2.0, 2.3),
        (2.31, 2.6),
    ]
    assert all(sp.mode is BeepMode.BEEP for sp in spans)

    # Near-identical duplicate prefers BEEP over SILENT_MUTE
    g_mute = SentenceGroup(
        text="cút đi",
        start_sec=1.0,
        end_sec=1.5,
        words=(WordTimestamp("cút", 1.0, 1.2), WordTimestamp("đi", 1.2, 1.5)),
    )
    g_beep = SentenceGroup(
        text="địt",
        start_sec=1.01,
        end_sec=1.49,
        words=(WordTimestamp("địt", 1.01, 1.49),),
    )
    spans_pref, _, action_pref = build_beep_spans(
        [g_mute, g_beep],
        [0.9, 0.1],
        vi_matcher,
        own_start=0.0,
        own_end=5.0,
    )
    assert action_pref is ActionType.SOFT_INTERVENTION
    assert len(spans_pref) == 1
    assert spans_pref[0].mode is BeepMode.BEEP


def test_e1_s3_s5_cross_boundary_strict_beep(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. "đù má" spanning word #12 / #13 (max_words=12 with overlap_words=2)
    words_max = [
        WordTimestamp(f"t{i}", round(i * 0.2, 2), round((i + 1) * 0.2, 2)) for i in range(11)
    ] + [
        WordTimestamp(" đù", 2.2, 2.4),
        WordTimestamp(" má", 2.4, 2.6),
    ]
    groups = split_words_into_sentences(words_max, gap_sec=0.5, max_words=12, overlap_words=2)
    assert len(groups) == 2
    assert [w.word.strip() for w in groups[1].words] == ["t10", "đù", "má"]
    spans, _, action = build_beep_spans(
        groups,
        [0.0, 0.0],
        LexiconMatcher.default("vi"),
        own_start=0.0,
        own_end=5.0,
    )
    assert action is ActionType.SOFT_INTERVENTION
    assert len(spans) == 2
    assert all(sp.mode is BeepMode.BEEP for sp in spans)

    # 2. "đù." + 0.6s gap + "má" caught by _scan_strict_cross_boundary
    words_punct_gap = [
        WordTimestamp("đù.", 0.2, 0.5),
        WordTimestamp("má", 1.1, 1.4),  # gap = 0.6 <= 1.0
    ]
    cross = _scan_strict_cross_boundary(
        words_punct_gap,
        _STRICT_LEXICON_MATCHER,
        max_gap_sec=1.0,
        own_start=0.0,
        own_end=3.0,
    )
    assert len(cross) == 2
    assert all(sp.mode is BeepMode.BEEP for sp in cross)

    # Also verify full _infer_chunk_sync merges cross-boundary spans
    pcm = _make_nonzero_pcm()
    engine = HybridTranscriptEngine(device="cpu")
    engine._en_ready = True
    engine._vi_ready = True
    engine._whisper = _FakeWhisper(
        [
            (
                [_make_segment("đù. má", [("đù.", 0.2, 0.5), (" má", 1.1, 1.4)])],
                _make_info("vi", 0.95),
            )
        ]
    )
    monkeypatch.setattr(engine, "_score_vi_sync", lambda texts: [0.05] * len(texts))
    out = engine._infer_chunk_sync(pcm, 0.0, 3.0)
    assert out.action is ActionType.SOFT_INTERVENTION
    assert len(out.beep_spans) == 2
    assert all(sp.mode is BeepMode.BEEP for sp in out.beep_spans)


def test_e2_zero_duration_word_timestamp_expanded() -> None:
    sent = SentenceGroup(
        text="fuck",
        start_sec=1.0,
        end_sec=1.0,
        words=(WordTimestamp("fuck", 1.0, 1.0),),
    )
    spans, _, action = build_beep_spans(
        [sent],
        [0.1],
        LexiconMatcher.default("en"),
        own_start=0.0,
        own_end=5.0,
    )
    assert action is ActionType.SOFT_INTERVENTION
    assert len(spans) == 1
    assert spans[0].start_sec == pytest.approx(1.0)
    assert spans[0].end_sec == pytest.approx(1.25)
    assert spans[0].mode is BeepMode.BEEP


def test_e3_s4_compound_and_hyphenated_tokens_match() -> None:
    vi_matcher = LexiconMatcher.default("vi")
    assert vi_matcher.find_matched_indices(["địt-mẹ"]) == {0}
    assert vi_matcher.find_matched_indices(["vãi lồn"]) == {0}
    assert vi_matcher.find_matched_indices(["bình-thường"]) == set()


@pytest.mark.asyncio
async def test_e6_orchestrator_isolates_client_upload_video_id() -> None:
    from uuid import uuid4

    from childsafe_api.core.config import Settings
    from childsafe_api.core.security import compute_owner_fingerprint
    from childsafe_api.domain.models import TranscriptOutput
    from childsafe_api.schemas.transcript import TranscriptInferRequest
    from childsafe_api.services.transcript_orchestrator import TranscriptOrchestrator

    seen_video_ids: list[str | None] = []

    class _FakeStore:
        async def get_tr_cache(self, key: str) -> None:
            return None

        async def set_tr_cache(self, key: str, payload: dict[str, object], ttl: int) -> None:
            return None

    class _FakeDemoCache:
        def has_video(self, video_id: str) -> bool:
            return False

        def get_transcript_chunk(self, video_id: str, chunk_idx: int) -> None:
            return None

    class _FakeEngine:
        is_ready = True

        async def infer_chunk(
            self,
            pcm_bytes: bytes,
            chunk_start_sec: float,
            chunk_end_sec: float,
            audio_lang: str | None = None,
            *,
            video_id: str | None = None,
            audio_lang_source: str | None = None,
        ) -> TranscriptOutput:
            seen_video_ids.append(video_id)
            return TranscriptOutput(language="en", action=ActionType.ALLOW, toxic_prob=0.0)

    settings = Settings(server_salt="unit-test-salt-1234567890")
    orch = TranscriptOrchestrator(
        state_store=_FakeStore(),
        transcript_engine=_FakeEngine(),
        demo_cache=_FakeDemoCache(),
        settings=settings,
    )
    req = TranscriptInferRequest(
        session_id=uuid4(),
        source="youtube",
        video_id="dQw4w9WgXcQ",
        chunk_start_sec=0.0,
        chunk_end_sec=8.0,
    )
    await orch.infer_transcript(req, "203.0.113.1", predecoded_pcm=b"\x00" * 64)
    await orch.infer_transcript(req, "203.0.113.2", predecoded_pcm=b"\x00" * 64)

    salt = settings.server_salt.get_secret_value()
    fp1 = compute_owner_fingerprint("203.0.113.1", salt)
    fp2 = compute_owner_fingerprint("203.0.113.2", salt)
    assert seen_video_ids == [f"{fp1}:dQw4w9WgXcQ", f"{fp2}:dQw4w9WgXcQ"]
    assert seen_video_ids[0] != seen_video_ids[1]


def test_e7_chunk_duration_limit_and_pcm_safety(monkeypatch: pytest.MonkeyPatch) -> None:
    from uuid import uuid4

    from pydantic import ValidationError

    from childsafe_api.schemas.transcript import TranscriptInferRequest

    with pytest.raises(ValidationError, match="<= 20.0 seconds"):
        TranscriptInferRequest(
            session_id=uuid4(),
            source="youtube",
            video_id="dQw4w9WgXcQ",
            chunk_start_sec=0.0,
            chunk_end_sec=20.1,
        )

    # Odd-length PCM + NaN float must not crash _infer_chunk_sync.
    engine = HybridTranscriptEngine(device="cpu")
    engine._en_ready = True
    engine._whisper = _FakeWhisper(
        [([_make_segment("hello", [("hello", 0.0, 0.3)])], _make_info("en", 0.9))]
    )
    monkeypatch.setattr(engine, "_score_en_sync", lambda texts: [0.05] * len(texts))
    odd_pcm = _make_nonzero_pcm(num_samples=16) + b"\x01\x02\x03"
    nan_pcm = struct.pack("<4f", float("nan"), float("inf"), 0.25, -0.25)
    out_odd = engine._infer_chunk_sync(odd_pcm, 0.0, 2.0)
    assert out_odd.action is ActionType.ALLOW

    engine._whisper = _FakeWhisper(
        [([_make_segment("hello", [("hello", 0.0, 0.3)])], _make_info("en", 0.9))]
    )
    out_nan = engine._infer_chunk_sync(nan_pcm, 0.0, 2.0)
    assert out_nan.action is ActionType.ALLOW


@pytest.mark.asyncio
async def test_e9_priority_gpu_lock_aging_and_timeout() -> None:
    import asyncio

    from childsafe_api.services.gpu_lock import PriorityGPULock

    # 1. Aging promotes starved priority=1 waiter above newer priority=0 waiter.
    lock = PriorityGPULock(aging_sec=0.03)
    order: list[str] = []
    holder_entered = asyncio.Event()
    release_holder = asyncio.Event()

    async def _holder() -> None:
        async with lock.acquire(priority=1):
            holder_entered.set()
            await release_holder.wait()

    async def _starved() -> None:
        async with lock.acquire(priority=1):
            order.append("starved_p1")

    async def _new_av() -> None:
        async with lock.acquire(priority=0):
            order.append("new_p0")

    t_holder = asyncio.create_task(_holder())
    await holder_entered.wait()

    t_starved = asyncio.create_task(_starved())
    await asyncio.sleep(0.05)  # Exceeds aging_sec=0.03
    t_new_av = asyncio.create_task(_new_av())
    await asyncio.sleep(0)

    release_holder.set()
    await asyncio.gather(t_holder, t_starved, t_new_av)
    assert order == ["starved_p1", "new_p0"]
    assert lock.locked is False

    # 2. Timeout raises TimeoutError without deadlocking the lock.
    holder2_entered = asyncio.Event()
    release_holder2 = asyncio.Event()

    async def _holder2() -> None:
        async with lock.acquire(priority=0):
            holder2_entered.set()
            await release_holder2.wait()

    t_holder2 = asyncio.create_task(_holder2())
    await holder2_entered.wait()

    with pytest.raises(TimeoutError):
        async with lock.acquire(priority=1, timeout=0.03):
            pass

    release_holder2.set()
    await t_holder2
    assert lock.locked is False

    async with lock.acquire(priority=1, timeout=0.1):
        assert lock.locked is True
    assert lock.locked is False


@pytest.mark.asyncio
async def test_orchestrator_acquires_gpu_lock_only_when_whisper_on_cuda() -> None:
    import contextlib
    from uuid import uuid4

    from childsafe_api.core.config import Settings
    from childsafe_api.domain.models import TranscriptOutput
    from childsafe_api.schemas.transcript import TranscriptInferRequest
    from childsafe_api.services.transcript_orchestrator import TranscriptOrchestrator

    class _FakeStore:
        async def get_tr_cache(self, key: str) -> None:
            return None

        async def set_tr_cache(self, key: str, payload: dict[str, object], ttl: int) -> None:
            return None

    class _FakeDemoCache:
        def has_video(self, video_id: str) -> bool:
            return False

        def get_transcript_chunk(self, video_id: str, chunk_idx: int) -> None:
            return None

    class _RecordingLock:
        def __init__(self) -> None:
            self.acquire_calls: list[tuple[int, float | None]] = []

        @contextlib.asynccontextmanager
        async def acquire(self, priority: int = 0, timeout: float | None = None):
            self.acquire_calls.append((priority, timeout))
            yield

    class _FakeDeviceEngine:
        is_ready = True

        def __init__(self, whisper_device: str) -> None:
            self.whisper_device = whisper_device

        async def infer_chunk(
            self,
            pcm_bytes: bytes,
            chunk_start_sec: float,
            chunk_end_sec: float,
            audio_lang: str | None = None,
            *,
            video_id: str | None = None,
            audio_lang_source: str | None = None,
        ) -> TranscriptOutput:
            return TranscriptOutput(language="en", action=ActionType.ALLOW, toxic_prob=0.0)

    settings = Settings(server_salt="unit-test-salt-1234567890")
    req = TranscriptInferRequest(
        session_id=uuid4(),
        source="youtube",
        video_id="dQw4w9WgXcQ",
        chunk_start_sec=0.0,
        chunk_end_sec=8.0,
    )

    cpu_lock = _RecordingLock()
    orch_cpu = TranscriptOrchestrator(
        state_store=_FakeStore(),
        transcript_engine=_FakeDeviceEngine("cpu"),
        demo_cache=_FakeDemoCache(),
        settings=settings,
        gpu_lock=cpu_lock,
    )
    await orch_cpu.infer_transcript(req, "203.0.113.1", predecoded_pcm=b"\x00" * 64)
    assert cpu_lock.acquire_calls == []

    cuda_lock = _RecordingLock()
    orch_cuda = TranscriptOrchestrator(
        state_store=_FakeStore(),
        transcript_engine=_FakeDeviceEngine("cuda"),
        demo_cache=_FakeDemoCache(),
        settings=settings,
        gpu_lock=cuda_lock,
    )
    await orch_cuda.infer_transcript(req, "203.0.113.1", predecoded_pcm=b"\x00" * 64)
    assert cuda_lock.acquire_calls == [(1, 15.0)]


def test_collect_bounded_segments_seek_passes_max_segments_and_timeout() -> None:
    import time

    def _make_gen(
        *,
        distinct_seek: bool,
        sleep_sec: float = 0.0,
        none_seek: bool = False,
        total_items: int | None = None,
    ):
        state: dict[str, object] = {"closed": False, "yield_count": 0}

        def _gen():
            idx = 0
            try:
                while total_items is None or idx < total_items:
                    if sleep_sec > 0.0:
                        time.sleep(sleep_sec)
                    seek_val = None if none_seek else (idx * 100 if distinct_seek else 0)
                    state["yield_count"] = int(state["yield_count"]) + 1
                    yield types.SimpleNamespace(text=f"seg {idx}", seek=seek_val)
                    idx += 1
            finally:
                state["closed"] = True

        return _gen(), state

    # 1. Cuts infinite generator at max_seek_passes=3 and calls .close()
    gen_seek, state_seek = _make_gen(distinct_seek=True)
    out_seek = _collect_bounded_segments(
        gen_seek,
        max_seek_passes=3,
        max_segments=50,
        max_decode_sec=5.0,
    )
    assert len(out_seek) == 3
    assert state_seek["closed"] is True

    # 2. Cuts infinite generator at max_segments=12 without pulling segment #13 and calls .close()
    gen_segs, state_segs = _make_gen(distinct_seek=False)
    out_segs = _collect_bounded_segments(
        gen_segs,
        max_seek_passes=10,
        max_segments=12,
        max_decode_sec=5.0,
    )
    assert len(out_segs) == 12
    assert state_segs["yield_count"] == 12
    assert state_segs["closed"] is True

    # 3. Keeps segment #1 even when it takes longer than max_decode_sec and calls .close()
    gen_time, state_time = _make_gen(distinct_seek=False, sleep_sec=0.05)
    out_time = _collect_bounded_segments(
        gen_time,
        max_seek_passes=10,
        max_segments=100,
        max_decode_sec=0.02,
    )
    assert len(out_time) == 1
    assert state_time["yield_count"] == 1
    assert state_time["closed"] is True

    # 4. seg.seek = None does not raise TypeError and still calls .close()
    gen_none_seek, state_none_seek = _make_gen(
        distinct_seek=False,
        none_seek=True,
        total_items=2,
    )
    out_none_seek = _collect_bounded_segments(
        gen_none_seek,
        max_seek_passes=3,
        max_segments=10,
        max_decode_sec=5.0,
    )
    assert len(out_none_seek) == 2
    assert state_none_seek["yield_count"] == 2
    assert state_none_seek["closed"] is True


def test_compute_max_new_tokens_scales_with_chunk_duration() -> None:
    assert _compute_max_new_tokens(8.0) == 144
    assert _compute_max_new_tokens(20.0) == 256
    assert _compute_max_new_tokens(2.0) == 128


def test_filter_hallucinated_segments_compression_ratio_and_strict_exemption(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    segments = [
        TranscriptSegment(
            text="hôm nay trời đẹp quá mọi người ơi",
            start_sec=0.0,
            end_sec=3.0,
            no_speech_prob=0.1,
            compression_ratio=2.5,
        ),
        TranscriptSegment(
            text="địt mẹ địt mẹ địt mẹ",
            start_sec=3.0,
            end_sec=6.0,
            no_speech_prob=0.1,
            compression_ratio=2.5,
        ),
        TranscriptSegment(
            text="đích mẹ đích mẹ đích mẹ",
            start_sec=6.0,
            end_sec=9.0,
            no_speech_prob=0.1,
            compression_ratio=2.5,
        ),
    ]
    kept = filter_hallucinated_segments(segments)
    assert [s.text for s in kept] == [
        "địt mẹ địt mẹ địt mẹ",
        "đích mẹ đích mẹ đích mẹ",
    ]

    # Segment fields set to None (e.g. compression_ratio=None) must not crash _infer_chunk_sync.
    none_seg = types.SimpleNamespace(
        text="xin chào bạn",
        start=None,
        end=None,
        no_speech_prob=None,
        avg_logprob=None,
        compression_ratio=None,
        words=[types.SimpleNamespace(word="xin", start=0.1, end=0.4)],
    )
    engine = HybridTranscriptEngine(device="cpu")
    engine._vi_ready = True
    engine._whisper = _FakeWhisper([([none_seg], _make_info("vi", 0.95))])
    monkeypatch.setattr(engine, "_score_vi_sync", lambda texts: [0.05] * len(texts))
    out = engine._infer_chunk_sync(_make_nonzero_pcm(), 0.0, 2.0)
    assert out.language == "vi"
    assert out.action is ActionType.ALLOW


def test_strict_lexicon_vai_lon_vs_lon_nguoc() -> None:
    assert _STRICT_LEXICON_MATCHER.matches_text("vãi lộn") is True
    assert _STRICT_LEXICON_MATCHER.matches_text("lộn ngược") is False


def test_should_use_vad_filter_adaptive_clipping() -> None:
    import numpy as np

    assert _should_use_vad_filter(np.array([], dtype=np.float32)) is True
    # Corrupted NaN / +Inf / -Inf samples must keep VAD enabled (never bypass).
    assert _should_use_vad_filter(np.array([float("nan"), 0.5], dtype=np.float32)) is True
    assert _should_use_vad_filter(np.array([float("inf"), 0.5], dtype=np.float32)) is True
    assert _should_use_vad_filter(np.array([float("-inf"), 0.5], dtype=np.float32)) is True
    # Single mic click (peak=1.0, rms=0.01) keeps Silero VAD enabled.
    mic_click = np.zeros(10_000, dtype=np.float32)
    mic_click[0] = 1.0
    assert float(np.max(np.abs(mic_click))) == pytest.approx(1.0)
    assert float(np.sqrt(np.mean(np.square(mic_click, dtype=np.float64)))) == pytest.approx(0.01)
    assert _should_use_vad_filter(mic_click) is True
    # Loud non-clipped music (peak=0.85, rms~0.35) keeps Silero VAD enabled.
    music = np.full(10_000, 0.35, dtype=np.float32)
    music[1::2] = -0.35
    music[0] = 0.85
    music[1] = -0.85
    assert float(np.max(np.abs(music))) == pytest.approx(0.85)
    assert float(np.sqrt(np.mean(np.square(music, dtype=np.float64)))) == pytest.approx(
        0.35, abs=0.01
    )
    assert _should_use_vad_filter(music) is True
    # Normal speech (~0.08 amplitude) keeps Silero VAD enabled.
    assert _should_use_vad_filter(np.full(1600, 0.08, dtype=np.float32)) is True
    # Ambient noise (peak=0.20, rms~0.05) keeps Silero VAD enabled.
    noise = np.zeros(1600, dtype=np.float32)
    noise[::16] = 0.20
    assert float(np.max(np.abs(noise))) == pytest.approx(0.20)
    assert float(np.sqrt(np.mean(np.square(noise, dtype=np.float64)))) == pytest.approx(0.05)
    assert _should_use_vad_filter(noise) is True
    # Heavily clipped scream (peak=1.0, rms>=0.25) bypasses VAD.
    clipped = np.full(1600, 1.0, dtype=np.float32)
    clipped[1::2] = -1.0
    assert _should_use_vad_filter(clipped) is False
    # High peak (1.0) with moderate rms (~0.50) also bypasses VAD.
    scream = np.zeros(1600, dtype=np.float32)
    scream[::4] = 1.0
    assert float(np.sqrt(np.mean(np.square(scream, dtype=np.float64)))) == pytest.approx(0.50)
    assert _should_use_vad_filter(scream) is False


def test_strict_lexicon_phonetic_aliases_and_hard_negatives() -> None:
    for positive in (
        "đích mẹ",
        "địch mẹ",
        "địp mẹ",
        "địp mại",
        "địp mạng",
        "vãi lộn",
    ):
        assert _STRICT_LEXICON_MATCHER.matches_text(positive) is True, (
            f"Expected strict match for {positive!r}"
        )

    for benign in (
        "kẻ địch mạng yếu",
        "mua tấm vải luôn",
        "không đủ ma lực",
        "mục đích",
        "kẻ địch",
        "lộn ngược",
    ):
        assert _STRICT_LEXICON_MATCHER.matches_text(benign) is False, (
            f"Unexpected strict false positive on {benign!r}"
        )


def test_infer_chunk_sync_bypasses_vad_on_clipped_scream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # peak=1.0, rms=0.50 (1.0 every 4th sample) -> triggers adaptive VAD bypass.
    num_samples = 1600
    samples = [1.0 if idx % 4 == 0 else 0.0 for idx in range(num_samples)]
    clipped_pcm = struct.pack(f"<{num_samples}f", *samples)

    whisper_vi = _FakeWhisper(
        [
            (
                [_make_segment("đích mẹ cuộc đời", [("đích", 0.1, 0.4), (" mẹ", 0.4, 0.7)])],
                _make_info("vi", 0.98),
            ),
            (
                [_make_segment("xin chào bạn", [("xin", 0.1, 0.4), (" chào", 0.4, 0.7)])],
                _make_info("vi", 0.98),
            ),
        ]
    )
    engine = HybridTranscriptEngine(device="cpu", whisper_auto_detect_lang=True)
    engine._whisper = whisper_vi
    engine._whisper_vi = whisper_vi
    engine._vi_ready = True
    monkeypatch.setattr(engine, "_score_vi_sync", lambda texts: [0.05] * len(texts))

    out = engine._infer_chunk_sync(
        clipped_pcm,
        0.0,
        8.0,
        audio_lang="vi",
        video_id="vid-clipped-vad-bypass",
        audio_lang_source="metadata",
    )
    assert out.action == ActionType.SOFT_INTERVENTION
    assert len(out.beep_spans) == 2
    assert all(sp.mode == BeepMode.BEEP for sp in out.beep_spans)
    assert len(whisper_vi.calls) == 1
    call = whisper_vi.calls[0]
    assert call["vad_filter"] is False
    assert "vad_parameters" not in call

    # Normal speech audio keeps vad_filter=True with vad_parameters populated.
    normal_pcm = _make_nonzero_pcm(num_samples=1600, amplitude=0.08)
    engine._infer_chunk_sync(
        normal_pcm,
        0.0,
        8.0,
        audio_lang="vi",
        video_id="vid-normal-vad",
        audio_lang_source="metadata",
    )
    assert len(whisper_vi.calls) == 2
    normal_call = whisper_vi.calls[1]
    assert normal_call["vad_filter"] is True
    assert "vad_parameters" in normal_call


def test_partial_cuda_fallback_vi_cpu_and_multilingual_cuda(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    en_onnx = tmp_path / "en_model.onnx"
    en_onnx.write_bytes(b"fake-en-onnx-bytes")
    en_sha = hashlib.sha256(b"fake-en-onnx-bytes").hexdigest()

    vi_asr_dir = tmp_path / "phowhisper-medium-ct2"
    vi_asr_dir.mkdir()

    class _FakeSessionOptions:
        def __init__(self) -> None:
            self.intra_op_num_threads = 0
            self.inter_op_num_threads = 0
            self.enable_mem_pattern = False

    fake_ort = types.SimpleNamespace(
        SessionOptions=_FakeSessionOptions,
        InferenceSession=lambda *args, **kwargs: types.SimpleNamespace(args=args, kwargs=kwargs),
    )
    fake_transformers = types.SimpleNamespace(
        AutoTokenizer=types.SimpleNamespace(
            from_pretrained=lambda *args, **kwargs: types.SimpleNamespace()
        )
    )

    def _multi_cuda_vi_fallback(target: str, **kwargs: object) -> object:
        if target == str(vi_asr_dir) and kwargs.get("device") == "cuda":
            raise RuntimeError("CUDA out of memory for PhoWhisper-medium")
        return types.SimpleNamespace(
            target=target,
            kwargs=kwargs,
            transcribe=lambda *a, **kw: (iter(()), types.SimpleNamespace(language="en", language_probability=1.0)),
        )

    monkeypatch.setitem(sys.modules, "onnxruntime", fake_ort)
    monkeypatch.setitem(sys.modules, "transformers", fake_transformers)
    monkeypatch.setitem(
        sys.modules,
        "faster_whisper",
        types.SimpleNamespace(WhisperModel=_multi_cuda_vi_fallback),
    )

    engine = HybridTranscriptEngine(
        device="cpu",
        whisper_device="cuda",
        roberta_onnx_path=str(en_onnx),
        roberta_onnx_sha256=en_sha,
        vi_whisper_model=str(vi_asr_dir),
    )
    engine.load()
    assert engine.uses_gpu_for_lang("vi", audio_lang_source="metadata") is False
    assert engine.uses_gpu_for_lang("vi") is True
    assert engine.uses_gpu_for_lang("en", audio_lang_source="metadata") is True

    whisper_vi = _FakeWhisper(
        [
            (
                [_make_segment("xin chào bạn", [("xin", 0.1, 0.3), (" chào", 0.3, 0.6), (" bạn", 0.6, 0.9)])],
                _make_info("vi", 0.98),
            )
        ]
    )
    engine._whisper_vi = whisper_vi
    engine._vi_ready = True
    monkeypatch.setattr(engine, "_score_vi_sync", lambda texts: [0.05] * len(texts))

    pcm = _make_nonzero_pcm()
    out = engine._infer_chunk_sync(
        pcm,
        0.0,
        8.0,
        audio_lang="vi",
        video_id="vid-partial-cuda",
        audio_lang_source="metadata",
    )
    assert out.language == "vi"
    assert len(whisper_vi.calls) == 1
    assert whisper_vi.calls[0]["beam_size"] == 1


def test_infer_chunk_sync_passes_antiloop_whisper_params(monkeypatch: pytest.MonkeyPatch) -> None:
    pcm = _make_nonzero_pcm()
    whisper_multi = _FakeWhisper(
        [
            (
                [_make_segment("hello world", [("hello", 0.1, 0.4), (" world", 0.4, 0.8)])],
                _make_info("en", 0.95),
            )
        ]
    )

    engine = HybridTranscriptEngine(device="cpu", whisper_auto_detect_lang=True)
    engine._whisper = whisper_multi
    engine._en_ready = True
    monkeypatch.setattr(engine, "_score_en_sync", lambda texts: [0.05] * len(texts))

    engine._infer_chunk_sync(
        pcm,
        0.0,
        8.0,
        audio_lang="en",
        video_id="vid-antiloop-params",
        audio_lang_source="metadata",
    )
    assert len(whisper_multi.calls) == 1
    call = whisper_multi.calls[0]
    assert call["temperature"] == 0.0
    assert call["best_of"] == 1
    assert call["repetition_penalty"] == pytest.approx(1.1)
    assert call["no_repeat_ngram_size"] == 8
    assert call["compression_ratio_threshold"] == pytest.approx(2.2)
    assert call["max_new_tokens"] == 144


@pytest.mark.asyncio
async def test_orchestrator_maps_infer_timeout_to_503_transcript_busy() -> None:
    import asyncio
    from uuid import uuid4

    from childsafe_api.core.config import Settings
    from childsafe_api.core.errors import AppError
    from childsafe_api.domain.models import TranscriptOutput
    from childsafe_api.schemas.transcript import TranscriptInferRequest
    from childsafe_api.services.gpu_lock import PriorityGPULock
    from childsafe_api.services.transcript_orchestrator import TranscriptOrchestrator

    class _FakeStore:
        async def get_tr_cache(self, key: str) -> None:
            return None

        async def set_tr_cache(self, key: str, payload: dict[str, object], ttl: int) -> None:
            return None

    class _FakeDemoCache:
        def has_video(self, video_id: str) -> bool:
            return False

        def get_transcript_chunk(self, video_id: str, chunk_idx: int) -> None:
            return None

    class _SlowEngine:
        is_ready = True

        def __init__(self, whisper_device: str = "cpu") -> None:
            self.whisper_device = whisper_device

        async def infer_chunk(
            self,
            pcm_bytes: bytes,
            chunk_start_sec: float,
            chunk_end_sec: float,
            audio_lang: str | None = None,
            *,
            video_id: str | None = None,
            audio_lang_source: str | None = None,
        ) -> TranscriptOutput:
            await asyncio.sleep(1.0)
            return TranscriptOutput(language="en", action=ActionType.ALLOW, toxic_prob=0.0)

    settings = Settings(server_salt="unit-test-salt-1234567890")
    req = TranscriptInferRequest(
        session_id=uuid4(),
        source="youtube",
        video_id="dQw4w9WgXcQ",
        chunk_start_sec=0.0,
        chunk_end_sec=8.0,
    )

    # Default timeouts must exceed engine decode budgets.
    default_orch = TranscriptOrchestrator(
        state_store=_FakeStore(),
        transcript_engine=_SlowEngine("cpu"),
        demo_cache=_FakeDemoCache(),
        settings=settings,
    )
    assert default_orch._cpu_infer_timeout_sec >= DEFAULT_WHISPER_MAX_DECODE_SEC_CPU
    assert default_orch._gpu_infer_timeout_sec >= DEFAULT_WHISPER_MAX_DECODE_SEC_CUDA

    # 1. CPU branch (gpu_lock=None) using real asyncio.wait_for.
    orch_cpu = TranscriptOrchestrator(
        state_store=_FakeStore(),
        transcript_engine=_SlowEngine("cpu"),
        demo_cache=_FakeDemoCache(),
        settings=settings,
        gpu_lock=None,
        gpu_infer_timeout_sec=0.05,
        cpu_infer_timeout_sec=0.05,
    )
    with pytest.raises(AppError) as cpu_exc:
        await orch_cpu.infer_transcript(req, "203.0.113.1", predecoded_pcm=b"\x00" * 64)
    assert cpu_exc.value.status_code == 503
    assert cpu_exc.value.error_code == "TRANSCRIPT_BUSY"

    # 2. GPU branch with real PriorityGPULock: lock is released on timeout so AV acquires immediately.
    gpu_lock = PriorityGPULock()
    orch_gpu = TranscriptOrchestrator(
        state_store=_FakeStore(),
        transcript_engine=_SlowEngine("cuda"),
        demo_cache=_FakeDemoCache(),
        settings=settings,
        gpu_lock=gpu_lock,
        gpu_infer_timeout_sec=0.05,
        cpu_infer_timeout_sec=0.05,
    )
    with pytest.raises(AppError) as gpu_exc:
        await orch_gpu.infer_transcript(req, "203.0.113.1", predecoded_pcm=b"\x00" * 64)
    assert gpu_exc.value.status_code == 503
    assert gpu_exc.value.error_code == "TRANSCRIPT_BUSY"
    assert not gpu_lock.locked

    async with gpu_lock.acquire(priority=0, timeout=0.05):
        assert gpu_lock.locked is True
    assert not gpu_lock.locked


@pytest.mark.asyncio
async def test_orchestrator_routing_parity_with_uses_gpu_for_lang(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import contextlib
    from uuid import uuid4

    from childsafe_api.core.config import Settings
    from childsafe_api.core.security import compute_owner_fingerprint
    from childsafe_api.domain.models import TranscriptOutput
    from childsafe_api.schemas.transcript import TranscriptInferRequest
    from childsafe_api.services.transcript_orchestrator import TranscriptOrchestrator

    class _FakeStore:
        async def get_tr_cache(self, key: str) -> None:
            return None

        async def set_tr_cache(self, key: str, payload: dict[str, object], ttl: int) -> None:
            return None

    class _FakeDemoCache:
        def has_video(self, video_id: str) -> bool:
            return False

        def get_transcript_chunk(self, video_id: str, chunk_idx: int) -> None:
            return None

    class _RecordingLock:
        def __init__(self) -> None:
            self.acquire_calls: list[tuple[int, float | None]] = []

        @contextlib.asynccontextmanager
        async def acquire(self, priority: int = 0, timeout: float | None = None):
            self.acquire_calls.append((priority, timeout))
            yield

    settings = Settings(server_salt="unit-test-salt-1234567890")
    client_ip = "203.0.113.1"
    owner_fp = compute_owner_fingerprint(client_ip, settings.server_salt.get_secret_value())
    video_id = "dQw4w9WgXcQ"
    engine_video_id = f"{owner_fp}:{video_id}"

    engine = HybridTranscriptEngine(
        device="cpu",
        whisper_device="cuda",
        whisper_auto_detect_lang=True,
    )
    engine._whisper = object()
    engine._whisper_vi = object()
    engine._whisper_device = "cuda"
    engine._whisper_vi_device = "cpu"
    engine._is_ready = True

    async def _fake_infer_chunk(
        pcm_bytes: bytes,
        chunk_start_sec: float,
        chunk_end_sec: float,
        audio_lang: str | None = None,
        *,
        video_id: str | None = None,
        audio_lang_source: str | None = None,
    ) -> TranscriptOutput:
        return TranscriptOutput(language="vi", action=ActionType.ALLOW, toxic_prob=0.0)

    monkeypatch.setattr(engine, "infer_chunk", _fake_infer_chunk)

    # 1. sticky_lang="vi" with audio_lang=None routes to _whisper_vi_device (cpu -> no GPU lock).
    engine._record_lang_observation(engine_video_id, "vi", 0.95, True)
    engine._record_lang_observation(engine_video_id, "vi", 0.95, True)
    lock_sticky = _RecordingLock()
    orch_sticky = TranscriptOrchestrator(
        state_store=_FakeStore(),
        transcript_engine=engine,
        demo_cache=_FakeDemoCache(),
        settings=settings,
        gpu_lock=lock_sticky,
    )
    req_sticky = TranscriptInferRequest(
        session_id=uuid4(),
        source="youtube",
        video_id=video_id,
        chunk_start_sec=0.0,
        chunk_end_sec=8.0,
        audio_lang=None,
    )
    await orch_sticky.infer_transcript(req_sticky, client_ip, predecoded_pcm=b"\x00" * 64)
    assert lock_sticky.acquire_calls == []

    # 2. Untrusted audio_lang="vi" (audio_lang_source=None) routes to multilingual cuda -> GPU lock.
    engine_untrusted = HybridTranscriptEngine(
        device="cpu",
        whisper_device="cuda",
        whisper_auto_detect_lang=True,
    )
    engine_untrusted._whisper = object()
    engine_untrusted._whisper_vi = object()
    engine_untrusted._whisper_device = "cuda"
    engine_untrusted._whisper_vi_device = "cpu"
    engine_untrusted._is_ready = True
    monkeypatch.setattr(engine_untrusted, "infer_chunk", _fake_infer_chunk)

    lock_untrusted = _RecordingLock()
    orch_untrusted = TranscriptOrchestrator(
        state_store=_FakeStore(),
        transcript_engine=engine_untrusted,
        demo_cache=_FakeDemoCache(),
        settings=settings,
        gpu_lock=lock_untrusted,
    )
    req_vi = TranscriptInferRequest(
        session_id=uuid4(),
        source="youtube",
        video_id=video_id,
        chunk_start_sec=0.0,
        chunk_end_sec=8.0,
        audio_lang="vi",
    )
    await orch_untrusted.infer_transcript(
        req_vi,
        client_ip,
        predecoded_pcm=b"\x00" * 64,
        audio_lang_source=None,
    )
    assert lock_untrusted.acquire_calls == [(1, 15.0)]

    # 3. Rejected hint "vi" routes to multilingual cuda -> acquires GPU lock.
    engine_rejected = HybridTranscriptEngine(
        device="cpu",
        whisper_device="cuda",
        whisper_auto_detect_lang=True,
    )
    engine_rejected._whisper = object()
    engine_rejected._whisper_vi = object()
    engine_rejected._whisper_device = "cuda"
    engine_rejected._whisper_vi_device = "cpu"
    engine_rejected._is_ready = True
    engine_rejected._rejected_lang_hints[engine_video_id] = "vi"
    monkeypatch.setattr(engine_rejected, "infer_chunk", _fake_infer_chunk)

    lock_rejected = _RecordingLock()
    orch_rejected = TranscriptOrchestrator(
        state_store=_FakeStore(),
        transcript_engine=engine_rejected,
        demo_cache=_FakeDemoCache(),
        settings=settings,
        gpu_lock=lock_rejected,
    )
    await orch_rejected.infer_transcript(
        req_vi,
        client_ip,
        predecoded_pcm=b"\x00" * 64,
        audio_lang_source="metadata",
    )
    assert lock_rejected.acquire_calls == [(1, 15.0)]


def test_extension_safe_cache_version_matches_backend_tr_version() -> None:
    import re

    adapter_path = REPO_ROOT / "extension" / "adapters" / "youtube_adapter.js"
    content = adapter_path.read_text(encoding="utf-8")
    match = re.search(r'const\s+SAFE_CACHE_VERSION\s*=\s*"([^"]+)"', content)
    assert match is not None, "SAFE_CACHE_VERSION constant not found in youtube_adapter.js"
    assert _TR_VERSION in match.group(1), (
        f"Expected {_TR_VERSION!r} inside SAFE_CACHE_VERSION={match.group(1)!r}"
    )


def test_strict_lexicon_ghost_syllables_and_benign_guards() -> None:
    for positive in ("địp ảo", "địp ảnh", "địc mẹ", "đích má", "địch má"):
        assert _STRICT_LEXICON_MATCHER.matches_text(positive) is True, (
            f"Expected strict match for {positive!r}"
        )

    for benign in ("dịp lễ", "khổng lồ", "đẹp vãi luôn", "mục đích", "kẻ địch"):
        assert _STRICT_LEXICON_MATCHER.matches_text(benign) is False, (
            f"Unexpected strict false positive on {benign!r}"
        )


def test_soft_phonetic_fence_requires_visobert_threshold() -> None:
    vi_matcher = LexiconMatcher.default("vi")

    sent_du_ma = SentenceGroup(
        text="mày thế đủ ma mà chạy nhanh vậy",
        start_sec=0.0,
        end_sec=3.0,
        words=(
            WordTimestamp("mày", 0.0, 0.3),
            WordTimestamp(" thế", 0.3, 0.6),
            WordTimestamp(" đủ", 0.6, 0.9),
            WordTimestamp(" ma", 0.9, 1.2),
            WordTimestamp(" mà", 1.2, 1.5),
            WordTimestamp(" chạy", 1.5, 1.8),
            WordTimestamp(" nhanh", 1.8, 2.2),
            WordTimestamp(" vậy", 2.2, 2.5),
        ),
    )

    spans_hi, max_p_hi, action_hi = build_beep_spans(
        [sent_du_ma],
        [0.67],
        vi_matcher,
        own_start=0.0,
        own_end=5.0,
        toxic_mute_threshold=DEFAULT_VI_TOXIC_MUTE_THRESHOLD,
        soft_phonetic_matcher=_VI_SOFT_PHONETIC_MATCHER,
        soft_phonetic_threshold=DEFAULT_VI_SOFT_PHONETIC_THRESHOLD,
    )
    assert action_hi is ActionType.SOFT_INTERVENTION
    assert max_p_hi == pytest.approx(0.67)
    assert len(spans_hi) == 2
    assert all(sp.mode is BeepMode.BEEP and sp.word == "[REDACTED]" for sp in spans_hi)
    assert (spans_hi[0].start_sec, spans_hi[0].end_sec) == (0.6, 0.9)
    assert (spans_hi[1].start_sec, spans_hi[1].end_sec) == (0.9, 1.2)

    spans_lo, _, action_lo = build_beep_spans(
        [sent_du_ma],
        [0.0003],
        vi_matcher,
        own_start=0.0,
        own_end=5.0,
        toxic_mute_threshold=DEFAULT_VI_TOXIC_MUTE_THRESHOLD,
        soft_phonetic_matcher=_VI_SOFT_PHONETIC_MATCHER,
        soft_phonetic_threshold=DEFAULT_VI_SOFT_PHONETIC_THRESHOLD,
    )
    assert action_lo is ActionType.ALLOW
    assert spans_lo == ()

    benign_cases = (
        (
            "không đủ ma lực",
            0.0003,
            (
                WordTimestamp("không", 0.0, 0.3),
                WordTimestamp(" đủ", 0.3, 0.6),
                WordTimestamp(" ma", 0.6, 0.9),
                WordTimestamp(" lực", 0.9, 1.2),
            ),
        ),
        (
            "kẻ địch mạng yếu",
            0.0003,
            (
                WordTimestamp("kẻ", 0.0, 0.3),
                WordTimestamp(" địch", 0.3, 0.6),
                WordTimestamp(" mạng", 0.6, 0.9),
                WordTimestamp(" yếu", 0.9, 1.2),
            ),
        ),
        (
            "mua tấm vải luôn",
            0.0001,
            (
                WordTimestamp("mua", 0.0, 0.3),
                WordTimestamp(" tấm", 0.3, 0.6),
                WordTimestamp(" vải", 0.6, 0.9),
                WordTimestamp(" luôn", 0.9, 1.2),
            ),
        ),
    )
    for text, prob, words in benign_cases:
        sent = SentenceGroup(text=text, start_sec=0.0, end_sec=1.2, words=words)
        spans_b, _, action_b = build_beep_spans(
            [sent],
            [prob],
            vi_matcher,
            own_start=0.0,
            own_end=5.0,
            toxic_mute_threshold=DEFAULT_VI_TOXIC_MUTE_THRESHOLD,
            soft_phonetic_matcher=_VI_SOFT_PHONETIC_MATCHER,
            soft_phonetic_threshold=DEFAULT_VI_SOFT_PHONETIC_THRESHOLD,
        )
        assert action_b is ActionType.ALLOW, f"Unexpected intervention for {text!r}"
        assert spans_b == (), f"Unexpected spans for {text!r}"


def test_vi_toxic_mute_threshold_065() -> None:
    assert pytest.approx(0.65) == DEFAULT_VI_TOXIC_MUTE_THRESHOLD
    vi_matcher = LexiconMatcher.default("vi")
    sent_implicit = SentenceGroup(
        text="Cút đi cho khuất mắt tao",
        start_sec=2.0,
        end_sec=3.5,
        words=(
            WordTimestamp("Cút", 2.0, 2.3),
            WordTimestamp("đi", 2.3, 2.5),
            WordTimestamp("cho", 2.5, 2.8),
            WordTimestamp("khuất", 2.8, 3.1),
            WordTimestamp("mắt", 3.1, 3.3),
            WordTimestamp("tao", 3.3, 3.5),
        ),
    )

    spans_hi, max_p_hi, action_hi = build_beep_spans(
        [sent_implicit],
        [0.72],
        vi_matcher,
        own_start=0.0,
        own_end=5.0,
        toxic_mute_threshold=DEFAULT_VI_TOXIC_MUTE_THRESHOLD,
    )
    assert action_hi is ActionType.SOFT_INTERVENTION
    assert max_p_hi == pytest.approx(0.72)
    assert len(spans_hi) == 1
    assert spans_hi[0].mode is BeepMode.SILENT_MUTE
    assert spans_hi[0].word == "[REDACTED]"

    spans_lo, max_p_lo, action_lo = build_beep_spans(
        [sent_implicit],
        [0.55],
        vi_matcher,
        own_start=0.0,
        own_end=5.0,
        toxic_mute_threshold=DEFAULT_VI_TOXIC_MUTE_THRESHOLD,
    )
    assert action_lo is ActionType.ALLOW
    assert max_p_lo == pytest.approx(0.55)
    assert spans_lo == ()


def test_english_branch_does_not_apply_vi_soft_phonetic_matcher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pcm = _make_nonzero_pcm()
    engine = HybridTranscriptEngine(device="cpu")
    engine._en_ready = True
    engine._vi_ready = True
    engine._whisper = _FakeWhisper(
        [
            (
                [
                    _make_segment(
                        "cà lồ đủ ma",
                        [("cà", 0.1, 0.3), (" lồ", 0.3, 0.6), (" đủ", 0.7, 1.0), (" ma", 1.0, 1.3)],
                    )
                ],
                _make_info("en", 0.95),
            )
        ]
    )
    monkeypatch.setattr(engine, "_score_en_sync", lambda texts: [0.45] * len(texts))
    monkeypatch.setattr(
        engine, "_score_vi_sync", lambda texts: pytest.fail("VI scorer must not be called for EN")
    )

    out = engine._infer_chunk_sync(pcm, 0.0, 2.0)
    assert out.language == "en"
    assert out.action is ActionType.ALLOW
    assert out.beep_spans == ()
