---
doc_id: CONCEPT-BACK-005
title: "Stress Test, Đo Hiệu năng và Chọn Batch Size Tối ưu"
subtitle: "Tail Latency (P50/P95/P99), Throughput, Peak VRAM, Saturation Point và quy trình quét lưới (B_max, t_wait)"
version: "0.1.0"
status: draft
date: "2026-12-19"
language: vi
scope: "Kiến thức nền tảng về đo đạc hiệu năng hệ thống ML Serving và hướng dẫn thực hiện kịch bản Stress Test trên GPU thật"
related: "docs/concepts/backend/00-backend-architecture-overview.md, docs/concepts/backend/03-decoding-and-gpu-dynamic-batching.md"
---

# Stress Test, Đo Hiệu năng và Chọn Batch Size Tối ưu

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | How-to + Explanation |
| Đối tượng đọc | Sinh viên nghiên cứu ML, kỹ sư Backend chuẩn bị thực nghiệm báo cáo |
| Mục tiêu | Hiểu đúng bốn chỉ số đo hiệu năng hệ thống suy luận và biết cách chạy Stress Test trên GPU thật để chốt cặp `(max_batch_size, max_wait_ms)` có bằng chứng định lượng |
| Tài liệu liên quan | [03-decoding-and-gpu-dynamic-batching.md](./03-decoding-and-gpu-dynamic-batching.md) · [06-api-contract-and-code-blueprint.md](./06-api-contract-and-code-blueprint.md) |

---

## 1. Kết luận trước

Kích thước lô tối ưu `(max_batch_size, max_wait_ms)` không được đoán bằng cảm tính mà phải xác định bằng **Stress Test tự động** ngay trên GPU triển khai với dữ liệu media thật. Quy tắc chọn cấu hình mặc định là: **chọn cặp cho Throughput cao nhất nhưng bắt buộc giữ $P_{95}\text{ Latency} \le 500\text{ ms}$ và Peak VRAM dưới ngưỡng an toàn OOM**. Nếu cần tăng sức chứa cho nhiều người xem hơn, giữ nguyên cấu hình độ trễ thấp đó và nhân bản thêm GPU Worker (Horizontal Scaling) thay vì tăng kích thước lô làm vỡ đệm Look-ahead.

![Phân tích Stress Test chọn kích thước lô tối ưu trên GPU](./assets/fig06_stress_test_latency_throughput.png)

---

## 2. Kiến thức nền tảng về Đo hiệu năng ML Serving

### 2.1 Latency, Throughput và lý do không dùng Average Latency

Hai thước đo cơ bản của mọi Backend API:

- **Latency (Độ trễ — ms):** Thời gian một request đơn lẻ đi từ lúc Extension gửi đi cho tới khi nhận đủ JSON trả về (bao gồm truyền mạng, giải mã, thời gian nằm chờ trong Batch Window và thời gian chạy GPU).
- **Throughput (Thông lượng — cửa sổ/giây):** Tổng số cửa sổ `2.0 s` mà Server xử lý xong trong 1 giây. Vì mỗi video phát tốc độ `1.0x` tạo ra `0.5` cửa sổ/giây, một Server đạt Throughput `120 cửa sổ/giây` về lý thuyết gánh được tối đa `240` video đang phát song song (chưa tính Cache Hit giúp tăng sức chứa lên gấp nhiều lần).

Trong báo cáo kỹ thuật, **không bao giờ chỉ báo cáo Average Latency (độ trễ trung bình)** vì giá trị trung bình che giấu các ca bị trễ nặng (*tail latency*). Giả sử 90 request trả trong `150 ms` nhưng 10 request bị nghẽn hàng đợi lên `1.200 ms`, giá trị trung bình chỉ là `255 ms` nghe có vẻ ổn, nhưng thực tế cứ 10 cửa sổ lại có 1 cửa sổ bị đứng màn che.

Thay vào đó, hệ thống bắt buộc đo ba mốc phân vị (**Percentiles**):

