# Machine Learning Diagrams

Hướng dẫn trực quan hóa kiến trúc Deep Learning, tensor và cơ chế attention bằng Matplotlib + NumPy.

## 1. ViT Patch Embedding

Khi minh họa quá trình chuyển ảnh thành chuỗi token trong Vision Transformer:

- **Ảnh đầu vào:** Giả sử ảnh `224 × 224` (dùng raw string `r"$224 \times 224$"`). Bỏ ticks truyền thống, chỉ giữ mốc đầu/cuối `0` và `224` màu `#888888`.
- **Lưới patch phủ trên ảnh thật:** Dùng lưới trắng mờ (`color="#FFFFFF"`, `alpha=0.35`, `linewidth=0.8`) hoặc xanh nhạt (`#58C4DD`, `alpha=0.45`). Tránh màu xanh lá neon gắt đè lên ảnh tự nhiên.
- **Vùng patch được chọn (`16 × 16 × 3`):** Tô viền `#F4D03F` (GOLD) để nổi bật nhưng không chói gắt trên ảnh.
- **Cầu nối phóng to (`ConnectionPatch`):** Dùng `matplotlib.patches.ConnectionPatch` nối trực tiếp từ các góc của ô patch trên ảnh sang khối patch phóng to hoặc vector phẳng hóa ở `Axes` kế tiếp.
- **Biểu diễn vector cột thật:** Thay vì chỉ viết chữ *"Flatten → Vector 768 chiều"*, vẽ một cột gồm nhiều ô vuông xếp chồng với sắc độ khác nhau, rút gọn phần giữa bằng dấu `...` và **bắt buộc ghi rõ kích thước thực** (ví dụ `D = 768`, hoặc `16 × 16 × 3 = 768`).
- **Chuỗi token đầu ra:** Minh họa `P_1, P_2, ..., P_{196}` (kèm `[CLS]` nếu có) nối liên mạch với bước positional embedding bằng mũi tên mảnh.
- **Cảnh báo chiều dài chuỗi & bảng vị trí:** Khi minh họa giới hạn của *learned positional embedding*, diễn đạt rõ ràng và chính xác kỹ thuật: *"Độ dài chuỗi vượt quá số vị trí mà bảng learned positional embedding hỗ trợ"*. Chỉ dùng màu đỏ `#FC6255` cho các token vượt giới hạn và callout cảnh báo (nếu có).

## 2. CNN & Receptive Field

- Dùng 2–3 tầng ô vuông lồng nhau (hoặc đặt ngang theo bước `Input → Conv → Pool`) với màu ngữ nghĩa phân biệt vùng quét kernel (`#F4D03F`) và ô kích hoạt tương ứng ở feature map (`#5CD0B3`).
- Dùng `ConnectionPatch` nét đứt mờ nối 4 góc của cửa sổ kernel `k × k` đến ô đầu ra duy nhất ở feature map.
- Khi minh họa **receptive field** tăng theo độ sâu, dùng **Ghosting** hoặc đường biên mở rộng dần về phía ảnh gốc và ghi chú kích thước thật (`3×3` → `5×5` → `7×7`).

## 3. Tensor Slicing & Broadcasting

- Biểu diễn tensor 3D bằng **2–3 lát cắt phẳng (2D)** xếp lệch nhẹ có kiểm soát thay vì cố vẽ khối 3D phức tạp khó đọc chữ.
- Khi lấy lát cắt hoặc `axis` reduction (mean/max/sum), giữ nguyên màu nhạt cho phần còn lại (`alpha=0.25`) và làm sáng hàng/cột/lát cắt được giữ lại (`alpha=1.0`).
- Luôn ghi shape tensor trước và sau phép toán bằng MathText raw string, ví dụ: `r"$(B, T, D) \rightarrow (B, D)$"`.

## 4. Attention Heatmap & Complexity

- Dùng `imshow` với colormap phù hợp nền tối, đặt nhãn token rõ ràng ở trục trên/trái, và ẩn ticks nhô ra ngoài.
- Khi so sánh masked vs unmasked attention (causal mask hoặc padding mask), tô rõ vùng bị mask bằng tông xám tối/nền trầm kèm nhãn ngắn `mask` thay vì để đen tuyền gây nhầm với giá trị xác suất `0`.
- Khi nhấn mạnh chi phí bậc hai của self-attention, ghi rõ `r"$\mathcal{O}(L^2)$"` ngay trên cạnh ma trận `L × L` hoặc trong chú thích.
