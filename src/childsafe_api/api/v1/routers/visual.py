"""Layer 4 stateless visual-tile NSFW screening endpoint (`static_4f_siglip_T3`)."""

from __future__ import annotations

import asyncio
import io
import struct
from collections.abc import Sequence

import numpy as np
from fastapi import APIRouter, Depends, Request

from childsafe_api.api.v1.deps import (
    ClientIPDep,
    SettingsDep,
    rate_limit_dependency,
    verify_demo_access,
)
from childsafe_api.api.v1.routers.chunks import META_HEADER_NAME, _decode_meta_header
from childsafe_api.core.errors import AppError, PayloadTooLargeError
from childsafe_api.schemas.visual import (
    MAX_VIDEO_BURST_TILES,
    MAX_VISUAL_DIM,
    MAX_VISUAL_PAYLOAD_BYTES,
    MAX_VISUAL_TILES,
    MIN_VISUAL_DIM,
    VisualFrameMeta,
    VisualFrameResponse,
)

router = APIRouter(prefix="/api/v1", tags=["inference"])

_JPEG_MAGIC = b"\xff\xd8\xff"
_TARGET_TILE_SIZE = (224, 224)
_VISUAL_LOCK_PRIORITY = 1
_VISUAL_LOCK_TIMEOUT_SEC = 5.0
_VISUAL_INFER_TIMEOUT_SEC = 10.0
_MAX_VISUAL_PENDING = 8


def parse_visual_binary_batch(payload: bytes, *, max_tiles: int = MAX_VISUAL_TILES) -> list[bytes]:
    """Parse strict binary JPEG batch: ``[u8 count][count * (u32_be len + jpeg)]``."""
    if not payload:
        raise AppError(
            "Visual payload must not be empty",
            error_code="INVALID_VISUAL_PAYLOAD",
            status_code=400,
        )
    count = payload[0]
    if count < 1 or count > max_tiles:
        raise AppError(
            f"Visual tile count must be between 1 and {max_tiles}",
            error_code="INVALID_VISUAL_PAYLOAD",
            status_code=400,
        )

    offset = 1
    total_len = len(payload)
    chunks: list[bytes] = []
    for _ in range(count):
        if offset + 4 > total_len:
            raise AppError(
                "Truncated visual tile length header",
                error_code="INVALID_VISUAL_PAYLOAD",
                status_code=400,
            )
        (jpeg_len,) = struct.unpack_from(">I", payload, offset)
        offset += 4
        if jpeg_len == 0 or offset + jpeg_len > total_len:
            raise AppError(
                "Invalid or truncated visual tile length",
                error_code="INVALID_VISUAL_PAYLOAD",
                status_code=400,
            )
        blob = payload[offset : offset + jpeg_len]
        offset += jpeg_len
        if not blob.startswith(_JPEG_MAGIC):
            raise AppError(
                "Visual tile must be a valid JPEG image",
                error_code="INVALID_VISUAL_PAYLOAD",
                status_code=400,
            )
        chunks.append(blob)

    if offset != total_len:
        raise AppError(
            "Unexpected trailing bytes in visual payload",
            error_code="INVALID_VISUAL_PAYLOAD",
            status_code=400,
        )
    return chunks


def decode_jpeg_tiles_to_rgb(jpeg_blobs: Sequence[bytes]) -> list[np.ndarray]:
    """Decode JPEG tiles strictly in RAM with pre-decode dimension bounds (anti-bomb)."""
    from PIL import Image, UnidentifiedImageError

    tiles: list[np.ndarray] = []
    for blob in jpeg_blobs:
        try:
            with Image.open(io.BytesIO(blob), formats=("JPEG",)) as img:
                if img.format != "JPEG":
                    raise AppError(
                        "Visual tile format must be JPEG",
                        error_code="INVALID_VISUAL_PAYLOAD",
                        status_code=400,
                    )
                width, height = img.size
                if (
                    width < MIN_VISUAL_DIM
                    or width > MAX_VISUAL_DIM
                    or height < MIN_VISUAL_DIM
                    or height > MAX_VISUAL_DIM
                ):
                    raise AppError(
                        f"Visual tile dimensions must be in [{MIN_VISUAL_DIM}, {MAX_VISUAL_DIM}]",
                        error_code="INVALID_VISUAL_PAYLOAD",
                        status_code=400,
                    )
                rgb = img.convert("RGB")
                if rgb.size != _TARGET_TILE_SIZE:
                    rgb = rgb.resize(_TARGET_TILE_SIZE, Image.Resampling.BICUBIC)
                tiles.append(np.asarray(rgb, dtype=np.uint8))
        except AppError:
            raise
        except (
            UnidentifiedImageError,
            Image.DecompressionBombError,
            OSError,
            SyntaxError,
            ValueError,
        ) as exc:
            raise AppError(
                "Corrupt or unsupported JPEG visual tile",
                error_code="INVALID_VISUAL_PAYLOAD",
                status_code=400,
            ) from exc
    return tiles


