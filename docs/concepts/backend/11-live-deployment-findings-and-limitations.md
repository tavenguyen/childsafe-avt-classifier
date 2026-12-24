---
doc_id: CONCEPT-BACK-011
title: "Thực tế Triển khai Live, Số liệu Kiểm chứng và Hạn chế Hệ thống"
subtitle: "Tổng hợp số liệu đo thật trên Modal Starter (GPU T4 + 4 vCPU), thực nghiệm chặn IP datacenter của YouTube, các lỗi production đã vá và hướng mở rộng"
version: "1.0.0"
status: verified
date: "2026-12-24"
language: vi
scope: "Tư liệu thực nghiệm (Reference) phục vụ chương Đánh giá Hệ thống và Hạn chế trong báo cáo đồ án"
related: "docs/concepts/backend/08-deployment-modal-and-selfhost.md, docs/concepts/backend/09-transcript-pipeline-and-calibration.md, docs/concepts/backend/10-security-anti-abuse-and-hardening.md, docs/implementation-roadmap.md"
---

# Thực tế Triển khai Live, Số liệu Kiểm chứng và Hạn chế Hệ thống

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Reference (Empirical Deployment Findings) |
| Đối tượng đọc | Hội đồng bảo vệ đồ án, nhóm phát triển và người tái lập hệ thống |
| Mục tiêu | Ghi nhận trung thực toàn bộ số liệu đo thật khi triển khai Backend GPU T4 + Chrome Extension MV3 lên Modal Starter, thực nghiệm chặn bot YouTube trên IP cloud, các lỗi đã vá và giới hạn hiện tại |
| Tài liệu liên quan | [08-deployment-modal-and-selfhost.md](./08-deployment-modal-and-selfhost.md) · [09-transcript-pipeline-and-calibration.md](./09-transcript-pipeline-and-calibration.md) · [10-security-anti-abuse-and-hardening.md](./10-security-anti-abuse-and-hardening.md) · [implementation-roadmap.md](../../implementation-roadmap.md) |

---

## 1. Tóm tắt kết quả triển khai Live trên Modal Starter

Hệ thống đã triển khai và kiểm chứng end-to-end tại endpoint cố định:
`https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run`

Cấu hình container thực tế (`deploy/modal_app.py`): `gpu="T4"`, `cpu=4.0`, `memory=12288`, `max_containers=1`, `scaledown_window=180`, `@modal.concurrent(max_inputs=64)`, `STORE_BACKEND=memory`, Volume `childsafe-demo-cache` gắn tại `/demo-cache`.

### 1.1 Bảng số liệu đo thực tế

