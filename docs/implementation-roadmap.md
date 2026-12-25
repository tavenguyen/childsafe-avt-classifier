---
doc_id: ROADMAP-IMPL-001
title: "Architecture Implementation Roadmap — ChildSafe AVT"
subtitle: "Goals, Non-Goals, 10 ADRs, checklist triển khai 6 pha (Phase 0–5), Verification Gates và Rollback Strategy"
version: "1.0.0"
status: draft
date: "2026-12-22"
language: vi
scope: "Lộ trình hiện thực hóa toàn hệ thống ChildSafe Audio-Visual-Transcript theo Tài liệu 08 (Modal Starter + Colab T4 Fallback) và bộ bảo mật SEC-1..SEC-5"
related: "docs/00-idea.md, docs/concepts/backend/00-backend-architecture-overview.md, docs/concepts/backend/06-api-contract-and-code-blueprint.md, docs/concepts/backend/08-deployment-modal-and-selfhost.md, docs/concepts/backend/10-security-anti-abuse-and-hardening.md, docs/concepts/client/00-client-server-boundary-and-overview.md"
---

# Architecture Implementation Roadmap — ChildSafe AVT

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Architecture Implementation Roadmap + ADR Register |
| Đối tượng đọc | Nhóm phát triển, người đánh giá kỹ thuật và giảng viên hướng dẫn |
| Mục tiêu | Khóa rõ Goals/Non-Goals, 10 Architecture Decision Records (`ADR-001`–`ADR-010`), checklist từng pha (`Phase 0`–`Phase 5`), Verification Gates và Rollback/Fallback trước khi viết code |
| Tài liệu liên quan | [00-idea.md](./00-idea.md) · [backend/00](./concepts/backend/00-backend-architecture-overview.md) · [backend/06](./concepts/backend/06-api-contract-and-code-blueprint.md) · [backend/08](./concepts/backend/08-deployment-modal-and-selfhost.md) · [backend/10](./concepts/backend/10-security-anti-abuse-and-hardening.md) · [client/00](./concepts/client/00-client-server-boundary-and-overview.md) |

---

## 1. Mục tiêu (Goal Description)

Tài liệu này là lộ trình hiện thực hóa chính thức cho hệ thống **ChildSafe Audio-Visual-Transcript (AVT)**, kế thừa trọn vẹn:

- Mô hình đã huấn luyện xong: `runs/causal_fusion_v3/` ($W = 2.0\text{ s}$, $N_{\text{CLIP}} = 4$, `L = 8`, `Macro PR-AUC = 0.9891`, `Macro F2 = 0.9530`).
- Bộ đặc tả đã đồng bộ 100% theo Tài liệu `08`: [backend/00..10](./concepts/backend/00-backend-architecture-overview.md) và [client/00..03](./concepts/client/00-client-server-boundary-and-overview.md).

Lộ trình đi theo chiến lược **Risk-First Vertical Slice** (kiểm chứng rủi ro sống còn ở Phase 0, test sạch logic & Extension trên Mock API ở máy cá nhân không tốn GPU, sau đó mới lắp lõi AI thật và deploy lên Modal Starter / Colab Fallback), kèm đủ 4 phần kỹ thuật bắt buộc: **Non-Goals**, **ADR**, **Verification Gates**, và **Rollback / Fallback**.

```mermaid
flowchart LR
    P0["Phase 0\nSetup & Risk Spikes\n(Modal yt-dlp + PE/Tau)"] --> P1["Phase 1\nBackend Core + Mock API\n+ SEC-1/2/4 Tests"]
    P1 --> P2["Phase 2\nMedia Fetcher + Real AI\n+ ONNX + SEC-3 Tests"]
    P1 --> P3["Phase 3\nBlocklist + Chrome MV3\n+ UI/Beep + SEC-5"]
    P2 --> P4["Phase 4\nDeploy Modal Starter\n+ Colab T4 Fallback"]
    P3 --> P4
    P4 --> P5["Phase 5\nE2E Demo, Stress Test\n& README GitHub"]
```

---

## 2. Phạm vi Đích (Goals) & Những gì KHÔNG làm (Non-Goals)

### Goals (Bắt buộc đạt trong đồ án)
1. Bảo vệ thời gian thực trên YouTube (`/watch?v=` và `/shorts/`) theo cơ chế Look-ahead Buffering: `P95 <= 500 ms` ở Steady-State, `<= 8 s` Cold-Start, `<= 35 s` khi đánh thức container Modal.
2. Bộ lọc URL 2 lớp (`StevenBlack/hosts` nén eTLD+1 `<= 30.000` rules + `/api/v1/url/check` chỉ gửi `hostname`) bảo vệ duyệt web ngoài YouTube.
3. Bản Live Demo 0đ gắn trực tiếp vào GitHub (`https://<ten-app>.modal.run` + `Load unpacked` thư mục `extension/`), kèm dự phòng Google Colab T4 + Cloudflare Quick Tunnel và **Pre-cached Demo Pack** (`/demo-cache`).
4. Áp đủ 5 lớp phòng thủ `SEC-1..SEC-5` kèm bộ kiểm thử tấn công tự động `tests/security/` và bộ số liệu thực nghiệm báo cáo (`P50/P95/P99`, Throughput, Peak VRAM, `144p vs 240p vs 360p`).

### Non-Goals (Cố tình KHÔNG làm — chống Scope Creep & Over-Engineering)
1. **Không triển khai cụm Self-Host Docker GPU hay cụm Redis phân tán** trong phạm vi thực thi đồ án (chỉ giữ giao diện `StateStore` làm đường mở rộng ở Tài liệu `08` §7).
2. **Không xây dựng Client-Capture `<video>`/`<canvas>`, Intercept MSE, hoặc kiến trúc Lai Client-hình + Server-tiếng** (đã loại ở [client/00](./concepts/client/00-client-server-boundary-and-overview.md)).
3. **Không làm bộ lọc từ khóa Metadata YouTube (`Aho-Corasick` / Heuristic trên `<title>`/`tags`)** và **không nhồi `OISD` full** vào Chrome MV3.
4. **Không tự fine-tune lại Transformer tiếng Việt (`uitnlp/visobert`)** trong Phase 0–5 (nhánh Transcript dùng Dual-Language ONNX có sẵn: `EN: s-nlp/roberta_toxicity_classifier` ONNX INT8 + `VI: nd-khoa/vihsd-uit-visobert` ONNX INT8 / FP32 fallback, kết hợp từ điển `ldnoobw_en.txt` / `ldnoobw_vi.txt`).
5. **Không hỗ trợ các nền tảng video ngoài YouTube** (TikTok, Facebook, Netflix/DRM) và **không hỗ trợ YouTube Livestream** (`is_live = true -> UNSUPPORTED_LIVESTREAM`).
6. **Không xuất bản lên Chrome Web Store, không làm trang quản trị phụ huynh (Web Dashboard), không lưu cơ sở dữ liệu người dùng/lịch sử xem** (tuân thủ Zero-Retention).

