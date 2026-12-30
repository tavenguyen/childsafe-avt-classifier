"""Unit tests for the Modal Cold-Start Speedup Combo."""

from __future__ import annotations

import ast
import json
import sys
import types
from pathlib import Path
from typing import Any

import httpx
import pytest

torch = pytest.importorskip("torch")
safetensors_torch = pytest.importorskip("safetensors.torch")

from pydantic import SecretStr  # noqa: E402
from scripts.local_helper import _MODAL_WARM_WINDOW_SEC  # noqa: E402

from childsafe_api.adapters.av_engine import (  # noqa: E402
    BACKBONE_DIM,
    CausalFusionAVEngine,
    _safe_l2_normalize_torch,
)
from childsafe_api.adapters.mock_engines import MockAVEngine  # noqa: E402
from childsafe_api.core.config import Settings  # noqa: E402
from childsafe_api.main import create_app  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakeVisionTower(torch.nn.Module):
    def __init__(self, dim: int = 8) -> None:
        super().__init__()
        self.proj = torch.nn.Linear(dim, dim, bias=False)
        with torch.no_grad():
            self.proj.weight.copy_(torch.eye(dim))

    def forward(self, pixel_values: torch.Tensor) -> Any:
        return types.SimpleNamespace(pooler_output=self.proj(pixel_values))


class _FakeSiglipAutoModel(torch.nn.Module):
    def __init__(self, dim: int = 8) -> None:
        super().__init__()
        self.vision_model = _FakeVisionTower(dim)
        self.text_model = torch.nn.Linear(dim, dim)

    def get_image_features(self, pixel_values: torch.Tensor) -> torch.Tensor:
        return self.vision_model(pixel_values).pooler_output

    def get_text_features(self, **_: Any) -> torch.Tensor:
        return torch.ones((2, 8), dtype=torch.float32)


class _FakeSimpleModel(torch.nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.param = torch.nn.Parameter(torch.zeros(1))


class _FakeFusion(torch.nn.Module):
    def __init__(self, _cfg: Any) -> None:
        super().__init__()
        self.w = torch.nn.Parameter(torch.zeros(1))

    def load_state_dict(self, state_dict: Any, strict: bool = True) -> Any:
        _ = (state_dict, strict)
        return ([], [])


def _install_fake_ml_modules(
    monkeypatch: pytest.MonkeyPatch,
    recorded_kwargs: list[tuple[str, dict[str, Any]]],
    siglip_holder: list[_FakeSiglipAutoModel],
) -> None:
    def _make_proc(name: str):
        class _Proc:
            @classmethod
            def from_pretrained(cls, *args: Any, **kwargs: Any) -> Any:
                _ = args
                recorded_kwargs.append((name, dict(kwargs)))
                return cls()

        return _Proc

    def _make_model(name: str, factory):
        class _Model:
            @classmethod
            def from_pretrained(cls, *args: Any, **kwargs: Any) -> Any:
                _ = args
                recorded_kwargs.append((name, dict(kwargs)))
                return factory()

        return _Model

    def _siglip_factory() -> _FakeSiglipAutoModel:
        m = _FakeSiglipAutoModel(dim=8)
        siglip_holder.append(m)
        return m

    fake_transformers = types.ModuleType("transformers")
    fake_transformers.ASTFeatureExtractor = _make_proc("ASTFeatureExtractor")  # type: ignore[attr-defined]
    fake_transformers.ASTModel = _make_model("ASTModel", _FakeSimpleModel)  # type: ignore[attr-defined]
    fake_transformers.AutoImageProcessor = _make_proc("AutoImageProcessor")  # type: ignore[attr-defined]
    fake_transformers.AutoModel = _make_model("AutoModel", _siglip_factory)  # type: ignore[attr-defined]
    fake_transformers.AutoTokenizer = _make_proc("AutoTokenizer")  # type: ignore[attr-defined]
    fake_transformers.VideoMAEImageProcessor = _make_proc("VideoMAEImageProcessor")  # type: ignore[attr-defined]
    fake_transformers.VideoMAEModel = _make_model("VideoMAEModel", _FakeSimpleModel)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "transformers", fake_transformers)

    fake_fusion_mod = types.ModuleType("scripts.training.causal_fusion_model")
    fake_fusion_mod.CausalMultimodalClassifier = _FakeFusion  # type: ignore[attr-defined]
    fake_fusion_mod.ModelConfig = lambda **kw: types.SimpleNamespace(**kw)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "scripts.training.causal_fusion_model", fake_fusion_mod)


def _write_dummy_artifacts(tmp_path: Path) -> tuple[Path, Path, Path]:
    weights = tmp_path / "model.safetensors"
    config = tmp_path / "model_config.json"
    cal = tmp_path / "calibration.json"
    safetensors_torch.save_file({"w": torch.zeros(1)}, str(weights))
    config.write_text(json.dumps({"d_model": 16}), encoding="utf-8")
    cal.write_text(json.dumps({"temperature": {"violence": 1.0, "disturbing": 1.0, "nsfw": 1.0}}), encoding="utf-8")
    return weights, config, cal


