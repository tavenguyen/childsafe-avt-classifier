---
doc_id: CONCEPT-CLIENT-000
title: "Ranh giới Client–Server và Tổng quan Kiến trúc Thin Extension"
subtitle: "Ba điểm cắt ranh giới, so sánh 4 phương án lấy media và lý do chốt Hướng 2 (Server-Fetch 240p/Audio)"
version: "0.1.0"
status: draft
date: "2026-12-22"
language: vi
scope: "Định nghĩa ranh giới trách nhiệm giữa Web Extension (Thin Client) và Backend API khi phục vụ mô hình causal_fusion_v3 theo Hướng 2"
related: "docs/concepts/backend/00-backend-architecture-overview.md, docs/concepts/client/01-extension-architecture-and-url-filter.md, docs/concepts/client/02-server-media-fetcher-and-hardening.md"
---

# Ranh giới Client–Server và Tổng quan Kiến trúc Thin Extension

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + Architecture Decision |
| Đối tượng đọc | Nhóm nghiên cứu, người phát triển Web Extension và Backend API |
| Mục tiêu | Chốt rõ việc nào đặt trên trình duyệt, việc nào đặt trên Server để tránh lỗi trình duyệt, bảo vệ bộ nhớ đệm và giữ độ trễ ổn định |
| Tài liệu liên quan | [00-backend-architecture-overview.md](../backend/00-backend-architecture-overview.md) · [01-extension-architecture-and-url-filter.md](./01-extension-architecture-and-url-filter.md) · [02-server-media-fetcher-and-hardening.md](./02-server-media-fetcher-and-hardening.md) |

---

## 1. Kết luận thiết kế

Hệ thống ChildSafe AVT chọn **Hướng 2: Thin Extension + Server-Fetch Gọn (`240p`/Audio Prefetch)** để phục vụ mô hình `causal_fusion_v3` ($W = 2.0\text{ s}$, $N_{\text{CLIP}} = 4$, `Macro PR-AUC = 0.9891`, `Macro F2 = 0.9530`).

Thay vì ép trình duyệt chụp khung hình từ thẻ `<video>` rồi nén gửi lên API, Extension chỉ đóng vai trò một lớp vỏ mỏng: chặn tên miền xấu ngay tại chỗ, gửi tín hiệu điều khiển siêu nhẹ (`source`, `video_id`, `session_id`, `timestamp_sec`, `playback_rate`, `is_ad`, `audio_lang`) và thi hành quyết định (`ALLOW`, `SOFT_INTERVENTION` hoặc `HARD_BLOCK`) thông qua Safe Curtain. Server tự lấy luồng hình `240p` và âm thanh gốc của YouTube bằng `media_fetcher.py`, kéo đệm theo đoạn `20–30 s` trong RAM để nuôi chung cả nhánh Audio-Visual (`2 s`) lẫn nhánh Transcript (`8 s` overlap `2 s`).

![Đối chiếu 4 mô hình ranh giới Client-Server và Hướng 2](./assets/fig01_client_server_boundary_server_fetch.png)

---

## 2. Ba điểm cắt ranh giới Client–Server

Thiết kế tách bạch trách nhiệm tại ba ranh giới cụ thể:

1. **Bộ lọc URL (hai lớp siêu mỏng):**
   - Lớp 1 nằm hoàn toàn trên trình duyệt bằng `declarativeNetRequest` (Chrome MV3). Nó dùng blocklist tĩnh chọn lọc từ `StevenBlack/hosts` (chỉ nhóm Adult, Gambling, Malware) nén về tên miền gốc eTLD+1 (`<= 30.000` rules) để chặn cứng trong `< 1 ms`.
   - Lớp 2 nằm trên Backend (`POST /api/v1/url/check`). Với tên miền lạ ngoài whitelist (`youtube.com`) và ngoài blocklist tĩnh, Background Service Worker chỉ gửi `hostname` (không gửi path hay query) lên Server để tra danh sách long-tail và gọi Google Safe Browsing (API Key nằm trên Server).
   - Hệ thống bỏ hẳn bước lọc từ khóa Metadata trên YouTube vì tiêu đề hoạt hình và nội dung Elsagate thường trùng từ khóa, dễ chặn nhầm.
