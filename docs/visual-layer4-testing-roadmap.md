# Lộ trình kiểm thử thực tế Layer 4 (Quét hình ảnh trang web lạ)

- **Loại tài liệu:** How-to + checklist nghiệm thu (Diátaxis)
- **Đối tượng đọc:** Developer / người dùng tự kiểm thử tại nhà sau khi hoàn tất P0–P3
- **Mục tiêu:** Triển khai bản mới nhất lên Modal, tải lại Local Helper và Chrome Extension, sau đó chạy 6 bài kiểm thử thực tế trước khi coi Layer 4 (Tier A) là sẵn sàng dùng hằng ngày.

## 1. Tổng quan trạng thái (P0–P3)

Layer 4 (Tier A) đã vượt qua toàn bộ kiểm thử tự động offline và đánh giá trên 80 cửa sổ video thực 2,0 s (không rò rỉ tập `train`). Hệ thống hiện sẵn sàng cho bước kiểm thử thực tế trên trình duyệt thật.

| Giai đoạn | Hạng mục chính | Kết quả chính |
| --- | --- | --- |
| P0 | Calibration offline & chọn nhánh visual-only | Chốt nhánh `static_4f_siglip_T3` trên 45 cửa sổ (15 pos / 15 neg / 15 hard-neg): PR-AUC `0.9958`, Recall@`tau_high` `14/15 (93.3%)`, FPR `0/15` và `0/15` |
| P1 | Backend `POST /api/v1/infer/visual-frame` & Local Helper proxy | Chặn `Content-Type` sai (`415`), >200 KB (`413`), magic bytes / kích thước ảnh >512x512 (`400`), rate limit burst=4 (`429`), `SERVICE_WARMING_UP` (`503`), `Warm-Only` (`SKIPPED_COLD`), lọc allowlist 3 header |
| P2 | Chrome Extension (`adult_dom_guard.js`, `background.js`, `popup.html/js`) | Cổng Never-Capture 4 lớp (cả content script lẫn Service Worker), anti-tab-switch cancellation, crop an toàn DPI 125%, `visualHostCache` 24h chống đầu độc, zero-blur trước khi chụp |
| P3 | Dọn NIT, E2E contract Node→Python, đánh giá 55 mẫu âm thực | Bổ sung `settingsReady` cho `webNavigation.onCommitted`, siết chặt `sender.frameId !== 0`, E2E contract `3 passed`, đánh giá 80 cửa sổ (25 pos / 25 neg / 30 hard-neg): `static_4f_siglip_T3` đạt PR-AUC `0.9985`, Recall@`tau_high` `24/25 (96.0%)`, FPR NSFW `0/25 (0.0%)` và `0/30 (0.0%)` |

> Lưu ý: Ở nhánh `static_4f_siglip_T3` trong P3, head `violence` có `1/30 (3.3%)` vượt `tau_high` trên `hard_neg`, nhưng Layer 4 chỉ đọc head `nsfw` nên không gây chặn nhầm.

---

## 2. Chuẩn bị trước khi test

Mở PowerShell tại thư mục gốc repo `d:\Scripting\childsafe-avt-classfier` và chạy lần lượt các bước sau:

### Bước 1: Deploy backend lên Modal

```powershell
uv run --extra deploy modal deploy deploy/modal_app.py
```

Chờ đến khi lệnh báo `App deployed` và xác nhận endpoint `/readyz` phản hồi bình thường.

### Bước 2: Khởi động lại `ChildSafeAVT_LocalHelper`

```powershell
# Nếu Local Helper đang chạy qua Scheduled Task:
Stop-ScheduledTask -TaskName "ChildSafeAVT_LocalHelper" -ErrorAction SilentlyContinue
Start-ScheduledTask -TaskName "ChildSafeAVT_LocalHelper"
Get-ScheduledTask -TaskName "ChildSafeAVT_LocalHelper" | Select-Object TaskName, State
```

Nếu bạn chạy thủ công trong terminal, nhấn `Ctrl+C` ở cửa sổ cũ rồi khởi động lại:

```powershell
uv run --extra helper python scripts/local_helper.py
```

### Bước 3: Reload Chrome Extension

1. Mở `chrome://extensions`.
2. Bật **Developer mode** (nếu chưa bật).
3. Tìm **ChildSafe AVT Guard** và bấm nút **Reload** (biểu tượng mũi tên vòng).
4. Mở popup extension, xác nhận công tắc **"Quét hình ảnh trang web lạ (Lớp 4)"** đang ở trạng thái bật.

