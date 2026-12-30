# Mathematical Diagrams

Hướng dẫn trực quan hóa các chủ đề toán học cốt lõi bằng Matplotlib + NumPy.

## 1. Quy tắc bắt buộc cho hình học

- Luôn gọi `ax.set_aspect("equal")` khi góc, tính trực giao, diện tích tương đối, đường tròn hoặc biến đổi hình học mang ý nghĩa toán học.
- Đặt trục tọa độ qua gốc `(0, 0)` bằng `spines` ẩn/hiện khi không có bảng số dày đặc, hoặc giữ khung tối giản nếu cần đọc giá trị biên.
- Mọi đường cong, lưới biến dạng, tiếp tuyến và vector riêng phải **tính trực tiếp từ ma trận/hàm** trong NumPy.

## 2. Phép biến đổi tuyến tính (`y = Wx`)

Bố cục chuẩn: **Before–After** (2 panel `Axes` ngang hàng, `aspect="equal"`).

- **Panel trái (không gian đầu vào):**
  - Lưới nền mờ (`alpha=0.25`, màu `#FFFFFF`).
  - Vector cơ sở chuẩn $\hat{\imath} = [1, 0]^T$ (`#5CD0B3`) và $\hat{\jmath} = [0, 1]^T$ (`#FC6255` hoặc `#F4D03F`).
  - Vector đầu vào $\mathbf{x}$ (`#58C4DD`).
- **Panel phải (không gian đầu ra):**
  - Giữ lưới gốc rất mờ (`alpha=0.12`, nét đứt — *Ghosting*) để mắt nhìn thấy độ biến dạng.
  - Vẽ lưới đã nhân với ma trận $\mathbf{W}$ (`alpha=0.35`, nét liền).
  - Vẽ $W\hat{\imath}$, $W\hat{\jmath}$, $W\mathbf{x}$ giữ **đúng màu ngữ nghĩa** tương ứng.
  - Nếu có **eigenvector** $\mathbf{v}$, vẽ đường span mảnh (`alpha=0.45`, nét đứt) và nhấn mạnh vector chỉ thay đổi độ dài mà không đổi phương.

```python
import numpy as np
import matplotlib.pyplot as plt

def plot_transformed_grid(ax, W: np.ndarray, lim: int = 3, color: str = "#58C4DD", alpha: float = 0.35) -> None:
    t = np.linspace(-lim, lim, 200)
    for k in range(-lim, lim + 1):
        line_h = W @ np.vstack([t, np.full_like(t, k)])
        line_v = W @ np.vstack([np.full_like(t, k), t])
        ax.plot(line_h[0], line_h[1], color=color, alpha=alpha, lw=0.9)
        ax.plot(line_v[0], line_v[1], color=color, alpha=alpha, lw=0.9)
```

## 3. Hàm số, đạo hàm và tối ưu hóa

- **Đồ thị 1D & tiếp tuyến:** Vẽ hàm $f(x)$ chính (`#58C4DD`, `lw=2.2`), đường tiếp tuyến tại $x_0$ (`#F4D03F`, `lw=1.8`), tam giác vi phân ($\Delta x, \Delta y$) mờ (`alpha=0.5`) và nhãn độ dốc $f'(x_0)$ đặt cạnh tiếp tuyến.
- **Contour & Gradient Descent (2D):**
  - Vẽ đường đồng mức (contour) bằng bảng màu trầm có độ tương phản tốt trên nền `#000000` (hoặc contour đơn sắc với `alpha` giảm dần).
  - Bắt buộc `aspect="equal"` để vector gradient $\nabla f$ hiện ra **vuông góc trực giác** với đường đồng mức.
  - Dùng `ax.annotate` vẽ chuỗi bước $\mathbf{x}_0 \to \mathbf{x}_1 \to \dots \to \mathbf{x}_k$, làm đậm dần hoặc đánh dấu điểm khởi đầu (rỗng) và điểm hội tụ (đặc).
  - Khi so sánh learning rate nhỏ vs quá lớn (dao động/phân kỳ), dùng **Small Multiples** 2 panel cùng `xlim`/`ylim`.

## 4. PCA (Principal Component Analysis)

- Sinh hoặc nạp dữ liệu điểm centered ($\bar{\mathbf{x}} = \mathbf{0}$), tính covariance matrix và `np.linalg.eigh` để lấy trị riêng/vector riêng thật.
- Vẽ đám mây điểm ở cấp Secondary (`alpha=0.55–0.70`).
- Vẽ hai trục chính PC1 (`#F4D03F`, tỷ lệ phương sai lớn nhất) và PC2 (`#5CD0B3`, vuông góc với PC1). Bắt buộc `aspect="equal"` để thấy góc $90^\circ$ thật.
- Dùng các đoạn thẳng mờ (`alpha=0.35`, nét đứt) biểu diễn **phép chiếu trực giao** từ một vài điểm mẫu lên PC1 để người xem thấy PCA cực tiểu hóa tổng bình phương khoảng cách vuông góc.
- Đánh dấu góc vuông nhỏ ở gốc `(0, 0)` hoặc tại chân đường chiếu.
