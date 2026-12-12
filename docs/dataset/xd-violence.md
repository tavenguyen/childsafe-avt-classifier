---
doc_id: DATASET-002
title: "XD-Violence: Cấu trúc, README.txt và Quy ước đặt tên"
subtitle: "Giải thích mã nhãn bạo lực, định dạng annotations.txt và ánh xạ vào nhãn Violence"
version: "0.1.0"
status: draft
date: "2026-12-12"
language: vi
scope: "Mô tả cấu trúc thư mục data/raw/xd-violence/, giải thích README.txt, phân tích ví dụ tên file thật và cách quy đổi nhãn cho nhánh Audio-Visual"
related: "docs/00-idea.md (mục 3.2, 3.4, 3.7), docs/datasets-and-citations.md"
---

# XD-Violence: Cấu trúc, README.txt và Quy ước đặt tên

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + Reference ngắn |
| Đối tượng đọc | Nhóm nghiên cứu, kỹ sư ML |
| Mục tiêu | Hiểu cấu trúc thư mục `xd-violence/`, ý nghĩa các mã nhãn trong `README.txt` và cách đọc nhãn từ tên file |
| Nguồn dữ liệu | Wu et al., *Not Only Look, But Also Listen*, ECCV 2020 ([P1]) |

---

## 1. Cấu trúc thư mục `data/raw/xd-violence/`

- `training/`: chứa các video huấn luyện được chia thành từng lô (`1-1004/`, `1005-2004/`, `2005-2804/`, ...) dưới dạng file `.mp4` (kèm cả hình và tiếng).
- `videos/`: thư mục chứa phần video bổ sung / test (nếu tải kèm).
- `README.txt`: file giải thích bảng mã nhãn và định dạng `annotations.txt` của tập test.

---

## 2. Giải thích `README.txt`

### Bảng mã nhãn trong tên file

Tập XD-Violence dùng 6 mã cho các loại bạo lực và mã `A` cho video bình thường (không bạo lực):

| Mã nhãn | Ý nghĩa |
|---|---|
| `A` | Bình thường (Normal / không bạo lực) |
| `B1` | Đánh nhau (`Fighting`) |
| `B2` | Bắn súng (`Shooting`) |
| `B4` | Bạo loạn (`Riot`) |
| `B5` | Ngược đãi / bạo hành (`Abuse`) |
| `B6` | Tai nạn xe (`Car accident`) |
| `G` | Cháy nổ (`Explosion`) |

### Định dạng `annotations.txt` (tập Test)

Trong tập huấn luyện, XD-Violence chỉ có **nhãn yếu cấp video** nằm ngay trong tên file. Riêng tập test có thêm `annotations.txt` ghi mốc frame bắt đầu và kết thúc của từng cảnh bạo lực để đánh giá:

- `v=-fOWSLV6Esw__#1_label_B4-0-0 20 772`: cảnh `B4` (Riot) diễn ra từ frame `20` đến frame `772`.
- `Brick.Mansions.2014__#00-41-25_00-42-36_label_B1-0-0 523 610 900 1700`: có 2 đoạn đánh nhau (`B1`), đoạn 1 từ frame `523–610`, đoạn 2 từ frame `900–1700`.

---

## 3. Ví dụ phân tích tên file thực tế

Quy ước đặt tên chuẩn của một file `.mp4` gồm 3 phần: `<Tên_nguồn>__#<Mốc_bắt_đầu>_<Mốc_kết_thúc>_label_<Mã_nhãn>.mp4`.

1. **Mẫu sạch từ `training/1-1004/`:**
   `A.Beautiful.Mind.2001__#00-03-00_00-04-05_label_A.mp4`
   - `A.Beautiful.Mind.2001`: tên phim/nguồn gốc.
   - `#00-03-00_00-04-05`: đoạn trích từ phút `03:00` đến `04:05`.
   - `_label_A`: video bình thường, không chứa bạo lực.

2. **Mẫu bạo lực (ví dụ trong `README.txt`):**
   `Bad.Boys.1995__#01-11-55_01-12-40_label_G-B2-B6.mp4`
   - `_label_G-B2-B6`: video chứa đồng thời 3 hành vi bạo lực là cháy nổ (`G`), bắn súng (`B2`) và tai nạn xe (`B6`).

---

## 4. Ánh xạ nhãn vào dự án

Khi đưa vào pipeline huấn luyện của dự án (nhãn nhị phân `Violence` với Top-K MIL và Masked BCE trong [00-idea.md](../00-idea.md#L225)):

- **Nhãn `Violence`:** `_label_A` (hoặc `A-0-0`) $\rightarrow$ `0` (âm); có bất kỳ mã nào thuộc `{B1, B2, B4, B5, B6, G}` $\rightarrow$ `1` (dương).
- **Nhãn `Disturbing/Horror` và `NSFW/Sexual`:** để `null` (`m = 0`), không cập nhật gradient từ tập này.

---

## 5. Kết quả kiểm tra cân bằng dữ liệu thực tế

Khi chạy [audit_xd_violence_labels.py](../../scripts/audit_xd_violence_labels.py) trên `3.754` file `.mp4` hiện có trong `data/raw/xd-violence/`:

- **Cân bằng nhị phân (`Violence` vs `Normal`):** `1.924` video bạo lực (`51,3%`) và `1.830` video bình thường (`48,7%`) — tỷ lệ cân bằng tốt cho bài toán nhị phân `Violence`.
- **Phân bố từng mã nhãn con:**
  - `B1` (Fighting): `493` (`13,1%`) · `B6` (Car accident): `451` (`12,0%`) · `B4` (Riot): `436` (`11,6%`) · `G` (Explosion): `383` (`10,2%`) · `B2` (Shooting): `352` (`9,4%`).
  - `B5` (Abuse) rất hiếm: chỉ `33` video (`0,9%`).
- **Tương quan đồng xuất hiện:** Cặp hay đi cùng nhau nhất là `B2 + G` (Shooting + Explosion: `78` video), `B1 + B2` (`62` video) và `B2 + B6` (`42` video).
