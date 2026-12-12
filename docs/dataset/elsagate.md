---
doc_id: DATASET-003
title: "Elsagate Dataset: Cấu trúc, Chọn lọc Video gốc và Ánh xạ nhãn"
subtitle: "Lý do chỉ giữ thư mục videos (.mp4), bỏ frames/motions và danh sách 6 gói train/test"
version: "0.1.0"
status: draft
date: "2026-12-12"
language: vi
scope: "Mô tả cấu trúc bộ dữ liệu Elsagate (Ishikawa et al., 2019), quyết định loại bỏ frames/motions và cách ánh xạ nhãn Disturbing/Horror"
related: "docs/00-idea.md (mục 3.3, 3.7, DD-14), docs/datasets-and-citations.md"
---

# Elsagate Dataset: Cấu trúc, Chọn lọc Video gốc và Ánh xạ nhãn

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + Reference ngắn |
| Đối tượng đọc | Nhóm nghiên cứu, kỹ sư ML |
| Mục tiêu | Hiểu lý do chỉ giữ lại `.mp4` gốc trong `videos`, bỏ qua `frames`/`motions` và nắm rõ 6 gói train/test |
| Nguồn dữ liệu | Ishikawa, Bollis, Ávila, *Combating the Elsagate Phenomenon*, arXiv:1904.08910 / IWBF 2019 ([P5]) |

---

## 1. Vì sao chỉ giữ `videos` (`.mp4`), bỏ `frames` và `motions`?

Trong kiến trúc **VideoMAE + CLIP/SigLIP + AST**, chỉ các tệp `.mp4` gốc mới đáp ứng đúng đầu vào:

- **Khớp 3 Backbone đóng băng:** `VideoMAE` cần khối `16` khung hình liên tiếp theo không gian–thời gian (ảnh cắt sẵn trong `frames` chỉ có tốc độ `1 fps` nên thiếu thông tin chuyển động), `AST` cần luồng âm thanh `16 kHz` (không có trong `frames` hay `motions`), còn `motions` (MPEG Motion Vectors) chỉ dành cho mạng CNN nhẹ của bài báo gốc.
- **Đồng nhất tiền xử lý:** Cả 4 tập dữ liệu (`Elsagate`, `XD-Violence`, `Pornography-2K`, `Disturbed YouTube Kids`) cùng đi qua một pipeline trích xuất từ `.mp4`, tránh sai lệch phân phối (*preprocessing mismatch*) giữa lúc huấn luyện và lúc chạy thật trên YouTube.
- **Tiết kiệm dung lượng:** Loại bỏ `frames` và `motions` giải phóng hơn **70 GB** ổ đĩa.

---

## 2. Danh sách 6 gói video cần giữ lại (3.295 video)

| Tập | Gói dữ liệu | Số video | Nhãn & Mặt nạ (`[Violence, Disturbing, NSFW]`) |
|---|---|---|---|
| **Train (`2.686`)** | `elsagate_videos_fold1.tar.gz` (`612`) + `elsagate_videos_fold2.tar.gz` (`507`) | **1.119** | `Disturbing/Horror = 1`, `Mask = [0, 1, 0]` |
| **Train (`2.686`)** | `safe_videos_fold1.tar.gz` (`784`) + `safe_videos_fold2.tar.gz` (`783`) | **1.567** | `Disturbing/Horror = 0`, `Mask = [0, 1, 0]` |
| **Test (`609`)** | `elsagate_videos_test.tar.gz` (`278`) + `safe_videos_test.tar.gz` (`331`) | **609** | Giữ tách biệt hoàn toàn khỏi Train để đánh giá tổng quát hóa theo thời gian (thu thập cách Train 7 tháng) |
