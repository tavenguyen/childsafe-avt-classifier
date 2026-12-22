---
doc_id: CONCEPT-BACK-002
title: "Quản lý Trạng thái, Redis và Cơ chế Bộ nhớ đệm"
subtitle: "Stateless vs Stateful, Client Cache vs Server Shared Cache, ZSET cô lập phiên, lượng tử hóa khóa và chống đầu độc Cache"
version: "0.1.0"
status: draft
date: "2026-12-19"
language: vi
scope: "Kiến thức nền tảng về lưu trạng thái phiên, bộ nhớ đệm Redis, ước lượng RAM thực tế và giải pháp vá Điểm yếu #1, #3, #4, #5, #10"
related: "docs/concepts/backend/00-backend-architecture-overview.md, docs/concepts/backend/07-architecture-weaknesses-and-hardening-report.md, runs/causal_fusion_v3/ablation_L_report.json"
---

# Quản lý Trạng thái, Redis và Cơ chế Bộ nhớ đệm

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + Reference |
| Đối tượng đọc | Sinh viên nghiên cứu ML chưa học kiến trúc web, kỹ sư Backend |
| Mục tiêu | Hiểu rõ sự khác nhau giữa Cache trình duyệt và Cache dùng chung trên Server, cách Redis lưu hàng đợi $L$ vector mà không tràn RAM, và cách vá các lỗ hổng xung đột phiên, trượt khóa, History Hole và Cache Poisoning |
| Tài liệu liên quan | [00-backend-architecture-overview.md](./00-backend-architecture-overview.md) · [07-architecture-weaknesses-and-hardening-report.md](./07-architecture-weaknesses-and-hardening-report.md) |

---

## 1. Kết luận trước

Backend chuẩn hóa tầng trạng thái qua giao diện `StateStore` (`Protocol`), chia làm hai kho logic độc lập. Trong phạm vi triển khai đồ án 0đ theo [08-deployment-modal-and-selfhost.md](./08-deployment-modal-and-selfhost.md) (1 container Modal `max_containers=1` hoặc Colab `uvicorn --workers 1`), hệ thống chạy mặc định **`STORE_BACKEND=memory`** (dùng `asyncio.Lock` cho thao tác nguyên tử và `OrderedDict` Bounded LRU khóa cứng trần RAM `< 80 MB` chống OOM Kill). Khi mở rộng ngang nhiều container về sau, chỉ cần bật `STORE_BACKEND=redis` dùng chung cùng một giao diện:

1. **Kho Trạng thái Riêng theo Phiên (Session State):** Lưu hàng đợi lịch sử $L$ vector đặc trưng gần nhất (mỗi phần tử kèm **1 byte cờ `audio_valid`** để khớp tuyệt đối với `missing_audio_emb` trong `causal_fusion_model.py`) dưới khóa `session:{session_id}:video:{video_id}:hist` dạng `ZSET` (sắp theo `window_idx`) và bộ đếm Hysteresis `hyst`, gắn TTL `300 s` và chữ ký IP chủ sở hữu (`owner_fingerprint`). Lưu trên Server giúp đường truyền nhẹ gấp $L$ lần so với việc Extension gửi lại lịch sử mỗi lần gọi API.
2. **Kho Cache Dùng chung toàn Server (Shared Cache):** Lưu kết quả suy luận theo khóa đa nền tảng gọn nhẹ đã lượng tử hóa `av_v3:{source}:{video_id}:w2:{window_idx}` và `tr_v1:{source}:{video_id}:c8:{chunk_idx}` để mọi người xem lại hoặc người xem khác nhận câu trả lời trong vài mili-giây mà không cần chạy lại GPU. Ngoài ra có hai khóa phụ trợ mới: `media_url:{source}:{video_id}` (URL stream từ `yt-dlp`, TTL ngắn) và `url_check:{hostname}` (kết quả lọc URL lớp 2, TTL `6–24 h`). Kho này kèm thêm **Hot Feature Cache** ngắn hạn (lưu vector + `audio_valid`) để tránh lỗ hổng lịch sử khi chuyển từ Cache Hit sang Cache Miss, và cơ chế xác nhận đa phiên đếm theo `ip_subnet_hash` chống thao túng Quorum.