| Hạng mục đo | Điều kiện kiểm thử | Kết quả thực đo | Mục tiêu thiết kế | Đánh giá |
|---|---|---|---|---|
| `GET /healthz` (Cold-Start) | Container từ trạng thái ngủ | `HTTP 200`, **`24.08 s`** | `<= 25 s` (`SERVER_WAKING_UP = 35 s`) | Đạt |
| `GET /readyz` (mở sớm theo AV) | Ngay sau CUDA Warmup `5` lượt | `av_ready: true, transcript_ready: false` (`0.89 s`) | Mở sớm không chờ Transcript (`ADR-002`) | Đạt |
| `GET /readyz` (đầy đủ 2 nhánh) | Poll sau **`~5 s`** nạp nền CPU | `av_ready: true, transcript_ready: true` | Nạp nền không chặn AV | Đạt |
| `POST /api/v1/infer/av` | `-CZ0r6ZnyNc` (`0–2 s`, `demo_cache`, T4) | `HTTP 200`, `ALLOW`, **`607.9 ms`** (cửa sổ đầu) | `P95 <= 500 ms` steady-state | Cần đo thêm steady-state |
| `POST /api/v1/infer/av` (steady-state) | `1HsnvozTrhI` (`t=2..18 s`, `demo_cache`, T4) | `HTTP 200`, **`449.1–479.5 ms`** (`HARD_BLOCK` từ `t=12 s`, `disturbing = 0.9723 → 0.9978`) | `P95 <= 500 ms` steady-state | Đạt |
| `POST /api/v1/infer/av` (cache hit) | `1HsnvozTrhI` (`F5` trên Chrome thật) | `cache_hit: true`, **`0.111 ms`**, khóa Closed Shadow DOM | `< 5 ms`, `0` tốn GPU | Đạt |
| `POST /api/v1/infer/transcript` | `-CZ0r6ZnyNc` (`0–8 s`, `demo_cache`, 4 vCPU) | `HTTP 200`, `en`, `ALLOW`, `toxic_prob = 0.00057`, **`2341.6 ms`** | `<= 2.5 s` / chunk `8 s` | Đạt |
| `RoBERTa ONNX INT8` parity (`T5`) | `200` câu tiếng Anh (`FP32` vs `INT8`) | `mean_abs_diff = 0.004689` | `< 0.02` | Đạt (tốt gấp 4 lần ngưỡng) |
| Kiểm chứng SHA-256 ONNX | `CHILDSAFE_ROBERTA_ONNX_SHA256` | `526266cb...fb7fee48821b` | Fail-closed `^[0-9a-f]{64}$` | Đạt |
| Chrome Extension MV3 | `Load unpacked` ID cố định `doobekkkkfpppkegogiihocbcpihbdbe` | `0` lỗi manifest, `SEC-5` pass | `0` errors, không `innerHTML` | Đạt |
| SAST & Kiểm toán phụ thuộc | `ruff`, `ruff --select S`, `bandit`, `pip-audit --strict` | `0` lỗi SAST; **`No known vulnerabilities found`** (`pytest 9.2.0`, `pytest-asyncio 1.5.0`) | `0` lỗi | Đạt |

*(Lưu ý trung thực: độ trễ `infer/av` trên là cửa sổ đơn `context_len=1` đo cả `ffmpeg` decode từ Volume `/demo-cache`. Phép đo `P50/P95/P99` ở steady-state với nhiều người dùng đồng thời cần chạy thêm `scripts/benchmark_backend_batching.py` trên GPU T4 thật.)*

### 1.2 Kiểm chứng Parity mô hình (`Spike 2`, `ADR-004`)

Đo trực tiếp trên `runs/causal_fusion_v3/model_fp16.safetensors` (`history_len = 8`, `t = 60 s..118 s`):

| Cấu hình suy luận online | `max_abs_logit_diff` | Nhận xét |
|---|---|---|
| Positional Encoding tương đối `0..7` | **`4.491855`** (`mean = 2.439743`, lệch xác suất `0.833944`) | Gây sai số lớn nếu không sửa |
| Thêm `start_pos` offset vào PE | **`0.499859`** | Giảm gần 9 lần; phần dư do left-pad `CausalConv1d` (`kernel_size=3`) |
| `start_pos` + `conv_warmup_len = 4` | **`< 1e-4`** | Khớp sát chuỗi đầy đủ offline |
| Right-pad `seq_mask = False` khi `k < 8` | **`1e-6`** | Khớp gần tuyệt đối |

---

## 2. Thực nghiệm chặn IP Datacenter của YouTube (`D1`)

Đây là phát hiện kỹ thuật quan trọng nhất về mặt triển khai thực tế của kiến trúc `Server-Fetch` (`ADR-001`): **bài toán không nằm ở tốc độ GPU hay thiếu thư viện, mà nằm ở uy tín địa chỉ IP datacenter đối với YouTube.**

### 2.1 Ma trận kiểm nghiệm trực tiếp trên Modal (`yt-dlp 2026.12.12`)

Video kiểm thử công khai: `aqz-KE-bpKQ` (*Big Buck Bunny*, Creative Commons), `YE7VzlLtp-4`, `jNQXAC9IVRw`.

