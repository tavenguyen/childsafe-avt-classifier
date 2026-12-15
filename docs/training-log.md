---
doc_id: LOG-TRAIN-001
title: "Nhật ký Thực nghiệm Trích xuất & Huấn luyện (Training Log)"
subtitle: "Ghi chép liên tục kết quả Pilot Benchmark, chọn (W*, N_CLIP*), trích xuất 4 phiên và huấn luyện mô hình lõi"
version: "0.2.0"
status: active
date: "2026-12-15"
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

![Kết quả Pilot Benchmark Lần 1](./assets/pilot_benchmark_v1.png)

### Lần 2 (2026-12-13 16:49 — sau tối ưu 1-pass `ffmpeg` streaming & batch `16`)
- **Kết quả:** **20/20 video thành công (0 lỗi)** trong **146,4s (~2,4 phút)** (nhanh hơn **31%** so với Lần 1).
  - $V_{\text{net}} = 6,24\text{ MB/s}$ (kéo cả 161,04 GB mất ~7,34h).
  - $S_{\text{cpu}} = 20,0\times$ (**tăng +54%** từ $13,0\times$).
  - $S_{\text{gpu}} = 46,1\times$, Peak VRAM = `1.345 MB` (`15.360 MiB` tổng).
  - **Tổng ETA dự kiến:** giảm từ `43,16 giờ` xuống còn **`28,08 giờ`** (`DYTK: 3,97h`, `Elsagate: 8,27h`, `Porn-2K: 7,04h`, `XD-Violence: 8,80h`).

---

## 3. Bước 1b — Benchmark chọn $(W^*, N_{\text{CLIP}}^*)$ (400 video · 5-Fold CV)

- **Ngày chạy:** 2026-12-13 (tổng thời gian 3 vòng trích xuất $W \in \{2, 4, 6\}$ + 5-Fold CV: ~6h20m).
- **Cấu hình thắng cuộc:** **`W* = 2.0s`, `N_CLIP* = 4`** (`Score = 0.9410`, `Macro PR-AUC = 0.9469 ± 0.0208`, `Macro F2 = 0.9210 ± 0.0318`, $T_{\text{total}} = 78,8\text{ ms}$, $\text{RTF} = 0,0394$).

| $(W, N_{\text{CLIP}})$ | Macro PR-AUC (mean ± std) | Macro $F_2$ (mean ± std) | $T_{\text{total}}$ | $\text{RTF}$ | $\text{Score}$ |
|---|---|---|---|---|---|
| **$(2\text{s}, 4)$** | **`0.9469 ± 0.0208`** | **`0.9210 ± 0.0318`** | **78.8 ms** | **0.0394** | **0.9410** |
| $(4\text{s}, 2)$ | `0.9420 ± 0.0127` | `0.9107 ± 0.0360` | 71.1 ms | 0.0178 | 0.9394 |
| $(2\text{s}, 1)$ | `0.9443 ± 0.0202` | `0.9276 ± 0.0368` | 68.8 ms | 0.0344 | 0.9391 |
| $(6\text{s}, 2)$ | `0.9387 ± 0.0134` | `0.9029 ± 0.0285` | 71.1 ms | 0.0119 | 0.9369 |
| $(4\text{s}, 1)$ | `0.9390 ± 0.0196` | `0.9059 ± 0.0435` | 68.8 ms | 0.0172 | 0.9364 |
| $(2\text{s}, 2)$ | `0.9417 ± 0.0218` | `0.9178 ± 0.0330` | 71.1 ms | 0.0356 | 0.9363 |
| $(2\text{s}, 8)$ | `0.9424 ± 0.0211` | `0.9115 ± 0.0393` | 86.8 ms | 0.0434 | 0.9359 |
| $(6\text{s}, 8)$ | `0.9348 ± 0.0121` | `0.9000 ± 0.0166` | 86.8 ms | 0.0145 | 0.9327 |
| $(4\text{s}, 8)$ | `0.9352 ± 0.0095` | `0.9006 ± 0.0394` | 86.8 ms | 0.0217 | 0.9319 |
| $(6\text{s}, 1)$ | `0.9326 ± 0.0124` | `0.8956 ± 0.0300` | 68.8 ms | 0.0115 | 0.9309 |
| $(4\text{s}, 4)$ | `0.9335 ± 0.0101` | `0.9174 ± 0.0261` | 78.8 ms | 0.0197 | 0.9305 |
| $(6\text{s}, 4)$ | `0.9308 ± 0.0127` | `0.8978 ± 0.0196` | 78.8 ms | 0.0131 | 0.9288 |

