---
doc_id: CONCEPT-ARCH-005
title: "Hợp nhất Thị giác & Tầng Chiếu Causal Conv1D"
subtitle: "Cách ghép 2 đặc trưng ảnh với 1 đặc trưng âm thanh và khóa nhân quả từ cửa sổ đầu tiên"
version: "0.1.0"
status: draft
date: "2026-12-11"
language: vi
scope: "Tư duy chọn kiến trúc 2 luồng (Hướng A) thay cho 3 luồng (Hướng B), chuẩn hóa trước Concat, cờ khuyết âm thanh và cơ chế Left Causal Padding của Conv1D"
related: "docs/00-idea.md (mục 3.5, 3.6, DD-17), docs/concepts/architecture/00-architecture-overview.md, docs/concepts/architecture/03-cross-modal-attention.md"
---

# Hợp nhất Thị giác & Tầng Chiếu Causal Conv1D

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation — giải thích thiết kế tầng chiếu đầu vào sau 3 Backbone |
| Đối tượng đọc | Nhóm nghiên cứu và kỹ sư ML |
| Mục tiêu | Hiểu lý do gộp nội bộ Thị giác thành 2 luồng $V \leftrightarrow A$, vai trò của `LayerNorm` + cờ khuyết modality, và cách `Causal Conv1D` giữ tính trực tuyến từ giây `0s` |
| Tài liệu liên quan | Tiếp nối: [03-cross-modal-attention.md](./03-cross-modal-attention.md) · Tổng quan: [00-architecture-overview.md](./00-architecture-overview.md) |

---

## 1. Tư duy 2 luồng (Hướng A) thay vì 3 luồng (Hướng B)

> **Kết luận trước:** `Cross-Modal Attention` sinh ra để bắt cặp các tín hiệu **khác giác quan** bị lệch pha thời gian. Vì $\mathbf{v}_{\text{dyn}}$ (VideoMAE) và $\mathbf{v}_{\text{stat}}$ (CLIP/SigLIP) cùng trích từ một khối $N = 16$ khung hình trong cửa sổ $W$, chúng đã đồng bộ sẵn — nên gộp thành 1 luồng **Visual thống nhất** trước khi kiểm chứng chéo với **Audio**.

| Tiêu chí | Hướng A — Gộp Thị giác trước (Chọn) | Hướng B — Tách 3 luồng (Loại) |
|---|---|---|
| Cách ghép đầu vào | `Concat(v_dyn, v_stat)` $\rightarrow 1 \times 1536$ | Giữ riêng 3 chuỗi `768` |
| Số khối Cross-Modal Attention | **2 khối** ($A \rightarrow V$ và $V \rightarrow A$) | **6 khối** (gấp $3\times$ tham số & độ trễ) |
| Hiệu quả giải lệch pha | Chỉ giải đúng bài toán lệch pha Hình–Tiếng | 2 khối $V_{\text{dyn}} \leftrightarrow V_{\text{stat}}$ dư thừa |

![Tư duy hợp nhất 3 đặc trưng: Hướng A 2 luồng vs Hướng B 3 luồng](./assets/fig17_visual_fusion_2stream_vs_3stream.png)

### Hai bước vệ sinh vector trước khi vào `Conv1D`

1. **Chuẩn hóa phân phối (`LayerNorm`) trước khi Concat:** VideoMAE và CLIP/SigLIP được tiền huấn luyện khác mục tiêu nên thang độ lớn (scale) của $\mathbf{v}_{\text{dyn}}$ và $\mathbf{v}_{\text{stat}}$ thường lệch nhau. Áp `LayerNorm` độc lập cho từng vector `1 × 768` trước khi nối thành `1 × 1536` giúp một nhánh không áp đảo gradient của nhánh còn lại.
2. **Cờ đánh dấu khuyết âm thanh (Missing-Modality Indicator):** Nếu video không có track audio, chỉ điền vector `0` khiến mạng nhầm *"không có tiếng"* với *"cảnh im lặng rùng rợn"*. Cộng thêm một embedding cờ `m_audio ∈ {0, 1}` (hoặc nối 1 chiều cờ) vào luồng âm thanh trước lớp chiếu để tách bạch hai trạng thái.

