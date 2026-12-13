---
doc_id: LOG-TRAIN-001
title: "Nhật ký Thực nghiệm Trích xuất & Huấn luyện (Training Log)"
subtitle: "Ghi chép liên tục kết quả Pilot Benchmark, chọn (W*, N_CLIP*), trích xuất 4 phiên và huấn luyện mô hình lõi"
version: "0.1.0"
status: active
date: "2026-12-13"
language: vi
scope: "Theo dõi số liệu thực nghiệm trên Google Colab T4 để phục vụ báo cáo khoa học và tối ưu hiệu năng"
---

# Nhật ký Thực nghiệm Trích xuất & Huấn luyện

## 1. Quy mô Dữ liệu Đầu vào (Chuẩn hóa `build_manifest.py`)

| Tập dữ liệu | Tổng video | Train | Val | Test | Thời lượng (giờ) | Dung lượng (GB) | Video câm |
|---|---|---|---|---|---|---|---|
| `disturbed-youtube-kids` | 446 | 357 | 45 | 44 | 79,46 | 15,47 | 0 |
| `elsagate` | 3.295 | 2.428 | 258 | 609 | 165,63 | 34,67 | 0 |
| `pornography-2k` | 2.000 | 1.600 | 200 | 200 | 140,94 | 44,82 | 23 |
| `xd-violence` | 3.754 | 2.650 | 304 | 800 | 176,14 | 66,08 | 0 |
| **Tổng cộng** | **9.495** | **7.035** | **807** | **1.653** | **562,17** | **161,04** | **23** |

---

## 2. Bước 1a — Pilot Benchmark (20 video phân tầng)

### Lần 1 (2026-12-13 16:40 — trước tối ưu `ffmpeg` streaming)
- **Hạ tầng:** Google Colab Tesla T4 (15.360 MiB VRAM), 2 vCPU, Cloudflare Quick Tunnel từ Windows PC.
- **Kết quả:** **20/20 video thành công (0 lỗi)** trong **212,1s (~3,5 phút)**.
  - $V_{\text{net}} = 9,99\text{ MB/s}$ (kéo cả 161,04 GB chỉ mất ~4,59h).
  - $S_{\text{cpu}} = 13,0\times$ (nút cổ chai **CPU-Bound** do fallback `ffmpeg` mở tiến trình mới mỗi cửa sổ 4s).
  - $S_{\text{gpu}} = 45,9\times$, Peak VRAM = `1.049 MB` (còn dư ~14 GB VRAM).
  - **Tổng ETA dự kiến:** `43,16 giờ` (`DYTK: 6,10h`, `Elsagate: 12,72h`, `Porn-2K: 10,82h`, `XD-Violence: 13,52h`).
- **Hành động tối ưu:** Chuyển `_decode_video_windows_ffmpeg` sang đọc **1-pass streaming pipe** cho cả video và tăng `--window-batch-size` từ `8` lên `16`.

### Lần 2 (2026-12-13 16:49 — sau tối ưu 1-pass `ffmpeg` streaming & batch `16`)
- **Kết quả:** **20/20 video thành công (0 lỗi)** trong **146,4s (~2,4 phút)** (nhanh hơn **31%** so với Lần 1).
  - $V_{\text{net}} = 6,24\text{ MB/s}$ (kéo cả 161,04 GB mất ~7,34h).
  - $S_{\text{cpu}} = 20,0\times$ (**tăng +54%** từ $13,0\times$).
  - $S_{\text{gpu}} = 46,1\times$, Peak VRAM = `1.345 MB` (`15.360 MiB` tổng).
  - **Tổng ETA dự kiến:** giảm từ `43,16 giờ` xuống còn **`28,08 giờ`** (`DYTK: 3,97h`, `Elsagate: 8,27h`, `Porn-2K: 7,04h`, `XD-Violence: 8,80h`).

---

## 3. Bước 1b — Benchmark chọn $(W^*, N_{\text{CLIP}}^*)$ (400 video · 5-Fold CV)

- *Đang chờ chạy `benchmark_w_nclip.py`.*

---

## 4. Bước 2 — Trích xuất Toàn bộ 4 Phiên Độc lập

| Phiên | Tập dữ liệu | Trạng thái | Số tệp `.pt` | Số shard `.tar` | Ghi chú |
|---|---|---|---|---|---|
| 1 | `disturbed-youtube-kids` | Chờ | 0 / 446 | — | |
| 2 | `elsagate` | Chờ | 0 / 3.295 | — | |
| 3 | `pornography-2k` | Chờ | 0 / 2.000 | — | |
| 4 | `xd-violence` | Chờ | 0 / 3.754 | — | |

---

## 5. Bước 3 — Huấn luyện `train_fusion.py`, Chẩn đoán & Ablation $L$

- *Đang chờ hoàn tất trích xuất.*
