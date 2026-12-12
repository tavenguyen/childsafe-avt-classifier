---
doc_id: CONCEPT-TRAIN-001
title: "Chuẩn hóa Dữ liệu, Vector Mặt nạ & Cấu trúc Tệp .pt"
subtitle: "Quy đổi 4 tập dữ liệu thực tế (9.164 video / 545,71h), đặc tả manifest.json và giải phẫu tensor FP16"
version: "0.1.0"
status: draft
date: "2026-12-12"
language: vi
scope: "Thống kê kho dữ liệu thô trên data/raw/, bảng quy đổi Label và Loss Mask 3 chiều, schema của manifest.json / pilot_manifest.json và định dạng <video_id>.pt"
related: "docs/datasets-and-citations.md, docs/concepts/architecture/06-weakly-supervised-mil-and-topk-head.md"
---

# Chuẩn hóa Dữ liệu, Vector Mặt nạ & Cấu trúc Tệp .pt

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + Reference — chuẩn hóa dữ liệu đầu vào và định dạng lưu trữ trung gian |
| Đối tượng đọc | Kỹ sư dữ liệu, kỹ sư ML |
| Mục tiêu | Định nghĩa chính xác cách gom 4 tập dữ liệu khác miền về một schema chung không gây lệch gradient và chuẩn hóa cấu trúc tệp `.pt` |

---

## 1. Kết luận cốt lõi

> **Một định dạng chung cho 4 nguồn không đồng nhất:** Toàn bộ **9.164 tệp `.mp4`** khả dụng trên ổ đĩa (**157,73 GB** / **545,71 giờ**, **0 lỗi header**) được cắt theo cửa sổ không chồng lấn $W = 4\text{s}$ ($\approx 491.139$ cửa sổ) và gắn kèm vector mặt nạ **`Mask` $\in \{0, 1\}^3$**. Mỗi tệp chỉ cập nhật gradient tại đúng trục nhãn mà bộ dữ liệu gốc có kiểm chứng, sau đó được nén thành tệp `<video_id>.pt` (`FP16`) giúp giảm dung lượng lưu trữ **~50–100 lần** (xuống còn **~1,5–3 GB**).

![Chuẩn hóa 4 Tập dữ liệu, Vector Mặt nạ và Cấu trúc Tệp .pt](./assets/fig02_data_harmonization_and_pt_schema.png)

---

## 2. Bức tranh Kho dữ liệu Thực tế (`data/raw/`)

Bảng dưới đây tổng hợp dữ liệu đã chuẩn hóa thành `.mp4` và kiểm tra toàn vẹn header bằng [scan_video_durations.py](../../../scripts/scan_video_durations.py):

| Tập dữ liệu | Nguồn vật lý chuẩn hóa | Số lượng thực tế | Thời lượng & Dung lượng | Nhãn mục tiêu (`Label`) | Vector Mặt nạ (`Mask`) | Vai trò trong hệ thống |
|---|---|---|---|---|---|---|
| **XD-Violence** | Video `.mp4` gốc (`training/` + `videos/`) | **3.754** files | **176,14h** — 66,08 GB | `Violence = 1/0` | `[1, 0, 0]` | Xương sống cho hành vi bạo lực đa bối cảnh |
| **Elsagate Dataset** | Gói `*_videos_*.tar.gz` (bỏ `frames` & `motions`) | **2.964** files | **149,17h** — 31,36 GB | `Disturbing = 1/0` | `[0, 1, 0]` | Xương sống cho hoạt hình trá hình (giữ tách `test-set` đánh giá độc lập) |
| **Disturbed YT Kids** | Lọc `id` từ `groundtruth_videos.json` (`disturbing` & `suitable`) | **446** files | **79,46h** — 15,47 GB | `Disturbing = 1/0` | `[0, 1, 0]` | Bổ sung video YouTube Kids thực tế & live-action Elsagate |
| **Pornography-2K** | Video `.mp4` (`vPorn`, `vNonPorn`) | **2.000** files | **140,94h** — 44,82 GB | `NSFW = 1/0` | `[0, 0, 1]` | Xương sống cho nội dung khiêu dâm / nhạy cảm (video câm điền `0` ở AST) |
| **TỔNG CỘNG** | **4 tập dữ liệu chuẩn hóa** | **9.164** files | **545,71h** — **157,73 GB** | **3 đầu ra đa nhãn** | **0 lỗi header** | **$\approx 491.139$ cửa sổ ($W = 4\text{s}$)** |

> [!NOTE]
> **Đối chiếu với quy mô công bố trong bài báo gốc:** Các tài liệu trong [docs/dataset/](../../dataset/elsagate.md) ghi nhận số lượng lý thuyết ban đầu của tác giả (ví dụ: Elsagate công bố `3.295` video, XD-Violence `4.754` video, Disturbed YT Kids có `2.442` ID mục tiêu). Con số **9.164** ở bảng trên là **số tệp `.mp4` thực tế còn khả dụng và đã qua kiểm tra header** tại `data/raw/` (do một phần link YouTube đã bị gỡ hoặc nằm ngoài phạm vi tải).

---

## 3. Quy đổi Nhãn & Cơ chế Loss Mask

Mô hình đầu ra dự đoán đồng thời 3 xác suất `[p_violence, p_disturbing, p_nsfw]`. Tuy nhiên, mỗi bộ dữ liệu đơn nguồn chỉ gán nhãn cho **1 trong 3 trục**. Nếu gán mặc định `0` cho 2 trục còn lại (giả sử video *Pornography-2K* không có bạo lực hay video *XD-Violence* không có yếu tố kinh dị), mô hình sẽ bị ép học nhãn âm giả (*false negative supervision*).

