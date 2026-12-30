# Visual Principles & Static Storytelling

Tài liệu tham khảo cho việc thiết kế bố cục, kể chuyện bằng hình tĩnh và loại bỏ nhiễu thị giác.

## 1. Các mẫu Static Storytelling

Hình minh họa khoa học tĩnh cần truyền tải *sự thay đổi* mà không cần hoạt ảnh. Chọn một mẫu chính cho mỗi hình và giữ số trạng thái ở mức **2–4**:

| Mẫu | Khi dùng | Cách thể hiện |
| --- | --- | --- |
| **Before–After** | Cho thấy tác động của một phép biến đổi (lọc, chuẩn hóa, ma trận `W`) | Hai `Axes` ngang hàng, cùng `xlim`/`ylim` |
| **Small Multiples** | Diễn tiến qua nhiều bước (`t=0, 1, 2, 3`) hoặc so sánh hyperparameter | Lưới `1×3`, `1×4` hoặc `2×2`, bỏ trục lặp lại |
| **Ghosting** | Biểu diễn dịch chuyển vector, quay góc, cập nhật trọng số | Vẽ trạng thái cũ với `alpha=0.25–0.35`, `linestyle="--"`, trạng thái mới `alpha=1.0` |
| **Overlay** | Tiếp tuyến lên đường cong, vùng chọn lên ảnh gốc, sai số giữa mô hình và dữ liệu | Lớp nền giảm alpha, lớp phân tích giữ độ tương phản cao |
| **Zoom-in** | Phóng to một patch, một điểm kỳ dị, hoặc một vùng lân cận nhỏ | Dùng `ConnectionPatch` nối trực tiếp từ 2 góc vùng chọn sang khung phóng đại |
| **Progressive Decomposition** | Phân rã tín hiệu/vector/hàm thành các thành phần cộng dồn | Xếp theo cột hoặc hàng: `Tổng = Thành phần A + Thành phần B + ...` |

## 2. Đặt công thức gần đối tượng (Spatial Contiguity)

Người xem mất nhiều tải nhận thức khi phải đảo mắt qua lại giữa công thức ở góc này và hình ở góc kia.

- Đặt biểu thức ngay cạnh mũi tên, đường cong hoặc vector mà nó mô tả.
- Khớp **cùng một màu ngữ nghĩa** cho biến trong công thức và nét vẽ tương ứng.
- Nếu cần hiển thị cả phương trình dài, tách thành phương trình trọng tâm ở trên/dưới và nhãn ngắn cạnh từng đối tượng hình học.

## 3. Direct Labeling thay cho Legend rời

- Khi số đường/nhóm nhỏ (≤ 5), đặt nhãn trực tiếp ở đầu hoặc cuối đường bằng `ax.text(...)` với cùng màu ngữ nghĩa.
- Tránh đẩy người xem phải tra cứu hộp `legend` ở góc.
- Chỉ dùng `legend` khi các đường đan xen dày đặc đến mức nhãn trực tiếp gây chồng chéo.

## 4. Phân nhóm không cần lạm dụng Bounding Box

Áp dụng đúng thứ tự ưu tiên sau để tạo cấu trúc:

1. **Khoảng cách trống (Proximity):** Đặt các phần tử liên quan gần nhau hơn khoảng cách giữa các nhóm.
2. **Căn chỉnh (Alignment):** Neo tiêu đề, cạnh trái/phải, hoặc tâm theo cùng một đường gióng.
3. **Màu sắc ngữ nghĩa:** Dùng màu nhấn để liên kết các phần tử cùng vai trò.
4. **Bounding Box:** Chỉ vẽ hộp viền mỏng (`1.0–1.5 pt`, `alpha=0.5–0.8`) khi 3 cách trên vẫn gây nhầm lẫn giữa các khối.

## 5. Chống lạm dụng mũi tên, hộp và callout

- **Mũi tên:** Chỉ dùng khi có quan hệ *luồng dữ liệu*, *chuyển trạng thái*, *hướng lực/gradient* hoặc *chỉ dẫn zoom*. Không vẽ mũi tên nối mọi đối tượng cạnh nhau.
- **Hộp (box):** Không đóng khung từng nhãn ngắn hay từng phương trình đơn lẻ. Hộp chồng hộp tạo hiệu ứng "sơ đồ PowerPoint" nặng nề.
- **Callout kết luận:** Không bắt buộc phải có. Chỉ thêm thanh callout khi thật sự cần chốt một ràng buộc/cảnh báo/kết luận mà phần hình chưa tự nói hết. Dành nền đỏ trầm (`#2B1111`) và viền `#FC6255` riêng cho **cảnh báo, lỗi hoặc giới hạn**.
