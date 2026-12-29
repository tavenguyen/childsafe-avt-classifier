"""Offline unit tests for helper functions in `scripts/eval_visual_layer4_calibration.py`."""

from __future__ import annotations

import math
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from scripts.eval_visual_layer4_calibration import (
    build_burst_16_frames,
    calibrate_probs,
    compute_average_precision,
    make_5_tiles,
    parse_args,
    sigmoid,
    summarize_fpr,
    validate_out_path,
)


def test_sigmoid_bounds_and_midpoint() -> None:
    assert math.isclose(sigmoid(0.0), 0.5, rel_tol=1e-9)
    assert math.isclose(sigmoid(60.0), sigmoid(1000.0), rel_tol=1e-12)
    assert math.isclose(sigmoid(-60.0), sigmoid(-1000.0), rel_tol=1e-12)
    assert 0.0 < sigmoid(-60.0) < 1e-20
    assert math.isclose(sigmoid(60.0), 1.0, rel_tol=1e-12)


def test_calibrate_probs_amplifies_nsfw_logit_at_02675() -> None:
    temps = {"violence": 0.8185, "disturbing": 0.5168, "nsfw": 0.2675}
    raw_logit = 0.4
    unscaled = sigmoid(raw_logit)
    probs = calibrate_probs([0.0, 0.0, raw_logit], temps)

    assert math.isclose(probs["violence"], 0.5, rel_tol=1e-9)
    assert math.isclose(probs["disturbing"], 0.5, rel_tol=1e-9)
    expected_nsfw = sigmoid(raw_logit / 0.2675)
    assert math.isclose(probs["nsfw"], expected_nsfw, rel_tol=1e-9)
    assert probs["nsfw"] > unscaled + 0.20


def test_calibrate_probs_clamps_non_positive_temp_and_missing_key() -> None:
    probs = calibrate_probs([0.01, -0.01, 0.5], {"violence": 0.0, "disturbing": -2.0})
    # violence/disturbing clamped to temp=1e-4 -> extreme sigmoid; nsfw falls back to temp=1.0
    assert math.isclose(probs["violence"], sigmoid(0.01 / 1e-4), rel_tol=1e-12)
    assert math.isclose(probs["disturbing"], sigmoid(-0.01 / 1e-4), rel_tol=1e-12)
    assert math.isclose(probs["nsfw"], sigmoid(0.5), rel_tol=1e-9)


def test_calibrate_probs_rejects_wrong_length() -> None:
    with pytest.raises(ValueError, match="Expected 3 logits"):
        calibrate_probs([0.1, 0.2], {"violence": 1.0, "disturbing": 1.0, "nsfw": 1.0})


def test_make_5_tiles_quadrant_colors_and_odd_dims() -> None:
    # Build an image with 4 distinct solid quadrant colors.
    img = np.zeros((10, 12, 3), dtype=np.uint8)
    tl_color = np.array([255, 0, 0], dtype=np.uint8)  # red
    tr_color = np.array([0, 255, 0], dtype=np.uint8)  # green
    bl_color = np.array([0, 0, 255], dtype=np.uint8)  # blue
    br_color = np.array([255, 255, 0], dtype=np.uint8)  # yellow
    img[:5, :6] = tl_color
    img[:5, 6:] = tr_color
    img[5:, :6] = bl_color
    img[5:, 6:] = br_color

    tiles = make_5_tiles(img, size=16)
    assert len(tiles) == 5
    for tile in tiles:
        assert tile.shape == (16, 16, 3)
        assert tile.dtype == np.uint8

    # Assert exact quadrant crops (tiles 1..4) match TL, TR, BL, BR.
    assert np.all(tiles[1] == tl_color)
    assert np.all(tiles[2] == tr_color)
    assert np.all(tiles[3] == bl_color)
    assert np.all(tiles[4] == br_color)

    # Odd dimensions (3, 5, 3) must succeed without empty crops.
    odd = np.arange(3 * 5 * 3, dtype=np.uint8).reshape((3, 5, 3))
    odd_tiles = make_5_tiles(odd, size=8)
    assert len(odd_tiles) == 5
    assert all(t.shape == (8, 8, 3) and t.dtype == np.uint8 for t in odd_tiles)

    # 1x1 tiny image edge case.
    tiny = np.array([[[255, 0, 128]]], dtype=np.uint8)
    tiny_tiles = make_5_tiles(tiny, size=16)
    assert len(tiny_tiles) == 5
    assert all(np.all(t == tiny[0, 0]) for t in tiny_tiles)