![Quản lý trạng thái và bộ nhớ đệm trên Redis](./assets/fig03_redis_state_and_cache_hardening.png)

---

## 2. Kiến thức nền tảng về Trạng thái và Bộ nhớ đệm

### 2.1 Stateless API và bài toán Stateful của mô hình nhân quả

Giao thức HTTP vốn **không có trạng thái (Stateless)**: mỗi request gửi lên Server được xem như một yêu cầu độc lập, Server không tự nhớ request trước đó cách đây 2 giây là gì.

Tuy nhiên, mô hình `causal_fusion_v3` lại **có trạng thái (Stateful)**. Để chấm điểm chính xác cửa sổ hiện tại $t$ (bắt được độ lệch pha khi tiếng la hét vang lên trước cảnh đánh nhau vài giây), tầng `Causal Cross-Modal Attention` cần một chuỗi $L$ vector gần nhất $[t - L + 1, \dots, t]$.

Vì sao không lưu $L$ vector đó ngay trong biến Python (RAM nội bộ) của FastAPI? Nếu lưu trong biến Python của tiến trình web, khi chạy nhiều tiến trình API Gateway (hoặc khởi động lại Server), các request của cùng một người xem sẽ rơi vào những máy khác nhau và mất sạch lịch sử. Giải pháp chuẩn là đặt trạng thái ra ngoài, vào một máy chủ bộ nhớ trong RAM dùng chung gọi là **Redis**.

### 2.2 Tại sao lưu $L$ vector trên Server thay vì gửi từ Extension

Mỗi cửa sổ $W = 2.0\text{ s}$ sau khi qua 3 backbone đóng băng tạo ra 3 vector `768` chiều (tổng `2304` chiều, tương đương `4.6 KB` ở `FP16`).

- **Nếu lưu trên Server (Redis):** Extension chỉ gửi tín hiệu nhẹ của **1 cửa sổ mới nhất** (`source`, `video_id`, `session_id`, `timestamp_sec`, `playback_rate`, `is_ad`, `audio_lang`). Server tự đọc media từ đệm RAM `20–30 s`, trích xuất 1 vector mới rồi ghép với $L - 1$ vector cũ đang nằm sẵn trong Redis.
- **Nếu lưu trên Client:** Trình duyệt phải tự giữ và gửi lại cả mảng vector hoặc nhiều đoạn video cũ qua mạng ở mỗi bước, làm băng thông tăng gấp $L$ lần và dễ làm hỏng độ trễ `<= 500 ms`.

### 2.3 Chọn độ dài lịch sử $L$: Đối chiếu kết quả Ablation từ `causal_fusion_v3`

Trong [model_config.json](../../../runs/causal_fusion_v3/model_config.json), `causal_fusion_v3` được huấn luyện với `max_history = 16` (`32 s` ngữ cảnh). Kết quả thực nghiệm trên tập Test (`1.653` video) tại [ablation_L_report.json](../../../runs/causal_fusion_v3/ablation_L_report.json) cho thấy sự đánh đổi rõ ràng giữa độ dài $L$ và chi phí bộ nhớ:

| $L$ (cửa sổ `2.0 s`) | Ngữ cảnh quá khứ | Macro PR-AUC | Macro $F_2$ | `DYTK` PR-AUC / FPR | RAM cho 1 phiên (`FP16`) | RAM cho 1.000 phiên |
|---|---|---|---|---|---|---|
| `4` | `8 s` | `0.9892` | `0.9597` | `0.7902` / `0.1852` | `18.4 KB` | `18.4 MB` |
| `8` | `16 s` | `0.9889` | `0.9551` | `0.8008` / `0.1852` | `36.8 KB` | `36.8 MB` |
| `16` *(mặc định lúc train)* | `32 s` | `0.9891` | `0.9530` | `0.8071` / `0.1852` | `73.6 KB` | `73.6 MB` |
| `32` | `64 s` | `0.9891` | `0.9513` | `0.8198` / `0.1481` | `147.2 KB` | `147.2 MB` |

