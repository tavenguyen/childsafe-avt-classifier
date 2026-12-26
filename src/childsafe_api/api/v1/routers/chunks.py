"""Raw binary chunk-upload inference endpoints using X-ChildSafe-Meta header."""

from __future__ import annotations

import base64
import binascii
import json
import re
import tempfile
from pathlib import Path
from typing import TypeVar

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ValidationError

from childsafe_api.api.v1.deps import (
    AVOrchestratorDep,
    ClientIPDep,
    SettingsDep,
    TranscriptOrchestratorDep,
    rate_limit_dependency,
    verify_demo_access,
)
from childsafe_api.core.errors import AppError, PayloadTooLargeError
from childsafe_api.schemas.av import AVInferRequest, AVInferResponse
from childsafe_api.schemas.transcript import (
    TranscriptInferRequest,
    TranscriptInferResponse,
)

router = APIRouter(prefix="/api/v1", tags=["inference"])

META_HEADER_NAME = "X-ChildSafe-Meta"
_MAX_META_HEADER_CHARS = 4096
_BASE64URL_RE = re.compile(r"^[A-Za-z0-9_-]+={0,2}$")
_EBML_MAGIC = b"\x1a\x45\xdf\xa3"

_MetaT = TypeVar("_MetaT", bound=BaseModel)


def _decode_meta_header(raw_header: str | None, model_cls: type[_MetaT]) -> _MetaT:
    """Decode and validate base64url UTF-8 JSON metadata from ``X-ChildSafe-Meta``."""
    if not raw_header or len(raw_header) > _MAX_META_HEADER_CHARS:
        raise AppError(
            f"Invalid or missing {META_HEADER_NAME} header",
            error_code="VALIDATION_ERROR",
            status_code=422,
        )

    token = raw_header.strip()
    if not token or not _BASE64URL_RE.fullmatch(token):
        raise AppError(
            f"Malformed {META_HEADER_NAME} encoding",
            error_code="VALIDATION_ERROR",
            status_code=422,
        )

    padded = token + "=" * (-len(token) % 4)
    try:
        decoded_bytes = base64.urlsafe_b64decode(padded)
        payload = json.loads(decoded_bytes.decode("utf-8"))
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise AppError(
            f"Malformed {META_HEADER_NAME} JSON payload",
            error_code="VALIDATION_ERROR",
            status_code=422,
        ) from exc

    if not isinstance(payload, dict):
        raise AppError(
            f"{META_HEADER_NAME} payload must be a JSON object",
            error_code="VALIDATION_ERROR",
            status_code=422,
        )

    try:
        return model_cls.model_validate(payload)
    except ValidationError as exc:
        raise AppError(
            f"Invalid {META_HEADER_NAME} fields",
            error_code="VALIDATION_ERROR",
            status_code=422,
        ) from exc


def _is_valid_av_magic(header: bytes) -> bool:
    """Accept ISO BMFF (MP4/MOV/M4V) and Matroska/WebM headers."""
    if len(header) >= 8 and header[4:8] == b"ftyp":
        return True
    return header.startswith(_EBML_MAGIC)


def _detect_audio_chunk_suffix(header: bytes) -> str | None:
    """Detect supported audio chunk container suffix from magic bytes."""
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WAVE":
        return ".wav"
    if len(header) >= 4 and header[:4] == b"OggS":
        return ".ogg"
    if len(header) >= 8 and header[4:8] == b"ftyp":
        return ".m4a"
    return None


def _is_valid_wav_magic(header: bytes) -> bool:
    """Accept RIFF WAVE headers."""
    return _detect_audio_chunk_suffix(header) == ".wav"


async def _stream_body_to_temp(
    request: Request,
    target_path: Path,
    *,
    max_bytes: int,
) -> bytes:
    """Stream request body to ``target_path`` with strict byte cap; return first 16 bytes."""
    total = 0
    head = bytearray()
    with target_path.open("wb") as out_file:
        async for chunk in request.stream():
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                raise PayloadTooLargeError("Uploaded chunk exceeds maximum allowed size")
            if len(head) < 16:
                need = 16 - len(head)
                head.extend(chunk[:need])
            out_file.write(chunk)

    if total == 0:
        raise AppError(
            "Uploaded chunk body must not be empty",
            error_code="EMPTY_CHUNK",
            status_code=400,
        )
    return bytes(head)


