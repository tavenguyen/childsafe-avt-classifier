---
doc_id: CONCEPT-ARCH-007
title: "Điểm nghẽn Vận hành Thực tế & Tối ưu Suy luận Online"
subtitle: "Giới hạn cửa sổ lịch sử L, Shared Decoding + Mini-Batching và Bộ lọc Hysteresis"
version: "0.1.0"
status: draft
date: "2026-12-11"
language: vi
scope: "Ba điểm yếu chí mạng khi chạy thực tế trên YouTube: bùng nổ O(T^2), độ trễ 3 Frozen Backbones, và nhiễu nhảy điểm đơn lẻ khi bỏ Top-K MIL"
related: "docs/00-idea.md (mục 5.3–5.6, DD-18, A-17, A-18), docs/concepts/architecture/04-look-ahead-buffering.md, docs/concepts/architecture/06-weakly-supervised-mil-and-topk-head.md"
---

# Điểm nghẽn Vận hành Thực tế & Tối ưu Suy luận Online

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation — giải thích giải pháp tối ưu suy luận thời gian thực |
| Đối tượng đọc | Nhóm nghiên cứu, kỹ sư ML, kỹ sư Backend & Web Extension |
| Mục tiêu | Giải quyết 3 điểm nghẽn thực tế: tràn VRAM $\mathcal{O}(T^2)$ ở video dài, cổ chai độ trễ 3 backbone đóng băng và báo động giả do nhảy điểm đơn lẻ |
| Tài liệu liên quan | Look-ahead Buffering: [04-look-ahead-buffering.md](./04-look-ahead-buffering.md) · Tổng quan: [00-architecture-overview.md](./00-architecture-overview.md) |

---

## 1. Điểm nghẽn 1: Bùng nổ $\mathcal{O}(T^2)$ trên video dài & FIFO Sliding Buffer

> **Kết luận trước:** Giữ toàn bộ lịch sử từ đầu video làm ma trận Attention phình to theo $\mathcal{O}(T^2)$ (phút 60 có $T=900 \Rightarrow 810.000$ ô). Hệ thống khóa vùng nhớ trượt cố định **$L$ cửa sổ gần nhất** trên Server để chi phí luôn là $\mathcal{O}(L^2)$ không đổi.

| Biên giới hạn | Ràng buộc vật lý & mô hình | Mốc thiết kế |
|---|---|---|
| **Chặn dưới ($L_{\min}$)** | Đủ dài để bắt trọn độ lệch pha Audio–Visual ($1\text{–}2$ cửa sổ $\approx 4\text{–}8\text{s}$) | $L_{\min} \ge 3\text{–}4$ cửa sổ ($12\text{–}16\text{s}$) |
| **Chặn trên ($L_{\max}$)** | Khớp độ dài chuỗi lúc huấn luyện (tránh vượt dải Positional Encoding) và giữ độ trễ $< 1\text{–}2\text{ ms}$ | Quét Ablation $L \in \{4, 8, 16, 32\}$; chọn điểm bão hòa Macro PR-AUC |

![Bùng nổ O(T^2), đường cong Ablation L và kiến trúc Client-Server FIFO Sliding Buffer](./assets/fig21_sliding_buffer_fifo_and_ablation.png)

### Quy tắc đồng bộ Client–Server & Xử lý Tua video (Seek Reset)

1. **Extension (Client):** Chỉ gửi đúng **1 đoạn video mới nhất** ($W_t$) kèm `video_id` lên API — tuyệt đối không gửi lại $L-1$ đoạn cũ để tiết kiệm băng thông.
2. **Backend API (Server):** Trích xuất vector cho $W_t$, đẩy vào **hàng đợi FIFO trượt (Session Queue)** độ dài $L$ (tự động đẩy $t - L$ ra ngoài).
3. **Xử lý khi trẻ tua video (`Seek / Scrub`):** Nếu $|t_{\text{new}} - t_{\text{prev}}| > 1$ (hoặc cờ `seek=true`), Server **xóa sạch hàng đợi (Flush Queue)** trước khi nạp đoạn mới để không trộn ngữ cảnh của hai cảnh cách xa nhau.

---

## 2. Điểm nghẽn 2: Độ trễ & Domain Gap của 3 Backbone đóng băng

Chạy đồng thời `VideoMAE` ($1.568$ tokens qua 16 frames), `CLIP/SigLIP` và `AST` trên GPU tầm trung dễ đẩy độ trễ lên sát ngưỡng cửa sổ $W = 4\text{s}$, đồng thời đóng băng trọng số tạo ra khoảng cách miền với hoạt hình *Elsagate*.

| Biện pháp tối ưu | Cơ chế thực hiện | Lợi ích chính |
|---|---|---|
| **Shared Video Decoding** | Giải mã đúng 1 lần `16 × 3 × 224 × 224` cho VideoMAE, trích mẫu con $N_{\text{CLIP}}$ (ước của 16) sang CLIP | Triệt tiêu chi phí giải mã video hai lần |
| **Tối ưu thực thi GPU** | `torch.inference_mode()` + `FP16` + chạy song song Audio/Visual trên các CUDA stream | Giảm VRAM và rút ngắn $T_{\text{total}}$ |
| **Look-ahead Mini-Batching** | Giây `0s` gửi $B = 1$ (Safe Start UX); khi đang phát, gom **$B = 2\text{–}3$ cửa sổ** từ buffer tải trước | Tăng thông lượng GPU (batch $3 \approx$ chạy 1) & giảm $2\text{–}3\times$ số request HTTP |
| **Thích ứng miền nhẹ (tùy chọn)** | Mở khóa 1–2 block cuối hoặc gắn Adapter nhỏ nếu Recall trên *Elsagate* chưa đạt | Thu hẹp Domain Gap người thật – hoạt hình mà không tràn VRAM |

---

## 3. Điểm nghẽn 3: Nhảy điểm đơn lẻ khi bỏ $\text{Top-}K$ (Hysteresis Check)

Lúc chạy thật, mô hình chấm trực tiếp từng cửa sổ $t$ đơn lẻ (không có $\text{Top-}K$). Nếu một cảnh chuyển cảnh hoặc chớp sáng làm $p_t$ nhảy vọt lên `0.75` trong đúng 1 cửa sổ rồi tụt về `0.1`, ngưỡng đơn sẽ gây báo động giả (False Positive).

![Look-ahead Mini-Batching và Bộ lọc Hysteresis Persistence Check](./assets/fig22_minibatch_lookahead_and_hysteresis.png)

### Quy tắc hậu xử lý 2 ngưỡng + Calibration

Trước khi đưa vào bộ lọc trên hàng đợi Look-ahead, xác suất của mỗi nhãn được **hiệu chỉnh (Temperature Scaling)** trên tập validation để đồng đều giữa các nhãn:

- **Ngưỡng cứng tức thì ($\tau_{\text{high}}$, ví dụ $\ge 0.85$):** Kích hoạt **Hard Block ngay lập tức** chỉ với 1 cửa sổ (áp dụng cho cảnh bạo lực, máu me hoặc nhạy cảm rõ rệt).
- **Ngưỡng nghi ngờ liên tiếp ($\tau_{\text{med}}$, ví dụ $0.55 \le p_t < 0.85$):** Chỉ kích hoạt **Hard Block** khi có **2 cửa sổ liên tiếp** cùng vượt $\tau_{\text{med}}$ — triệt tiêu hoàn toàn nhiễu đơn lẻ mà vẫn khóa kịp trước khi Playhead chạm cảnh vi phạm.
