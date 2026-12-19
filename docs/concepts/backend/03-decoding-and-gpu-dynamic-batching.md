---
doc_id: CONCEPT-BACK-003
title: "Giải mã Media, Nút thắt CPU và GPU Dynamic Batching"
subtitle: "Hạ độ phân giải phía Client, Shared Decoding 16->4, gom lô động trên GPU, cô lập Transcript và bẫy đa worker"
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

1. **Hạ độ phân giải tại Client (Vá Điểm yếu #2):** Extension thu nhỏ 16 khung hình về `224 x 224` và tách âm thanh mono `16 kHz` trước khi gửi (`~80–150 KB/2 s`), triệt tiêu nút thắt giải mã H.264/VP9 trên CPU Server. Chế độ nhận clip nén chỉ dùng làm fallback qua **CPU Decoder Worker Pool** tách rời.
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

### 3.1 Hai chế độ Payload để vá Điểm yếu #2

| Tiêu chí | Chế độ chuẩn (Production Extension) | Chế độ Fallback (Dev / Test độc lập) |
|---|---|---|
| Dữ liệu gửi lên | `16` ảnh JPEG `224 x 224` + audio PCM/Opus `16 kHz` mono `2.0 s` | Đoạn clip nén ngắn (`.mp4` / `.webm`) |
| Dung lượng mỗi cửa sổ `2 s` | `~80–150 KB` | `500 KB – 4 MB` (tùy độ phân giải gốc) |
| Tải CPU trên Server | Rất thấp (chỉ giải nén 16 ảnh nhỏ `224 x 224`) | Cao (cần `ffmpeg` tách luồng hình và âm) |
| Biện pháp bảo vệ | Giới hạn `MAX_BODY_BYTES` và `PIL.Image.MAX_IMAGE_PIXELS` chống Decompression Bomb | Đẩy sang **CPU Decoder Pool** riêng, gọi `ffmpeg` với `shell=False`, `-protocol_whitelist pipe,file` và timeout cứng |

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

- **Triển khai chuẩn (Production):** Chạy `Faster-Whisper` (`compute_type="int8"`) cùng `ONNX INT8 RoBERTa` trên **CPU Pool riêng** (vì nhánh Transcript chấp nhận độ trễ `1–2.5 s`) hoặc trên một GPU / MIG slice tách biệt, dành trọn 100% GPU cho nhánh Audio-Visual.
- **Triển khai tối giản trên 1 GPU duy nhất (máy demo đồ án):** Ép `Faster-Whisper` dùng `compute_type="int8_float16"`, `beam_size = 1` (greedy decoding), giới hạn phần trăm VRAM cho tiến trình PyTorch bằng `torch.cuda.set_per_process_memory_fraction`, và chỉ cho phép Transcript chạy khi hàng đợi lô AV rỗng (concurrency = 1).

### 4.2 Tách FastAPI Gateway khỏi GPU Worker — tránh bẫy `uvicorn --workers N` (`#9`)

Khi triển khai web Python thông thường, lập trình viên hay bật `uvicorn --workers 4` để tận dụng nhiều nhân CPU. Tuy nhiên, nếu nhúng trực tiếp các mô hình AI và Dynamic Batcher vào trong tiến trình FastAPI rồi chạy `--workers 4`, hai sự cố xảy ra ngay lập tức:

1. Bốn tiến trình sẽ nạp **4 bản sao độc lập** của VideoMAE + SigLIP + AST + `causal_fusion_v3` lên cùng một GPU, nhân 4 lần mức tiêu thụ VRAM và gây tràn bộ nhớ ngay lúc khởi động.
2. Lưu lượng đến bị chia vụn sang 4 hàng đợi gom lô tách biệt: khi có 8 người xem đồng thời, mỗi tiến trình chỉ gom được lô `B = 2` thay vì `B = 8`.

Do đó, kiến trúc đích tách làm hai loại tiến trình: **FastAPI Gateway** (nhẹ, không chứa trọng số mô hình, có thể chạy nhiều bản sao sau Load Balancer) giao tiếp qua hàng đợi nội bộ (ZeroMQ / Redis Streams / IPC) với **GPU Inference Worker** theo tỷ lệ đúng **1 Worker / 1 GPU**. Ở quy mô nhỏ dùng 1 GPU đơn lẻ, chạy 1 tiến trình `uvicorn --workers 1` bất đồng bộ đã đủ phục vụ hàng nghìn kết nối HTTP song song mà không làm phân mảnh lô.
