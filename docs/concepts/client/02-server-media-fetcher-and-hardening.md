---
doc_id: CONCEPT-CLIENT-002
title: "Server Media Fetcher và Gia cố Hướng 2 (H1–H6)"
subtitle: "Thiết kế module media_fetcher.py gọn nhẹ, Single-Flight bằng asyncio.Future, phòng thủ DoS/SSRF và bảng 6 điểm yếu mới H1–H6"
version: "0.1.0"
status: draft
date: "2026-12-22"
language: vi
scope: "Cơ chế lấy và đệm media phía Backend trong Hướng 2, khóa Cache đa nền tảng gọn nhẹ và tổng hợp đầy đủ 6 điểm yếu mới phát sinh H1–H6"
related: "docs/concepts/client/00-client-server-boundary-and-overview.md, docs/concepts/client/01-extension-architecture-and-url-filter.md, docs/concepts/backend/00-backend-architecture-overview.md"
---

# Server Media Fetcher và Gia cố Hướng 2 (H1–H6)

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + Engineering Reference |
| Đối tượng đọc | Kỹ sư Backend API, người vận hành GPU Worker và người viết mục Rủi ro / Hạn chế trong báo cáo |
| Mục tiêu | Giải thích rõ cách một module `media_fetcher.py` gọn nhẹ cung cấp dữ liệu hình/tiếng đồng bộ cho cả AV lẫn Transcript mà không ngốn RAM, không dính lỗi DoS/SSRF và kiểm soát hết 6 rủi ro mới `H1–H6` |
| Tài liệu liên quan | [00-client-server-boundary-and-overview.md](./00-client-server-boundary-and-overview.md) · [01-extension-architecture-and-url-filter.md](./01-extension-architecture-and-url-filter.md) · [00-backend-architecture-overview.md](../backend/00-backend-architecture-overview.md) |

---

## 1. Kiến trúc gọn nhẹ của `media_fetcher.py`

Thay vì dựng một hệ thống abstraction lớn (chưa cần `BaseAudioProvider`, `canonical_id` hay cụm giám sát Prometheus ở quy mô đồ án), toàn bộ việc lấy và đệm media trên Backend được gói gọn trong **một module `media_fetcher.py`**.

![Cơ chế media_fetcher.py kéo đệm 20-30s và vòng đời tiến trình](./assets/fig03_server_media_prefetch_and_lifecycle.png)

### 1.1. Giữ `yt_dlp.YoutubeDL` persistent trong RAM

- Khi nhận `POST /api/v1/video/prepare` (bắn sớm từ `onCommitted` ở Extension), Backend dùng một thực thể `yt_dlp.YoutubeDL` khởi tạo sẵn trong RAM thay vì gọi CLI mới mỗi lần (tiết kiệm `0.5–0.8 s` chi phí khởi động tiến trình).
- Bộ chọn định dạng yêu cầu **video-only `240p` (`426×240`)** và **audio-only**, đồng thời ưu tiên track âm thanh gốc và bỏ qua track `dubbed` để tránh lệch ngôn ngữ khi đưa vào Whisper/AST (vá **`C6`**).
- Nếu `yt-dlp` ném lỗi giới hạn độ tuổi (`age_restricted`), `media_fetcher.py` **không** trả lỗi `503` (tránh làm màn che chờ vô ích) mà ánh xạ thẳng thành quyết định **`HARD_BLOCK (reason: "platform_age_restricted")`** để Extension chặn ngay (vá **`H6`**).
- Nếu video có cờ `is_live`, hệ thống trả trạng thái giới hạn Livestream vì không có đoạn `20–30 s` tương lai để kéo đệm.

### 1.2. Đệm đoạn `20–30 s` trong RAM và giải mã RGB cuốn chiếu

Nếu giữ toàn bộ `30 s` ảnh RGB đã giải mã trong RAM, mỗi video sẽ tốn khoảng `36 MB` (`100` người dùng song song sẽ ngốn `3.6 GB`). Module `media_fetcher.py` tránh việc này bằng cách chỉ lưu dạng gọn nhẹ với **TTL `60 s`**:

- **Audio PCM `16 kHz` (mono):** khoảng **`~960 KB`** cho một đoạn `30 s`, dùng cắt lát ngay cho cả cửa sổ AV (`2 s`) lẫn Transcript (`8 s`, overlap `2 s`).
- **Video nén `240p`:** khoảng **`~2–4 MB`** cho một đoạn `20–30 s` thay vì `36 MB` RGB thô (vá **`H5`**).
- Khi nhánh AV cần xử lý một cửa sổ `2 s`, `media_fetcher.py` mới giải mã RGB cuốn chiếu đúng `2 s` đó từ khối bytes nén trong RAM rồi giải phóng ngay sau khi chuyển sang GPU Worker.
- Nếu luồng âm thanh bị lỗi hoặc thiếu track audio hợp lệ, pipeline vẫn tiếp tục chạy nhưng gắn cờ **`audio_valid = False`** để mô hình `causal_fusion_v3` biết mà giảm phụ thuộc vào nhánh âm thanh thay vì làm sập cả request.

### 1.3. Single-Flight theo `(video_id, segment_idx)` bằng `asyncio.Future`

Khi người dùng mở video mới, Extension bắn đón đầu các cửa sổ `W_0..W_4` cùng lúc với `/infer/transcript`. Nếu xử lý độc lập, Server sẽ mở nhiều kết nối trùng nhau sang YouTube.

`media_fetcher.py` dùng một bảng khóa trong RAM ánh xạ **`(video_id, segment_idx) -> asyncio.Future`**:

- Request đầu tiên tạo `Future` và thực thi duy nhất một lượt `prepare` + tải đoạn đệm `0–30 s`.
- Mọi request còn lại của `W_0..W_4` và `/infer/transcript` cùng `await` chung `Future` đó rồi cắt lát ngay từ bộ đệm RAM.
- Cách này gom 15 cửa sổ AV (`15 × 2 s`) và các đoạn Transcript vào một lượt tải duy nhất, **giảm khoảng 15× số kết nối** ra ngoài tới YouTube (vá **`C4`**).

### 1.4. Chống Amplification DoS, SSRF và Zombie `ffmpeg`

Các chốt an toàn bắt buộc đặt trực tiếp tại cửa vào của `media_fetcher.py`:

- **Kiểm tra `video_id`, chống Argument Injection & SSRF:** chỉ chấp nhận mã khớp biểu thức chính quy **`^[A-Za-z0-9_-]{11}$`**, tuyệt đối không nhận URL do Client gửi lên và luôn ghép thành `https://www.youtube.com/watch?v={video_id}` (chống lỗi ID bắt đầu bằng dấu `-`, `CWE-88`). Mọi URL CDN do `yt-dlp` trả về đều qua kiểm tra `https`, đuôi `.googlevideo.com` và DNS `ipaddress.is_global` trước khi cấp cho `ffmpeg` (`-protocol_whitelist https,tls,tcp,crypto`, `shell=False`, `-t 30`, giới hạn `10 MB` — vá **`H4`** và **`SEC-3`**).
- **Trần tài nguyên, Negative Cache & `yt-dlp` Circuit Breaker:** mỗi `session_id` tối đa `1` active prefetch, toàn container tối đa `3` prefetch song song (`Semaphore(3)`) và trần RAM đệm `<= 256 MB` (LRU). Lưu Negative Cache (`300 s`) cho ID không tồn tại và kích hoạt Circuit Breaker tạm nghỉ `120 s` nếu gặp `3` lỗi bot/429 liên tiếp trong `60 s` (giữ `/demo-cache` luôn hoạt động — xem [10-security-anti-abuse-and-hardening.md](../backend/10-security-anti-abuse-and-hardening.md)).
- **Hủy sạch nhóm tiến trình cũ khi Seek:** khi Extension gửi mốc Seek mới (đã debounce `350 ms`), Backend tự gọi `os.killpg()` diệt sạch tiến trình `ffmpeg` cũ của phiên đó trước khi mở tác vụ mới, tránh rò rỉ CPU/RAM vì tiến trình mồ côi (vá **`H5`**).

### 1.5. Cache Key đa nền tảng gọn nhẹ

Khóa Redis cho kết quả suy luận được đặt đơn giản, đủ tách nền tảng mà không tạo thêm tầng trừu tượng:

- Kết quả cửa sổ AV: **`av_v3:{source}:{video_id}:w2:{window_idx}`**
- Đường dẫn luồng tạm (TTL ngắn): `media_url:{source}:{video_id}`
- Kết quả kiểm tra tên miền Lớp 2 (TTL `6–24 h`): `url_check:{hostname}`

---

## 2. Chốt độ phân giải `240p` và gợi ý thực nghiệm báo cáo

