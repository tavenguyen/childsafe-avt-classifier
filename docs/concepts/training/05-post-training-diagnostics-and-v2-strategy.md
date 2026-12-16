---
doc_id: CONCEPT-TRAIN-005
title: "Chẩn đoán Hậu huấn luyện & Chiến lược v2: Chống Shortcut Learning và Overfitting"
subtitle: "Giải thích trực quan từ kết quả causal_fusion_v1: Data Leakage vs. Shortcut Learning, Cross-Domain Negative Sharing, Feature Regularization và Calibration"
version: "0.1.0"
status: active
date: "2026-12-15"
language: vi
scope: "Tài liệu giải thích kiến thức ML hậu huấn luyện dựa trên số liệu thực nghiệm causal_fusion_v1 và thiết kế chiến lược causal_fusion_v2"
related: "docs/training-log.md, docs/concepts/training/01-data-harmonization-and-manifest.md, docs/concepts/training/04-execution-roadmap-pilot-and-training.md"
---

# Chẩn đoán Hậu huấn luyện & Chiến lược `v2`: Chống Shortcut Learning và Overfitting

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation (Diátaxis) — giải thích bản chất vấn đề hậu huấn luyện |
| Đối tượng đọc | Người học / kỹ sư ML muốn hiểu sâu lý do các chỉ số `v1` mâu thuẫn nhau và tư duy thiết kế `v2` |
| Mục tiêu | Trả lời câu hỏi: *"Tại sao `PR-AUC = 0.998` trên tập Test mà mô hình vẫn báo động giả tới 49% khi đổi nguồn video, và 3 đòn bẩy của `v2` giải quyết tận gốc ra sao?"* |

---

## 1. Kết luận cốt lõi

> **Số đẹp chưa chắc mô hình đã học đúng bản chất:** Ở lần chạy `causal_fusion_v1`, mô hình đạt `Macro PR-AUC = 0.9796` (`nsfw = 1.0000`, `violence = 0.9982`), nhưng **Shortcut Probe** đạt `macro_f1 = 0.9353` (`warning_high_shortcut = true`) và tỷ lệ báo động giả chéo miền (`cross_domain_fpr`) lên tới **`49,0%`** (`pornography-2k` sạch bị đoán nhầm là `disturbing`). Nguyên nhân đến từ hai bệnh chính: **(1) Học đường tắt theo nguồn dữ liệu (Shortcut Learning)** do mỗi nhánh chỉ thấy mẫu Safe của đúng 1–2 tập, và **(2) Overfitting + Overconfidence trên đặc trưng đóng băng** khi `train_loss` bị ép xuống `0.0003`. Chiến lược `v2` xử lý tận gốc bằng 3 đòn bẩy đồng thời mà **không cần trích xuất lại 9.495 tệp `.pt`**.

---

## 2. Data Leakage truyền thống vs. Shortcut Learning (Học đường tắt)

Khi thấy `val_PR-AUC = 0.9920` và `test_PR-AUC (nsfw) = 1.0000`, phản xạ đầu tiên thường là nghi ngờ *Data Leakage* (rò rỉ dữ liệu). Tuy nhiên, cần tách bạch rõ hai khái niệm khác nhau:

| Khái niệm | Bản chất là gì? | Trong `causal_fusion_v1` có bị không? | Bằng chứng trong log `v1` |
|---|---|---|---|
| **Data Leakage truyền thống** | Cùng một video hoặc các clip cắt từ cùng 1 bộ phim xuất hiện ở cả `train` và `val`/`test`. | **Không** (đã chặn ở `build_manifest.py` qua `group_id`). | `pt_audit_report.json`: `"leakage_groups": []`. |
| **Shortcut Learning (Học đường tắt)** | Mô hình không học *hành vi độc hại* mà học **"dấu vân tay" của nguồn dữ liệu** (màu sắc hoạt hình vs. người thật, codec âm thanh, góc quay, ánh sáng). | **Có — mức nghiêm trọng.** | `shortcut_probe`: `balanced_accuracy = 0.9206`, `macro_f1 = 0.9353` (`warning_high_shortcut = true`). |

### Cơ chế "học đường tắt" diễn ra như thế nào?