---

## 2. Dòng chảy từ 1 cửa sổ sang chuỗi $T$ cửa sổ

Một cửa sổ $W$ tạo ra vector `1 × 1536` (Visual) và `1 × 768` (Audio). Để `Conv1D` trượt được, các cửa sổ liên tiếp xếp chồng thành ma trận chuỗi:

$$\begin{aligned}
\text{Visual: } & (T \times 768) \oplus (T \times 768) \xrightarrow{\text{LayerNorm + Concat}} (T \times 1536) \xrightarrow{\text{Causal Conv1D }(k=3)} (T \times 256) \\
\text{Audio: } & (T \times 768) \xrightarrow{\text{LayerNorm + Missing Flag + Causal Conv1D }(k=3)} (T \times 256)
\end{aligned}$$

| Khía cạnh | CNN 2D truyền thống (ResNet/VGG) | 1 lớp `Conv1D` kiểu MulT (Dùng ở đây) |
|---|---|---|
| Chiều trượt | 2D trên không gian $(H \times W)$ điểm ảnh | **1D dọc trục thời gian $T$** (không trượt ngang chiều `1536`) |
| Max Pooling | Lặp `Conv -> MaxPool` làm co nhỏ kích thước | **Không dùng Max Pooling** — giữ nguyên độ dài $T$ |
| Vai trò | Trích xuất vật thể từ ảnh thô | Gom ngữ cảnh $k=3$ cửa sổ lân cận & nén chiều về $d = 256$ |

---

## 3. Causal `Conv1D` vs Standard `Conv1D`

> **Kết luận trước:** Khi huấn luyện (Offline) ta có trọn bảng $T \times 1536$, nhưng khi chạy trên YouTube (Online) chuỗi $T$ tăng dần từ $1, 2, \dots, t$. Nếu dùng đệm đối xứng, mô hình nhìn trộm $t+1$ lúc học và bị **treo ở giây `0s`** ($T = 1$) vì chưa có cửa sổ số $2$.

![Phân biệt CNN 2D vs Conv1D và Standard Padding vs Left Causal Padding](./assets/fig18_causal_conv1d_vs_standard.png)

### Ba chốt chặn nhân quả (Online Causal) toàn tuyến

| Vị trí trong mạng | Cơ chế khóa tương lai | Ý nghĩa vận hành |
|---|---|---|
| **1. Tầng Chiếu (`Causal Conv1D`)** | Chèn $k - 1$ cột `0` bên trái, cắt bỏ $k - 1$ cột dư bên phải | Tại $t=1$ (Safe Start UX) tính ra kết quả ngay lập tức |
| **2. Tầng Hợp nhất (`Causal Attention`)** | Gán mặt nạ $-\infty$ vào nửa tam giác trên ($j > i$) | Cửa sổ $t$ chỉ tra cứu $[1 \dots t]$ (hoặc $[t-L+1 \dots t]$) |
| **3. Tầng Chuỗi (`Causal Temporal`)** | Dùng `Causal Conv1D` hoặc Causal Transformer | Không dùng Bidirectional RNN / Full Attention |

### Cài đặt chuẩn trong PyTorch

PyTorch `nn.Conv1d` nhận tensor dạng `(B, C, T)` (khác `(B, T, C)` của Transformer), nên cần hoán vị trục trước/sau và cắt phần dư bên phải:

```python
import torch
import torch.nn as nn


class CausalConv1d(nn.Module):
    """1D Causal Convolution with left-only zero padding (preserves sequence length T)."""

    def __init__(self, in_channels: int, out_channels: int, kernel_size: int = 3) -> None:
        super().__init__()
        self.pad = kernel_size - 1
        self.conv = nn.Conv1d(in_channels, out_channels, kernel_size, padding=self.pad)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # x: (B, T, C) -> transpose to (B, C, T)
        out = self.conv(x.transpose(1, 2))
        if self.pad > 0:
            out = out[:, :, :-self.pad]  # Drop future leakage on the right
        return out.transpose(1, 2)       # Back to (B, T, out_channels)
```
