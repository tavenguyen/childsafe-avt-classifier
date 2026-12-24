"""Export s-nlp/roberta_toxicity_classifier to ONNX INT8 with parity verification (T5).

Usage:
    uv run python scripts/export_roberta_onnx.py \\
        --output-dir models/roberta_toxicity_int8 \\
        --revision <40-char-commit-sha>
"""

from __future__ import annotations

import argparse
import hashlib
import math
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

DEFAULT_MODEL_ID = "s-nlp/roberta_toxicity_classifier"
DEFAULT_MAX_MEAN_ABS_DIFF = 0.02
DEFAULT_NUM_TEST_SENTENCES = 200
DEFAULT_MAX_LENGTH = 128
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_EXPECTED_QUANTIZED_FILENAMES: tuple[str, ...] = ("model_quantized.onnx",)

_BASE_TEST_SENTENCES: tuple[str, ...] = (
    "Thank you for sharing this educational video with the class.",
    "Let us build a colorful wooden birdhouse together today.",
    "The cat jumped softly onto the sunny windowsill.",
    "This math problem is easy once you draw a quick diagram.",
    "Please remember to wash your hands before dinner.",
    "You are a terrible person and nobody likes you.",
    "Stop being such an annoying idiot right now.",
    "I hate everything about this stupid game.",
    "Shut up and leave me alone forever.",
    "That was a brilliant science experiment about magnets.",
    "The astronaut waved from the space station cupola.",
    "How do plants turn sunlight into food during photosynthesis?",
    "Do not talk to me like that, you pathetic loser.",
    "I am going to ruin your entire afternoon on purpose.",
    "We should plant extra sunflowers along the garden fence.",
    "Reading bedtime stories helps kids relax and sleep well.",
    "You make me so angry I want to scream at you.",
    "This recipe uses apples, cinnamon, oats, and a pinch of salt.",
    "Nobody asked for your clueless opinion, go away.",
    "The orchestra played a gentle melody at the spring concert.",
)


