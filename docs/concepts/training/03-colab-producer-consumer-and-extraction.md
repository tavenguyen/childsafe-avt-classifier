---
doc_id: CONCEPT-TRAIN-003
title: "Kiến trúc Producer–Consumer & Đồng bộ Checkpoint trên Colab T4"
subtitle: "Thiết kế 2 luồng song song, hàng đợi 8 video, Shared Decoding 16→4 và Batch Sync 50 tệp .pt lên Drive 5TB"
version: "0.1.0"
status: draft
date: "2026-12-12"
language: vi
scope: "Thiết kế nội bộ của colab_extractor.py: cơ chế che giấu độ trễ mạng, xử lý 3 Frozen Backbones ở FP16, kiểm tra toàn vẹn tensor và cơ chế đồng bộ lô chống nghẽn FUSE"
related: "docs/concepts/architecture/01-window-size-and-frame-sampling.md, docs/concepts/architecture/02-audio-log-mel-and-encoder-benchmark.md"
---

# Kiến trúc Producer–Consumer & Đồng bộ Checkpoint trên Colab T4

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + Reference — thiết kế kỹ thuật cho `colab_extractor.py` |
| Đối tượng đọc | Kỹ sư ML viết code trích xuất trên Google Colab |
| Mục tiêu | Tối đa hóa hiệu suất GPU T4 (~95% utilization), không tràn ổ đĩa tạm Colab và đảm bảo Resume an toàn khi phiên Colab bị ngắt |

---

## 1. Kết luận cốt lõi

> **Không để GPU T4 phải chờ mạng, và không ghi từng file lên Google Drive.** `colab_extractor.py` tách thành 2 luồng chạy song song: **Thread 1 (Producer)** kéo gối đầu tối đa **8 video** vào `/content/queue/`, còn **Thread 2 (Consumer)** giải mã chia sẻ `16 → 4` khung hình và chạy đồng thời `VideoMAE + CLIP/SigLIP + AST` ở `FP16`, xóa ngay `.mp4` sau khi kiểm tra toàn vẹn, rồi gom đủ **50 tệp `.pt`** mới đồng bộ một lần lên Google Drive 5TB.

![Kiến trúc Producer-Consumer 2 Luồng và Đồng bộ Batch trên Colab T4](./assets/fig04_colab_producer_consumer_pipeline.png)

---

## 2. Vì sao phải chạy Producer–Consumer 2 luồng?

Nếu chạy tuần tự (*Tải 1 video $\rightarrow$ Trích xuất GPU $\rightarrow$ Ghi Drive $\rightarrow$ Tải video tiếp theo*), GPU T4 sẽ bị nhàn rỗi (**idle ~40–50% thời gian**) trong lúc chờ mạng kéo video từ máy Windows. Ngược lại, khi tách 2 luồng giao tiếp qua hàng đợi giới hạn (*Bounded Queue* kích thước $Q_{\max} = 8$):

- **Che giấu độ trễ mạng:** Trong lúc GPU đang chạy trên video `#k`, Downloader đã tải xong video `#k+1 .. #k+8` vào đĩa SSD cục bộ `/content/queue/`.
- **Cơ chế Backpressure chống tràn đĩa:** Colab miễn phí/Pro có dung lượng đĩa tạm `/content/` giới hạn (~70–100 GB). Việc khóa trần **8 video** đảm bảo thư mục tạm chỉ chiếm vài trăm MB đến vài GB tại mọi thời điểm; nếu GPU xử lý chậm hơn tốc độ mạng, Downloader tự động tạm dừng chờ chỗ trống.

---

## 3. Chi tiết 2 Luồng trong `colab_extractor.py`

### 3.1 Thread 1 — Downloader (Producer)

1. Đọc danh sách `done_ids` đã có trên Drive 5TB để **bỏ qua ngay các video đã trích xuất xong** (cơ chế *Resume-Safe*).
2. Với mỗi `video_id` chưa xử lý, gửi `GET /video/<video_id>` kèm `X-Auth-Token`.
3. Tải vào tệp tạm `<video_id>.mp4.part` rồi đổi tên nguyên tử sang `<video_id>.mp4` khi hoàn tất, sau đó đẩy `video_id` vào `queue.Queue(maxsize=8)`.
4. **Retry + Exponential Backoff:** Nếu rớt kết nối hoặc gặp lỗi `5xx`/`502` từ Tunnel, đợi theo cấp số nhân (`2s → 4s → 8s → 16s`, tối đa 5 lần) và dùng header `Range: bytes=<downloaded>-` để tải tiếp từ phần dở dang.

