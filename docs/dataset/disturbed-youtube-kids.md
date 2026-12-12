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

Toàn bộ 5 file đều ở định dạng **JSON Lines (NDJSON)**, chỉ chứa **metadata + YouTube video `id`** (không chứa sẵn file `.mp4` hay `.wav`).

| File | Dung lượng | Nội dung & Nhãn | Giá trị sử dụng |
|---|---|---|---|
| `groundtruth_videos.json` | ~20 MB | **4.797 video gán tay** (`classification_label`: `1.513 suitable`, `929 disturbing`, `419 restricted`, `1.936 irrelevant`) | **Nguồn nhãn thật duy nhất** |
| `elsagate_related_videos.json` | ~985 MB | 233K video liên quan Elsagate (chỉ có `prediction` từ model bài báo) | Không có nhãn tay |
| `other_child_related_videos.json` | ~613 MB | 155K video thiếu nhi khác (chỉ có `prediction`) | Không có nhãn tay |
| `random_videos.json` | ~1.74 GB | 482K video ngẫu nhiên (chỉ có `prediction`) | Không có nhãn tay |
| `popular_videos.json` | ~48 MB | 11K video phổ biến (chỉ có `prediction`) | Không có nhãn tay |

---

## 2. Vai trò của 4 file lớn (~881K video)

Trong bài báo [P4], nhóm tác giả tách làm 2 giai đoạn: trích một tập con để gán nhãn thủ công làm chuẩn huấn luyện, và thu thập quy mô lớn để **đo lường hiện trạng trên toàn YouTube**.

Bốn file lớn (`elsagate_related_videos.json`, `other_child_related_videos.json`, `random_videos.json`, `popular_videos.json`) được thu thập theo kiểu **"vết dầu loang" (snowball sampling)** từ 12.097 video hạt giống qua 3 bước nhảy gợi ý:

- **Đo tỷ lệ phơi nhiễm của trẻ em:** Dùng mô hình đã huấn luyện để quét ~881K video nhằm trả lời câu hỏi *"Trẻ xem video lành mạnh thì sau bao nhiêu lượt gợi ý sẽ gặp video độc hại?"* (bài báo ghi nhận `1,05%` nhóm Elsagate-related là độc hại và `3,5%` xác suất gặp trong 10 lượt gợi ý).
- **Kho Metadata quy mô lớn:** Lưu tiêu đề, mô tả, thẻ tag, lượt xem/thích/không thích phục vụ phân tích thuật toán gợi ý YouTube (có thể tham khảo cho bộ lọc Metadata Tầng 2, không dùng huấn luyện Audio-Visual).

---

## 3. Vì sao chỉ huấn luyện trên `groundtruth_videos.json`?

1. **Nhãn thật (Ground Truth) vs Nhãn dự đoán (Pseudo-label):**
   - `groundtruth_videos.json` là file duy nhất được **con người kiểm duyệt thủ công** (2 tác giả và 76 sinh viên đánh giá chéo, độ đồng thuận Fleiss' $\kappa = 0.60$) tạo ra `classification_label`.
   - 4 file lớn không được con người xem; trường `prediction` chỉ là kết quả đoán lại của bộ phân loại cũ (độ chính xác `84,3%`). Huấn luyện trên đó sẽ khiến mô hình mới học theo sai số cũ (*confirmation bias / label noise*).
2. **Bản chất `prediction` cũ chỉ dựa trên Metadata:**
   - Mô hình cũ chủ yếu dùng tiêu đề, thẻ tag, thumbnail và thống kê lượt xem — không phân tích chuỗi khung hình động và âm thanh theo từng cửa sổ như `VideoMAE + CLIP + AST`.
3. **Tối ưu chi phí tải `.mp4` và đúng phạm vi nhãn:**
   - Tải ~881K video qua `yt-dlp` là bất khả thi. Tập `groundtruth_videos.json` cung cấp đúng phần cốt lõi cho nhãn **Disturbing/Horror**: `929 disturbing` (dương) và `1.513 suitable` (âm hoạt hình/thiếu nhi).
   - **Lưu ý:** Không dùng `419 restricted` cho nhãn `NSFW/Sexual` (xem `DD-14` trong [00-idea.md](../00-idea.md#L642)).
