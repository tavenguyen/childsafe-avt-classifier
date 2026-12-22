---
doc_id: CONCEPT-BACK-004
title: "Chính sách Phản ứng, Hiệu chuẩn theo Miền và An toàn Fail-Closed"
subtitle: "Temperature Scaling, SigLIP Domain Router, Hysteresis 2 ngưỡng, Word-level Beep và máy trạng thái Safe Curtain"
version: "0.1.0"
status: draft
date: "2026-12-19"
language: vi
scope: "Kiến thức nền tảng về Calibration, Fail-Open vs Fail-Closed, Retry Backoff/Jitter và áp dụng bảng tham số thực tế từ runs/causal_fusion_v3/calibration.json"
related: "docs/00-idea.md (mục 5.4, 5.7, 6), docs/concepts/backend/00-backend-architecture-overview.md, runs/causal_fusion_v3/calibration.json"
---

# Chính sách Phản ứng, Hiệu chuẩn theo Miền và An toàn Fail-Closed

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + Reference |
| Đối tượng đọc | Sinh viên nghiên cứu ML, kỹ sư Backend và Web Extension |
| Mục tiêu | Hiểu cách chuyển đổi logit thô từ `causal_fusion_v3` thành lệnh hành động an toàn (`ALLOW`, `SOFT_INTERVENTION`, `HARD_BLOCK`) và cách hệ thống giữ an toàn tuyệt đối khi mất kết nối mạng |
| Tài liệu liên quan | [00-idea.md](../../00-idea.md) · [calibration.json](../../../runs/causal_fusion_v3/calibration.json) |

---

## 1. Kết luận trước

Tầng Quyết định không so sánh trực tiếp điểm logit thô với một ngưỡng cố định `0.5`. Mỗi cửa sổ đầu ra từ `causal_fusion_v3` đi qua ba bước: hiệu chuẩn nhiệt độ (**Temperature Scaling**), chọn bộ ngưỡng theo miền nội dung (`animation` hoặc `live_action` qua **SigLIP Domain Router** khóa theo phiên) và lọc nhiễu bằng **Hysteresis 2 ngưỡng** ($\tau_{\text{med}}, \tau_{\text{high}}$). Ngoài ra, lỗi `age_restricted` từ `yt-dlp` được ánh xạ thẳng thành **`HARD_BLOCK (reason: "platform_age_restricted")`** mà không cần chạy GPU. Khi gặp sự cố mạng hoặc quá tải, Extension bắt buộc vận hành theo nguyên tắc **Fail-Closed** với 2 ngưỡng Safe Curtain tách biệt: **`cold_start_timeout = 8 s`** (giây `0 s` video mới chưa có cache, phải chờ `yt-dlp`) và **`steady_state_timeout = 3 s`** (khi đang phát, đọc từ đệm `20–30 s` trên RAM).

![Chính sách phản ứng phân cấp Hysteresis và máy trạng thái Fail-Closed](./assets/fig05_tiered_policy_and_fail_closed.png)

---

## 2. Kiến thức nền tảng về Hiệu chuẩn và Chịu lỗi

### 2.1 Fail-Open và Fail-Closed

Trong thiết kế hệ thống phân tán, khi máy chủ gặp lỗi hoặc mạng gián đoạn, ứng dụng phải chọn một trong hai triết lý xử lý mặc định:

- **Fail-Open (Mở khi lỗi):** Khi dịch vụ kiểm tra không phản hồi, cho phép người dùng đi tiếp bình thường. Cách này phù hợp với các tính năng ít rủi ro như hệ thống gợi ý sản phẩm hoặc bộ lọc quảng cáo.
- **Fail-Closed (Đóng khi lỗi):** Khi dịch vụ kiểm tra không phản hồi, khóa quyền truy cập hoặc tạm dừng nội dung cho tới khi xác minh lại được.

Với hệ thống bảo vệ trẻ em khỏi nội dung bạo lực, kinh dị và 18+, **Fail-Closed là nguyên tắc bắt buộc**. Việc bật màn che tạm thời có thể làm gián đoạn trải nghiệm xem vài giây, nhưng để lọt một cảnh bạo lực hoặc nhạy cảm trước mắt trẻ gây tổn hại nghiêm trọng hơn nhiều.

