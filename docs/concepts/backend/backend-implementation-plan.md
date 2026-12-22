# Kế hoạch Thiết kế Kiến trúc Backend API, Tài liệu Nền tảng & Hình minh họa

> [!NOTE]
> **Cập nhật ranh giới Client–Server (Hướng 2):** Kế hoạch lịch sử dưới đây được lập theo giả định cũ (Extension gửi 16 ảnh JPEG `224×224` + audio). Ranh giới mới đã chốt (**Thin Extension + Server-Fetch Gọn `240p`/Audio Prefetch + URL Filter 2 lớp**, bỏ lọc từ khóa Metadata) được đặc tả đồng bộ tại [00-client-server-boundary-and-overview.md](../client/00-client-server-boundary-and-overview.md) và đã cập nhật vào bộ `docs/concepts/backend/00..07`.

## 1. Mục tiêu & Bối cảnh

Xây dựng trọn bộ **thiết kế kiến trúc Backend API** cho hệ thống **ChildSafe Audio-Visual-Transcript**, đồng thời chuẩn hóa thành một bộ **tài liệu học thuật & kỹ thuật** tại `docs/concepts/backend/` (ngang hàng với `docs/concepts/architecture/` và `docs/concepts/training/`) kèm **6 hình minh họa chuẩn 3Blue1Brown**.

Hệ thống Backend phải kế thừa trọn vẹn mô hình đã chốt **`causal_fusion_v3`** (`runs/causal_fusion_v3/`, $W = 2.0\text{s}$, $N_{\text{CLIP}} = 4$, `Macro PR-AUC = 0.9891`, `Macro F2 = 0.9530`, có `domain_calibration` cho `animation` vs `live_action`), giữ vững **2 ràng buộc cốt lõi** (chạy song song 2 luồng Audio-Visual + Transcript và duy trì độ trễ `P95 <= 500ms` cho Look-ahead Buffering) và **vá triệt để 3 điểm yếu chí mạng** đã chỉ ra trong phiên review kiến trúc:

1. **Xung đột trạng thái & sai thứ tự chuỗi trên Redis** $\rightarrow$ Cô lập hàng đợi lịch sử theo `(session_id, video_id)` bằng Redis `ZSET` sắp theo `window_idx` + cơ chế phát hiện `Seek/Gap` để Flush Queue.
2. **Nút thắt giải mã CPU & băng thông upload** $\rightarrow$ Chuẩn hóa payload nhẹ (`224×224` + `16 kHz` từ Extension) làm đường chính, kết hợp tách rời **CPU Decoder Worker Pool** khỏi **GPU Dynamic Batching Worker** cho chế độ fallback clip nén.
3. **Trượt khóa Cache & đầu độc Cache toàn cục** $\rightarrow$ Lượng tử hóa thời gian `window_idx = floor(t / W)`, gắn `model_version` vào khóa, và áp dụng cơ chế xác nhận 2 tầng + TTL hữu hạn trước khi nâng cờ `HARD_BLOCK` toàn video.

Bộ tài liệu được biên soạn theo khung **Diátaxis** (*Explanation* cho phần kiến thức nền tảng dễ hiểu, *How-to* cho quy trình Stress Test, *Reference* cho API Contract & Redis Schema), sau đó chạy soát/chỉnh văn phong bằng **`humanizer` + `humanizer-vi`** (hỏi rõ mode *soát / sửa nhẹ / viết lại* trước khi sửa, bảo toàn 100% số liệu, thuật ngữ gốc, công thức, bảng và code). Cách làm này giúp người chưa học chuyên sâu về kiến trúc web vẫn nắm chắc bản chất từ gốc và có văn phong học thuật tự nhiên để viết chương **Thiết kế Hệ thống & Thực nghiệm Hiệu năng** trong báo cáo sau này.

---

## 2. Điểm cần Người dùng Xác nhận (User Review Required)

> [!IMPORTANT]
> Trong quá trình đối chiếu bản thảo kiến trúc với mã nguồn & artifact thực tế của `runs/causal_fusion_v3/`, có **4 quyết định kỹ thuật quan trọng** cần bạn xác nhận trước khi thực thi:

1. **Phạm vi thực thi (Execution Scope):**
   - **Phương án A (Khuyến nghị):** Thực thi **Đợt 1 (Docs + 6 Hình minh họa 3Blue1Brown + cập nhật liên kết điều hướng)** trước để bạn đọc hiểu, rà soát toàn bộ kiến thức nền tảng và chốt hợp đồng API; sau đó mới sang **Đợt 2 (Code `src/childsafe_api/` + Unit/Integration Tests + Script Stress Test)**.
   - **Phương án B:** Triển khai luôn **cả Bộ Docs + 6 Hình + Khung mã nguồn `src/childsafe_api/` + Tests** trong cùng một đợt.