def test_load_cpu_baked_prototypes_zero_cuda_and_drops_text_tower(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    weights, config, cal = _write_dummy_artifacts(tmp_path)
    proto_path = tmp_path / "siglip_zero_shot_prototypes.safetensors"
    pos = torch.randn(3, 8)
    neg = torch.randn(4, 8)
    safetensors_torch.save_file({"nsfw_text_feats": pos, "safe_text_feats": neg}, str(proto_path))

    # Assert ZERO torch.cuda.* calls during load_cpu().
    def _forbid_cuda(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("torch.cuda.* must never be called inside load_cpu()")

    monkeypatch.setattr(torch.cuda, "is_available", _forbid_cuda)
    monkeypatch.setattr(torch.cuda, "synchronize", _forbid_cuda)

    recorded_kwargs: list[tuple[str, dict[str, Any]]] = []
    siglip_holder: list[_FakeSiglipAutoModel] = []
    _install_fake_ml_modules(monkeypatch, recorded_kwargs, siglip_holder)

    engine = CausalFusionAVEngine(
        weights_path=weights,
        model_config_path=config,
        calibration_path=cal,
        device="cuda",
        local_files_only=True,
        siglip_prototypes_path=proto_path,
    )

    # Reference embedding BEFORE text_model is dropped.
    ref_model = _FakeSiglipAutoModel(dim=8)
    ref_input = torch.randn(2, 8)
    ref_emb = _safe_l2_normalize_torch(ref_model.get_image_features(ref_input))

    engine.load_cpu(target_dtype=torch.float16)

    assert engine._device == torch.device("cpu")
    assert engine._dtype == torch.float16
    assert engine._siglip_nsfw_text_feats is not None
    assert engine._siglip_safe_text_feats is not None
    assert not hasattr(engine._stat_model, "text_model")

    # Mathematical parity check: vision embeddings match AutoModel.get_image_features.
    actual_emb = _safe_l2_normalize_torch(
        engine._stat_model.get_image_features(ref_input.to(dtype=torch.float16))
    )
    assert torch.allclose(actual_emb, ref_emb, atol=1e-2)

    # Every from_pretrained call honored local_files_only=True.
    assert len(recorded_kwargs) >= 6
    for name, kwargs in recorded_kwargs:
        assert kwargs.get("local_files_only") is True, f"{name} missing local_files_only=True"


def test_load_cpu_missing_prototypes_falls_back_to_fp32_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    weights, config, cal = _write_dummy_artifacts(tmp_path)
    missing_proto = tmp_path / "does_not_exist.safetensors"

    recorded_kwargs: list[tuple[str, dict[str, Any]]] = []
    siglip_holder: list[_FakeSiglipAutoModel] = []
    _install_fake_ml_modules(monkeypatch, recorded_kwargs, siglip_holder)

    probe_called = {"count": 0}
    engine = CausalFusionAVEngine(
        weights_path=weights,
        model_config_path=config,
        calibration_path=cal,
        device="cuda",
        local_files_only=False,
        siglip_prototypes_path=missing_proto,
    )

    def _spy_probe() -> None:
        probe_called["count"] += 1

    monkeypatch.setattr(engine, "_init_siglip_zero_shot_probe", _spy_probe)
    engine.load_cpu(target_dtype=torch.float16)

    assert engine._dtype == torch.float32
    assert probe_called["count"] == 1
    assert hasattr(engine._stat_model, "text_model")


def test_infer_single_sync_raises_clear_error_when_not_ready(tmp_path: Path) -> None:
    weights, config, cal = _write_dummy_artifacts(tmp_path)
    engine = CausalFusionAVEngine(weights, config, cal, device="cpu")
    with pytest.raises(RuntimeError, match="not loaded or ready"):
        engine._infer_single_sync({"window_idx": 0})


async def test_av_orchestrator_returns_503_when_av_engine_not_ready(tmp_path: Path) -> None:
    settings = Settings(
        env="test",
        mock_mode=True,
        demo_cache_dir=tmp_path / "demo-cache",
        blocklist_longtail_path=tmp_path / "blocklist.txt",
        calibration_path=tmp_path / "missing-calibration.json",
        server_salt=SecretStr("unit-test-salt-0123456789abcdef"),
    )
    app = create_app(settings, av_engine=MockAVEngine(ready=False))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        resp = await client.post(
            "/api/v1/infer/av",
            json={
                "session_id": "00000000-0000-4000-8000-000000000001",
                "source": "youtube",
                "video_id": "dQw4w9WgXcQ",
                "timestamp_sec": 0.0,
                "window_sec": 2.0,
                "priority": "safe_start",
            },
        )
    assert resp.status_code == 503
    assert resp.json()["error_code"] == "SERVICE_WARMING_UP"


def test_modal_warm_window_and_snapshot_invariants() -> None:
    assert _MODAL_WARM_WINDOW_SEC == 285.0
    modal_path = REPO_ROOT / "deploy" / "modal_app.py"
    source = modal_path.read_text(encoding="utf-8")

    assert "enable_memory_snapshot=True" in source
    assert "scaledown_window=300" in source
    assert '"HF_HUB_OFFLINE": "1"' in source
    assert '"TRANSFORMERS_OFFLINE": "1"' in source
    assert source.index(".run_function(") < source.index('"HF_HUB_OFFLINE": "1"')

    tree = ast.parse(source)
    snap_fn = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "snapshot_cpu_models":
            snap_fn = node
            break
    assert snap_fn is not None
    body_nodes = snap_fn.body[1:]  # skip docstring
    body_src = "\n".join(ast.get_source_segment(source, stmt) or "" for stmt in body_nodes)
    assert "torch.cuda" not in body_src
    assert "_preload_nvidia_cuda_libs" not in body_src
    assert "Settings(" not in body_src
    assert "threading.Thread" not in body_src
    assert "/demo-cache" not in body_src
    assert BACKBONE_DIM == 768