### 2.2 Timeout, Retry với Exponential Backoff và Jitter

Khi Extension gọi API bị lỗi `503`, `504` hoặc đứt mạng, việc gửi lại ngay lập tức trong vòng lặp chặt (`retry` mỗi `50 ms`) sẽ tạo ra **Retry Storm**: hàng nghìn trình duyệt cùng lúc dội lại yêu cầu vào một Server đang quá tải, khiến Server không bao giờ hồi phục được.

Quy tắc gửi lại chuẩn gồm ba tham số:

1. **Timeout cứng:** Mỗi request AV đặt hạn chờ ngắn (ví dụ `1.5–2.0 s`), không chờ treo vô hạn.
2. **Exponential Backoff:** Tăng thời gian nghỉ theo lũy thừa sau mỗi lần thất bại (ví dụ `0.5 s -> 1.0 s -> 2.0 s`, chặn trần ở `5.0 s`).
3. **Jitter (Nhiễu ngẫu nhiên):** Cộng thêm một khoảng trễ ngẫu nhiên nhỏ (ví dụ $\pm 20\%$) để các trình duyệt không gọi lại vào đúng cùng một mili-giây.

### 2.3 Temperature Scaling và Hysteresis 2 ngưỡng

Đầu ra của mạng nơ-ron trước Sigmoid gọi là **logit** ($z$). Mạng học sâu thường mắc bệnh quá tự tin (*overconfidence*), đẩy xác suất dồn sát `0` hoặc `1`. **Temperature Scaling** chia logit cho một hệ số dương $T_c$ (học trên tập validation) trước khi qua hàm Sigmoid:

$$p_c = \sigma\!\left(\frac{z_c}{T_c}\right) = \frac{1}{1 + e^{-z_c / T_c}}$$

Phép chia này không làm thay đổi thứ tự xếp hạng PR-AUC nhưng đưa xác suất $p_c$ về đúng tỷ lệ tin cậy thực tế giữa ba nhãn. Sau đó, thay vì dùng một ngưỡng đơn dễ dính báo động giả ở các khung hình chuyển cảnh đột ngột, hệ thống dùng **Hysteresis 2 ngưỡng**:

- **Ngưỡng cao ($\tau_{\text{high}}$):** Chặn ngay lập tức chỉ với 1 cửa sổ vượt ngưỡng.
- **Ngưỡng trung bình ($\tau_{\text{med}}$):** Yêu cầu **2 cửa sổ liên tiếp** ($w$ và $w + 1$) cùng vượt $\tau_{\text{med}}$ mới kích hoạt `HARD_BLOCK`, loại bỏ các gai nhiễu đơn lẻ kéo dài 1 cửa sổ `2 s`.

---

## 3. Tham số hiệu chuẩn thực tế của `causal_fusion_v3`

Bảng dưới đây trích nguyên trạng từ [runs/causal_fusion_v3/calibration.json](../../../runs/causal_fusion_v3/calibration.json) (`max_fpr = 0.10`, `q_med = 0.97`, `q_high = 0.995`, `domain_calibration = true`):

| Nhãn | Temperature $T$ | Miền (`domain`) | $\tau$ (video-level) | $\tau_{\text{med}}$ (2 cửa sổ) | $\tau_{\text{high}}$ (chặn ngay) |
|---|---|---|---|---|---|
| `violence` | `0.8185` | `animation` | `0.62` | `0.3100` | `0.6578` |
| `violence` | `0.8185` | `live_action` | `0.62` | `0.3100` | `0.6578` |
| `disturbing` | `0.5168` | `animation` | `0.08` | `0.1000` | `0.1000` |
| `disturbing` | `0.5168` | `live_action` | `0.18` | `0.1009` | `0.8077` |
| `nsfw` | `0.2675` | `animation` | `0.88` | `0.4400` | `0.8800` |
| `nsfw` | `0.2675` | `live_action` | `0.88` | `0.4400` | `0.8800` |

### 3.1 Cách xác định miền `animation` vs `live_action` và xử lý vách đá ngưỡng `8×`

