"""Hybrid Transcript Engine with hardening layers T1–T6 (ADR-006, DD-16).

All pure helper functions (`LexiconMatcher`, `filter_hallucinated_segments`,
`split_words_into_sentences`, `clip_spans_to_range`, `verify_file_sha256`,
`build_beep_spans`) work with zero heavy ML imports so unit tests can verify
T1–T6 directly without installing `ml` extras.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import math
import re
import unicodedata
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

DEFAULT_ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
DEFAULT_EN_LEXICON_PATH = DEFAULT_ASSETS_DIR / "ldnoobw_en.txt"
DEFAULT_VI_LEXICON_PATH = DEFAULT_ASSETS_DIR / "ldnoobw_vi.txt"
DEFAULT_WHISPER_MODEL = "small"
DEFAULT_WHISPER_REVISION = "main"
DEFAULT_ROBERTA_MODEL_ID = "s-nlp/roberta_toxicity_classifier"
DEFAULT_ROBERTA_REVISION = "048c25bb1e199b98802784f96325f4840f22145d"

MAX_PCM_BYTES = 2 * 1024 * 1024
MAX_SENTENCES_PER_CHUNK = 128

_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_NON_WORD_SPACE_RE = re.compile(r"[^\w\s]")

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
DEFAULT_SENTENCE_GAP_SEC = 0.5
DEFAULT_TOXIC_BEEP_THRESHOLD = 0.5
DEFAULT_TOXIC_MUTE_THRESHOLD = 0.7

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
    }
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
_EDGE_STRIP_CHARS = "".join(ch for ch in (",", ";", ":", ".", "?", "(", ")", "[", "]", "{", "}", "\"", "'", "/", "\\", "|", "-", "_"))
_TOKEN_RE = re.compile(r"[^\s,;:.?()\[\]{}\"'/\\|]+", re.UNICODE)
_SPACE_RE = re.compile(r"\s+")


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
    words: tuple[WordTimestamp, ...] = ()


@dataclass(frozen=True)
class SentenceGroup:
    """Sentence-level grouping of ASR word timestamps (T4)."""

    text: str
    start_sec: float
    end_sec: float
    words: tuple[WordTimestamp, ...]


def _normalize_text(text: str) -> str:
    """Unicode NFKC + lowercase + collapse whitespace (keeps diacritics for VI)."""
    norm = unicodedata.normalize("NFKC", text).lower()
    return _SPACE_RE.sub(" ", norm).strip()


def _strip_accents(text: str) -> str:
    """Strip combining diacritics for ASCII fallback matching (e.g., masked forms)."""
    nfd = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")


def _deobfuscate_token(token: str) -> str:
    """Apply basic leetspeak normalization while preserving `*` mask characters."""
    cleaned = token.lower().strip(_EDGE_STRIP_CHARS)
    out_chars: list[str] = []
    for ch in cleaned:
        if ch in _MASK_CHARS:
            out_chars.append("*")
        else:
            out_chars.append(_LEET_MAP.get(ch, ch))
    return "".join(out_chars)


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
        norm_tokens = [_deobfuscate_token(t) for t in tokens]
        matched: set[int] = set()
        n = len(norm_tokens)

        for phrase in self._multi_terms:
            plen = len(phrase)
            if plen > n:
                continue
            for idx in range(n - plen + 1):
                window = tuple(norm_tokens[idx : idx + plen])
                if window == phrase:
                    matched.update(range(idx, idx + plen))

        for idx, tok in enumerate(norm_tokens):
            if idx not in matched and tok and self._is_single_match(tok):
                matched.add(idx)

        return matched

    def has_match_in_words(self, words: Sequence[WordTimestamp]) -> bool:
        return bool(self.find_matched_indices([w.word for w in words]))


def _repetition_ratio(text: str) -> float:
    """Fraction of repeated tokens in `text` (0.0 = all unique, 1.0 = all identical)."""
    tokens = [t for t in _normalize_text(text).split() if t]
    if len(tokens) < 4:
        return 0.0
    unique_count = len(set(tokens))
    return 1.0 - (unique_count / len(tokens))


def filter_hallucinated_segments(
    segments: Sequence[TranscriptSegment],
    *,
    no_speech_prob_threshold: float = DEFAULT_NO_SPEECH_PROB_THRESHOLD,
    max_repetition_ratio: float = DEFAULT_MAX_REPETITION_RATIO,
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
        if _repetition_ratio(cleaned) > max_repetition_ratio:
            continue
        kept.append(seg)
    return kept


def split_words_into_sentences(
    words: Sequence[WordTimestamp],
    gap_sec: float = DEFAULT_SENTENCE_GAP_SEC,
) -> list[SentenceGroup]:
    """T4: Split ASR word timestamps into sentence groups on silence gaps > `gap_sec`."""
    if not words:
        return []
    groups: list[SentenceGroup] = []
    current: list[WordTimestamp] = [words[0]]

    for word in words[1:]:
        prev = current[-1]
        if (word.start_sec - prev.end_sec) > gap_sec:
            groups.append(
                SentenceGroup(
                    text=" ".join(w.word.strip() for w in current if w.word.strip()),
                    start_sec=current[0].start_sec,
                    end_sec=current[-1].end_sec,
                    words=tuple(current),
                )
            )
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

        matched_indices = matcher.find_matched_indices([w.word for w in sentence.words])
        if matched_indices and p >= toxic_beep_threshold:
            for idx in sorted(matched_indices):
                w = sentence.words[idx]
                raw_spans.append(
                    BeepSpanDomain(
                        start_sec=w.start_sec,
                        end_sec=w.end_sec,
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
    action = ActionType.SOFT_INTERVENTION if clipped else ActionType.ALLOW
    return clipped, max_toxic, action


def _softmax_prob_toxic(logits: Sequence[float]) -> float:
    vals = [float(v) for v in logits]
    if len(vals) == 1:
        x = max(-60.0, min(60.0, vals[0]))
        return 1.0 / (1.0 + math.exp(-x))
    max_v = max(vals)
    exps = [math.exp(v - max_v) for v in vals]
    total = sum(exps)
    return exps[1] / total if total > 0.0 else 0.0


class HybridTranscriptEngine:
    """Production TranscriptEngine: faster-whisper + RoBERTa (ONNX INT8 on CPU / FP16 on CUDA)."""

    def __init__(
        self,
        *,
        device: str = "cpu",
        whisper_model: str = DEFAULT_WHISPER_MODEL,
        whisper_revision: str = DEFAULT_WHISPER_REVISION,
        roberta_onnx_path: str = "",
        roberta_onnx_sha256: str = "",
        allow_unverified_onnx: bool = False,
        roberta_model_id: str = DEFAULT_ROBERTA_MODEL_ID,
        roberta_revision: str = DEFAULT_ROBERTA_REVISION,
        toxic_beep_threshold: float = DEFAULT_TOXIC_BEEP_THRESHOLD,
        toxic_mute_threshold: float = DEFAULT_TOXIC_MUTE_THRESHOLD,
        en_lexicon_path: Path = DEFAULT_EN_LEXICON_PATH,
        vi_lexicon_path: Path = DEFAULT_VI_LEXICON_PATH,
    ) -> None:
        self._device = device.lower()
        self._whisper_model_name = whisper_model
        self._whisper_revision = whisper_revision
        self._roberta_onnx_path = roberta_onnx_path
        self._roberta_onnx_sha256 = roberta_onnx_sha256
        self._allow_unverified_onnx = allow_unverified_onnx
        self._roberta_model_id = roberta_model_id
        self._roberta_revision = roberta_revision
        self._toxic_beep_threshold = toxic_beep_threshold
        self._toxic_mute_threshold = toxic_mute_threshold

        self._matchers: dict[str, LexiconMatcher] = {
            "en": LexiconMatcher.from_files(en_lexicon_path, languages=("en",)),
            "vi": LexiconMatcher.from_files(vi_lexicon_path, en_lexicon_path, languages=("vi", "en")),
        }
        self._whisper: Any = None
        self._tokenizer: Any = None
        self._onnx_session: Any = None
        self._roberta_torch: Any = None
        self._is_ready = False

    @property
    def is_ready(self) -> bool:
        return self._is_ready

    def load(self) -> None:
        """Load ASR and toxicity models using lazy imports."""
        from faster_whisper import WhisperModel
        from transformers import AutoTokenizer

        if self._device == "cuda":
            compute_type = "int8_float16"
            whisper_device = "cuda"
        else:
            compute_type = "int8"
            whisper_device = "cpu"

        whisper_target = self._whisper_model_name
        whisper_rev = self._whisper_revision.strip().lower()
        if whisper_rev and whisper_rev != "main":
            whisper_rev = _validate_hf_revision(whisper_rev, label="whisper_revision")
            from huggingface_hub import snapshot_download

            repo_id = (
                whisper_target
                if "/" in whisper_target
                else f"Systran/faster-whisper-{whisper_target}"
            )
            whisper_target = snapshot_download(repo_id=repo_id, revision=whisper_rev)

        self._whisper = WhisperModel(
            whisper_target,
            device=whisper_device,
            compute_type=compute_type,
        )

        if self._device == "cpu" and self._roberta_onnx_path:
            onnx_path = Path(self._roberta_onnx_path)
            if not onnx_path.is_file():
                raise FileNotFoundError(f"ONNX model artifact not found: {onnx_path}")
            if not self._allow_unverified_onnx or self._roberta_onnx_sha256:
                verify_file_sha256(onnx_path, self._roberta_onnx_sha256)
            import onnxruntime as ort

            roberta_rev = _validate_hf_revision(
                self._roberta_revision, label="roberta_revision"
            )
            if (onnx_path.parent / "tokenizer.json").exists():
                self._tokenizer = AutoTokenizer.from_pretrained(
                    str(onnx_path.parent),
                    revision=roberta_rev,
                    trust_remote_code=False,
                )
            else:
                self._tokenizer = AutoTokenizer.from_pretrained(
                    self._roberta_model_id,
                    revision=roberta_rev,
                    trust_remote_code=False,
                )
            self._onnx_session = ort.InferenceSession(
                str(onnx_path),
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

        self._is_ready = True

    def _score_toxicity_sync(self, texts: Sequence[str]) -> list[float]:
        if not texts:
            return []
        if self._onnx_session is not None:
            import numpy as np

            probs: list[float] = []
            for text in texts:
                encoded = self._tokenizer(
                    text,
                    truncation=True,
                    max_length=128,
                    return_tensors="np",
                )
                ort_inputs = {
                    "input_ids": encoded["input_ids"].astype(np.int64),
                    "attention_mask": encoded["attention_mask"].astype(np.int64),
                }
                logits = self._onnx_session.run(None, ort_inputs)[0][0]
                probs.append(_softmax_prob_toxic(logits))
            return probs

        import torch

        probs = []
        target_device = next(self._roberta_torch.parameters()).device
        with torch.inference_mode():
            for text in texts:
                encoded = self._tokenizer(
                    text,
                    truncation=True,
                    max_length=128,
                    return_tensors="pt",
                )
                encoded = {k: v.to(target_device) for k, v in encoded.items()}
                logits = self._roberta_torch(**encoded).logits[0].float().cpu().tolist()
                probs.append(_softmax_prob_toxic(logits))
        return probs

    def _infer_chunk_sync(
        self,
        pcm_bytes: bytes,
        chunk_start_sec: float,
        chunk_end_sec: float,
        audio_lang: str | None = None,
    ) -> TranscriptOutput:
        import numpy as np

        normalized_lang: str | None = None
        if audio_lang is not None:
            candidate = audio_lang.strip().lower()
            if candidate in _WHISPER_LANG_ALLOWLIST:
                normalized_lang = candidate
        lang_hint = normalized_lang or "en"
        if not pcm_bytes:
            return TranscriptOutput(language=lang_hint, action=ActionType.ALLOW, toxic_prob=0.0)
        if len(pcm_bytes) > MAX_PCM_BYTES:
            raise ValueError(
                f"pcm_bytes exceeds MAX_PCM_BYTES ({MAX_PCM_BYTES}), got {len(pcm_bytes)}"
            )

        if self._whisper is None:
            raise RuntimeError("HybridTranscriptEngine is not loaded. Call load() first.")

        audio_np = np.frombuffer(pcm_bytes, dtype=np.float32)
        if audio_np.size == 0 or float(np.max(np.abs(audio_np))) < 1e-5:
            return TranscriptOutput(language=lang_hint, action=ActionType.ALLOW, toxic_prob=0.0)

        raw_segments, info = self._whisper.transcribe(
            audio_np,
            language=normalized_lang,
            word_timestamps=True,
            vad_filter=True,
        )
        detected_lang = str(getattr(info, "language", None) or lang_hint).lower()
        segments: list[TranscriptSegment] = []
        for seg in raw_segments:
            words = tuple(
                WordTimestamp(
                    word=str(w.word),
                    start_sec=chunk_start_sec + float(w.start),
                    end_sec=chunk_start_sec + float(w.end),
                )
                for w in (getattr(seg, "words", None) or ())
            )
            segments.append(
                TranscriptSegment(
                    text=str(getattr(seg, "text", "")),
                    start_sec=chunk_start_sec + float(getattr(seg, "start", 0.0)),
                    end_sec=chunk_start_sec + float(getattr(seg, "end", 0.0)),
                    no_speech_prob=float(getattr(seg, "no_speech_prob", 0.0)),
                    words=words,
                )
            )

        clean_segments = filter_hallucinated_segments(segments)
        all_words = [w for seg in clean_segments for w in seg.words]
        sentences = split_words_into_sentences(all_words, gap_sec=DEFAULT_SENTENCE_GAP_SEC)
        if not sentences:
            return TranscriptOutput(language=detected_lang, action=ActionType.ALLOW, toxic_prob=0.0)
        if len(sentences) > MAX_SENTENCES_PER_CHUNK:
            sentences = sentences[:MAX_SENTENCES_PER_CHUNK]

        toxic_probs = self._score_toxicity_sync([s.text for s in sentences])
        matcher = self._matchers["vi"] if detected_lang.startswith("vi") else self._matchers["en"]
        spans, max_toxic, action = build_beep_spans(
            sentences,
            toxic_probs,
            matcher,
            own_start=chunk_start_sec,
            own_end=chunk_end_sec,
            toxic_beep_threshold=self._toxic_beep_threshold,
            toxic_mute_threshold=self._toxic_mute_threshold,
        )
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
    ) -> TranscriptOutput:
        """Run VAD + ASR + Toxicity + Lexicon moderation off the event loop."""
        _ = video_id
        return await asyncio.to_thread(
            self._infer_chunk_sync,
            pcm_bytes,
            chunk_start_sec,
            chunk_end_sec,
            audio_lang,
        )
