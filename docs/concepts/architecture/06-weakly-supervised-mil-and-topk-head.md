---
doc_id: CONCEPT-ARCH-006
title: "Học Giám sát yếu Top-K MIL & Masked BCE Loss"
subtitle: "Giải quyết nhãn cấp video, Hard Negative Mining và chiến lược mặt nạ đa tập dữ liệu"
version: "0.1.0"
status: draft
date: "2026-12-11"
language: vi
scope: "Lý do loại Mean Pooling và ngưỡng cứng lúc huấn luyện, cơ chế Top-K MIL trên cả video dương và video âm, Masked BCE hai cấp và sự tách biệt với Online Inference"
related: "docs/00-idea.md (mục 3.4, 3.8, DD-03, DD-12), docs/concepts/architecture/00-architecture-overview.md, docs/concepts/architecture/07-production-bottlenecks-and-runtime-optimization.md"
---

# Học Giám sát yếu Top-K MIL & Masked BCE Loss

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation — giải thích tầng đầu ra huấn luyện đa nhãn giám sát yếu |
| Đối tượng đọc | Nhóm nghiên cứu và kỹ sư ML |
| Mục tiêu | Hiểu cách biến xác suất $T \times 3$ thành đại diện cấp video khi huấn luyện, vai trò kép của $\text{Top-}K$ trên $y=1$ và $y=0$, và cách ghép 3 tập dữ liệu bằng `Masked BCE` |
| Tài liệu liên quan | Tổng quan: [00-architecture-overview.md](./00-architecture-overview.md) · Suy luận Online: [07-production-bottlenecks-and-runtime-optimization.md](./07-production-bottlenecks-and-runtime-optimization.md) |

---

## 1. Tại sao không dùng Mean Pooling hay Ngưỡng cứng lúc huấn luyện?

Các tập dữ liệu quy mô lớn (*XD-Violence*, *Elsagate*, *Pornography-2k*) chỉ cung cấp **nhãn yếu cấp video** (ví dụ cả video 10 phút gắn 1 nhãn `Violence = 1`), không gán mốc từng giây. Khi đi qua 4 tầng mạng, một video có $T = 150$ cửa sổ ($W = 4\text{s}$) trả về ma trận $T \times 3$ điểm xác suất.

| Phương pháp gom điểm | Phép tính trên video $10$ phút ($2$ ô `0.95`, $148$ ô `0.01`) | Vấn đề chí mạng |
|---|---|---|
| **Mean Pooling toàn video** | $\frac{2 \times 0.95 + 148 \times 0.01}{150} \approx \mathbf{0.022}$ | Tín hiệu độc hại bị **pha loãng**; mô hình đoán đúng vẫn bị phạt nặng |
| **Ngưỡng cứng ($p_t > 0.5$)** | Epoch đầu mọi điểm nằm ở `0.1–0.2` $\rightarrow$ **0 ô vượt ngưỡng** | Tập chọn bị **rỗng**, gradient bằng $0$, mô hình không học tiếp |
| **$\text{Top-}K$ MIL Pooling (Chọn)** | Sắp xếp giảm dần, lấy trung bình $K = \lfloor \frac{T}{q} \rfloor + 1$ ô cao nhất | Giữ trọn tín hiệu đỉnh ở $y=1$ và luôn có gradient ở mọi epoch |

![So sánh Mean Pooling, Ngưỡng cứng và Top-K MIL trên video độc hại và video sạch](./assets/fig19_mil_mean_vs_threshold_vs_topk.png)

---

## 2. Tác dụng kép của $\text{Top-}K$ trên Video Độc hại ($y=1$) và Video Sạch ($y=0$)

Phép lấy trung bình $K$ cửa sổ cao điểm nhất (ví dụ $q = 16$, với $T = 150 \Rightarrow K = 10$) được áp dụng cho **cả hai lớp**:

- **Trên video độc hại ($y = 1$):** Gom đúng cụm cửa sổ có xác suất cao nhất (thường phủ trọn cảnh đánh nhau hoặc hù dọa) để kéo điểm đại diện lên sát $1.0$, bất chấp phần còn lại của video lành mạnh.
- **Trên video sạch ($y = 0$) — Online Hard Negative Mining:** Nhóm $K$ cửa sổ cao điểm nhất trong một video lành mạnh chính là những cảnh **dễ gây nhầm lẫn nhất** (chơi thể thao va chạm mạnh, hoạt hình chạy nhảy nhanh, tiếng la hét cổ vũ). Việc ép riêng nhóm $K$ đỉnh giả này về $0$ giúp giảm mạnh **báo động giả (False Positive)**.

> **Bổ sung thực chiến (Regularization):** Khi tập dữ liệu có độ dài chuỗi $T$ biến thiên lớn, có thể thêm thành phần điều chuẩn **Temporal Smoothness** ($\lambda_1 \sum_t |p_t - p_{t-1}|^2$) và **Sparsity** ($\lambda_2 \sum_t p_t$) theo chuẩn bài báo MIL để hạn chế điểm nhảy giật cục giữa các cửa sổ liền kề.

---

## 3. Đầu ra $T \times 3$ & $\text{Masked BCE Loss}$ trên 3 nguồn dữ liệu

Đầu ra cuối của mạng Audio-Visual đi qua `Linear(512 -> 3) + Sigmoid` để xuất **3 xác suất độc lập** trên từng cửa sổ: `Violence`, `Disturbing/Horror`, `NSFW/Sexual` (còn `Toxic Speech` chạy riêng ở nhánh Transcript).

![Đầu ra đa nhãn T x 3 và ma trận giám sát Masked BCE](./assets/fig20_multilabel_masked_bce_matrix.png)

Vì không có bộ dữ liệu nào gán đủ cả 3 nhãn, mỗi cặp `(mẫu i, nhãn l)` mang một mặt nạ nhị phân $m_{il} \in \{0, 1\}$:

$$\mathcal{L}_l = \frac{\sum_i m_{il}\,\mathrm{BCE}\!\left(\bar{p}_{il}^{\,\mathrm{Top}\text{-}K},\; y_{il}\right)}{\max\!\left(1,\; \sum_i m_{il}\right)}, \qquad \mathcal{L} = \sum_{l=1}^{3} w_l \,\mathcal{L}_l$$

- **Ô có nhãn (`1` hoặc `0`, $m_{il} = 1$):** Tham gia cập nhật gradient bình thường.
- **Ô khuyết nhãn (`null`, $m_{il} = 0$):** Bị khóa hoàn toàn khỏi loss — tuyệt đối **không điền `0`** (nếu hạ `null` xuống `0`, mô hình sẽ học sai rằng mọi video *Elsagate* đều không chứa bạo lực).

---

## 4. Điểm tách biệt giữa Huấn luyện (Offline) và Chạy thật (Online)

| Khía cạnh | Huấn luyện (Offline Training) | Chạy thật (Online Inference) |
|---|---|---|
| **Độ dài chuỗi đầu vào** | Cố định trọn vẹn cả file video ($T$ cửa sổ) | Tăng dần hoặc trượt theo $L$ cửa sổ gần nhất |
| **$\text{Top-}K$ MIL Pooling** | **BẮT BUỘC DÙNG** để gom thành 1 điểm cấp video | **BỎ QUA** — không có nhãn tổng và không có tương lai |
| **Đầu ra sử dụng** | $\bar{p}_{il}^{\,\mathrm{Top}\text{-}K}$ đi vào Masked BCE Loss | Lấy trực tiếp $p_t = (p_{t,\mathrm{V}}, p_{t,\mathrm{D}}, p_{t,\mathrm{N}})$ qua bộ lọc Hysteresis |
