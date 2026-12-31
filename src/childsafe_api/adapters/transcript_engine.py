"""Hybrid Transcript Engine with hardening layers T1–T6 (ADR-006, DD-16).

All pure helper functions (`LexiconMatcher`, `filter_hallucinated_segments`,
`split_words_into_sentences`, `clip_spans_to_range`, `verify_file_sha256`,
`build_beep_spans`) work with zero heavy ML imports so unit tests can verify
T1–T6 directly without installing `ml` extras.
"""

from __future__ import annotations

import asyncio
import contextlib
import gc
import hashlib
import hmac
import logging
import math
import re
import threading
import time
import unicodedata
from collections import OrderedDict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from childsafe_api.domain.models import (
    ActionType,
    BeepMode,
    BeepSpanDomain,
    TranscriptOutput,
)

logger = logging.getLogger(__name__)

DEFAULT_ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
DEFAULT_EN_LEXICON_PATH = DEFAULT_ASSETS_DIR / "ldnoobw_en.txt"
DEFAULT_VI_LEXICON_PATH = DEFAULT_ASSETS_DIR / "ldnoobw_vi.txt"
DEFAULT_WHISPER_MODEL = "small"
DEFAULT_WHISPER_REVISION = "main"
VALID_VI_ASR_BACKENDS: tuple[str, ...] = ("gipformer", "phowhisper")
DEFAULT_VI_WHISPER_MODEL_ID = "qbsmlabs/PhoWhisper-medium"
DEFAULT_VI_WHISPER_REVISION = "bcca5d7ad7ef68ab871e771111e4e79e56316e6d"
DEFAULT_ROBERTA_MODEL_ID = "s-nlp/roberta_toxicity_classifier"
DEFAULT_ROBERTA_REVISION = "048c25bb1e199b98802784f96325f4840f22145d"
DEFAULT_VISOBERT_MODEL_ID = "nd-khoa/vihsd-uit-visobert"
DEFAULT_VISOBERT_REVISION = "2996d7495edae8e963581fb90985706035656475"

MAX_PCM_BYTES = 2 * 1024 * 1024
MAX_SENTENCES_PER_CHUNK = 128

_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_NON_WORD_SPACE_RE = re.compile(r"[^\w\s]")
_SUBWORD_SPLIT_RE = re.compile(r"[\s\-]+")
_PURE_PUNCT_RE = re.compile(r"[^\w]+", re.UNICODE)
_VOWEL_RE = re.compile(
    r"[aeiouyAEIOUY"
    r"àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợ"
    r"ùúủũụưừứửữựỳýỷỹỵ"
    r"ÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢ"
    r"ÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴ]"
)
_MIN_WORD_SPAN_SEC = 0.25

# Concise Whisper ISO-639-1 language allowlist.
_WHISPER_LANG_ALLOWLIST: frozenset[str] = frozenset(
    {
        "ar", "bn", "cs", "da", "de", "el", "en", "es", "fa", "fi",
        "fr", "he", "hi", "hu", "id", "it", "ja", "ko", "ms", "nl",
        "no", "pl", "pt", "ro", "ru", "sv", "ta", "te", "th", "tl",
        "tr", "uk", "ur", "vi", "zh",
    }
)

DEFAULT_NO_SPEECH_PROB_THRESHOLD = 0.7
DEFAULT_MAX_REPETITION_RATIO = 0.6
DEFAULT_VAD_THRESHOLD = 0.20
DEFAULT_VAD_MIN_SILENCE_MS = 400
DEFAULT_VAD_SPEECH_PAD_MS = 500
DEFAULT_VAD_MIN_SPEECH_MS = 120
DEFAULT_VAD_BYPASS_MIN_PEAK = 0.90
DEFAULT_VAD_BYPASS_MIN_RMS = 0.25
DEFAULT_SENTENCE_GAP_SEC = 0.5
DEFAULT_MAX_WORDS_PER_SENTENCE = 12
DEFAULT_TOXIC_BEEP_THRESHOLD = 0.5
DEFAULT_TOXIC_MUTE_THRESHOLD = 0.7
DEFAULT_VI_TOXIC_BEEP_THRESHOLD = 0.5
DEFAULT_VI_TOXIC_MUTE_THRESHOLD = 0.65
DEFAULT_VI_SOFT_PHONETIC_THRESHOLD = 0.30
DEFAULT_WHISPER_AUTO_DETECT_LANG = True
DEFAULT_STICKY_LANG_MAX_VIDEOS = 512
DEFAULT_STICKY_LANG_MIN_PROB = 0.80
DEFAULT_STICKY_LANG_REQUIRED_CHUNKS = 2
DEFAULT_STICKY_LANG_RESET_AVG_LOGPROB = -1.8
DEFAULT_METADATA_LANG_RESET_AVG_LOGPROB = -2.0
DEFAULT_MIN_WORDS_FOR_LANG_RESET = 6
DEFAULT_STICKY_LANG_RESET_STREAK = 2
DEFAULT_METADATA_LANG_RESET_STREAK = 3
DEFAULT_MIN_LANG_CONFIDENCE = 0.50

# Anti-loop / bounded decoding defaults calibrated for PhoWhisper-medium (E1-E4).
DEFAULT_WHISPER_BEAM_SIZE_CUDA = 2
DEFAULT_WHISPER_BEAM_SIZE_CPU = 1
DEFAULT_WHISPER_TOKENS_PER_SEC = 18
DEFAULT_WHISPER_MIN_MAX_NEW_TOKENS = 128
DEFAULT_WHISPER_MAX_NEW_TOKENS_CAP = 256
DEFAULT_WHISPER_REPETITION_PENALTY = 1.1
DEFAULT_WHISPER_NO_REPEAT_NGRAM_SIZE = 8
DEFAULT_WHISPER_COMPRESSION_RATIO_THRESHOLD = 2.2
DEFAULT_WHISPER_MAX_SEEK_PASSES = 3
DEFAULT_WHISPER_MAX_SEGMENTS = 12
DEFAULT_WHISPER_MAX_DECODE_SEC_CUDA = 4.0
DEFAULT_WHISPER_MAX_DECODE_SEC_CPU = 15.0

# Unambiguous EN + VI profanity terms used for fallback-only redaction (Beep only, never Mute).
STRICT_UNAMBIGUOUS_TERMS: frozenset[str] = frozenset(
    {
        "fuck",
        "fucking",
        "fucked",
        "fucker",
        "motherfucker",
        "shit",
        "bullshit",
        "bitch",
        "cunt",
        "địt",
        "địt cụ",
        "địt mẹ",
        "địt mẹ mày",
        "địt con mẹ",
        "địp",
        "địc",
        "đích má",
        "địch má",
        "đích mẹ",
        "địch mẹ",
        "địp mẹ",
        "địp mại",
        "địp mạng",
        "đụ",
        "đụ cụ",
        "đụ má",
        "đụ mẹ",
        "đù má",
        "đù mẹ",
        "đệt mẹ",
        "đệt con mẹ",
        "lồn",
        "vãi lồn",
        "vãi lộn",
        "vãi cả lồn",
        "vãi cặc",
        "vãi cứt",
        "vãi đái",
        "hãm lồn",
        "xạo lồn",
        "cặc",
        "con cặc",
        "buồi",
        "đầu buồi",
        "đĩ",
        "đĩ mẹ",
        "đĩ mẹ mày",
        "con đĩ",
        "đéo",
        "đéo mẹ",
        "óc chó",
        "mẹ kiếp",
        "chó chết",
        "con mẹ mày",
        "chịch",
        "vcl",
        "vkl",
        "đkm",
        "dkm",
        "đcm",
        "dcm",
        "đm",
        "khốn nạn",
        "dit me",
        "du ma",
        "vai lon",
    }
)

# Vietnamese soft-gated phonetic lookalikes (valid clean phrases; BEEP only when ViSoBERT >= threshold).
VI_SOFT_PHONETIC_TERMS: frozenset[str] = frozenset(
    {
        "đủ ma",
        "đụ ma",
        "đúng ma",
        "đụng mày",
        "địch mạng",
        "địch mạo",
        "địch mày",
        "định bản",
        "thì mẹ",
        "tiền mẹ",
        "tiền mạ",
        "vải luôn",
        "vãi luôn",
        "cà lồ",
        "cái lồ",
    }
)