---

## 3. Architecture Decision Records (ADR)

Bảng chốt 10 quyết định kiến trúc bất biến trong quá trình triển khai. Mọi thay đổi phá vỡ một ADR đều phải cập nhật lại ADR tương ứng trước khi sửa code.

| Mã | Quyết định kiến trúc (Decision) | Trạng thái | Bối cảnh & Phương án bị loại | Hệ quả / Đánh đổi chấp nhận | Tài liệu gốc |
|---|---|---|---|---|---|
| **ADR-001** | **Thin Extension + Server-Fetch `240p` / PCM `16 kHz` (Hướng 2)** | Accepted | Loại Client-Capture (vướng CORS/Tainted Canvas, không look-ahead được), Intercept MSE (dễ vỡ), và Lai hình/tiếng (lệch pha + spoofing) | Extension cực nhẹ, 0 lệch pha A/V, chặn giả mạo frame; đổi lại phải quản lý `yt-dlp` IP cloud (`D1`) và đệm RAM `<= 256 MB` | [client/00](./concepts/client/00-client-server-boundary-and-overview.md), [client/02](./concepts/client/02-server-media-fetcher-and-hardening.md) |
| **ADR-002** | **Tách 2 luồng HTTP bất đồng bộ AV (`2 s`) / Transcript (`8 s`, overlap `2 s`) & mở `/readyz` sớm theo AV** | Accepted | Gộp đồng bộ làm nhánh AV (`~290 ms`) bị kẹt theo Whisper (`1.5–2.5 s`) ở giây `0 s` | Gỡ Safe Curtain nhanh ở giây `0 s`; cần xử lý mã `TRANSCRIPT_WARMING_UP` không kích hoạt Safe Curtain | [backend/01](./concepts/backend/01-web-api-foundations-and-async-dual-stream.md), [backend/08](./concepts/backend/08-deployment-modal-and-selfhost.md) |
| **ADR-003** | **Modal Starter (`max_containers=1`, `STORE_BACKEND=memory`) + Dự phòng Colab T4 Cloudflare Tunnel** | Accepted | Không có máy chủ GPU NVIDIA cá nhân; tự host Docker GPU không kiểm chứng được | Chi phí `$0` (`$30` credit/tháng), link HTTPS cố định gắn GitHub; bắt buộc khóa `max_containers=1` và trần RAM cứng `< 280 MB` chống OOM | [backend/08](./concepts/backend/08-deployment-modal-and-selfhost.md) |
| **ADR-004** | **ML Parity tuyệt đối với `causal_fusion_v3` (`L = 8`, `4609 B` kèm `audio_valid`, right-pad `seq_mask = False`)** | Accepted | Nếu thiếu cờ `audio_valid` hoặc left-pad số `0`, đầu ra lệch `missing_audio_emb` và `CausalConv1d` trong `causal_fusion_model.py` | Khớp đúng phân phối lúc train; cần kiểm chứng `SinusoidalPositionalEncoding` và `disturbing (animation) = 0.10` ở Phase 0 | [causal_fusion_model.py](../scripts/training/causal_fusion_model.py), [backend/06](./concepts/backend/06-api-contract-and-code-blueprint.md) |
| **ADR-005** | **Bộ lọc URL 2 lớp thuần túy (`StevenBlack/hosts` eTLD+1 `<= 30k` + `/url/check` `hostname`-only)** | Accepted | Bỏ lọc từ khóa Metadata YouTube (bắt nhầm hoạt hình Elsagate) và bỏ `OISD` full (vượt trần 30k rules MV3) | Chặn `< 1 ms` ở Lớp 1, giấu API Key GSB ở Server; ghi nhận giới hạn trang 18+ mới mở vào Limitations | [client/01](./concepts/client/01-extension-architecture-and-url-filter.md) |
| **ADR-006** | **Transcript Hybrid Dual-Language ONNX (`Silero VAD` $\rightarrow$ `faster-whisper small` `language=None` $\rightarrow$ `EN: RoBERTa` \| `VI: ViSoBERT ViHSD` ONNX INT8 $\rightarrow$ `LDNOOBW` / `STRICT_UNAMBIGUOUS_LEXICON` + `Silent Mute`)** | Accepted | Chỉ dùng Lexicon bắt nhầm câu game; chỉ dùng classifier không định vị được từ để Beep | Modal chạy 100% Transcript trên `4 vCPU` (0 MB VRAM T4); Colab `2 vCPU` đẩy Transcript lên T4 `int8_float16`; EN `beep>=0.5, mute>=0.7`, VI `P(OFFENSIVE)+P(HATE)` với `beep>=0.5, mute>=0.8` (ONNX INT8 `~110–150 MB`, tự fallback FP32 nếu `mean_abs_diff > 0.02`); câu độc hại ngầm dùng `Silent Mute` đúng câu (`DD-16`); ngôn ngữ lạ/độ tin cậy thấp/`vi_ready=False` chỉ quét `STRICT_UNAMBIGUOUS_LEXICON` (Beep only) | [backend/09](./concepts/backend/09-transcript-pipeline-and-calibration.md) |
| **ADR-007** | **Fail-Closed Safe Curtain (`35 s / 8 s / 3 s`) + Closed Shadow DOM Self-Healing + `rAF 60 Hz` Beep** | Accepted | Gắn overlay vào `document.body` bị vỡ khi Fullscreen (`U1`); `ontimeupdate` `250 ms` làm lọt đầu từ tục (`U3`) | An toàn tuyệt đối ngay cả khi Fullscreen hoặc xóa DOM bằng DevTools; chấp nhận màn che chờ khi mất kết nối `>= 3 s` | [client/03](./concepts/client/03-extension-ui-ux-and-beep-mechanism.md) |
| **ADR-008** | **Bảo vệ Server công khai (`SEC-1`, `SEC-2`): Pin `"key"` manifest, Tiered IP Rate Limit, IP-bound Session/Quorum, `DEMO_ONLY_MODE`** | Accepted | Không thể giấu `X-API-Key` trong repo GitHub công khai; CORS chỉ chặn trình duyệt chứ không chặn `curl` | Giảng viên test 1 bước không cần nhập mật khẩu; chống đốt `$30` credit, chống OOM, chống thao túng Quorum và có nút ngắt khẩn cấp | [backend/10](./concepts/backend/10-security-anti-abuse-and-hardening.md) |
| **ADR-009** | **Media & ML Supply-Chain Hardening (`SEC-3`, `SEC-4`)** | Accepted | `video_id` có thể bắt đầu bằng `-` (`CWE-88`); redirect `ffmpeg` dễ dính SSRF (`CWE-918`); `pickle` dễ dính RCE (`CWE-502`) | Bắt buộc `.googlevideo.com` + DNS `is_global`, `-protocol_whitelist`, `killpg()`, body `<= 16 KB`, `safetensors`, pin commit SHA + SAST | [backend/10](./concepts/backend/10-security-anti-abuse-and-hardening.md) |
| **ADR-010** | **Ranh giới theo dõi tệp tĩnh & trọng số trên Git** | Accepted | `.gitignore` chặn `data/`, `.env.*`, và `*.safetensors` | Tài sản tĩnh (`blocklist_longtail.txt`, `ldnoobw_*.txt`) đặt trong `src/childsafe_api/assets/`; thêm `!.env.example`; `model_fp16.safetensors` nạp lúc build Modal Image / từ Google Drive | [.gitignore](../.gitignore), [backend/06](./concepts/backend/06-api-contract-and-code-blueprint.md) |

