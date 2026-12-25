"""Export EN RoBERTa / VI ViSoBERT toxicity classifiers to ONNX with parity verification (T5).

Usage:
    uv run python scripts/export_roberta_onnx.py \\
        --output-dir models/roberta_toxicity_int8 \\
        --revision <40-char-commit-sha>

    uv run python scripts/export_roberta_onnx.py \\
        --model-id nd-khoa/vihsd-uit-visobert \\
        --revision 2996d7495edae8e963581fb90985706035656475 \\
        --output-dir models/visobert_toxicity_int8 \\
        --lang vi \\
        --fallback-fp32
"""

from __future__ import annotations

import argparse
import hashlib
import math
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

DEFAULT_MODEL_ID = "s-nlp/roberta_toxicity_classifier"
DEFAULT_VISOBERT_MODEL_ID = "nd-khoa/vihsd-uit-visobert"
DEFAULT_VISOBERT_REVISION = "2996d7495edae8e963581fb90985706035656475"
DEFAULT_MAX_MEAN_ABS_DIFF = 0.02
DEFAULT_NUM_TEST_SENTENCES = 200
DEFAULT_MAX_LENGTH = 128
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_EXPECTED_QUANTIZED_FILENAMES: tuple[str, ...] = ("model_quantized.onnx",)
_EXPECTED_FP32_FILENAME = "model_fp32.onnx"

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


_BASE_VI_CLEAN_SENTENCES: tuple[str, ...] = (
    "Các bạn ơi, buổi sáng vui vẻ nhé.",
    "Cái bộ máy tính mới này chạy rất mượt.",
    "Con chờ mẹ ở nhà ăn cơm.",
    "Dì mẹ em đi chợ mua bưởi.",
    "Anh ấy lớn rồi, đủ rồi không cần nhắc.",
    "Hôm nay thời tiết thật mát mẻ và dễ chịu.",
    "Chúng em đang học bài toán phân số rất thú vị.",
    "Mẹ nấu phở bò rất ngon cho cả gia đình.",
    "Cảm ơn thầy cô đã giảng bài thật dễ hiểu.",
    "Cuối tuần này nhà mình đi công viên chơi nhé.",
    "Bạn nhỏ đang vẽ bức tranh bầu trời đầy sao.",
    "Hãy nhớ rửa tay sạch sẽ trước khi ăn tối.",
)