@router.post(
    "/infer/av-chunk",
    response_model=AVInferResponse,
    dependencies=[
        Depends(verify_demo_access),
        Depends(rate_limit_dependency("infer_av")),
    ],
)
async def infer_av_chunk(
    request: Request,
    client_ip: ClientIPDep,
    settings: SettingsDep,
    orchestrator: AVOrchestratorDep,
) -> AVInferResponse:
    """Run AV moderation on a raw uploaded video chunk with ``X-ChildSafe-Meta`` header."""
    req = _decode_meta_header(request.headers.get(META_HEADER_NAME), AVInferRequest)

    media_decoder = getattr(request.app.state, "media_decoder", None)
    if media_decoder is None:
        raise AppError(
            "Media decoder is unavailable",
            error_code="MEDIA_DECODER_UNAVAILABLE",
            status_code=503,
        )

    with tempfile.TemporaryDirectory(prefix="cs_chunk_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        raw_path = tmp_dir / "upload.bin"
        magic = await _stream_body_to_temp(
            request,
            raw_path,
            max_bytes=settings.max_av_chunk_bytes,
        )
        if not _is_valid_av_magic(magic):
            raise AppError(
                "Unsupported AV chunk container format",
                error_code="INVALID_MEDIA_FORMAT",
                status_code=400,
            )

        suffix = ".webm" if magic.startswith(_EBML_MAGIC) else ".mp4"
        chunk_path = tmp_dir / f"chunk{suffix}"
        raw_path.rename(chunk_path)

        rgb_bytes, pcm_bytes, audio_valid = await media_decoder.decode_uploaded_av_chunk(
            tmp_dir,
            chunk_path,
            window_sec=req.window_sec,
        )

    return await orchestrator.infer_av(
        req,
        client_ip,
        predecoded_av=(rgb_bytes, pcm_bytes, audio_valid),
    )


@router.post(
    "/infer/transcript-chunk",
    response_model=TranscriptInferResponse,
    dependencies=[
        Depends(verify_demo_access),
        Depends(rate_limit_dependency("infer_transcript")),
    ],
)
async def infer_transcript_chunk(
    request: Request,
    client_ip: ClientIPDep,
    settings: SettingsDep,
    orchestrator: TranscriptOrchestratorDep,
) -> TranscriptInferResponse:
    """Run transcript moderation on a raw uploaded audio chunk (WAV/OGG/M4A) with ``X-ChildSafe-Meta`` header."""
    req = _decode_meta_header(request.headers.get(META_HEADER_NAME), TranscriptInferRequest)

    media_decoder = getattr(request.app.state, "media_decoder", None)
    if media_decoder is None:
        raise AppError(
            "Media decoder is unavailable",
            error_code="MEDIA_DECODER_UNAVAILABLE",
            status_code=503,
        )

    duration_sec = max(0.1, req.chunk_end_sec - req.chunk_start_sec)
    with tempfile.TemporaryDirectory(prefix="cs_chunk_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        raw_path = tmp_dir / "upload.bin"
        magic = await _stream_body_to_temp(
            request,
            raw_path,
            max_bytes=settings.max_tr_chunk_bytes,
        )
        suffix = _detect_audio_chunk_suffix(magic)
        if suffix is None:
            raise AppError(
                "Unsupported audio chunk format (expected WAV, OGG, or M4A)",
                error_code="INVALID_MEDIA_FORMAT",
                status_code=400,
            )

        chunk_path = tmp_dir / f"chunk{suffix}"
        raw_path.rename(chunk_path)

        pcm_bytes = await media_decoder.decode_uploaded_audio_chunk(
            tmp_dir,
            chunk_path,
            duration_sec=duration_sec,
        )

    raw_lang_src = (request.headers.get("X-ChildSafe-Lang-Source") or "").strip().lower()
    audio_lang_source = raw_lang_src if raw_lang_src in {"metadata", "title"} else None

    return await orchestrator.infer_transcript(
        req,
        client_ip,
        predecoded_pcm=pcm_bytes,
        audio_lang_source=audio_lang_source,
    )
