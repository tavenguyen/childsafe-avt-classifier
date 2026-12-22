---
doc_id: CONCEPT-ARCH-000
title: "Bản đồ Kiến trúc Tổng thể: ChildSafe Audio-Visual-Transcript"
subtitle: "Sơ đồ end-to-end, dòng chảy tensor và danh mục 7 tài liệu giải thích chuyên sâu"
version: "0.1.0"
status: draft
date: "2026-12-11"
language: vi
scope: "Tổng hợp toàn bộ kiến trúc hệ thống từ Web Extension, 3 Backbones đóng băng, 4 tầng Trainable Audio-Visual Causal Core đến nhánh Transcript song song và bảng điều hướng concepts"
related: "docs/00-idea.md"
---

# Bản đồ Kiến trúc Tổng thể: ChildSafe Audio-Visual-Transcript

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + Reference Map — bản đồ tổng thể kiến trúc kỹ thuật |
| Đối tượng đọc | Nhóm nghiên cứu, kỹ sư ML, kỹ sư Backend & Extension |
| Mục tiêu | Nhìn trọn vẹn bức tranh từ lúc video chạy trên trình duyệt đến lúc ra quyết định Hard Block / Soft Intervention và tra cứu nhanh từng module |
| Tài liệu gốc | [00-idea.md](../../00-idea.md) |

---

## 1. Sơ đồ kiến trúc hoàn chỉnh toàn dự án

![Kiến trúc hoàn chỉnh ChildSafe Audio-Visual-Transcript Online Causal](./assets/fig23_complete_system_architecture.png)

---

## 2. Dòng chảy kích thước dữ liệu (Tensor Flow)

Từ một cửa sổ trượt $W \in [2\text{s}, 6\text{s}]$, ba bộ trích xuất đóng băng nén dữ liệu thô thành 3 vector `1 × 768` (`VideoMAE`, `CLIP/SigLIP`, `AST`). Chuỗi $T$ cửa sổ (lúc huấn luyện) hoặc $L$ cửa sổ gần nhất trong **FIFO Sliding Buffer** (lúc suy luận) đi qua 4 tầng mạng tự huấn luyện khóa nhân quả:

$$\begin{aligned}
\text{Visual: } & (L \times 768) \oplus (L \times 768) \xrightarrow{\text{LayerNorm + Concat}} (L \times 1536) \xrightarrow{\text{Causal Conv1D }(k=3) + \text{PE}} (L \times 256) \\
\text{Audio: } & (L \times 768) \xrightarrow{\text{LayerNorm + Missing Flag}} (L \times 768) \xrightarrow{\text{Causal Conv1D }(k=3) + \text{PE}} (L \times 256) \\
\text{Fusion: } & (V \leftrightarrow A \text{ Causal Attn}) \xrightarrow{\text{Concat}} (L \times 512) \xrightarrow{\text{Causal Temporal}} (L \times 512) \xrightarrow{\text{Linear + Sigmoid}} (L \times 3)
\end{aligned}$$

Nhánh **Transcript** (`VAD → Faster-Whisper → Language Router → RoBERTa / ViSoBERT + Lexicon`) chạy song song độc lập để xuất xác suất `Toxic Speech` kèm mốc thời gian cấp từ $[t_s, t_e]$.

---

## 3. Khác biệt vận hành: Huấn luyện (Offline) vs Chạy thật (Online)

| Khía cạnh | Huấn luyện (Offline — Colab/Kaggle) | Suy luận thực tế (Online — Extension + API) |
|---|---|---|
| **Nguồn & Lưu trữ** | File `.mp4` từ 4 tập dữ liệu; trích vector `.pt`/`.npy` lưu đĩa 1 lần | Chunks DASH/HLS trên RAM; dùng **Shared Decoding** (`16 → N_CLIP`) |
| **Độ dài chuỗi** | Trọn vẹn $T$ cửa sổ của cả video (ví dụ $T = 150$) | Giây `0s`: $B = 1$ (Safe Start UX); đang phát: **FIFO Buffer $L$** + **Mini-Batch $B = 2\text{–}3$** |
| **Gom điểm đầu ra** | **Có $\text{Top-}K$ MIL Pooling** ($K = \lfloor \frac{T}{q} \rfloor + 1$) | **Bỏ $\text{Top-}K$** — lấy trực tiếp $p_t$ qua **Calibration + Hysteresis Check** |
| **Mục tiêu / Hành động** | **Masked BCE Loss** (3 trạng thái `1` / `0` / `null`) | **Hard Block** (3 nhãn nặng) hoặc **Soft Intervention** (chỉ `Toxic Speech`) |

---

## 4. Mục lục tài liệu kiến trúc chi tiết (`docs/concepts/architecture/`)

| STT | Tài liệu | Nội dung cốt lõi |
|---|---|---|
| 01 | [01-window-size-and-frame-sampling.md](./01-window-size-and-frame-sampling.md) | Thông số $W$, $N = 16$, $N_{\text{CLIP}} \mid 16$, chuẩn hóa `224×224` và hàm điểm chọn $(W, N_{\text{CLIP}})$ |
| 02 | [02-audio-log-mel-and-encoder-benchmark.md](./02-audio-log-mel-and-encoder-benchmark.md) | Sóng âm `16 kHz` $\rightarrow$ Log-Mel Spectrogram 2D $\rightarrow$ `1×768` và benchmark AST/CLAP/VGGish/Whisper |
| 03 | [03-cross-modal-attention.md](./03-cross-modal-attention.md) | Động lực kiểm chứng chéo, lệch pha Audio–Visual, $Q/K/V$ và `Causal Attention Mask` |
| 04 | [04-look-ahead-buffering.md](./04-look-ahead-buffering.md) | Cơ chế chạy đón đầu thanh thời gian trên Extension và quy trình Safe Start UX ở giây `0s` |
| 05 | [05-visual-fusion-and-causal-conv1d.md](./05-visual-fusion-and-causal-conv1d.md) | Tư duy 2 luồng (Hướng A) vs 3 luồng (Hướng B), `LayerNorm`, Missing Flag và `Causal Conv1D` |
| 06 | [06-weakly-supervised-mil-and-topk-head.md](./06-weakly-supervised-mil-and-topk-head.md) | $\text{Top-}K$ MIL Pooling (vs Mean / Ngưỡng cứng), Hard Negative Mining và `Masked BCE Loss` |
| 07 | [07-production-bottlenecks-and-runtime-optimization.md](./07-production-bottlenecks-and-runtime-optimization.md) | FIFO Buffer $L$ (kèm Seek Reset), Mini-Batching 2–3 cửa sổ và bộ lọc Hysteresis check |

---

## 5. Bộ tài liệu liên quan khác

- **Huấn luyện & Trích xuất đặc trưng:** [00-training-pipeline-overview.md](../training/00-training-pipeline-overview.md)
- **Kiến trúc Backend API & Nền tảng Serving:** [00-backend-architecture-overview.md](../backend/00-backend-architecture-overview.md)
- **Kiến trúc Client & Ranh giới Client–Server:** [00-client-server-boundary-and-overview.md](../client/00-client-server-boundary-and-overview.md)
