---
name: 3b1b-diagram-style
description: >
  Hướng dẫn vẽ hình minh họa khoa học máy tính và toán học bằng Python (Matplotlib)
  theo chuẩn thẩm mỹ 3Blue1Brown (Manim): bảng màu nền đen tuyền, font toán học
  Computer Modern, luồng thị giác liên kết trực tiếp, biểu diễn vector/tensor trực
  quan và tinh giản chi tiết thừa. Dùng khi tạo hoặc nâng cấp sơ đồ kiến trúc,
  minh họa tensor, tokenization hoặc trực quan hóa thuật toán.
---

# 3Blue1Brown Diagram Style (Matplotlib)

Skill này chuẩn hóa phong cách vẽ hình minh họa kỹ thuật đạt độ tinh tế và tính học thuật tương đương **Manim (3Blue1Brown)** bằng Matplotlib + NumPy.

## 1. Hệ màu chuẩn Manim & Độ tương phản

- **Nền canvas:** Dùng đen tuyệt đối `#000000` (hoặc `#0E1117` cho bề mặt thẻ/hộp nổi). Tránh dùng nền xanh đậm dễ xung đột với ảnh màu.
- **Bảng màu Manim:**
  - `BLUE_C = "#58C4DD"` (màu chủ đạo cho cấu trúc chính, đường nối)
  - `YELLOW_C = "#FFFF00"` hoặc `"#F4D03F"` (nhấn mạnh trọng tâm, vùng được chọn)
  - `TEAL_C = "#5CD0B3"` (nhánh kết quả, thành phần phụ trợ)
  - `RED_C = "#FC6255"` (cảnh báo, điểm nghẽn, chi phí lớn)
  - `TEXT = "#EAECEF"`, `MUTED = "#888888"`
- **Lưới phủ trên ảnh thật:** Dùng trắng mờ (`color="#FFFFFF"`, `alpha=0.35`, `linewidth=0.8`) hoặc xanh dương nhạt (`#58C4DD`, `alpha=0.45`). Tuyệt đối tránh màu neon gắt (như xanh lá neon) đè lên ảnh tự nhiên.

## 2. Kiểu chữ (Typography)

- **Ký hiệu & Công thức toán học:** Bắt buộc bật Computer Modern của LaTeX trong Matplotlib:
  ```python
  plt.rcParams["mathtext.fontset"] = "cm"
  ```
  Mọi kích thước, phép nhân, biến số, chỉ số dưới và ký hiệu độ phức tạp phải bọc trong `$ ... $` (ví dụ: `$224 \times 224$`, `$16 \times 16 \times 3$`, `$P_1, P_2, \dots, P_{196}$`, `$\mathcal{O}(L^2)$`).
- **Văn bản tiếng Việt:** Dùng font thanh mảnh, rõ dấu (`Segoe UI`, `Inter`, `DejaVu Sans`). Tạo tương phản độ dày: tiêu đề chính `bold`, tiêu đề phụ `regular`/`normal` (mảnh hơn và nhỏ hơn).

## 3. Luồng thị giác (Visual Flow) liền mạch

- **Cầu nối trực quan:** Khi trích xuất một phần từ ảnh/biểu đồ gốc (như 1 patch hoặc 1 lát cắt), phải dùng `matplotlib.patches.ConnectionPatch` hoặc đường nét đứt phóng to nối trực tiếp từ các góc của vùng chọn sang khối xử lý kế tiếp.
- **Vẽ cấu trúc dữ liệu thật:** Thay vì chỉ viết chữ *"Flatten → Vector 768 chiều"*, hãy vẽ trực quan một thanh/cột gồm nhiều ô vuông nhỏ xếp chồng lên nhau với sắc độ khác nhau để biểu diễn vector cột hoặc lát cắt tensor.
- **Khép kín quy trình:** Dùng mũi tên mảnh nối liên tục từ bước trên xuống chuỗi kết quả bên dưới để người xem theo dõi mạch tư duy tự nhiên mà không phải đoán.

## 4. Tinh giản chi tiết & Đóng khung

- **Bounding Box:** Viền hộp mỏng `1.2pt–1.5pt`, `rounding_size` nhỏ vừa phải, kích thước hộp ôm gọn nội dung (không để khoảng trống thừa quá rộng).
- **Trục tọa độ ảnh:** Bỏ hẳn vạch chia (`ticks`) truyền thống nhô ra ngoài. Chỉ giữ hai mốc đầu/cuối (ví dụ `$0$` và `$224$`) bằng font Computer Modern nhỏ màu `#888888`.
- **Callout kết luận:** Đóng khung nhận xét quan trọng ở đáy hình vào một thanh callout nền trầm (ví dụ nền `#2B1111`, viền mảnh `#FC6255`) thay vì để dòng chữ trôi nổi.

## 5. Soát lỗi hiển thị & Thuật ngữ

- Luôn mở ảnh đầu ra để kiểm tra lỗi font dính nét (ví dụ `Linear`, `Projection`), chồng chữ hoặc tràn lề.
- Dùng thuật ngữ tiếng Việt chuẩn chuyên ngành (ví dụ *"vượt bảng vị trí"* thay cho *"lệch bảng"*).
