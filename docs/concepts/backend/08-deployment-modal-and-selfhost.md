---
doc_id: CONCEPT-BACK-008
title: "Kiến trúc Hạ tầng Triển khai GPU: Modal Starter Live MVP và Dự phòng Colab T4"
subtitle: "Chạy 100% mô hình trên GPU T4 của Modal cho bản demo GitHub, dự phòng Google Colab + Cloudflare Tunnel và hướng mở rộng tương lai"
version: "0.1.0"
status: draft
date: "2026-12-22"
language: vi
scope: "Thiết kế hạ tầng triển khai Backend API (src/childsafe_api/) theo hai phương án thực tế: Modal Starter (Chính) và Google Colab T4 + Cloudflare Tunnel (Dự phòng), cùng hướng mở rộng Redis + Multi-GPU"
related: "docs/concepts/backend/00-backend-architecture-overview.md, docs/concepts/backend/06-api-contract-and-code-blueprint.md, docs/concepts/client/01-extension-architecture-and-url-filter.md, docs/concepts/client/03-extension-ui-ux-and-beep-mechanism.md"
---

# Kiến trúc Hạ tầng Triển khai GPU: Modal Starter Live MVP và Dự phòng Colab T4

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + Deployment Reference |
| Đối tượng đọc | Giảng viên chấm đồ án, người test từ GitHub và nhóm triển khai hệ thống |
| Mục tiêu | Làm rõ cách đóng gói bản demo chạy trực tiếp qua URL cố định trên GPU Modal Starter, phương án dự phòng Colab T4 + Tunnel khi không có máy GPU riêng, và hướng mở rộng Redis về sau |
| Tham chiếu mô hình | `causal_fusion_v3` (`240p` / `426x240`, `history_len = 8`, `W = 2.0 s`, `N_CLIP = 4`) |

---

## 1. Kết luận thiết kế & Luồng sử dụng cho người test GitHub

Toàn bộ phần nặng về tính toán (tải luồng video `240p`, tách tiếng `16 kHz`, giải mã khung hình và suy luận 5 mô hình AI cùng `causal_fusion_v3` với `L = 8`) chạy **100% trên GPU T4 của Modal**. Chrome Extension chỉ là một gói nhẹ vài trăm KB, gắn sẵn đường dẫn HTTPS cố định `https://<ten-app>.modal.run`, gửi các tín hiệu thời gian nhẹ (`video_id`, `session_id`, `timestamp_sec`, `playback_rate`, `is_ad`, `audio_lang`) và nhận JSON kết quả (`ALLOW`, `SOFT_INTERVENTION`, `HARD_BLOCK`).

Nhờ tách bạch này, người test từ GitHub không cần máy tính có GPU NVIDIA, không cần cài Python hay Docker:

1. Chạy `git clone` repository về máy.
2. Mở `chrome://extensions`, bật *Developer mode* và chọn **Load unpacked** thư mục `extension/`.
3. *(Khuyên dùng nếu server vừa ngủ)* Mở Popup Extension và bấm **"Đánh thức server"** (`GET /readyz`) để đợi container T4 khởi động xong.
4. Mở YouTube và phát video: Extension tự kết nối tới `https://<ten-app>.modal.run` và bảo vệ màn hình theo thời gian thực.

---

## 2. So sánh 2 phương án triển khai thực tế của đồ án

Hệ thống giữ nguyên một bộ mã nguồn `src/childsafe_api/` (`STORE_BACKEND=memory`), không cần dựng cụm Docker GPU riêng trên máy cá nhân:

| Khía cạnh | Phương án A: Modal Starter (Chính — Demo GitHub) | Phương án B: Colab T4 + Cloudflare Tunnel (Dự phòng thực tế) |
|---|---|---|
| **Hạ tầng** | **Modal Starter** (`$0/tháng` + `$30` credit, GPU **T4 16 GB**, `4 vCPU`, `12 GB` RAM) | **Google Colab Free** (GPU **T4 16 GB**, `2 vCPU`, `~12.7 GB` RAM) |
| **Đường dẫn API** | HTTPS cố định `https://<ten-app>.modal.run` gắn sẵn trong Extension | HTTPS tạm thời `https://<slug>.trycloudflare.com` dán vào Popup |
| **Lưu trữ trạng thái** | `STORE_BACKEND=memory` trên **1 container** (`max_containers=1`) | `STORE_BACKEND=memory` trên tiến trình `uvicorn` (`workers=1`) |
| **Vòng đời** | Tự ngủ về `0` sau `180 s` rảnh để tiết kiệm credit | Chạy theo phiên Colab (tự ngắt khi rảnh `~90 phút`) |
| **Mục đích** | Giảng viên và người xem GitHub test trực tiếp bất cứ lúc nào | Dự phòng 0đ khi Modal hết credit/lỗi mà máy cá nhân không có GPU |

