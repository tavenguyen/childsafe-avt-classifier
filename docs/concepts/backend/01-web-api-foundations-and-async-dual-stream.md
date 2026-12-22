---
doc_id: CONCEPT-BACK-001
title: "Nền tảng Web API & Thiết kế Hai luồng Bất đồng bộ"
subtitle: "HTTP, Sync vs Async, Event Loop trong Python, vòng đời FastAPI và cách tách luồng Audio-Visual khỏi Transcript"
version: "0.1.0"
status: draft
date: "2026-12-19"
language: vi
scope: "Kiến thức web/API cơ bản cho người mới bắt đầu và thiết kế tầng tiếp nhận FastAPI tách 2 luồng bất đồng bộ cho ChildSafe AVT"
related: "docs/00-idea.md (mục 5.1, 5.4, 5.7), docs/concepts/backend/00-backend-architecture-overview.md, docs/concepts/backend/06-api-contract-and-code-blueprint.md"
---

# Nền tảng Web API & Thiết kế Hai luồng Bất đồng bộ

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation |
| Đối tượng đọc | Sinh viên nghiên cứu ML chưa học chuyên sâu kiến trúc web, kỹ sư Backend & Extension |
| Mục tiêu | Hiểu bản chất giao tiếp Client–Server, cơ chế bất đồng bộ của FastAPI và lý do bắt buộc phải tách Audio-Visual với Transcript thành hai request độc lập |
| Tài liệu liên quan | [00-backend-architecture-overview.md](./00-backend-architecture-overview.md) · [04-look-ahead-buffering.md](../architecture/04-look-ahead-buffering.md) |

---

## 1. Kết luận trước

Backend API nhận tín hiệu nhẹ từ **Thin Extension** (`BaseVideoAdapter` + `YouTubeAdapter`, hỗ trợ cả `/watch?v=` và `/shorts/`) qua giao thức HTTP trên nền FastAPI bất đồng bộ. Extension không dùng thẻ `<video>` ẩn, không chụp `<canvas>` và không upload file WAV hay ảnh JPEG; toàn bộ media được Backend tự kéo bằng `media_fetcher.py` (Hướng 2). Nhánh Audio-Visual (`POST /api/v1/infer/av`, cửa sổ `2.0 s`) và nhánh Transcript (`POST /api/v1/infer/transcript`, đoạn `8.0 s` chồng lấn `2.0 s`) chạy song song, tách rời nhau. Nếu gộp chung cả hai vào một request đồng bộ duy nhất, nhánh Audio-Visual dù tính xong trong khoảng `290 ms` vẫn bị kẹt chờ `Faster-Whisper` xử lý xong câu thoại (thường `1.5–2.5 s`), kéo dài màn hình chờ ở giây `0 s`.

Ngoài hai luồng suy luận, Backend cung cấp thêm hai endpoint nhẹ: `POST /api/v1/video/prepare` (Extension bắn sớm ngay lúc `onCommitted` để `yt-dlp` và `ffmpeg` kịp kéo đệm `20–30 s` vào RAM) và `POST /api/v1/url/check` (proxy Google Safe Browsing giấu API Key + long-tail blocklist + Redis Cache `6–24 h`, chỉ nhận `hostname`, không gửi path/query).

---

## 2. Kiến thức nền tảng về Web API

### 2.1 Mô hình Client–Server và giao thức HTTP

Trong một ứng dụng web chia tách Client–Server, trình duyệt (Client, ở đây là Web Extension cài trên máy trẻ em) không tự chạy các mô hình học sâu nặng như VideoMAE hay SigLIP vì máy người dùng thường không có GPU rời. Thay vào đó, Extension đóng gói dữ liệu nhỏ và gửi yêu cầu (**HTTP Request**) qua mạng Internet tới máy chủ trung tâm (**Backend Server**). Máy chủ xử lý trên GPU rồi gửi kết quả (**HTTP Response**) quay lại trình duyệt.