Trong thiết kế Backend, `history_len` được đưa thành tham số cấu hình động trong `Settings` (không hardcode). Giá trị mặc định khuyến nghị là **`L = 8`** (giảm một nửa RAM Redis so với `16` trong khi giữ `Macro PR-AUC = 0.9889`, `Macro F2 = 0.9551`) hoặc **`L = 16`** khi muốn khớp tuyệt đối chiều dài chuỗi lúc huấn luyện.

### 2.4 Phân biệt Client Cache và Server Shared Cache

Một nhầm lẫn phổ biến khi mới tìm hiểu kiến trúc web là gộp chung bộ nhớ đệm trên trình duyệt với bộ nhớ đệm trên máy chủ:

- **Client Cache (Trình duyệt):** Nằm cục bộ trên máy tính của từng người dùng. Nếu Trẻ A và Trẻ B dùng hai máy khác nhau cùng mở một video hoạt hình nổi tiếng trên YouTube, kho cache trên máy Trẻ A không thể chia sẻ sang máy Trẻ B.
- **Server Shared Cache (Redis):** Là một cuốn sổ chung duy nhất đặt tại Backend API. Mọi Extension cài trên mọi trình duyệt đều gửi request kiểm tra về chung Server này.

Khi Trẻ A mở video `ABC` lần đầu tiên, Server chưa thấy khóa `ABC` trong Redis nên phải chạy GPU để suy luận, sau đó ghi kết quả vào Redis. Khi Trẻ B mở đúng video `ABC` (hoặc chính Trẻ A bấm tua lùi lại đoạn cũ), Server tra cuốn sổ chung trong `1–2 ms` và trả kết quả ngay lập tức mà GPU không phải tính lại bất kỳ khung hình nào.

### 2.5 Bài toán RAM cho 100.000 video, TTL và LRU Eviction

Redis lưu toàn bộ dữ liệu trên RAM để đạt tốc độ truy xuất dưới `1 ms`. Nhiều người lo ngại nếu lưu cache cho `100.000` video thì Server sẽ tràn RAM, nhưng thực tế kho kết quả **không lưu file video hay khung hình**, mà chỉ lưu chuỗi JSON cực nhỏ khoảng `50–100 bytes`:

```json
{"status": "HARD_BLOCK", "label": "violence", "model_version": "v3"}
```

Phép tính dung lượng cụ thể:

- **100.000 video verdict (`~100 bytes`/video):** $100.000 \times 100\text{ B} \approx 10\text{ MB}$ RAM (cộng overhead cấu trúc bảng băm của Redis vẫn dưới `25 MB`).
- **1.000 phiên đang xem đồng thời ($L = 8$, `FP16`):** $1.000 \times 8 \times 4.6\text{ KB} \approx 36.8\text{ MB}$ RAM (ở $L = 16$ là `~73.6 MB`).

Để bộ nhớ không phình vô hạn theo thời gian, Redis dùng hai cơ chế dọn dẹp chuẩn:

1. **TTL (Time-To-Live):** Gắn hạn sử dụng tự động cho từng khóa. Hàng đợi `ZSET` của mỗi phiên có TTL `300 s` (5 phút, tự gia hạn mỗi khi có request mới). Nếu trẻ tắt tab hoặc chuyển video khác, Redis tự xóa sạch sau 5 phút.
2. **LRU Eviction (`maxmemory-policy allkeys-lru`):** Đặt trần RAM cứng cho Redis (ví dụ `2 GB`). Khi RAM chạm trần, Redis tự động đẩy các kết quả cache ít được truy cập nhất gần đây (*Least Recently Used*) ra ngoài để nhường chỗ cho các video đang thịnh hành.

