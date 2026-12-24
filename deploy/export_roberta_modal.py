"""Run RoBERTa ONNX INT8 export directly on Modal CPU and save to the Modal Volume.

Avoids installing heavy ML dependencies (`torch`, `transformers`, `optimum`,
`onnxruntime`) locally. Writes the quantized ONNX model, tokenizer files, and
`.sha256` sidecar into `/demo-cache/models/roberta_toxic` on the
`childsafe-demo-cache` Volume.

Usage:
    uv run modal run deploy/export_roberta_modal.py
"""

from __future__ import annotations

from pathlib import Path

import modal

_LOCAL_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEMO_CACHE_MOUNT = "/demo-cache"
_REMOTE_OUTPUT_DIR = f"{_DEMO_CACHE_MOUNT}/models/roberta_toxic"
_PINNED_ROBERTA_MODEL_ID = "s-nlp/roberta_toxicity_classifier"
_PINNED_ROBERTA_REVISION = "048c25bb1e199b98802784f96325f4840f22145d"

app = modal.App("childsafe-export-roberta-onnx")
demo_volume = modal.Volume.from_name("childsafe-demo-cache", create_if_missing=True)

export_image = (
    modal.Image.debian_slim(python_version="3.11")
    .pip_install(
        "torch>=2.4,<3.0",
        "transformers>=4.46,<5.0",
        "onnxruntime>=1.19,<2.0",
        "optimum[onnxruntime]>=1.23,<2.0",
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
def export_to_volume() -> dict[str, object]:
    """Export, quantize to INT8, verify parity (< 0.02 diff), and commit to Volume."""
    import sys

    sys.path.insert(0, "/app/scripts")
    from export_roberta_onnx import export_and_quantize  # type: ignore[import-not-found]

    output_dir = Path(_REMOTE_OUTPUT_DIR)
    onnx_path, sha_path, mean_abs_diff = export_and_quantize(
        output_dir=output_dir,
        model_id=_PINNED_ROBERTA_MODEL_ID,
        revision=_PINNED_ROBERTA_REVISION,
    )
    digest = sha_path.read_text(encoding="utf-8").strip().split()[0]
    demo_volume.commit()
    return {
        "onnx_path": onnx_path.as_posix(),
        "sha256": digest,
        "mean_abs_diff": round(mean_abs_diff, 6),
    }


@app.local_entrypoint()
def main() -> None:
    result = export_to_volume.remote()
    print("\n=== RoBERTa ONNX INT8 Export Complete ===")
    print(f"CHILDSAFE_ROBERTA_ONNX_PATH={result['onnx_path']}")
    print(f"CHILDSAFE_ROBERTA_ONNX_SHA256={result['sha256']}")
    print(f"Mean |FP32 - INT8| prob diff (200 sentences): {result['mean_abs_diff']}")
    print("\nNext: update `childsafe-secrets` with those two env vars, then run:")
    print("  uv run modal deploy deploy/modal_app.py")
