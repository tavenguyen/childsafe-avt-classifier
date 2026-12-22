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
| Tài liệu liên quan | [00-backend-architecture-overview.md](./00-backend-architecture-overview.md) · [07-architecture-weaknesses-and-hardening-report.md](./07-architecture-weaknesses-and-hardening-report.md) · [08-deployment-modal-and-selfhost.md](./08-deployment-modal-and-selfhost.md) · [10-security-anti-abuse-and-hardening.md](./10-security-anti-abuse-and-hardening.md) |

---

## 1. Danh mục REST Endpoints

Mọi endpoint nghiệp vụ đặt dưới tiền tố `/api/v1`, tuân thủ cấu hình triển khai công khai của [08-deployment-modal-and-selfhost.md](./08-deployment-modal-and-selfhost.md): giới hạn kích thước request `<= 16 KB`, áp **Tiered Rate Limit theo IP**, hỗ trợ header tùy chọn `X-Demo-Code` (ứng với biến `CHILDSAFE_DEMO_ACCESS_CODE`, so sánh bằng `hmac.compare_digest`, tắt mặc định cho public demo), và khóa CORS theo Extension ID cố định (nhờ ghim trường `"key"` công khai trong `manifest.json`). Chi tiết bảo mật xem tại [10-security-anti-abuse-and-hardening.md](./10-security-anti-abuse-and-hardening.md).