2. **Độ dài hàng đợi lịch sử mặc định `L` lúc suy luận (`8` vs `16`):**
   - Bản thảo Q&A dùng ví dụ `L = 8` cửa sổ (`16s`), trong khi `runs/causal_fusion_v3/model_config.json` được huấn luyện với `max_history = 16` (`32s`). Theo `runs/causal_fusion_v3/ablation_L_report.json`:
     - `L = 8`: `Macro PR-AUC = 0.9889`, `Macro F2 = 0.9551` (tốn một nửa RAM Redis so với `L = 16`).
     - `L = 16`: `Macro PR-AUC = 0.9891`, `Macro F2 = 0.9530` (khớp đúng chiều dài lúc huấn luyện `v3`).
   - **Đề xuất:** Thiết kế `history_len` là tham số cấu hình động trong `Settings` (mặc định **`L = 8`** cho vận hành nhẹ RAM hoặc **`L = 16`** để khớp tuyệt đối `v3`), và trình bày rõ bảng đánh đổi `L ∈ {4, 8, 16, 32}` trong tài liệu.

3. **Cách xác định miền `animation` vs `live_action` lúc chạy thực tế cho `calibration.json`:**
   - `runs/causal_fusion_v3/calibration.json` tách riêng ngưỡng `disturbing` cho `animation` (`tau = 0.08`, `tau_high = 0.10`) và `live_action` (`tau = 0.18`, `tau_high = 0.8077`). Khi Extension gửi một video YouTube bất kỳ lên, Backend chưa biết trước video đó là hoạt hình hay người thật.
   - **Đề xuất:** Tận dụng ngay vector `v_stat` (`768` chiều) của **SigLIP** (vốn đã trích xuất xong ở nhánh Visual) để nhân vô hướng (cosine similarity) với 2 vector text prompt đóng băng tính sẵn lúc khởi động (*"a 2D or 3D animated cartoon frame"* vs *"a real-life live-action camera video"*). Chi phí bổ sung **< 0.1 ms**, không tốn thêm model mới!

4. **Định dạng Payload mặc định từ Extension lên `/api/v1/infer/av`:**
   - **Đề xuất:** Thiết kế API hỗ trợ 2 chế độ minh bạch:
     - *Chế độ chuẩn (Production):* Extension cắt và hạ kích thước `16` khung hình JPEG `224×224` + đoạn audio `16 kHz` mono `2.0s` (`~80–150 KB/request`), giúp đạt `P95 <= 500ms`.
     - *Chế độ fallback (Dev/Test):* Nhận clip nén ngắn (`.mp4`/`.webm`) và đẩy qua **CPU Decoder Worker Pool** riêng biệt trước khi vào hàng đợi GPU.

---

## 3. Bản đồ Kiến thức Nền tảng Cần Đưa Vào Docs (Không Thiếu cho Báo cáo)

Vì tài liệu vừa phục vụ **hiểu bản chất kiến trúc web/backend từ nền tảng** vừa phục vụ **viết báo cáo khoa học/đồ án**, toàn bộ các khái niệm sau sẽ được giải thích tường minh (có ví dụ đời thực + đối chiếu trực tiếp vào ChildSafe AVT + số liệu định lượng):