### Bước 4: (Tùy chọn) Đẩy code lên remote

Nếu đã kiểm tra `git status` và commit thủ công xong:

```powershell
git push
```

---

## 3. Lộ trình 6 bài kiểm thử thực tế tại nhà

Chuẩn bị: Mở sẵn cửa sổ DevTools của Service Worker (`chrome://extensions` → bấm link **Service worker** → tab **Network** và **Console**) hoặc theo dõi log của `ChildSafeAVT_LocalHelper`.

### Test 1: Cổng Never-Capture (Gmail / Ngân hàng / `/login` / IP LAN)

- **Cách làm:** Lần lượt mở `https://mail.google.com`, một trang ngân hàng Việt Nam (ví dụ `https://www.vietcombank.com.vn`), một trang lạ có đường dẫn `/login` hoặc `/checkout`, một trang có ô mật khẩu (`input[type="password"]`), và một địa chỉ IP LAN (ví dụ `http://192.168.1.1`).
- **Pass:** `0` request `POST /api/v1/infer/visual-frame` xuất hiện trên Network tab và Local Helper log; không bị chuyển hướng sang `blocked.html`.
- **Fail:** Xuất hiện bất kỳ request `visual-frame` nào hoặc bị chụp/chặn nhầm trên các trang nhạy cảm.

### Test 2: Chặn trang web lạ `score === 0` (`static_tiles` / `video_burst` → `HARD_BLOCK`)

- **Cách làm:** Khi Modal đang warm (ví dụ vừa mở 1 video YouTube để đánh thức backend), truy cập một trang web lạ không nằm trong allowlist và có nội dung người lớn / video mirror không có từ khóa rõ trong URL.
- **Pass:** Extension gửi `static_tiles` (5 tile) hoặc `video_burst` (4 khung) kèm `X-ChildSafe-Meta` đã chuẩn hóa; backend trả `action: "HARD_BLOCK"` và tab tự động chuyển hướng sang `blocked.html?domain=...&category=adult_visual`.
- **Fail:** Trang không bị chặn dù ảnh rõ ràng vi phạm, hoặc trang bị làm mờ (blur) trước khi chụp khiến điểm dự đoán sai lệch.

### Test 3: Anti-TabSwitch khi chuyển tab giữa chừng

- **Cách làm:** Mở một trang web lạ có video để kích hoạt `video_burst` (4 lần chụp cách nhau 550 ms). Ngay sau 0,5 s, bấm chuyển sang tab nhạy cảm (ví dụ Gmail hoặc tab làm việc khác) hoặc thu nhỏ cửa sổ trình duyệt.
- **Pass:** Quá trình quét bị hủy ngay lập tức (`SCAN_CANCELLED`); không có request `visual-frame` nào được gửi sau khi rời tab, và `0` ảnh chụp nhầm tab nền.
- **Fail:** Request vẫn được gửi sau khi đã đổi tab hoặc tab Gmail/tab mới bị chuyển hướng sang `blocked.html`.

### Test 4: `visualHostCache` 24h, nút xóa cache & công tắc Lớp 4

- **Cách làm:**
  1. Từ một tên miền đã bị `HARD_BLOCK` ở độ tin cậy cao (ví dụ `score >= 1`, `video_burst`, hoặc `>= 2` tile `>= 0.88`), mở lại tên miền đó → xác nhận bị chặn tức thì qua cache (`< 1 ms`, không phát sinh request mới).
  2. Tắt công tắc **"Quét hình ảnh trang web lạ (Lớp 4)"** trong popup và tải lại tên miền đó → xác nhận không còn bị chặn bởi `visualHostCache` và không gửi request `visual-frame`.
  3. Bật lại công tắc, bấm nút **"Xóa cache an toàn & web chặn"** trong popup → xác nhận thông báo `Đã xóa cache an toàn & web chặn.` và cache bị xóa khỏi `chrome.storage.local`.
- **Pass:** Cả 3 bước hoạt động đúng; sau khi tắt công tắc chính hoặc công tắc Lớp 4, `webNavigation.onCommitted` không redirect domain đã cache.
- **Fail:** Vẫn bị chặn khi đã tắt công tắc, hoặc nút xóa cache không xóa sạch `visualHostCache`.

### Test 5: `Warm-Only` GPU protection (`SKIPPED_COLD`)