Trong `v1`, mặt nạ mất mát (Loss Mask) được gán theo từng tập dữ liệu:
- `xd-violence` chịu trách nhiệm **100%** cho nhãn `violence` (`mask = [1, 0, 0]`).
- `elsagate` + `disturbed-youtube-kids` chịu trách nhiệm **100%** cho nhãn `disturbing` (`mask = [0, 1, 0]`).
- `pornography-2k` chịu trách nhiệm **100%** cho nhãn `nsfw` (`mask = [0, 0, 1]`).

Hệ quả: nhánh `disturbing` **chưa bao giờ được nhìn thấy một video an toàn nào của miền `pornography-2k` hay `xd-violence`** trong lúc huấn luyện. Khi đưa một video đời thường sạch từ `pornography-2k` vào suy luận, nhánh `disturbing` thấy một phong cách hình ảnh/âm thanh lạ chưa từng được dạy là "an toàn", nên kích hoạt nhầm tới **`49,0%`** (`pred_disturbing_on_safe = 0.49`). Tương tự:
- Video sạch của `elsagate` (hoạt hình) bị nhánh `violence` đoán nhầm **`35,65%`** (`0.3565`).
- Video sạch của `xd-violence` bị nhánh `disturbing` đoán nhầm **`25,0%`** (`0.25`).

### Shortcut Probe đo cái gì?

**Shortcut Probe** là một bài kiểm tra đơn giản: lấy vector đặc trưng `pooled_features` (512 chiều sau lớp hợp nhất) của tập `train` và `val`, huấn luyện một bộ phân loại tuyến tính (`LogisticRegression`) chỉ để đoán xem **video đến từ tập dữ liệu nào** (không hề đoán độc hại hay an toàn). Nếu bộ phân loại tuyến tính đoán đúng nguồn tới **`93,53%` F1**, chứng tỏ không gian biểu diễn của mô hình vẫn mang đậm "dấu vân tay nguồn dữ liệu".

---

## 3. Ma trận Nhãn & Mặt nạ: Tại sao chọn Cách B (Cross-Domain Negative Sharing)?

Để xóa bỏ báo động giả chéo miền, có hai cách hiểu về việc "train gom lại":

- **Cách A — Gộp 3 nhãn thành 1 nhãn `Unsafe` duy nhất:** Giải quyết được xung đột giữa các nguồn nhưng làm mất hoàn toàn khả năng giải thích và cơ chế phân tầng hành động (*Hard Block* cho `nsfw`/`violence` vs. *Soft Intervention* cho `disturbing`).
- **Cách B — Giữ nguyên 3 đầu ra `[violence, disturbing, nsfw]`, nhưng chia sẻ mẫu Safe toàn cục:** Một video **an toàn 100%** ở bất kỳ tập nào cũng mang nhãn `0` cho cả 3 đầu ra (`[0, 0, 0]`, `mask = [1, 1, 1]`), còn video **độc hại** giữ nguyên mặt nạ 1-hot để tránh gán nhãn âm giả (*False Negatives* trong ground truth).

| Nguồn dữ liệu | Loại mẫu thực tế | Vector Nhãn $y = [y_{\text{vio}}, y_{\text{dist}}, y_{\text{nsfw}}]$ | Vector Mặt nạ $m = [m_{\text{vio}}, m_{\text{dist}}, m_{\text{nsfw}}]$ | Ý nghĩa khi tính Masked BCE Loss |
|---|---|---|---|---|
| **Tất cả các tập (chỉ trên `train`)** | **Safe (An toàn 100%)** | `[0, 0, 0]` | `[1, 1, 1]` | Cả 3 nhánh đều được học rằng phong cách hình ảnh/âm thanh của miền này khi lành mạnh là **An toàn**. |
| `xd-violence` | Độc hại (`violence = 1`) | `[1, 0, 0]` | `[1, 0, 0]` | Chỉ cập nhật nhánh `violence`; che 2 nhánh kia vì video bạo lực vẫn có thể chứa cảnh kinh dị hoặc 18+. |
| `elsagate` / `disturbed-youtube-kids` | Độc hại (`disturbing = 1`) | `[0, 1, 0]` | `[0, 1, 0]` | Chỉ cập nhật nhánh `disturbing`; che 2 nhánh kia vì video Elsagate có thể lồng ghép bạo lực hoặc nhạy cảm. |
| `pornography-2k` | Độc hại (`nsfw = 1`) | `[0, 0, 1]` | `[0, 0, 1]` | Chỉ cập nhật nhánh `nsfw`; che 2 nhánh kia vì phim 18+ có thể có yếu tố bạo lực/ám ảnh. |