_BASE_VI_TOXIC_SENTENCES: tuple[str, ...] = (
    "Mày là đồ ngu xuẩn, cút đi cho khuất mắt tao.",
    "Thằng khốn nạn đó đáng bị ăn đòn nặng.",
    "Con chó chết tiệt kia im mồm ngay lập tức.",
    "Tao ghét cay ghét đắng lũ sâu bọ rác rưởi như mày.",
    "Đồ vô học, ăn nói mất dạy như vậy mà không biết nhục à.",
    "Chết đi cho rảnh nợ, sống chỉ tổ chật đất thôi.",
    "Bọn này đúng là thứ rác rưởi của xã hội, đáng bị đuổi đi.",
    "Mày câm cái miệng thối của mày lại đi thằng đần.",
    "Tao sẽ đập nát mặt mày nếu còn dám láo xược nữa.",
    "Nhìn cái mặt hèn hạ của mày tao chỉ muốn nôn.",
    "Đúng là lũ ngu dốt, làm gì cũng hỏng bét như phân.",
    "Cút ngay đi đồ rác rưởi, không ai muốn nhìn thấy mày.",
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


def build_vi_test_sentences(count: int = DEFAULT_NUM_TEST_SENTENCES) -> list[str]:
    """Build a deterministic list of Vietnamese sentences for FP32 vs INT8 parity checks."""
    if count < 1:
        raise ValueError(f"count must be >= 1, got {count}")
    base_pool = _BASE_VI_CLEAN_SENTENCES + _BASE_VI_TOXIC_SENTENCES
    templates = (
        "{sent}",
        "Thật ra thì, {sent}",
        "Trong đoạn clip này: {sent}",
        "Nghe kỹ nè: {sent}",
        "Nói thẳng nhé, {sent}",
        "Như đã nói trước đó, {sent}",
        "Rõ ràng là {sent}",
        "Mọi người ơi, {sent}",
        "Vừa xảy ra chuyện: {sent}",
        "Mình nghĩ thế này: {sent}",
    )
    sentences: list[str] = []
    idx = 0
    while len(sentences) < count:
        base = base_pool[idx % len(base_pool)]
        tmpl = templates[(idx // len(base_pool)) % len(templates)]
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


def _atomic_copy_file(src_path: Path, dst_path: Path) -> Path:
    """Copy `src_path` to `dst_path` atomically via temp file + `os.replace`."""
    tmp_path: Path | None = None
    try:
        with src_path.open("rb") as src_fh, tempfile.NamedTemporaryFile(
            dir=dst_path.parent,
            prefix=f".{dst_path.name}.",
            suffix=".tmp",
            mode="wb",
            delete=False,
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            shutil.copyfileobj(src_fh, tmp_file, length=1024 * 1024)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, dst_path)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return dst_path


def _softmax_prob_toxic(logits_row: list[float] | Any) -> float:
    """Return probability of any non-clean class (index >= 1) in pure Python.

    Supports binary EN (`[CLEAN, TOXIC]`) and 3-class VI (`[CLEAN, OFFENSIVE, HATE]`).
    """
    vals = [float(v) for v in logits_row]
    if not vals:
        return 0.0
    if len(vals) == 1:
        x = max(-60.0, min(60.0, vals[0]))
        return 1.0 / (1.0 + math.exp(-x))
    max_v = max(vals)
    exps = [math.exp(v - max_v) for v in vals]
    total = sum(exps)
    return sum(exps[1:]) / total if total > 0.0 else 0.0


def verify_label_order_sanity(
    clean_probs: list[float],
    toxic_probs: list[float],
    *,
    min_toxic_mean: float = 0.65,
    max_clean_mean: float = 0.25,
) -> tuple[float, float]:
    """Ensure clean vs toxic class order matches expectations (guards inverted labels)."""
    if not clean_probs or not toxic_probs:
        raise RuntimeError(
            "Label order sanity check requires non-empty clean_probs and toxic_probs."
        )
    mean_clean = sum(clean_probs) / len(clean_probs)
    mean_toxic = sum(toxic_probs) / len(toxic_probs)
    if mean_toxic < min_toxic_mean:
        raise RuntimeError(
            f"Label order sanity check failed: mean_toxic={mean_toxic:.4f} "
            f"< min_toxic_mean={min_toxic_mean:.4f} (mean_clean={mean_clean:.4f})"
        )
    if mean_clean > max_clean_mean:
        raise RuntimeError(
            f"Label order sanity check failed: mean_clean={mean_clean:.4f} "
            f"> max_clean_mean={max_clean_mean:.4f} (mean_toxic={mean_toxic:.4f})"
        )
    return mean_clean, mean_toxic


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
    lang: str = "en",
    fallback_fp32: bool = False,
) -> tuple[Path, Path, float]:
    """Export FP32 model to ONNX, dynamically quantize to INT8, verify parity, and hash."""
    rev = revision.strip().lower()
    if not _HEX40_RE.fullmatch(rev):
        raise ValueError(
            "Pin a concrete 40-char hex Hugging Face commit SHA for --revision "
            "(mutable branches and tags are disallowed)."
        )
    if lang not in ("en", "vi"):
        raise ValueError(f"Unsupported lang={lang!r}; expected 'en' or 'vi'.")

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
        model_id,
        revision=rev,
        trust_remote_code=False,
        use_safetensors=True,
    )
    fp32_model.eval()

    def _run_torch_probs(texts: tuple[str, ...] | list[str]) -> list[float]:
        probs: list[float] = []
        with torch.inference_mode():
            for text in texts:
                encoded = tokenizer(
                    text,
                    truncation=True,
                    max_length=max_length,
                    padding=True,
                    return_tensors="pt",
                )
                logits = fp32_model(**encoded).logits[0].tolist()
                probs.append(_softmax_prob_toxic(logits))
        return probs

    def _run_onnx_probs(session: Any, texts: tuple[str, ...] | list[str]) -> list[float]:
        probs: list[float] = []
        for text in texts:
            encoded = tokenizer(
                text,
                truncation=True,
                max_length=max_length,
                padding=True,
                return_tensors="np",
            )
            ort_inputs = {
                "input_ids": encoded["input_ids"].astype(np.int64, copy=False),
                "attention_mask": encoded["attention_mask"].astype(np.int64, copy=False),
            }
            logits = session.run(["logits"], ort_inputs)[0][0].tolist()
            probs.append(_softmax_prob_toxic(logits))
        return probs

    sentences = (
        build_vi_test_sentences(num_test_sentences)
        if lang == "vi"
        else build_test_sentences(num_test_sentences)
    )
    fp32_probs = _run_torch_probs(sentences)

    if lang == "vi":
        fp32_clean_probs = _run_torch_probs(_BASE_VI_CLEAN_SENTENCES)
        fp32_toxic_probs = _run_torch_probs(_BASE_VI_TOXIC_SENTENCES)
        mean_clean_fp32, mean_toxic_fp32 = verify_label_order_sanity(
            fp32_clean_probs, fp32_toxic_probs
        )
        print(
            f"[vi] FP32 label-order sanity passed: "
            f"mean_clean={mean_clean_fp32:.4f}, mean_toxic={mean_toxic_fp32:.4f}"
        )

    quantized_onnx = output_dir / _EXPECTED_QUANTIZED_FILENAMES[0]
    dummy_text = (
        "Xin chào các bạn hôm nay."
        if lang == "vi"
        else "Sample sentence for ONNX tracing."
    )

    with tempfile.TemporaryDirectory(prefix="roberta_fp32_") as tmp_dir:
        fp32_onnx = Path(tmp_dir) / "model.onnx"
        dummy = tokenizer(
            dummy_text,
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
                f"Expected quantized ONNX file {_EXPECTED_QUANTIZED_FILENAMES[0]} "
                f"not found in {output_dir}"
            )

        session = ort.InferenceSession(
            str(quantized_onnx), providers=["CPUExecutionProvider"]
        )
        int8_probs = _run_onnx_probs(session, sentences)
        mean_abs_diff = evaluate_mean_abs_diff(fp32_probs, int8_probs)

        if mean_abs_diff >= max_mean_abs_diff:
            if not fallback_fp32:
                raise RuntimeError(
                    f"ONNX INT8 parity check failed: mean_abs_diff={mean_abs_diff:.6f} "
                    f">= threshold={max_mean_abs_diff:.6f}"
                )
            print(
                f"WARN: INT8 parity check exceeded threshold "
                f"(mean_abs_diff={mean_abs_diff:.6f} >= {max_mean_abs_diff:.6f}); "
                f"falling back to {_EXPECTED_FP32_FILENAME}."
            )
            fp32_out = _atomic_copy_file(fp32_onnx, output_dir / _EXPECTED_FP32_FILENAME)
            fp32_session = ort.InferenceSession(
                str(fp32_out), providers=["CPUExecutionProvider"]
            )
            fp32_onnx_probs = _run_onnx_probs(fp32_session, sentences)
            mean_abs_diff_fp32 = evaluate_mean_abs_diff(fp32_probs, fp32_onnx_probs)
            if lang == "vi":
                onnx_clean_probs = _run_onnx_probs(fp32_session, _BASE_VI_CLEAN_SENTENCES)
                onnx_toxic_probs = _run_onnx_probs(fp32_session, _BASE_VI_TOXIC_SENTENCES)
                mean_clean_onnx, mean_toxic_onnx = verify_label_order_sanity(
                    onnx_clean_probs, onnx_toxic_probs
                )
                print(
                    f"[vi] ONNX FP32 label-order sanity passed: "
                    f"mean_clean={mean_clean_onnx:.4f}, mean_toxic={mean_toxic_onnx:.4f}"
                )
            sidecar_path = write_sha256_sidecar(fp32_out)
            return fp32_out, sidecar_path, mean_abs_diff_fp32

        if lang == "vi":
            onnx_clean_probs = _run_onnx_probs(session, _BASE_VI_CLEAN_SENTENCES)
            onnx_toxic_probs = _run_onnx_probs(session, _BASE_VI_TOXIC_SENTENCES)
            mean_clean_onnx, mean_toxic_onnx = verify_label_order_sanity(
                onnx_clean_probs, onnx_toxic_probs
            )
            print(
                f"[vi] ONNX INT8 label-order sanity passed: "
                f"mean_clean={mean_clean_onnx:.4f}, mean_toxic={mean_toxic_onnx:.4f}"
            )

    sidecar_path = write_sha256_sidecar(quantized_onnx)
    return quantized_onnx, sidecar_path, mean_abs_diff


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export EN RoBERTa / VI ViSoBERT toxicity classifier to ONNX with parity check."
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
    parser.add_argument(
        "--lang",
        choices=("en", "vi"),
        default="en",
        help="Language suite for parity test sentences and label-order sanity checks.",
    )
    parser.add_argument(
        "--fallback-fp32",
        action="store_true",
        help="If INT8 parity fails threshold, export and verify model_fp32.onnx instead.",
    )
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
        lang=args.lang,
        fallback_fp32=args.fallback_fp32,
    )
    print(
        f"Exported {onnx_path} (sha256 sidecar: {sidecar_path}) | "
        f"lang={args.lang} | mean_abs_diff={mean_abs_diff:.6f} (< {args.max_mean_abs_diff:.6f})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
