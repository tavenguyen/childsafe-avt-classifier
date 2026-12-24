---
doc_id: CONCEPT-BACK-000
title: "Bản đồ Kiến trúc Backend API: ChildSafe Audio-Visual-Transcript"
subtitle: "Tổng quan 4 tầng xử lý, bản đồ kiến thức nền tảng cho báo cáo và mục lục 10 tài liệu chuyên sâu"
version: "0.1.0"
status: draft
date: "2026-12-19"
language: vi
scope: "Bản đồ tổng thể kiến trúc Backend API chạy mô hình causal_fusion_v3 theo thời gian thực, danh mục kiến thức web/backend nền tảng và liên kết điều hướng tài liệu chi tiết"
related: "docs/00-idea.md, docs/concepts/architecture/00-architecture-overview.md, docs/concepts/client/00-client-server-boundary-and-overview.md, docs/concepts/training/00-training-pipeline-overview.md, docs/training-log.md"
---

# Bản đồ Kiến trúc Backend API: ChildSafe Audio-Visual-Transcript

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + Reference Map |
| Đối tượng đọc | Nhóm nghiên cứu, kỹ sư ML, người xây dựng Backend API và Web Extension |
| Mục tiêu | Nắm trọn cấu trúc Backend API 4 tầng, tra cứu nhanh kiến thức nền tảng để viết chương Thiết kế Hệ thống và Thực nghiệm Hiệu năng trong báo cáo |
| Tài liệu liên quan | [00-idea.md](../../00-idea.md) · [00-architecture-overview.md](../architecture/00-architecture-overview.md) · [00-client-server-boundary-and-overview.md](../client/00-client-server-boundary-and-overview.md) · [training-log.md](../../training-log.md) |

---

## 1. Kết luận thiết kế

Backend API của ChildSafe AVT phục vụ mô hình đã chốt `causal_fusion_v3` ($W = 2.0\text{ s}$, $N_{\text{CLIP}} = 4$, `Macro PR-AUC = 0.9891`, `Macro F2 = 0.9530`) dưới hai ràng buộc vận hành cứng:

1. Hai nhánh suy luận Audio-Visual và Transcript chạy song song, tách biệt thành hai request bất đồng bộ độc lập để nhánh nặng mở khóa màn hình chờ sớm ở giây `0 s`.
2. Độ trễ phân vị $P_{95}$ của nhánh Audio-Visual phải giữ ở mức $\le 500\text{ ms}$ để không phá vỡ cơ chế đệm nhìn trước (Look-ahead Buffering) trên Web Extension.

Toàn bộ hệ thống chia thành bốn tầng có ranh giới trách nhiệm rõ ràng. Ở phạm vi triển khai đồ án theo [08-deployment-modal-and-selfhost.md](./08-deployment-modal-and-selfhost.md), hệ thống chạy trên **1 container GPU duy nhất** (`Modal Starter` với `max_containers=1` hoặc dự phòng `Google Colab T4` với `uvicorn --workers 1`) dùng `STORE_BACKEND=memory` có trần RAM cứng; còn kiến trúc tách FastAPI Gateway khỏi GPU Worker qua Redis được giữ làm hướng mở rộng ngang khi lên quy mô thương mại.

![Kiến trúc Backend API 4 tầng ChildSafe AVT](./assets/fig01_backend_4layer_architecture.png)

---

## 2. Tóm tắt bốn tầng kiến trúc

| Tầng | Công nghệ chính | Trách nhiệm | Ràng buộc then chốt |
|---|---|---|---|
| **1. Tiếp nhận & Điều phối** | FastAPI, Pydantic v2, `asyncio` | Nhận tín hiệu nhẹ từ Thin Extension (`/v1/infer/av`, `/v1/infer/transcript`, `/v1/video/prepare`, `/v1/url/check`), kiểm tra schema (`video_id` regex `^[A-Za-z0-9_-]{11}$`), Tiered Rate Limit theo IP + `X-Demo-Code` tùy chọn + CORS theo Extension ID cố định, giới hạn body `<= 16 KB`, gộp request trùng (Single-Flight) | Không upload WAV/JPEG từ Client; không chạy giải mã media hoặc suy luận AI trực tiếp trên Event Loop |
| **2. Bộ nhớ đệm & Trạng thái** | `STORE_BACKEND=memory` (`asyncio.Lock` + Bounded LRU `< 80 MB`) cho đồ án; mở rộng sang Redis (`String/JSON`, `ZSET`, Lua Script) | Lưu hàng đợi lịch sử $L$ vector kèm cờ `audio_valid` theo phiên gắn IP (`session_id + video_id`), bộ đếm Hysteresis nguyên tử, Shared Cache `av_v3:{source}:{video_id}:w2:{window_idx}`, `tr_v1:{source}:{video_id}:c8:{chunk_idx}`, `media_url:{source}:{video_id}`, `url_check:{hostname}` (6–24 h) và Hot Feature Cache | TTL `300 s` cho trạng thái phiên; trần RAM cứng chống OOM Kill trên 1 container (`max_containers=1`); Quorum đếm theo `ip_subnet_hash` |
| **3. Giải mã & Suy luận** | `media_fetcher.py` (`yt-dlp` persistent), CPU Decoder Pool, Dynamic Batcher, GPU Worker (`FP16`), Transcript Worker | Kéo đệm `20–30 s` (`240p` nén ~2–4 MB + PCM `16 kHz` ~960 KB) vào RAM, giải mã RGB cuốn chiếu từng cửa sổ `2 s` (`16 -> 4`), gom lô động $(B_{\max}, t_{\text{wait}})$ trên GPU cho VideoMAE + SigLIP + AST + `causal_fusion_v3`, chạy song song Faster-Whisper + RoBERTa (`8 s`, overlap `2 s`) | Tách tiến trình GPU AV khỏi Transcript; tối đa 1 active prefetch/session; tự `kill()` `ffmpeg` cũ khi Seek |
| **4. Quyết định & Phản hồi** | Temperature Scaling, SigLIP Domain Router, Hysteresis, Fail-Closed | Hiệu chuẩn xác suất theo miền (`animation` / `live_action`), áp ngưỡng $\tau_{\text{med}}, \tau_{\text{high}}$, ánh xạ `age_restricted` thành `HARD_BLOCK (reason: "platform_age_restricted")`, trả `ALLOW`, `SOFT_INTERVENTION` hoặc `HARD_BLOCK` | Safe Curtain 2 ngưỡng: `cold_start_timeout = 8 s` (giây `0 s`) và `steady_state_timeout = 3 s` (steady-state) |