2. **Luồng Media (Server tự tải thay vì Client chụp màn hình):**
   - Trình duyệt không đọc dữ liệu ảnh hay âm thanh từ thẻ `<video>` của YouTube, cũng không tạo thẻ `<video>` ẩn để tua trước.
   - Server dùng `yt_dlp.YoutubeDL` giữ sẵn trong RAM để lấy đường dẫn video-only `240p` (`426×240`) và audio-only (ưu tiên track gốc, không lấy track `dubbed`). Module `media_fetcher.py` kéo đệm từng đoạn `20–30 s`, giải mã RGB cuốn chiếu theo cửa sổ `2 s` và cắt âm thanh dùng chung cho Whisper.
   - Cách này loại bỏ hoàn toàn lệch pha hình–tiếng giữa Client và Server (`drift_ms`) và chặn luôn nguy cơ Client gửi khung hình giả làm hỏng bộ nhớ đệm dùng chung.
3. **Quyền giữ trạng thái (Client giữ giao diện, Server giữ ngữ cảnh AI):**
   - Client chỉ giữ những gì cần cho thao tác tức thời trên tab hiện tại: hàng đợi hành động (Action Queue), trạng thái Safe Curtain (`cold_start_timeout = 8 s`, `steady_state_timeout = 3 s`) và cache cục bộ `hostname` 10 phút trong `chrome.storage.session`.
   - Server giữ toàn bộ trạng thái suy luận và cache chia sẻ trên Redis: khóa kết quả `av_v3:{source}:{video_id}:w2:{window_idx}`, lịch sử vector $L$ cửa sổ theo `(session_id, video_id)`, bộ đếm Hysteresis và kết quả kiểm tra `hostname` (TTL `6–24 giờ`).

---

## 3. So sánh 4 phương án lấy dữ liệu media

Trước khi chốt Hướng 2, nhóm đối chiếu bốn cách tổ chức luồng lấy hình và tiếng từ YouTube:

| Phương án | Cách hoạt động | Ưu điểm | Nhược điểm chính | Quyết định |
|---|---|---|---|---|
| **1. Client-Capture thường** | Extension tạo `<video>` ẩn hoặc chụp trực tiếp bằng `<canvas>` rồi nén gửi lên API | Server không tốn băng thông tải video từ YouTube | Dính lỗi CORS/Tainted Canvas, không tua trước được trên thẻ đang phát (seek 16 lần gây giật), nặng băng thông upload và dễ lệch pha hình–tiếng | Loại |
| **2. Intercept MSE** | Chèn script chặn luồng Media Source Extensions trong trình duyệt để tự ghép buffer video/audio | Có thể lấy đúng dữ liệu đang nạp vào player mà không gọi `yt-dlp` | Cấu trúc luồng YouTube đổi thường xuyên, vướng giới hạn single-attachment của MSE, khó bảo trì trong phạm vi đồ án | Loại |
| **3. Lai Client hình + Server tiếng** | Client chụp khung hình gửi lên, Server tự tải luồng âm thanh bằng `yt-dlp` | Khởi động nhanh ở giây `0 s` bằng luồng chỉ có hình (Visual-only) | Phải xử lý song song hai nguồn thời gian nên dễ lệch pha (`drift_ms`); vẫn còn lỗ hổng Client giả mạo khung hình đầu độc Global Cache | Loại |
| **4. Hướng 2: Thin Extension + Server-Fetch (`240p`/Audio Prefetch)** | Extension chỉ gửi `video_id` và `timestamp_sec`; Server dùng `yt-dlp` lấy `240p` + audio gốc và kéo đệm `20–30 s` trong RAM | Không còn lỗi trình duyệt (Tainted Canvas, MSE), triệt tiêu lệch pha và giả mạo khung hình, dùng chung một lượt tải cho cả AV và Transcript | Phát sinh 6 rủi ro mới (`H1–H6`): phân giải tối thiểu, độ trễ khởi động `t = 0 s`, trần 30.000 rules MV3, DoS khuếch đại băng thông, RAM đệm/zombie `ffmpeg` và ngoại lệ YouTube | **Chốt** |

