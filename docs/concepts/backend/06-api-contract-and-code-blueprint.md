---
doc_id: CONCEPT-BACK-006
title: "Đặc tả Hợp đồng API, Redis Schema và Kiến trúc Mã nguồn"
subtitle: "Danh mục REST Endpoints, Pydantic v2 JSON Schema, bảng khóa Redis, quy chuẩn bảo mật và cấu trúc src/childsafe_api/"
version: "0.1.0"
status: draft
date: "2026-12-19"
language: vi
scope: "Tài liệu tham chiếu (Reference) để chốt hợp đồng giao tiếp giữa Web Extension và Backend API trước khi triển khai mã nguồn Đợt 2"
related: "docs/concepts/backend/00-backend-architecture-overview.md, docs/concepts/backend/02-state-management-redis-and-caching.md, docs/concepts/backend/07-architecture-weaknesses-and-hardening-report.md"
---

# Đặc tả Hợp đồng API, Redis Schema và Kiến trúc Mã nguồn

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Reference |
| Đối tượng đọc | Kỹ sư Backend, kỹ sư Web Extension, người đánh giá kiến trúc |
| Mục tiêu | Chốt hợp đồng REST API, định dạng JSON, cấu trúc khóa Redis, quy tắc bảo mật và khung thư mục `src/childsafe_api/` trước khi bước vào lập trình |
| Tài liệu liên quan | [00-backend-architecture-overview.md](./00-backend-architecture-overview.md) · [07-architecture-weaknesses-and-hardening-report.md](./07-architecture-weaknesses-and-hardening-report.md) |

---

## 1. Danh mục REST Endpoints

Mọi endpoint nghiệp vụ đặt dưới tiền tố `/api/v1`, yêu cầu header `X-API-Key` (so sánh bằng `hmac.compare_digest`), và tuân thủ CORS allowlist cho ID của Web Extension.

| Method | Đường dẫn | Mục đích | Mã phản hồi chuẩn |
|---|---|---|---|
| `POST` | `/api/v1/infer/av` | Suy luận nhánh Audio-Visual cho 1 cửa sổ `2.0 s` (ưu tiên cao, mở khóa Safe Start) | `200`, `400`, `413`, `422`, `429`, `503`, `504` |
| `POST` | `/api/v1/infer/transcript` | Suy luận nhánh Transcript cho đoạn audio `8.0 s` (chạy nền, trả `beep_spans`) | `200`, `400`, `413`, `422`, `429`, `503`, `504` |
| `GET` | `/api/v1/video/{video_id}/status` | Tra nhanh trạng thái `video_verdict` toàn cục tại giây `0 s` trước khi gửi media | `200`, `422`, `503` |
| `POST` | `/api/v1/session/reset` | Xóa nguyên tử hàng đợi `ZSET` và bộ đếm Hysteresis khi người dùng tua (`Seek`) | `200`, `422` |
| `GET` | `/healthz` | Liveness Probe — kiểm tra tiến trình HTTP còn sống | `200` |
| `GET` | `/readyz` | Readiness Probe — chỉ trả `200` khi đã nạp xong model và hoàn tất CUDA Warmup | `200`, `503` |

---

## 2. Hợp đồng Payload (Pydantic v2 Schema)

Mọi schema đầu vào cấu hình `ConfigDict(frozen=True, extra="forbid")` để từ chối mọi trường không khai báo.

### 2.1 `POST /api/v1/infer/av`

**Request (chế độ chuẩn Production — `multipart/form-data` hoặc JSON nhẹ):**

```json
{
  "session_id": "a1f9c2d0-8e4b-4b2a-9c31-6f2d8e1a4b90",
  "video_id": "dQw4w9WgXcQ",
  "timestamp_sec": 121.4,
  "window_sec": 2.0,
  "priority": "normal",
  "is_seek": false,
  "is_ad": false,
  "playback_rate": 1.0,
  "has_audio": true,
  "frames_jpeg_b64": ["<16 ảnh JPEG 224x224 mã hóa base64 hoặc gửi dạng multipart binary>"],
  "audio_pcm16_b64": "<32.000 mẫu PCM16 mono 16 kHz cho 2.0 s, hoặc null nếu video câm>"
}
```

Ràng buộc kiểm tra biên:
- `session_id`: UUIDv4 hợp lệ (ephemeral, đổi mới theo từng tab, không chứa thông tin định danh cá nhân).
- `video_id`: chuỗi `1–64` ký tự theo regex `^[A-Za-z0-9_-]+$`.
- `timestamp_sec >= 0.0`, `window_sec == 2.0`, `0.25 <= playback_rate <= 4.0`.
- `priority`: thuộc `{"safe_start", "normal"}`.
- Số lượng khung hình bắt buộc bằng `16`; giới hạn tổng dung lượng HTTP body `MAX_BODY_BYTES = 2 MB` (chế độ chuẩn) và `PIL.Image.MAX_IMAGE_PIXELS` chống Decompression Bomb.