# Common Whisper hallucination boilerplate phrases (lowercased, punctuation-stripped).
_WHISPER_HALLUCINATION_PHRASES: frozenset[str] = frozenset(
    {
        "thank you for watching",
        "thanks for watching",
        "please subscribe",
        "like and subscribe",
        "subscribe to my channel",
        "see you in the next video",
        "thank you very much",
        "subtitles by",
        "captions by",
        "music",
        "applause",
        "laughter",
        "hãy subscribe cho kênh",
        "cảm ơn các bạn đã theo dõi",
        "cảm ơn các bạn đã xem video",
        "đăng ký kênh để không bỏ lỡ",
        "hẹn gặp lại các bạn",
        "subscribe cho kênh",
        "ghiền mì gõ",
        "la la school",
        "cảm ơn đã xem",
    }
)

_WHISPER_HALLUCINATION_SUBSTRINGS: tuple[str, ...] = (
    "hãy subscribe cho kênh",
    "cảm ơn các bạn đã theo dõi",
    "cảm ơn các bạn đã xem video",
    "đăng ký kênh để không bỏ lỡ",
    "hẹn gặp lại các bạn",
    "subscribe cho kênh",
    "ghiền mì gõ",
    "la la school",
    "cảm ơn đã xem",
)

# Common character obfuscation substitutions for T1 masked profanity detection.
_LEET_MAP: dict[str, str] = {
    "0": "o",
    "1": "i",
    "!": "i",
    "3": "e",
    "4": "a",
    "@": "a",
    "5": "s",
    "$": "s",
    "7": "t",
    "+": "t",
}

_MASK_CHARS: frozenset[str] = frozenset({"*", "#", "•"})
_EDGE_STRIP_CHARS = "".join(
    ch
    for ch in (
        " ",
        "!",
        ",",
        ";",
        ":",
        ".",
        "?",
        "(",
        ")",
        "[",
        "]",
        "{",
        "}",
        "\"",
        "'",
        "/",
        "\\",
        "|",
        "-",
        "_",
    )
)
_TOKEN_RE = re.compile(r"[^\s,;:.?()\[\]{}\"'/\\|]+", re.UNICODE)
_SPACE_RE = re.compile(r"\s+")
_VI_TEXT_CHAR_RE = re.compile(
    r"[ăâđêôơưĂÂĐÊÔƠƯ"
    r"ạảãấầẩẫậắằẳẵặẹẻẽếềểễệịỉĩọỏõốồổỗộớờởỡợụủũứừửữựỳỵỷỹ"
    r"ẠẢÃẤẦẨẪẬẮẰẲẴẶẸẺẼẾỀỂỄỆỊỈĨỌỎÕỐỒỔỖỘỚỜỞỠỢỤỦŨỨỪỬỮỰỲỴỶỸ]"
)
_VI_TEXT_MARKER_RE = re.compile(
    r"\b(?:vcl|vkl|dkm|dcm|vai\s+lon|dit\s+me|du\s+ma|do\s+ngu|"
    r"khong|duoc|chua|nguoi|minh|cua|chich|dit|lon|cac)\b",
    re.IGNORECASE,
)


def detect_text_lang(text: str) -> str:
    """Detect whether a short comment is Vietnamese ('vi') or English ('en')."""
    if _VI_TEXT_CHAR_RE.search(text) or _VI_TEXT_MARKER_RE.search(text):
        return "vi"
    return "en"


@dataclass(frozen=True)
class WordTimestamp:
    """Single ASR word with start/end timestamps in seconds."""

    word: str
    start_sec: float
    end_sec: float


@dataclass(frozen=True)
class TranscriptSegment:
    """Whisper segment metadata used for T3 hallucination filtering."""

    text: str
    start_sec: float
    end_sec: float
    no_speech_prob: float = 0.0
    avg_logprob: float = 0.0
    compression_ratio: float = 0.0
    words: tuple[WordTimestamp, ...] = ()


@dataclass(frozen=True)
class SentenceGroup:
    """Sentence-level grouping of ASR word timestamps (T4)."""

    text: str
    start_sec: float
    end_sec: float
    words: tuple[WordTimestamp, ...]


def _safe_float(val: Any, default: float = 0.0) -> float:
    """Convert `val` to a finite float, returning `default` for None/invalid/non-finite."""
    if val is None:
        return default
    try:
        out = float(val)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def _should_use_vad_filter(audio_np: Any) -> bool:
    """Keep Silero VAD enabled except on heavily clipped/screamed audio."""
    import numpy as np

    if audio_np.size == 0:
        return True
    peak = float(np.max(np.abs(audio_np)))
    if not math.isfinite(peak) or peak < DEFAULT_VAD_BYPASS_MIN_PEAK:
        return True
    rms = float(np.sqrt(np.mean(np.square(audio_np, dtype=np.float64))))
    if not math.isfinite(rms):
        return True
    return rms < DEFAULT_VAD_BYPASS_MIN_RMS


def _normalize_text(text: str) -> str:
    """Unicode NFKC + lowercase + collapse whitespace (keeps diacritics for VI)."""
    norm = unicodedata.normalize("NFKC", text).lower()
    return _SPACE_RE.sub(" ", norm).strip()


def _strip_accents(text: str) -> str:
    """Strip combining diacritics for ASCII fallback matching (e.g., masked forms)."""
    replaced = text.replace("đ", "d").replace("Đ", "D")
    nfd = unicodedata.normalize("NFD", replaced)
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")


def _deobfuscate_token(token: str) -> str:
    """Apply basic leetspeak normalization while preserving `*` mask characters."""
    cleaned = unicodedata.normalize("NFKC", token).lower().strip().strip(_EDGE_STRIP_CHARS)
    out_chars: list[str] = []
    for ch in cleaned:
        if ch in _MASK_CHARS:
            out_chars.append("*")
        else:
            out_chars.append(_LEET_MAP.get(ch, ch))
    return "".join(out_chars)


def _expand_tokens_with_origins(tokens: Sequence[str]) -> list[tuple[str, int]]:
    """Split compound tokens on whitespace/hyphens and track original indices."""
    expanded: list[tuple[str, int]] = []
    for orig_idx, raw in enumerate(tokens):
        for part in _SUBWORD_SPLIT_RE.split(raw):
            tok = _deobfuscate_token(part)
            if tok:
                expanded.append((tok, orig_idx))
    return expanded


def _should_merge_subwords(
    prev_word: WordTimestamp,
    cur_word: WordTimestamp,
    *,
    max_gap_sec: float = 0.10,
) -> bool:
    """Return True only when adjacent ASR tokens form a split word/subword."""
    if (
        not cur_word.word
        or cur_word.word[:1].isspace()
        or _PURE_PUNCT_RE.fullmatch(cur_word.word.strip())
        or (cur_word.start_sec - prev_word.end_sec) > max_gap_sec
    ):
        return False
    prev_clean = _deobfuscate_token(prev_word.word)
    cur_clean = _deobfuscate_token(cur_word.word)
    if not prev_clean or not cur_clean:
        return False
    if (
        not prev_clean.isdigit()
        and not cur_clean.isdigit()
        and (not _VOWEL_RE.search(prev_clean) or not _VOWEL_RE.search(cur_clean))
    ):
        return True
    return (prev_clean + cur_clean) in _STRICT_LEXICON_MATCHER._single_raw_set


def _merge_subword_timestamps(
    words: Sequence[WordTimestamp],
    *,
    max_gap_sec: float = 0.10,
) -> tuple[WordTimestamp, ...]:
    """Merge contiguous subword ASR tokens without gluing complete words."""
    if not words:
        return ()
    merged: list[WordTimestamp] = [words[0]]
    for w in words[1:]:
        prev = merged[-1]
        if _should_merge_subwords(prev, w, max_gap_sec=max_gap_sec):
            merged[-1] = WordTimestamp(
                word=prev.word + w.word,
                start_sec=prev.start_sec,
                end_sec=max(prev.end_sec, w.end_sec),
            )
        else:
            merged.append(w)
    return tuple(merged)


def _matches_masked_term(token_norm: str, term: str) -> bool:
    """Return True if a masked token like `f***`, `s**t`, or `b!tch` matches `term`."""
    if "*" not in token_norm:
        return False
    if len(token_norm) != len(term) or " " in term:
        return False
    if token_norm.count("*") == len(token_norm):
        return False
    if token_norm[0] != "*" and token_norm[0] != term[0]:
        return False
    return all(ch == "*" or ch == ref for ch, ref in zip(token_norm, term, strict=True))


def _validate_hf_revision(revision: str, *, label: str = "revision") -> str:
    """Require a pinned 40-char lowercase hex commit SHA for Hugging Face loads."""
    rev = revision.strip().lower()
    if not _HEX40_RE.fullmatch(rev):
        raise ValueError(
            f"{label} must be a pinned 40-char lowercase hex commit SHA, got {revision!r}"
        )
    return rev