Hệ thống chốt mặc định luồng video **`240p` (`426×240`)** vì chiều cao `240 >= 224`, đưa thẳng về kích thước `224×224` của VideoMAE/SigLIP mà không phải phóng to (`upscale`) từ ảnh mờ `144p` (`256×144`). Với băng thông trung bình chỉ khoảng `80–150 KB/s`, `240p` cân bằng tốt giữa chi tiết khung hình và tốc độ kéo đệm `20–30 s`.

Để phần thực nghiệm trong báo cáo có số liệu chắc chắn, nhóm nên chạy một phép đo kiểm chứng độ nhạy phân giải **`144p` vs `240p` vs `360p`** trên khoảng **50–100 video test** (đặc biệt các mẫu có vật thể nhỏ như kim tiêm, máu mờ hoặc vũ khí ở xa) và so sánh `Macro PR-AUC`, `Recall` cùng thời gian kéo đệm.

---

## 3. Bảng tổng hợp 6 điểm yếu mới của Hướng 2 (`H1–H6`)

| Mã | Mức độ | Điểm yếu mới phát sinh | Nguyên nhân | Tác động thực tế | Cách xử lý đã chốt |
|---|---|---|---|---|---|
| **H1** | Blocker | Độ phân giải `144p` (`256×144`) nhỏ hơn đầu vào `224×224` | Tải luồng quá thấp để tiết kiệm băng thông | Phải upscale `1.56×`, mất chi tiết nhỏ của Elsagate/Violence, lệch phân phối so với dữ liệu huấn luyện `360p` | Chốt mặc định **`240p` (`426×240`)**; đo kiểm chứng thêm `144p/240p/360p` trên 50–100 video test |
| **H2** | Blocker | Độ trễ khởi động `t = 0 s` (Cold-Start) kéo dài `2.0–4.5 s` | Không còn đường chạy Visual-only bằng ảnh Client chụp sẵn | Dễ vượt ngưỡng `3 s` cũ gây báo lỗi kết nối giả và nhầm lẫn với cam kết `P95 <= 500 ms` | Giữ `yt_dlp.YoutubeDL` persistent trong RAM, bắn sớm `POST /api/v1/video/prepare` lúc `onCommitted` và tách **`cold_start_timeout = 8 s`** khỏi **`steady_state_timeout = 3 s`** |
| **H3** | Blocker | Vượt trần `30.000` rules tĩnh trên Chrome MV3 | Nhóm Adult/Gambling/Malware của `StevenBlack/hosts` vẫn dài `60.000–120.000` dòng | Lỗi nạp `declarativeNetRequest` hoặc phình gói Extension `15–30 MB` | Nén subdomain trùng về eTLD+1 (`||domain.com^`), giữ `<= 30.000` rules tĩnh; đẩy phần long-tail sang `POST /api/v1/url/check` |
| **H4** | Major | Amplification DoS, SSRF và rò rỉ đường dẫn URL | Client tự gửi URL/ID tự do hoặc gửi full URL có query/token lên `/url/check` | Cạn băng thông Server, dính YouTube `429` và lộ lịch sử duyệt web nhạy cảm | Chỉ nhận `video_id` khớp `^[A-Za-z0-9_-]{11}$`, tự ghép URL YouTube trên Server, tối đa `1 active prefetch / session`; `/url/check` chỉ nhận `hostname` |
| **H5** | Major | Phình RAM đệm RGB thô và tiến trình `ffmpeg` mồ côi | Giải mã sẵn 30 s RGB (`~36 MB/video`) và trẻ tua liên tiếp | `100` phiên ngốn `3.6 GB` RAM; hàng loạt `ffmpeg` cũ chạy song song ăn cạn CPU | Chỉ giữ audio PCM `16 kHz` (`~960 KB`) + video nén `240p` (`~2–4 MB`, TTL `60 s`), giải mã RGB cuốn chiếu từng `2 s`; debounce Seek `350 ms` và `kill()` `ffmpeg` cũ |
| **H6** | Medium | Ngoại lệ YouTube: Age-Restricted 18+, Shorts, Livestream | `yt-dlp` không cookie bị chặn trên video 18+; Shorts dùng URL `/shorts/`; Livestream thiếu tương lai | Video 18+ dễ trả nhầm `503` (màn che chờ mãi); Shorts không kích hoạt adapter | Ánh xạ lỗi `age_restricted` thành **`HARD_BLOCK (reason: "platform_age_restricted")`**; `YouTubeAdapter` hỗ trợ cả `/watch?v=` và `/shorts/`; ghi rõ giới hạn `is_live` |