Cơ chế **Masked Binary Cross-Entropy** giải quyết triệt để vấn đề này bằng cặp vector:

- `label = [y_V, y_D, y_N]`: giá trị `1.0` hoặc `0.0` tại trục được gán nhãn; trục không có nhãn đặt là `0.0` (chỉ để giữ đúng kiểu tensor, không tham gia tính loss).
- `mask = [m_V, m_D, m_N]`: giá trị `1.0` nếu trục đó được kiểm chứng, `0.0` nếu bỏ qua.

$$\mathcal{L}_{\text{masked}}(p, y, m) = \frac{\sum_{c=1}^{3} m_c \cdot \text{BCE}(p_c, y_c)}{\sum_{c=1}^{3} m_c + \epsilon}$$

Chi tiết lý thuyết và kịch bản *Hard Negative Mining* xem tại [06-weakly-supervised-mil-and-topk-head.md](../architecture/06-weakly-supervised-mil-and-topk-head.md).

---

## 4. Đặc tả `manifest.json` và `pilot_manifest.json`

Trước khi mở Tunnel, script phía Windows quét `data/raw/` và sinh 2 tệp danh mục (không commit lên Git vì chứa cấu trúc nhãn nội bộ):

### 4.1 Schema một bản ghi trong `manifest.json`

```json
{
  "video_id": "xd_violence__v_abc123",
  "dataset": "xd-violence",
  "split": "train",
  "rel_path": "xd-violence/training/1-1004/v_abc123__#1_label_B1-0-0.mp4",
  "duration_sec": 142.5,
  "size_bytes": 18452011,
  "label": [1, 0, 0],
  "mask": [1, 0, 0]
}
```

- **`video_id`:** Mã định danh duy nhất (dạng `<dataset>__<stem_hash_hoac_ten_sach>`). Colab chỉ dùng `video_id` khi gọi API qua Tunnel, không bao giờ gửi `rel_path`.
- **`split`:** Tuân thủ nghiêm ngặt ranh giới đánh giá gốc (`elsagate` giữ nguyên 609 video `test`, `xd-violence` giữ nguyên tập `test`, `pornography-2k` chia theo `video_id` / fold, `disturbed-youtube-kids` chia phân tầng theo `video_id`).

### 4.2 Tập mẫu kiểm thử `pilot_manifest.json` (20 video)

Được trích phân tầng gồm **5 video từ mỗi dataset** (tổng **20 video**), bao phủ cả 3 nhóm:
1. Video ngắn ($< 30\text{s}$) và video dài ($> 10\text{ phút}$).
2. Mẫu dương (`1`) và mẫu âm (`0`).
3. Video có âm thanh bình thường và video câm (đặc biệt trong `pornography-2k`) để kiểm tra nhánh fallback vector `0` của AST.

---

## 5. Giải phẫu Tệp Đầu ra `<video_id>.pt` (`FP16`)

Mỗi video sau khi đi qua Giai đoạn 1 trên Colab T4 được lưu thành đúng 1 tệp `<video_id>.pt` (dùng `torch.save` trên dictionary các tensor `torch.float16` ở CPU):

| Khóa (`Key`) | Kiểu & Kích thước (`Shape`) | Ý nghĩa |
|---|---|---|
| `V_dyn` | `torch.float16`, `(T, 768)` | Chuỗi đặc trưng chuyển động từ **VideoMAE** ($16$ frames / cửa sổ $4\text{s}$) |
| `V_stat` | `torch.float16`, `(T, 768)` | Chuỗi đặc trưng ngữ nghĩa khung hình từ **CLIP / SigLIP** (Mean Pooling $4$ frames) |
| `A` | `torch.float16`, `(T, 768)` | Chuỗi đặc trưng âm thanh từ **AST** ($16\text{ kHz}$); điền `0.0` nếu cửa sổ/video câm |
| `audio_valid` | `torch.bool`, `(T,)` | Cờ báo cửa sổ có luồng âm thanh hợp lệ hay bị câm/hỏng |
| `label` | `torch.float32`, `(3,)` | `[Violence, Disturbing, NSFW]` |
| `mask` | `torch.float32`, `(3,)` | Vector mặt nạ `[1, 0, 0]`, `[0, 1, 0]` hoặc `[0, 0, 1]` |
| `meta` | `dict` | `{video_id, dataset, split, duration_sec, window_sec: 4.0, num_windows: T}` |

### Phép tính dung lượng sau trích xuất

Mỗi cửa sổ $4\text{s}$ lưu 3 vector `768` chiều ở `FP16` (`2 bytes/phần tử`):

$$\text{Dung lượng 1 cửa sổ} = 3 \times 768 \times 2\ \text{bytes} = 4.608\ \text{bytes} \approx 4,5\ \text{KB}$$

Với toàn bộ $\approx 491.139$ cửa sổ trên `545,71 giờ` video:

$$491.139 \times 4.608\ \text{bytes} \approx 2,26\ \text{GB}$$

(Thực tế dao động trong khoảng **~1,5–3 GB** tùy phần dư cửa sổ cuối và metadata nén — nhỏ gọn hơn **~70 lần** so với `157,73 GB` video thô, đủ để nạp gọn vào RAM hoặc đĩa SSD cục bộ của Colab khi huấn luyện).