**Response (`200 OK`):**

```json
{
  "video_id": "dQw4w9WgXcQ",
  "window_idx": 60,
  "window_start_sec": 120.0,
  "window_end_sec": 122.0,
  "action": "ALLOW",
  "triggered_label": null,
  "domain": "animation",
  "probs": {
    "violence": 0.0412,
    "disturbing": 0.0285,
    "nsfw": 0.0019
  },
  "cache_hit": false,
  "context_len": 8,
  "model_version": "causal_fusion_v3",
  "latency_ms": 248.3
}
```

### 2.2 `POST /api/v1/infer/transcript`

**Request:**

```json
{
  "session_id": "a1f9c2d0-8e4b-4b2a-9c31-6f2d8e1a4b90",
  "video_id": "dQw4w9WgXcQ",
  "chunk_start_sec": 12.0,
  "chunk_end_sec": 20.0,
  "overlap_sec": 2.0,
  "is_ad": false,
  "audio_pcm16_b64": "<audio mono 16 kHz cho đoạn 8.0 s>"
}
```

**Response (`200 OK`):**

```json
{
  "video_id": "dQw4w9WgXcQ",
  "chunk_start_sec": 12.0,
  "chunk_end_sec": 20.0,
  "language": "en",
  "action": "SOFT_INTERVENTION",
  "toxic_prob": 0.914,
  "beep_spans": [
    {
      "start_sec": 15.32,
      "end_sec": 15.88,
      "word": "[REDACTED]"
    }
  ],
  "latency_ms": 1180.5
}
```

### 2.3 `GET /api/v1/video/{video_id}/status` và `POST /api/v1/session/reset`

- `GET /api/v1/video/{video_id}/status` trả về:
  ```json
  {
    "video_id": "dQw4w9WgXcQ",
    "verdict": "UNKNOWN",
    "triggered_label": null,
    "model_version": "causal_fusion_v3"
  }
  ```
  (`verdict` nhận một trong `{"UNKNOWN", "SAFE_SEEN", "HARD_BLOCK"}`). Nếu trả `HARD_BLOCK`, Extension chặn ngay ở giây `0 s` mà không cần gửi khung hình.
- `POST /api/v1/session/reset` nhận `{"session_id": "...", "video_id": "...", "reason": "seek"}`, thực thi Lua Script xóa nguyên tử cả `hist` và `hyst`, trả về `{"status": "reset_ok"}`.

### 2.4 Hợp đồng lỗi tập trung (Error Contract)

Mọi lỗi đều được xử lý qua Exception Handler tập trung, trả cấu trúc thống nhất và **không bao giờ lộ traceback, đường dẫn tệp nội bộ hay khóa bí mật**:

```json
{
  "error_code": "INFERENCE_TIMEOUT",
  "detail": "Inference deadline exceeded"
}
```

---

## 3. Bảng chuẩn Redis Key Schema

Cấu hình Redis bắt buộc: `maxmemory <ngưỡng RAM>`, `maxmemory-policy allkeys-lru`, `socket_timeout = 0.08 s`, `socket_connect_timeout = 0.08 s`.

| Mẫu khóa (Key Pattern) | Kiểu dữ liệu | Nội dung lưu trữ | TTL | Mục đích |
|---|---|---|---|---|
| `session:{sid}:video:{vid}:hist` | `ZSET` | Member = vector `FP16` (`2304` chiều, `4.6 KB`), Score = `window_idx` | `300 s` (sliding) | Giữ đúng $L$ cửa sổ gần nhất theo đúng thứ tự thời gian, cô lập từng phiên (`#1`) |
| `session:{sid}:video:{vid}:hyst` | `Hash` | `last_window_idx`, `domain_ema`, `hits_violence`, `hits_disturbing`, `hits_nsfw` | `300 s` (sliding) | Theo dõi Hysteresis 2 ngưỡng và EMA phân miền; xóa nguyên tử cùng `hist` khi Seek (`#7`, `#10`) |
| `cache:av:{ver}:{vid}:w:{idx}` | `String` (JSON) | Kết quả `{action, probs, domain, context_len}` (`~100 B`) | `1800–21600 s` | Shared Cache kết quả lượng tử hóa; chỉ ghi khi `context_len >= L_min` và `is_ad == false` (`#3`, `#4`, `#7`) |
| `feat:av:{ver}:{vid}:w:{idx}` | `String` (Bytes) | Vector đặc trưng `FP16` (`4.6 KB`) | `300–600 s` | Hot Feature Cache giúp nạp lại `[w-L+1..w-1]` trong `< 2 ms` khi chuyển từ Hit sang Miss (`#4`) |
| `video_verdict:{ver}:{vid}` | `String` (JSON) | `{verdict, triggered_label, quorum_count}` (`~80 B`) | `3600–86400 s` | Chặn ngay từ giây `0 s` cho video đã xác nhận đa phiên / kiểm chứng (`#3`, `#8`) |
| `quorum:{ver}:{vid}:voters` | `HyperLogLog` / `Set` | Tập băm các phiên độc lập báo `HARD_BLOCK` | `3600 s` | Đếm số phiên độc lập đồng thuận trước khi nâng lên Global `HARD_BLOCK` (`#8`) |