async def _read_bounded_body(request: Request, *, max_bytes: int) -> bytes:
    """Read request body into memory while enforcing a hard byte cap."""
    buf = bytearray()
    async for chunk in request.stream():
        if not chunk:
            continue
        buf.extend(chunk)
        if len(buf) > max_bytes:
            raise PayloadTooLargeError("Visual payload exceeds maximum allowed size")
    return bytes(buf)


@router.post(
    "/infer/visual-frame",
    response_model=VisualFrameResponse,
    dependencies=[
        Depends(verify_demo_access),
        Depends(rate_limit_dependency("infer_visual_frame")),
    ],
)
async def infer_visual_frame(
    request: Request,
    _client_ip: ClientIPDep,
    _settings: SettingsDep,
) -> VisualFrameResponse:
    """Run stateless Layer 4 NSFW visual screening on 1-5 JPEG tiles (`static_4f_siglip_T3`)."""
    content_type = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if content_type != "application/octet-stream":
        raise AppError(
            "Expected Content-Type: application/octet-stream",
            error_code="UNSUPPORTED_MEDIA_TYPE",
            status_code=415,
        )

    meta = _decode_meta_header(request.headers.get(META_HEADER_NAME), VisualFrameMeta)
    payload = await _read_bounded_body(request, max_bytes=MAX_VISUAL_PAYLOAD_BYTES)
    max_tiles = MAX_VIDEO_BURST_TILES if meta.mode == "video_burst" else MAX_VISUAL_TILES
    jpeg_blobs = parse_visual_binary_batch(payload, max_tiles=max_tiles)

    av_engine = request.app.state.av_engine
    if not getattr(av_engine, "is_ready", False):
        raise AppError(
            "AV engine is warming up",
            error_code="SERVICE_WARMING_UP",
            status_code=503,
        )

    tiles_rgb = await asyncio.to_thread(decode_jpeg_tiles_to_rgb, jpeg_blobs)

    pending = int(getattr(request.app.state, "visual_pending", 0))
    if pending >= _MAX_VISUAL_PENDING:
        raise AppError(
            "Visual inference queue is busy, please retry shortly",
            error_code="VISUAL_BUSY",
            status_code=503,
        )
    request.app.state.visual_pending = pending + 1

    gpu_lock = getattr(request.app.state, "gpu_lock", None)
    try:
        if gpu_lock is not None:
            try:
                async with gpu_lock.acquire(
                    priority=_VISUAL_LOCK_PRIORITY,
                    timeout=_VISUAL_LOCK_TIMEOUT_SEC,
                ):
                    output = await asyncio.wait_for(
                        asyncio.to_thread(
                            av_engine.infer_static_tiles,
                            tiles_rgb,
                            mode=meta.mode,
                        ),
                        timeout=_VISUAL_INFER_TIMEOUT_SEC,
                    )
            except TimeoutError as exc:
                raise AppError(
                    "Visual inference queue is busy, please retry shortly",
                    error_code="VISUAL_BUSY",
                    status_code=503,
                ) from exc
        else:
            get_sem = getattr(av_engine, "_get_gpu_sem", None)
            if callable(get_sem):
                sem = get_sem()
                try:
                    await asyncio.wait_for(sem.acquire(), timeout=_VISUAL_LOCK_TIMEOUT_SEC)
                except TimeoutError as exc:
                    raise AppError(
                        "Visual inference queue is busy, please retry shortly",
                        error_code="VISUAL_BUSY",
                        status_code=503,
                    ) from exc
                try:
                    output = await asyncio.wait_for(
                        asyncio.to_thread(
                            av_engine.infer_static_tiles,
                            tiles_rgb,
                            mode=meta.mode,
                        ),
                        timeout=_VISUAL_INFER_TIMEOUT_SEC,
                    )
                except TimeoutError as exc:
                    raise AppError(
                        "Visual inference queue is busy, please retry shortly",
                        error_code="VISUAL_BUSY",
                        status_code=503,
                    ) from exc
                finally:
                    sem.release()
            else:
                try:
                    output = await asyncio.wait_for(
                        asyncio.to_thread(
                            av_engine.infer_static_tiles,
                            tiles_rgb,
                            mode=meta.mode,
                        ),
                        timeout=_VISUAL_INFER_TIMEOUT_SEC,
                    )
                except TimeoutError as exc:
                    raise AppError(
                        "Visual inference queue is busy, please retry shortly",
                        error_code="VISUAL_BUSY",
                        status_code=503,
                    ) from exc
    finally:
        request.app.state.visual_pending = max(
            0, int(getattr(request.app.state, "visual_pending", 1)) - 1
        )

    return VisualFrameResponse(
        action=output.action.value,
        mode=meta.mode,
        nsfw_prob=round(float(output.nsfw_prob), 6),
        max_tile_nsfw=round(float(output.max_tile_nsfw), 6),
        tile_nsfw_probs=[round(float(p), 6) for p in output.tile_nsfw_probs],
        latency_ms=round(float(output.latency_ms), 3),
    )
