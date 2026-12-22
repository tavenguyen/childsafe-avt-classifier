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
| `POST` | `/api/v1/video/prepare` | Extension bắn sớm lúc `onCommitted` để `media_fetcher.py` phân giải `yt-dlp` và kéo sẵn đệm `20–30 s` (`240p` + PCM `16 kHz`) | `200`, `400`, `422`, `429`, `503` |
| `POST` | `/api/v1/url/check` | Kiểm tra URL lớp 2 (chỉ nhận `hostname`, proxy Google Safe Browsing + long-tail blocklist + Redis Cache `6–24 h`) | `200`, `400`, `422`, `429`, `503` |
| `POST` | `/api/v1/infer/av` | Suy luận nhánh Audio-Visual cho 1 cửa sổ `2.0 s` từ đệm RAM (ưu tiên cao, mở khóa Safe Start) | `200`, `400`, `422`, `429`, `503`, `504` |
| `POST` | `/api/v1/infer/transcript` | Suy luận nhánh Transcript cho đoạn audio `8.0 s` từ đệm RAM (chạy nền, trả `beep_spans`) | `200`, `400`, `422`, `429`, `503`, `504` |
| `GET` | `/api/v1/video/{video_id}/status` | Tra nhanh trạng thái `video_verdict` toàn cục tại giây `0 s` | `200`, `422`, `503` |
| `POST` | `/api/v1/session/reset` | Xóa nguyên tử hàng đợi `ZSET`, bộ đếm Hysteresis và hủy `ffmpeg` prefetch cũ khi người dùng tua (`Seek`, debounce `350 ms`) | `200`, `422` |
| `GET` | `/healthz` | Liveness Probe — kiểm tra tiến trình HTTP còn sống | `200` |
| `GET` | `/readyz` | Readiness Probe — chỉ trả `200` khi đã nạp xong model và hoàn tất CUDA Warmup | `200`, `503` |

---

## 2. Hợp đồng Payload (Pydantic v2 Schema)

Mọi schema đầu vào cấu hình `ConfigDict(frozen=True, extra="forbid")` để từ chối mọi trường không khai báo.

### 2.1 `POST /api/v1/infer/av`

**Request (JSON tín hiệu nhẹ — Hướng 2, không upload media từ Client):**

```json
{
  "session_id": "a1f9c2d0-8e4b-4b2a-9c31-6f2d8e1a4b90",
  "source": "youtube",
  "video_id": "dQw4w9WgXcQ",
  "timestamp_sec": 121.4,
  "window_sec": 2.0,
  "priority": "normal",
  "is_seek": false,
  "is_ad": false,
  "playback_rate": 1.0,
  "audio_lang": "en"
}
```

Ràng buộc kiểm tra biên:
- `session_id`: UUIDv4 hợp lệ (ephemeral, đổi mới theo từng tab, không chứa thông tin định danh cá nhân).
- `source`: nền tảng nguồn (ví dụ `"youtube"`, hỗ trợ `/watch?v=` và `/shorts/`).
- `video_id`: với `source == "youtube"`, bắt buộc khớp regex chặt `^[A-Za-z0-9_-]{11}$` (chống SSRF / Argument Injection).
- `timestamp_sec >= 0.0`, `window_sec == 2.0`, `0.25 <= playback_rate <= 4.0`.
- `priority`: thuộc `{"safe_start", "normal"}`.
- `audio_lang`: mã ngôn ngữ BCP-47 tùy chọn hoặc `null` (Backend ưu tiên track âm thanh gốc không `dubbed`).

**Response (`200 OK`):**

