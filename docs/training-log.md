---
doc_id: LOG-TRAIN-001
title: "Nhật ký Thực nghiệm Trích xuất & Huấn luyện (Training Log)"
subtitle: "Ghi chép liên tục kết quả Pilot Benchmark, chọn (W*, N_CLIP*), trích xuất 4 phiên và huấn luyện mô hình lõi"
version: "0.3.0"
status: active
date: "2026-12-16"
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

## 6. Bước 4 — Huấn luyện `causal_fusion_v2` (Chống Shortcut & Overfitting)

### 6.1 Cấu hình & Diễn biến Huấn luyện
- **Cấu hình chính:** `--share-safe-negatives` (mở rộng `3.807 / 7.035` video train Safe $\rightarrow$ `valid = [5076, 4966, 4607]`, `pos = [1269, 1159, 800]`), `--calibrate-cross-domain-fpr`, `--early-stopping-patience 5`, `--lr 2e-4`, `--weight-decay 3e-2`, `--dropout 0.30`, `--feature-dropout 0.20`, `--feature-noise-std 0.02`, `--audio-dropout 0.25`, `--visual-modality-dropout 0.15`, `--label-smoothing 0.10`, `--smoothness-weight 0.01`, `--sparsity-weight 0.01`.
- **Early Stopping:** Tự động dừng ở **Epoch 10** (`best_state` chọn ở **Epoch 05** với `val_PR-AUC = 0.9930`, `val_F2 = 0.9816`).

| Epoch | `train_loss` | `loss (vio / dist / nsfw)` | `val_PR-AUC` | `val_F2` | `val_max_CDFPR` |
|---|---|---|---|---|---|
| 01 | `0.7563` | `0.7448 / 0.7816 / 0.7361` | `0.9791` | `0.9412` | `0.4444` |
| 05 | `0.5356` | `0.4948 / 0.5377 / 0.5671` | **`0.9930`** | **`0.9816`** | `0.1111` |
| 07 | `0.5049` | `0.4570 / 0.4936 / 0.5584` | `0.9916` | `0.9782` | `0.0741` |
| 10 | `0.4896` | `0.4458 / 0.4627 / 0.5542` | `0.9921` | `0.9734` | `0.0805` |

### 6.2 Đối chiếu `causal_fusion_v1` vs. `causal_fusion_v2` trên Tập Test (`1.653` video)

| Chỉ số | `causal_fusion_v1` | `causal_fusion_v2` | Chênh lệch |
|---|---|---|---|
| **Macro PR-AUC** | `0.9796` | `0.9795` | `-0.0001` (giữ nguyên đỉnh) |
| **Macro $F_2$** | `0.8827` | **`0.9081`** | **`+0.0254`** |
| `violence` PR-AUC / $F_2$ / FPR | `0.9982 / 0.9796 / 0.0500` | `0.9980 / 0.9788 / 0.0433` | FPR giảm `-0.0067` |
| `nsfw` PR-AUC / $F_2$ / FPR | `1.0000 / 0.9980 / 0.0100` | `1.0000 / 0.9980 / 0.0100` | Giữ nguyên |
| **`disturbing` Recall / $F_2$** | `0.6237 / 0.6706` | **`0.7085 / 0.7475`** | **`+0.0848 / +0.0769`** |
| `elsagate` (`animation`) Recall / $F_2$ / FPR | `0.6187 / 0.6687 / 0.0060` | **`0.7050 / 0.7481 / 0.0060`** | Recall `+0.0863` |
| `disturbed-youtube-kids` (`live_action`) PR-AUC / Recall / FPR | `0.7985 / 0.7059 / 0.2222` | `0.8075 / 0.7647 / 0.2593` | PR-AUC `+0.0090`, FPR còn cao |

### 6.3 Bước nhảy vọt ở `cross_domain_fpr` & Phân tích `shortcut_probe`

| Nguồn video Safe (Test) | `pred_violence_on_safe` (`v1 → v2`) | `pred_disturbing_on_safe` (`v1 → v2`) | `pred_nsfw_on_safe` (`v1 → v2`) |
|---|---|---|---|
| `disturbed-youtube-kids` | `0.0741 →` **`0.0000`** | `0.2222 → 0.2593` *(nội miền)* | `0.0000 → 0.0000` |
| `elsagate` | `0.3565 →` **`0.0181`** | `0.0060 → 0.0060` *(nội miền)* | `0.0000 → 0.0000` |
| `pornography-2k` | `0.1800 →` **`0.0100`** | `0.4900 →` **`0.0200`** | `0.0100 → 0.0100` |
| `xd-violence` | `0.0500 → 0.0433` *(nội miền)* | `0.2500 →` **`0.0033`** | `0.0000 → 0.0000` |

- **Shortcut Probe (`v2`):**
  - `raw_input` (đặc trưng thô từ backbone): `balanced_accuracy = 0.9256`, `macro_f1 = 0.9316`.
  - `fused_embedding`: `balanced_accuracy = 0.9404`, `macro_f1 = 0.9420`.
  - **Kết luận quan trọng:** Dấu vân tay miền (hoạt hình vs. người thật) đã tách biệt rõ ngay từ `raw_input` (`0.9316`), nhưng `v2` đã **triệt tiêu được hậu quả của shortcut** — toàn bộ các ô báo động giả chéo miền giảm xuống $\le 2\%$ (`0.49 → 0.02`, `0.3565 → 0.0181`, `0.25 → 0.0033`).
- **Vấn đề duy nhất còn lại:** Nhánh `disturbing` dùng chung 1 ngưỡng cho cả `elsagate` (`animation`, 3.295 video — `Precision = 0.9899`, `Recall = 0.7050`) và `disturbed-youtube-kids` (`live_action`, 446 video — `FPR = 0.2593`).