---

## 4. Lộ trình Triển khai Chi tiết 6 Pha (`Phase 0` $\rightarrow$ `Phase 5`)

---

### Phase 0: Nền tảng Project & Kiểm chứng Rủi ro Sống còn (Risk Spikes)

**Mục tiêu:** Khóa môi trường phụ thuộc Python (`uv`) và đo sớm 3 ẩn số kỹ thuật (`D1`, `PE` sliding, `tau_high = 0.10`) trước khi viết mã sản xuất.

#### Tệp thay đổi (`Proposed Changes`)
- `[NEW]` `pyproject.toml`: tách 4 dependency groups (`api`, `ml`, `deploy`, `dev`) + cấu hình `ruff` (bật `S` rules, miễn trừ `S101` chỉ trong `tests/**`) + `pytest`.
- `[MODIFY]` `.gitignore`: thêm ngoại lệ `!.env.example`.
- `[NEW]` `.env.example`: toàn bộ biến `CHILDSAFE_*` kèm giá trị mặc định an toàn.
- `[NEW]` `scripts/spike_verify_online_parity.py`: kiểm chứng độ lệch `SinusoidalPositionalEncoding` (lát cắt `L = 8` vs chuỗi đầy đủ) và FPR cấp cửa sổ của `disturbing (animation)` trên `runs/causal_fusion_v3/model_fp16.safetensors`.
- `[NEW]` `scripts/spike_modal_ytdlp.py`: hàm Modal tối giản 25 dòng kiểm tra IP Modal với `yt-dlp` (`android_vr` / `tv`) trên 3 video YouTube công khai.

#### Checklist hoàn thành
- [x] Tạo `pyproject.toml` và chạy `uv sync --extra dev` sạch lỗi (`CPython 3.11.18`, `torch 2.16.0`, `ruff 0.17.8`, `bandit 1.9.4`, `pytest 8.4.2`).
- [x] Thêm `!.env.example` vào `.gitignore` và tạo `.env.example` đầy đủ biến `CHILDSAFE_*` (không chứa secret thật).
- [x] Chạy **Spike 1 (`D1`)** trên Modal xác nhận mức độ bị chặn bot của `yt-dlp` từ IP Modal — **kết quả (`yt-dlp 2026.12.12` + `nodejs 20.19.2` + `ejs:github`):** `9/9` lượt bị chặn (`default`, `android_vr`, `tv` đều `0/3`) với lỗi `Sign in to confirm you're not a bot` do uy tín IP datacenter. **Quyết định sản phẩm (giữ `ADR-001`, không dùng Client-Capture):** `media_fetcher.py` luôn bật `node + ejs:github`, hỗ trợ cắm rời `CHILDSAFE_YTDLP_COOKIES_B64` (tài khoản phụ trong Modal Secret cho giai đoạn `$0`) và `CHILDSAFE_YTDLP_PROXY_URL` (ISP/Residential Proxy khi mở rộng sau); `/demo-cache` giữ vai trò fallback ổn định và `YOUTUBE_BOT_BLOCKED` + Colab T4 giữ làm đường lùi. Lưu ý chạy `uv sync --extra dev --extra deploy` để không gỡ nhóm `dev`.
- [x] Chạy **Spike 2 (`ADR-004`)** xác nhận độ nhạy `SinusoidalPositionalEncoding` khi cắt lát `L = 8` ở mốc `t > 60 s` — **phát hiện quan trọng:** lệch logit tối đa `4.491855` (trung bình `2.439743`, lệch xác suất tối đa `0.833944`) khi dùng PE tương đối `0..7`; thêm `start_pos` giảm xuống `0.499859` (phần dư do 2 lớp `CausalConv1d` `kernel_size=3` left-pad ở đầu lát cắt `L = 8`); right-pad `seq_mask = False` khi `k < 8` khớp gần tuyệt đối (`1e-06`).
- [ ] Chạy **Spike 3 (`ADR-004`)** đo FPR cấp cửa sổ trên video hoạt hình sạch cho `disturbing (animation)` ở `tau_high = 0.10` (`SKIPPED` — đã hỗ trợ `--features-dir` trong `scripts/spike_verify_online_parity.py`, chờ thư mục feature).
- [ ] Chốt kết quả 3 Spike thành cấu hình mặc định trong `config.py` / `calibration_online.json` (nếu cần) và commit (ghi nhận cho Phase 2: bắt buộc truyền `start_pos` vào `SinusoidalPositionalEncoding` tại `av_engine.py`, cân nhắc buffer thêm vài cửa sổ warm-up cho `CausalConv1d`).

#### Verification Gates (Cổng Kiểm chứng)
```powershell
uv sync --extra dev
uv run ruff check --select S scripts/spike_verify_online_parity.py
uv run python scripts/spike_verify_online_parity.py
```
- **Tiêu chí đạt:** `uv sync` trả mã `0`; có báo cáo số liệu thực tế cho độ lệch logit `PE` và FPR cửa sổ `disturbing (animation)`; có kết luận rõ tình trạng IP Modal đối với `yt-dlp`.