---

## 4. Quy chuẩn bảo mật và quyền riêng tư

Áp dụng trực tiếp các nguyên tắc trong `python-secure-coding`:

1. **Xác thực và chống lạm dụng tài nguyên:** Bắt buộc `X-API-Key` (so bằng `hmac.compare_digest`), Rate Limiting theo `session_id` / IP và giới hạn kích thước HTTP body (`413 Payload Too Large`) chống GPU DoS.
2. **Xử lý media an toàn:** Kiểm tra kích thước ảnh bằng `PIL.Image.MAX_IMAGE_PIXELS` trước khi giải mã; ở chế độ fallback clip nén chỉ gọi `ffmpeg` qua `subprocess.run([...], shell=False, timeout=5.0)` với `-protocol_whitelist pipe,file` và giới hạn thời lượng tối đa `3.0 s`.
3. **Nạp mô hình an toàn:** Trọng số `causal_fusion_v3` dùng định dạng `safetensors` (`model_fp16.safetensors`), không dùng `pickle` hay `torch.load(..., weights_only=False)`. Các backbone Hugging Face pin rõ mã commit `revision` khi triển khai production.
4. **Quyền riêng tư trẻ em (Zero-Retention):** Khung hình và âm thanh chỉ nằm trong RAM trong vòng đời request (`< 500 ms`), không ghi xuống đĩa và không xuất vào log. `session_id` là UUIDv4 tạm thời sinh theo từng tab, tự hủy sau `300 s`.

---

## 5. Kiến trúc mã nguồn đích `src/childsafe_api/` (cho Đợt 2)

Cấu trúc phân tầng theo `python-oop-modules` và `python-frameworks` giữ đồ thị phụ thuộc một chiều (`api -> services -> domain <- adapters`), tách logic nghiệp vụ thuần ra khỏi FastAPI và Redis để kiểm thử dễ dàng bằng `pytest` + `httpx.ASGITransport`:

```text
src/childsafe_api/
├── __init__.py
├── main.py                       # create_app(), lifespan (nạp model + Warmup), exception handlers, CORS, size limit
├── core/
│   ├── config.py                 # Settings(BaseSettings, env_prefix="CHILDSAFE_")
│   └── errors.py                 # DomainError, ModelUnavailableError, InferenceTimeoutError, PayloadTooLargeError
├── domain/
│   ├── models.py                 # StrEnum (ActionType, DomainType, LabelName) & frozen dataclass value objects
│   ├── quantization.py           # quantize_window_idx(timestamp_sec, window_sec)
│   ├── policy.py                 # CalibrationConfig, apply_temperature_scaling(), evaluate_tiered_policy()
│   └── protocols.py              # StateStore, AVInferenceEngine, TranscriptEngine, MediaDecoder (Protocol)
├── schemas/
│   ├── av.py                     # AVInferRequest, AVInferResponse, LabelScores (Pydantic v2)
│   ├── transcript.py             # TranscriptInferRequest, TranscriptInferResponse, BeepSpan
│   ├── session.py                # SessionResetRequest, VideoStatusResponse
│   └── health.py                 # HealthResponse, ReadyResponse
├── services/
│   ├── single_flight.py          # Request Coalescing theo (video_id, window_idx) chống Cache Stampede
│   ├── dynamic_batcher.py        # Async DynamicBatcher(max_batch_size, max_wait_ms, safe_start priority)
│   ├── av_orchestrator.py        # Cache lookup -> Single-Flight -> Decode -> GPU Batch -> Redis Lua -> Policy
│   └── transcript_orchestrator.py# Semaphore + timeout + asyncio.to_thread -> Faster-Whisper + RoBERTa + Lexicon
├── adapters/
│   ├── memory_store.py           # In-memory StateStore (ZSET + Cache + TTL + Hysteresis) cho test và fallback
│   ├── redis_store.py            # Async Redis StateStore (redis.asyncio + Lua atomic Seek/Hysteresis)
│   ├── media_decoder.py          # Giải mã 16 JPEG 224x224 + PCM16 và sandbox CPU Pool fallback
│   ├── av_engine.py              # Nạp causal_fusion_v3 (.safetensors) + calibration.json + 3 backbones + SigLIP Router
│   └── transcript_engine.py      # Faster-Whisper + Silero VAD + RoBERTa + Lexicon
└── api/
    └── v1/
        ├── deps.py               # Annotated[..., Depends(...)]
        └── routers/
            ├── av.py             # POST /api/v1/infer/av
            ├── transcript.py     # POST /api/v1/infer/transcript
            ├── session.py        # POST /api/v1/session/reset, GET /api/v1/video/{video_id}/status
            └── health.py         # GET /healthz, GET /readyz
```