| Method | Đường dẫn | Mục đích | Mã phản hồi chuẩn |
|---|---|---|---|
| `POST` | `/api/v1/video/prepare` | Extension bắn sớm lúc `onCommitted` để `media_fetcher.py` phân giải `yt-dlp` và kéo sẵn đệm `20–30 s` (`240p` + PCM `16 kHz`) | `200`, `400`, `422`, `429`, `503` |
| `POST` | `/api/v1/url/check` | Kiểm tra URL lớp 2 (chỉ nhận `hostname`, proxy Google Safe Browsing + long-tail blocklist + Redis Cache `6–24 h`) | `200`, `400`, `422`, `429`, `503` |
| `POST` | `/api/v1/infer/av` | Suy luận nhánh Audio-Visual cho 1 cửa sổ `2.0 s` từ đệm RAM (ưu tiên cao, mở khóa Safe Start) | `200`, `400`, `422`, `429`, `503`, `504` |
| `POST` | `/api/v1/infer/transcript` | Suy luận nhánh Transcript cho đoạn audio `8.0 s` từ đệm RAM (chạy nền, trả `beep_spans`) | `200`, `400`, `422`, `429`, `503`, `504` |
| `GET` | `/api/v1/video/{video_id}/status` | Tra nhanh trạng thái `video_verdict` toàn cục tại giây `0 s` | `200`, `422`, `503` |
| `POST` | `/api/v1/session/reset` | Xóa nguyên tử hàng đợi `ZSET`, bộ đếm Hysteresis và hủy `ffmpeg` prefetch cũ khi người dùng tua (`Seek`, debounce `350 ms`) | `200`, `422` |
| `GET` | `/healthz` | Liveness Probe — kiểm tra tiến trình HTTP còn sống | `200` |
| `GET` | `/readyz` | Readiness Probe — mở sớm `200` khi nhánh AV đã nạp xong + hoàn tất CUDA Warmup (`{"status": "ready", "av_ready": true, "transcript_ready": bool}`) theo Tài liệu `08` | `200`, `503` |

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
  "source_mode": "live",
  "context_len": 8,
  "model_version": "causal_fusion_v3",
  "latency_ms": 248.3
}
```

*(Ghi chú biên: `source_mode` nhận `"live"` hoặc `"demo_cache"` khi phục vụ từ `/demo-cache`. Khi `yt-dlp` gặp `age_restricted`, endpoint trả `action: "HARD_BLOCK"`, `reason: "platform_age_restricted"`, `probs: null` mà không chạy GPU. Nếu bị YouTube chặn bot, livestream hoặc bật `DEMO_ONLY_MODE`, trả mã lỗi chuẩn hóa riêng ở Mục 2.5 để không gán nhầm thành `HARD_BLOCK`.)*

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

Danh mục mã `error_code` chuẩn hóa:
- `INFERENCE_TIMEOUT` (`504`): quá hạn suy luận trên Server.
- `TRANSCRIPT_WARMING_UP` (`503`): nhánh AV đã sẵn sàng nhưng Whisper/RoBERTa còn đang nạp nền (Extension retry nền sau `2 s`, **không** bật Safe Curtain).
- `YOUTUBE_BOT_BLOCKED` (`503`): IP cloud bị YouTube hỏi xác minh bot (`yt-dlp` lỗi bot/429); tách biệt hoàn toàn khỏi `platform_age_restricted`.
- `UNSUPPORTED_LIVESTREAM` (`422`): video có cờ `is_live = true`, không có đệm tương lai `20–30 s`.
- `DEMO_ONLY_RESTRICTED` (`403`): Server đang bật nút ngắt khẩn cấp `DEMO_ONLY_MODE=true`, chỉ cho phép 4–6 video trong `/demo-cache`.
- `RATE_LIMIT_EXCEEDED` (`429`), `PAYLOAD_TOO_LARGE` (`413`), `SESSION_OWNERSHIP_MISMATCH` (`403`).

---

## 3. Bảng chuẩn State & Cache Key Schema (`STORE_BACKEND=memory` & Redis mở rộng)

Trong phạm vi triển khai đồ án theo [08-deployment-modal-and-selfhost.md](./08-deployment-modal-and-selfhost.md) (1 container `max_containers=1` trên Modal hoặc `uvicorn --workers 1` trên Colab), tầng này chạy bằng **`STORE_BACKEND=memory`** dùng `asyncio.Lock` (đồng bộ nguyên tử `hist` + `hyst`) và `OrderedDict` **Bounded LRU** có trần cứng (`MAX_SESSIONS=200`, `MAX_AV_CACHE=10_000`, `MAX_TR_CACHE=5_000`, `MAX_FEAT_CACHE=1_000`, `MAX_URL_CACHE=5_000`, tổng RAM `< 80 MB` chống OOM Kill). Khi mở rộng sang `STORE_BACKEND=redis`, cấu hình bắt buộc: `maxmemory <ngưỡng RAM>`, `maxmemory-policy allkeys-lru`, `socket_timeout = 0.08 s`, `socket_connect_timeout = 0.08 s`.

| Mẫu khóa (Key Pattern) | Kiểu dữ liệu | Nội dung lưu trữ | TTL | Mục đích |
|---|---|---|---|---|
| `session:{sid}:video:{vid}:hist` | `ZSET` / Bounded List | Member = vector `FP16` (`2304` chiều) + **1 byte `audio_valid`** (`4.61 KB`), Score = `window_idx` | `300 s` (sliding) | Giữ đúng $L$ cửa sổ gần nhất kèm cờ `audio_valid` cho `missing_audio_emb`, cô lập từng phiên (`#1`, `M6`) |
| `session:{sid}:video:{vid}:hyst` | `Hash` / Dict | `owner_fingerprint`, `last_window_idx`, `domain_ema`, `hits_violence`, `hits_disturbing`, `hits_nsfw` | `300 s` (sliding) | Theo dõi Hysteresis 2 ngưỡng, EMA phân miền và chữ ký chủ phiên chống reset trái phép; xóa nguyên tử cùng `hist` (`#7`, `#10`, `SEC-2`) |
| `av_v3:{source}:{video_id}:w2:{idx}` | `String` (JSON) | Kết quả `{action, probs, domain, context_len}` (`~100 B`) | `1800–21600 s` | Shared Cache kết quả lượng tử hóa đa nền tảng (`w2` = `2 s`); chỉ ghi khi `context_len >= L_min` và `is_ad == false` (`#3`, `#4`, `#7`) |
| `tr_v1:{source}:{video_id}:c8:{chunk_idx}` | `String` (JSON) | Kết quả `{action, language, toxic_prob, beep_spans}` (`~100 B`) | `1800–21600 s` | Shared Cache cho nhánh Transcript (`c8` = chunk `8 s` trượt `6 s`), kết hợp Single-Flight theo `(video_id, chunk_idx)` (`T6`) |
| `media_url:{source}:{video_id}` | `String` (JSON) | URL stream ngắn hạn từ `yt-dlp` + thông tin track âm thanh gốc + `duration_sec` | Ngắn (nhỏ hơn hạn chữ ký CDN) | Tránh gọi `yt-dlp` lặp lại khi tua hoặc nhiều người cùng xem |
| `invalid_video:{source}:{video_id}` | `String` | Lý do lỗi (`not_found`, `private`, `is_live`) | `300 s` | Negative Cache chống bot bắn lặp ID rác làm cạn lượt gọi `yt-dlp` (`SEC-2`) |
| `url_check:{hostname}` | `String` (JSON) | `{blocked, category, source}` cho lọc URL lớp 2 | `21600–86400 s` (`6–24 h`) | Cache kết quả Google Safe Browsing / long-tail blocklist theo `hostname` |
| `feat:av:{ver}:{vid}:w:{idx}` | `String` (Bytes) | Vector đặc trưng `FP16` + **1 byte `audio_valid`** (`4.61 KB`) | `300–600 s` | Hot Feature Cache giúp nạp lại `[w-L+1..w-1]` trong `< 2 ms` khi chuyển từ Hit sang Miss (`#4`, `M6`) |
| `video_verdict:{ver}:{vid}` | `String` (JSON) | `{verdict, triggered_label, quorum_count}` (`~80 B`) | `3600–86400 s` | Chặn ngay từ giây `0 s` cho video đã xác nhận đa mạng / kiểm chứng (`#3`, `#8`) |
| `quorum:{ver}:{vid}:voters` | `Set` | Tập băm **`ip_subnet_hash`** (không dùng `session_id`) | `3600 s` | Đếm số nguồn mạng độc lập trước khi nâng lên Global `HARD_BLOCK`, chống 1 máy tạo nhiều phiên phá video sạch (`SEC-2`) |

