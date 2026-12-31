"""Fast offline unit tests for scripts/eval_transcript_debug.py.

All tests run with 0 network calls, 0 GPU, and 0 external CLI execution.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# Ensure scripts/eval_transcript_debug.py is importable regardless of pytest rootdir.
_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPTS_DIR = _REPO_ROOT / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import eval_transcript_debug as etd  # noqa: E402


class TestValidateLoopbackHelperUrl:
    """SSRF-safe loopback URL validation."""

    @pytest.mark.parametrize(
        ("raw_url", "expected"),
        [
            ("http://127.0.0.1:8000", "http://127.0.0.1:8000"),
            ("http://localhost:8080", "http://localhost:8080"),
            ("http://[::1]:8000", "http://[::1]:8000"),
        ],
    )
    def test_accepts_valid_loopback_urls(self, raw_url: str, expected: str) -> None:
        assert etd.validate_loopback_helper_url(raw_url) == expected

    @pytest.mark.parametrize(
        "raw_url",
        [
            "https://127.0.0.1:8000",
            "http://192.168.1.10:8000",
            "http://u:p@127.0.0.1:8000",
            "http://127.0.0.1:8000/api",
            "http://127.0.0.1:8000?a=1",
            "http://127.0.0.1",
        ],
    )
    def test_rejects_disallowed_urls(self, raw_url: str) -> None:
        with pytest.raises(ValueError):
            etd.validate_loopback_helper_url(raw_url)


class TestValidateOutPath:
    """Output report path restriction under gitignored cache/."""

    def test_accepts_path_inside_cache(self) -> None:
        resolved = etd.validate_out_path("cache/debug/report.json")
        cache_root = (_REPO_ROOT / "cache").resolve()
        assert resolved == (cache_root / "debug" / "report.json").resolve()
        assert resolved.is_relative_to(cache_root)

    @pytest.mark.parametrize(
        "raw_out",
        [
            "../outside.json",
            "docs/foo.json",
            "cache",
        ],
    )
    def test_rejects_paths_outside_cache_or_cache_root(self, raw_out: str) -> None:
        with pytest.raises(ValueError):
            etd.validate_out_path(raw_out)


class TestParseTimestamp:
    """Timestamp parsing and bounds validation."""

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("1:00", 60.0),
            ("01:02:03.5", 3723.5),
            ("45", 45.0),
        ],
    )
    def test_parses_valid_timestamps(self, raw: str, expected: float) -> None:
        assert etd.parse_timestamp(raw) == pytest.approx(expected)

    @pytest.mark.parametrize("raw", ["-5", "nan", "inf", "1:2:3:4", ""])
    def test_rejects_invalid_timestamps(self, raw: str) -> None:
        with pytest.raises(ValueError):
            etd.parse_timestamp(raw)


class TestBuildChunkPlan:
    """Grid alignment, deduplication, and duration clipping for 8s/6s-stride chunks."""

    def test_aligns_deduplicates_and_clips_check_times(self) -> None:
        plan = etd.build_chunk_plan(
            start_sec=0.0,
            end_sec=0.0,
            check_times=[4.5, 1.0, 6.0, 11.9, 13.0, 20.0],
            duration_sec=14.0,
        )
        assert len(plan) == 3

        assert plan[0] == etd.ChunkSpec(
            index=0,
            start_sec=0.0,
            end_sec=8.0,
            own_start_sec=0.0,
            own_end_sec=6.0,
            check_marks=(1.0, 4.5),
        )
        assert plan[1] == etd.ChunkSpec(
            index=1,
            start_sec=6.0,
            end_sec=14.0,
            own_start_sec=6.0,
            own_end_sec=12.0,
            check_marks=(6.0, 11.9),
        )
        assert plan[2] == etd.ChunkSpec(
            index=2,
            start_sec=12.0,
            end_sec=14.0,
            own_start_sec=12.0,
            own_end_sec=14.0,
            check_marks=(13.0,),
        )


class TestSplitModalVsJson3Spans:
    """Separation of UNIONed response spans into modal-only vs json3 matches."""

    def test_separates_exact_within_tolerance_and_clipped_boundary_spans(self) -> None:
        returned = [
            (1.00, 2.00),  # exact json3 match
            (3.04, 4.04),  # within 0.05s tolerance
            (5.06, 6.00),  # outside 0.05s tolerance -> modal only
            (7.50, 8.00),  # chunk-clipped boundary span matching clipped json3 span
            (10.00, 11.00),  # pure modal-only span
        ]
        chunk_json3 = [
            (1.00, 2.00),
            (3.00, 4.00),
            (5.00, 6.00),
            (7.52, 8.00),
        ]

        modal_only, matched_json3 = etd._split_modal_vs_json3_spans(returned, chunk_json3)

        assert matched_json3 == [(1.00, 2.00), (3.04, 4.04), (7.50, 8.00)]
        assert modal_only == [(5.06, 6.00), (10.00, 11.00)]


def _make_chunk(*, check_marks: tuple[float, ...] = ()) -> etd.ChunkSpec:
    return etd.ChunkSpec(
        index=0,
        start_sec=0.0,
        end_sec=8.0,
        own_start_sec=0.0,
        own_end_sec=6.0,
        check_marks=check_marks,
    )


def _make_local_asr(**overrides: object) -> etd.LocalAsrAnalysis:
    defaults: dict[str, object] = {
        "model_id": "test-model",
        "raw_text": "",
        "kept_text": "",
        "dropped_segments": [],
        "strict_hits": [],
        "contextual_hits": [],
        "vad_removed_sec": 0.0,
    }
    defaults.update(overrides)
    return etd.LocalAsrAnalysis(**defaults)  # type: ignore[arg-type]


class TestDiagnoseChunk:
    """Evidence-based funnel diagnosis labels."""

    def test_caught_both(self) -> None:
        diag = etd._diagnose_chunk(
            chunk=_make_chunk(),
            json3_spans=[(1.0, 2.0)],
            modal_only_spans=[(3.0, 4.0)],
            modal_toxic_prob=0.9,
            local_asr=None,
        )
        assert diag == "CAUGHT_BOTH"

    def test_caught_modal(self) -> None:
        diag = etd._diagnose_chunk(
            chunk=_make_chunk(),
            json3_spans=[],
            modal_only_spans=[(3.0, 4.0)],
            modal_toxic_prob=0.9,
            local_asr=None,
        )
        assert diag == "CAUGHT_MODAL"

    def test_caught_json3_only(self) -> None:
        diag = etd._diagnose_chunk(
            chunk=_make_chunk(),
            json3_spans=[(1.0, 2.0)],
            modal_only_spans=[],
            modal_toxic_prob=0.1,
            local_asr=None,
        )
        assert diag == "CAUGHT_JSON3_ONLY"

    def test_dropped_by_vad(self) -> None:
        diag = etd._diagnose_chunk(
            chunk=_make_chunk(),
            json3_spans=[],
            modal_only_spans=[],
            modal_toxic_prob=0.05,
            local_asr=_make_local_asr(
                vad_off_checked=True,
                vad_off_strict_hits=["badword"],
            ),
        )
        assert diag == "DROPPED_BY_VAD"

    def test_contextual_below_0_5(self) -> None:
        diag = etd._diagnose_chunk(
            chunk=_make_chunk(),
            json3_spans=[],
            modal_only_spans=[],
            modal_toxic_prob=0.35,
            local_asr=_make_local_asr(contextual_hits=["ctxword"]),
        )
        assert diag == "CONTEXTUAL_BELOW_0.5"

    def test_needs_human_review_from_check_mark(self) -> None:
        diag = etd._diagnose_chunk(
            chunk=_make_chunk(check_marks=(2.5,)),
            json3_spans=[],
            modal_only_spans=[],
            modal_toxic_prob=0.05,
            local_asr=None,
        )
        assert diag == "NEEDS_HUMAN_REVIEW"

    def test_clean(self) -> None:
        diag = etd._diagnose_chunk(
            chunk=_make_chunk(),
            json3_spans=[],
            modal_only_spans=[],
            modal_toxic_prob=0.05,
            local_asr=None,
        )
        assert diag == "CLEAN"


class TestBenchmarkHelpers:
    """Tests for closest-pair-first delta matching and RSS measurement."""

    def test_match_delta_starts_closest_pair_first(self) -> None:
        ref = [(10.0, 10.3), (11.0, 11.3)]
        cand = [(11.05, 11.35)]
        deltas = etd._match_delta_starts(ref, cand, max_diff_sec=1.5)
        assert deltas == [0.05]

    def test_match_delta_starts_one_to_one(self) -> None:
        ref = [(1.0, 1.3), (2.0, 2.3)]
        cand = [(1.1, 1.4), (1.9, 2.2), (5.0, 5.3)]
        deltas = etd._match_delta_starts(ref, cand, max_diff_sec=1.5)
        assert sorted(deltas) == [-0.1, 0.1]

    def test_get_rss_mb_returns_positive_float(self) -> None:
        rss_mb = etd._get_rss_mb()
        assert rss_mb is not None
        assert rss_mb > 0.0
