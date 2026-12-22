---
doc_id: CONCEPT-CLIENT-001
title: "Kiến trúc Web Extension: Bộ lọc URL 2 lớp và Thin Client"
subtitle: "Thiết kế Chrome Manifest V3, bộ điều hợp YouTubeAdapter và máy trạng thái Safe Curtain tách Cold-Start khỏi Steady-State"
version: "0.1.0"
status: draft
date: "2026-12-22"
language: vi
scope: "Chi tiết thành phần bên trong Web Extension theo Hướng 2: lọc URL 2 lớp, nhận diện ngữ cảnh phát YouTube và điều khiển màn che Fail-Closed"
related: "docs/concepts/client/00-client-server-boundary-and-overview.md, docs/concepts/client/02-server-media-fetcher-and-hardening.md, docs/concepts/backend/00-backend-architecture-overview.md"
---

# Kiến trúc Web Extension: Bộ lọc URL 2 lớp và Thin Client

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + Design Reference |
| Đối tượng đọc | Người triển khai Chrome Extension (Manifest V3) và viết chương Thiết kế Hệ thống |
| Mục tiêu | Mô tả rõ cách Extension lọc URL nhanh, gửi tín hiệu tối thiểu cho Server và che màn hình an toàn khi mạng hoặc bộ tải video phản hồi chậm |
| Tài liệu liên quan | [00-client-server-boundary-and-overview.md](./00-client-server-boundary-and-overview.md) · [02-server-media-fetcher-and-hardening.md](./02-server-media-fetcher-and-hardening.md) · [00-backend-architecture-overview.md](../backend/00-backend-architecture-overview.md) |

---

## 1. Tổng quan luồng trong Extension

Extension chạy trên nền Chrome Manifest V3 và chỉ làm ba việc chính:

1. Chặn tên miền xấu trước khi trang kịp tải (bộ lọc URL 2 lớp).
2. Phát hiện trang video YouTube, gọi sớm `POST /api/v1/video/prepare` rồi gửi tín hiệu thời gian nhẹ lên Backend qua `YouTubeAdapter`.
3. Nhận quyết định (`ALLOW`, `SOFT_INTERVENTION`, `HARD_BLOCK`) vào Action Queue và bật/tắt Safe Curtain theo đúng hai ngưỡng thời gian chờ (`8 s` và `3 s`).

![Kiến trúc Web Extension lọc URL 2 lớp và Thin Client](./assets/fig02_extension_url_filter_and_thin_client.png)

---

## 2. Bộ lọc URL 2 lớp trên Chrome Manifest V3

Trên YouTube, hệ thống **bỏ hẳn bộ lọc từ khóa Metadata** (tiêu đề, mô tả, thẻ tag) vì nhiều video hoạt hình vô hại dùng cùng nhóm từ khóa với nội dung Elsagate, dẫn đến chặn nhầm hàng loạt. Với phần duyệt web nói chung, bộ lọc được chia làm 2 lớp:

### Lớp 1: Blocklist tĩnh chọn lọc (`declarativeNetRequest`, `< 1 ms`)

- **Nguồn dữ liệu:** chỉ trích nhóm **Adult, Gambling và Malware** từ `StevenBlack/hosts`. Bỏ toàn bộ danh sách quảng cáo/tracker và không nhồi `OISD` bản đầy đủ để tránh phình gói cài đặt và chặn sai tài nguyên CDN hợp lệ.
- **Vá trần `30.000` rules của Chrome MV3 (`H3`):** dù đã bỏ quảng cáo, tổng số dòng `porn + gambling + malware` vẫn thường lên tới `60.000–120.000`, vượt mốc `GUARANTEED_MINIMUM_STATIC_RULES = 30.000` của Chrome. Khi đóng gói ruleset, toàn bộ subdomain trùng được nén về tên miền gốc **eTLD+1** theo cú pháp `||domain.com^` (một rule khớp mọi subdomain). Phần quy tắc tĩnh trên trình duyệt được giữ gọn trong ngưỡng `<= 30.000` rules; các tên miền dài đuôi (long-tail) còn dư được đẩy sang tra cứu trên Backend ở Lớp 2.
- **Hiệu năng:** `declarativeNetRequest` chặn ngay trong tầng mạng của trình duyệt với độ trễ `< 1 ms`, không đánh thức Service Worker và không gửi bất kỳ dữ liệu nào ra ngoài.

### Lớp 2: Proxy kiểm tra tên miền lạ trên Background Service Worker

Vì `declarativeNetRequest` chỉ xử lý luật tĩnh và không gọi được API bất đồng bộ, Lớp 2 chạy trên **Background Service Worker**:

1. Lắng nghe sự kiện `chrome.webNavigation.onCommitted` khi người dùng mở một trang ngoài whitelist (`youtube.com`) và chưa bị Lớp 1 chặn.
2. Kiểm tra cache cục bộ trong `chrome.storage.session` (TTL **10 phút**) để tránh hỏi lặp khi trẻ chuyển qua lại giữa các trang cùng tên miền.
3. Nếu chưa có cache, gửi duy nhất **`hostname`** (tuyệt đối không gửi path hay query string để bảo vệ quyền riêng tư và tránh lộ token/mã học sinh — vá **`H4`**) lên `POST /api/v1/url/check`.
4. Backend tra phần long-tail blocklist trong RAM/Redis (`< 0.1 ms`), sau đó gọi Google Safe Browsing (API Key nằm trong biến môi trường phía Server) và cache kết quả trên Redis trong **6–24 giờ**.
5. Nếu kết quả trả về `BLOCK`, Background Service Worker chuyển hướng tab sang trang cảnh báo cục bộ bằng `chrome.tabs.update`.

### Hạn chế (Limitations)

Google Safe Browsing tập trung phát hiện phishing và malware, không phân loại được các trang web 18+ mới mở chưa kịp vào danh sách blocklist. Trong phạm vi đồ án (YouTube-first), nhóm ghi nhận thẳng giới hạn này thay vì thêm bộ lọc từ khóa dễ gây báo động giả hoặc thu thập URL đầy đủ của người dùng.

---

## 3. Bộ điều hợp gọn `BaseVideoAdapter` và `YouTubeAdapter`

Để tách logic chung của vòng đời video khỏi chi tiết DOM của YouTube mà không thiết kế thừa lớp, Extension chỉ cần một lớp nền và một lớp kế thừa:

- **`BaseVideoAdapter`:** quản lý `session_id`, nhịp gửi sự kiện theo cửa sổ `2 s`, cơ chế debounce Seek, hàng đợi hành động (Action Queue) và giao tiếp với Safe Curtain.
- **`YouTubeAdapter`:** triển khai phần riêng của YouTube:
  - Hỗ trợ cả hai dạng URL **`/watch?v=<id>`** và **`/shorts/<id>`** (vá một phần **`H6`** về Shorts tỷ lệ dọc `9:16`).
  - Phát hiện quảng cáo qua class `.ad-showing` trên player: tạm dừng gửi phân loại trong lúc phát quảng cáo để tránh gán nhầm nhãn quảng cáo cho video chính.
  - **Debounce Seek `350 ms`:** khi trẻ kéo thanh tua liên tục, Extension chờ `350 ms` sau lần tua cuối rồi mới gửi mốc mới lên Backend, tránh làm Server khởi tạo liên tiếp tiến trình tải/giải mã thừa (vá **`H5`**).
  - Gửi kèm **`audio_lang`** (ngôn ngữ âm thanh đang chọn, nếu đọc được) và **`playback_rate`** để Backend chọn đúng luồng tiếng và tính chính xác mốc cửa sổ khi trẻ tua nhanh `1.5×`/`2×`.
  - **Bắn sớm `POST /api/v1/video/prepare` lúc `onCommitted`:** ngay khi trình duyệt bắt đầu điều hướng vào URL video YouTube (chưa cần chờ DOM và player tải xong), Extension gửi `{source: "youtube", video_id, session_id, audio_lang}` lên Backend để Server chạy `yt-dlp` song song với quá trình nạp trang của trình duyệt (giảm độ trễ cảm nhận ở giây `0 s` — vá **`H2`**).

  - **Look-ahead Scheduler & giao tiếp nội bộ (`background.js`):** Giữ tập `inFlightWindows` / `inFlightChunks` để không bắn trùng cửa sổ đang bay, tự dừng lập lịch khi vượt `video.duration` (xử lý gọn cả Shorts `< 16 s`), và nếu `/video/prepare` trả ngay `HARD_BLOCK` thì khóa luôn không gọi `/infer/av`. Toàn bộ lệnh `fetch()` sang Backend được gom tập trung về `background.js` (chỉ nhận message nội bộ có `sender.id === chrome.runtime.id` và hủy `AbortController` khi chuyển video SPA — xem `SEC-5` tại [10-security-anti-abuse-and-hardening.md](../backend/10-security-anti-abuse-and-hardening.md)).

Payload gửi định kỳ lên Backend chỉ gồm các trường nhẹ (`source`, `video_id`, `session_id`, `timestamp_sec`, `playback_rate`, `is_ad`, `audio_lang`), hoàn toàn không chứa ảnh hay âm thanh thô.

---

## 4. Máy trạng thái Safe Curtain (`cold_start_timeout` vs `steady_state_timeout`)

Do Hướng 2 bỏ đường chạy Visual-only từ ảnh chụp Client, một video mới chưa có trong cache phải chờ `yt-dlp` lấy URL (`1.2–3.5 s`) cộng thời gian giải mã `2 s` đầu (`~0.4 s`), tức khoảng `2.0–4.5 s`. Nếu giữ nguyên một mốc timeout chung `3 s` như kiến trúc cũ, mọi video mới đều sẽ báo lỗi kết nối giả.