| Nhóm kiến thức | Các khái niệm cốt lõi bắt buộc phải giải thích rõ | Nằm ở tài liệu nào | Giá trị khi viết Báo cáo |
|---|---|---|---|
| **1. Nền tảng Web & API** | Client–Server, HTTP Request/Response, REST & OpenAPI, JSON vs Binary/Multipart, HTTP Status Codes (`200`, `400`, `422`, `503`, `504`), CORS & API Key/Rate Limit | `01`, `06` | Chương Thiết kế Kiến trúc giao tiếp Client–Server |
| **2. Bất đồng bộ & Concurrency** | Sync (Blocking) vs Async (Non-blocking), Python `asyncio` Event Loop, vì sao CPU/GPU nặng làm treo Event Loop, `asyncio.to_thread` vs Worker Queue, Backpressure (`Semaphore`, Bounded Queue), Lifespan & Probes (`/healthz`, `/readyz`) | `01`, `03`, `06` | Lý giải kỹ thuật chọn FastAPI Async & tách 2 luồng AV / Transcript |
| **3. Trạng thái & Bộ nhớ đệm** | Stateless API vs Stateful Session, **Client Cache vs Server Shared Cache**, Redis (In-Memory Store, `String/JSON`, `ZSET`), **TTL**, **LRU Eviction**, bài toán ước lượng RAM thực tế (`100k` video & `1k` phiên), **Timestamp Quantization**, **Cache Poisoning** & **Model Versioning** | `02` | Chứng minh tính mở rộng (Scalability), chống xung đột đa phiên & tiết kiệm GPU |
| **4. Media Decoding & GPU Serving** | Video/Audio Codec & chi phí CPU Decoding (`H.264/VP9`), **CPU-Bound vs GPU-Bound**, GPU Starvation, **Shared Decoding** (`16 → 4`), **Dynamic Batching** (`max_batch_size`, `max_wait_ms`, Priority Lane cho giây `0s`), FP16 & `torch.inference_mode()` | `03` | Giải quyết cổ chai triển khai mô hình đa phương thức nặng trên GPU thực |
| **5. Chính sách & Chịu lỗi** | **Fail-Open vs Fail-Closed** (tại sao bắt buộc Safe Curtain), Timeout, **Retry + Exponential Backoff + Jitter**, Temperature Scaling, Domain Calibration (SigLIP Zero-Shot Router), **Hysteresis 2 ngưỡng** ($\tau_{\text{med}}, \tau_{\text{high}}$), Word-level Timestamps cho Soft Intervention | `04` | Liên kết trực tiếp đầu ra ML với UX an toàn trẻ em (Zero-exposure) |
| **6. Đo đạc & Stress Test** | **Latency vs Throughput**, vì sao không dùng Average mà dùng **P50/P95/P99** (Tail Latency), GPU Warmup, bất đồng bộ CUDA & `torch.cuda.synchronize()`, **Peak VRAM**, **Saturation Point**, đánh đổi Cấu hình A vs B, Horizontal Scaling | `05` | Chương Thực nghiệm Hiệu năng (Performance Evaluation) có đồ thị & số liệu thuyết phục |
| **7. Rủi ro Sản xuất, Bảo mật & Mở rộng** | **Cache-Hit History Hole** (rỗng ngữ cảnh sau chuỗi Cache Hit), **Cache Stampede / Single-Flight**, **GPU Contention & Dual Allocator OOM** (PyTorch vs CTranslate2), **Window Boundary Split** & **YouTube Ad Isolation**, **Trust Boundary / Adversarial Cache Poisoning**, **Decompression Bomb / GPU DoS**, **API–Worker Process Decoupling** (bẫy `uvicorn --workers N`), **Atomic Redis Lua / Pipeline** & **Graceful Degradation** | `02`, `03`, `04`, `06` | Chương Phân tích Rủi ro, Bảo mật & Đánh giá Khả năng Mở rộng (nâng chiều sâu kỹ thuật báo cáo) |

---

## 3.5 Kết quả Review Chuyên sâu: 7 Điểm yếu Bổ sung (#4 – #10) cần Đưa vào Thiết kế & Docs