![Đối chiếu hạ tầng Modal Starter và Google Colab T4 + Cloudflare Tunnel](./assets/fig07_deployment_modal_vs_selfhost.png)

> [!IMPORTANT]
> Với `STORE_BACKEND=memory`, **bắt buộc khóa `max_containers=1`**. Nếu để Modal tự mở nhiều container T4 khi Extension gửi song song các request (`prepare`, `W_0..W_2`, `transcript`), các cửa sổ của cùng một video sẽ rơi vào những container khác nhau, làm mất lịch sử `ZSET` (`L = 8`), mất đệm `20–30 s` và tốn gấp nhiều lần credit.

---

## 3. Cấu hình tài nguyên & Tối ưu Cold-Start trên Modal

### 3.1 Phân bổ tài nguyên và tránh tranh chấp VRAM

Container Modal được khai báo tường minh cả GPU, CPU và RAM để `ffmpeg` (`240p`) và nhánh Transcript không bị thiếu tài nguyên mặc định:

- **`gpu="T4"` (16 GB VRAM):** Dành riêng cho nhánh Audio-Visual (`VideoMAE` + `SigLIP` + `AST` + `causal_fusion_v3`, FP16), giữ mức tiêu thụ quanh `2.5–4.0 GB` VRAM ở `B = 4–8`.
- **`cpu=4.0`, `memory=12288` (4 vCPU, 12 GB RAM):** Đủ cho `ffmpeg` giải mã `240p`, `Faster-Whisper` (`int8`) và `RoBERTa` chạy trên CPU, cùng bộ nhớ đệm `20–30 s` và `memory_store`. Chạy Transcript trên CPU giúp triệt tiêu nguy cơ `CUDA OOM` do PyTorch và CTranslate2 tranh chấp VRAM trên cùng thẻ T4.
- **`@modal.concurrent(max_inputs=64)` & `scaledown_window=180`:** Một container phục vụ đồng thời nhiều request bất đồng bộ và tự tắt sau `180 s` (3 phút) không có truy cập.

```python
@app.cls(
    image=childsafe_image,           # Bake sẵn weights VideoMAE, SigLIP, AST, Whisper, RoBERTa, causal_fusion_v3
    gpu="T4",
    cpu=4.0,
    memory=12288,
    max_containers=1,                # Khóa 1 container khi dùng STORE_BACKEND=memory
    scaledown_window=180,            # Tự ngủ sau 180 s rảnh
    secrets=[modal.Secret.from_name("childsafe-secrets")],
    volumes={"/demo-cache": demo_volume},
)
@modal.concurrent(max_inputs=64)
class ChildSafeServer:
    ...
```

### 3.2 Rút ngắn Cold-Start và xử lý trạng thái `SERVER_WAKING_UP`

Nếu container tải lại `~2.6–3.0 GB` trọng số từ Hugging Face mỗi lần thức dậy, thời gian chờ sẽ lên tới `45–90 s`, vượt quá `cold_start_timeout = 8 s` của Safe Curtain. Thiết kế xử lý bằng 3 lớp:

1. **Bake sẵn toàn bộ weights vào Modal Image** lúc build (hoặc gắn trên Modal Volume), kết hợp Memory Snapshot nếu môi trường hỗ trợ để kéo thời gian khởi động container xuống khoảng `10–20 s`.
2. **Nạp nhánh Audio-Visual trước, mở `/readyz` sớm:** Container nạp xong mô hình AV lên GPU T4 là chuyển `/readyz` sang `200 OK` (`{"status": "ready", "av_ready": true, "transcript_ready": false}`) để mở khóa màn hình chờ; `Faster-Whisper` và `RoBERTa` tiếp tục nạp trên CPU ở luồng nền (nếu nhận `/infer/transcript` trong lúc đang nạp sẽ trả `503` mã `TRANSCRIPT_WARMING_UP` để Extension retry nền mà không bật Safe Curtain).
3. **Bổ sung trạng thái `SERVER_WAKING_UP` (`<= 35 s`) và nút đánh thức:** Nếu người test mở thẳng YouTube khi server đang ngủ, Safe Curtain chuyển sang `SERVER_WAKING_UP` (chờ tối đa `35 s`) thay vì báo lỗi sau `8 s`. Trong Popup Extension (`popup.html`) có nút **"Đánh thức server"** gọi `GET /readyz` trước khi mở video. Sau khi container đã thức, mọi video mới vẫn dùng `cold_start_timeout = 8 s` và `steady_state_timeout = 3 s` như bình thường.