def test_make_5_tiles_rejects_invalid_inputs() -> None:
    with pytest.raises(ValueError, match="HxWx3"):
        make_5_tiles(np.zeros((10, 10), dtype=np.uint8), size=8)
    with pytest.raises(ValueError, match="HxWx3"):
        make_5_tiles(np.zeros((10, 10, 4), dtype=np.uint8), size=8)
    with pytest.raises(ValueError, match="size must be >= 1"):
        make_5_tiles(np.zeros((10, 10, 3), dtype=np.uint8), size=0)
    with pytest.raises(ValueError, match="size must be >= 1"):
        make_5_tiles(np.zeros((10, 10, 3), dtype=np.uint8), size=-4)


def test_build_burst_16_frames_repeat_and_interp() -> None:
    frames = [np.full((4, 4, 3), fill_value=v, dtype=np.uint8) for v in (0, 60, 120, 180)]

    repeated = build_burst_16_frames(frames, mode="repeat")
    assert len(repeated) == 16
    assert np.all(repeated[0] == 0)
    assert np.all(repeated[3] == 0)
    assert np.all(repeated[4] == 60)
    assert np.all(repeated[15] == 180)

    # Copy independence: mutating one repeated frame must not affect others.
    repeated[0][0, 0, 0] = 255
    assert repeated[1][0, 0, 0] == 0

    interpolated = build_burst_16_frames(frames, mode="interp")
    assert len(interpolated) == 16
    assert np.all(interpolated[0] == 0)
    assert np.all(interpolated[5] == 60)
    assert np.all(interpolated[10] == 120)
    assert np.all(interpolated[15] == 180)
    # Exact monotonic linear ramp: step k -> round(k * 12) for values [0, 60, 120, 180] over 15 intervals.
    vals = [int(f[0, 0, 0]) for f in interpolated]
    assert vals == [step * 12 for step in range(16)]
    assert all(a < b for a, b in zip(vals, vals[1:], strict=False))
    assert all(f.dtype == np.uint8 for f in interpolated)


def test_build_burst_16_frames_rejects_invalid_inputs() -> None:
    frame = np.zeros((4, 4, 3), dtype=np.uint8)
    with pytest.raises(ValueError, match="Expected exactly 4 frames"):
        build_burst_16_frames([frame, frame, frame], mode="repeat")
    with pytest.raises(ValueError, match="mode must be 'repeat' or 'interp'"):
        build_burst_16_frames([frame] * 4, mode="cubic")
    other = np.zeros((5, 4, 3), dtype=np.uint8)
    with pytest.raises(ValueError, match="does not match frame 0 shape"):
        build_burst_16_frames([frame, other, frame, frame], mode="repeat")


def test_summarize_fpr_empty_and_non_empty() -> None:
    empty = summarize_fpr([], (0.5, 0.88))
    assert empty == {0.5: (0, 0, 0.0), 0.88: (0, 0, 0.0)}

    scores = [0.1, 0.5, 0.75, 0.9]
    summary = summarize_fpr(scores, (0.5, 0.8, 0.95))
    assert summary[0.5] == (3, 4, 0.75)
    assert summary[0.8] == (1, 4, 0.25)
    assert summary[0.95] == (0, 4, 0.0)


def test_compute_average_precision_cases() -> None:
    assert compute_average_precision([], []) == 0.0
    assert compute_average_precision([0, 0, 0], [0.1, 0.5, 0.9]) == 0.0
    # Perfect ranking -> AP = 1.0
    assert math.isclose(compute_average_precision([1, 1, 0, 0], [0.9, 0.8, 0.2, 0.1]), 1.0)
    # Completely inverted ranking -> pos at ranks 3, 4 -> (1/3 + 2/4)/2 = 5/12
    ap_inv = compute_average_precision([1, 1, 0, 0], [0.1, 0.2, 0.8, 0.9])
    assert math.isclose(ap_inv, 5.0 / 12.0, rel_tol=1e-9)
    # Ties grouped properly -> invariant to order
    ap_tie_a = compute_average_precision([1, 0], [0.5, 0.5])
    ap_tie_b = compute_average_precision([0, 1], [0.5, 0.5])
    assert math.isclose(ap_tie_a, 0.5, rel_tol=1e-9)
    assert math.isclose(ap_tie_a, ap_tie_b, rel_tol=1e-9)