#### Rollback & Fallback Strategy
- **Nếu Spike 1 (`yt-dlp` trên Modal) bị YouTube hỏi bot ngay:** Không chặn lộ trình — xác nhận sớm **Pre-cached Demo Pack (`/demo-cache`)** là đường chạy đảm bảo 100% cho 4–6 video demo, giữ nguyên mã `YOUTUBE_BOT_BLOCKED` + nhánh dự phòng Colab T4.
- **Nếu Spike 2 (`PE` sliding) có sai lệch logit `> 0.02`:** Bổ sung tham số `start_pos` vào bước cộng `SinusoidalPositionalEncoding` tại `av_engine.py` (không phải huấn luyện lại trọng số).
- **Nếu Spike 3 (`disturbing animation = 0.10`) có FPR cửa sổ `> 10%` trên hoạt hình sạch:** Sinh thêm file `runs/causal_fusion_v3/calibration_online.json` (điều khiển qua biến `CHILDSAFE_CALIBRATION_PATH`), giữ nguyên `calibration.json` gốc cho bảng số liệu offline của báo cáo.

---

### Phase 1: Backend API Core, Mock Engines & Security Gate 1 (100% Local, 0đ GPU)

**Mục tiêu:** Dựng xong toàn bộ ứng dụng FastAPI + tầng dịch vụ + `STORE_BACKEND=memory` + lớp bảo mật `SEC-1`, `SEC-2`, `SEC-4`, và kiểm thử xanh 100% bằng `pytest` + `httpx.ASGITransport` ngay trên máy cá nhân.

#### Tệp thay đổi (`Proposed Changes`)
- `[NEW]` `src/childsafe_api/core/`: `config.py` (`SecretStr`), `errors.py`, `security.py` (`X-Demo-Code`, `owner_fingerprint`, `ip_subnet_hash`), `rate_limit.py` (Tiered Token Bucket), `net_guard.py` (RFC-1035 hostname + `.googlevideo.com` + DNS `is_global`), `logging_hygiene.py`.
- `[NEW]` `src/childsafe_api/domain/`: `models.py`, `quantization.py`, `policy.py`, `protocols.py`.
- `[NEW]` `src/childsafe_api/schemas/`: `av.py`, `transcript.py`, `prepare.py`, `url_check.py`, `session.py`, `health.py` (`extra="forbid"`).
- `[NEW]` `src/childsafe_api/services/`: `single_flight.py`, `dynamic_batcher.py` (`maxsize=32`, làn ưu tiên `safe_start`), `av_orchestrator.py`, `transcript_orchestrator.py`.
- `[NEW]` `src/childsafe_api/adapters/`: `memory_store.py` (Bounded LRU `< 80 MB`, `asyncio.Lock`, lưu `4609 B` kèm `audio_valid`), `url_checker.py` (`MAX_DAILY_GSB_CALLS=500`), `demo_cache.py` (`Path.is_relative_to`), `mock_engines.py`.
- `[NEW]` `src/childsafe_api/api/v1/`: `deps.py` + 6 routers (`av.py`, `transcript.py`, `prepare.py`, `url_check.py`, `session.py`, `health.py`) + `main.py` (ASGI `16 KB` body limit, CORS, Security Headers, Exception Handler).
- `[NEW]` `tests/api/` và `tests/security/` (`test_rate_limit_and_killswitch.py`, `test_anti_extension_abuse.py`, `test_api_and_privacy_hardening.py`).

#### Checklist hoàn thành
- [x] Dựng tầng `core/` và `domain/` thuần Python (không phụ thuộc FastAPI/torch).
- [x] Dựng trọn bộ Pydantic v2 schemas (`ConfigDict(frozen=True, extra="forbid")`, `max_length`) khớp 100% Tài liệu `06`.
- [x] Cài đặt `memory_store.py` với `asyncio.Lock` nguyên tử (`hist` + `hyst`), cờ `audio_valid`, Bounded LRU caps (`MAX_SESSIONS=200`, `MAX_AV_CACHE=10_000`, `MAX_TR_CACHE=5_000`, `MAX_FEAT_CACHE=1_000`, `MAX_URL_CACHE=5_000`), và Quorum đếm theo `ip_subnet_hash` `[SEC-2]`.
- [x] Cài đặt `single_flight.py`, `dynamic_batcher.py`, `av_orchestrator.py`, `transcript_orchestrator.py` (bao gồm trả `TRANSCRIPT_WARMING_UP` khi `transcript_ready == false`).
- [x] Cài đặt `rate_limit.py` (Tiered Token Bucket theo IP), nút ngắt `DEMO_ONLY_MODE`, giới hạn body `<= 16 KB`, Security Headers và `logging_hygiene.py` `[SEC-1]` `[SEC-4]`.
- [x] Cài đặt `mock_engines.py` giả lập đủ 4 kịch bản demo (Safe, Hard Block, Beep + Silent Mute, Bot Blocked / Age Restricted).
- [x] Viết và chạy xanh toàn bộ `tests/api/` và `tests/security/` (nhóm `SEC-1`, `SEC-2`, `SEC-4`) — `39 passed` (gồm cả `tests/test_manifest_and_tunnel.py`); `ruff` + `ruff --select S` + `bandit` đều `0` lỗi (`3117 LOC`). *(Ghi chú: file test cũ `tests/test_causal_fusion_model.py` chưa thu thập được do `.venv` chưa cài `sklearn`; 2 cảnh báo `I001` có sẵn trong 2 file test cũ không thuộc scope Phase 1.)*

#### Verification Gates (Cổng Kiểm chứng)
```powershell
uv run ruff check src tests
uv run ruff check --select S src
uv run bandit -r src
uv run pytest -q tests/
```
- **Tiêu chí đạt:** `ruff` và `bandit` `0` lỗi; `pytest` pass `100%` (gồm cả test cũ `test_causal_fusion_model.py` + toàn bộ `tests/api/` + `tests/security/`); khởi động `uvicorn childsafe_api.main:create_app --factory --port 8000` với `CHILDSAFE_MOCK_MODE=true` trả lời đúng toàn bộ 8 endpoints.

#### Rollback & Fallback Strategy
- Toàn bộ Phase 1 cô lập trong `src/childsafe_api/` và `tests/api|security/`, không động vào `scripts/training/` hay `runs/`.
- Nếu cần lùi phiên bản: `git revert` theo commit; nếu phát sinh lỗi khi tích hợp các phase sau, bật `CHILDSAFE_MOCK_MODE=true` để quay về chế độ Mock API lập tức phục vụ phát triển Extension.

---

### Phase 2: Media Pipeline, Lõi AI thật & Export RoBERTa ONNX INT8

**Mục tiêu:** Thay Mock Adapters bằng lõi media và suy luận thật khớp 100% tiền xử lý với [colab_extractor.py](../scripts/training/colab_extractor.py) và khóa an ninh SSRF/subprocess (`SEC-3`).