Lý do chọn Hướng 2 cho đồ án rất thực tế: số lượng phần phức tạp trên trình duyệt giảm mạnh, toàn bộ phần khó (xử lý codec, đồng bộ hình–tiếng, kiểm soát tính toàn vẹn dữ liệu đầu vào cho `causal_fusion_v3`) được gom vào đúng một module `media_fetcher.py` trên Backend. Đổi lại, 6 rủi ro mới của Hướng 2 đều có biện pháp xử lý gọn nhẹ và đo đạc được trong báo cáo (xem [02-server-media-fetcher-and-hardening.md](./02-server-media-fetcher-and-hardening.md)).

---

## 4. Phân công trách nhiệm Client và Server

| Hạng mục | Web Extension (Thin Client) | Backend API (FastAPI + Redis + Workers) |
|---|---|---|
| **Lọc URL** | Chặn cứng nhóm Adult/Gambling/Malware bằng `declarativeNetRequest` (`<= 30.000` rules); cache `hostname` 10 phút trong `chrome.storage.session` | Chạy `POST /api/v1/url/check` tra long-tail blocklist, gọi Google Safe Browsing (giấu API Key) và cache kết quả `6–24 h` trên Redis |
| **Phát hiện video** | `BaseVideoAdapter` và `YouTubeAdapter` theo dõi `/watch?v=` và `/shorts/`, phát hiện quảng cáo `.ad-showing`, debounce Seek `350 ms` | Kiểm tra `video_id` theo regex `^[A-Za-z0-9_-]{11}$`, tự ghép URL YouTube để chống SSRF |
| **Tải & giải mã media** | Không tải media, không chụp `<canvas>`, không xử lý codec | Gọi `POST /api/v1/video/prepare` sớm; `media_fetcher.py` kéo đệm `20–30 s` gồm `240p` nén (`~2–4 MB`) + PCM `16 kHz` (`~960 KB`), giải mã RGB cuốn chiếu từng `2 s` |
| **Suy luận & Cache** | Gửi `video_id`, `timestamp_sec`, `playback_rate`, `audio_lang`; gộp gửi đón đầu `W_0..W_4` | Gom Single-Flight bằng `asyncio.Future`; chạy GPU AV (`causal_fusion_v3`) và Transcript (Whisper + RoBERTa); cache theo khóa `av_v3:{source}:{video_id}:w2:{window_idx}` |
| **An toàn & UI** | Chạy Action Queue và Safe Curtain (`cold_start_timeout = 8 s`, `steady_state_timeout = 3 s`), chuyển hướng tab bằng `chrome.tabs.update` khi nhận `BLOCK` | Áp Temperature Scaling, Hysteresis, fallback `audio_valid = False` nếu lỗi âm thanh và ánh xạ lỗi `age_restricted` thành `HARD_BLOCK` |

---

## 5. Mục lục bộ tài liệu Client (`docs/concepts/client/`)

| STT | Tài liệu | Nội dung chính |
|---|---|---|
| 01 | [01-extension-architecture-and-url-filter.md](./01-extension-architecture-and-url-filter.md) | Bộ lọc URL 2 lớp trên Chrome MV3, giới hạn với trang 18+ mới mở, thiết kế `BaseVideoAdapter` / `YouTubeAdapter` và máy trạng thái Safe Curtain (`8 s` / `3 s`) |
| 02 | [02-server-media-fetcher-and-hardening.md](./02-server-media-fetcher-and-hardening.md) | Cơ chế `media_fetcher.py` (Single-Flight, đệm `20–30 s` nén `240p` + PCM `16 kHz`), phòng thủ Amplification DoS/SSRF và bảng tổng hợp 6 điểm yếu mới `H1–H6` |
| 03 | [03-extension-ui-ux-and-beep-mechanism.md](./03-extension-ui-ux-and-beep-mechanism.md) | Kiến trúc UI/UX (Shadow DOM trong `#movie_player`, `blocked.html`, `popup.html`, `Demo HUD`), cơ chế Beep `1000 Hz` bằng `rAF` + Web Audio API và 5 bẫy trình duyệt `U1–U5` |

Để xem cách Backend tiếp nhận tín hiệu, gom lô trên GPU và quản lý Redis sau ranh giới này, chuyển sang [00-backend-architecture-overview.md](../backend/00-backend-architecture-overview.md).
