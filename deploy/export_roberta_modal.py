"""Run EN RoBERTa / VI ViSoBERT ONNX export directly on Modal CPU and save to Volume.

Avoids installing heavy ML dependencies (`torch`, `transformers`, `optimum`,
`onnxruntime`, `sentencepiece`) locally. Writes the exported ONNX model,
tokenizer files, and `.sha256` sidecar into `/demo-cache/models/roberta_toxic`
(EN) and `/demo-cache/models/visobert_toxic` (VI) on `childsafe-demo-cache`.

Usage:
    uv run modal run deploy/export_roberta_modal.py --lang vi
    uv run modal run deploy/export_roberta_modal.py --lang en
    uv run modal run deploy/export_roberta_modal.py --lang both
"""

from __future__ import annotations

from pathlib import Path

import modal

_LOCAL_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEMO_CACHE_MOUNT = "/demo-cache"
_REMOTE_EN_OUTPUT_DIR = f"{_DEMO_CACHE_MOUNT}/models/roberta_toxic"
_REMOTE_VI_OUTPUT_DIR = f"{_DEMO_CACHE_MOUNT}/models/visobert_toxic"

_PINNED_ROBERTA_MODEL_ID = "s-nlp/roberta_toxicity_classifier"
_PINNED_ROBERTA_REVISION = "048c25bb1e199b98802784f96325f4840f22145d"

_PINNED_VISOBERT_MODEL_ID = "nd-khoa/vihsd-uit-visobert"
_PINNED_VISOBERT_REVISION = "2996d7495edae8e963581fb90985706035656475"

app = modal.App("childsafe-export-roberta-onnx")
demo_volume = modal.Volume.from_name("childsafe-demo-cache", create_if_missing=True)

export_image = (
    modal.Image.debian_slim(python_version="3.11")
    .pip_install(
        "torch>=2.4,<3.0",
        "transformers>=4.46,<5.0",
        "sentencepiece>=0.2,<1.0",
        "onnx>=1.16,<2.0",
        "onnxruntime>=1.19,<2.0",
    )
    .add_local_file(
        _LOCAL_REPO_ROOT / "scripts" / "export_roberta_onnx.py",
        remote_path="/app/scripts/export_roberta_onnx.py",
    )
)


@app.function(
    image=export_image,
    cpu=4.0,
    memory=8192,
    timeout=900,
    volumes={_DEMO_CACHE_MOUNT: demo_volume},
)
def export_to_volume(lang: str = "vi") -> dict[str, dict[str, object]]:
    """Export requested language model(s), verify parity & sanity, and commit Volume."""
    import sys

    if lang not in ("en", "vi", "both"):
        raise ValueError(f"Unsupported lang={lang!r}; expected 'en', 'vi', or 'both'.")

    sys.path.insert(0, "/app/scripts")
    from export_roberta_onnx import export_and_quantize  # type: ignore[import-not-found]

    targets: list[tuple[str, str, str, Path, bool]] = []
    if lang in ("en", "both"):
        targets.append(
            (
                "en",
                _PINNED_ROBERTA_MODEL_ID,
                _PINNED_ROBERTA_REVISION,
                Path(_REMOTE_EN_OUTPUT_DIR),
                False,
            )
        )
    if lang in ("vi", "both"):
        targets.append(
            (
                "vi",
                _PINNED_VISOBERT_MODEL_ID,
                _PINNED_VISOBERT_REVISION,
                Path(_REMOTE_VI_OUTPUT_DIR),
                True,
            )
        )

    results: dict[str, dict[str, object]] = {}
    for target_lang, model_id, revision, output_dir, fallback_fp32 in targets:
        onnx_path, sha_path, mean_abs_diff = export_and_quantize(
            output_dir=output_dir,
            model_id=model_id,
            revision=revision,
            lang=target_lang,
            fallback_fp32=fallback_fp32,
        )
        digest = sha_path.read_text(encoding="utf-8").strip().split()[0]
        precision = "fp32_fallback" if onnx_path.name == "model_fp32.onnx" else "int8"
        sanity_summary = (
            "passed (FP32 + ONNX label-order sanity checks verified)"
            if target_lang == "vi"
            else "n/a (EN parity check verified)"
        )
        results[target_lang] = {
            "onnx_path": onnx_path.as_posix(),
            "sha256": digest,
            "mean_abs_diff": round(mean_abs_diff, 6),
            "precision": precision,
            "sanity_summary": sanity_summary,
        }

    demo_volume.commit()
    return results


@app.local_entrypoint()
def main(lang: str = "vi") -> None:
    if lang not in ("en", "vi", "both"):
        raise ValueError(f"Unsupported --lang={lang!r}; expected 'en', 'vi', or 'both'.")
    results = export_to_volume.remote(lang=lang)
    print(f"\n=== ONNX Export Complete (lang={lang}) ===")
    if "en" in results:
        en = results["en"]
        print(f"CHILDSAFE_ROBERTA_ONNX_PATH={en['onnx_path']}")
        print(f"CHILDSAFE_ROBERTA_ONNX_SHA256={en['sha256']}")
        print(
            f"  [EN] precision={en['precision']} | mean_abs_diff={en['mean_abs_diff']} | "
            f"sanity={en['sanity_summary']}"
        )
    if "vi" in results:
        vi = results["vi"]
        print(f"CHILDSAFE_VISOBERT_ONNX_PATH={vi['onnx_path']}")
        print(f"CHILDSAFE_VISOBERT_ONNX_SHA256={vi['sha256']}")
        print(
            f"  [VI] precision={vi['precision']} | mean_abs_diff={vi['mean_abs_diff']} | "
            f"sanity={vi['sanity_summary']}"
        )
    print("\nNext: update `childsafe-secrets` with the printed env vars, then run:")
    print("  uv run modal deploy deploy/modal_app.py")