---

## 4. Đường lùi khi YouTube chặn IP cloud & Bảo vệ `$30` credit

### 4.1 Khi YouTube chặn IP datacenter của Modal (`YOUTUBE_BOT_BLOCKED`)

Các dải IP cloud công cộng thường bị YouTube chặn bằng thông báo *"Sign in to confirm you're not a bot"*, khiến `yt-dlp` không kéo được luồng `240p` hay âm thanh `16 kHz`. Hệ thống bố trí 3 lớp phòng thủ:

1. **Kiểm chứng client `yt-dlp`:** Thử nghiệm sớm trên Modal với client `android_vr` / `tv` và tùy chọn PO Token hoặc cookies test lưu trong Modal Secret.
2. **Pre-cached Demo Pack trên Modal Volume (`/demo-cache`):** Lưu sẵn **4–6 video mẫu** (ghi rõ danh sách link trong `README.md`) dưới dạng file đã chuẩn bị sẵn trên Modal Volume. Khi người test mở đúng các video mẫu này, server đọc thẳng từ `/demo-cache` mà không phụ thuộc `yt-dlp`, bảo đảm demo chạy thông suốt 100%. Mọi video YouTube khác vẫn đi qua `yt-dlp` bình thường.
3. **Tách mã lỗi `YOUTUBE_BOT_BLOCKED` khỏi `platform_age_restricted`:** Khi `yt-dlp` bị YouTube chặn bot, Backend trả riêng mã `YOUTUBE_BOT_BLOCKED` để Extension hiển thị thông báo hướng dẫn thử video mẫu trong Demo Pack hoặc chuyển sang phương án dự phòng Google Colab T4 + Cloudflare Tunnel, không gán nhầm thành `HARD_BLOCK` (`platform_age_restricted`).

### 4.2 Bảo vệ `$30` credit, chống phá Server và bảo vệ API Key

- **Modal Secrets:** Toàn bộ khóa nhạy cảm (Google Safe Browsing API Key, `DEMO_ACCESS_CODE` nếu bật) lưu trong Modal Secrets (`SecretStr`), tuyệt đối không đưa vào mã nguồn hay `extension/`.
- **Tiered Rate Limit & trần RAM cứng:** Áp Rate Limit theo chi phí từng endpoint trên IP thật (`/prepare` `6/phút`, `/infer/av` `45/phút`, `/url/check` `30/phút`), kết hợp `max_containers=1`, `scaledown_window=180` và trần bộ nhớ cứng (`memory_store < 80 MB`, `media_fetcher <= 256 MB`) chống OOM Kill.
- **Trần chi tiêu cứng `$30`:** Cấu hình Spending Limit cứng ở `$30` trên tài khoản Modal (kèm cảnh báo ở `$15` và `$25`). Với đơn giá khoảng `$0.65–$0.75/giờ` cho cấu hình T4 + 4 vCPU + 12 GB RAM, `$30` tương đương khoảng `40 giờ` GPU chạy liên tục.
- **Khóa dự phòng `DEMO_ACCESS_CODE` & Nút ngắt `DEMO_ONLY_MODE`:** Biến tùy chọn `DEMO_ACCESS_CODE` (header `X-Demo-Code`, mặc định tắt cho public demo) cho phép giới hạn truy cập khi cần; biến khẩn cấp `DEMO_ONLY_MODE=true` khóa Server chỉ phục vụ 4–6 video trong `/demo-cache` (0 lượt gọi `yt-dlp`) nếu bị bot phá diện rộng. Chi tiết đầy đủ 5 lớp phòng thủ `SEC-1..SEC-5` xem tại [10-security-anti-abuse-and-hardening.md](./10-security-anti-abuse-and-hardening.md).

### 4.3 Chuyển nhanh sang phương án dự phòng

