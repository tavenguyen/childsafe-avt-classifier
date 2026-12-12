---
doc_id: CONCEPT-TRAIN-000
title: "Bản đồ Chiến lược Huấn luyện & Trích xuất Đặc trưng End-to-End"
subtitle: "Tổng quan 2 giai đoạn, luồng dữ liệu Local PC → Cloudflare Tunnel → Colab T4 → Drive 5TB và danh mục 4 tài liệu chi tiết"
version: "0.1.0"
status: draft
date: "2026-12-12"
language: vi
scope: "Bản đồ tổng thể quy trình chuẩn hóa 9.164 video, truyền phát qua Cloudflare Tunnel, trích xuất 3 Frozen Backbones trên Colab T4 và huấn luyện Online Causal Network"
related: "docs/00-idea.md, docs/concepts/architecture/00-architecture-overview.md, docs/datasets-and-citations.md"
---

# Bản đồ Chiến lược Huấn luyện & Trích xuất Đặc trưng End-to-End

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + Reference Map — bản đồ tổng thể quy trình trích xuất & huấn luyện |
| Đối tượng đọc | Nhóm nghiên cứu, kỹ sư ML, kỹ sư hạ tầng dữ liệu |
| Mục tiêu | Nắm trọn vẹn kiến trúc vận hành từ kho `.mp4` trên máy cá nhân Windows qua Colab T4 đến khi xuất trọng số `FP16`, dùng làm đề cương trực tiếp để sinh code |
| Kiến trúc mô hình liên quan | [00-architecture-overview.md](../architecture/00-architecture-overview.md) |

---

## 1. Kết luận cốt lõi

> **Tách biệt hoàn toàn phần nặng (chạy 1 lần) và phần nhẹ (huấn luyện nhiều lần):** Toàn bộ **9.164 video `.mp4`** (**157,73 GB** / **545,71 giờ**) được giữ nguyên trên máy Windows và phát theo yêu cầu qua **Cloudflare Tunnel** lên **Google Colab T4**. Colab chỉ lưu tạm tối đa **8 video** để trích xuất bằng 3 backbone đóng băng (`VideoMAE`, `CLIP/SigLIP`, `AST`) rồi xóa ngay `.mp4` gốc, nén toàn bộ kho dữ liệu thành **~1,5–3 GB** vector `FP16` (`.pt`) trên **Google Drive 5TB**. Nhờ vậy, phần mạng học sâu cốt lõi (`train_fusion.py`) chỉ mất **~20–30 phút** cho mỗi lần thử nghiệm.

![Chiến lược Huấn luyện và Trích xuất Đặc trưng End-to-End](./assets/fig01_end_to_end_training_blueprint.png)

---

## 2. Triết lý tách 2 giai đoạn (Two-Stage Decoupling)

| Tiêu chí | Giai đoạn 1: Frozen Feature Extraction | Giai đoạn 2: Trainable Online Causal Core |
|---|---|---|
| **Số lần chạy** | **1 lần duy nhất** trên toàn bộ 9.164 video | **Nhiều lần** (thử nghiệm hyperparameter, Ablation $L$) |
| **Đầu vào** | Video `.mp4` thô (`157,73 GB`, `545,71h`) qua Tunnel | Kho `.pt` (`~1,5–3 GB`) đọc trực tiếp từ Drive 5TB |
| **Thành phần chạy** | `VideoMAE` + `CLIP/SigLIP` + `AST` (`FP16`, đóng băng) | `Causal Conv1D` + `Cross-Modal Attention` + `Top-K MIL` |
| **Đầu ra** | `<video_id>.pt` chứa `{V_dyn, V_stat, A, label, mask}` | Trọng số `FP16` đã hiệu chỉnh phục vụ Backend Inference |
| **Thời gian ước tính** | Chia 4 phiên độc lập (xác định qua Pilot 20 video) | **~20–30 phút / lần** trên Colab T4 |

---

## 3. Ánh xạ từ Tài liệu sang Mã nguồn Đích

Bộ tài liệu này là đặc tả kỹ thuật trực tiếp cho 3 script thực thi chính:

| Script đích | Vai trò | Tài liệu đặc tả tương ứng |
|---|---|---|
| `local_tunnel_server.py` (Windows) | Quét `data/raw/`, sinh `manifest.json` + `pilot_manifest.json`, phục vụ HTTP `Range` có xác thực qua `cloudflared` | [01-data-harmonization-and-manifest.md](./01-data-harmonization-and-manifest.md) · [02-local-to-colab-tunnel-architecture.md](./02-local-to-colab-tunnel-architecture.md) |
| `colab_extractor.py` (Colab T4) | Kéo gối đầu 8 video, chạy Shared Decoding + 3 Backbones `FP16`, kiểm tra toàn vẹn, xóa `.mp4`, đồng bộ lô 50 `.pt` | [03-colab-producer-consumer-and-extraction.md](./03-colab-producer-consumer-and-extraction.md) |
| `train_fusion.py` (Colab T4) | Huấn luyện mạng nhân quả đa phương thức với `Masked BCE`, `Modality Dropout`, `Top-K MIL` và đánh giá Ablation | [04-execution-roadmap-pilot-and-training.md](./04-execution-roadmap-pilot-and-training.md) |

---

## 4. Mục lục bộ tài liệu Huấn luyện (`docs/concepts/training/`)

| STT | Tài liệu | Nội dung trọng tâm |
|---|---|---|
| 01 | [01-data-harmonization-and-manifest.md](./01-data-harmonization-and-manifest.md) | Quy đổi 4 tập dữ liệu (`9.164` files), vector `Mask`, JSON Schema cho `manifest.json` và cấu trúc tệp `.pt` (`FP16`) |
| 02 | [02-local-to-colab-tunnel-architecture.md](./02-local-to-colab-tunnel-architecture.md) | Giải thích cơ chế PC gửi dữ liệu lên Colab qua Cloudflare Tunnel, `HTTP Range 206`, bảo mật Token và ranh giới an toàn Drive |
| 03 | [03-colab-producer-consumer-and-extraction.md](./03-colab-producer-consumer-and-extraction.md) | Kiến trúc Producer–Consumer 2 luồng, hàng đợi 8 video, Shared Decoding `16 → 4`, Integrity Gate và Batch Sync 50 tệp |
| 04 | [04-execution-roadmap-pilot-and-training.md](./04-execution-roadmap-pilot-and-training.md) | Công thức Pilot Benchmark 20 video, lộ trình 4 phiên trích xuất, huấn luyện `train_fusion.py` và Ablation Study $L \in \{4, 8, 16\}$ |
