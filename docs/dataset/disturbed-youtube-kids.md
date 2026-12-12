---
doc_id: DATASET-001
title: "Disturbed YouTube for Kids: Cấu trúc và Cách sử dụng"
subtitle: "Giải thích ý nghĩa 5 file JSON và lý do chỉ huấn luyện trên groundtruth_videos.json"
version: "0.1.0"
status: draft
date: "2026-12-12"
language: vi
scope: "Mô tả 5 file metadata NDJSON trong data/raw/disturbed-youtube-kids/ và phạm vi sử dụng cho nhãn Disturbing/Horror"
related: "docs/00-idea.md (mục 3.3, 3.7, DD-14), docs/datasets-and-citations.md"
---

# Disturbed YouTube for Kids: Cấu trúc và Cách sử dụng

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + Reference ngắn |
| Đối tượng đọc | Nhóm nghiên cứu, kỹ sư ML |
| Mục tiêu | Hiểu rõ ý nghĩa 5 file `.json` trong bộ dữ liệu [P4] và lý do chỉ huấn luyện trên `groundtruth_videos.json` |
| Nguồn dữ liệu | Papadamou et al., *Disturbed YouTube for Kids*, ICWSM/AAAI 2020 |

---

## 1. Ý nghĩa 5 file `.json` trong `disturbed-youtube-kids/`

Cả 5 file đều dùng định dạng JSON Lines (NDJSON) và chỉ lưu metadata cùng YouTube video `id`, không có sẵn file `.mp4` hay `.wav`.

| File | Dung lượng | Nội dung & Nhãn | Giá trị sử dụng |
|---|---|---|---|
| `groundtruth_videos.json` | ~20 MB | **4.797 video gán tay** (`classification_label`: `1.513 suitable`, `929 disturbing`, `419 restricted`, `1.936 irrelevant`) | **Nguồn nhãn thật duy nhất** |
| `elsagate_related_videos.json` | ~985 MB | 233K video liên quan Elsagate (chỉ có `prediction` từ model bài báo) | Không có nhãn tay |
| `other_child_related_videos.json` | ~613 MB | 155K video thiếu nhi khác (chỉ có `prediction`) | Không có nhãn tay |
| `random_videos.json` | ~1.74 GB | 482K video ngẫu nhiên (chỉ có `prediction`) | Không có nhãn tay |
| `popular_videos.json` | ~48 MB | 11K video phổ biến (chỉ có `prediction`) | Không có nhãn tay |

---

## 2. Vai trò của 4 file lớn (~881K video)

Trong bài báo [P4], nhóm tác giả gán nhãn thủ công một tập nhỏ để huấn luyện, rồi dùng mô hình đó quét trên tập lớn nhằm đo hiện trạng video độc hại trên YouTube.

Bốn file lớn (`elsagate_related_videos.json`, `other_child_related_videos.json`, `random_videos.json`, `popular_videos.json`) được gom theo kiểu snowball sampling từ 12.097 video hạt giống qua 3 bước nhảy gợi ý. Tác giả dùng kho dữ liệu này để ước lượng xác suất trẻ gặp nội dung độc hại khi xem theo chuỗi gợi ý (kết quả ghi nhận `1,05%` video nhóm Elsagate-related là độc hại và `3,5%` xác suất gặp trong 10 lượt gợi ý). Ngoài ra, metadata của gần 900K video (tiêu đề, mô tả, thẻ tag, lượt xem, lượt thích/không thích) có thể dùng tham khảo cho bộ lọc Metadata Tầng 2, nhưng không dùng cho nhánh Audio-Visual.

---

## 3. Vì sao chỉ huấn luyện trên `groundtruth_videos.json`?

Chỉ `groundtruth_videos.json` có nhãn `classification_label` do người thật kiểm duyệt (2 tác giả cùng 76 sinh viên đánh giá chéo, độ đồng thuận Fleiss' $\kappa = 0.60$). Bốn file lớn còn lại không qua kiểm duyệt thủ công; trường `prediction` chỉ là kết quả đoán lại của bộ phân loại cũ với độ chính xác `84,3%`. Nếu tải video từ 4 file này về train, mô hình mới sẽ học theo chính sai số của mô hình cũ (*confirmation bias / label noise*).

Hơn nữa, mô hình của Papadamou et al. chủ yếu phân tích tiêu đề, thẻ tag, thumbnail và thống kê lượt xem, nên nhãn `prediction` không phản ánh diễn biến khung hình và âm thanh theo từng cửa sổ thời gian như `VideoMAE + CLIP + AST`.

Về mặt thực tế, việc tải gần 881K video `.mp4` qua `yt-dlp` là bất khả thi về băng thông lẫn dung lượng lưu trữ. Tập `groundtruth_videos.json` cung cấp đúng phần cốt lõi cho nhãn `Disturbing/Horror`: `929 disturbing` (dương) và `1.513 suitable` (âm hoạt hình/thiếu nhi). Lưu ý không dùng `419 restricted` cho nhãn `NSFW/Sexual` theo quyết định `DD-14` trong [00-idea.md](../00-idea.md#L642).

---

## 4. Kết quả kiểm tra video còn khả dụng thực tế

Do dữ liệu thu thập từ giai đoạn 2018–2020, nhiều video đã bị YouTube gỡ bỏ hoặc chuyển sang riêng tư. Khi chạy kiểm tra tự động bằng [prepare_disturbed_yt_kids.py](../../scripts/prepare_disturbed_yt_kids.py) (`mode = check`, ngày 2026-12-12) trên toàn bộ `2.442` video thuộc hai nhãn mục tiêu trong `groundtruth_videos.json`, kết quả ghi nhận **446 video còn khả dụng** (`~18,3%`):

| Nhãn | Còn khả dụng | Không khả dụng | Tổng gốc |
|---|---|---|---|
| `disturbing` | **176** | 753 | 929 |
| `suitable` | **270** | 1.243 | 1.513 |
| **Tổng cộng** | **446** | **1.996** | **2.442** |