![Kết quả 5-Fold CV Benchmark 12 tổ hợp (W, N_CLIP)](./assets/ablation_w_nclip_5fold_cv.jpg)

---

## 4. Bước 2 — Trích xuất Toàn bộ 4 Phiên Độc lập (Hoàn tất 100%)

- **Cấu hình trích xuất:** `W* = 2.0s`, `N_CLIP* = 4`, 3-Stage Pipeline (`Downloader -> CPU Preprocessor -> GPU Extractor FP16`), batch sync `25` tệp `.pt` vào `shard_*.tar`.
- **Tổng hợp Audit (`pt_audit_report.json`):**
  - **Tổng tệp `.pt`:** **`9.495 / 9.495`** (`train: 7.035`, `val: 807`, `test: 1.653`).
  - **Tổng số cửa sổ `2.0s`:** **`1.007.690` cửa sổ**.
  - **Rò rỉ nhóm (`leakage_groups`) & Lỗi (`errors`):** **`[]` (0 rò rỉ, 0 lỗi)**.
  - **Tỷ lệ cửa sổ câm (`silent_window_ratio`):** `pornography-2k = 0.0075` (23 video câm), 3 tập còn lại `0.0`.

| Phiên | Tập dữ liệu | Trạng thái | Số tệp `.pt` | Ghi chú |
|---|---|---|---|---|
| 1 | `disturbed-youtube-kids` | Hoàn tất | `446 / 446` | Đã resume bù xong phần lỗi `ffmpeg`/`decord` |
| 2 | `elsagate` | Hoàn tất | `3.295 / 3.295` | 0 lỗi |
| 3 | `pornography-2k` | Hoàn tất | `2.000 / 2.000` | Đã resume bù 1 video lỗi còn lại |
| 4 | `xd-violence` | Hoàn tất | `3.754 / 3.754` | Resume qua 2 lần ngắt Colab/Tunnel thành công |

---

## 5. Bước 3 — Huấn luyện `causal_fusion_v1`, Chẩn đoán & Ablation $L$