def load_lexicon_file(path: Path) -> frozenset[str]:
    """Load lowercase terms from a lexicon file, ignoring blank lines and `#` comments."""
    if not path.exists():
        return frozenset()
    terms: set[str] = set()
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        terms.add(_normalize_text(line))
    return frozenset(terms)


class LexiconMatcher:
    """T1 profanity matcher with Unicode normalization, mask handling, and Scunthorpe guard."""

    def __init__(
        self,
        terms: Iterable[str],
        *,
        languages: Sequence[str] = ("en",),
    ) -> None:
        self.languages = tuple(languages)
        normalized = {_normalize_text(t) for t in terms if _normalize_text(t)}
        self._single_terms: frozenset[str] = frozenset(t for t in normalized if " " not in t)
        self._multi_terms: tuple[tuple[str, ...], ...] = tuple(
            sorted(
                (tuple(t.split()) for t in normalized if " " in t),
                key=len,
                reverse=True,
            )
        )
        # Precompute regex pattern strings for whole-word boundary checks (Scunthorpe guard).
        self._single_ascii_terms: frozenset[str] = frozenset(
            _strip_accents(t) for t in self._single_terms if len(t) >= 3
        )
        self._single_raw_set: frozenset[str] = self._single_terms
        self._mask_candidates: tuple[str, ...] = tuple(
            t for t in self._single_terms if len(t) >= 3
        )
        self._mask_candidates_ascii: tuple[tuple[str, str], ...] = tuple(
            (t, _strip_accents(t)) for t in self._mask_candidates
        )

    @classmethod
    def from_files(
        cls,
        *paths: Path,
        languages: Sequence[str] = ("en", "vi"),
    ) -> LexiconMatcher:
        terms: set[str] = set()
        for path in paths:
            terms.update(load_lexicon_file(path))
        return cls(terms, languages=languages)

    @classmethod
    def default(cls, language: str = "en") -> LexiconMatcher:
        lang = (language or "en").lower()
        if lang.startswith("vi"):
            return cls.from_files(DEFAULT_VI_LEXICON_PATH, DEFAULT_EN_LEXICON_PATH, languages=("vi", "en"))
        return cls.from_files(DEFAULT_EN_LEXICON_PATH, languages=("en",))

    def _tokenize(self, text: str) -> list[str]:
        norm = _normalize_text(text)
        tokens: list[str] = []
        for match in _TOKEN_RE.finditer(norm):
            raw = match.group(0)
            deobf = _deobfuscate_token(raw)
            if deobf:
                tokens.append(deobf)
        return tokens

    def _is_single_match(self, token: str) -> bool:
        """Whole-token exact, leetspeak, or masked-pattern match (no substring matching)."""
        if token in self._single_raw_set:
            return True
        if "*" in token:
            token_no_accent = _strip_accents(token)
            return any(
                _matches_masked_term(token, term)
                or _matches_masked_term(token_no_accent, term_no_accent)
                for term, term_no_accent in self._mask_candidates_ascii
            )
        return False

    def matches_text(self, text: str) -> bool:
        """Return True if any whole word or multi-word lexicon phrase matches `text`."""
        return bool(self.find_matched_indices(self._tokenize(text)))

    def matches_word(self, word: str) -> bool:
        """Return True if a single ASR token matches the lexicon (Scunthorpe-safe)."""
        tokens = self._tokenize(word)
        return any(self._is_single_match(tok) for tok in tokens)

    def find_matched_indices(self, tokens: Sequence[str]) -> set[int]:
        """Return indices of tokens participating in a single-word or phrase match."""
        expanded = _expand_tokens_with_origins(tokens)
        norm_tokens = [tok for tok, _ in expanded]
        matched_sub: set[int] = set()
        n = len(norm_tokens)

        for phrase in self._multi_terms:
            plen = len(phrase)
            if plen > n:
                continue
            for idx in range(n - plen + 1):
                window = tuple(norm_tokens[idx : idx + plen])
                if window == phrase:
                    matched_sub.update(range(idx, idx + plen))

        for idx, tok in enumerate(norm_tokens):
            if idx not in matched_sub and self._is_single_match(tok):
                matched_sub.add(idx)

        return {expanded[sub_idx][1] for sub_idx in matched_sub}

    def has_match_in_words(self, words: Sequence[WordTimestamp]) -> bool:
        return bool(self.find_matched_indices([w.word for w in words]))


def _repetition_ratio(text: str) -> float:
    """Fraction of repeated tokens in `text` (0.0 = all unique, 1.0 = all identical)."""
    tokens = [t for t in _normalize_text(text).split() if t]
    if len(tokens) < 4:
        return 0.0
    unique_count = len(set(tokens))
    return 1.0 - (unique_count / len(tokens))


_STRICT_LEXICON_MATCHER = LexiconMatcher(STRICT_UNAMBIGUOUS_TERMS, languages=("en", "vi"))
_VI_SOFT_PHONETIC_MATCHER = LexiconMatcher(VI_SOFT_PHONETIC_TERMS, languages=("vi",))


def _compute_max_new_tokens(chunk_duration_sec: float) -> int:
    """Scale Whisper max_new_tokens dynamically to chunk duration while staying bounded."""
    scaled = math.ceil(max(0.0, chunk_duration_sec) * DEFAULT_WHISPER_TOKENS_PER_SEC)
    return min(
        DEFAULT_WHISPER_MAX_NEW_TOKENS_CAP,
        max(DEFAULT_WHISPER_MIN_MAX_NEW_TOKENS, scaled),
    )


def _collect_bounded_segments(
    segments_iter: Any,
    *,
    max_seek_passes: int = DEFAULT_WHISPER_MAX_SEEK_PASSES,
    max_segments: int = DEFAULT_WHISPER_MAX_SEGMENTS,
    max_decode_sec: float = DEFAULT_WHISPER_MAX_DECODE_SEC_CUDA,
) -> list[Any]:
    """Collect faster-whisper segments with seek-pass, count, and wall-clock bounds."""
    safe_max_seeks = max(1, int(max_seek_passes))
    safe_max_segs = max(1, int(max_segments))
    collected: list[Any] = []
    seen_seeks: set[int] = set()
    t0 = time.perf_counter()
    try:
        for seg in segments_iter:
            raw_seek = getattr(seg, "seek", 0)
            seg_seek = int(raw_seek) if raw_seek is not None else 0
            if collected and seg_seek not in seen_seeks and len(seen_seeks) + 1 > safe_max_seeks:
                logger.warning(
                    "Whisper segment stream truncated (truncated_reason=max_seek_passes, "
                    "seeks=%d, max=%d, collected=%d).",
                    len(seen_seeks) + 1,
                    safe_max_seeks,
                    len(collected),
                )
                break
            seen_seeks.add(seg_seek)
            collected.append(seg)
            if len(collected) >= safe_max_segs:
                logger.warning(
                    "Whisper segment stream truncated (truncated_reason=max_segments, "
                    "collected=%d, max=%d).",
                    len(collected),
                    safe_max_segs,
                )
                break
            elapsed = time.perf_counter() - t0
            if elapsed > max_decode_sec:
                logger.warning(
                    "Whisper segment stream truncated (truncated_reason=max_decode_sec, "
                    "elapsed=%.2fs, max=%.2fs, collected=%d).",
                    elapsed,
                    max_decode_sec,
                    len(collected),
                )
                break
    finally:
        close_fn = getattr(segments_iter, "close", None)
        if callable(close_fn):
            with contextlib.suppress(Exception):
                close_fn()
    return collected


def filter_hallucinated_segments(
    segments: Sequence[TranscriptSegment],
    *,
    no_speech_prob_threshold: float = DEFAULT_NO_SPEECH_PROB_THRESHOLD,
    max_repetition_ratio: float = DEFAULT_MAX_REPETITION_RATIO,
    max_compression_ratio: float = DEFAULT_WHISPER_COMPRESSION_RATIO_THRESHOLD,
) -> list[TranscriptSegment]:
    """T3: Drop Whisper hallucination segments (boilerplate, repetition, high no_speech_prob)."""
    kept: list[TranscriptSegment] = []
    for seg in segments:
        if seg.no_speech_prob > no_speech_prob_threshold:
            continue
        cleaned = _NON_WORD_SPACE_RE.sub("", _normalize_text(seg.text)).strip()
        if not cleaned:
            continue
        if cleaned in _WHISPER_HALLUCINATION_PHRASES:
            continue
        if (
            len(cleaned.split()) <= 18
            and any(sub in cleaned for sub in _WHISPER_HALLUCINATION_SUBSTRINGS)
            and not _STRICT_LEXICON_MATCHER.matches_text(seg.text)
        ):
            continue
        if (
            _repetition_ratio(cleaned) > max_repetition_ratio
            and not _STRICT_LEXICON_MATCHER.matches_text(seg.text)
        ):
            continue
        if (
            seg.compression_ratio > max_compression_ratio
            and not _STRICT_LEXICON_MATCHER.matches_text(seg.text)
        ):
            continue
        kept.append(seg)
    return kept