### Hai nguyên tắc bảo vệ thực nghiệm khi bật Safe Sharing

1. **Chỉ biến đổi trên `train`, giữ nguyên `mask` gốc trên `val` và `test`:** Như vậy mọi chỉ số `per_label` và `by_dataset` của `v2` vẫn so sánh công bằng 1-1 với `v1` trên cùng một thước đo, đồng thời `cross_domain_fpr` đo chính xác mức độ giảm báo động giả chéo miền.
2. **Tự động cân bằng lại `pos_weight`:** Khi chia sẻ mẫu Safe từ 4 tập, số mẫu âm của mỗi nhánh tăng gấp 2,5–5 lần. Hàm `_compute_label_and_pos_weights` tính lại `pos_weight` sau khi mở rộng mask (giới hạn trong `[0.5, 5.0]`), kèm tùy chọn `--safe-share-exclude` nếu cần loại riêng tập có mẫu âm khó như `vNonPornDifficult` của `pornography-2k`.

---

## 4. Overfitting & Overconfidence trên Đặc trưng Đóng băng

Trong `causal_fusion_v1`, 3 backbone (`VideoMAE`, `SigLIP`, `AST`) đã đóng băng và xuất ra các vector `768` chiều (tổng `2304` chiều/cửa sổ). Mạng lõi chỉ có vài triệu tham số nhưng lại chạy đủ 25 epochs không dừng sớm:

- **Ở Epoch 04–07:** `val_macro_pr_auc` đạt đỉnh **`0.9939`** (`train_loss = 0.0449–0.1160`).
- **Từ Epoch 12 đến Epoch 25:** `train_loss` tụt từ `0.0085` xuống **`0.0003`** (riêng `nsfw` và `disturbing` chạm `0.0000`), trong khi `val_macro_pr_auc` không tăng thêm mà giảm nhẹ về `0.9920`.

Khi mô hình cố ép `train_loss` về `0.0000` với BCE thuần, nó phải đẩy các trọng số lên rất lớn để logit của tập `train` tiến ra $\pm\infty$. Hệ quả trực tiếp thể hiện ở `calibration.json` của `v1`:
- `temperature["disturbing"] = 2.156` (nhiệt độ phải chia hơn 2 lần để làm dịu độ tự tin thái quá của logit!).
- Trên `test`, nhánh `disturbing` đạt `PR-AUC = 0.9406` và `precision = 0.9583`, nhưng **`recall` tụt xuống chỉ còn `0.6237`** (`F2 = 0.6706`) — tức bỏ sót gần 38% video độc hại do ngưỡng `tau = 0.49` quá gắt sau khi dịch phân phối từ `val` (`fold2`) sang `test` (`test-set`).
- Ngược lại, `tau["violence"]` bị kéo xuống tận **`0.06`** do trong `val` chỉ kiểm tra FPR nội miền, khiến khi gặp hoạt hình `elsagate` nó báo động giả tới `35,65%`.

---

## 5. Giải mã 3 Đòn bẩy Chiến lược Huấn luyện `v2`

```mermaid
flowchart LR
    A["1. Early Stopping + Weight Decay\n(patience=5, wd=3e-2, dropout=0.30)"] --> D["Chống ép logit ra vô cực\n& giữ trọng số mượt"]
    B["2. Feature-level Regularization\n(Feature Dropout + Noise + Visual Drop + Label Smoothing)"] --> D
    C["3. Cross-Domain Safe Sharing\n(Safe -> [0,0,0], mask=[1,1,1] trên train)"] --> E["Xóa dấu vân tay nguồn\n& giảm Cross-Domain FPR"]
    D --> F["causal_fusion_v2\n(Tái sử dụng 100% file .pt cũ)"]
    E --> F
```

