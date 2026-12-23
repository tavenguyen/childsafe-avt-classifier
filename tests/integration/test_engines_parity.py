"""Integration & parity tests for AV engine causal inference and Transcript T1-T6 guards."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from childsafe_api.adapters.av_engine import forward_causal_with_start_pos
from childsafe_api.adapters.transcript_engine import (
    DEFAULT_VI_LEXICON_PATH,
    LexiconMatcher,
    SentenceGroup,
    TranscriptSegment,
    WordTimestamp,
    build_beep_spans,
    clip_spans_to_range,
    filter_hallucinated_segments,
    split_words_into_sentences,
    verify_file_sha256,
)
from childsafe_api.domain.models import ActionType, BeepMode, BeepSpanDomain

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