---

## 3. Bản đồ kiến thức nền tảng cho báo cáo

Bảng dưới đây gom toàn bộ khái niệm nền tảng về kiến trúc web, hệ thống phân tán và triển khai mô hình học sâu (ML Serving) xuất hiện trong thiết kế Backend. Mỗi nhóm gắn với tài liệu giải thích chi tiết và mục tương ứng khi viết báo cáo đồ án.

| Nhóm kiến thức | Các khái niệm cần nắm | Tài liệu | Mục áp dụng trong báo cáo |
|---|---|---|---|
| **1. Nền tảng Web & API** | Client–Server, HTTP Request/Response, REST & OpenAPI, JSON vs Binary/Multipart, HTTP Status Codes (`200`, `400`, `422`, `503`, `504`), CORS, API Key, Rate Limit | [01](./01-web-api-foundations-and-async-dual-stream.md), [06](./06-api-contract-and-code-blueprint.md) | Chương Thiết kế Giao tiếp Client–Server |
| **2. Bất đồng bộ & Concurrency** | Sync (Blocking) vs Async (Non-blocking), `asyncio` Event Loop, `asyncio.to_thread` vs Worker Queue, Backpressure (`Semaphore`, Bounded Queue), `lifespan`, `/healthz` và `/readyz` | [01](./01-web-api-foundations-and-async-dual-stream.md), [03](./03-decoding-and-gpu-dynamic-batching.md), [06](./06-api-contract-and-code-blueprint.md) | Lý giải chọn FastAPI và tách 2 luồng AV / Transcript |
| **3. Trạng thái & Bộ nhớ đệm** | Stateless vs Stateful, Client Cache vs Server Shared Cache, Redis (`String/JSON`, `ZSET`), TTL, LRU Eviction, ước lượng RAM cho 100k video và 1k phiên, Timestamp Quantization, Cache Poisoning, Hot Feature Cache, Single-Flight | [02](./02-state-management-redis-and-caching.md) | Chương Quản lý Trạng thái và Tối ưu Bộ nhớ |
| **4. Media Decoding & GPU Serving** | Codec video/audio, Server-Fetch `240p`/Audio Prefetch (`media_fetcher.py`), CPU-Bound vs GPU-Bound, GPU Starvation, Shared Decoding `16 -> 4`, Dynamic Batching (`max_batch_size`, `max_wait_ms`, làn ưu tiên `t=0`), Dual Allocator OOM (PyTorch vs CTranslate2) | [03](./03-decoding-and-gpu-dynamic-batching.md) | Chương Tối ưu Suy luận Đa phương thức trên GPU |
| **5. Chính sách & Chịu lỗi** | Fail-Open vs Fail-Closed, Timeout, Retry với Exponential Backoff + Jitter, Temperature Scaling, SigLIP Domain Router, Hysteresis 2 ngưỡng, Word-level Timestamps, cô lập quảng cáo YouTube | [04](./04-policy-fail-closed-and-resilience.md) | Chương Chính sách Phản ứng và An toàn Vận hành |
| **6. Đo hiệu năng & Stress Test** | Latency vs Throughput, Tail Latency (`P50`, `P95`, `P99`) so với Average, GPU Warmup, `torch.cuda.synchronize()`, `torch.cuda.max_memory_allocated()`, Saturation Point, Horizontal Scaling | [05](./05-stress-testing-and-capacity-planning.md) | Chương Thực nghiệm Hiệu năng và Khả năng Chịu tải |
| **7. Rủi ro, Bảo mật & Chống phá** | 10 điểm yếu kiến trúc (`#1–#10`), Threat Model Modal công khai, Tiered Rate Limit & `DEMO_ONLY_MODE`, chống OOM/Quorum sabotage từ Extension, SSRF/Argument Injection (`ffmpeg`), Zero-Retention privacy, SAST (`ruff S`, `bandit`, `pip-audit`) | [06](./06-api-contract-and-code-blueprint.md), [07](./07-architecture-weaknesses-and-hardening-report.md), [10](./10-security-anti-abuse-and-hardening.md) | Chương Phân tích Rủi ro, An ninh mạng và Hạn chế |

