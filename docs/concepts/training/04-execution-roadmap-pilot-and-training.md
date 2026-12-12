---
doc_id: CONCEPT-TRAIN-004
title: "Lộ trình Thực thi: Pilot Benchmark, 4 Phiên Trích xuất & Huấn luyện"
subtitle: "Quy trình từng bước từ chạy thử 20 video, đo công thức điểm nghẽn đến huấn luyện train_fusion.py và Ablation Study"
version: "0.1.0"
status: draft
date: "2026-12-12"
language: vi
scope: "Hướng dẫn thực thi 3 bước: Pilot Benchmark 20 video, chia 4 phiên trích xuất trên Colab T4, huấn luyện Online Causal Network, đánh giá Macro PR-AUC / F2-score và Ablation L"
related: "docs/concepts/architecture/05-visual-fusion-and-causal-conv1d.md, docs/concepts/architecture/06-weakly-supervised-mil-and-topk-head.md, docs/concepts/architecture/07-production-bottlenecks-and-runtime-optimization.md"
---

# Lộ trình Thực thi: Pilot Benchmark, 4 Phiên Trích xuất & Huấn luyện

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | How-to Guide + Explanation — lộ trình vận hành chuẩn bị và huấn luyện mô hình |
| Đối tượng đọc | Kỹ sư ML trực tiếp chạy pipeline trên Windows và Google Colab |
| Mục tiêu | Định lượng chính xác thời gian trước khi chạy đại trà, hoàn tất trích xuất 4 tập dữ liệu không mất dữ liệu và huấn luyện/đánh giá mô hình lõi |

---

## 1. Kết luận cốt lõi

> **Đo trước khi chạy lớn:** Bước 1 chạy thử **20 video phân tầng (`pilot_manifest.json`)** trong **~3–5 phút** để đo chính xác tốc độ tải $V_{\text{net}}$ (MB/s) và năng lực GPU $S_{\text{gpu}}$, qua đó biết ngay hệ thống đang bị nghẽn mạng hay nghẽn GPU. Bước 2 trích xuất theo **4 phiên độc lập** từ tập nhỏ đến lớn. Bước 3 huấn luyện `train_fusion.py` trên **~1,5–3 GB** `.pt` trong **~20–30 phút**, chốt kích thước bộ đệm trượt $L \in \{4, 8, 16\}$ trước khi xuất trọng số `FP16`.

![Lộ trình Thực thi 3 Bước và Phân tích Điểm nghẽn Pilot Benchmark](./assets/fig05_execution_roadmap_and_bottleneck_math.png)

---

## 2. Bước 1 — Chạy Pilot Benchmark (20 video — ~3–5 phút)

Mục đích của Pilot là thu thập 2 tham số thực nghiệm trên chính đường truyền nhà bạn + GPU T4 của phiên Colab hôm đó:

1. **Tốc độ mạng thực tế qua Tunnel ($V_{\text{net}}$, đơn vị $\text{MB/s}$):**
   $$V_{\text{net}} = \frac{\text{Tổng dung lượng 20 video (MB)}}{\text{Tổng thời gian tải của Thread 1 (s)}}$$
2. **Hệ số xử lý GPU T4 ($S_{\text{gpu}}$, đơn vị $\text{giờ video / giờ chạy thực tế}$):**
   $$S_{\text{gpu}} = \frac{\text{Tổng thời lượng 20 video (giờ)}}{\text{Tổng thời gian trích xuất của Thread 2 (giờ)}}$$

### Công thức dự toán thời gian toàn cục ($545,71\text{h}$ / $157,73\text{ GB}$)

Nhờ cơ chế Producer–Consumer chạy song song, tổng thời gian thực tế xấp xỉ giá trị lớn hơn giữa thời gian mạng và thời gian GPU:

$$T_{\text{net}} = \frac{157,73 \times 1024}{V_{\text{net}} \times 3600}\ (\text{giờ}), \qquad T_{\text{gpu}} = \frac{545,71}{S_{\text{gpu}}}\ (\text{giờ}), \qquad T_{\text{total}} \approx \max(T_{\text{net}}, T_{\text{gpu}})$$

- **Nếu $T_{\text{net}} > T_{\text{gpu}}$ (Network-Bound):** GPU T4 phải chờ tải. Giải pháp trước khi chạy Bước 2 là cắm dây LAN trực tiếp thay Wi-Fi hoặc kiểm tra lại băng thông upload của gói mạng.
- **Nếu $T_{\text{gpu}} \ge T_{\text{net}}$ (GPU-Bound):** Đường truyền đã đủ nhanh để nuôi bão hòa T4; có thể yên tâm chạy 4 phiên liên tiếp.

---

## 3. Bước 2 — Trích xuất Đặc trưng Toàn bộ Dữ liệu (4 Phiên Độc lập)

Thứ tự chạy được sắp xếp từ tập nhỏ nhất đến lớn nhất để kiểm soát rủi ro và dễ chia ca theo giới hạn thời gian mỗi phiên Colab:

| Phiên | Tập dữ liệu | Số lượng & Dung lượng | Điểm lưu ý đặc thù khi trích xuất |
|---|---|---|---|
| **Phiên 1** | `disturbed-youtube-kids` | **446** videos — **15,47 GB** (`79,46h`) | Video dài trung bình (~10,7 phút/video); kiểm tra kỹ HTTP Range Resume |
| **Phiên 2** | `elsagate` | **2.964** videos — **31,36 GB** (`149,17h`) | Giữ nguyên ranh giới `train` / `test` (609 video test) trong metadata |
| **Phiên 3** | `pornography-2k` | **2.000** videos — **44,82 GB** (`140,94h`) | Đa số là video câm $\rightarrow$ AST điền vector `0.0` và `audio_valid = False` |
| **Phiên 4** | `xd-violence` | **3.754** videos — **66,08 GB** (`176,14h`) | Tập lớn nhất; tận dụng đồng bộ lô 50 tệp `.pt` để Resume nếu hết hạn mức GPU |

> [!TIP]
> **Kiểm tra hậu trích xuất (`dataset-audit`):** Sau khi hoàn tất cả 4 phiên, chạy bước kiểm định nhanh trên thư mục `.pt` để xác nhận đủ 9.164 tệp, không có tệp nào bị `mask = [0, 0, 0]`, không rò rỉ `video_id` giữa `train` và `test`, và tỷ lệ `NaN` bằng `0`.

---

## 4. Bước 3 — Huấn luyện & Kiểm thử Mô hình Lõi (`train_fusion.py`)

Khi toàn bộ `~1,5–3 GB` tệp `.pt` đã nằm an toàn trên Google Drive 5TB:

### 4.1 Nạp dữ liệu & Kiến trúc mạng
1. Đầu phiên Colab, copy toàn bộ thư mục `.pt` từ Drive sang SSD cục bộ `/content/pt_cache/` (chỉ mất vài chục giây cho ~2 GB) để tránh đọc chậm qua FUSE trong lúc lặp nhiều epoch.
2. Mô hình lõi nhận đầu vào `(V_dyn, V_stat, A)` và chạy qua 4 tầng nhân quả (chi tiết toán học xem [05-visual-fusion-and-causal-conv1d.md](../architecture/05-visual-fusion-and-causal-conv1d.md) và [03-cross-modal-attention.md](../architecture/03-cross-modal-attention.md)):
   - **Gộp Thị giác & Chiếu Nhân quả:** `LayerNorm` + nối $[\mathbf{V}_{\text{dyn}}, \mathbf{V}_{\text{stat}}] \in \mathbb{R}^{T \times 1536}$; đưa qua 2 nhánh **Causal Conv1D** độc lập (*Left Causal Padding* $k=3$, không Max Pooling) $\rightarrow d = 256$ + Positional Encoding.
   - **Hợp nhất Chéo Nhân quả:** 2 nhánh chú ý chéo đối xứng ($A \rightarrow V$ và $V \rightarrow A$) gắn mặt nạ tương lai $-\infty$ (*Causal Attention Mask*) $\rightarrow$ nối thành $T \times 512$.
   - **Chuỗi thời gian Nhân quả:** 1D Causal Convolution tổng hợp diễn biến theo trục thời gian.
   - **Đầu ra Top-K MIL + Masked BCE:** `Linear + Sigmoid` $\rightarrow T \times 3$. Chọn trung bình $K = \lfloor \frac{T}{16} \rfloor + 1$ cửa sổ cao điểm nhất cho mỗi nhãn khi huấn luyện, kết hợp **Modality Dropout** trên luồng âm thanh (giúp mô hình không sụp đổ khi gặp video câm hoặc nhiễu).

### 4.2 Đánh giá Độc lập & Ablation Study

- **Tập kiểm thử độc lập:** Đánh giá tách biệt trên `Elsagate test-set` và `XD-Violence test-set` (cùng tập validation của `Pornography-2K` và `Disturbed YT Kids` tách theo `video_id`).
- **Thước đo bắt buộc:** **Macro PR-AUC** (nhạy với mất cân bằng lớp) và **Macro $F_2$-score** ($\beta = 2$, ưu tiên Recall để không bỏ sót nội dung nguy hại cho trẻ em).
- **Ablation Study cho bộ đệm trượt $L$:** Chạy so sánh $L \in \{4, 8, 16\}$ cửa sổ ($16\text{s}, 32\text{s}, 64\text{s}$) lúc suy luận để kiểm chứng điểm bão hòa ở **$L = 8$** ($32\text{s}$, độ phức tạp cố định $\mathcal{O}(L^2)$).
- **Đóng gói xuất xưởng:** Hiệu chỉnh xác suất (*Temperature Scaling* trên tập validation) và xuất trọng số `FP16` đưa vào Backend Inference.