---

## 4. Quy chuẩn bảo mật và quyền riêng tư

Áp dụng trực tiếp các nguyên tắc trong `python-secure-coding` và chi tiết 5 lớp phòng thủ `SEC-1..SEC-5` tại [10-security-anti-abuse-and-hardening.md](./10-security-anti-abuse-and-hardening.md):

1. **Chống đốt credit & chống lạm dụng (Tiered Rate Limit + `DEMO_ONLY_MODE`):** Áp Rate Limit theo chi phí endpoint trên IP thật (`/prepare` `6/phút`, `/infer/av` `45/phút`, `/infer/transcript` `15/phút`, `/url/check` `30/phút`), giới hạn body HTTP `<= 16 KB`, tối đa `5` phiên/IP, `3` prefetch đồng thời toàn container, trần RAM đệm `256 MB`, hỗ trợ `X-Demo-Code` (`hmac.compare_digest`) và nút ngắt khẩn cấp `DEMO_ONLY_MODE=true`.
2. **Chống SSRF & Argument Injection (`media_fetcher.py`):** Chỉ nhận `video_id` khớp regex `^[A-Za-z0-9_-]{11}$`, luôn ghép thành `https://www.youtube.com/watch?v={video_id}` (tránh lỗi ID bắt đầu bằng dấu `-`). Mọi URL CDN từ `yt-dlp` phải qua kiểm tra `https`, đuôi `.googlevideo.com`, và DNS `ipaddress.is_global`. Gọi `ffmpeg` qua `shell=False` với `-protocol_whitelist https,tls,tcp,crypto` (hoặc `file` cho `/demo-cache` đã `Path.resolve().is_relative_to`), `-t 30`, giới hạn `10 MB`, timeout `10 s` và `killpg()` khi Seek.
3. **Proxy an toàn cho URL Check lớp 2:** `/api/v1/url/check` chỉ nhận `hostname` chuẩn RFC 1035 (`max_length=253`), từ chối path/query, IP literals (`127.0.0.1`, `192.168.x.x`) và miền nội bộ (`.local`, `.internal`), đặt trần `MAX_DAILY_GSB_CALLS = 500`, giấu Google Safe Browsing API Key trong Modal Secrets (`SecretStr`).
4. **Nạp mô hình an toàn & SAST:** Trọng số `causal_fusion_v3` dùng `safetensors` (`model_fp16.safetensors`), cấm `pickle`/`torch.load(..., weights_only=False)`. Pin rõ commit `revision` SHA cho 5 model Hugging Face và xác minh SHA-256 cho `roberta_toxic_int8.onnx`. Chạy `ruff check --select S`, `bandit -r src` và `pip-audit --strict`.
5. **Quyền riêng tư trẻ em (Zero-Retention):** Đệm `240p` nén và PCM `16 kHz` chỉ nằm trên RAM theo vòng đời phiên, không lưu đĩa, không ghi log kèm IP thô; `logging.Filter` tự động che mọi chuỗi secret. `session_id` là UUIDv4 tạm thời gắn `owner_fingerprint`, tự hủy sau `300 s`.

---

## 5. Kiến trúc mã nguồn đích (`src/childsafe_api/`, `extension/`, `deploy/`)

Cấu trúc phân tầng theo `python-oop-modules` và `python-frameworks` giữ đồ thị phụ thuộc một chiều (`api -> services -> domain <- adapters`), tách logic nghiệp vụ thuần ra khỏi FastAPI để kiểm thử bằng `pytest` + `httpx.ASGITransport` (không cần GPU):