def split_words_into_sentences(
    words: Sequence[WordTimestamp],
    gap_sec: float = DEFAULT_SENTENCE_GAP_SEC,
    max_words: int = DEFAULT_MAX_WORDS_PER_SENTENCE,
    overlap_words: int = 2,
) -> list[SentenceGroup]:
    """T4: Split ASR word timestamps on silence gaps, sentence punctuation, or max word count."""
    if not words:
        return []
    groups: list[SentenceGroup] = []
    current: list[WordTimestamp] = [words[0]]

    for word in words[1:]:
        prev = current[-1]
        is_gap = (word.start_sec - prev.end_sec) > gap_sec
        is_punct = prev.word.strip().endswith((".", "!", "?"))
        is_max_words = len(current) >= max_words
        if is_gap or is_punct or is_max_words:
            groups.append(
                SentenceGroup(
                    text=" ".join(w.word.strip() for w in current if w.word.strip()),
                    start_sec=current[0].start_sec,
                    end_sec=current[-1].end_sec,
                    words=tuple(current),
                )
            )
            if is_max_words and not is_gap and not is_punct and overlap_words > 0:
                current = [*current[-overlap_words:], word]
            else:
                current = [word]
        else:
            current.append(word)

    if current:
        groups.append(
            SentenceGroup(
                text=" ".join(w.word.strip() for w in current if w.word.strip()),
                start_sec=current[0].start_sec,
                end_sec=current[-1].end_sec,
                words=tuple(current),
            )
        )
    return groups


def clip_spans_to_range(
    spans: Sequence[BeepSpanDomain],
    own_start: float,
    own_end: float,
) -> tuple[BeepSpanDomain, ...]:
    """T2: Clip emitted BeepSpanDomain entries strictly to `[own_start, own_end]`."""
    clipped: list[BeepSpanDomain] = []
    for span in spans:
        start = max(own_start, span.start_sec)
        end = min(own_end, span.end_sec)
        if end > start:
            clipped.append(
                BeepSpanDomain(
                    start_sec=start,
                    end_sec=end,
                    mode=span.mode,
                    word="[REDACTED]",
                )
            )
    return tuple(clipped)


def verify_file_sha256(file_path: Path, expected_sha256: str) -> bool:
    """T5: Constant-time SHA-256 verification for model artifacts (`hmac.compare_digest`)."""
    expected = expected_sha256.strip().lower()
    if not expected or not _HEX64_RE.fullmatch(expected):
        raise ValueError("expected_sha256 must be a non-empty 64-char hex SHA-256 digest")
    if not file_path.is_file():
        raise FileNotFoundError(f"Artifact not found for SHA-256 check: {file_path}")

    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    actual = digest.hexdigest().lower()
    if not hmac.compare_digest(actual, expected):
        raise ValueError(
            f"SHA-256 mismatch for {file_path.name}: expected {expected[:12]}..., got {actual[:12]}..."
        )
    return True


def build_beep_spans(
    sentences: Sequence[SentenceGroup],
    toxic_probs: Sequence[float],
    matcher: LexiconMatcher,
    *,
    own_start: float,
    own_end: float,
    toxic_beep_threshold: float = DEFAULT_TOXIC_BEEP_THRESHOLD,
    toxic_mute_threshold: float = DEFAULT_TOXIC_MUTE_THRESHOLD,
    strict_matcher: LexiconMatcher | None = _STRICT_LEXICON_MATCHER,
    soft_phonetic_matcher: LexiconMatcher | None = None,
    soft_phonetic_threshold: float = DEFAULT_VI_SOFT_PHONETIC_THRESHOLD,
) -> tuple[tuple[BeepSpanDomain, ...], float, ActionType]:
    """T1/T2/T6: Combine RoBERTa toxicity scores and lexicon matches into redacted spans."""
    if len(sentences) != len(toxic_probs):
        raise ValueError("sentences and toxic_probs must have equal length")

    raw_spans: list[BeepSpanDomain] = []
    max_toxic = 0.0

    for sentence, prob in zip(sentences, toxic_probs, strict=True):
        p = float(prob)
        if p > max_toxic:
            max_toxic = p

        words = [w.word for w in sentence.words]
        matched_indices = matcher.find_matched_indices(words)
        strict_indices = (
            strict_matcher.find_matched_indices(words) if strict_matcher is not None else set()
        )
        beep_indices = set(strict_indices)
        if p >= toxic_beep_threshold:
            beep_indices.update(matched_indices - strict_indices)
        if soft_phonetic_matcher is not None and p >= soft_phonetic_threshold:
            beep_indices.update(soft_phonetic_matcher.find_matched_indices(words))
        if beep_indices:
            for idx in sorted(beep_indices):
                w = sentence.words[idx]
                raw_spans.append(
                    BeepSpanDomain(
                        start_sec=w.start_sec,
                        end_sec=max(w.end_sec, w.start_sec + _MIN_WORD_SPAN_SEC),
                        mode=BeepMode.BEEP,
                        word="[REDACTED]",
                    )
                )
        elif p >= toxic_mute_threshold:
            raw_spans.append(
                BeepSpanDomain(
                    start_sec=sentence.start_sec,
                    end_sec=sentence.end_sec,
                    mode=BeepMode.SILENT_MUTE,
                    word="[REDACTED]",
                )
            )

    clipped = clip_spans_to_range(raw_spans, own_start=own_start, own_end=own_end)
    sorted_clipped = sorted(clipped, key=lambda sp: (sp.start_sec, sp.end_sec))
    deduped: list[BeepSpanDomain] = []
    for sp in sorted_clipped:
        if (
            deduped
            and abs(sp.start_sec - deduped[-1].start_sec) < 0.05
            and abs(sp.end_sec - deduped[-1].end_sec) < 0.05
        ):
            if sp.mode is BeepMode.BEEP and deduped[-1].mode is not BeepMode.BEEP:
                deduped[-1] = sp
            continue
        deduped.append(sp)
    result_spans = tuple(deduped)
    action = ActionType.SOFT_INTERVENTION if result_spans else ActionType.ALLOW
    return result_spans, max_toxic, action


def _scan_strict_cross_boundary(
    words: Sequence[WordTimestamp],
    strict_matcher: LexiconMatcher,
    *,
    max_gap_sec: float = 1.0,
    own_start: float,
    own_end: float,
) -> tuple[BeepSpanDomain, ...]:
    """Scan full word stream for strict terms spanning sentence/punctuation boundaries."""
    if not words:
        return ()
    expanded = _expand_tokens_with_origins([w.word for w in words])
    if not expanded:
        return ()
    norm_tokens = [tok for tok, _ in expanded]
    n = len(norm_tokens)
    matched_orig: set[int] = set()

    for phrase in strict_matcher._multi_terms:
        plen = len(phrase)
        if plen > n:
            continue
        for idx in range(n - plen + 1):
            if tuple(norm_tokens[idx : idx + plen]) != phrase:
                continue
            gap_ok = True
            for j in range(1, plen):
                prev_orig = expanded[idx + j - 1][1]
                curr_orig = expanded[idx + j][1]
                if curr_orig != prev_orig and (
                    words[curr_orig].start_sec - words[prev_orig].end_sec > max_gap_sec
                ):
                    gap_ok = False
                    break
            if gap_ok:
                for j in range(plen):
                    matched_orig.add(expanded[idx + j][1])

    for tok, orig_idx in expanded:
        if orig_idx not in matched_orig and strict_matcher._is_single_match(tok):
            matched_orig.add(orig_idx)

    if not matched_orig:
        return ()
    raw_spans = [
        BeepSpanDomain(
            start_sec=words[orig_idx].start_sec,
            end_sec=max(words[orig_idx].end_sec, words[orig_idx].start_sec + _MIN_WORD_SPAN_SEC),
            mode=BeepMode.BEEP,
            word="[REDACTED]",
        )
        for orig_idx in sorted(matched_orig)
    ]
    return clip_spans_to_range(raw_spans, own_start=own_start, own_end=own_end)


def _softmax_prob_toxic(logits: Sequence[float]) -> float:
    """Return P(toxic) for 1-logit binary, 2-class [neutral, toxic], or 3-class [clean, off, hate]."""
    vals = [float(v) for v in logits]
    if len(vals) == 1:
        x = max(-60.0, min(60.0, vals[0]))
        return 1.0 / (1.0 + math.exp(-x))
    if len(vals) < 2:
        return 0.0
    max_v = max(vals)
    exps = [math.exp(v - max_v) for v in vals]
    total = sum(exps)
    return sum(exps[1:]) / total if total > 0.0 else 0.0