```json
{
  "source": "youtube",
  "video_id": "dQw4w9WgXcQ",
  "window_idx": 60,
  "window_start_sec": 120.0,
  "window_end_sec": 122.0,
  "action": "ALLOW",
  "reason": null,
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

*(Khi `yt-dlp` gặp lỗi `age_restricted`, endpoint trả `action: "HARD_BLOCK"`, `reason: "platform_age_restricted"`, `probs: null` mà không chạy GPU.)*

### 2.2 `POST /api/v1/infer/transcript`

**Request (JSON tín hiệu nhẹ — Backend cắt lát `8 s` overlap `2 s` từ đệm PCM `16 kHz` trên RAM):**

```json
{
  "session_id": "a1f9c2d0-8e4b-4b2a-9c31-6f2d8e1a4b90",
  "source": "youtube",
  "video_id": "dQw4w9WgXcQ",
  "chunk_start_sec": 12.0,
  "chunk_end_sec": 20.0,
  "overlap_sec": 2.0,
  "is_ad": false,
  "audio_lang": "en"
}
```

**Response (`200 OK`):**

```json
{
  "source": "youtube",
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
      "mode": "beep",
      "word": "[REDACTED]"
    }
  ],
  "latency_ms": 1180.5
}
```

### 2.3 `POST /api/v1/video/prepare` và `POST /api/v1/url/check`

- **`POST /api/v1/video/prepare`** (bắn sớm lúc `onCommitted` khi mở `/watch?v=` hoặc `/shorts/`):
  ```json
  {
    "session_id": "a1f9c2d0-8e4b-4b2a-9c31-6f2d8e1a4b90",
    "source": "youtube",
    "video_id": "dQw4w9WgXcQ",
    "start_sec": 0.0,
    "audio_lang": null
  }
  ```
  Response (`200 OK`): `{"status": "warming", "verdict": "UNKNOWN", "reason": null, "estimated_ready_ms": 2400}` (hoặc `verdict: "HARD_BLOCK", reason: "platform_age_restricted"` ngay nếu bị giới hạn tuổi).
- **`POST /api/v1/url/check`** (Background Service Worker gọi lớp 2; **chỉ gửi `hostname`, không gửi path/query**):
  ```json
  {
    "hostname": "example.com"
  }
  ```
  Response (`200 OK`): `{"hostname": "example.com", "blocked": false, "category": null, "cache_hit": true}`.

### 2.4 `GET /api/v1/video/{video_id}/status` và `POST /api/v1/session/reset`

- `GET /api/v1/video/{video_id}/status` trả về:
  ```json
  {
    "video_id": "dQw4w9WgXcQ",
    "verdict": "UNKNOWN",
    "triggered_label": null,
    "model_version": "causal_fusion_v3"
  }
  ```
  (`verdict` nhận một trong `{"UNKNOWN", "SAFE_SEEN", "HARD_BLOCK"}`). Nếu trả `HARD_BLOCK`, Extension chặn ngay ở giây `0 s`.
- `POST /api/v1/session/reset` nhận `{"session_id": "...", "source": "youtube", "video_id": "...", "reason": "seek"}`, thực thi Lua Script xóa nguyên tử cả `hist` và `hyst` đồng thời `kill()` tiến trình `ffmpeg` prefetch cũ của phiên, trả về `{"status": "reset_ok"}`.

### 2.5 Hợp đồng lỗi tập trung (Error Contract)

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
| `av_v3:{source}:{video_id}:w2:{idx}` | `String` (JSON) | Kết quả `{action, probs, domain, context_len}` (`~100 B`) | `1800–21600 s` | Shared Cache kết quả lượng tử hóa đa nền tảng (`w2` = `2 s`); chỉ ghi khi `context_len >= L_min` và `is_ad == false` (`#3`, `#4`, `#7`) |
| `tr_v1:{source}:{video_id}:c8:{chunk_idx}` | `String` (JSON) | Kết quả `{action, language, toxic_prob, beep_spans}` (`~100 B`) | `1800–21600 s` | Shared Cache cho nhánh Transcript (`c8` = chunk `8 s` trượt `6 s`), kết hợp Single-Flight theo `(video_id, chunk_idx)` (`T6`) |
| `media_url:{source}:{video_id}` | `String` (JSON) | URL stream ngắn hạn từ `yt-dlp` + thông tin track âm thanh gốc | Ngắn (nhỏ hơn hạn chữ ký CDN) | Tránh gọi `yt-dlp` lặp lại khi tua hoặc nhiều người cùng xem |
| `url_check:{hostname}` | `String` (JSON) | `{blocked, category, source}` cho lọc URL lớp 2 | `21600–86400 s` (`6–24 h`) | Cache kết quả Google Safe Browsing / long-tail blocklist theo `hostname` |
| `feat:av:{ver}:{vid}:w:{idx}` | `String` (Bytes) | Vector đặc trưng `FP16` (`4.6 KB`) | `300–600 s` | Hot Feature Cache giúp nạp lại `[w-L+1..w-1]` trong `< 2 ms` khi chuyển từ Hit sang Miss (`#4`) |
| `video_verdict:{ver}:{vid}` | `String` (JSON) | `{verdict, triggered_label, quorum_count}` (`~80 B`) | `3600–86400 s` | Chặn ngay từ giây `0 s` cho video đã xác nhận đa phiên / kiểm chứng (`#3`, `#8`) |
| `quorum:{ver}:{vid}:voters` | `HyperLogLog` / `Set` | Tập băm các phiên độc lập báo `HARD_BLOCK` | `3600 s` | Đếm số phiên độc lập đồng thuận trước khi nâng lên Global `HARD_BLOCK` (`#8`) |