Khi hết credit Modal hoặc cần debug trực tiếp trên notebook, người dùng chỉ cần mở Popup Extension và dán URL của **Google Colab T4 + Cloudflare Tunnel** (Mục 5). Việc tự host bằng Docker GPU được lược bỏ khỏi phạm vi thực thi của đồ án do không có máy chủ NVIDIA riêng để kiểm chứng; đường mở rộng lên Redis + Multi-GPU được tách riêng ở Mục 7.

---

## 5. Phương án Dự phòng 1: Google Colab T4 + Cloudflare Quick Tunnel

Vì máy tính cá nhân của người phát triển không có GPU rời phù hợp, **Google Colab T4 nối qua Cloudflare Quick Tunnel** là phương án dự phòng thực tế chính cho Modal Starter (tận dụng cùng T4 16 GB miễn phí và Google Drive 5TB đã lưu sẵn trọng số từ pipeline huấn luyện).

### 5.1 Luồng vận hành 4 bước

1. **Khởi chạy trên Colab:** Mở notebook triển khai trên Google Colab (`T4 16 GB`), copy trọng số từ Google Drive vào ổ cục bộ Colab (`< 20 s`) để không phải tải lại từ Hugging Face.
2. **Chạy Backend API nội bộ:** Khởi động `uvicorn childsafe_api.main:create_app --factory --host 127.0.0.1 --port 8000 --workers 1` với `STORE_BACKEND=memory`.
3. **Mở đường hầm HTTPS:** Chạy song song `cloudflared tunnel --url http://127.0.0.1:8000` để lấy URL tạm thời dạng `https://<random-slug>.trycloudflare.com`.
4. **Kết nối từ Extension:** Mở Popup Chrome Extension $\rightarrow$ dán URL `trycloudflare.com` vào ô **Backend URL** $\rightarrow$ bấm **"Lưu & Kiểm tra `/readyz`"** $\rightarrow$ mở YouTube sử dụng bình thường.

### 5.2 Bốn điểm yếu thực tế của Colab + Tunnel (`CF1–CF4`) & cách xử lý

| Mã | Mức độ | Điểm yếu của Colab + Cloudflare Tunnel | Hậu quả thực tế | Hướng xử lý gọn nhẹ |
|---|---|---|---|---|
| **CF1** | Blocker | **Colab Free chỉ cấp `2 vCPU` (thấp hơn `4 vCPU` của Modal) & IP Google Cloud vẫn có thể bị YouTube hỏi bot** | Chạy Whisper/RoBERTa trên CPU như Modal sẽ làm `2 vCPU` nghẽn với `ffmpeg 240p`; hoặc `yt-dlp` gặp lỗi `429/bot` | Bật `TRANSCRIPT_DEVICE=cuda` ngay trên T4 (`faster-whisper int8_float16, beam_size=1` + `RoBERTa FP16`, chỉ thêm `~1.5 GB` trên `16 GB` VRAM); mount sẵn **Pre-cached Demo Pack** (4–6 video mẫu) trên Google Drive |
| **CF2** | Major | **URL `*.trycloudflare.com` đổi mới mỗi lần bật lại & phiên rảnh tự ngắt sau `~90 phút`** | Extension giữ URL cũ sẽ báo mất kết nối (`Safe Curtain`) cho tới khi dán lại URL mới | Có ô **Backend URL** + nút **"Lưu & Kiểm tra `/readyz`"** ở Popup (đã cấp sẵn `https://*.trycloudflare.com/*` trong `host_permissions`), kèm keep-alive nhẹ khi đang demo |
| **CF3** | Major | **Mất `2–4 phút` tải lại `~2.6–3.0 GB` weights mỗi phiên Colab mới** | Tốn thời gian chờ trước khi demo hoặc bảo vệ đồ án | Lưu sẵn trọng số Hugging Face và `runs/causal_fusion_v3/` trên Google Drive để copy sang ổ cục bộ Colab trong `< 20 s` |
| **CF4** | Medium | **Giới hạn `100 s`/request của Cloudflare Quick Tunnel & link ngẫu nhiên không có lớp bảo vệ riêng** | Timeout nếu xử lý quá lâu hoặc người lạ gọi ké nếu lộ link trên màn hình | Các request `/infer/*` luôn trả `< 3 s` (dưới xa trần `100 s`); bật `DEMO_ACCESS_CODE` tùy chọn trong Popup khi cần khóa truy cập |

---

## 6. Bảng tổng hợp 7 điểm yếu hạ tầng Modal (`D1–D7`)