Mỗi HTTP Request gồm bốn phần chính:

- **Method (Phương thức):** Cho biết hành động muốn làm. Trong dự án này, `GET` dùng để tra cứu dữ liệu không thay đổi trạng thái (ví dụ kiểm tra trạng thái video hoặc `/healthz`), còn `POST` dùng để gửi dữ liệu media lên suy luận hoặc gửi lệnh xóa bộ đệm phiên.
- **URL Path (Đường dẫn):** Địa chỉ định danh chức năng, gắn phiên bản rõ ràng như `/api/v1/infer/av` để sau này nâng cấp lên `/v2` mà không làm hỏng Extension bản cũ.
- **Headers (Tiêu đề):** Chứa siêu dữ liệu như loại dữ liệu gửi (`Content-Type: application/json`) và mã truy cập demo tùy chọn (`X-Demo-Code`, chỉ bật khi cần giới hạn truy cập công khai trên Modal theo Tài liệu `08`).
- **Body (Thân dữ liệu):** Chứa tín hiệu điều khiển cực nhẹ (`source`, `video_id`, `session_id`, `timestamp_sec`, `playback_rate`, `is_ad`, `audio_lang`), chỉ vài trăm byte mỗi request — không còn đính kèm khung hình hay âm thanh.

Mỗi HTTP Response trả về một **Status Code** (mã trạng thái 3 chữ số) để Extension biết yêu cầu thành công hay gặp lỗi gì:

| Mã HTTP | Tên chuẩn | Ý nghĩa trong ChildSafe API | Hành động của Extension |
|---|---|---|---|
| `200` | OK | Suy luận hoặc tra cứu thành công | Đọc JSON kết quả và ghi vào Action Queue |
| `400` | Bad Request | Dữ liệu đúng định dạng nhưng sai logic (ví dụ `timestamp_sec < 0`) | Ghi log lỗi, không gửi lại y hệt |
| `422` | Unprocessable Entity | Sai cấu trúc schema (thiếu trường bắt buộc, sai kiểu dữ liệu) | Kiểm tra lại phiên bản payload của Extension |
| `429` | Too Many Requests | Vượt giới hạn tần suất (Rate Limit) | Giảm nhịp gửi theo Backoff |
| `503` | Service Unavailable | Model chưa nạp xong hoặc GPU Worker tạm mất kết nối | Thử lại có giới hạn; quá `cold_start_timeout = 8 s` (giây `0 s`) hoặc `steady_state_timeout = 3 s` (steady-state) bật Safe Curtain |
| `504` | Gateway Timeout | Quá thời gian chờ suy luận trên Server | Giống `503`, chuyển sang cơ chế Fail-Closed |

### 2.2 Đồng bộ (Synchronous) và Bất đồng bộ (Asynchronous)

Cách phân biệt dễ nhớ nhất là hình dung một quầy phục vụ đồ ăn:

- **Đồng bộ (Synchronous / Blocking):** Thu ngân nhận đơn của khách 1, rồi tự đi vào bếp đứng chờ đầu bếp nấu xong mới quay ra nhận đơn của khách 2. Khi có 10 khách đến cùng lúc, 9 khách sau đứng chờ dù thu ngân chẳng phải làm việc gì nặng trong lúc đợi bếp.
- **Bất đồng bộ (Asynchronous / Non-blocking):** Thu ngân nhận đơn khách 1, đưa phiếu vào bếp rồi quay ra nhận ngay đơn của khách 2, khách 3. Khi bếp báo món nào xong thì thu ngân gọi trả món đó.

Trong Python, cơ chế bất đồng bộ chạy trên một vòng lặp sự kiện gọi là **Event Loop** (`asyncio`). Một tiến trình FastAPI dùng Event Loop có thể mở và theo dõi đồng thời hàng nghìn kết nối mạng đang chờ Redis hoặc chờ GPU Worker trả kết quả mà chỉ tốn rất ít RAM.