| Đòn bẩy | Kỹ thuật cụ thể trong `v2` | Ý nghĩa trực giác |
|---|---|---|
| **1. Điều tiết nhịp học & Dừng sớm** | `--early-stopping-patience 5`, `--lr 2e-4`, `--weight-decay 3e-2`, `--dropout 0.30` | Tự động dừng ngay khi `val_PR-AUC` không cải thiện sau 5 epoch, tránh học thuộc nhiễu ở giai đoạn cuối; `weight_decay` lớn hơn giữ trọng số gọn gàng. |
| **2. Feature-level Regularization** | `--feature-dropout 0.20`, `--feature-noise-std 0.02`, `--visual-modality-dropout 0.15`, `--audio-dropout 0.25` | Vì đầu vào là vector `.pt` trích sẵn (không lật/xoay ảnh được), tắt ngẫu nhiên 20% chiều vector, thêm nhiễu Gaussian nhẹ $\sigma = 0,02$, và tắt luân phiên luồng `V_dyn` hoặc `V_stat` giúp phá vỡ "dấu vân tay" cố định của từng dataset. |
| **2b. Label Smoothing** | `--label-smoothing 0.10` | Biến đổi nhãn mục tiêu theo công thức $y_{\text{smooth}} = y(1 - \varepsilon) + 0.5\varepsilon$ ($1 \to 0.95$, $0 \to 0.05$). Điểm cực tiểu của BCE không còn nằm ở $\pm\infty$ nên `train_loss` không bao giờ chạm `0.0000`, triệt tiêu Overconfidence. |
| **3. Cross-Domain Negative Sharing & Calibration** | `--share-safe-negatives`, `--calibrate-cross-domain-fpr` | Chia sẻ mẫu Safe `[0, 0, 0]` / `[1, 1, 1]` trên `train`, đồng thời ràng buộc bước tìm ngưỡng `tau` trên `val` sao cho **cả FPR nội miền lẫn FPR chéo miền đều $\le \text{max\_fpr}$ (`0.10`)**. |

---

## 6. Checklist Đọc kết quả cho lần chạy `causal_fusion_v2`

Khi so sánh `causal_fusion_v2` với `causal_fusion_v1` trên cùng tập `test` (1.653 video), các dấu hiệu cải thiện đúng hướng gồm:

- **Thành công về chống Shortcut:** `cross_domain_fpr` giảm mạnh (các ô `0.49` ở `pornography-2k` $\to$ `disturbing`, `0.3565` ở `elsagate` $\to$ `violence`, `0.25` ở `xd-violence` $\to$ `disturbing` kỳ vọng giảm xuống mức $\le 0.10\text{–}0.15$).
- **Thành công về Calibration & Recall:** `temperature["disturbing"]` tiến gần về `1.0` hơn (giảm từ `2.156`), `tau["violence"]` không còn tụt sát `0.06`, và **`disturbing` Recall / $F_2$ tăng rõ rệt** so với `0.6237` / `0.6706` của `v1`.
- **Thành công về chống Overfitting:** `train_loss` dừng ở vùng lành mạnh (không chạm `0.0000`), và `shortcut_probe["fused_embedding"]` giảm so với `shortcut_probe["raw_input"]` lẫn mức `0.9353` của `v1`.

---

## 7. Kết quả `v2`, Xung đột Ngưỡng 2 Miền & 2 Bẫy Thống kê Calibration

### 7.1 Những gì `v2` đã giải quyết dứt điểm
Thực nghiệm `causal_fusion_v2` (dừng sớm ở **Epoch 10**) chứng minh 3 đòn bẩy đã triệt tiêu gần như hoàn toàn báo động giả chéo miền mà không làm giảm `Macro PR-AUC` (`0.9795`):
- `pornography-2k` sạch $\to$ đoán nhầm `disturbing`: **`49,0%` $\rightarrow$ `2,0%`**.
- `elsagate` sạch $\to$ đoán nhầm `violence`: **`35,65%` $\rightarrow$ `1,81%`**.
- `xd-violence` sạch $\to$ đoán nhầm `disturbing`: **`25,0%` $\rightarrow$ `0,33%`**.
- `Macro F2`: **`0.8827` $\rightarrow$ `0.9081`** (riêng `disturbing` Recall tăng từ `0.6237` $\rightarrow$ `0.7085`).