| Mã | Mức độ | Điểm yếu phát hiện trên Modal | Hậu quả thực tế nếu bỏ qua | Hướng vá / gia cố trong kiến trúc |
|---|---|---|---|---|
| **D1** | Blocker | **YouTube chặn IP datacenter của Modal** (`"Sign in to confirm you're not a bot"`) | Server-Fetch không kéo được `240p` lẫn tiếng `16 kHz`, bản Live Demo chết hoàn toàn | Thử client `android_vr`/`tv` + Secret; dựng **Pre-cached Demo Pack** (4–6 video mẫu) trên Modal Volume; tách mã lỗi `YOUTUBE_BOT_BLOCKED` khỏi `platform_age_restricted` |
| **D2** | Blocker | **Modal Autoscaling phá vỡ `STORE_BACKEND=memory` (Split-Brain)** | Extension bắn song song 5–6 request làm Modal mở nhiều container, mất lịch sử `ZSET` (`L = 8`), mất đệm và đốt credit nhanh gấp nhiều lần | Khóa cứng `max_containers=1`, bật `@modal.concurrent(max_inputs=64)` và `scaledown_window=180` |
| **D3** | Blocker | **Cold-Start `45–90 s` vượt ngưỡng `cold_start_timeout = 8 s`** | Người test mở thẳng YouTube khi server đang ngủ sẽ thấy báo lỗi sau `8 s` | Bake sẵn weights vào Modal Image; nạp AV trước mở `/readyz`, nạp Transcript ở nền; thêm trạng thái `SERVER_WAKING_UP (<= 35 s)` và nút *"Đánh thức server"* |
| **D4** | Major | **Public URL trên GitHub dễ bị spam đốt `$30` credit & lộ API Key** | Cháy sạch `$30` credit sau vài ngày chạy liên tục hoặc lộ Safe Browsing API Key | Lưu secrets trong Modal Secrets; bật Rate Limit `30–60 req/phút/IP`; đặt Spending Limit cứng `$30`; dự phòng `DEMO_ACCESS_CODE` |
| **D5** | Major | **Lệch chuẩn `144p` vs `240p` và tranh chấp VRAM T4 (16 GB)** | Hạ về `144p` làm giảm Recall trên chi tiết nhỏ; chạy chung PyTorch AV + Faster-Whisper trên T4 dễ gây `CUDA OOM` | Giữ cứng chuẩn `240p` (`426x240`) và `L = 8`; chạy `Faster-Whisper` (`int8`) + `RoBERTa` trên CPU, dành 100% T4 cho nhánh AV |
| **D6** | Major | **Thiếu CPU/RAM mặc định trên container Modal** | Chỉ khai báo `gpu="T4"` khiến `ffmpeg` + Transcript trên CPU chạy chậm `6–10 s` hoặc bị OOM Kill | Khai báo tường minh `gpu="T4", cpu=4.0, memory=12288` |
| **D7** | Medium | **Quyền `host_permissions` trong Chrome MV3 quá hẹp** | Đổi URL sang Cloudflare Tunnel hoặc Mock API `localhost` trong Popup bị Chrome chặn `fetch()` | Khai báo sẵn `https://*.modal.run/*`, `https://*.trycloudflare.com/*`, `http://localhost:*/*` và `http://127.0.0.1:*/*` trong `manifest.json` |

---

## 7. Hướng mở rộng Production trong tương lai (Future Scaling)

Trong phạm vi đồ án, hệ thống chạy hoàn toàn bằng `STORE_BACKEND=memory` trên 1 tiến trình/container (Modal hoặc Colab) để giữ chi phí 0đ. Tuy nhiên, mã nguồn `src/childsafe_api/` vẫn tách sẵn giao diện `StateStore` (`Protocol`) để sẵn sàng chuyển sang `STORE_BACKEND=redis` khi triển khai thương mại:

- **Tách Gateway khỏi GPU Worker:** Chạy nhiều bản sao FastAPI Gateway (`uvicorn --workers N`) phía trước cụm **Multi-GPU Workers** (`1 Process / 1 GPU`) và **Transcript CPU Pool**.
- **Redis dùng chung nguyên tử:** Toàn bộ `ZSET` lịch sử, bộ đếm Hysteresis (Lua Script) và Shared Verdict Cache (`av_v3:{source}:{video_id}:w2:{idx}`) chuyển sang Redis với `allkeys-lru`, cho phép mở rộng ngang không giới hạn số container mà không đổi giao thức phía Chrome Extension.