---

## 4. Quy chuẩn bảo mật và quyền riêng tư

Áp dụng trực tiếp các nguyên tắc trong `python-secure-coding`:

1. **Xác thực và chống lạm dụng tài nguyên (SSRF / Amplification):** Bắt buộc `X-API-Key` (so bằng `hmac.compare_digest`), Rate Limiting theo `session_id` / IP. Với YouTube, bắt buộc kiểm tra `video_id` khớp regex **`^[A-Za-z0-9_-]{11}$`** trước khi truyền vào `yt_dlp.YoutubeDL` — không nhận URL thô tùy ý từ Client. Giới hạn **tối đa `1` active prefetch/session** và Single-Flight theo `(video_id, segment_idx)` để chống Amplification.
2. **Xử lý media an toàn (`media_fetcher.py`):** Dùng `yt_dlp.YoutubeDL` persistent trong RAM, ưu tiên track âm thanh gốc không `dubbed`, gọi `ffmpeg` qua `subprocess` với `shell=False`, timeout cứng, tự `kill()` tiến trình cũ khi người dùng Seek; không lưu media xuống đĩa.
3. **Proxy an toàn cho URL Check lớp 2:** `/api/v1/url/check` chỉ nhận `hostname` (từ chối path/query để giữ quyền riêng tư duyệt web), giấu Google Safe Browsing API Key ở Server.
4. **Nạp mô hình an toàn:** Trọng số `causal_fusion_v3` dùng định dạng `safetensors` (`model_fp16.safetensors`), không dùng `pickle` hay `torch.load(..., weights_only=False)`. Các backbone Hugging Face pin rõ mã commit `revision` khi triển khai production.
5. **Quyền riêng tư trẻ em (Zero-Retention):** Đệm `240p` nén và PCM `16 kHz` chỉ nằm trong RAM theo vòng đời phiên, không ghi xuống đĩa và không xuất vào log. `session_id` là UUIDv4 tạm thời sinh theo từng tab, tự hủy sau `300 s`.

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
│   ├── media_fetcher.py          # yt_dlp persistent + prefetch 20-30s (240p + PCM 16kHz), Single-Flight, kill() khi Seek
│   ├── media_decoder.py          # Giải mã RGB cuốn chiếu 2s (16->4) từ đệm 240p nén & cắt lát 8s overlap 2s cho Whisper
│   ├── av_engine.py              # Nạp causal_fusion_v3 (.safetensors) + calibration.json + 3 backbones + SigLIP Router
│   └── transcript_engine.py      # Faster-Whisper + Silero VAD + RoBERTa + Lexicon
└── api/
    └── v1/
        ├── deps.py               # Annotated[..., Depends(...)]
        └── routers/
            ├── av.py             # POST /api/v1/infer/av
            ├── transcript.py     # POST /api/v1/infer/transcript
            ├── prepare.py        # POST /api/v1/video/prepare
            ├── url_check.py      # POST /api/v1/url/check
            ├── session.py        # POST /api/v1/session/reset, GET /api/v1/video/{video_id}/status
            └── health.py         # GET /healthz, GET /readyz
```