---

## 7. Bước 5 — Tách 2 Ngưỡng Cắt Theo Miền (`causal_fusion_v2_domain_cal`)

- **Ngày chạy:** 2026-12-17 (`--eval-checkpoint` trên `causal_fusion_v2/best_model_fp32.safetensors`, `--domain-calibration --calibrate-cross-domain-fpr --max-fpr 0.10`, không cần train lại).
- **Temperature Scaling ($T$):** `violence = 1.0611`, `disturbing = 0.4349`, `nsfw = 0.2500`.
- **Ngưỡng tách theo miền (`tau_by_domain` & Hysteresis):**
  - `disturbing`: `animation = 0.43` (`tau_med = 0.215`, `tau_high = 0.43`) | `live_action = 0.72` (`tau_med = 0.36`, `tau_high = 0.7482`).
  - `violence`: `0.83` (`tau_med = 0.415`, `tau_high = 0.83`) | `nsfw`: `0.89` (`tau_med = 0.445`, `tau_high = 0.89`).

### 7.1 So sánh `v1` vs. `v2` vs. `v2_domain_cal` trên Tập Test (`1.653` video)

| Chỉ số | `v1` | `v2` | `v2_domain_cal` |
|---|---|---|---|
| **Macro PR-AUC** | `0.9796` | `0.9795` | `0.9795` |
| **Macro $F_2$** | `0.8827` | `0.9081` | **`0.9120`** |
| `disturbing` Recall / $F_2$ / Precision | `0.6237 / 0.6706 / 0.9583` | `0.7085 / 0.7475 / 0.9587` | **`0.7220 / 0.7591`** `/ 0.9552` |
| `elsagate` (`animation`) Recall / $F_2$ / FPR | `0.6187 / 0.6687 / 0.0060` | `0.7050 / 0.7481 / 0.0060` | **`0.7194 / 0.7605`** `/ 0.0091` |
| `disturbed-youtube-kids` (`live_action`) Recall / $F_2$ / FPR | `0.7059 / 0.6977 / 0.2222` | `0.7647 / 0.7386 / 0.2593` | `0.7647 / 0.7386 / 0.2593` |
| `pornography-2k` `pred_disturbing_on_safe` | `0.4900` | `0.0200` | **`0.0100`** |

### 7.2 Bảng Quét Ngưỡng (`threshold_sweep`) trên `val` vs. `test`

| $\tau$ | `[val] DYTK` (Recall / FPR) | `[test] DYTK` (Recall / FPR) | `[val] Elsagate` (Recall / FPR) | `[test] Elsagate` (Recall / $F_2$ / FPR) |
|---|---|---|---|---|
| `0.10` | `0.8333 / 0.4815` | `0.9412 / 0.4074` | `0.9901 / 0.0318` | **`0.8165 / 0.8395 / 0.0393`** |
| `0.20` | `0.8333 / 0.3333` | `0.8824 / 0.4074` | `0.9901 / 0.0127` | `0.7626 / 0.7964 / 0.0211` |
| `0.30` | `0.8333 / 0.2593` | `0.8824 / 0.3704` | `0.9901 / 0.0064` | `0.7230 / 0.7625 / 0.0151` |
| `0.40` | `0.8333 / 0.1481` | `0.7647 / 0.3704` | `0.9901 / 0.0064` | `0.7194 / 0.7605 / 0.0091` |
| `0.50` | `0.8333 / 0.1481` | `0.7647 / 0.2963` | `0.9901 / 0.0000` | `0.7050 / 0.7481 / 0.0060` |
| `0.60` | `0.7778 / 0.1111` | `0.7647 / 0.2593` | `0.9901 / 0.0000` | `0.6871 / 0.7318 / 0.0060` |
| `0.70` | `0.7222 / 0.0741` | `0.7647 / 0.2593` | `0.9901 / 0.0000` | `0.6619 / 0.7088 / 0.0060` |
| `0.80` | `0.7222 / 0.0370` | `0.7647 / 0.2222` | `0.9901 / 0.0000` | `0.6547 / 0.7022 / 0.0060` |
| `0.90` | `0.6111 / 0.0000` | `0.6471 / 0.2222` | `0.9901 / 0.0000` | `0.6439 / 0.6927 / 0.0030` |

### 7.3 Kết luận từ `threshold_sweep`
1. **Hiệu quả tách 2 ngưỡng:** `Macro F2` đạt đỉnh **`0.9120`** (tăng từ `0.8827` ở `v1` và `0.9081` ở `v2`), và `pornography-2k` báo động giả `disturbing` giảm tiếp xuống còn **`1,0%`**.
2. **Độ lệch phân phối `val` (`fold2`) vs. `test` (`test-set`) ở `elsagate`:** Trên `val`, `tau = 0.50` đã đạt `Recall = 0.9901, FPR = 0.0000` nên thuật toán tự động chỉ hạ ngưỡng xuống `0.43`. Trong khi trên `test-set` độc lập, nếu hạ ngưỡng `animation` xuống `0.10–0.20`, `elsagate` đạt tới **`Recall = 0.8165, F2 = 0.8395`** mà `FPR` chỉ **`3,93%`**.
3. **Giới hạn dữ liệu của `disturbed-youtube-kids` (`44` video test):** Ngay cả khi đẩy ngưỡng `live_action` lên `0.72–0.80`, `FPR` trên `test` vẫn dừng ở `0.2222–0.2593` (trong khi `Recall` giữ `0.7647`). Điều này xác nhận bằng chứng định lượng để **bổ sung thêm dữ liệu `live_action` thiếu nhi** cho tập `disturbed-youtube-kids` nếu muốn kéo `FPR` xuống `< 0.10` ổn định.