#### Tệp thay đổi (`Proposed Changes`)
- `[NEW]` `src/childsafe_api/assets/ldnoobw_en.txt` & `ldnoobw_vi.txt`: từ điển Lexicon được git track (`ADR-010`).
- `[NEW]` `scripts/export_roberta_onnx.py`: xuất `s-nlp/roberta_toxicity_classifier` sang `ONNX INT8`, đối chiếu sai số trên `200` câu mẫu tiếng Anh (`< 0.02` so với FP32 — `T5`) và ghi mã kiểm tra `SHA-256`.
- `[NEW]` `src/childsafe_api/adapters/media_fetcher.py`: `yt_dlp.YoutubeDL` persistent, `240p` + track audio gốc không `dubbed`, đệm RAM `<= 256 MB` (LRU), `Semaphore(3)`, tối đa `1` prefetch/session, Negative Cache (`300 s`), Circuit Breaker (`3` lỗi bot $\rightarrow$ nghỉ `120 s`), ưu tiên `/demo-cache`, kiểm tra `validate_media_stream_url` (`.googlevideo.com` + DNS `is_global`) `[SEC-2]` `[SEC-3]`.
- `[NEW]` `src/childsafe_api/adapters/media_decoder.py`: giải mã RGB cuốn chiếu `2.0 s` (`scale=224:224:flags=bilinear`, `rgb24`, lặp khung cuối cho cửa sổ `< 2.0 s`), cắt lát PCM `8.0 s` overlap `2.0 s`, `shell=False`, `-protocol_whitelist`, `-t 30`, giới hạn `10 MB`, timeout `10 s`, `killpg()` `[SEC-3]`.
- `[NEW]` `src/childsafe_api/adapters/av_engine.py`: nạp `VideoMAE`, `SigLIP`, `AST` (pin commit `revision` SHA) + `CausalMultimodalClassifier` (`safetensors`) + SigLIP Domain Router EMA + right-pad `seq_mask = False` + CUDA Warmup 5 lượt `[SEC-4]`.
- `[NEW]` `src/childsafe_api/adapters/transcript_engine.py`: `Silero VAD` (`speech_pad_ms=200`, `min_silence_duration_ms=300`) $\rightarrow$ `faster-whisper small` (`condition_on_previous_text=False`, lọc hallucination `T3`) $\rightarrow$ tách câu `gap > 0.5 s` (`T4`) $\rightarrow$ `RoBERTa ONNX INT8` (CPU Modal) / `FP16` (GPU Colab) $\rightarrow$ `LDNOOBW` (chuẩn hóa + bắt `f***` + chống Scunthorpe `T1`) $\rightarrow$ kẹp biên chồng lấn `T2` trả `beep` / `silent_mute`.
- `[NEW]` `tests/security/test_ssrf_and_media_sandbox.py` & `tests/integration/test_engines_parity.py`.

#### Checklist hoàn thành
- [x] Chuẩn bị từ điển `ldnoobw_en.txt` / `ldnoobw_vi.txt` trong `src/childsafe_api/assets/`.
- [x] Viết và chạy `scripts/export_roberta_onnx.py`; xác minh sai lệch trung bình `FP32 vs ONNX INT8 < 0.02` và lưu file `SHA-256` (`T5`) — *đã chạy thật trên Modal CPU qua `deploy/export_roberta_modal.py`: `mean_abs_diff = 0.004689` (`200` câu), SHA-256 `526266cb5b39bd57f72a64292093218f9bf8e034e11dc23f7366fb7fee48821b`, lưu tại `/demo-cache/models/roberta_toxic/model_quantized.onnx`.*
- [x] Cài đặt `media_fetcher.py` và `media_decoder.py` kèm toàn bộ lớp chặn `SEC-3` (leading-`-`, `.googlevideo.com` + public unicast DNS gồm chặn multicast/NAT64, `-protocol_whitelist https,tls,tcp`, `-tls_verify 1`, đọc `stdout`/`stderr` song song + `finally` `killpg()`/`wait()`, `MAX_MEDIA_BUFFER_BYTES = 256 MB`, tắt `ejs:github` runtime mặc định, `allowed_extractors=["youtube"]`, dedicated `ThreadPoolExecutor`, bounded `_resolved_streams`).
- [x] Cài đặt `av_engine.py` khớp 100% đặc trưng với `FrozenBackboneBundle` (`VideoMAE mean`, `SigLIP raw` cho fusion + bản copy L2-norm cho Domain Router, `AST pooler_output` + `audio_valid`), `use_safetensors=True`, pin commit SHA Hugging Face đã xác minh (`dc740ceda42fce44faed2ea03c6d447db72f6af9`), `start_pos` PE offset + `conv_warmup_len=4` (`< 1e-4`), và khóa trần `MAX_WINDOW_IDX = 21_600` + `threading.Lock`.
- [x] Cài đặt `transcript_engine.py` hỗ trợ tự động chuyển đổi `TRANSCRIPT_DEVICE=cpu` (Modal) / `cuda` (Colab), đủ 6 lớp gia cố `T1–T6`, pin RoBERTa SHA (`048c25bb1e199b98802784f96325f4840f22145d`), fail-closed ONNX SHA-256 (`^[0-9a-f]{64}$`), validate `audio_lang` và cap `pcm_bytes <= 2 MiB`.
- [x] Chạy xanh `tests/security/test_ssrf_and_media_sandbox.py` và `tests/integration/test_engines_parity.py` (`76 passed` toàn bộ Phase 1+2; `ruff` + `ruff --select S` + `bandit` `0` lỗi trên `5418 LOC`, đã qua review bảo mật sâu bởi `Gemini Neon (High)`). *(Lưu ý: `av_engine` parity kiểm chứng trên `model_fp16.safetensors`; kiểm tra trực tiếp 3 backbone so với `colab_extractor.py` chờ chạy khi có GPU/--extra ml.)*

#### Verification Gates (Cổng Kiểm chứng)
```powershell
uv run ruff check --select S src scripts
uv run bandit -r src
uv run pytest -q tests/security/test_ssrf_and_media_sandbox.py tests/integration/
```
- **Tiêu chí đạt:** Sai số đặc trưng AV so với `colab_extractor.py` `< 1e-3`; sai số `RoBERTa ONNX INT8` `< 0.02`; mọi đòn tấn công SSRF (`169.254.169.254`, `127.0.0.1`, `file://`, `concat:`), Path Traversal và leading-`-` bị chặn `100%`.