- **$P_{50}$ (Median):** 50% số request nhanh hơn mốc này — phản ánh tốc độ điển hình.
- **$P_{95}$:** 95% số request nhanh hơn mốc này — **chỉ số ràng buộc cứng** của ChildSafe (`<= 500 ms`).
- **$P_{99}$:** 99% số request nhanh hơn mốc này — phát hiện sớm các gai trễ bất thường do GC, giải mã CPU hoặc cạnh tranh Redis.

### 2.2 Bốn quy tắc bắt buộc khi đo thời gian trên GPU PyTorch

1. **Làm nóng GPU (CUDA Warmup):** 5–10 lượt chạy đầu tiên luôn chậm hơn nhiều do CUDA phải nạp thư viện cuDNN, biên dịch kernel và cấp phát vùng nhớ đệm. Mọi phép đo chỉ bắt đầu sau khi đã hoàn tất Warmup.
2. **Đồng bộ hóa bằng `torch.cuda.synchronize()`:** Lệnh gọi model trong PyTorch trên GPU chạy bất đồng bộ với CPU — CPU chỉ đẩy lệnh vào hàng đợi GPU rồi chạy tiếp sang dòng code sau ngay lập tức. Nếu bấm giờ bằng `time.perf_counter()` mà quên gọi `torch.cuda.synchronize()` ngay trước khi bắt đầu và ngay trước khi dừng đồng hồ, thời gian đo được sẽ sai lệch hoàn toàn (chỉ đo thời gian đẩy lệnh chứ không đo thời gian GPU tính xong).
3. **Đo đỉnh bộ nhớ bằng `torch.cuda.max_memory_allocated()`:** Reset bằng `torch.cuda.reset_peak_memory_stats()` trước mỗi cấu hình $B$ để ghi nhận chính xác đỉnh VRAM thực tế, đồng thời chừa biên an toàn `20–25%` so với tổng VRAM vật lý (đặc biệt nếu có CTranslate2 chạy cùng máy).
4. **Dùng dữ liệu đầu vào thật, không dùng `torch.randn`:** Tensor ngẫu nhiên bỏ qua hoàn toàn chi phí mạng, `yt-dlp`/prefetch (ở Cold-Start), giải mã RGB từ luồng `240p` nén, tách Log-Mel Spectrogram và đọc/ghi Redis — những thành phần thực tế chiếm tỷ trọng lớn trong độ trễ đầu cuối.

### 2.3 Điểm bão hòa GPU (Saturation Point) và Đánh đổi Cấu hình A vs. Cấu hình B

Khi tăng dần $B \in \{1, 2, 4, 8, 16, 32\}$, ban đầu Throughput tăng gần tuyến tính còn $P_{95}$ tăng rất nhẹ vì GPU còn nhiều nhân rảnh. Tới một mốc nhất định gọi là **Điểm bão hòa (Saturation Point)**, toàn bộ nhân GPU đã chạy hết công suất: nếu tiếp tục tăng gấp đôi $B$ (ví dụ từ `16` lên `32`), Throughput chỉ nhích thêm rất ít (từ `178` lên `200 win/s`), trong khi thời gian chờ gom lô và thời gian tính cả lô lớn làm $P_{95}$ vọt mạnh qua trần `500 ms`.

Xét ví dụ đánh đổi giữa hai cấu hình trong Hình 6:

| Cấu hình | $B_{\max}$ | Throughput | $P_{95}$ Latency | Peak VRAM | Quyết định |
|---|---|---|---|---|---|
| **Cấu hình A** | `32` | `200 cửa sổ/giây` | `800 ms` (vượt trần `500 ms`) | `14.2 GB` (sát ngưỡng OOM 16 GB) | **Loại** — làm vỡ Look-ahead Buffering, gây giật/bật Safe Curtain liên tục |
| **Cấu hình B** | `8` | `120 cửa sổ/giây` | `280 ms` (đạt $\le 500\text{ ms}$) | `5.4 GB` (an toàn) | **Chọn làm mặc định** — bảo toàn trải nghiệm xem; khi cần tải cao hơn thì chạy thêm bản sao GPU Worker (Horizontal Scaling) |