---

## 4. Mục lục bộ tài liệu Backend (`docs/concepts/backend/`)

| STT | Tài liệu | Loại Diátaxis | Nội dung chính |
|---|---|---|---|
| 01 | [01-web-api-foundations-and-async-dual-stream.md](./01-web-api-foundations-and-async-dual-stream.md) | Explanation | Kiến thức web cơ bản (HTTP, Sync/Async, Event Loop, FastAPI) và lý do tách 2 luồng AV / Transcript |
| 02 | [02-state-management-redis-and-caching.md](./02-state-management-redis-and-caching.md) | Explanation + Reference | Stateless vs Stateful, Client Cache vs Redis Shared Cache, `ZSET` cô lập phiên, lượng tử hóa khóa, tính RAM, chống History Hole và Cache Poisoning |
| 03 | [03-decoding-and-gpu-dynamic-batching.md](./03-decoding-and-gpu-dynamic-batching.md) | Explanation | Giải nút thắt CPU Decoding, payload `224x224`, Shared Decoding `16 -> 4`, Dynamic Batching, tách GPU AV khỏi Transcript và bẫy `uvicorn --workers N` |
| 04 | [04-policy-fail-closed-and-resilience.md](./04-policy-fail-closed-and-resilience.md) | Explanation + Reference | Calibration của `causal_fusion_v3`, SigLIP Domain Router theo EMA, Hysteresis 2 ngưỡng, Word-level Beep và máy trạng thái Fail-Closed Safe Curtain |
| 05 | [05-stress-testing-and-capacity-planning.md](./05-stress-testing-and-capacity-planning.md) | How-to + Explanation | Khái niệm `P50/P95/P99`, Throughput, Peak VRAM, Saturation Point và quy trình Stress Test chọn `(B_max, t_wait)` với dữ liệu thật |
| 06 | [06-api-contract-and-code-blueprint.md](./06-api-contract-and-code-blueprint.md) | Reference | Đặc tả toàn bộ REST Endpoints, JSON Schema Pydantic v2, Redis Key Schema, chuẩn bảo mật và cây thư mục `src/childsafe_api/` |
| 07 | [07-architecture-weaknesses-and-hardening-report.md](./07-architecture-weaknesses-and-hardening-report.md) | Reference | Báo cáo tổng hợp 10 điểm yếu kiến trúc (`#1–#10`), trạng thái sau Hướng 2 và ràng buộc đồng bộ sang Web Extension và Hạ tầng |
| 08 | [08-deployment-modal-and-selfhost.md](./08-deployment-modal-and-selfhost.md) | Explanation + Reference | Triển khai GPU 0đ trên Modal Starter (`max_containers=1`), dự phòng Google Colab T4 + Cloudflare Tunnel, bảng điểm yếu `D1–D7` / `CF1–CF4` và hướng mở rộng tương lai |
| 09 | [09-transcript-pipeline-and-calibration.md](./09-transcript-pipeline-and-calibration.md) | Explanation + Reference | Kiến trúc nhánh Transcript (`Silero VAD`, `faster-whisper small`, `RoBERTa ONNX INT8`), giải thích `Lexicon` + `Silent Mute` fallback (`DD-16`) và khử trùng chunk chồng lấn |
| 10 | [10-security-anti-abuse-and-hardening.md](./10-security-anti-abuse-and-hardening.md) | Explanation + Security Reference | Threat Model theo Tài liệu `08`, 5 lớp phòng thủ `SEC-1..SEC-5` chống đốt credit Modal, chống lợi dụng Extension phá Server, chống SSRF/XSS và bộ test bảo mật tự động |
| 11 | [11-live-deployment-findings-and-limitations.md](./11-live-deployment-findings-and-limitations.md) | Reference (Empirical Findings) | Số liệu đo thật trên Modal Starter (GPU T4 + 4 vCPU), thực nghiệm chặn IP datacenter/PO Token của YouTube, tổng hợp lỗi production đã vá và giới hạn hệ thống |

> Xem thêm ranh giới Client–Server (Hướng 2: Thin Extension + Server-Fetch `240p`/Audio Prefetch + URL Filter 2 lớp) tại [00-client-server-boundary-and-overview.md](../client/00-client-server-boundary-and-overview.md), và lộ trình triển khai chính thức (`ADR-001`–`ADR-010`, checklist `Phase 0`–`Phase 5`, Verification & Rollback) tại [implementation-roadmap.md](../../implementation-roadmap.md).