---

## 3. Gia cố các điểm yếu trên tầng Redis

### 3.1 Vá Điểm yếu #1 và #10: Cô lập phiên bằng `ZSET` và đồng bộ Seek nguyên tử

Nếu gắn hàng đợi $L$ vector trực tiếp theo `video_id`, hai người xem cùng một video ở phút thứ 1 và phút thứ 10 sẽ ghi đè vector của nhau. Ngoài ra, vì các request chạy bất đồng bộ qua mạng, cửa sổ `w = 11` có thể hoàn tất giải mã trước `w = 10` và chèn sai thứ tự thời gian.

Cách xử lý gồm ba quy tắc:

1. **Định danh khóa theo cặp phiên và video:** `session:{session_id}:video:{video_id}:hist`. Mỗi tab trình duyệt tự sinh một `session_id` ngẫu nhiên (UUIDv4), cô lập hoàn toàn giữa các người dùng.
2. **Dùng cấu trúc Redis Sorted Set (`ZSET`):** Mỗi phần tử lưu vector đặc trưng kèm `score = window_idx`. Dù `w = 11` tới trước `w = 10`, Redis luôn giữ thứ tự tăng dần tuyệt đối theo trục thời gian rồi tự cắt giữ đúng `L` phần tử mới nhất (`ZREMRANGEBYRANK`).
3. **Xóa sạch nguyên tử khi tua video (`Seek Flush` + `Hysteresis`):** Khi người dùng tua từ phút thứ 2 sang phút thứ 7 (`is_seek = true` hoặc `|new_idx - prev_idx| > 1`), Server khóa nguyên tử bằng `asyncio.Lock` (với `STORE_BACKEND=memory` trên Modal/Colab) hoặc **Redis Lua Script** (khi mở rộng lên `STORE_BACKEND=redis`) để xóa đồng thời cả hàng đợi `hist` lẫn bộ đếm Hysteresis `hyst`. Ngoài ra, khi `context_len < L`, chuỗi vector thật luôn được xếp bên trái `[0..k-1]` và đệm `seq_mask = False` ở bên phải khi gom batch (không left-pad số `0`) để khớp hoàn toàn với `CausalConv1d` trong [causal_fusion_model.py](../../../scripts/training/causal_fusion_model.py).

### 3.2 Vá Điểm yếu #3 và #8: Lượng tử hóa khóa và chống đầu độc Cache

- **Lượng tử hóa mốc thời gian (Timestamp Quantization):** Người dùng tua tự do thường dừng ở các mốc lẻ như `120.2 s` hoặc `121.4 s`. Trước khi tra hoặc ghi cache, Backend quy mọi mốc thời gian về chỉ số lưới cố định:
  $$\text{window\_idx} = \left\lfloor \frac{\text{timestamp\_sec}}{W} \right\rfloor \quad (W = 2.0\text{ s})$$
  Mọi mốc trong đoạn $[120.0, 122.0)$ đều khớp chung một khóa `av_v3:youtube:{video_id}:w2:60`, giúp giữ Cache Hit Rate ổn định khi tua. Đưa `source` và hậu tố phiên bản (`av_v3`, `w2` = cửa sổ `2 s`) vào khóa cho phép hỗ trợ nhiều nền tảng và vô hiệu hóa sạch cache cũ ngay khi nâng cấp lên `v4`.