Khi Extension gửi một video YouTube mới lên, Backend chưa biết trước đó là hoạt hình hay video người thật. Giải pháp chi phí gần bằng `0 ms` là tận dụng ngay vector đặc trưng tĩnh `v_stat` (`768` chiều) vừa trích xuất từ **SigLIP**:

1. Lúc khởi động Server (`lifespan`), tính sẵn và đóng băng 2 vector text embedding chuẩn hóa của SigLIP cho hai mô tả cố định: *"a 2D or 3D animated cartoon frame"* (`e_anim`) và *"a real-life live-action camera video"* (`e_live`).
2. Với mỗi cửa sổ đến, chỉ cần tính 2 tích vô hướng $\langle v_{\text{stat}}, e_{\text{anim}} \rangle$ và $\langle v_{\text{stat}}, e_{\text{live}} \rangle$ (tốn dưới `0.1 ms`, không chạy thêm mô hình nào).

**Gia cố Điểm yếu #7 (Vách đá ngưỡng `8×`):** Trong bảng trên, `tau_high` của nhãn `disturbing` ở miền `animation` (`0.10`) thấp hơn hơn 8 lần so với `live_action` (`0.8077`). Nếu phân miền độc lập từng cửa sổ, chỉ một đoạn intro hoạt hình 2 giây trong vlog người thật sẽ lật nhầm miền sang `animation` và gây chặn oan ngay ở xác suất `0.15`. Vì vậy, Backend **khóa miền theo trung bình trượt (EMA) hoặc bỏ phiếu đa số cấp phiên** trên $K$ cửa sổ đầu (mặc định $K = 3$), và chỉ cho phép đổi miền khi chênh lệch độ tin cậy vượt biên ổn định. Đồng thời, trong giai đoạn chạy thử nghiệm online, cần hiệu chỉnh riêng ngưỡng `tau_high` của `disturbing (animation)` ở cấp cửa sổ đơn lẻ để tránh quá nhạy so với đánh giá Top-K cấp video.

---

## 4. Chính sách phản ứng phân cấp và xử lý ngoại lệ YouTube

### 4.1 Ba mức phản hồi (`Tiered Action Policy`)

| Mức hành động | Điều kiện kích hoạt | Dữ liệu trả về cho Extension | Hành vi trên trình duyệt |
|---|---|---|---|
| `ALLOW` | Cả 3 nhãn AV dưới ngưỡng và không có đoạn `Toxic Speech` | `action: "ALLOW"`, `probs` | Phát bình thường |
| `SOFT_INTERVENTION` | 3 nhãn AV đều an toàn; **chỉ** nhánh Transcript phát hiện `Toxic Speech` | `action: "SOFT_INTERVENTION"`, `beep_spans: [{start_sec, end_sec, mode: "beep" \| "silent_mute", word}]` | Giữ nguyên hình ảnh, tắt tiếng hoặc chèn tiếng Beep (`mode: "beep"`) / tắt tiếng êm cả câu (`mode: "silent_mute"`, `DD-16`) và che phụ đề đúng khoảng `[start_sec - pad, end_sec + pad]` |
| `HARD_BLOCK` | Bất kỳ nhãn nào trong `violence`, `disturbing`, `nsfw` vượt $\tau_{\text{high}}$ (1 cửa sổ) hoặc vượt $\tau_{\text{med}}$ (2 cửa sổ liên tiếp), **hoặc** `yt-dlp` báo `age_restricted` | `action: "HARD_BLOCK"`, `triggered_label` (hoặc `reason: "platform_age_restricted"`), `probs` | Khóa cứng trình phát trước khi con trỏ chạm mốc vi phạm; không làm mờ tạm rồi cho phát tiếp (tránh rò rỉ biên thời gian) |

### 4.2 Quy trình máy trạng thái Safe Curtain (Fail-Closed)