Ngoài 3 điểm yếu ban đầu (#1 xung đột/sai thứ tự Redis, #2 nút thắt CPU decoding, #3 trượt khóa & đầu độc cache do FP), rà soát sâu hơn trên toàn tuyến Extension $\rightarrow$ FastAPI $\rightarrow$ Redis $\rightarrow$ GPU/Whisper $\rightarrow$ Policy phát hiện thêm **7 điểm yếu thiết kế** sẽ được tích hợp thẳng vào đặc tả kiến trúc và bộ docs:

| Mã | Mức độ | Điểm yếu phát hiện | Hướng xử lý tích hợp vào Kiến trúc |
|---|---|---|---|
| **#4** | Blocker | **Cache-Hit History Hole & Cold-Start Cache Pollution:** User mới trúng Cache liên tục (`w=0..29`) nên `ZSET` rỗng; sang `w=30` Cache Miss thì `causal_fusion_v3` chạy mù ngữ cảnh. Ngược lại, user tua thẳng tới `w=60` (cold-start) dễ ghi điểm kém chính xác vào Shared Cache | Chỉ ghi Shared Verdict Cache khi `context_len >= L_min`; thêm **Hot Feature Cache** (`FP16`, `4.6 KB/cửa sổ`, TTL ngắn 5–10 phút) để nạp lại `[w-L+1..w-1]` trong `< 2ms` khi chuyển từ Hit sang Miss |
| **#5** | Major | **Cache Stampede (Thundering Herd):** Nhiều trẻ cùng mở 1 video mới ở `t=0s` $\rightarrow$ tất cả cùng Cache Miss và đẩy hàng chục bản sao giống hệt nhau vào GPU | Áp dụng **Single-Flight / Request Coalescing** theo `(video_id, window_idx)` trên tầng Orchestrator để các request trùng chờ chung 1 `asyncio.Future` |
| **#6** | Blocker | **GPU Contention & Dual Allocator OOM:** Tách AV và Transcript ở HTTP nhưng vẫn chạy chung 1 GPU $\rightarrow$ beam search của `Faster-Whisper` (CTranslate2) chèn hàng đợi CUDA kernel làm vọt `P95` của AV, còn PyTorch + CTranslate2 giữ 2 pool VRAM tách biệt gây OOM bất ngờ | Tách tiến trình/thiết bị: chạy `Faster-Whisper` (`int8`) + `ONNX INT8 RoBERTa` trên CPU pool hoặc GPU riêng; nếu bắt buộc chung 1 GPU thì giới hạn `per_process_memory_fraction`, `beam_size=1` và cấp quyền ưu tiên tuyệt đối cho AV |
| **#7** | Major | **3 Bẫy thực tế YouTube & Vách đá Domain Calibration:** (a) Cắt biên Audio làm đứt từ/câu ở Transcript; (b) Quảng cáo YouTube chạy chung `<video>` dễ đầu độc cache của video chính + tốc độ phát `1.5x/2.0x` rút ngắn một nửa ngân sách độ trễ; (c) Ngưỡng `tau_high` của `disturbing` lệch **8×** (`0.10` animation vs `0.8077` live_action) dễ chặn oan nếu phân miền nhảy cóc từng cửa sổ | (a) Cửa sổ Transcript **chồng lấn** (`8s`, overlap `1.5–2.0s`) + khử trùng word timestamp; (b) Extension bỏ qua trạng thái quảng cáo & gửi `playback_rate` để tự co giãn Look-ahead; (c) Phân miền theo **EMA/đa số cấp phiên** thay vì lật từng cửa sổ |
| **#8** | Major | **Trust Boundary, Adversarial Cache Poisoning & DoS:** Server tin mù `(video_id, frames)` do Client gửi nên kẻ xấu có thể giả `video_id` sạch để đầu độc Global `HARD_BLOCK`; ngoài ra còn rủi ro GPU DoS, JPEG Decompression Bomb và quyền riêng tư lịch sử xem của trẻ | Không ghi thẳng Global `HARD_BLOCK` từ 1 client (dùng Quorum đa phiên / Async Verification Worker); bắt buộc `X-API-Key` + Rate Limit + `MAX_BODY_BYTES` + `PIL.MAX_IMAGE_PIXELS` + `ffmpeg -protocol_whitelist`; **Zero-Retention** media (RAM-only) + ephemeral UUID `session_id` |
| **#9** | Major | **Bẫy `uvicorn --workers N` & Redis SPOF:** Chạy nhiều worker FastAPI cùng nhúng model sẽ nhân $N$ lần VRAM (OOM) và xé nhỏ lô Dynamic Batching; Redis sập/treo kéo toàn API chết theo | Tách **FastAPI Gateway** (nhẹ, stateless) khỏi **GPU Inference Worker** (1 process/GPU qua IPC/ZeroMQ/Redis Streams); đặt Redis timeout ngắn (`50–100ms`) + Graceful Degradation sang In-Memory cục bộ; chặn `/readyz` cho tới khi nạp xong model + chạy xong CUDA Warmup |
| **#10** | Medium | **Hysteresis State Drift:** Xóa FIFO `ZSET` khi người dùng tua (`Seek`) nhưng quên xóa hoặc cập nhật nguyên tử bộ đếm Hysteresis khiến 2 cảnh cách xa nhau bị cộng dồn thành `2 cửa sổ liên tiếp -> HARD_BLOCK` | Lưu `last_window_idx` + `consecutive_hits` cùng vòng đời phiên và cập nhật/xóa **nguyên tử** (Redis Pipeline / Lua Script) chung với `ZSET` |

---

## 4. Kiến trúc Backend API Đích (Tổng quan Luồng Dữ liệu)

```mermaid
flowchart LR
    subgraph Client["Web Extension (Browser)"]
        EX1["Look-ahead Buffer<br/>(5-10s trước Playhead)"]
        EX2["Downscale 224x224<br/>+ Audio 16kHz"]
        EX3["Action Queue &<br/>Safe Curtain (Fail-Closed)"]
    end

    subgraph L1["Tầng 1: FastAPI Gateway (Async)"]
        R_AV["POST /v1/infer/av<br/>(Ưu tiên cao, W=2s)"]
        R_TR["POST /v1/infer/transcript<br/>(Chạy nền, 6-10s)"]
        R_ST["GET /v1/video/status<br/>POST /v1/session/reset"]
    end

    subgraph L2["Tầng 2: Redis Shared State & Cache"]
        RC1["Shared Cache<br/>cache:av:v3:{vid}:w:{idx}<br/>video_verdict:{vid} (TTL + Quorum)"]
        RC2["Session FIFO ZSET<br/>session:{sid}:video:{vid}:hist<br/>(L vector + Seek Flush + TTL 5m)"]
        RC3["Hysteresis State<br/>session:{sid}:video:{vid}:hyst"]
    end

    subgraph L3["Tầng 3: Worker Pools (Off-Loop)"]
        CPU["CPU Decoder Pool<br/>(Fallback nén / Shared Decode 16->4)"]
        BATCH["Dynamic Batcher<br/>(B_max, wait_ms + SafeStart Priority)"]
        GPU_AV["GPU AV Worker (FP16)<br/>VideoMAE + SigLIP + AST<br/>+ causal_fusion_v3"]
        TR_W["Transcript Worker<br/>VAD -> Faster-Whisper<br/>-> RoBERTa + Lexicon"]
    end

    subgraph L4["Tầng 4: Tiered Action Policy"]
        CAL["Temp Scaling + SigLIP Domain Router<br/>+ Hysteresis (tau_med, tau_high)"]
        DEC["ALLOW / SOFT_INTERVENTION<br/>/ HARD_BLOCK"]
    end

    EX1 --> EX2
    EX2 -->|"Async #1 (Ưu tiên)"| R_AV
    EX2 -->|"Async #2 (Song song)"| R_TR
    EX1 -->|"t=0 / Seek"| R_ST

    R_AV <-->|"1. Tra Cache lượng tử hóa"| RC1
    R_AV -->|"2. Cache Miss"| CPU --> BATCH --> GPU_AV
    GPU_AV <-->|"3. Đọc/Ghi L vector theo window_idx"| RC2
    GPU_AV --> CAL
    CAL <--> RC3
    CAL --> DEC
    DEC -->|"4. Ghi Cache + Trả JSON"| RC1
    DEC --> EX3

    R_TR --> TR_W -->|"Word Timestamps [s,e]"| DEC
```

---

## 5. Danh mục Thay đổi Đề xuất (Proposed Changes)

### Khối 1: Bộ Tài liệu Kiến trúc & Kiến thức Nền tảng (`docs/concepts/backend/`)

Toàn bộ tài liệu tuân thủ frontmatter YAML chuẩn của repo (`doc_id`, `title`, `subtitle`, `version`, `status`, `date`, `language: vi`, `scope`, `related`), có bảng **Thông tin tài liệu** (Loại tài liệu Diátaxis, Đối tượng đọc, Mục tiêu), nguyên tắc **kết luận trước – chi tiết sau**, và liên kết chéo với `docs/00-idea.md`, `docs/concepts/architecture/`, `docs/training-log.md`.

#### [NEW] `docs/concepts/backend/00-backend-architecture-overview.md`
- Bản đồ tổng thể Backend API 4 tầng (nhúng `fig01_backend_4layer_architecture.png`).
- Bảng tóm tắt 2 ràng buộc cốt lõi, 4 tầng kiến trúc và bảng tổng hợp 3 điểm yếu đã phát hiện cùng giải pháp vá.
- **Bản đồ kiến thức nền tảng phục vụ viết báo cáo** (bảng tra cứu khái niệm $\leftrightarrow$ tài liệu $\leftrightarrow$ chương báo cáo).
- Mục lục điều hướng 7 tài liệu chi tiết (`01` đến `07`) và bảng ánh xạ sang mã nguồn `src/childsafe_api/`.

#### [NEW] `docs/concepts/backend/01-web-api-foundations-and-async-dual-stream.md`
- **Phần A — Kiến thức nền tảng Web API:** Client–Server, HTTP Request/Response, REST, Status Codes, Sync vs Async, Event Loop trong Python (`asyncio`), lý do không chạy AI trực tiếp trên Event Loop, FastAPI + Pydantic v2 + `lifespan` + `/healthz`/`/readyz`.
- **Phần B — Thiết kế 2 luồng bất đồng bộ cho ChildSafe:** Phân tích sự cố tắc nghẽn giây `0s` nếu gộp đồng bộ; thiết kế tách `/api/v1/infer/av` (cửa sổ `2.0s`, ưu tiên cao) và `/api/v1/infer/transcript` (đoạn `6–10s`, trả Word-level Timestamps); nhúng `fig02_sync_vs_async_dual_stream.png`.

#### [NEW] `docs/concepts/backend/02-state-management-redis-and-caching.md`
- **Phần A — Kiến thức nền tảng State & Cache:** Stateless vs Stateful; Client Cache vs Server Shared Cache (ví dụ "cuốn sổ chung"); Redis là gì, cấu trúc `String/JSON` và `ZSET`; cơ chế quản lý RAM (**TTL** & **LRU Eviction**); tính toán định lượng dung lượng RAM cho `100.000` video (`~5–10 MB`) và `1.000` phiên đồng thời (`L=8`: `~37 MB`, `L=16`: `~74 MB`).
- **Phần B — Vá Điểm yếu #1 (Xung đột & Sai thứ tự):** Khóa `session:{sid}:video:{vid}:hist` dạng `ZSET` sắp theo `window_idx`, xử lý cửa sổ đến lệch thứ tự (`t+1` đến trước `t`), phát hiện `Seek/Gap` để **Flush Queue** và Zero-padding; bảng đối chiếu Ablation $L \in \{4, 8, 16, 32\}$ từ `causal_fusion_v3`.
- **Phần C — Vá Điểm yếu #3 (Trượt khóa & Cache Poisoning):** Lượng tử hóa `window_idx = floor(t / W)`, gắn phiên bản mô hình vào khóa (`cache:av:v3:...`), chính sách xác nhận 2 tầng + TTL hữu hạn chống đầu độc cờ `HARD_BLOCK` toàn video; nhúng `fig03_redis_state_and_cache_hardening.png`.

#### [NEW] `docs/concepts/backend/03-decoding-and-gpu-dynamic-batching.md`
- **Phần A — Kiến thức nền tảng Decoding & GPU Serving:** Codec video/audio, CPU-Bound vs GPU-Bound, GPU Starvation, vì sao GPU chạy lô $B=8$ gần nhanh bằng $B=1$, khái niệm Dynamic Batching (`max_batch_size`, `max_wait_ms`) và Backpressure (`Semaphore`, Bounded Queue).
- **Phần B — Vá Điểm yếu #2 (Nút thắt CPU & Băng thông):** So sánh băng thông 1080p/4K vs Client-side Downscale `224×224` + `16 kHz` (`~80–150 KB/2s`); kiến trúc **CPU Decoder Worker Pool** tách rời cho chế độ fallback clip nén; **Shared Decoding** (`16` khung hình VideoMAE $\rightarrow$ lấy chỉ số `(2, 6, 10, 14)` cho SigLIP).
- **Phần C — Dynamic Batching Micro-Scheduler & Dual Pipeline:** Quy trình gom lô 4 bước, làn ưu tiên **Safe Start Priority** cho giây `0s`, ghép vector đầu ra về đúng phiên trong Redis và chạy `causal_fusion_v3` `FP16`; nhúng `fig04_cpu_decode_and_dynamic_batching.png`.

#### [NEW] `docs/concepts/backend/04-policy-fail-closed-and-resilience.md`
- **Phần A — Kiến thức nền tảng Resilience & Calibration:** Fail-Open vs Fail-Closed; Timeout, Retry với Exponential Backoff + Jitter (tránh Retry Storm); Temperature Scaling & Hysteresis 2 ngưỡng.
- **Phần B — Chính sách Tiered Action Policy thực tế từ `causal_fusion_v3`:** Bảng tham số `calibration.json` (`T`, `tau_by_domain`, `tau_med_by_domain`, `tau_high_by_domain`), cơ chế **SigLIP Zero-Shot Domain Router** (`animation` vs `live_action` `< 0.1ms`), ghép kết quả Transcript (`Faster-Whisper` + `RoBERTa` + Lexicon $\rightarrow$ `beep_spans`).
- **Phần C — Máy trạng thái Fail-Closed & Safe Curtain:** Ngưỡng đệm `< 3s` vs kích hoạt Safe Curtain `>= 3s`, tự động gỡ màn che khi API hồi phục; nhúng `fig05_tiered_policy_and_fail_closed.png`.

#### [NEW] `docs/concepts/backend/05-stress-testing-and-capacity-planning.md`
- **Phần A — Kiến thức nền tảng Đo hiệu năng hệ thống:** Latency vs Throughput, Tail Latency (**P50, P95, P99** vs Average), GPU Warmup, `torch.cuda.synchronize()`, `torch.cuda.max_memory_allocated()`, Saturation Point, Vertical vs Horizontal Scaling.
- **Phần B — Quy trình Stress Test chọn `(max_batch_size, max_wait_ms)`:** Quét lưới $B \in \{1, 2, 4, 8, 16, 32\}$ và `max_wait_ms` $\in \{20, 35, 50\}\text{ms}$ trên dữ liệu thật (không dùng `torch.randn`), đối chiếu Cấu hình A (`200 win/s`, `P95 = 800ms`) vs Cấu hình B (`120 win/s`, `P95 = 280ms`) theo ràng buộc cứng `P95 <= 500ms`; nhúng `fig06_stress_test_latency_throughput.png`.

#### [NEW] `docs/concepts/backend/06-api-contract-and-code-blueprint.md`
- Đặc tả chi tiết toàn bộ REST Endpoints (URL, Method, Headers, Request/Response Pydantic v2 JSON schema, Status Codes, Error Contract).
- Bảng chuẩn **Redis Key Schema** đầy đủ (`Key`, `Type`, `Payload`, `TTL`, `Eviction`).
- Quy định bảo mật cơ bản (`python-secure-coding`): giới hạn kích thước payload (`MAX_BODY_BYTES`), validate media an toàn (không shell injection với `ffmpeg`, danh sách tham số tĩnh), xác thực `X-API-Key` / CORS whitelist, `weights_only=True` / `safetensors`, không log dữ liệu nhạy cảm.
- Cây thư mục và trách nhiệm từng module trong `src/childsafe_api/` (tuân thủ `python-oop-modules` + `python-frameworks`).

#### [NEW] `docs/concepts/backend/07-architecture-weaknesses-and-hardening-report.md`
- Báo cáo tổng hợp ngắn gọn, dễ tra cứu toàn bộ **10 điểm yếu kiến trúc Backend API (#1–#10)** (gồm 3 điểm yếu vòng đầu và 7 điểm yếu vòng rà soát sâu), kèm phân loại mức độ (`Blocker` / `Major` / `Medium`), kịch bản xảy ra lỗi, hướng vá kỹ thuật và danh mục ràng buộc cần đồng bộ sang **Web Extension** và **Hạ tầng triển khai**.
- Phục vụ trực tiếp cho việc ôn lại nhanh kiến trúc và làm nguồn dẫn chứng cho mục "Phân tích rủi ro & gia cố hệ thống" trong báo cáo đồ án.

#### [MODIFY] `docs/concepts/architecture/00-architecture-overview.md` & `docs/00-idea.md`
- Chỉ bổ sung 1 mục/dòng liên kết chéo trỏ sang `docs/concepts/backend/00-backend-architecture-overview.md` để 3 bộ tài liệu (`architecture/`, `training/`, `backend/`) liên thông thành một hệ thống nhất quán.

---

### Khối 2: Script Sinh 6 Hình minh họa Chuẩn 3Blue1Brown

#### [NEW] `scripts/visualize_backend_architecture.py`
Tuân thủ tuyệt đối skill `3b1b-diagram-style` (nền đen `#000000`, panel `#0E1117`, bảng màu Manim `BLUE_C #58C4DD`, `YELLOW_C #F4D03F`, `TEAL_C #5CD0B3`, `RED_C #FC6255`, `mathtext.fontset="cm"`, font tiếng Việt `Segoe UI`, `ConnectionPatch`, callout đáy hình, xuất 300 DPI vào `docs/concepts/backend/assets/`):

| File ảnh đầu ra (`docs/concepts/backend/assets/`) | Nội dung trực quan hóa |
|---|---|
| `fig01_backend_4layer_architecture.png` | Sơ đồ tổng thể 4 tầng Backend API + Extension + luồng 2 nhánh song song + vị trí 3 cơ chế vá điểm yếu |
| `fig02_sync_vs_async_dual_stream.png` | So sánh 2 thanh Gantt Timeline ở giây `0s` & lúc phát: Gộp đồng bộ (nghẽn vì Whisper) vs Tách 2 luồng bất đồng bộ (AV mở khóa sớm `< 500ms`) |
| `fig03_redis_state_and_cache_hardening.png` | Sơ đồ 2 kho Redis: (Trái) Session FIFO `ZSET` tách theo `(session_id, video_id)` + sắp xếp `window_idx` + Seek Flush; (Phải) Shared Cache lượng tử hóa `floor(t/W)` + cơ chế Quorum/TTL chống Cache Poisoning |
| `fig04_cpu_decode_and_dynamic_batching.png` | Sơ đồ ống dẫn (Pipeline): 10 video khác nhau $\rightarrow$ Payload `224×224` / CPU Pool $\rightarrow$ Batch Window `35ms` (có làn ưu tiên `t=0`) $\rightarrow$ Xếp tensor `(B, 16, 3, 224, 224)` + Shared Decode `(B, 4, ...)` $\rightarrow$ GPU 1 lượt $\rightarrow$ Tách vector trả về từng phiên |
| `fig05_tiered_policy_and_fail_closed.png` | (Trái) Biểu đồ xác suất theo thời gian minh họa Temperature Scaling + Hysteresis ($\tau_{\text{med}}, \tau_{\text{high}}$) + Soft Intervention Beep spans; (Phải) Máy trạng thái Fail-Closed & ngưỡng `3s` kích hoạt Safe Curtain |
| `fig06_stress_test_latency_throughput.png` | 2 đồ thị ghép chuẩn học thuật: (Trái) P50 / P95 / P99 Latency & Throughput theo $B \in \{1..32\}$ với đường trần đỏ `500ms`, vùng chọn Cấu hình B và điểm bão hòa; (Phải) Peak VRAM và biên an toàn OOM |

---

### Khối 3: Kiến trúc Mã nguồn Backend API (`src/childsafe_api/` — Triển khai ở Đợt 2 hoặc cùng đợt theo xác nhận của bạn)

Thiết kế sẵn cấu trúc module sạch theo `python-oop-modules` + `python-frameworks` + `python-secure-coding`:

```text
src/childsafe_api/
├── __init__.py
├── main.py                       # App factory create_app(), lifespan, exception handlers, CORS, size limit
├── core/
│   ├── config.py                 # Settings(BaseSettings) với env_prefix="CHILDSAFE_"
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
│   ├── dynamic_batcher.py        # Async DynamicBatcher(max_batch_size, max_wait_ms, safe_start priority)
│   ├── av_orchestrator.py        # Cache lookup -> Decode -> Batch GPU -> Redis ZSET -> Policy -> Cache write
│   └── transcript_orchestrator.py# Semaphore + timeout + asyncio.to_thread -> Faster-Whisper + RoBERTa + Lexicon
├── adapters/
│   ├── memory_store.py           # In-memory StateStore (ZSET + Cache + TTL + Hysteresis) cho local/unit test
│   ├── redis_store.py            # Async Redis StateStore chuẩn production (redis.asyncio)
│   ├── media_decoder.py          # Giải mã 16 JPEG 224x224 + PCM 16kHz và fallback CPU pool
│   ├── av_engine.py              # Nạp causal_fusion_v3 (.safetensors) + calibration.json + 3 backbones + SigLIP Domain Router
│   └── transcript_engine.py      # Faster-Whisper + Silero VAD + RoBERTa + Lexicon
└── api/
    └── v1/
        ├── deps.py               # Annotated[..., Depends(...)]
        └── routers/
            ├── av.py             # POST /api/v1/infer/av
            ├── transcript.py     # POST /api/v1/infer/transcript
            ├── session.py        # POST /api/v1/session/reset, GET /api/v1/video/{video_id}/status
            └── health.py         # GET /healthz, GET /readyz
scripts/
└── benchmark_backend_batching.py # Stress test quét (B, max_wait_ms), xuất CSV/JSON + P50/P95/P99/VRAM
tests/api/
├── conftest.py                   # Fixtures httpx.AsyncClient + ASGITransport + dependency_overrides cleanup
├── test_policy_and_quantization.py
├── test_redis_state_and_cache.py # Test cô lập session, out-of-order ZSET, Seek Flush, chống Cache Poisoning
├── test_dynamic_batcher.py       # Test gom lô, max_wait_ms, làn ưu tiên safe_start
└── test_endpoints.py             # Test 200, 422, 503, 504, /healthz, /readyz
```

---

## 6. Kế hoạch Kiểm chứng (Verification Plan)

### Kiểm chứng cho Khối 1 & Khối 2 (Tài liệu & Hình minh họa)
1. **Chạy script sinh hình:**
   ```powershell
   python scripts/visualize_backend_architecture.py
   ```
   Xác nhận sinh đủ 6 file PNG 300 DPI trong `docs/concepts/backend/assets/` không có warning/lỗi Matplotlib.
2. **Kiểm tra trực quan (Visual QA) bắt buộc theo skill `3b1b-diagram-style`:**
   - Mở xem trực tiếp từng ảnh (`fig01` đến `fig06`) để soát lỗi: chồng chữ, dính nét LaTeX, cắt lề, thiếu dấu tiếng Việt, tương phản màu, độ rõ của đường nối `ConnectionPatch`. Chỉnh sửa script và vẽ lại cho đến khi mọi ảnh đạt chuẩn học thuật để đưa trực tiếp vào báo cáo.
3. **Kiểm tra chất lượng tài liệu, liên kết & văn phong (`humanizer` + `humanizer-vi`):**
   - Xác minh mọi đường dẫn ảnh và liên kết chéo giữa các file `.md` đều tồn tại hợp lệ.
   - Kiểm tra độ nhất quán tuyệt đối của số liệu với `runs/causal_fusion_v3/model_config.json`, `calibration.json`, `ablation_L_report.json` và `docs/training-log.md`.
   - Đối chiếu lại Bảng kiến thức nền tảng (Mục 3) và 10 điểm yếu kiến trúc (#1–#10) để chắc chắn không bỏ sót khái niệm cơ bản hay phương án phòng vệ nào.
   - **Bước soát văn phong học thuật (`humanizer` + `humanizer-vi`):** Trước khi chốt bản cuối của từng tài liệu trong `docs/concepts/backend/`, hỏi người dùng chọn mode (`1. Soát + gợi ý`, `2. Sửa nhẹ`, hoặc `3. Viết lại mạnh`), chạy đủ 2 lượt (*Lượt 1: AI tells tiếng Việt/Anh* và *Lượt 2: Fact fidelity*), giữ nguyên 100% số liệu, công thức, tên phương pháp/thuật ngữ gốc, bảng, link và code fence, kèm mục **Cần kiểm lại**.

### Kiểm chứng cho Khối 3 (Khi triển khai Code Backend)
1. **Kiểm tra tĩnh & Lint:**
   ```powershell
   ruff check src tests scripts/visualize_backend_architecture.py
   ```
2. **Chạy bộ test tự động (Unit + API Integration):**
   ```powershell
   pytest -q tests/
   ```
   Xác minh toàn bộ test cũ (`tests/test_causal_fusion_model.py`, `tests/test_manifest_and_tunnel.py`) và test mới (`tests/api/`) đều pass 100%, bao phủ đủ các kịch bản: `200`, `422`, `503`, `504`, cô lập `session_id`, sửa lỗi gói đến lệch thứ tự, `Seek Flush`, lượng tử hóa `window_idx`, chống Cache Poisoning và Dynamic Batching.
3. **Chạy thử Stress Test cục bộ (trên Fake/Real Engine):**
   ```powershell
   python scripts/benchmark_backend_batching.py --mode dry-run
   ```
   Xác nhận script xuất đúng 4 chỉ số (`P50/P95/P99 Latency`, `Throughput`, `Peak VRAM`, `Saturation Point`).