- **Chống đầu độc Cache toàn cục (Cache Poisoning):** Với kiến trúc **Hướng 2 (Server-Fetch)**, Client không còn gửi ảnh/audio nên **triệt tiêu hoàn toàn** khả năng kẻ xấu giả mạo khung hình bạo lực để đầu độc Cache của một `video_id` sạch. Tuy vậy, một ca báo động giả ngẫu nhiên từ mô hình vẫn không nên khóa vĩnh viễn video đó cho toàn bộ người dùng khác. Thiết kế vẫn tách rõ hai mức:
  - **Mức phiên hiện tại:** Chặn ngay lập tức để bảo vệ an toàn cho đứa trẻ đang xem.
  - **Mức toàn cục (`video_verdict:v3:{video_id}`):** Chỉ nâng lên `HARD_BLOCK` dùng chung khi thỏa đồng thời điều kiện đủ ngữ cảnh (`context_len >= L_min`) và đạt xác nhận lặp lại (Quorum đếm theo **`ip_subnet_hash`**, không đếm theo `session_id` do Client tự tạo để chống kẻ xấu giả lập nhiều phiên phá video sạch — xem [10-security-anti-abuse-and-hardening.md](./10-security-anti-abuse-and-hardening.md)), kèm TTL hữu hạn (`1–24 giờ`).
- **Hai khóa phụ trợ của Hướng 2:**
  - `media_url:{source}:{video_id}`: Lưu URL stream ngắn hạn do `yt_dlp.YoutubeDL` phân giải (TTL ngắn hơn thời hạn chữ ký CDN của YouTube) để tránh gọi `yt-dlp` lặp lại khi người dùng tua hoặc mở lại cùng video.
  - `url_check:{hostname}`: Lưu kết quả kiểm tra tên miền lớp 2 từ `POST /api/v1/url/check` (Google Safe Browsing + long-tail blocklist), TTL `6–24 h`, chỉ khóa theo `hostname` nên không lộ path/query người dùng.

### 3.3 Vá Điểm yếu #4 và #5: Hot Feature Cache và Single-Flight

- **Vá Lỗ hổng lịch sử sau chuỗi Cache Hit (`Cache-Hit History Hole`, #4):** Giả sử Người A xem video `V` từ `0 s` đến `60 s` (`w = 0..29`) nên Shared Cache chỉ lưu kết quả JSON. Người B mở `V` từ đầu: toàn bộ `w = 0..29` trúng Cache nên trả lời ngay, khiến `ZSET` của B trống rỗng. Sang `w = 30` (Cache Miss), `causal_fusion_v3` đột ngột chạy mà không có lịch sử quá khứ. Để xử lý, Server duy trì thêm kho **Hot Feature Cache** (`feat:av:v3:{video_id}:w:{idx}`, mỗi cửa sổ `4.6 KB` ở `FP16`, TTL ngắn `5–10 phút`). Khi B chuyển từ Cache Hit sang Cache Miss, Server nạp lại `[w - L + 1 .. w - 1]` từ Redis trong dưới `2 ms` thay vì chạy lại 3 backbone. Đồng thời, các dự đoán cold-start ngay sau khi tua (`context_len < L_min`) không được phép ghi vào Shared Verdict Cache.
- **Vá Bão Cache Miss đồng thời (`Cache Stampede`, #5):** Khi 20 trình duyệt cùng mở một video mới tại giây `0 s`, tất cả cùng gặp Cache Miss. Tầng Orchestrator áp dụng cơ chế **Single-Flight (Request Coalescing)** theo khóa `(video_id, window_idx)` (và tương tự theo `(video_id, chunk_idx)` cho khóa `tr_v1:{source}:{video_id}:c8:{chunk_idx}` ở nhánh Transcript, `T6`): chỉ request đầu tiên đẩy xuống Worker, các request trùng còn lại cùng `await` chung một `asyncio.Future` để nhận chung kết quả thay vì chạy AI lặp lại nhiều lần.
- **Dự phòng khi Redis gián đoạn (Graceful Degradation, #9):** Kết nối Redis đặt timeout ngắn (`50–100 ms`). Nếu Redis tạm không phản hồi, FastAPI bỏ qua Shared Cache và lùi về bộ nhớ In-Memory cục bộ có giới hạn để hệ thống tiếp tục chấm điểm bảo vệ trẻ thay vì trả `503` hàng loạt.