Vì vậy, Safe Curtain tách rõ hai ngưỡng chờ (vá **`H2`**):

| Pha vận hành | Điều kiện áp dụng | Ngưỡng timeout | Kỳ vọng độ trễ thực tế | Hành vi khi vượt ngưỡng |
|---|---|---|---|---|
| **Server Waking Up** | Container GPU trên Modal vừa ngủ dậy sau `180 s` rảnh (`/readyz` chưa sẵn sàng) | **`waking_up_timeout = 35 s`** | `10–20 s` (nhờ bake sẵn weights vào Image) | Giữ màn che tạm dừng và nhắc người dùng thử lại hoặc kiểm tra trạng thái server trong Popup |
| **Cold-Start** | Giây `0 s` của video mới chưa có đệm hoặc cache (`Cache Miss`) khi server đã thức | **`cold_start_timeout = 8 s`** | `2.0–4.5 s` (đã giảm nhờ gọi sớm `/video/prepare`) | Giữ màn che tạm dừng và hiển thị trạng thái lỗi kết nối an toàn (Fail-Closed) |
| **Steady-State** | Các cửa sổ `W_1..W_T` khi video đang phát ổn định (đọc từ đệm RAM `20–30 s`) | **`steady_state_timeout = 3 s`** | **`P95 <= 500 ms`** | Đóng Safe Curtain để che hình/tắt tiếng theo hướng Fail-Closed cho tới khi Backend phản hồi |

Các chuyển trạng thái chính của Safe Curtain:

1. **`IDLE -> SERVER_WAKING_UP`:** mở video khi Backend Modal đang ngủ (nhận `503` từ `/readyz` hoặc quá trình khởi động container); kích hoạt bộ đếm tối đa `35 s` và giữ video tạm dừng sau màn che. Khi `/readyz` sẵn sàng, chuyển sang `BUFFERING_COLD_START`.
2. **`IDLE -> BUFFERING_COLD_START`:** mở video mới hoặc nhảy sang mốc `timestamp_sec` chưa có đệm khi server đã thức; kích hoạt bộ đếm `8 s` và giữ video tạm dừng sau màn che.
3. **`BUFFERING_COLD_START -> PLAYING_SAFE`:** nhận `ALLOW` cho cửa sổ đầu tiên; chuyển bộ đếm sang `steady_state_timeout = 3 s`.
4. **`PLAYING_SAFE -> SOFT_INTERVENTION`:** nhận cảnh báo ngôn từ/âm thanh nhẹ; giữ hình chạy bình thường và chèn tiếng bíp theo mốc từ (`word_timestamps`).
5. **`PLAYING_SAFE / BUFFERING_COLD_START -> HARD_BLOCK`:** nhận `HARD_BLOCK` từ mô hình `causal_fusion_v3` hoặc lý do `platform_age_restricted` từ Backend (vá **`H6`**); khóa màn hình và dừng phát hẳn. Lưu ý: nếu YouTube chặn IP cloud của Backend, server trả mã lỗi **`YOUTUBE_BOT_BLOCKED`** tách biệt hoàn toàn khỏi `platform_age_restricted` để không khóa oan `HARD_BLOCK` (Extension hiển thị thông báo chuyển sang video mẫu trong Demo Pack trên Modal Volume hoặc phương án dự phòng Colab T4 + Cloudflare Tunnel).
6. **`PLAYING_SAFE -> CURTAIN_LOCKED`:** mất phản hồi quá `3 s` hoặc lỗi mạng/5xx ở nhánh AV; che màn hình an toàn và thử gọi lại theo backoff. *(Riêng mã `TRANSCRIPT_WARMING_UP` lúc nhánh Transcript đang nạp nền không kích hoạt Safe Curtain, chỉ retry nền sau `2 s`.)*

> **Lưu ý quyền `host_permissions` và `"key"` trong `manifest.json`:** Khai báo sẵn `https://*.modal.run/*`, `https://*.trycloudflare.com/*`, `http://localhost:*/*` và `http://127.0.0.1:*/*` để người dùng có thể đổi URL Backend giữa Modal Starter, Colab Tunnel và Mock API cục bộ ngay trong Popup; đồng thời ghim trường `"key"` công khai trong `manifest.json` để mọi máy `Load unpacked` giữ chung 1 Extension ID cố định cho CORS của Modal.

Chi tiết cấu trúc Shadow DOM giữ nguyên màn che khi Fullscreen, các bề mặt giao diện (`popup.html`, `blocked.html`, `Demo HUD`) và quy trình đồng bộ chèn tiếng Beep xem tại [03-extension-ui-ux-and-beep-mechanism.md](./03-extension-ui-ux-and-beep-mechanism.md).