| Thử nghiệm | Runtime / Thành phần | Cookies tài khoản phụ | Kết quả | Nguyên nhân gốc ghi nhận |
|---|---|---|---|---|
| **Spike 1a** | `yt-dlp` trần (`android_vr`, `tv`) | Không | **`0/6`** | `Sign in to confirm you're not a bot` |
| **Spike 1b** | `yt-dlp` + `nodejs 20.19.2` + `ejs:github` (`default`, `android_vr`, `tv`) | Không | **`0/9`** | `Sign in to confirm you're not a bot` (`node + ejs` chỉ giải JS, không qua được hàng rào IP) |
| **Diag v1** | `yt-dlp` + `nodejs 20.19.2` + `yt-dlp-ejs 0.9.0` (5 client) | Không | **`0/5`** | `Sign in to confirm you're not a bot` |
| **Diag v1** | `yt-dlp` + `nodejs 20.19.2` + `yt-dlp-ejs 0.9.0` (5 client) | **Có** | **`0/5`** | Qua được bước đăng nhập nhưng trả `Requested format is not available` |
| **Diag v2** | `process=False`, `ignore_no_formats_error=True` | **Có** | Lỗi giải mã format | Xem 3 dòng log gốc bên dưới |

Ba dòng log gốc từ YouTube trong **Diag v2**:

```text
WARNING: Unable to download webpage: HTTP Error 429: Too Many Requests
WARNING: Unable to fetch GVS PO Token for tv_downgraded client: Missing required Data Sync ID for account.
WARNING: n challenge solving failed: Some (or all) formats may be missing.
```

### 2.2 Kết luận kỹ thuật & Đánh đổi

- Việc **không** chọn `Client-Capture` / `Intercept MSE` giúp giữ Extension cực nhẹ, không lệch pha A/V và không vỡ theo DOM YouTube (`ADR-001`).
- Đổi lại, ở môi trường **cloud datacenter miễn phí (`$0`)**, `yt-dlp` không thể tải ổn định các video YouTube *mới bất kỳ* nếu thiếu IP uy tín và PO Token.
- **Ảnh hưởng tới sản phẩm hiện tại:**
  - **4 video đã nạp trong `/demo-cache`** (`-CZ0r6ZnyNc`, `1HsnvozTrhI`, `198ZAbIoi-k`, `2UXz_cw9HAw`) chạy thật `100%` trên GPU T4 + CPU của Modal (`0` lần gọi YouTube).
  - **Video YouTube mới bất kỳ** trên Modal `$0` hiện bị chặn an toàn (fail-closed) thay vì bỏ lọt nội dung chưa kiểm duyệt.

*(Lưu ý: ngay cả khi chuyển sang thuê cloud GPU trả tiền khác như AWS/GCP/RunPod, địa chỉ IP vẫn thuộc dải datacenter nên vẫn chịu cùng ràng buộc này.)*

---

## 3. Các lỗi thực tế phát hiện và đã vá trong quá trình triển khai

| Giai đoạn | Lỗi thực tế | Cách phát hiện | Bản vá & Commit |
|---|---|---|---|
| Phase 1 | `TranscriptOrchestrator` chưa truyền `video_id` xuống `infer_chunk()` | `pytest` Mock toxic test | Bổ sung `video_id` vào Protocol & Orchestrator (`13f4c51`) |
| Phase 1 | Body chunked `> 16 KB` trả `400` thay vì `413 PAYLOAD_TOO_LARGE` | `pytest` `SEC-4` | Chặn bằng cờ `body_too_large` ở `_tracking_send()` (`13f4c51`) |
| Phase 1 | Thiếu Security Headers trên lỗi `500 INTERNAL_ERROR` | `pytest` `SEC-4` | Đính kèm `_SECURITY_HEADERS` trực tiếp trong `_handle_unexpected_error()` (`13f4c51`) |
| Phase 2 | VideoMAE SHA bị HTTP 404; RoBERTa/Whisper dùng nhánh mutable `"main"`; ONNX SHA-256 bỏ qua khi rỗng; FFmpeg tắt `-tls_verify` mặc định | Adversarial Review `Gemini Neon (High)` | Pin SHA thực (`dc740ced...`, `048c25bb...`), `use_safetensors=True`, fail-closed SHA-256, `-tls_verify 1`, bỏ `crypto`, tắt `ejs:github` runtime (`2281ccb`) |
| Phase 3 | **Gộp subdomain `eTLD+1` làm chặn nhầm `facebook.com`, `apple.com`, `amazon.com`, `microsoft.com`, `netflix.com`, `trycloudflare.com`** | Mở thật `facebook.com` trên Chrome | Chỉ đưa vào apex rule khi chính `domain.com` / `www.domain.com` có trong danh sách gốc; loại **`9,997`** false positives (`f890325`) |
| Phase 4 | `str(Path("/app/..."))` sinh backslash `\app\...` trên Windows khi chạy `modal deploy` | Chạy `modal deploy` trên Windows | Đổi sang `.as_posix()` (`97ab293`) |
| Phase 4 | `optimum.exporters.onnx` lỗi `ImportError: cannot import name '_attention_scale'` trên PyTorch mới | Chạy `export_roberta_modal.py` | Bỏ `optimum`, dùng `torch.onnx.export(..., dynamo=False)` + `onnxruntime.quantization.quantize_dynamic` (`35f029a`) |
| Phase 4 | `AVOrchestrator` / `TranscriptOrchestrator` chưa nối `media_decoder` thật; lỗi `.temperatures` vs `.temperature` | Gọi live `/api/v1/infer/av` trên Modal | Nối `media_decoder` xuyên suốt (`80ef4c5`), khôi phục `CalibrationParams.temperatures` và thêm log `file:lineno` an toàn (`72d09ab`) |
| Phase 5 | `pytest 8.4.2` dính `PYSEC-2026-1845` | `uv run pip-audit --strict` | Nâng `pytest==9.2.0` và `pytest-asyncio==1.5.0` → **`No known vulnerabilities found`** (`a5bd740`) |

