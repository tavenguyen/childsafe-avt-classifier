"""Offline cross-layer E2E contract test for Layer 4 visual-frame screening (Plan P3).

Generates real wire bytes from `extension/background.js` via Node.js (`encodeVisualMetaHeader`
and `packVisualBinaryBatch`) and feeds those exact bytes into:
1. FastAPI backend `create_app()` `POST /api/v1/infer/visual-frame` via `httpx.ASGITransport`.
2. Local Helper `create_helper_app()` `POST /api/v1/infer/visual-frame`.
"""

from __future__ import annotations

import base64
import io
import json
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image
from scripts.local_helper import create_helper_app

from childsafe_api.adapters.av_engine import VisualScanOutput
from childsafe_api.adapters.mock_engines import MockAVEngine
from childsafe_api.core.config import Settings
from childsafe_api.domain.models import ActionType
from childsafe_api.main import create_app
from childsafe_api.schemas.visual import MAX_VISUAL_PAYLOAD_BYTES

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKGROUND_JS = REPO_ROOT / "extension" / "background.js"

_NODE_ENCODER_SCRIPT = r"""
const fs = require("node:fs");
const vm = require("node:vm");

const req = JSON.parse(fs.readFileSync(0, "utf8"));
const code = fs.readFileSync(req.backgroundPath, "utf8");

const makeEvent = () => ({ addListener() {} });
const chrome = {
  runtime: {
    id: "childsafe-e2e-test",
    lastError: null,
    getURL: (p) => `chrome-extension://childsafe-e2e-test/${p}`,
    onMessage: makeEvent(),
    onStartup: makeEvent(),
    onInstalled: makeEvent(),
  },
  storage: {
    local: {
      async get(defaults) { return defaults && typeof defaults === "object" ? { ...defaults } : {}; },
      async set() {},
      async remove() {},
    },
    session: {
      async get() { return {}; },
      async set() {},
    },
    onChanged: makeEvent(),
  },
  permissions: { async contains() { return true; } },
  declarativeNetRequest: { async updateEnabledRulesets() {} },
  webNavigation: {
    onCommitted: makeEvent(),
    onCreatedNavigationTarget: makeEvent(),
  },
  tabs: {
    onActivated: makeEvent(),
    onUpdated: makeEvent(),
    onRemoved: makeEvent(),
    async get() { return null; },
    async update() {},
    async captureVisibleTab() { return ""; },
  },
  windows: {
    WINDOW_ID_NONE: -1,
    onFocusChanged: makeEvent(),
  },
};

const context = {
  chrome,
  console,
  setTimeout,
  clearTimeout,
  URL,
  TextEncoder,
  Uint8Array,
  DataView,
  AbortController,
  Buffer,
  btoa: (str) => Buffer.from(str, "binary").toString("base64"),
  crypto: { randomUUID: () => "00000000-0000-4000-8000-000000000000" },
  fetch: async () => ({ ok: true, status: 200, text: async () => "", json: async () => ({}) }),
  globalThis: null,
};
context.globalThis = context;
vm.createContext(context);
vm.runInContext(code, context, { filename: req.backgroundPath });

const bg = context.__ChildSafeBackgroundTest;
const header = bg.encodeVisualMetaHeader(req.meta);
const tiles = req.tilesBase64.map((b64) => new Uint8Array(Buffer.from(b64, "base64")));
const packed = bg.packVisualBinaryBatch(tiles);
process.stdout.write(
  JSON.stringify({
    header,
    bodyBase64: Buffer.from(packed).toString("base64"),
  })
);
"""


def _node_encode_wire(meta: dict[str, Any], tiles: list[bytes]) -> tuple[str, bytes]:
    """Run extension/background.js encoders in Node.js to produce real wire header & body bytes."""
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node executable is required for cross-layer E2E wire test")

    payload = json.dumps(
        {
            "backgroundPath": str(BACKGROUND_JS),
            "meta": meta,
            "tilesBase64": [base64.b64encode(tile).decode("ascii") for tile in tiles],
        }
    )
    proc = subprocess.run(  # noqa: S603
        [node_bin, "-e", _NODE_ENCODER_SCRIPT],
        input=payload,
        text=True,
        capture_output=True,
        check=True,
        timeout=15,
    )
    result = json.loads(proc.stdout)
    header = str(result["header"])
    body = base64.b64decode(result["bodyBase64"])
    return header, body


def _decode_meta_header(header: str) -> dict[str, Any]:
    padded = header + "=" * (-len(header) % 4)
    return json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))


def _make_jpeg_bytes(
    width: int = 224,
    height: int = 224,
    color: tuple[int, int, int] = (20, 40, 80),
) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=color).save(buf, format="JPEG", quality=80)
    return buf.getvalue()