---

## 3. Quy trình 5 bước chạy Stress Test cho báo cáo

Khi triển khai xong Backend API (Đợt 2) trên máy chủ có GPU đích, chạy kịch bản đo tự động (bằng `scripts/benchmark_backend_batching.py` kết hợp `asyncio` + `httpx` hoặc `Locust` / `k6`) theo đúng trình tự sau (phản ánh **Hướng 2**, không còn upload 16 ảnh JPEG từ Client):

1. **Chuẩn bị tập mẫu thật và tách 2 kịch bản đo theo Tài liệu `08` (tránh YouTube `429` trên 1 container Modal `max_containers=1`):**
   - **Kịch bản A — Live Prefetch Cold-Start (`1–5` người dùng đồng thời):** Chọn video thật chưa cache để đo tổng thời gian từ `POST /api/v1/video/prepare` (chạy `yt-dlp` + kéo đoạn đệm đầu vào RAM) tới khi trả cửa sổ `W0` (đối chiếu với **`cold_start_timeout = 8 s`**), đồng thời đo riêng thời gian container Modal thức dậy từ trạng thái ngủ (đối chiếu với **`waking_up_timeout = 35 s`**).
   - **Kịch bản B — GPU Dynamic Batching Benchmark (`5, 10, 20, 40` request đồng thời):** Đọc trực tiếp từ bộ đệm RAM / `/demo-cache` (không bắn `40` luồng `yt-dlp` ra YouTube trên `4 vCPU`), gán `session_id` ngẫu nhiên để ép **100% Cache Miss** ở tầng suy luận `av_v3`, đo đúng độ trễ giải mã cuốn chiếu `240p` + GPU batching + `memory_store` (đối chiếu với **$P_{95} \le 500\text{ ms}$** và **`steady_state_timeout = 3 s`**).
2. **Khởi động hệ thống và kiểm tra `/readyz`:** Đảm bảo GPU Worker đã nạp `runs/causal_fusion_v3/model_fp16.safetensors` cùng 3 backbone và hoàn tất Warmup.
3. **Quét lưới cấu hình `(max_batch_size, max_wait_ms)`:**
   - $B_{\max} \in \{1, 2, 4, 8, 16, 32\}$
   - $t_{\text{wait}} \in \{20\text{ ms}, 35\text{ ms}, 50\text{ ms}\}$
   - Các mức tải đồng thời (Concurrent Requests ở Kịch bản B): `5, 10, 20, 40` luồng suy luận song song (tạm tắt Rate Limit ở môi trường benchmark riêng để đo đúng trần công suất GPU).
4. **Ghi nhận bảng kết quả chuẩn hóa:** Với mỗi cặp cấu hình, chạy ổn định tối thiểu `60 s` và xuất file CSV/JSON gồm: `phase` (`cold_start` / `steady_state`), `concurrency`, `B_max`, `t_wait_ms`, `p50_ms`, `p95_ms`, `p99_ms`, `throughput_win_per_s`, `peak_vram_gb`, `ram_buffer_mb_per_session`, `error_rate_503_504`.
5. **Tách riêng phép đo Cache Hit và Cache Miss:** Chạy thêm 1 kịch bản mô phỏng phân phối thực tế (ví dụ 70% Cache Hit trên video phổ biến, 30% Cache Miss) để đưa cả hai nhóm số liệu vào chương Thực nghiệm Hiệu năng của báo cáo.
6. **Kiểm chứng độ nhạy phân giải nguồn (`144p / 240p / 360p`):** Đo so sánh băng thông tải, mức RAM đệm `20–30 s`, thời gian giải mã CPU và độ lệch điểm xác suất (`Macro PR-AUC`, `Macro F2`) của `causal_fusion_v3` khi kéo nguồn `144p`, `240p` và `360p` trước khi phóng xuống `224 x 224` — xác nhận `240p` là điểm cân bằng tối ưu giữa chất lượng nhận diện và chi phí RAM/băng thông.