---

## 4. Hạn chế hiện tại (Limitations) & Hướng phát triển

### Hạn chế cần ghi rõ trong báo cáo đồ án
1. **Phụ thuộc uy tín IP khi tải video YouTube mới trên cloud (`D1`):** bản live Modal `$0` chạy hoàn chỉnh trên **Pre-cached Demo Pack (`/demo-cache`)**, chưa đảm bảo kéo live ổn định mọi video YouTube mới từ IP datacenter nếu không có ISP Proxy hoặc PO Token.
2. **Độ trễ `infer/av` cửa sổ đơn chưa có benchmark tải đồng thời:** số đo live hiện tại là `555.6–607.9 ms` cho 1 cửa sổ lạnh có kèm `ffmpeg` decode từ Volume; cần chạy `scripts/benchmark_backend_batching.py` để thu thập đầy đủ `P50/P95/P99`, `Throughput` và `Peak VRAM` ở steady-state.
3. **Trang web 18+ mới mở ngoài `StevenBlack/hosts`:** Google Safe Browsing API chuyên bắt phishing/malware, không chuyên phân loại nội dung NSFW mới mở.
4. **Cân bằng Static Blocklist MV3 (`29.500` rules):** hiện thứ tự ưu tiên cắt ruleset tĩnh đang là `malware -> porn -> gambling`, nên toàn bộ `29.500` slot Lớp 1 thuộc `malware`, còn `porn` và `gambling` nằm ở Lớp 2 (`blocklist_longtail.txt`).

### Hướng mở rộng khi lên sản phẩm thật
1. **Gắn ISP Proxy (Static Residential):** cấu hình qua biến `CHILDSAFE_YTDLP_PROXY_URL` (tham khảo thị trường `~$6/tháng` cho gói 20 IP, ví dụ Webshare) để chạy mọi video YouTube mới 24/7 trên cloud mà không cần sửa code hay bảo trì cookies.
2. **Chạy trên mạng dân cư (Local / On-Premise):** khi người dùng tự chạy Backend ở máy nhà hoặc server IP hộ gia đình, `yt-dlp` không gặp rào cản IP datacenter/PO Token như cloud.
3. **Đổi ưu tiên Blocklist tĩnh:** chuyển sang `porn -> gambling -> malware` nếu muốn ưu tiên chặn web 18+ ngay ở Lớp 1 (`< 1 ms`).
4. **Hoàn thiện Demo Pack & Kiểm thử báo cáo:** bổ sung 2 video mẫu `toxic_speech` (kiểm chứng `Beep 1000 Hz` + `Silent Mute`) và `youtube_shorts`, sau đó chạy `scripts/benchmark_backend_batching.py` trên GPU T4 thật.