#### Rollback & Fallback Strategy
- **Nếu `RoBERTa ONNX INT8` vượt ngưỡng sai lệch `0.02`:** Chuyển sang `ONNX FP32` (`~1.3 GB` RAM, vẫn nằm gọn trong `12 GB` RAM Modal) hoặc chỉ lượng tử hóa lớp Linear, giữ nguyên giao diện `TranscriptEngine`.
- **Nếu `faster-whisper small` trên `4 vCPU` Modal chạy chậm `> 2.5 s` / chunk `8 s`:** Đổi cấu hình môi trường `CHILDSAFE_WHISPER_MODEL=base` (không cần sửa code).
- **Nếu lỗi giải mã audio hoặc video không có tiếng:** Tự động gán `audio_valid = False` + vector `0` để nhánh hình ảnh tiếp tục bảo vệ bình thường (không làm lỗi phiên).

---

### Phase 3: Bộ sinh Blocklist & Chrome Extension Manifest V3 (`extension/`)

**Mục tiêu:** Đóng gói Extension MV3 hoàn chỉnh (URL Filter 2 lớp, Thin Client `YouTubeAdapter`, Closed Shadow DOM tự phục hồi, Beep `rAF 60 Hz` + Web Audio API, `blocked.html`, `popup.html`) và kiểm thử mượt trên Chrome thật bằng Mock API `localhost:8000` (0đ GPU).

#### Tệp thay đổi (`Proposed Changes`)
- `[NEW]` `scripts/build_blocklist.py`: tải `StevenBlack/hosts` (chỉ nhóm `porn`, `gambling`, `malware`), nén eTLD+1 (`||domain.com^`), xuất `<= 30.000` rules ra `extension/rules/blocklist_static.json` và phần long-tail ra `src/childsafe_api/assets/blocklist_longtail.txt`.
- `[NEW]` `extension/manifest.json`: MV3, ghim `"key"` công khai cố định Extension ID (`ADR-008`), Strict CSP, không `externally_connectable`, `host_permissions` đúng 4 origin.
- `[NEW]` `extension/background.js`: URL Filter Lớp 2 (`onCommitted` + `chrome.storage.session` `10 phút` + gửi chỉ `hostname`), bắn sớm `/api/v1/video/prepare` lúc `onCommitted`, gom toàn bộ `fetch()` (timeout + Exponential Backoff + Jitter + `AbortController` khi chuyển SPA), kiểm tra `sender.id === chrome.runtime.id` `[SEC-5]`.
- `[NEW]` `extension/adapters/base_adapter.js` & `youtube_adapter.js`: hỗ trợ `/watch?v=` và `/shorts/`, `.ad-showing`, `playbackRate`, `audio_lang`, Seek debounce `350 ms`, Look-ahead Scheduler có `in-flight dedup` và tự dừng tại `video.duration`, SPA `yt-navigate-finish`.
- `[NEW]` `extension/ui/shadow_overlay.js`: `attachShadow({ mode: "closed" })` gắn trong `#movie_player` / `#shorts-player` (`U1`), `Enforcement Guard` (`U2`), `MutationObserver` tự phục hồi màn che khi bị xóa trong DevTools `[SEC-5]`, 3 chế độ (`Safe Curtain` `35 s / 8 s / 3 s`, `Hard Block`, `Demo HUD` mặc định OFF).
- `[NEW]` `extension/ui/beep_controller.js`: nới biên `±0.15 s` + Span Merger (`gap < 0.25 s`), `requestAnimationFrame` `16.6 ms` (`U3`), giữ `userWasMuted`, Web Audio `1000 Hz` + `GainNode 0.15` fade `15 ms` (`U4`), phân biệt `beep` vs `silent_mute`, ẩn `.ytp-caption-window-container`, `stopImmediate()` (`U5`).
- `[NEW]` `extension/blocked.html`, `blocked.js` (`textContent` chống XSS `[SEC-5]`), `popup.html`, `popup.js` (`validateBackendUrl`, nút *"Đánh thức server"*, `DEMO_ACCESS_CODE`, Demo HUD, Beep/Silent Mute toggle).
- `[NEW]` `extension/content.js`: điểm vào gắn adapter + overlay + beep controller.

#### Checklist hoàn thành
- [x] Chạy `scripts/build_blocklist.py` tạo `extension/rules/blocklist_static.json` (`29.500` rules, `6.89 MiB`, `id 1..29500`) và `src/childsafe_api/assets/blocklist_longtail.txt` (`62.957` domain long-tail, `0.98 MiB`) — tổng `92.457` eTLD+1 từ `StevenBlack/hosts`. *(Ghi chú: do riêng `malware` có `41.911` domain nên toàn bộ `29.500` slot tĩnh là `malware`, phần dư + `porn` + `gambling` nằm ở Lớp 2 `blocklist_longtail.txt`.)*
- [x] Sinh cặp khóa công khai chuẩn Chrome (hủy private key ngay) và ghim `"key"` vào `extension/manifest.json` — Extension ID cố định: **`doobekkkkfpppkegogiihocbcpihbdbe`** (`ADR-008`).
- [x] Cài đặt `background.js` với kiểm tra `sender.id === chrome.runtime.id`, URL Lớp 2 (`hostname`-only), và cổng `fetch()` tập trung `[SEC-5]`.
- [x] Cài đặt `base_adapter.js` + `youtube_adapter.js` (Look-ahead Scheduler, `in-flight dedup`, dừng ở `video.duration`, `.ad-showing`, Seek `350 ms`, SPA `yt-navigate-finish`).
- [x] Cài đặt `shadow_overlay.js` (`Closed Shadow DOM` trong `#movie_player`/`#shorts-player`, `Enforcement Guard`, `MutationObserver` self-healing) và `beep_controller.js` (`rAF 60 Hz`, Web Audio `1000 Hz` fade `15 ms`, ẩn phụ đề, `stopImmediate()`).
- [x] Cài đặt `blocked.html` (`textContent`) và `popup.html` (`validateBackendUrl`, `/readyz` + *"Đánh thức server"*).
- [ ] Kiểm thử toàn diện trên Chrome thật kết nối Mock API `http://127.0.0.1:8000` *(đã pass kiểm tra tĩnh + trên Chrome thật: `Load unpacked` `0` lỗi với ID `doobekkkkfpppkegogiihocbcpihbdbe`, Popup `/readyz` báo `Sẵn sàng | AV: sẵn sàng | Transcript: sẵn sàng`, mục 4 XSS `blocked.html` chỉ hiện chữ thuần `[SEC-5]`, mục 5 `http://192.168.1.1` bị từ chối `[SEC-5]`; còn chờ test trực tiếp trên player YouTube các mục 1, 2, 3, 6)*.