def build_test_sentences(count: int = DEFAULT_NUM_TEST_SENTENCES) -> list[str]:
    """Build a deterministic list of English sentences for FP32 vs INT8 parity checks."""
    if count < 1:
        raise ValueError(f"count must be >= 1, got {count}")
    templates = (
        "{sent}",
        "Honestly, {sent}",
        "In this clip: {sent}",
        "Wait a second. {sent}",
        "Listen carefully: {sent}",
        "For real though, {sent}",
        "As someone said earlier, {sent}",
        "To be clear, {sent}",
        "Here is what happened: {sent}",
        "Just thinking aloud: {sent}",
    )
    sentences: list[str] = []
    idx = 0
    while len(sentences) < count:
        base = _BASE_TEST_SENTENCES[idx % len(_BASE_TEST_SENTENCES)]
        tmpl = templates[(idx // len(_BASE_TEST_SENTENCES)) % len(templates)]
        sentences.append(tmpl.format(sent=base))
        idx += 1
    return sentences


def compute_sha256(file_path: Path) -> str:
    """Compute hex SHA-256 digest of a file in streaming chunks."""
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_sha256_sidecar(file_path: Path) -> Path:
    """Write `<file_path>.sha256` sidecar atomically via temp file + `os.replace`."""
    hex_digest = compute_sha256(file_path)
    sidecar = file_path.with_name(f"{file_path.name}.sha256")
    payload = f"{hex_digest}  {file_path.name}\n"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=sidecar.parent,
            prefix=f".{sidecar.name}.",
            suffix=".tmp",
            mode="w",
            encoding="utf-8",
            delete=False,
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            tmp_file.write(payload)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, sidecar)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return sidecar


def _softmax_prob_toxic(logits_row: list[float] | Any) -> float:
    """Return softmax probability of class index 1 (toxic) in pure Python."""
    vals = [float(v) for v in logits_row]
    if len(vals) == 1:
        x = max(-60.0, min(60.0, vals[0]))
        return 1.0 / (1.0 + math.exp(-x))
    max_v = max(vals)
    exps = [math.exp(v - max_v) for v in vals]
    total = sum(exps)
    return exps[1] / total if total > 0.0 else 0.0


def evaluate_mean_abs_diff(
    fp32_probs: list[float],
    int8_probs: list[float],
) -> float:
    """Compute mean absolute probability difference between FP32 and INT8 outputs."""
    if len(fp32_probs) != len(int8_probs) or not fp32_probs:
        raise ValueError("Probability lists must be non-empty and have equal length.")
    return sum(abs(a - b) for a, b in zip(fp32_probs, int8_probs, strict=True)) / len(fp32_probs)


def export_and_quantize(
    model_id: str,
    revision: str,
    output_dir: Path,
    *,
    num_test_sentences: int = DEFAULT_NUM_TEST_SENTENCES,
    max_mean_abs_diff: float = DEFAULT_MAX_MEAN_ABS_DIFF,
    max_length: int = DEFAULT_MAX_LENGTH,
) -> tuple[Path, Path, float]:
    """Export FP32 RoBERTa to ONNX, dynamically quantize to INT8, verify parity, and hash."""
    rev = revision.strip().lower()
    if not _HEX40_RE.fullmatch(rev):
        raise ValueError(
            "Pin a concrete 40-char hex Hugging Face commit SHA for --revision "
            "(mutable branches and tags are disallowed)."
        )

    # Lazy imports so linting and non-ML unit tests succeed without the `ml` extra.
    import inspect

    import numpy as np
    import onnxruntime as ort
    import torch
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    output_dir.mkdir(parents=True, exist_ok=True)

    tokenizer = AutoTokenizer.from_pretrained(
        model_id, revision=rev, trust_remote_code=False
    )
    fp32_model = AutoModelForSequenceClassification.from_pretrained(
        model_id, revision=rev, trust_remote_code=False
    )
    fp32_model.eval()

    quantized_onnx = output_dir / _EXPECTED_QUANTIZED_FILENAMES[0]
    with tempfile.TemporaryDirectory(prefix="roberta_fp32_") as tmp_dir:
        fp32_onnx = Path(tmp_dir) / "model.onnx"
        dummy = tokenizer(
            "Sample sentence for ONNX tracing.",
            truncation=True,
            max_length=max_length,
            return_tensors="pt",
        )
        export_kwargs: dict[str, object] = {
            "f": str(fp32_onnx),
            "input_names": ["input_ids", "attention_mask"],
            "output_names": ["logits"],
            "dynamic_axes": {
                "input_ids": {0: "batch", 1: "seq"},
                "attention_mask": {0: "batch", 1: "seq"},
                "logits": {0: "batch"},
            },
            "opset_version": 17,
            "do_constant_folding": True,
        }
        if "dynamo" in inspect.signature(torch.onnx.export).parameters:
            export_kwargs["dynamo"] = False

        with torch.inference_mode():
            torch.onnx.export(
                fp32_model,
                (dummy["input_ids"], dummy["attention_mask"]),
                **export_kwargs,
            )

        tokenizer.save_pretrained(output_dir)
        quantize_dynamic(
            model_input=str(fp32_onnx),
            model_output=str(quantized_onnx),
            weight_type=QuantType.QInt8,
        )

    if not quantized_onnx.is_file():
        raise FileNotFoundError(
            f"Expected quantized ONNX file {_EXPECTED_QUANTIZED_FILENAMES[0]} not found in {output_dir}"
        )

    sentences = build_test_sentences(num_test_sentences)
    session = ort.InferenceSession(str(quantized_onnx), providers=["CPUExecutionProvider"])

    fp32_probs: list[float] = []
    int8_probs: list[float] = []
    with torch.inference_mode():
        for sent in sentences:
            encoded = tokenizer(
                sent,
                truncation=True,
                max_length=max_length,
                padding=True,
                return_tensors="pt",
            )
            fp32_logits = fp32_model(**encoded).logits[0].tolist()
            ort_inputs = {
                "input_ids": encoded["input_ids"].numpy().astype(np.int64, copy=False),
                "attention_mask": encoded["attention_mask"].numpy().astype(np.int64, copy=False),
            }
            int8_logits = session.run(["logits"], ort_inputs)[0][0].tolist()
            fp32_probs.append(_softmax_prob_toxic(fp32_logits))
            int8_probs.append(_softmax_prob_toxic(int8_logits))

    mean_abs_diff = evaluate_mean_abs_diff(fp32_probs, int8_probs)
    if mean_abs_diff >= max_mean_abs_diff:
        raise RuntimeError(
            f"ONNX INT8 parity check failed: mean_abs_diff={mean_abs_diff:.6f} "
            f">= threshold={max_mean_abs_diff:.6f}"
        )

    sidecar_path = write_sha256_sidecar(quantized_onnx)
    return quantized_onnx, sidecar_path, mean_abs_diff


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export RoBERTa toxicity classifier to ONNX INT8 with parity check."
    )
    parser.add_argument("--model-id", default=DEFAULT_MODEL_ID)
    parser.add_argument(
        "--revision",
        required=True,
        help="Pinned Hugging Face commit SHA for reproducible, safe downloads.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("models/roberta_toxicity_int8"),
    )
    parser.add_argument(
        "--num-test-sentences",
        type=int,
        default=DEFAULT_NUM_TEST_SENTENCES,
    )
    parser.add_argument(
        "--max-mean-abs-diff",
        type=float,
        default=DEFAULT_MAX_MEAN_ABS_DIFF,
    )
    parser.add_argument("--max-length", type=int, default=DEFAULT_MAX_LENGTH)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    onnx_path, sidecar_path, mean_abs_diff = export_and_quantize(
        model_id=args.model_id,
        revision=args.revision,
        output_dir=args.output_dir,
        num_test_sentences=args.num_test_sentences,
        max_mean_abs_diff=args.max_mean_abs_diff,
        max_length=args.max_length,
    )
    print(
        f"Exported {onnx_path} (sha256 sidecar: {sidecar_path}) | "
        f"mean_abs_diff={mean_abs_diff:.6f} (< {args.max_mean_abs_diff:.6f})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