### 3.2 Thread 2 — GPU Extractor (Consumer)

Lấy từng `video_id` từ hàng đợi và thực hiện tuần tự 4 bước trong `torch.inference_mode()` + `FP16` (`torch.cuda.amp.autocast(dtype=torch.float16)`):

1. **Cắt cửa sổ & Shared Decoding ($W = 4\text{s}$):**
   - Chia video thành $T = \lfloor \text{duration} / 4.0 \rfloor$ cửa sổ không chồng lấn (nếu video $< 4\text{s}$ vẫn giữ $T = 1$ cửa sổ đệm khung hình cuối để không mất mẫu).
   - Giải mã **đúng 1 lần** 16 khung hình chuẩn hóa `224 × 224` trải đều trong mỗi cửa sổ $4\text{s}$ cho **VideoMAE** ($\mathbf{V}_{\text{dyn}} \in \mathbb{R}^{T \times 768}$).
   - Lấy mẫu con trực tiếp **$N_{\text{CLIP}} = 4$ khung hình** từ chính 16 tấm ảnh vừa giải mã đưa qua **CLIP / SigLIP** rồi Mean Pooling ($\mathbf{V}_{\text{stat}} \in \mathbb{R}^{T \times 768}$), triệt tiêu hoàn toàn chi phí giải mã video 2 lần.
2. **Trích xuất Âm thanh (`AST` — `16 kHz`):**
   - Tách đoạn sóng âm $4\text{s}$ tại tần số `16 kHz`, chuyển Log-Mel Spectrogram qua **AST** ($\mathbf{A} \in \mathbb{R}^{T \times 768}$).
   - **Xử lý video câm:** Toàn bộ `Pornography-2K` hoặc một số clip thiếu track âm thanh được điền trực tiếp tensor `0.0` và đánh dấu `audio_valid[t] = False` để mô hình Giai đoạn 2 nhận biết qua Missing Flag.
3. **Integrity Gate (Kiểm tra toàn vẹn):**
   - Trước khi lưu `.pt`, bắt buộc xác nhận: `T >= 1`, kích thước đúng `(T, 768)` cho cả 3 luồng, và **không chứa `NaN` hay `Inf`** (`torch.isfinite(...).all()`).
   - Nếu video lỗi giải mã giữa chừng, ghi log vào `failed_videos.jsonl` để kiểm tra lại mà không làm sập toàn bộ phiên chạy.
4. **Dọn dẹp tức thì:**
   - Lưu `<video_id>.pt` (`FP16`) vào `/content/extracted_pts/` và **xóa ngay tệp `.mp4`** trong `/content/queue/` (`unlink()`).

---

## 4. Đồng bộ Checkpoint theo Lô (Batch Sync 50 tệp)

Gắn Google Drive lên Colab thực chất chạy qua tầng ảo hóa **FUSE (`google-drive-ocamlfuse`)**. Nếu ghi từng tệp `.pt` nhỏ lẻ trực tiếp vào `/content/drive/MyDrive/...`, mỗi thao tác mở/đóng file chịu độ trễ mạng RPC của Drive API, dễ gây treo luồng hoặc lỗi `Input/output error`.

Giải pháp chuẩn hóa:
1. Toàn bộ tệp `.pt` được ghi nhanh vào đĩa SSD cục bộ `/content/extracted_pts/`.
2. Cứ mỗi khi bộ đệm đạt **50 tệp `.pt`** (hoặc khi kết thúc phiên/tập dữ liệu), script nén nhẹ hoặc copy theo lô sang thư mục đích trên **Google Drive 5TB**, đồng thời cập nhật danh sách `done_ids.txt`.
3. Khi Colab hết hạn mức T4 hoặc bị ngắt giữa chừng, chỉ mất tối đa công sức của $< 50$ video chưa kịp đồng bộ; lần chạy sau chỉ cần đọc `done_ids` trên Drive và chạy tiếp phần còn lại.