class _HardBlockMockAVEngine(MockAVEngine):
    """Mock AV engine that returns deterministic high-confidence HARD_BLOCK tile probs."""

    def infer_static_tiles(
        self,
        tiles_rgb: Sequence[Any],
        *,
        mode: str = "static_tiles",
    ) -> VisualScanOutput:
        if not tiles_rgb:
            raise ValueError("tiles_rgb must contain at least one tile")
        tile_probs = tuple(0.95 for _ in tiles_rgb)
        max_tile = max(tile_probs)
        return VisualScanOutput(
            action=ActionType.HARD_BLOCK,
            mode=mode,
            nsfw_prob=max_tile,
            max_tile_nsfw=max_tile,
            tile_nsfw_probs=tile_probs,
            latency_ms=4.2,
        )


def _make_backend_app(**kwargs: Any):
    settings = Settings(mock_mode=True)
    return create_app(settings=settings, **kwargs)


@pytest.mark.asyncio
async def test_e2e_node_wire_roundtrip_hard_block_static_and_video_burst() -> None:
    tile = _make_jpeg_bytes(224, 224)

    cases = [
        ({"mode": "static_tiles", "score": -3}, 5, 0, "static_tiles"),
        ({"mode": "video_burst", "score": 2}, 4, 2, "video_burst"),
    ]

    app = _make_backend_app(av_engine=_HardBlockMockAVEngine())
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            for meta_in, tile_count, expected_score, expected_mode in cases:
                header, body = _node_encode_wire(meta_in, [tile] * tile_count)
                assert _decode_meta_header(header) == {
                    "mode": expected_mode,
                    "score": expected_score,
                }

                resp = await client.post(
                    "/api/v1/infer/visual-frame",
                    content=body,
                    headers={
                        "Content-Type": "application/octet-stream",
                        "X-ChildSafe-Meta": header,
                    },
                )
                assert resp.status_code == 200
                data = resp.json()
                assert data["action"] == "HARD_BLOCK"
                assert data["mode"] == expected_mode
                assert isinstance(data["tile_nsfw_probs"], list)
                assert len(data["tile_nsfw_probs"]) == tile_count
                assert all(isinstance(p, (int, float)) and 0.0 <= p <= 1.0 for p in data["tile_nsfw_probs"])
                assert data["nsfw_prob"] == pytest.approx(0.95)
                assert data["max_tile_nsfw"] == pytest.approx(0.95)
                assert isinstance(data["latency_ms"], (int, float))