### 7.2 Tại sao nhánh `disturbing` vẫn bị kẹt giữa `elsagate` và `disturbed-youtube-kids`?
Ngay từ đầu vào thô (`raw_input`), `shortcut_probe` đạt `macro_f1 = 0.9316`: đặc trưng của **hoạt hình (`animation`)** và **video người thật (`live_action`)** tách biệt rất rõ. Nhánh `disturbing` phải đồng thời gánh 2 tập dữ liệu lệch kích thước gấp **7,4 lần**:
- `elsagate`: **3.295 video `animation`** (`PR-AUC = 0.9493`, `Precision = 0.9899`, `Recall = 0.7050`, `FPR = 0.0060`).
- `disturbed-youtube-kids`: **446 video `live_action`** (`PR-AUC = 0.8075`, `Recall = 0.7647`, `FPR = 0.2593`).

Khi ép cả hai miền dùng chung một vạch cắt $\tau$, hai phân phối điểm rủi ro kéo ngược nhau:

```text
Điểm xác suất:   0.0 -------- 0.30 -------- 0.55 ---------------- 1.0
Elsagate:        [Video sạch]     |  [Video độc hại: 0.35 -> 0.99]
(animation)      (dưới 0.25)      ^
                       Cắt riêng ở đây (~0.30):
                       Tăng Recall Elsagate mà FPR vẫn thấp!

Disturbed-YT:    [Video sạch: có mẫu lên tới 0.50] | [Độc hại: > 0.60]
(live_action)                                      ^
                                         Cắt riêng ở đây (>= 0.55)
                                         mới chặn được 25,93% báo động giả!
```

### 7.3 Hướng 1 (Tách 2 ngưỡng theo miền) và 2 bẫy thống kê phải vá
Thay vì vội đổi kiến trúc hay thu thập thêm dữ liệu ngay, **Hướng 1** tách riêng ngưỡng hậu xử lý `tau_by_domain["disturbing"]["animation"]` và `tau_by_domain["disturbing"]["live_action"]` trực tiếp trên checkpoint `causal_fusion_v2` (`--eval-checkpoint --domain-calibration`), đồng thời vá 2 bẫy thống kê:

1. **Bẫy gộp mẫu Safe trên miền `live_action`:** Trong `val` miền `live_action`, video Safe của `xd-violence` và `pornography-2k` (FPR $\le 2\%$) áp đảo hoàn toàn ~25 video Safe của `disturbed-youtube-kids`. Nếu chỉ ràng buộc FPR *trung bình cả miền* $\le 0.10$, ngưỡng sẽ không được đẩy lên và `disturbed-youtube-kids` vẫn kẹt ở `FPR ~ 25%`.
   - **Cách vá:** Ràng buộc **`max_dataset_fpr <= max_fpr`** — tính FPR riêng trên *từng dataset* trong miền đó và bắt mọi dataset đều phải $\le \text{max\_fpr}$.
2. **Phương sai cao do `val` nhỏ (~45 video của `disturbed-youtube-kids`):** Chỉ 1–2 mẫu lệch đã làm FPR nhảy 4–8%.
   - **Cách vá:** Xuất thêm bảng **đường quét ngưỡng (`threshold_sweep`)** tại các mốc `0.10 → 0.90` trên cả `val` và `test` để quan sát toàn bộ đường đánh đổi `Recall` vs. `FPR`, tránh lệ thuộc mù quáng vào 1 điểm ngưỡng tự động.
3. **Thứ tự tính toán & Sàn an toàn cho Hysteresis:** Luôn fit **Temperature Scaling ($T$)** trước, tìm `tau_by_domain` trên $\sigma(z / T)$, rồi tính `tau_med_by_domain` / `tau_high_by_domain` trên cửa sổ sạch cùng miền với sàn an toàn $\tau_{\text{med}} \ge \max(0.5 \cdot \tau_{\text{dom}}, 0.10)$ để không tụt về sát `0`.

> **Tiêu chí quyết định bước tiếp theo:** Nếu sau khi tách 2 ngưỡng mà `elsagate` đạt Recall cao và `disturbed-youtube-kids` giữ được Recall chấp nhận được ở `FPR <= 0.10`, Hướng 1 đã đủ giải quyết bài toán (và sẽ đóng gói thêm `domain_router` ở bước serving). Ngược lại, nếu Recall của `disturbed-youtube-kids` tụt quá sâu trên bảng `threshold_sweep`, ta có bằng chứng định lượng rõ ràng để chuyển sang bổ sung thêm dữ liệu `live_action` thiếu nhi.