Một quy tắc bắt buộc khi lập trình `asyncio` là **không bao giờ chạy tác vụ nặng CPU hoặc GPU trực tiếp bên trong hàm `async def`**. Nếu gọi thẳng `ffmpeg` giải mã video hay chạy `model(tensor)` ngay trên Event Loop, toàn bộ vòng lặp sự kiện bị đóng băng (blocking): thu ngân lúc này tự bỏ quầy đi nấu ăn, khiến mọi request khác (kể cả `/healthz` hay tra cache Redis mất `1 ms`) đều bị treo theo. Mọi tác vụ nặng bắt buộc phải đẩy ra ngoài Event Loop bằng `asyncio.to_thread(...)`, nhóm tiến trình CPU (`ProcessPoolExecutor`), hoặc hàng đợi gửi sang GPU Worker riêng.

### 2.3 Tại sao chọn FastAPI, Pydantic v2 và cặp probe `/healthz`, `/readyz`

Hệ thống chọn **FastAPI** thay vì các framework nặng như Django vì Backend ở đây là một dịch vụ suy luận AI (ML Serving microservice) cần độ trễ thấp, hỗ trợ `async/await` mặc định và tự sinh tài liệu API chuẩn OpenAPI để kiểm thử nhanh.

Bốn thành phần chuẩn phải có trong dịch vụ FastAPI cho ML Serving:

1. **Pydantic v2 (`BaseModel`):** Kiểm tra chặt mọi trường dữ liệu ngay ở cửa vào (`ConfigDict(frozen=True, extra="forbid")`). Dữ liệu sai kiểu hoặc chứa trường lạ bị chặn ngay bằng mã `422` trước khi chạm tới Redis hay GPU.
2. **Vòng đời `lifespan`:** Hàm chạy đúng một lần khi Server khởi động để nạp trọng số mô hình (`causal_fusion_v3`, 3 backbone đóng băng), kết nối Redis và chạy lượt làm nóng GPU (CUDA Warmup), lưu vào `app.state`. Khi tắt Server, `lifespan` đóng kết nối và giải phóng VRAM sạch sẽ.
3. **Dependency Injection (`Annotated[..., Depends(...)]`):** Tiêm các thành phần phụ thuộc (cấu hình, kết nối Redis, bộ suy luận) vào từng endpoint thay vì dùng biến toàn cục, giúp thay thế bằng đối tượng giả lập khi viết unit test.
4. **Cặp kiểm tra sức khỏe `/healthz` và `/readyz`:**
   - `/healthz` (Liveness Probe): Chỉ kiểm tra tiến trình HTTP còn sống hay đã treo, luôn trả `200` nhanh mà không chạm vào model hay Redis.
   - `/readyz` (Readiness Probe): Trả `503` trong lúc container đang nạp trọng số và chạy CUDA Warmup cho nhánh Audio-Visual. Theo tối ưu Cold-Start của [08-deployment-modal-and-selfhost.md](./08-deployment-modal-and-selfhost.md), ngay khi nhánh Audio-Visual sẵn sàng trên GPU T4, `/readyz` mở sớm `200 OK` kèm trạng thái chi tiết `{"status": "ready", "av_ready": true, "transcript_ready": false}` để gỡ màn hình chờ sớm; nhánh Transcript tiếp tục nạp trên nền và nếu được gọi trong lúc đang nạp sẽ trả `503` (`error_code: "TRANSCRIPT_WARMING_UP"`) mà không kích hoạt Safe Curtain.

---

## 3. Tách hai luồng Audio-Visual và Transcript trong ChildSafe AVT

### 3.1 Vì sao không thể gộp chung vào một request

Hai nhánh AI của dự án có bản chất tín hiệu và mức độ rủi ro khác hẳn nhau:

| Tiêu chí | Nhánh Audio-Visual (`/api/v1/infer/av`) | Nhánh Transcript (`/api/v1/infer/transcript`) |
|---|---|---|
| Nhãn phụ trách | 3 nhãn rủi ro nặng: `Violence`, `Disturbing`, `NSFW` | 1 nhãn rủi ro nhẹ: `Toxic Speech` |
| Đơn vị thời gian | Cửa sổ cố định $W = 2.0\text{ s}$ | Đoạn thoại `8.0 s` (trượt `6.0 s`, chồng lấn `2.0 s`) |
| Mục tiêu độ trễ | Bắt buộc $P_{95} \le 500\text{ ms}$ | Cho phép `1.0–2.5 s` (chạy nền) |
| Vai trò tại giây `0 s` | Quyết định mở khóa màn hình chờ Safe Start UX | Không chặn mở khóa; bổ sung mốc Beep vào hàng đợi sau |
| Chính sách phản ứng | `HARD_BLOCK` (khóa cứng trình phát) | `SOFT_INTERVENTION` (tắt tiếng / chèn Beep theo mốc từ) |

![So sánh giao tiếp đồng bộ gộp và bất đồng bộ 2 luồng tại giây t=0s](./assets/fig02_sync_vs_async_dual_stream.png)

Như minh họa ở Hình 2:

- Ở phương án **đồng bộ gộp (A)**, nhánh Audio-Visual xử lý xong cửa sổ đầu tiên $W_0$ chỉ sau `290 ms`, nhưng Server chưa trả HTTP Response về vì phải chờ nhánh Transcript gom đủ ngữ cảnh câu nói và chạy xong `Faster-Whisper` + `RoBERTa` (`~2100 ms`). Trẻ phải nhìn màn hình chờ trên 2 giây dù hình ảnh đã được xác nhận an toàn từ rất sớm.
- Ở phương án **bất đồng bộ hai luồng (B)**, Extension bắn sớm `POST /api/v1/video/prepare` lúc `onCommitted`, sau đó gọi tách rời `/api/v1/infer/av` và `/api/v1/infer/transcript` (chỉ gửi tín hiệu nhẹ).
  - **Cold-Start (`t = 0 s`, video mới chưa có cache):** Server phải chạy `yt-dlp` và kéo đoạn đệm đầu tiên vào RAM trước khi giải mã cửa sổ `W0`, nên Extension áp ngưỡng chờ **`cold_start_timeout = 8 s`**.
  - **Steady-State (các cửa sổ tiếp theo):** Đọc thẳng từ đệm `20–30 s` (`240p` nén + PCM `16 kHz`) đã nằm sẵn trên RAM. Request `/api/v1/infer/av` mang cờ ưu tiên `priority = "safe_start"` (ở `t = 0 s` khi đã warm/cache) hoặc `normal` giữ độ trễ **$P_{95} \le 500\text{ ms}$**, với ngưỡng Safe Curtain **`steady_state_timeout = 3 s`**.
  - Trong lúc đó, request `/api/v1/infer/transcript` chạy song song ở nền trên cùng đoạn audio trên RAM và trả về `beep_spans: [{start_sec, end_sec}]` để Extension chèn tiếng Beep đúng lúc con trỏ phát đi qua.

### 3.2 Điểm cần lưu ý khi tách hai luồng

Tách hai luồng ở tầng HTTP (FastAPI) mới giải quyết phần giao tiếp mạng. Ở tầng phần cứng phía dưới (Tầng 3), nếu để cả Audio-Visual (PyTorch) và `Faster-Whisper` (CTranslate2) chạy chung một GPU không kiểm soát, các đợt giải mã beam search của Whisper vẫn sẽ chen vào hàng đợi CUDA kernel và làm nhánh Audio-Visual bị trễ lây. Cách cô lập hai nhánh ở tầng Worker được trình bày chi tiết tại [03-decoding-and-gpu-dynamic-batching.md](./03-decoding-and-gpu-dynamic-batching.md).