```text
src/childsafe_api/
├── __init__.py
├── main.py                       # create_app(), lifespan (nạp AV -> /readyz sớm, Transcript nền), 16KB limit, CORS, headers
├── assets/                       # Tài sản tĩnh được git track (KHÔNG đặt trong data/ vì bị .gitignore chặn)
│   ├── blocklist_longtail.txt    # Danh sách tên miền long-tail sinh bởi scripts/build_blocklist.py
│   ├── ldnoobw_en.txt            # Từ điển Lexicon tiếng Anh (LDNOOBW)
│   └── ldnoobw_vi.txt            # Từ điển Lexicon tiếng Việt cơ bản
├── core/
│   ├── config.py                 # Settings(BaseSettings, env_prefix="CHILDSAFE_", SecretStr)
│   ├── errors.py                 # DomainError, YoutubeBotBlockedError, DemoOnlyRestrictedError, ...
│   ├── security.py               # X-Demo-Code (hmac.compare_digest), IP owner_fingerprint, subnet hash
│   ├── rate_limit.py             # Tiered Token-Bucket Rate Limiter theo IP & chi phí endpoint
│   ├── net_guard.py              # validate_media_stream_url (.googlevideo.com + DNS is_global), hostname RFC-1035
│   └── logging_hygiene.py        # logging.Filter tự động che SecretStr/token/cookie khỏi log
├── domain/
│   ├── models.py                 # StrEnum (ActionType, DomainType, LabelName) & frozen dataclass value objects
│   ├── quantization.py           # quantize_window_idx(timestamp_sec, window_sec)
│   ├── policy.py                 # CalibrationConfig, apply_temperature_scaling(), evaluate_tiered_policy()
│   └── protocols.py              # StateStore, AVInferenceEngine, TranscriptEngine, MediaFetcher, MediaDecoder
├── schemas/
│   ├── av.py                     # AVInferRequest, AVInferResponse, LabelScores (Pydantic v2 extra="forbid")
│   ├── transcript.py             # TranscriptInferRequest, TranscriptInferResponse, BeepSpan(mode="beep"|"silent_mute")
│   ├── prepare.py                # VideoPrepareRequest, VideoPrepareResponse
│   ├── url_check.py              # URLCheckRequest (strict RFC-1035 hostname), URLCheckResponse
│   ├── session.py                # SessionResetRequest, VideoStatusResponse
│   └── health.py                 # HealthResponse, ReadyResponse(av_ready, transcript_ready)
├── services/
│   ├── single_flight.py          # Request Coalescing theo (video_id, window_idx) / (video_id, chunk_idx)
│   ├── dynamic_batcher.py        # Async DynamicBatcher(max_batch_size, max_wait_ms, safe_start priority, maxsize=32)
│   ├── av_orchestrator.py        # Cache -> Single-Flight -> Media -> GPU Batch -> StateStore Lock -> Policy
│   └── transcript_orchestrator.py# Cache tr_v1 -> Single-Flight -> Semaphore + to_thread -> Whisper + RoBERTa + Lexicon
├── adapters/
│   ├── memory_store.py           # Bounded LRU StateStore (STORE_BACKEND=memory, asyncio.Lock, < 80 MB)
│   ├── redis_store.py            # Async Redis StateStore (hướng mở rộng §7 Tài liệu 08)
│   ├── demo_cache.py             # Đọc Pre-cached Demo Pack từ /demo-cache (Path.resolve().is_relative_to)
│   ├── media_fetcher.py          # yt_dlp persistent + đệm RAM <= 256 MB, Circuit Breaker, Negative Cache, killpg()
│   ├── media_decoder.py          # Giải mã RGB cuốn chiếu 2s (16->4) + cắt lát 8s overlap 2s (-protocol_whitelist)
│   ├── url_checker.py            # Long-tail blocklist + Google Safe Browsing (MAX_DAILY_GSB_CALLS=500) + cache
│   ├── av_engine.py              # causal_fusion_v3 (.safetensors) + 3 backbones + SigLIP Router (right-pad seq_mask)
│   ├── transcript_engine.py      # Silero VAD + faster-whisper small + RoBERTa ONNX INT8/FP16 + LDNOOBW
│   └── mock_engines.py           # Mock AV/Transcript/Media để test local & Extension không cần GPU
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

deploy/
└── modal_app.py                  # Modal Starter (gpu="T4", cpu=4.0, memory=12288, max_containers=1, /demo-cache)
notebooks/
└── colab_backend_server.ipynb    # Dự phòng Google Colab T4 + Cloudflare Quick Tunnel + Drive cache
scripts/
├── build_blocklist.py            # Lọc StevenBlack/hosts -> extension/rules/blocklist_static.json + assets/longtail
├── export_roberta_onnx.py        # Export ONNX INT8 + kiểm chứng < 0.02 diff + xuất SHA-256
└── benchmark_backend_batching.py # Stress Test GPU Batching (/demo-cache) & Live Prefetch + độ nhạy 144p/240p/360p
extension/                        # Chrome Extension MV3 (manifest.json ghim "key", background, adapters, Shadow DOM UI, Beep)
tests/
├── api/                          # Unit & API tests với httpx.ASGITransport
└── security/                     # Bộ test mô phỏng tấn công cho SEC-1..SEC-5
```