def _build_ort_session_options(intra_threads: int = 2, inter_threads: int = 1) -> Any:
    """Build ONNX Runtime SessionOptions tuned for bounded CPU thread usage."""
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = intra_threads
    opts.inter_op_num_threads = inter_threads
    opts.enable_mem_pattern = True
    return opts


def _load_tokenizer_for_onnx(onnx_path: Path, model_id: str, revision: str) -> Any:
    """Load tokenizer from sibling local files if present, otherwise pinned HF repo."""
    from transformers import AutoTokenizer

    parent = onnx_path.parent
    if (parent / "tokenizer.json").exists() or (parent / "sentencepiece.bpe.model").exists():
        # Local sibling dir of a SHA-256 verified ONNX artifact; local_files_only blocks hub fetches.
        return AutoTokenizer.from_pretrained(  # nosec B615
            str(parent),
            local_files_only=True,
            trust_remote_code=False,
        )
    validated_rev = _validate_hf_revision(revision, label="revision")
    return AutoTokenizer.from_pretrained(
        model_id,
        revision=validated_rev,
        trust_remote_code=False,
    )


class HybridTranscriptEngine:
    """Production TranscriptEngine: faster-whisper + EN RoBERTa + optional VI ViSoBERT."""

    def __init__(
        self,
        *,
        device: str = "cpu",
        whisper_device: str | None = None,
        whisper_model: str = DEFAULT_WHISPER_MODEL,
        whisper_revision: str = DEFAULT_WHISPER_REVISION,
        vi_asr_backend: str = "phowhisper",
        gipformer_variant: str = "int8",
        gipformer_model_dir: str = "",
        vi_whisper_model: str = "",
        vi_whisper_revision: str = "",
        roberta_onnx_path: str = "",
        roberta_onnx_sha256: str = "",
        allow_unverified_onnx: bool = False,
        roberta_model_id: str = DEFAULT_ROBERTA_MODEL_ID,
        roberta_revision: str = DEFAULT_ROBERTA_REVISION,
        visobert_onnx_path: str = "",
        visobert_onnx_sha256: str = "",
        visobert_model_id: str = DEFAULT_VISOBERT_MODEL_ID,
        visobert_revision: str = DEFAULT_VISOBERT_REVISION,
        toxic_beep_threshold: float = DEFAULT_TOXIC_BEEP_THRESHOLD,
        toxic_mute_threshold: float = DEFAULT_TOXIC_MUTE_THRESHOLD,
        vi_toxic_beep_threshold: float = DEFAULT_VI_TOXIC_BEEP_THRESHOLD,
        vi_toxic_mute_threshold: float = DEFAULT_VI_TOXIC_MUTE_THRESHOLD,
        whisper_auto_detect_lang: bool = DEFAULT_WHISPER_AUTO_DETECT_LANG,
        whisper_cpu_threads: int = 4,
        en_lexicon_path: Path = DEFAULT_EN_LEXICON_PATH,
        vi_lexicon_path: Path = DEFAULT_VI_LEXICON_PATH,
    ) -> None:
        self._device = device.lower()
        self._whisper_device = (
            whisper_device.strip().lower()
            if whisper_device and whisper_device.strip()
            else self._device
        )
        norm_vi_backend = vi_asr_backend.strip().lower()
        if norm_vi_backend not in VALID_VI_ASR_BACKENDS:
            raise ValueError(
                f"Unsupported vi_asr_backend: {vi_asr_backend!r}; expected one of {VALID_VI_ASR_BACKENDS}"
            )
        norm_gipformer_variant = gipformer_variant.strip().lower()
        if norm_gipformer_variant not in ("int8", "fp32"):
            raise ValueError(
                f"Unsupported gipformer_variant: {gipformer_variant!r}; expected 'int8' or 'fp32'"
            )
        self._vi_asr_backend = norm_vi_backend
        self._gipformer_variant = norm_gipformer_variant
        self._gipformer_model_dir = gipformer_model_dir.strip()
        self._whisper_vi_device: str = "cpu"
        self._whisper_model_name = whisper_model
        self._whisper_revision = whisper_revision
        self._vi_whisper_model_name = vi_whisper_model.strip()
        self._vi_whisper_revision = vi_whisper_revision.strip()
        self._roberta_onnx_path = roberta_onnx_path
        self._roberta_onnx_sha256 = roberta_onnx_sha256
        self._allow_unverified_onnx = allow_unverified_onnx
        self._roberta_model_id = roberta_model_id
        self._roberta_revision = roberta_revision
        self._visobert_onnx_path = visobert_onnx_path
        self._visobert_onnx_sha256 = visobert_onnx_sha256
        self._visobert_model_id = visobert_model_id
        self._visobert_revision = visobert_revision
        self._toxic_beep_threshold = toxic_beep_threshold
        self._toxic_mute_threshold = toxic_mute_threshold
        self._vi_toxic_beep_threshold = vi_toxic_beep_threshold
        self._vi_toxic_mute_threshold = vi_toxic_mute_threshold
        self._whisper_auto_detect_lang = whisper_auto_detect_lang
        self._whisper_cpu_threads = max(1, min(8, int(whisper_cpu_threads)))

        self._matchers: dict[str, LexiconMatcher] = {
            "en": LexiconMatcher.from_files(en_lexicon_path, languages=("en",)),
            "vi": LexiconMatcher.from_files(vi_lexicon_path, en_lexicon_path, languages=("vi", "en")),
            "strict": _STRICT_LEXICON_MATCHER,
        }
        self._whisper: Any = None
        self._whisper_vi: Any | None = None
        self._gipformer_vi: Any | None = None
        self._tokenizer: Any = None
        self._onnx_session: Any = None
        self._roberta_torch: Any = None
        self._vi_tokenizer: Any = None
        self._vi_onnx_session: Any = None
        self._vi_torch: Any = None
        self._en_ready = False
        self._vi_ready = False
        self._is_ready = False

        self._lang_lock = threading.Lock()
        self._sticky_langs: OrderedDict[str, str] = OrderedDict()
        self._pending_langs: OrderedDict[str, tuple[str, int]] = OrderedDict()
        self._low_logprob_streaks: OrderedDict[str, int] = OrderedDict()
        self._rejected_lang_hints: OrderedDict[str, str] = OrderedDict()

    @property
    def is_ready(self) -> bool:
        return self._is_ready

    @property
    def en_ready(self) -> bool:
        return self._en_ready

    @property
    def vi_ready(self) -> bool:
        return self._vi_ready

    @property
    def vi_asr_ready(self) -> bool:
        return self._gipformer_vi is not None or self._whisper_vi is not None

    @property
    def whisper_device(self) -> str:
        return self._whisper_device

    def _resolve_whisper_routing(
        self,
        audio_lang: str | None,
        *,
        video_id: str | None = None,
        audio_lang_source: str | None = None,
        touch_lru: bool = True,
    ) -> tuple[str | None, bool, bool, str | None, str | None]:
        """Resolve effective Whisper language and VI-ASR selection from a single source of truth."""
        normalized_lang: str | None = None
        if audio_lang is not None:
            candidate = audio_lang.strip().lower()
            if candidate in _WHISPER_LANG_ALLOWLIST:
                normalized_lang = candidate

        sticky_lang = (
            self._get_sticky_lang(video_id, touch_lru=touch_lru)
            if video_id and self._whisper_auto_detect_lang
            else None
        )
        hint_allowed = bool(
            audio_lang_source in {"metadata", "title"}
            and normalized_lang in {"vi", "en"}
            and not self._is_hint_rejected(video_id, normalized_lang, touch_lru=touch_lru)
        )
        if sticky_lang is not None:
            whisper_lang: str | None = sticky_lang
        elif hint_allowed:
            whisper_lang = normalized_lang
        elif self._whisper_auto_detect_lang:
            whisper_lang = None
        else:
            whisper_lang = normalized_lang

        use_vi_asr = (
            self._gipformer_vi is not None or self._whisper_vi is not None
        ) and whisper_lang == "vi"
        return whisper_lang, use_vi_asr, hint_allowed, sticky_lang, normalized_lang

    def uses_gpu_for_lang(
        self,
        audio_lang: str | None,
        *,
        video_id: str | None = None,
        audio_lang_source: str | None = None,
    ) -> bool:
        """Return True when the Whisper model active for `audio_lang` runs on CUDA."""
        _, use_vi_asr, _, _, _ = self._resolve_whisper_routing(
            audio_lang,
            video_id=video_id,
            audio_lang_source=audio_lang_source,
            touch_lru=False,
        )
        return (self._whisper_vi_device if use_vi_asr else self._whisper_device) == "cuda"

    def _get_sticky_lang(self, video_id: str | None, *, touch_lru: bool = True) -> str | None:
        if not video_id:
            return None
        with self._lang_lock:
            lang = self._sticky_langs.get(video_id)
            if lang is not None and touch_lru:
                self._sticky_langs.move_to_end(video_id)
            return lang

    def _record_lang_observation(
        self,
        video_id: str | None,
        lang: str,
        lang_prob: float,
        has_clean_speech: bool,
    ) -> None:
        if not video_id or not has_clean_speech:
            return
        norm_lang = lang.strip().lower()[:2]
        if norm_lang not in {"en", "vi"} or lang_prob < DEFAULT_STICKY_LANG_MIN_PROB:
            return
        with self._lang_lock:
            if video_id in self._sticky_langs:
                self._sticky_langs.move_to_end(video_id)
                return
            prev = self._pending_langs.get(video_id)
            count = prev[1] + 1 if prev is not None and prev[0] == norm_lang else 1
            if count >= DEFAULT_STICKY_LANG_REQUIRED_CHUNKS:
                self._pending_langs.pop(video_id, None)
                self._sticky_langs[video_id] = norm_lang
                self._sticky_langs.move_to_end(video_id)
                while len(self._sticky_langs) > DEFAULT_STICKY_LANG_MAX_VIDEOS:
                    self._sticky_langs.popitem(last=False)
            else:
                self._pending_langs[video_id] = (norm_lang, count)
                self._pending_langs.move_to_end(video_id)
                while len(self._pending_langs) > DEFAULT_STICKY_LANG_MAX_VIDEOS:
                    self._pending_langs.popitem(last=False)

    def _reset_sticky_lang(self, video_id: str | None) -> None:
        if not video_id:
            return
        with self._lang_lock:
            self._sticky_langs.pop(video_id, None)
            self._pending_langs.pop(video_id, None)

    def _is_hint_rejected(
        self, video_id: str | None, lang: str | None, *, touch_lru: bool = True
    ) -> bool:
        if not video_id or not lang:
            return False
        with self._lang_lock:
            rejected = self._rejected_lang_hints.get(video_id)
            if rejected is not None and touch_lru:
                self._rejected_lang_hints.move_to_end(video_id)
            return rejected == lang

    def _mark_hint_rejected(self, video_id: str, lang: str) -> None:
        with self._lang_lock:
            self._rejected_lang_hints[video_id] = lang
            self._rejected_lang_hints.move_to_end(video_id)
            while len(self._rejected_lang_hints) > DEFAULT_STICKY_LANG_MAX_VIDEOS:
                self._rejected_lang_hints.popitem(last=False)

    def _update_lang_escape_hatch(
        self,
        video_id: str,
        *,
        mean_logprob: float,
        word_count: int,
        sticky_lang: str | None,
        hint_allowed: bool,
        audio_lang_source: str | None,
        normalized_lang: str | None,
    ) -> bool:
        """Track consecutive low-logprob speech chunks and reset sticky/hint when triggered."""
        if word_count < DEFAULT_MIN_WORDS_FOR_LANG_RESET:
            return False
        if sticky_lang is None and hint_allowed and audio_lang_source == "metadata":
            thr = DEFAULT_METADATA_LANG_RESET_AVG_LOGPROB
            req_streak = DEFAULT_METADATA_LANG_RESET_STREAK
        else:
            thr = DEFAULT_STICKY_LANG_RESET_AVG_LOGPROB
            req_streak = DEFAULT_STICKY_LANG_RESET_STREAK

        triggered = False
        with self._lang_lock:
            if mean_logprob < thr:
                streak = self._low_logprob_streaks.get(video_id, 0) + 1
                if streak >= req_streak:
                    self._low_logprob_streaks.pop(video_id, None)
                    if sticky_lang is not None:
                        self._sticky_langs.pop(video_id, None)
                        self._pending_langs.pop(video_id, None)
                    if hint_allowed and normalized_lang:
                        self._rejected_lang_hints[video_id] = normalized_lang
                        self._rejected_lang_hints.move_to_end(video_id)
                        while len(self._rejected_lang_hints) > DEFAULT_STICKY_LANG_MAX_VIDEOS:
                            self._rejected_lang_hints.popitem(last=False)
                    triggered = True
                else:
                    self._low_logprob_streaks[video_id] = streak
                    self._low_logprob_streaks.move_to_end(video_id)
                    while len(self._low_logprob_streaks) > DEFAULT_STICKY_LANG_MAX_VIDEOS:
                        self._low_logprob_streaks.popitem(last=False)
            else:
                self._low_logprob_streaks[video_id] = 0
                self._low_logprob_streaks.move_to_end(video_id)
                while len(self._low_logprob_streaks) > DEFAULT_STICKY_LANG_MAX_VIDEOS:
                    self._low_logprob_streaks.popitem(last=False)
        return triggered

    def load(self) -> None:
        """Load ASR and toxicity models using lazy imports."""
        from faster_whisper import WhisperModel
        from transformers import AutoTokenizer

        def _load_whisper_with_cpu_fallback(target: str, label: str) -> tuple[Any, str]:
            if self._whisper_device == "cuda":
                try:
                    model = WhisperModel(
                        target,
                        device="cuda",
                        compute_type="int8_float16",
                    )
                    # Force CTranslate2 to load cuBLAS/cuDNN now so missing libs fail over
                    # to CPU during startup instead of raising 500 on live user requests.
                    import numpy as np

                    silence = np.zeros(8_000, dtype=np.float32)
                    probe_segments, _ = model.transcribe(
                        silence,
                        language="vi" if label == "vi" else "en",
                        beam_size=1,
                        best_of=1,
                        vad_filter=False,
                    )
                    next(iter(probe_segments), None)
                    return model, "cuda"
                except (RuntimeError, OSError, ValueError) as exc:
                    short_msg = str(exc).replace("\n", " ")[:180]
                    logger.warning(
                        "Whisper (%s) failed on CUDA (%s: %s); falling back to CPU int8.",
                        label,
                        type(exc).__name__,
                        short_msg,
                    )
            return (
                WhisperModel(
                    target,
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=self._whisper_cpu_threads,
                ),
                "cpu",
            )

        whisper_target = self._whisper_model_name
        whisper_rev = self._whisper_revision.strip().lower()
        if not Path(whisper_target).is_dir() and whisper_rev and whisper_rev != "main":
            whisper_rev = _validate_hf_revision(whisper_rev, label="whisper_revision")
            from huggingface_hub import snapshot_download

            repo_id = (
                whisper_target
                if "/" in whisper_target
                else f"Systran/faster-whisper-{whisper_target}"
            )
            whisper_target = snapshot_download(repo_id=repo_id, revision=whisper_rev)

        self._whisper, self._whisper_device = _load_whisper_with_cpu_fallback(
            whisper_target, "multilingual"
        )
        gc.collect()

        if self._vi_asr_backend == "gipformer":
            try:
                from childsafe_api.adapters.gipformer_asr import GipFormerAsrModel

                gipformer = GipFormerAsrModel(
                    variant=self._gipformer_variant,  # type: ignore[arg-type]
                    model_dir=self._gipformer_model_dir or None,
                    num_threads=self._whisper_cpu_threads,
                    beam_size=4,
                )
                gipformer.load()
                self._gipformer_vi = gipformer
                self._whisper_vi = None
                self._whisper_vi_device = "cpu"
                gc.collect()
            except Exception as exc:
                short_msg = str(exc).replace("\n", " ")[:180]
                logger.warning(
                    "GipFormer VI ASR failed to load (%s: %s); falling back to multilingual Whisper.",
                    type(exc).__name__,
                    short_msg,
                )
                self._gipformer_vi = None
                self._whisper_vi = None
                self._whisper_vi_device = "cpu"
        elif self._vi_whisper_model_name:
            try:
                if Path(self._vi_whisper_model_name).is_dir():
                    vi_target = self._vi_whisper_model_name
                else:
                    vi_rev = _validate_hf_revision(
                        self._vi_whisper_revision, label="vi_whisper_revision"
                    )
                    from huggingface_hub import snapshot_download

                    vi_target = snapshot_download(
                        repo_id=self._vi_whisper_model_name,
                        revision=vi_rev,
                    )
                self._whisper_vi, self._whisper_vi_device = _load_whisper_with_cpu_fallback(
                    vi_target, "vi"
                )
                gc.collect()
            except Exception as exc:
                short_msg = str(exc).replace("\n", " ")[:180]
                logger.warning(
                    "VI ASR model failed to load (%s: %s); falling back to multilingual Whisper.",
                    type(exc).__name__,
                    short_msg,
                )
                self._whisper_vi = None
                self._whisper_vi_device = "cpu"

        # --- EN RoBERTa ---
        if self._device == "cpu" and self._roberta_onnx_path:
            onnx_path = Path(self._roberta_onnx_path)
            if not onnx_path.is_file():
                raise FileNotFoundError(f"ONNX model artifact not found: {onnx_path}")
            if not self._allow_unverified_onnx or self._roberta_onnx_sha256:
                verify_file_sha256(onnx_path, self._roberta_onnx_sha256)
            import onnxruntime as ort

            self._tokenizer = _load_tokenizer_for_onnx(
                onnx_path,
                self._roberta_model_id,
                self._roberta_revision,
            )
            self._onnx_session = ort.InferenceSession(
                str(onnx_path),
                sess_options=_build_ort_session_options(2, 1),
                providers=["CPUExecutionProvider"],
            )
        else:
            import torch
            from transformers import AutoModelForSequenceClassification

            roberta_rev = _validate_hf_revision(
                self._roberta_revision, label="roberta_revision"
            )
            self._tokenizer = AutoTokenizer.from_pretrained(
                self._roberta_model_id,
                revision=roberta_rev,
                trust_remote_code=False,
            )
            model = AutoModelForSequenceClassification.from_pretrained(
                self._roberta_model_id,
                revision=roberta_rev,
                trust_remote_code=False,
                use_safetensors=True,
            )
            if self._device == "cuda" and torch.cuda.is_available():
                self._roberta_torch = model.to("cuda", dtype=torch.float16).eval()
            else:
                self._roberta_torch = model.to("cpu", dtype=torch.float32).eval()
        self._en_ready = True

        # --- VI ViSoBERT (optional on CPU; never crashes EN if unconfigured) ---
        if self._device == "cpu":
            if self._visobert_onnx_path:
                vi_onnx_path = Path(self._visobert_onnx_path)
                if not vi_onnx_path.is_file():
                    raise FileNotFoundError(f"ViSoBERT ONNX artifact not found: {vi_onnx_path}")
                if not self._allow_unverified_onnx or self._visobert_onnx_sha256:
                    verify_file_sha256(vi_onnx_path, self._visobert_onnx_sha256)
                import onnxruntime as ort

                self._vi_tokenizer = _load_tokenizer_for_onnx(
                    vi_onnx_path,
                    self._visobert_model_id,
                    self._visobert_revision,
                )
                self._vi_onnx_session = ort.InferenceSession(
                    str(vi_onnx_path),
                    sess_options=_build_ort_session_options(2, 1),
                    providers=["CPUExecutionProvider"],
                )
                self._vi_ready = True
            else:
                logger.warning(
                    "visobert_onnx_path is empty on CPU; Vietnamese classifier disabled "
                    "(strict unambiguous lexicon fallback active)."
                )
                self._vi_ready = False
        else:
            import torch
            from transformers import AutoModelForSequenceClassification

            visobert_rev = _validate_hf_revision(
                self._visobert_revision, label="visobert_revision"
            )
            self._vi_tokenizer = AutoTokenizer.from_pretrained(
                self._visobert_model_id,
                revision=visobert_rev,
                trust_remote_code=False,
            )
            vi_model = AutoModelForSequenceClassification.from_pretrained(
                self._visobert_model_id,
                revision=visobert_rev,
                trust_remote_code=False,
                use_safetensors=True,
            )
            if torch.cuda.is_available():
                self._vi_torch = vi_model.to("cuda", dtype=torch.float16).eval()
            else:
                self._vi_torch = vi_model.to("cpu", dtype=torch.float32).eval()
            self._vi_ready = True

        self._is_ready = True

    @staticmethod
    def _run_classifier_sync(
        texts: Sequence[str],
        tokenizer: Any,
        onnx_session: Any,
        torch_model: Any,
    ) -> list[float]:
        if not texts:
            return []
        if onnx_session is not None:
            import numpy as np

            probs: list[float] = []
            for text in texts:
                encoded = tokenizer(
                    text,
                    truncation=True,
                    max_length=128,
                    return_tensors="np",
                )
                ort_inputs = {
                    "input_ids": encoded["input_ids"].astype(np.int64),
                    "attention_mask": encoded["attention_mask"].astype(np.int64),
                }
                logits = onnx_session.run(None, ort_inputs)[0][0]
                probs.append(_softmax_prob_toxic(logits))
            return probs

        import torch

        probs = []
        target_device = next(torch_model.parameters()).device
        with torch.inference_mode():
            for text in texts:
                encoded = tokenizer(
                    text,
                    truncation=True,
                    max_length=128,
                    return_tensors="pt",
                )
                encoded = {k: v.to(target_device) for k, v in encoded.items()}
                logits = torch_model(**encoded).logits[0].float().cpu().tolist()
                probs.append(_softmax_prob_toxic(logits))
        return probs

    def _score_en_sync(self, texts: Sequence[str]) -> list[float]:
        return self._run_classifier_sync(
            texts,
            self._tokenizer,
            self._onnx_session,
            self._roberta_torch,
        )

    def _score_vi_sync(self, texts: Sequence[str]) -> list[float]:
        return self._run_classifier_sync(
            texts,
            self._vi_tokenizer,
            self._vi_onnx_session,
            self._vi_torch,
        )

    def _score_toxicity_sync(self, texts: Sequence[str]) -> list[float]:
        return self._score_en_sync(texts)

    def _score_text_batch_sync(
        self,
        texts: Sequence[str],
        *,
        lang: str = "auto",
    ) -> tuple[list[float], list[str]]:
        if not texts:
            return [], []

        has_en = self._onnx_session is not None or self._roberta_torch is not None
        has_vi = self._vi_onnx_session is not None or self._vi_torch is not None
        if not has_en and not has_vi:
            from childsafe_api.core.errors import AppError

            raise AppError(
                "Transcript classifiers warming up",
                error_code="SERVICE_WARMING_UP",
                status_code=503,
            )

        norm_lang = (lang or "auto").strip().lower()
        langs: list[str] = []
        vi_indices: list[int] = []
        en_indices: list[int] = []

        for idx, text in enumerate(texts):
            if norm_lang == "vi":
                item_lang = "vi"
            elif norm_lang == "en":
                item_lang = "en"
            else:
                item_lang = detect_text_lang(text)
            langs.append(item_lang)
            if not text.strip():
                continue
            if item_lang == "vi":
                vi_indices.append(idx)
            else:
                en_indices.append(idx)

        probs = [0.0] * len(texts)
        if vi_indices:
            vi_texts = [texts[i] for i in vi_indices]
            vi_scores = self._score_vi_sync(vi_texts) if has_vi else self._score_en_sync(vi_texts)
            for idx, score in zip(vi_indices, vi_scores, strict=True):
                probs[idx] = max(0.0, min(1.0, float(score)))
        if en_indices:
            en_texts = [texts[i] for i in en_indices]
            en_scores = self._score_en_sync(en_texts) if has_en else self._score_vi_sync(en_texts)
            for idx, score in zip(en_indices, en_scores, strict=True):
                probs[idx] = max(0.0, min(1.0, float(score)))

        return probs, langs

    async def score_text_batch(
        self,
        texts: Sequence[str],
        *,
        lang: str = "auto",
    ) -> tuple[list[float], list[str]]:
        """Score a batch of short comments on CPU ONNX without acquiring the GPU lock."""
        return await asyncio.to_thread(self._score_text_batch_sync, texts, lang=lang)

    def _infer_chunk_sync(
        self,
        pcm_bytes: bytes,
        chunk_start_sec: float,
        chunk_end_sec: float,
        audio_lang: str | None = None,
        video_id: str | None = None,
        *,
        audio_lang_source: str | None = None,
    ) -> TranscriptOutput:
        import numpy as np

        whisper_lang, use_vi_asr, hint_allowed, sticky_lang, normalized_lang = (
            self._resolve_whisper_routing(
                audio_lang,
                video_id=video_id,
                audio_lang_source=audio_lang_source,
                touch_lru=True,
            )
        )
        lang_hint = normalized_lang or "en"
        if not pcm_bytes:
            return TranscriptOutput(language=lang_hint, action=ActionType.ALLOW, toxic_prob=0.0)
        if len(pcm_bytes) > MAX_PCM_BYTES:
            raise ValueError(
                f"pcm_bytes exceeds MAX_PCM_BYTES ({MAX_PCM_BYTES}), got {len(pcm_bytes)}"
            )

        if self._whisper is None:
            raise RuntimeError("HybridTranscriptEngine is not loaded. Call load() first.")

        if len(pcm_bytes) % 4 != 0:
            pcm_bytes = pcm_bytes[: len(pcm_bytes) - (len(pcm_bytes) % 4)]
        if not pcm_bytes:
            return TranscriptOutput(language=lang_hint, action=ActionType.ALLOW, toxic_prob=0.0)
        audio_np = np.frombuffer(pcm_bytes, dtype=np.float32)
        if not np.all(np.isfinite(audio_np)):
            audio_np = np.nan_to_num(audio_np, nan=0.0, posinf=0.0, neginf=0.0)
        if audio_np.size == 0 or float(np.max(np.abs(audio_np))) < 1e-5:
            return TranscriptOutput(language=lang_hint, action=ActionType.ALLOW, toxic_prob=0.0)

        if use_vi_asr and self._gipformer_vi is not None:
            segments = self._gipformer_vi.transcribe_chunk(
                audio_np,
                chunk_start_sec=chunk_start_sec,
                sample_rate=16000,
            )
            detected_lang = "vi"
            lang_prob = 1.0
        else:
            active_whisper = self._whisper_vi if use_vi_asr else self._whisper
            active_device = self._whisper_vi_device if use_vi_asr else self._whisper_device
            beam_size = (
                DEFAULT_WHISPER_BEAM_SIZE_CUDA
                if active_device == "cuda"
                else DEFAULT_WHISPER_BEAM_SIZE_CPU
            )
            max_decode_sec = (
                DEFAULT_WHISPER_MAX_DECODE_SEC_CUDA
                if active_device == "cuda"
                else DEFAULT_WHISPER_MAX_DECODE_SEC_CPU
            )
            max_new_tokens = _compute_max_new_tokens(chunk_end_sec - chunk_start_sec)
            use_vad = _should_use_vad_filter(audio_np)
            transcribe_kwargs: dict[str, Any] = {
                "language": whisper_lang,
                "beam_size": beam_size,
                "best_of": 1,
                "temperature": 0.0,
                "max_new_tokens": max_new_tokens,
                "repetition_penalty": DEFAULT_WHISPER_REPETITION_PENALTY,
                "no_repeat_ngram_size": DEFAULT_WHISPER_NO_REPEAT_NGRAM_SIZE,
                "compression_ratio_threshold": DEFAULT_WHISPER_COMPRESSION_RATIO_THRESHOLD,
                "word_timestamps": True,
                "vad_filter": use_vad,
                "condition_on_previous_text": False,
            }
            if use_vad:
                transcribe_kwargs["vad_parameters"] = {
                    "threshold": DEFAULT_VAD_THRESHOLD,
                    "min_silence_duration_ms": DEFAULT_VAD_MIN_SILENCE_MS,
                    "speech_pad_ms": DEFAULT_VAD_SPEECH_PAD_MS,
                    "min_speech_duration_ms": DEFAULT_VAD_MIN_SPEECH_MS,
                }

            try:
                raw_segments, info = active_whisper.transcribe(audio_np, **transcribe_kwargs)
                raw_segments = _collect_bounded_segments(
                    raw_segments,
                    max_seek_passes=DEFAULT_WHISPER_MAX_SEEK_PASSES,
                    max_segments=DEFAULT_WHISPER_MAX_SEGMENTS,
                    max_decode_sec=max_decode_sec,
                )
            except RuntimeError as exc:
                msg = str(exc).lower()
                if active_device == "cuda" and (
                    "out of memory" in msg or "cuda" in msg or "cublas" in msg
                ):
                    logger.warning(
                        "Whisper CUDA runtime error (%s); clearing CUDA cache.",
                        str(exc).replace("\n", " ")[:180],
                    )
                    with contextlib.suppress(Exception):
                        import torch

                        torch.cuda.empty_cache()
                raise
            detected_lang = str(getattr(info, "language", None) or whisper_lang or lang_hint).lower()
            lang_prob = float(getattr(info, "language_probability", 1.0))

            segments = []
            for seg in raw_segments:
                raw_words = tuple(
                    WordTimestamp(
                        word=str(w.word),
                        start_sec=chunk_start_sec + float(w.start),
                        end_sec=chunk_start_sec + float(w.end),
                    )
                    for w in (getattr(seg, "words", None) or ())
                )
                words = _merge_subword_timestamps(raw_words)
                segments.append(
                    TranscriptSegment(
                        text=str(getattr(seg, "text", "")),
                        start_sec=chunk_start_sec + _safe_float(getattr(seg, "start", 0.0)),
                        end_sec=chunk_start_sec + _safe_float(getattr(seg, "end", 0.0)),
                        no_speech_prob=_safe_float(getattr(seg, "no_speech_prob", 0.0)),
                        avg_logprob=_safe_float(getattr(seg, "avg_logprob", 0.0)),
                        compression_ratio=_safe_float(getattr(seg, "compression_ratio", 0.0)),
                        words=words,
                    )
                )

        clean_segments = filter_hallucinated_segments(segments)
        has_clean_speech = len(clean_segments) > 0
        all_words = [w for seg in clean_segments for w in seg.words]
        if video_id and has_clean_speech and (sticky_lang is not None or hint_allowed):
            mean_logprob = sum(s.avg_logprob for s in clean_segments) / len(clean_segments)
            self._update_lang_escape_hatch(
                video_id,
                mean_logprob=mean_logprob,
                word_count=len(all_words),
                sticky_lang=sticky_lang,
                hint_allowed=hint_allowed,
                audio_lang_source=audio_lang_source,
                normalized_lang=normalized_lang,
            )
        elif self._whisper_auto_detect_lang and video_id and sticky_lang is None and not hint_allowed:
            self._record_lang_observation(video_id, detected_lang, lang_prob, has_clean_speech)

        sentences = split_words_into_sentences(all_words, gap_sec=DEFAULT_SENTENCE_GAP_SEC)
        if not sentences:
            return TranscriptOutput(language=detected_lang, action=ActionType.ALLOW, toxic_prob=0.0)
        if len(sentences) > MAX_SENTENCES_PER_CHUNK:
            sentences = sentences[:MAX_SENTENCES_PER_CHUNK]

        if (
            detected_lang.startswith("vi")
            and lang_prob >= DEFAULT_MIN_LANG_CONFIDENCE
            and self.vi_ready
        ):
            toxic_probs = self._score_vi_sync([s.text for s in sentences])
            matcher = self._matchers["vi"]
            beep_thr = self._vi_toxic_beep_threshold
            mute_thr = self._vi_toxic_mute_threshold
            soft_matcher: LexiconMatcher | None = _VI_SOFT_PHONETIC_MATCHER
        elif (
            detected_lang.startswith("en")
            and lang_prob >= DEFAULT_MIN_LANG_CONFIDENCE
            and self.en_ready
        ):
            toxic_probs = self._score_en_sync([s.text for s in sentences])
            matcher = self._matchers["en"]
            beep_thr = self._toxic_beep_threshold
            mute_thr = self._toxic_mute_threshold
            soft_matcher = None
        else:
            toxic_probs = [0.0] * len(sentences)
            matcher = self._matchers["strict"]
            beep_thr = 0.0
            mute_thr = 1.1
            soft_matcher = None

        spans, max_toxic, action = build_beep_spans(
            sentences,
            toxic_probs,
            matcher,
            own_start=chunk_start_sec,
            own_end=chunk_end_sec,
            toxic_beep_threshold=beep_thr,
            toxic_mute_threshold=mute_thr,
            soft_phonetic_matcher=soft_matcher,
            soft_phonetic_threshold=DEFAULT_VI_SOFT_PHONETIC_THRESHOLD,
        )
        cross_spans = _scan_strict_cross_boundary(
            all_words,
            self._matchers["strict"],
            max_gap_sec=1.0,
            own_start=chunk_start_sec,
            own_end=chunk_end_sec,
        )
        if cross_spans:
            merged_spans = list(spans)
            for csp in cross_spans:
                if not any(abs(csp.start_sec - sp.start_sec) < 0.05 for sp in merged_spans):
                    merged_spans.append(csp)
            merged_spans.sort(key=lambda sp: (sp.start_sec, sp.end_sec))
            spans = tuple(merged_spans)
            action = ActionType.SOFT_INTERVENTION
        return TranscriptOutput(
            language=detected_lang,
            action=action,
            toxic_prob=max_toxic,
            beep_spans=spans,
        )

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
        """Run VAD + ASR + Toxicity + Lexicon moderation off the event loop."""
        return await asyncio.to_thread(
            self._infer_chunk_sync,
            pcm_bytes,
            chunk_start_sec,
            chunk_end_sec,
            audio_lang,
            video_id,
            audio_lang_source=audio_lang_source,
        )
