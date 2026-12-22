---
doc_id: CONCEPT-CLIENT-003
title: "Kiến trúc UI/UX Extension và Cơ chế Chèn Tiếng Beep"
subtitle: "Shadow DOM trong #movie_player, 4 bề mặt giao diện, đồng bộ rAF 16.6 ms với Web Audio API và 5 bẫy trình duyệt"
version: "0.1.0"
status: draft
date: "2026-12-22"
language: vi
scope: "Thiết kế giao diện người dùng (UI/UX) cho Chrome Extension Manifest V3, chống thoát Fullscreen và cơ chế thi hành Soft Intervention (Beep + che phụ đề)"
related: "docs/concepts/client/00-client-server-boundary-and-overview.md, docs/concepts/client/01-extension-architecture-and-url-filter.md, docs/concepts/backend/06-api-contract-and-code-blueprint.md"
---

# Kiến trúc UI/UX Extension và Cơ chế Chèn Tiếng Beep

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + UI/UX Design Reference |
| Đối tượng đọc | Người triển khai Chrome Extension (Phase 3) và viết chương Thiết kế Giao diện trong báo cáo |
| Mục tiêu | Chốt cách tổ chức 4 bề mặt giao diện an toàn cho trẻ em, cách giữ màn che khi bấm Fullscreen và quy trình đồng bộ âm thanh tiếng Beep không gây tiếng nổ hay trễ nhịp |
| Tài liệu liên quan | [00-client-server-boundary-and-overview.md](./00-client-server-boundary-and-overview.md) · [01-extension-architecture-and-url-filter.md](./01-extension-architecture-and-url-filter.md) · [06-api-contract-and-code-blueprint.md](../backend/06-api-contract-and-code-blueprint.md) |

---

## 1. Kết luận thiết kế

Giao diện của Chrome Extension giữ nguyên tắc tối giản và không thể bị trang web phá vỡ:

1. **Lớp phủ YouTube bọc trong Shadow DOM và gắn bên trong `#movie_player` (hoặc `#shorts-player`):** Cô lập hoàn toàn CSS của Extension khỏi giao diện sáng/tối của YouTube và giữ nguyên màn che ngay cả khi trẻ phóng to toàn màn hình (Fullscreen).
2. **Bốn bề mặt giao diện rõ ràng:** In-page Overlay (`Safe Curtain`, `Hard Block`, và `Demo HUD` mặc định tắt), trang cảnh báo độc lập `blocked.html` (chống XSS bằng `textContent`), và cửa sổ `popup.html`.
3. **Cơ chế Beep (`Soft Intervention`) đồng bộ 3 kênh ở tần số `60 Hz`:** Nới biên $\pm 0.15\text{ s}$ và gộp các `beep_spans` gần nhau, dùng `requestAnimationFrame` (`~16.6 ms`) để đồng bộ tắt tiếng `<video>`, phát sóng sin `1000 Hz` qua Web Audio API (có fade-in/out `15 ms` chống tiếng nổ) và ẩn hộp phụ đề `.ytp-caption-window-container`.

![Kiến trúc UI/UX Extension Shadow DOM và cơ chế chèn tiếng Beep](./assets/fig04_extension_ui_shadowdom_and_beep_pipeline.png)

---

## 2. Kiến trúc bốn bề mặt giao diện (UI Surfaces)

### 2.1 In-Page Overlay trên YouTube (Shadow DOM)

Thay vì chèn thẻ `<div>` thông thường vào `document.body`, Extension tạo một phần tử host gắn trực tiếp làm con của `#movie_player` (trên `/watch`) hoặc `#shorts-player` (trên `/shorts`), sau đó mở **`attachShadow({ mode: "closed" })`** (chặn script trang web đọc `host.shadowRoot` để phá màn che — `SEC-5`):

- **Chống thoát Fullscreen (`U1`):** Khi người dùng bấm `F` hoặc nút toàn màn hình, Chrome đưa phần tử `#movie_player` lên tầng trên cùng (Top Layer). Mọi thẻ nằm ngoài `#movie_player` (như con trực tiếp của `document.body`) đều bị che khuất phía dưới. Đặt Shadow DOM bên trong `#movie_player` đảm bảo `Safe Curtain` và `Hard Block` luôn phủ kín khung hình ở cả chế độ thường lẫn toàn màn hình.
- **Chống xung đột CSS:** Toàn bộ style đặt trong Shadow DOM nên các bản cập nhật giao diện của YouTube không làm lệch bố cục nút bấm hay chữ thông báo.

Bên trong Shadow DOM có ba chế độ hiển thị tương ứng với trạng thái máy:

| Chế độ | Khi nào hiện | Thiết kế giao diện & hành vi |
|---|---|---|
| **Safe Start / Safe Curtain** | Đang chờ container Modal ngủ dậy (`SERVER_WAKING_UP <= 35 s`), chờ `W_0` ở giây `0 s` (`cold_start_timeout = 8 s`) hoặc mất phản hồi Backend `>= 3 s` (`steady_state_timeout = 3 s`) | Phủ `backdrop-filter: blur(22px) brightness(0.65)`, biểu tượng khiên dịu mắt và dòng chữ ngắn (*"Đang đánh thức máy chủ GPU..."*, *"Đang kiểm tra độ an toàn video..."* hoặc *"Đang kết nối lại máy chủ an toàn..."*). Tự động biến mất ngay khi nhận `200 OK` an toàn. |
| **Hard Block** | Dính bất kỳ nhãn nặng nào (`Violence`, `Disturbing`, `NSFW`) hoặc `platform_age_restricted` | Nền tối mờ đục che kín 100% khung hình (không để lọt ảnh phản cảm), hiển thị lý do chặn rõ ràng kèm một nút lớn *"Quay về Trang chủ YouTube"*. |
| **Demo HUD** *(mặc định TẮT)* | Người thuyết trình bật công tắc trong Popup khi bảo vệ đồ án | Thẻ nổi bán trong suốt ở góc trên bên phải của player, hiển thị realtime xác suất 4 nhãn, miền (`animation` / `live_action`), trạng thái `Cache Hit/Miss` và độ trễ `ms`. Mặc định tắt để trẻ nhỏ không bị rối mắt. |

### 2.2 Trang cảnh báo độc lập (`blocked.html`)

Khi Lớp 1 (`declarativeNetRequest`) hoặc Lớp 2 (`chrome.tabs.update` sau `POST /api/v1/url/check`) chặn một trang web xấu bên ngoài YouTube, trình duyệt chuyển hướng sang tệp `blocked.html` đóng gói sẵn trong Extension. Trang này đọc tên miền và lý do chặn từ URL parameter và gán qua thuộc tính `textContent` (không dùng `innerHTML` để tránh lỗ hổng XSS).

### 2.3 Cửa sổ điều khiển (`popup.html`)

Popup ở góc thanh công cụ Chrome giữ gọn bốn nhóm thao tác:

1. Công tắc bật/tắt chế độ bảo vệ.
2. Đèn trạng thái Backend lấy từ `GET /readyz` (Xanh: sẵn sàng, Vàng: đang khởi động/Warmup `503`, Đỏ: mất kết nối) kèm nút **"Đánh thức server"** gọi `GET /readyz` trước khi mở YouTube (hữu ích khi container Modal vừa ngủ sau `180 s` rảnh).
3. Ô cấu hình URL Backend (mặc định `https://<ten-app>.modal.run`; có hàm `validateBackendUrl` chỉ cho phép `https://*.modal.run`, `https://*.trycloudflare.com` cho Colab dự phòng, hoặc `http://localhost:<port>` / `http://127.0.0.1:<port>` cho Mock API lúc phát triển — chặn `javascript:`, `file:` và IP LAN như `192.168.x.x`), kèm ô tùy chọn `DEMO_ACCESS_CODE` và công tắc bật/tắt **Demo HUD**.
4. Tùy chọn kiểu `Soft Intervention` mặc định: **Tiếng Beep êm (`1000 Hz`)** hoặc **Chỉ tắt tiếng (Silent Mute)**, kèm bộ đếm số trang/video đã chặn trong phiên.

---

## 3. Cơ chế bảo vệ chống lách phím tắt và vòng đời YouTube SPA

- **Enforcement Guard (`U2`) & Self-Healing Shadow DOM (`SEC-5`):** Khi Overlay đang ở trạng thái `Safe Curtain` hoặc `Hard Block`, nếu trẻ bấm phím tắt `Space`, `K`, `M` hoặc mũi tên tua, trình phát YouTube có thể tự chạy tiếp hoặc bật tiếng phía sau lớp mờ. Extension gắn listener ở pha capture trên `video` cho hai sự kiện `play` và `volumechange`: hễ trạng thái hiện tại là bị khóa, lập tức cưỡng chế `video.pause()` và `video.muted = true`. Đồng thời, một `MutationObserver` giám sát `#movie_player` và nút host lớp phủ: nếu nút lớp phủ bị xóa hoặc bị ẩn bằng DevTools (`display: none` / `visibility: hidden` / `opacity: 0`), Extension tự gắn lại lớp phủ ngay và cưỡng chế dừng phát. Chi tiết giới hạn cấp trình duyệt xem tại [10-security-anti-abuse-and-hardening.md](../backend/10-security-anti-abuse-and-hardening.md).
- **Vòng đời YouTube SPA:** YouTube chuyển từ video này sang video khác theo cơ chế Single Page Application mà không tải lại trang web. Extension lắng nghe sự kiện `yt-navigate-finish` (kết hợp `MutationObserver` dự phòng nếu player được dựng lại) để gọi `stopImmediate()` tắt ngay tiếng Beep còn sót, dọn sạch hàng đợi `BeepQueue` cũ và đưa Overlay về trạng thái `SAFE_START` cho `video_id` mới.

---

## 4. Quy trình 5 bước của cơ chế chèn tiếng Beep (`Soft Intervention`)

Nhánh Transcript trả về danh sách khoảng thời gian từng từ độc hại `beep_spans: [{ start_sec, end_sec }]` từ `POST /api/v1/infer/transcript`. Để tiếng Beep nghe tự nhiên, đúng nhịp và không bị rò âm đầu từ, Extension xử lý qua 5 bước:

1. **Nới biên và gộp khoảng chồng lấn (Span Merger):**
   - Mỗi khoảng `[start_sec, end_sec]` được nới rộng thêm `±0.15 s` để bù sai số căn chỉnh DTW của `Faster-Whisper` và độ trễ khung hình của trình duyệt.
   - Hai khoảng cách nhau nhỏ hơn `0.25 s` (hoặc trùng nhau do cửa sổ Transcript `8 s` cắt chồng lấn `2 s`) được gộp thành một khoảng liên tục để tránh tiếng Beep bị ngắt quãng chói tai.
2. **Nạp vào `BeepQueue`:** Danh sách khoảng đã gộp được sắp xếp tăng dần theo `start_sec`. Khi người dùng tua video (`seeking`), hàng đợi giữ nguyên các mốc đã biết của `video_id` đó (chỉ xóa khi đổi video khác).
3. **Canh giờ bằng `requestAnimationFrame` (`~16.6 ms`, vá `U3`):**
   - Sự kiện `timeupdate` mặc định của thẻ `<video>` chỉ bắn khoảng 4 lần/giây (`~250 ms`/lần), đủ chậm để lọt nguyên âm đầu của một từ chửi thề ngắn (`300–400 ms`).
   - Vòng lặp `requestAnimationFrame` kiểm tra `video.currentTime` mỗi `~16.6 ms` (chỉ chạy khi video đang phát và hàng đợi `BeepQueue` khác rỗng để tiết kiệm CPU).
4. **Thi hành đồng bộ 3 kênh trong khoảng `[start, end]`:**
   - **Kênh A (Tắt tiếng video):** Lưu lại cờ `userWasMuted` trước khi can thiệp rồi đặt `video.muted = true`. Khi ra khỏi khoảng, chỉ mở tiếng lại nếu trước đó `userWasMuted === false`.
   - **Kênh B (Phát âm Beep qua Web Audio API):** Kiểm tra trường `mode` của phần tử trong `beep_spans`: nếu `mode === "beep"`, tạo sóng sin `1000 Hz` bằng `OscillatorNode` nối qua `GainNode` đặt mức âm lượng êm `0.15` (fade-in/out `15 ms` bằng `linearRampToValueAtTime` để tránh tiếng nổ "tách/pop", `U4`). Nếu `mode === "silent_mute"` (câu độc hại ngầm không khớp từ trong Lexicon), người dùng chọn chế độ *"Chỉ tắt tiếng"*, hoặc Chrome chặn Autoplay (`AudioContext.state === "suspended"`), hệ thống giữ **Silent Mute** — chỉ tắt tiếng video êm ái mà không phát tiếng bíp.
   - **Kênh C (Ẩn phụ đề):** Thêm class ẩn vào `.ytp-caption-window-container` trong suốt khoảng `[start, end]` để từ thô tục không hiện lên màn hình dưới dạng chữ.
5. **Ngắt khẩn cấp (`stopImmediate()`, vá `U5`):** Gắn thẳng vào các sự kiện `pause`, `seeking`, `ended` và `yt-navigate-finish`. Ngay khi người dùng bấm dừng hoặc tua giữa lúc đang kêu Beep, hệ thống dừng `OscillatorNode` ngay lập tức, khôi phục trạng thái `muted` gốc và trả lại hiển thị phụ đề.

---

## 5. Bảng tổng hợp 5 bẫy trình duyệt (`U1–U5`) đã bịt kín

| Mã | Bẫy trình duyệt | Tác động nếu bỏ sót | Giải pháp chốt trong thiết kế |
|---|---|---|---|
| **U1** | Gắn lớp phủ vào `document.body` | Bấm Fullscreen làm mất màn che Safe Curtain / Hard Block | Gắn Shadow DOM Host bên trong `#movie_player` / `#shorts-player` |
| **U2** | Không chặn phím tắt & sự kiện player | Trẻ nhấn `Space`/`K`/`M` làm video phát hoặc có tiếng sau lớp mờ | `Enforcement Guard` bắt `play`/`volumechange` ép `pause()` + `muted = true` |
| **U3** | Canh giờ Beep bằng `ontimeupdate` (`250 ms`) | Lọt đầu từ vi phạm ngắn trước khi kịp tắt tiếng | Dùng `requestAnimationFrame` (`16.6 ms`) + nới biên `±0.15 s` + gộp span |
| **U4** | Chrome khóa Autoplay `AudioContext` & ngắt sóng sin đột ngột | Không kêu Beep hoặc gây tiếng nổ "tách/pop" | `resume()` sau tương tác + Silent Mute Fallback; `GainNode` `0.15` fade `15 ms` |
| **U5** | Bấm `Pause` / `Seek` giữa lúc Beep đang kêu | Tiếng `1000 Hz` kêu liên tục dù video đã dừng | `stopImmediate()` trên `pause`/`seeking`/`ended`/`yt-navigate-finish` + khôi phục `userWasMuted` |