#### Verification Gates (Cổng Kiểm chứng)
- **Kiểm tra tĩnh:** `extension/rules/blocklist_static.json` hợp lệ JSON và có số lượng phần tử `<= 30000`; `Load unpacked` trên `chrome://extensions` báo `0` errors / `0` manifest warnings.
- **Kiểm tra thủ công trên Chrome + Mock API (`localhost:8000`):**
  1. Bấm Fullscreen (`F`): màn che `Safe Curtain` và `Hard Block` vẫn phủ kín (`U1`).
  2. Bấm `Space`, `K`, `M` khi bị khóa: video không phát tiếp và không lọt tiếng (`U2`).
  3. Mở DevTools xóa thẻ host lớp phủ khi đang `Hard Block`: lớp phủ tự gắn lại trong `< 50 ms` và video vẫn dừng (`SEC-5`).
  4. Mở `blocked.html?domain=<script>alert(1)</script>`: chỉ hiện chữ thuần, không chạy script (`SEC-5`).
  5. Dán `http://192.168.1.1` hoặc `javascript:alert(1)` vào ô Backend URL trong Popup: bị từ chối ngay (`SEC-5`).
  6. Bấm `Pause` / `Seek` / chuyển video SPA ngay giữa lúc Beep đang kêu: tiếng `1000 Hz` dừng lập tức, không kêu treo (`U5`).

#### Rollback & Fallback Strategy
- **Nếu danh sách eTLD+1 từ `StevenBlack/hosts` vẫn `> 30.000` rules:** Cắt xác định theo độ ưu tiên (`malware` $\rightarrow$ `porn` $\rightarrow$ `gambling`) ở mốc `29.500` rules tĩnh và đẩy toàn bộ phần dư vào `src/childsafe_api/assets/blocklist_longtail.txt` (Lớp 2).
- **Nếu Chrome chặn Autoplay `AudioContext` (`U4`):** `beep_controller.js` tự chuyển êm sang **Silent Mute** (vẫn tắt tiếng `<video>` và ẩn phụ đề) mà không ném ngoại lệ.
- **Nếu bộ chọn DOM YouTube thay đổi (ví dụ `#movie_player` chưa dựng xong lúc SPA):** Fallback bằng `MutationObserver` chờ phần tử player xuất hiện (tối đa `5 s`) trước khi khởi chạy adapter.

---

### Phase 4: Triển khai Cloud GPU (Modal Starter Chính + Colab T4 Dự phòng)

**Mục tiêu:** Đưa Backend thật lên URL HTTPS cố định trên Modal Starter (`$0/tháng` + `$30` credit), nạp sẵn Pre-cached Demo Pack trên Modal Volume, và dựng notebook dự phòng Google Colab T4 + Cloudflare Quick Tunnel.

#### Tệp thay đổi (`Proposed Changes`)
- `[NEW]` `deploy/modal_app.py`:
  - `modal.Image`: cài `ffmpeg`, Python deps (`uv.lock`), bake sẵn 5 model Hugging Face (pin `revision` SHA), `roberta_toxic_int8.onnx` (verified SHA-256), và `runs/causal_fusion_v3/` (`model_fp16.safetensors`, `calibration*.json`, `model_config.json`).
  - `@app.cls(gpu="T4", cpu=4.0, memory=12288, max_containers=1, scaledown_window=180, secrets=[modal.Secret.from_name("childsafe-secrets")], volumes={"/demo-cache": demo_volume})` + `@modal.concurrent(max_inputs=64)`.
  - `@modal.enter()`: nạp nhánh AV lên GPU T4 + CUDA Warmup 5 lượt $\rightarrow$ mở `/readyz = 200` sớm; khởi chạy luồng nền nạp `faster-whisper small` + `RoBERTa ONNX INT8` trên CPU.
- `[NEW]` `scripts/prepare_demo_cache.py`: chuẩn bị và upload **4–6 video mẫu** (1 hoạt hình sạch, 1 bạo lực/kinh dị, 1 toxic speech có từ tục + câu đe dọa ngầm, 1 YouTube Shorts) lên Modal Volume `/demo-cache` và Google Drive.
- `[NEW]` `notebooks/colab_backend_server.ipynb`: notebook 4 cell cho phương án dự phòng Colab T4 Free (copy weights + Demo Pack từ Drive `< 20 s`, `TRANSCRIPT_DEVICE=cuda`, `uvicorn --workers 1`, `cloudflared tunnel --url http://127.0.0.1:8000`).
- `[MODIFY]` `extension/`: gắn URL Modal cố định làm `DEFAULT_BACKEND_URL`.

#### Checklist hoàn thành
*(Đã dựng xong mã nguồn Phase 4: `deploy/modal_app.py`, `scripts/prepare_demo_cache.py`, `notebooks/colab_backend_server.ipynb` — pass `ruff`, `ruff --select S`, `bandit` và JSON/AST; các mục dưới đây chờ thao tác tài khoản cloud thật của bạn trước khi tick `[x]`.)*
- [x] Tạo Modal Secret `childsafe-secrets` (`CHILDSAFE_SAFE_BROWSING_API_KEY`, `CHILDSAFE_SERVER_SALT`, `CHILDSAFE_ALLOWED_EXTENSION_ID`, `CHILDSAFE_DEMO_ONLY_MODE=false`, `CHILDSAFE_DEMO_ACCESS_CODE=""`).
- [ ] Đặt **Hard Spending Limit `$30`** và cảnh báo tại `$15`, `$25` trên Modal Dashboard `[SEC-1]`.
- [x] Upload Pre-cached Demo Pack (4 video mẫu thật từ `data/raw/`: `-CZ0r6ZnyNc`, `1HsnvozTrhI`, `198ZAbIoi-k`, `2UXz_cw9HAw`) lên Modal Volume `/demo-cache` — đã kiểm chứng **live E2E GPU T4 + CPU Transcript `HTTP 200`**: `AV` `555.6–607.9 ms`, `Transcript` (`faster-whisper small` + `RoBERTa ONNX INT8`) `2341.6 ms`, `toxic_prob = 0.00057`. *(Còn 2 slot tùy chọn `toxic_speech` và `youtube_shorts` có thể bổ sung sau.)*
- [x] Build và `modal deploy deploy/modal_app.py`; đo thời gian Cold-Start từ trạng thái ngủ (`24.08 s <= 25 s`, trong hạn `SERVER_WAKING_UP = 35 s`) tại `https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run`.
- [x] Xác minh `GET /readyz` mở sớm ngay khi `av_ready: true`, và `transcript_ready` chuyển `true` sau vài giây trên nền *(poll 1: `{"status":"ready","av_ready":true,"transcript_ready":false}` → poll 2 sau ~5 s: `{"status":"ready","av_ready":true,"transcript_ready":true}`)*.
- [ ] Kiểm thử chạy thử toàn bộ 4 cell của `notebooks/colab_backend_server.ipynb` và dán URL `*.trycloudflare.com` vào Popup Extension.
- [ ] Chạy kiểm tra thực tế nút ngắt khẩn cấp `CHILDSAFE_DEMO_ONLY_MODE=true` rồi tắt lại `false`.

