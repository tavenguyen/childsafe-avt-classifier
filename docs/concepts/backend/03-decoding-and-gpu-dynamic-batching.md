---
doc_id: CONCEPT-BACK-003
title: "Giải mã Media, Nút thắt CPU và GPU Dynamic Batching"
subtitle: "Server-Fetch 240p/Audio Prefetch (media_fetcher.py), Shared Decoding 16->4, gom lô động trên GPU, cô lập Transcript và bẫy đa worker"
version: "0.1.0"
status: draft
date: "2026-12-19"
language: vi
scope: "Kiến thức nền tảng về CPU/GPU bottleneck trong ML Serving, quy trình Dynamic Batching và giải pháp vá Điểm yếu #2, #6, #9"
related: "docs/concepts/backend/00-backend-architecture-overview.md, docs/concepts/architecture/07-production-bottlenecks-and-runtime-optimization.md, docs/training-log.md"
---

# Giải mã Media, Nút thắt CPU và GPU Dynamic Batching

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation |
| Đối tượng đọc | Sinh viên nghiên cứu ML, kỹ sư Backend và Web Extension |
| Mục tiêu | Hiểu vì sao giải mã video trên CPU thường nghẽn trước cả GPU, cách Dynamic Batching xử lý nhiều video đồng thời, và cách tránh xung đột VRAM/tiến trình khi triển khai thực tế |
| Tài liệu liên quan | [07-production-bottlenecks-and-runtime-optimization.md](../architecture/07-production-bottlenecks-and-runtime-optimization.md) · [05-stress-testing-and-capacity-planning.md](./05-stress-testing-and-capacity-planning.md) |

---

## 1. Kết luận trước

Để giữ độ trễ suy luận $P_{95} \le 500\text{ ms}$ khi nhiều người xem đồng thời, tầng giải mã và suy luận tuân theo bốn quyết định kiến trúc:

1. **Server-Fetch Gọn `240p` + Audio Prefetch (`media_fetcher.py`):** Thay vì bắt Extension chụp `<canvas>` và upload 16 ảnh JPEG `224 x 224` + audio qua mạng (dễ vỡ bởi CORS/DRM và tốn CPU phía máy trẻ em), Backend tự dùng `yt_dlp.YoutubeDL` persistent trong RAM để kéo đệm `20–30 s` (**video nén `240p` ~2–4 MB** + **audio PCM `16 kHz` ~960 KB** trong RAM, Single-Flight theo `(video_id, segment_idx)`, tối đa 1 active prefetch/session, tự `kill()` `ffmpeg` cũ khi Seek). Sau đó **CPU Decoder Pool** giải mã RGB cuốn chiếu từng cửa sổ `2 s` ngay từ luồng `240p` gọn nhẹ này.
2. **Shared Decoding (`16 -> 4`):** Giải mã đúng một lần cho VideoMAE (`16` khung hình), tái sử dụng trực tiếp 4 khung hình tại chỉ số `(2, 6, 10, 14)` cho SigLIP.
3. **Dynamic Batching có làn ưu tiên `t = 0 s`:** Gom tối đa $B_{\max}$ cửa sổ từ nhiều video khác nhau trong cửa sổ chờ ngắn $t_{\text{wait}}$ (`20–50 ms`) để chạy GPU một lượt; riêng cửa sổ giây `0 s` (Safe Start UX) đi làn ưu tiên để không phải chờ đầy lô.
4. **Tách tiến trình và cô lập GPU (Vá Điểm yếu #6 và #9):** Tách FastAPI Gateway khỏi GPU Inference Worker (`1 process / 1 GPU`), đồng thời không để `Faster-Whisper` (CTranslate2) tranh chấp hàng đợi CUDA và VRAM với nhánh Audio-Visual (PyTorch).

![Giải nút thắt CPU Decoding và cơ chế Dynamic Batching trên GPU Worker](./assets/fig04_cpu_decode_and_dynamic_batching.png)

---

## 2. Kiến thức nền tảng về Media Decoding và GPU Serving

### 2.1 CPU-Bound, GPU-Bound và hiện tượng đói GPU (GPU Starvation)

Một file video YouTube (định dạng nén H.264, VP9 hoặc AV1 ở độ phân giải 1080p/4K) không thể đưa thẳng vào mạng nơ-ron. Hệ thống phải giải nén thành ma trận ảnh RGB kích thước `224 x 224` và giải mã âm thanh sang dạng sóng PCM `16 kHz`. Công việc giải nén codec này chạy trên **CPU**.

Trong thực tế triển khai ML trên video (đã từng ghi nhận trực tiếp ở Pilot Benchmark Lần 1 trong [training-log.md](../../training-log.md), nơi tốc độ CPU chỉ đạt $13.0\times$ trong khi GPU đạt $45.9\times$), nút thắt hay xảy ra nhất là **CPU-Bound**: CPU chạm 100% tải chỉ để giải nén video và không kịp bơm tensor vào hàng đợi. Kết quả là GPU đắt tiền phải nằm chờ rỗng (**GPU Starvation**), còn tổng độ trễ đầu cuối lại tăng vọt.

### 2.2 Tại sao gom lô (Batching) lại nhanh hơn xử lý tuần tự

GPU chứa hàng nghìn nhân tính toán ma trận song song (CUDA Cores và Tensor Cores). Khi chạy từng cửa sổ một ($B = 1$), phần lớn số nhân trên GPU nằm rảnh, nhưng hệ thống vẫn phải trả đủ chi phí cố định (truyền dữ liệu từ RAM sang VRAM, khởi chạy CUDA kernel, đồng bộ bộ nhớ).

Khi xếp chồng $B = 8$ cửa sổ có cùng kích thước thành một tensor 5 chiều `(8, 16, 3, 224, 224)` và đẩy vào GPU trong một lượt forward pass duy nhất, GPU kích hoạt toàn bộ nhân tính song song. Thời gian xử lý cả lô 8 video thường chỉ nhỉnh hơn thời gian chạy 1 video một chút, thay vì nhân 8 lần.

### 2.3 Dynamic Batching và Backpressure

Với hệ thống trực tuyến như ChildSafe, các request đến từ nhiều trình duyệt ở những thời điểm ngẫu nhiên, không có sẵn một tập lô cố định như lúc huấn luyện. Cơ chế **Dynamic Batching** giải quyết việc này bằng một hàng đợi gom lô có hai điều kiện dừng:

- **Điều kiện số lượng (`max_batch_size`, ví dụ $B_{\max} = 8$):** Gom đủ 8 cửa sổ thì đẩy ngay vào GPU, không chờ thêm.
- **Điều kiện thời gian (`max_wait_ms`, ví dụ $35\text{ ms}$):** Nếu lưu lượng thấp và chưa đủ 8 cửa sổ, hết `35 ms` tính từ request đầu tiên thì lập tức xả lô hiện có đi chạy.

Cách kết hợp hai điều kiện này giữ cân bằng hai đầu: lúc ít người dùng không bị chờ vô hạn, lúc đông người dùng tự động gom lô đầy để tận dụng GPU. Để bảo vệ VRAM không bị tràn khi lượng truy cập tăng đột biến, tầng điều phối đặt thêm cơ chế kiểm soát áp lực ngược (**Backpressure**) bằng `asyncio.Semaphore` và hàng đợi có dung lượng giới hạn (`maxsize`): khi hàng đợi đầy vượt ngưỡng chịu tải, Server chủ động từ chối sớm bằng mã `503` để Extension kích hoạt Safe Curtain thay vì để toàn bộ Server sập OOM.

---

## 3. Đường đi của dữ liệu trong Tầng 3

### 3.1 Đường nạp Media Hướng 2 (`media_fetcher.py` → CPU Decoder Pool)

| Thành phần | Cơ chế hoạt động | Mức dùng RAM / Băng thông | Biện pháp bảo vệ |
|---|---|---|---|
| **Tải đệm (`media_fetcher.py`)** | `yt_dlp.YoutubeDL` persistent trong RAM, ưu tiên track âm thanh gốc không `dubbed`, gọi `ffmpeg` kéo đệm `20–30 s` | Video nén `240p` **~2–4 MB** + audio PCM `16 kHz` **~960 KB** / phiên | Kiểm tra regex `video_id`, Single-Flight theo `(video_id, segment_idx)`, tối đa `1` active prefetch/session, tự `kill()` `ffmpeg` cũ khi Seek |
| **Giải mã cuốn chiếu (CPU Decoder Pool)** | Chỉ giải mã RGB từ luồng `240p` nén cho đúng cửa sổ `2 s` đang cần (`16` khung hình `224 x 224`); cắt lát `8 s` overlap `2 s` cho Whisper từ cùng đệm PCM `16 kHz` | Rất thấp (không bung sẵn toàn bộ `20–30 s` ra ảnh RGB thô) | Tách ngoài Event Loop, `ffmpeg` với `shell=False`, `-protocol_whitelist` và timeout cứng |

> Lỗi `age_restricted` từ `yt-dlp` được ánh xạ thẳng thành `HARD_BLOCK (reason: "platform_age_restricted")` ngay tại tầng này mà không cần tải media hay chạy GPU.

### 3.2 Quy trình Dynamic Batching 4 bước trên GPU AV Worker

1. **Phân làn ưu tiên và gom lô:** Request ở giây `0 s` (`priority = "safe_start"`) đi vào làn ưu tiên để xả nhanh mở khóa màn che; các cửa sổ đón đầu bình thường vào Batch Window (`max_batch_size`, `max_wait_ms`).
2. **Xếp chồng và Shared Decoding:** Đưa lô $B$ cửa sổ về đúng kích thước `(B, 16, 3, 224, 224)` cho `MCG-NJU/videomae-base`, cắt thẳng 4 chỉ số `(2, 6, 10, 14)` thành `(B, 4, 3, 224, 224)` cho `google/siglip-base-patch16-224` và trích Log-Mel Spectrogram cho `MIT/ast-finetuned-audioset-10-10-0.4593`.
3. **Suy luận `FP16` một lượt:** Chạy trong ngữ cảnh `torch.inference_mode()` để tắt đồ thị gradient, thu về 3 ma trận đặc trưng `(B, 768)` và nối lại thành vector `2304` chiều cho từng cửa sổ trong lô.
4. **Tách lô về đúng phiên và chạy `causal_fusion_v3`:** Mỗi vector thứ $b \in \{1 \dots B\}$ được đẩy vào đúng `ZSET` của cặp `(session_id_b, video_id_b)` trên Redis để lấy đủ chuỗi lịch sử $(L, 2304)$ riêng của đứa trẻ đó, sau đó chạy qua `causal_fusion_v3` (`model_fp16.safetensors`) và trả kết quả về đúng `asyncio.Future` tương ứng.

---

## 4. Cô lập GPU cho Transcript và kiến trúc Tiến trình (Vá Điểm yếu #6 và #9)

### 4.1 Cạnh tranh phần cứng GPU giữa Audio-Visual và Transcript (`#6`)

Nhánh Audio-Visual chạy trên **PyTorch**, trong khi `Faster-Whisper` ở nhánh Transcript chạy trên **CTranslate2**. Nếu đặt cả hai lên chung một GPU vật lý không có cơ chế cách ly:

- Các lượt giải mã beam search (`beam_size = 5`) của `Faster-Whisper` bắn hàng loạt kernel ngắn liên tục vào hàng đợi phần cứng GPU, làm trì hoãn lượt forward pass của VideoMAE/SigLIP/AST. Nhánh AV lúc này vẫn bị trễ lây dù HTTP đã tách bất đồng bộ.
- PyTorch và CTranslate2 tự giữ hai vùng bộ nhớ đệm (caching allocator) riêng biệt và không chia sẻ thông tin cấp phát với nhau, dễ gây lỗi `CUDA Out-of-Memory` bất ngờ ngay cả khi thống kê bộ nhớ của riêng PyTorch trông vẫn an toàn.

Hướng thiết kế tiêu chuẩn:

- **Triển khai chính trên Modal Starter (`4 vCPU`, `12 GB RAM`, `T4`):** Chạy `Faster-Whisper small` (`compute_type="int8"`) cùng `ONNX INT8 RoBERTa` trên **CPU Pool riêng** (nhánh Transcript chấp nhận độ trễ `1–2.5 s`), dành trọn 100% GPU T4 cho nhánh Audio-Visual.
- **Triển khai dự phòng trên Google Colab T4 (`2 vCPU`, `16 GB VRAM` — theo Tài liệu `08`):** Vì Colab Free chỉ cấp `2 vCPU` (không đủ gánh đồng thời `ffmpeg 240p` và Whisper CPU), bật `TRANSCRIPT_DEVICE=cuda` với `faster-whisper` (`compute_type="int8_float16"`, `beam_size = 1`) và `RoBERTa FP16` (chỉ thêm `~1.5 GB` trên `16 GB` VRAM), giữ hàng đợi ưu tiên tuyệt đối cho nhánh AV.

### 4.2 Tách FastAPI Gateway khỏi GPU Worker — tránh bẫy `uvicorn --workers N` (`#9`)

Khi triển khai web Python thông thường, lập trình viên hay bật `uvicorn --workers 4` để tận dụng nhiều nhân CPU. Tuy nhiên, nếu nhúng trực tiếp các mô hình AI và Dynamic Batcher vào trong tiến trình FastAPI rồi chạy `--workers 4`, hai sự cố xảy ra ngay lập tức:

1. Bốn tiến trình sẽ nạp **4 bản sao độc lập** của VideoMAE + SigLIP + AST + `causal_fusion_v3` lên cùng một GPU, nhân 4 lần mức tiêu thụ VRAM và gây tràn bộ nhớ ngay lúc khởi động.
2. Lưu lượng đến bị chia vụn sang 4 hàng đợi gom lô tách biệt: khi có 8 người xem đồng thời, mỗi tiến trình chỉ gom được lô `B = 2` thay vì `B = 8`.

Do đó, nguyên tắc cứng là **đúng 1 tiến trình giữ mô hình trên mỗi GPU**. Ở phạm vi đồ án triển khai trên 1 GPU T4 theo [08-deployment-modal-and-selfhost.md](./08-deployment-modal-and-selfhost.md), cả Modal Starter (`max_containers=1`, `@modal.concurrent(max_inputs=64)`) lẫn Colab dự phòng (`uvicorn --workers 1`) đều chạy đúng 1 tiến trình bất đồng bộ duy nhất — vừa tránh nhân bản VRAM, vừa gom lô Dynamic Batching tập trung. Khi mở rộng lên cụm nhiều GPU về sau (`08` §7), mới tách **FastAPI Gateway** (nhiều bản sao stateless) khỏi cụm **GPU Inference Worker** (`1 Worker / 1 GPU`).