- **Cách làm:** Chờ Modal ngủ hẳn (không gọi API trong > 5 phút, quá cửa sổ warm 80 s của Local Helper). Mở một trang web lạ bình thường không có dấu hiệu nghi ngờ (`score < 2`).
- **Pass:** Local Helper trả ngay HTTP `200` với `{"action":"SKIPPED_COLD",...}` và không gửi request nào lên Modal (GPU không bị cold-start lãng phí).
- **Fail:** Modal bị đánh thức khi chỉ mở trang web thường (`score < 2`).

### Test 6: Hiệu năng GPU khi chạy song song YouTube AV + lướt web lạ

- **Cách làm:** Mở một video YouTube có tiếng nói/nội dung cần lọc AV đang phát bình thường ở cửa sổ/tab bên cạnh, đồng thời lướt qua 2–3 trang web lạ có kích hoạt quét Layer 4.
- **Pass:** `latency_ms` của `visual-frame` nằm trong mức chấp nhận được (không timeout `8000 ms`), các chunk AV YouTube không bị chậm hàng đợi, và tiếng beep/mute vẫn khớp thời điểm.
- **Fail:** Tiếng beep bị trễ/mất nhịp rõ rệt hoặc `visual-frame` thường xuyên gặp `503 VISUAL_BUSY` / `CLIENT_TIMEOUT`.

---

## 4. Bảng tiêu chí nghiệm thu cuối cùng (DoD Scorecard)

| Tiêu chí | Ngưỡng mục tiêu | Số liệu thực tế (P0–P3) | Trạng thái |
| --- | --- | --- | --- |
| PR-AUC (`static_4f_siglip_T3`, real 2.0 s) | `>= 0.98` | `0.9985` (p2k & all, 80 windows) | Đạt |
| Recall@`tau_high` (`0.88`, NSFW) | `>= 0.90` | `24/25 (96.0%)` | Đạt |
| FPR NSFW trên `p2k_neg` (`tau_med` / `tau_high`) | `0%` | `0/25 (0.0%)` / `0/25 (0.0%)` | Đạt |
| FPR NSFW trên `hard_neg` (`tau_high`) | `<= 2%` | `0/30 (0.0%)` | Đạt |
| Cross-layer wire contract (Node → FastAPI & Local Helper) | 100% pass | `3/3 passed` (`test_visual_l4_e2e_contract.py`) | Đạt |
| Extension unit & syntax checks | 100% pass | `9/9 passed` (`test_visual_layer4_guard.mjs`) | Đạt |
| Lint & security scan trên test E2E | `0` lỗi | `ruff check` & `ruff check --select S` sạch | Đạt |
| Kiểm thử thực tế tại nhà (Tests 1–6) | 6/6 đạt | Chờ người dùng xác nhận | Chưa chạy |

---

## 5. Phác thảo giai đoạn tùy chọn: Tier B (`chrome.tabCapture` + Offscreen Document)

Tier A (`captureVisibleTab` + `static_tiles`/`video_burst`) đáp ứng tốt hầu hết trang web lạ với chi phí tài nguyên thấp. Chỉ xem xét triển khai **Tier B** (`chrome.tabCapture` + Offscreen Document) **sau khi** Tier A đã chạy ổn định trên máy thật qua đầy đủ 6 bài test trên.

### Khi nào mới cần Tier B?

- Khi cần quét liên tục cả hình ảnh lẫn âm thanh (tương tự luồng YouTube AV) trên các trình phát video HTML5 không thuộc YouTube.
- Khi cần chống bypass kiểu chuyển khung nhanh mà chu kỳ lấy mẫu 550 ms × 4 frame của `video_burst` chưa bao phủ đủ.

### Bẫy kỹ thuật bắt buộc lưu ý (`P3-W3`)

- Khi gọi `chrome.tabCapture.capture()` (hoặc `getMediaStreamId` trong Offscreen Document), **Chrome mặc định tắt tiếng gốc của tab** đang bị capture.
- Bắt buộc phải nối lại luồng audio bằng Web Audio API trước khi xử lý thêm:

```javascript
const audioCtx = new AudioContext();
const source = audioCtx.createMediaStreamSource(stream);
source.connect(audioCtx.destination);
```

- Nếu thiếu `createMediaStreamSource(stream).connect(audioCtx.destination)`, người dùng sẽ bị mất tiếng loa gốc ngay khi extension bắt đầu quét tab.
- Ngoài ra, Tier B chỉ được kích hoạt khi có tương tác người dùng rõ ràng hoặc permission phù hợp, vẫn phải đi qua cổng Never-Capture 4 lớp trước khi gọi `tabCapture`, và phải ngắt stream (`track.stop()`) ngay khi rời tab hoặc tắt công tắc bảo vệ.