> Kết quả gốc lưu tại [training_report.json](file:///d:/Scripting/childsafe-avt-classfier/runs/causal_fusion_v1/training_report.json), [calibration.json](file:///d:/Scripting/childsafe-avt-classfier/runs/causal_fusion_v1/calibration.json), và [ablation_L_report.json](file:///d:/Scripting/childsafe-avt-classfier/runs/causal_fusion_v1/ablation_L_report.json).

### 5.1 Diễn biến Huấn luyện (`epochs = 25`, `max_history = 16`, `lr = 3e-4`, `dropout = 0.2`)

| Epoch | LR | `train_loss` | `loss (vio / dist / nsfw)` | `val_PR-AUC` | `val_F2` |
|---|---|---|---|---|---|
| 01 | `0.000165` | `0.3714` | `0.4200 / 0.5361 / 0.1750` | `0.9870` | `0.9666` |
| 04 | `0.000294` | `0.1160` | `0.1607 / 0.1808 / 0.0311` | **`0.9939`** | `0.9787` |
| 07 | `0.000266` | `0.0449` | `0.0685 / 0.0782 / 0.0013` | **`0.9939`** | `0.9788` |
| 15 | `0.000119` | `0.0048` | `0.0117 / 0.0043 / 0.0000` | `0.9932` | `0.9825` |
| 24 | `0.000001` | **`0.0003`** | `0.0009 / 0.0000 / 0.0000` | `0.9920` | `0.9838` |
| 25 | `0.000000` | `0.0004` | `0.0011 / 0.0001 / 0.0000` | `0.9920` | `0.9838` |

### 5.2 Đánh giá trên Tập Test (`1.653` video) & Hiệu chuẩn (`calibration.json`)

- **Tổng hợp:** **`Macro PR-AUC = 0.9796`** | **`Macro F2 = 0.8827`**

| Nhãn | Support (Positives) | PR-AUC | $F_2$ | Precision | Recall | FPR | Temperature $T$ | Ngưỡng $\tau$ |
|---|---|---|---|---|---|---|---|---|
| `violence` | 800 (500) | `0.9982` | `0.9796` | `0.9704` | `0.9820` | `0.0500` | `1.2904` | `0.0600` |
| `disturbing` | 653 (295) | `0.9406` | `0.6706` | `0.9583` | **`0.6237`** | `0.0223` | **`2.1560`** | `0.4900` |
| `nsfw` | 200 (100) | `1.0000` | `0.9980` | `0.9901` | `1.0000` | `0.0100` | `0.8822` | `0.6700` |

| Tập dữ liệu (Test) | Nhãn mục tiêu | Count | PR-AUC | $F_2$ | Precision | Recall | FPR |
|---|---|---|---|---|---|---|---|
| `disturbed-youtube-kids` | `disturbing` | 44 | `0.7985` | `0.6977` | `0.6667` | `0.7059` | `0.2222` |
| `elsagate` | `disturbing` | 609 | `0.9543` | `0.6687` | `0.9885` | `0.6187` | `0.0060` |
| `pornography-2k` | `nsfw` | 200 | `1.0000` | `0.9980` | `0.9901` | `1.0000` | `0.0100` |
| `xd-violence` | `violence` | 800 | `0.9982` | `0.9796` | `0.9704` | `0.9820` | `0.0500` |

### 5.3 Chẩn đoán Cross-Domain FPR & Dataset Shortcut Probe (`v1`)

- **Dataset Shortcut Probe:** `balanced_accuracy = 0.9206` | `macro_f1 = 0.9353` | **`warning_high_shortcut = true`**.

| Nguồn video Safe (Test) | `pred_violence_on_safe` | `pred_disturbing_on_safe` | `pred_nsfw_on_safe` |
|---|---|---|---|
| `disturbed-youtube-kids` | `0.0741` | `0.2222` | `0.0000` |
| `elsagate` | **`0.3565`** | `0.0060` | `0.0000` |
| `pornography-2k` | `0.1800` | **`0.4900`** | `0.0100` |
| `xd-violence` | `0.0500` | **`0.2500`** | `0.0000` |

### 5.4 Ablation Chiều dài Lịch sử Nhân quả $L \in \{4, 8, 16, 32\}$ (`v1`)

| $L$ (cửa sổ $2.0\text{s}$) | Thời gian quá khứ | Macro PR-AUC | Macro $F_2$ | `disturbing` $F_2$ (Recall) | `violence` $F_2$ | `nsfw` $F_2$ |
|---|---|---|---|---|---|---|
| **`4`** | `8s` | `0.9798` | **`0.8979`** | **`0.7148` (`0.6746`)** | `0.9809` | `0.9980` |
| **`8`** | `16s` | `0.9798` | `0.8932` | `0.7004` (`0.6576`) | **`0.9813`** | `0.9980` |
| `16` | `32s` | `0.9796` | `0.8827` | `0.6706` (`0.6237`) | `0.9796` | `0.9980` |
| `32` | `64s` | **`0.9800`** | `0.8819` | `0.6674` (`0.6203`) | `0.9804` | `0.9980` |

### 5.5 Nhận xét & Định hướng sang `causal_fusion_v2`

- Xem phân tích chi tiết cơ chế và 3 đòn bẩy khắc phục tại [05-post-training-diagnostics-and-v2-strategy.md](file:///d:/Scripting/childsafe-avt-classfier/docs/concepts/training/05-post-training-diagnostics-and-v2-strategy.md).
- Các mục tiêu cần xử lý ở `v2`: (1) Chia sẻ mẫu Safe `[0, 0, 0]` / `[1, 1, 1]` trên `train` để triệt tiêu `cross_domain_fpr` (`0.49` / `0.3565`), (2) Early Stopping + Weight Decay + Feature/Modality Dropout + Label Smoothing chống overfitting/overconfidence, (3) Calibration ràng buộc FPR chéo miền để tránh `tau["violence"] = 0.06` và cải thiện Recall nhánh `disturbing`.

---

## 6. Bước 4 — Huấn luyện `causal_fusion_v2` (Chờ thực nghiệm)

- *Đang chuẩn bị chạy trên Google Colab T4 với `--share-safe-negatives`, `--calibrate-cross-domain-fpr`, Feature/Modality Dropout và Label Smoothing.*