1. **Đánh thức container (`SERVER_WAKING_UP`, `waking_up_timeout = 35 s` — theo Tài liệu `08`):** Nếu container Modal vừa ngủ sau `180 s` rảnh (`/readyz` trả `503`), Extension giữ màn che tạm dừng tối đa `35 s` với thông báo *"Đang đánh thức máy chủ GPU..."* thay vì báo lỗi sau `8 s`. Ngay khi `/readyz` trả `200` (`av_ready: true`), chuyển sang `SAFE_START`. Lưu ý: nếu nhánh Transcript còn đang nạp nền (`TRANSCRIPT_WARMING_UP`), Extension chỉ retry nền sau `2 s` và **không** bật Safe Curtain.
2. **Khởi động (`SAFE_START` tại `t = 0 s`, `cold_start_timeout = 8 s`):** Extension bắn sớm `POST /api/v1/video/prepare` lúc `onCommitted`, tạm dừng video và giữ ảnh thu nhỏ kèm lớp phủ kiểm tra trong lúc chờ cửa sổ đầu tiên $W_0$. Nếu video đã warm/cache (hoặc nằm trong `/demo-cache`), $W_0$ trả về nhanh (`~300 ms`); nếu là video mới phải chờ `yt-dlp` + kéo đoạn đệm đầu tiên, cho phép chờ tới **`cold_start_timeout = 8 s`**. Nếu `yt-dlp` báo `age_restricted`, chuyển thẳng sang `HARD_BLOCK (reason: "platform_age_restricted")`; nếu bị YouTube chặn IP bot, trả riêng `YOUTUBE_BOT_BLOCKED` để không khóa oan `HARD_BLOCK`.
3. **Đang phát (`PLAYING_LOOKAHEAD`):** Gửi tín hiệu đón đầu trước con trỏ phát `5–10 s` (Backend đọc từ đệm `20–30 s` trên RAM, $P_{95} \le 500\text{ ms}$).
4. **Mất phản hồi dưới `3 s` (`steady_state_timeout`):** Nếu API chậm hoặc trả `503`/`504` nhưng hàng đợi Look-ahead vẫn còn các cửa sổ đã duyệt an toàn phía trước con trỏ phát, video tiếp tục chạy bình thường trong lúc Extension chạy Retry (Exponential Backoff + Jitter).
5. **Mất phản hồi vượt ngưỡng (`>= 3 s` steady-state, `>= 8 s` cold-start hoặc `>= 35 s` waking-up) hoặc cạn vùng đệm an toàn (`SAFE_CURTAIN`):** Tự động tạm dừng, phủ lớp mờ (`backdrop-filter: blur`), tắt tiếng và hiện thông báo *"Đang kết nối lại máy chủ kiểm tra an toàn..."*. Ngay khi API trả `200 OK` trở lại, gỡ màn che và tiếp tục phát mà không cần tải lại trang.
6. **Tua video (`Seek / Scrub`, debounce `350 ms`):** Sau khi người dùng ngừng kéo thanh thời gian `350 ms`, bật `SAFE_CURTAIN`, gửi lệnh xóa hàng đợi phiên (`is_seek = true`; Backend tự `kill()` `ffmpeg` cũ của phiên nếu đang prefetch dở), chờ cửa sổ đầu tiên tại vị trí mới rồi mở khóa lại.

### 4.3 Ba ngoại lệ thực tế trên YouTube cần xử lý đồng bộ (Vá Điểm yếu #7)

- **Chồng lấn cửa sổ Transcript:** Cắt audio thành các đoạn `8.0 s` với bước trượt `6.0 s` (chồng lấn `2.0 s`) để không cắt đôi từ thô tục ở biên cửa sổ, rồi khử trùng `beep_spans` theo mốc trung điểm của từng từ.
- **Cô lập quảng cáo YouTube:** Quảng cáo phát chung trong thẻ `<video>` của video chính khi URL vẫn giữ `video_id` cũ. Extension kiểm tra trạng thái quảng cáo (`.ad-showing`) để gắn cờ `is_ad = true`; Backend tuyệt đối không ghi kết quả của khung hình quảng cáo vào Shared Cache của `video_id` chính.
- **Thích ứng tốc độ phát (`playback_rate`):** Khi người xem chỉnh tốc độ `1.5x` hoặc `2.0x`, thời gian thực cho mỗi cửa sổ `2.0 s` co lại còn `1.33 s` hoặc `1.0 s`. Extension gửi kèm `playback_rate` và tự động mở rộng khoảng nhìn trước (ví dụ lên `12–15 s` nội dung) để giữ nguyên biên độ thời gian thực `5–7 s` cho Backend suy luận.