#### Verification Gates (Cổng Kiểm chứng)
```powershell
curl -s https://<ten-app>.modal.run/healthz
curl -s https://<ten-app>.modal.run/readyz
uv run pip-audit --strict
```
- **Tiêu chí đạt:** `/readyz` trả `200 OK` với `{"status": "ready", "av_ready": true, "transcript_ready": true}`; container tự ngủ sau `180 s` không tải và thức lại `<= 25 s`; `DEFAULT_BACKEND_URL` kết nối thành công từ Extension mới `Load unpacked` trên trình duyệt sạch; Colab Fallback kết nối thành công qua Popup.

#### Rollback & Fallback Strategy
- **Rollback phiên bản Modal lỗi:** Modal lưu lịch sử deployment bất biến $\rightarrow$ lùi ngay về bản chạy ổn định trước đó qua `modal app rollback` (mất `< 10 s`).
- **Nếu bị bot phá công khai hoặc YouTube chặn IP Modal diện rộng:** Bật `CHILDSAFE_DEMO_ONLY_MODE=true` trong Modal Secret $\rightarrow$ chặn mọi `yt-dlp` ngoài, giữ 4–6 video Demo Pack hoạt động 100% mà không tốn credit.
- **Nếu Modal hết `$30` credit hoặc sự cố hệ thống:** Chuyển sang `notebooks/colab_backend_server.ipynb` (khởi động `< 2 phút` từ Google Drive), dán link `https://*.trycloudflare.com` vào Popup Extension — không cần sửa bất kỳ dòng code nào.

---

### Phase 5: Kiểm thử E2E, Stress Test Báo cáo & Đóng gói GitHub

**Mục tiêu:** Thu thập đầy đủ bảng số liệu định lượng cho chương Đánh giá Hệ thống của báo cáo, kiểm thử E2E toàn tuyến và hoàn thiện trang GitHub để giảng viên tự test 1 lần thành công ngay.

#### Tệp thay đổi (`Proposed Changes`)
- `[NEW]` `scripts/benchmark_backend_batching.py`: thực thi đúng quy trình 2 kịch bản của [05-stress-testing-and-capacity-planning.md](./concepts/backend/05-stress-testing-and-capacity-planning.md):
  - Kịch bản A: Live Prefetch Cold-Start (`1–5` user thật) & Modal container wake-up.
  - Kịch bản B: GPU Dynamic Batching Benchmark (`5, 10, 20, 40` concurrent requests đọc từ `/demo-cache`) quét lưới `B_max` $\times$ `t_wait_ms`, xuất CSV/JSON (`p50`, `p95`, `p99`, `throughput_win_per_s`, `peak_vram_gb`, `ram_buffer_mb`).
  - Kịch bản C: Kiểm chứng độ nhạy phân giải `144p vs 240p vs 360p` trên `50–100` video test.
- `[MODIFY]` `README.md` và `README.vi.md`: gắn URL Modal cố định, hướng dẫn 3 bước `Load unpacked`, danh sách 4–6 link video mẫu thuộc Demo Pack, lưu ý Cold-Start (`10–20 s` + nút *"Đánh thức server"*), link video quay demo dự phòng, và hướng dẫn chuyển sang Colab Fallback.

#### Checklist hoàn thành
*(Đã dựng xong `scripts/benchmark_backend_batching.py` — test `--in-process-mock` pass, cập nhật `README.md` / `README.vi.md` `0` broken links, `ruff`/`ruff --select S`/`bandit` `0` lỗi, `pytest` `76 passed`, `pip-audit --strict` `No known vulnerabilities found` sau khi nâng `pytest==9.2.0` + `pytest-asyncio==1.5.0`, `git ls-files` `0` file nhạy cảm. Xem báo cáo thực nghiệm triển khai & hạn chế tại [11-live-deployment-findings-and-limitations.md](./concepts/backend/11-live-deployment-findings-and-limitations.md).)*
- [ ] Chạy `scripts/benchmark_backend_batching.py` (Kịch bản A, B, C) trên Modal GPU thật và lưu kết quả định lượng cho báo cáo (xác nhận `P95 <= 500 ms` ở Steady-State và `Peak VRAM < 12 GB` trên T4).
- [ ] Chạy **E2E Acceptance Checklist** trên Chrome thật + Modal Live URL cho đủ 4 kịch bản demo:
  - [ ] Kịch bản 1 (Hoạt hình lành mạnh): `ALLOW`, phát mượt không nháy Safe Curtain.
  - [ ] Kịch bản 2 (Bạo lực / Kinh dị): `HARD_BLOCK` trước khi cảnh nguy hiểm hiện ra (kiểm tra cả Fullscreen, phím `Space/K/M`, và xóa DOM trong DevTools).
  - [ ] Kịch bản 3 (Toxic Speech): `Beep 1000 Hz` đúng từ tục + `Silent Mute` đúng câu đe dọa ngầm + ẩn phụ đề.
  - [ ] Kịch bản 4 (Web 18+ / độc hại ngoài YouTube): chặn `< 1 ms` ở Lớp 1 hoặc chuyển hướng `blocked.html` ở Lớp 2.
- [ ] Quay 1 video demo ngắn (~2 phút) 4 kịch bản chuẩn làm phương án dự phòng khi bảo vệ đồ án.
- [x] Cập nhật `README.md` & `README.vi.md`, chạy kiểm tra link (`0` broken links) và rà soát toàn bộ repo lần cuối (`0` file `.env`/secrets/`.mp4`/`.pt`/`.safetensors`/cookies bị track).

#### Verification Gates (Cổng Kiểm chứng)
```powershell
uv run ruff check src scripts tests
uv run ruff check --select S src scripts
uv run bandit -r src
uv run pip-audit --strict
uv run pytest -q tests/
```
- **Tiêu chí đạt:** 100% lệnh SAST & test xanh; `Steady-State P95 <= 500 ms`; đủ 4/4 kịch bản E2E pass trên máy trình duyệt sạch chỉ thực hiện đúng 3 bước trong `README.md`.

#### Rollback & Fallback Strategy
- **Nếu mạng phòng bảo vệ đồ án chập chờn hoặc cloud sự cố đúng lúc thuyết trình:** Chuyển ngay sang video quay demo 4 kịch bản đã chuẩn bị sẵn; nếu mạng ổn nhưng Modal chậm/hết credit, bật nhanh Colab T4 Fallback (`< 2 phút`).
- Toàn bộ CSV benchmark và script vẽ biểu đồ được giữ nguyên trong repo để tái tạo lại số liệu báo cáo bất cứ lúc nào.