@pytest.mark.asyncio
async def test_e2e_node_wire_backend_error_contracts() -> None:
    tile_ok = _make_jpeg_bytes(64, 64)
    tile_oversized_dim = _make_jpeg_bytes(513, 513)

    # 1. 413 (> 200 KB)
    big_blob = b"\xff\xd8\xff\xe0" + (b"\x00" * (MAX_VISUAL_PAYLOAD_BYTES + 16))
    hdr_big, body_big = _node_encode_wire({"mode": "static_tiles", "score": 3}, [big_blob])

    # 2. 400 (bad magic bytes)
    hdr_magic, body_magic = _node_encode_wire(
        {"mode": "static_tiles", "score": 3},
        [b"NOT_A_JPEG_PAYLOAD_BYTES"],
    )

    # 3. 400 (oversized dimensions > 512x512)
    hdr_dim, body_dim = _node_encode_wire(
        {"mode": "static_tiles", "score": 3},
        [tile_oversized_dim],
    )

    # 4. Valid batch for rate limit & warming-up tests
    hdr_ok, body_ok = _node_encode_wire({"mode": "static_tiles", "score": 2}, [tile_ok])

    app = _make_backend_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp_413 = await client.post(
                "/api/v1/infer/visual-frame",
                content=body_big,
                headers={"Content-Type": "application/octet-stream", "X-ChildSafe-Meta": hdr_big},
            )
            assert resp_413.status_code == 413
            assert resp_413.json()["error_code"] == "PAYLOAD_TOO_LARGE"

            resp_magic = await client.post(
                "/api/v1/infer/visual-frame",
                content=body_magic,
                headers={"Content-Type": "application/octet-stream", "X-ChildSafe-Meta": hdr_magic},
            )
            assert resp_magic.status_code == 400
            assert resp_magic.json()["error_code"] == "INVALID_VISUAL_PAYLOAD"

            resp_dim = await client.post(
                "/api/v1/infer/visual-frame",
                content=body_dim,
                headers={"Content-Type": "application/octet-stream", "X-ChildSafe-Meta": hdr_dim},
            )
            assert resp_dim.status_code == 400
            assert resp_dim.json()["error_code"] == "INVALID_VISUAL_PAYLOAD"

    # 4. Rate limit burst = 6 on a clean app; 7th request returns 429
    rl_app = _make_backend_app()
    async with rl_app.router.lifespan_context(rl_app):
        transport = httpx.ASGITransport(app=rl_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            statuses = []
            for _ in range(7):
                r = await client.post(
                    "/api/v1/infer/visual-frame",
                    content=body_ok,
                    headers={"Content-Type": "application/octet-stream", "X-ChildSafe-Meta": hdr_ok},
                )
                statuses.append(r.status_code)
            assert statuses[:6] == [200, 200, 200, 200, 200, 200]
            assert statuses[6] == 429

    # 5. 503 SERVICE_WARMING_UP when unloaded
    unloaded_app = _make_backend_app(av_engine=MockAVEngine(ready=False))
    async with unloaded_app.router.lifespan_context(unloaded_app):
        transport = httpx.ASGITransport(app=unloaded_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp_503 = await client.post(
                "/api/v1/infer/visual-frame",
                content=body_ok,
                headers={"Content-Type": "application/octet-stream", "X-ChildSafe-Meta": hdr_ok},
            )
            assert resp_503.status_code == 503
            assert resp_503.json()["error_code"] == "SERVICE_WARMING_UP"


@pytest.mark.asyncio
async def test_e2e_node_wire_local_helper_contract() -> None:
    tile = _make_jpeg_bytes(224, 224)
    hdr_cold, body_cold = _node_encode_wire({"mode": "static_tiles", "score": -3}, [tile] * 5)
    hdr_warm_trigger, body_burst = _node_encode_wire(
        {"mode": "video_burst", "score": 3},
        [tile] * 4,
    )

    assert _decode_meta_header(hdr_cold) == {"mode": "static_tiles", "score": 0}
    assert _decode_meta_header(hdr_warm_trigger) == {"mode": "video_burst", "score": 3}

    captured: list[httpx.Request] = []
    upstream_status: list[int] = [200]

    def _mock_modal(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        status = upstream_status[0]
        if status == 429:
            return httpx.Response(
                429,
                json={"error_code": "RATE_LIMIT_EXCEEDED", "detail": "rate limited"},
                headers={"Retry-After": "5"},
            )
        if status == 503:
            return httpx.Response(
                503,
                json={"error_code": "SERVICE_WARMING_UP", "detail": "warming up"},
                headers={"Retry-After": "12"},
            )
        return httpx.Response(
            200,
            json={
                "action": "HARD_BLOCK",
                "mode": "video_burst",
                "nsfw_prob": 0.94,
                "max_tile_nsfw": 0.94,
                "tile_nsfw_probs": [0.94, 0.91, 0.88, 0.92],
                "latency_ms": 9.1,
            },
        )

    helper = create_helper_app(
        "https://example.modal.run",
        transport=httpx.MockTransport(_mock_modal),
    )

    async with helper.router.lifespan_context(helper):
        transport = httpx.ASGITransport(app=helper)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as client:
            # 1. Cold Modal + score < 2 (clamped from -3 to 0 by Node) -> SKIPPED_COLD
            resp_cold = await client.post(
                "/api/v1/infer/visual-frame",
                content=body_cold,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": hdr_cold,
                },
            )
            assert resp_cold.status_code == 200
            assert resp_cold.json()["action"] == "SKIPPED_COLD"
            assert len(captured) == 0

            # 2. score >= 2 forwards with strict 3-header allowlist (strips Referer/Cookie/UA/XFF)
            resp_fwd = await client.post(
                "/api/v1/infer/visual-frame",
                content=body_burst,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": hdr_warm_trigger,
                    "X-Demo-Code": "demo-token",
                    "Referer": "https://private.example/secret",
                    "Cookie": "sid=abc123",
                    "User-Agent": "SensitiveBrowser/1.0",
                    "X-Forwarded-For": "203.0.113.10",
                },
            )
            assert resp_fwd.status_code == 200
            assert resp_fwd.json()["action"] == "HARD_BLOCK"
            assert len(captured) == 1

            fwd_headers = {k.lower(): v for k, v in captured[0].headers.items()}
            assert "referer" not in fwd_headers
            assert "cookie" not in fwd_headers
            assert "x-forwarded-for" not in fwd_headers
            assert "sensitivebrowser" not in fwd_headers.get("user-agent", "").lower()
            assert fwd_headers["content-type"] == "application/octet-stream"
            assert fwd_headers["x-demo-code"] == "demo-token"
            assert _decode_meta_header(fwd_headers["x-childsafe-meta"]) == {
                "mode": "video_burst",
                "score": 3,
                "wake_if_audible": False,
            }
            assert captured[0].content == body_burst

            # 3. Retry-After relay on 429 and 503
            upstream_status[0] = 429
            resp_429 = await client.post(
                "/api/v1/infer/visual-frame",
                content=body_burst,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": hdr_warm_trigger,
                },
            )
            assert resp_429.status_code == 429
            assert resp_429.headers.get("retry-after") == "5"

            upstream_status[0] = 503
            resp_503 = await client.post(
                "/api/v1/infer/visual-frame",
                content=body_burst,
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-ChildSafe-Meta": hdr_warm_trigger,
                },
            )
            assert resp_503.status_code == 503
            assert resp_503.headers.get("retry-after") == "12"