def test_validate_out_path_hardening(tmp_path: Path) -> None:
    accepted = validate_out_path("cache/p0_report.json", repo_root=tmp_path)
    assert accepted == (tmp_path / "cache" / "p0_report.json").resolve()

    nested = validate_out_path("cache/sub/dir/p0_report.json", repo_root=tmp_path)
    assert nested == (tmp_path / "cache" / "sub" / "dir" / "p0_report.json").resolve()

    with pytest.raises(ValueError, match="traversal"):
        validate_out_path("cache/../evil.json", repo_root=tmp_path)

    with pytest.raises(ValueError, match="strictly inside"):
        validate_out_path("docs/report.json", repo_root=tmp_path)

    with pytest.raises(ValueError, match="strictly inside"):
        validate_out_path("cache", repo_root=tmp_path)

    # Reject existing directory inside cache/.
    existing_dir = tmp_path / "cache" / "already_dir"
    existing_dir.mkdir(parents=True, exist_ok=True)
    with pytest.raises(ValueError, match="existing directory"):
        validate_out_path("cache/already_dir", repo_root=tmp_path)

    # Reject symlinked leaf (both real symlink if OS permits and mocked fallback).
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    link = tmp_path / "cache" / "link.json"
    try:
        link.symlink_to(outside)
    except OSError:
        with (
            patch.object(Path, "is_symlink", return_value=True),
            pytest.raises(ValueError, match="symlink"),
        ):
            validate_out_path("cache/link.json", repo_root=tmp_path)
    else:
        with pytest.raises(ValueError, match="symlink"):
            validate_out_path("cache/link.json", repo_root=tmp_path)


def test_parse_args_rejects_negative_limits_and_bad_history() -> None:
    for bad_args in (
        ["--max-images", "-1"],
        ["--max-pos", "-1"],
        ["--max-neg", "-1"],
        ["--max-hard-neg", "-1"],
        ["--max-history", "0"],
    ):
        with pytest.raises(SystemExit):
            parse_args(bad_args)


def test_fusion_v_dyn_mask_invariance() -> None:
    torch = pytest.importorskip("torch")
    from scripts.training import FEATURE_DIM
    from scripts.training.causal_fusion_model import CausalMultimodalClassifier, ModelConfig

    torch.manual_seed(0)
    cfg = ModelConfig(d_model=16, num_heads=2, max_history=8)
    model = CausalMultimodalClassifier(cfg).eval()

    bsz, seq_len = 1, 3
    v_stat = torch.randn(bsz, seq_len, FEATURE_DIM)
    audio = torch.zeros(bsz, seq_len, FEATURE_DIM)
    seq_mask = torch.ones(bsz, seq_len, dtype=torch.bool)
    v_stat_valid = torch.ones(bsz, seq_len, dtype=torch.bool)
    v_dyn_valid = torch.zeros(bsz, seq_len, dtype=torch.bool)
    audio_valid = torch.zeros(bsz, seq_len, dtype=torch.bool)

    v_dyn_zeros = torch.zeros(bsz, seq_len, FEATURE_DIM)
    v_dyn_noise = torch.randn(bsz, seq_len, FEATURE_DIM) * 100.0

    with torch.inference_mode():
        out_a = model(
            v_dyn_zeros,
            v_stat,
            audio,
            seq_mask,
            audio_valid,
            max_history=8,
            v_dyn_valid=v_dyn_valid,
            v_stat_valid=v_stat_valid,
        )
        out_b = model(
            v_dyn_noise,
            v_stat,
            audio,
            seq_mask,
            audio_valid,
            max_history=8,
            v_dyn_valid=v_dyn_valid,
            v_stat_valid=v_stat_valid,
        )

    assert torch.allclose(out_a, out_b, atol=1e-6)
