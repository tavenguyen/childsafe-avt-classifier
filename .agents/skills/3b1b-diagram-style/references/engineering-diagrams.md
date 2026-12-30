# Engineering & Systems Diagrams

Hướng dẫn trực quan hóa các bài toán robotics, điều khiển, hệ thống thời gian thực và mạch điện tử.

## 1. Ackermann Steering & Bicycle Model

- Phân biệt rõ hai mô hình khi vẽ và ghi chú:
  - **Mô hình Ackermann 4 bánh:** giữ đầy đủ vệt bánh $W$ với góc lái bánh trong và bánh ngoài khác nhau ($\delta_i \neq \delta_o$), tính theo $\cot(\delta_i) = \cot(\delta) - W/(2L)$ và $\cot(\delta_o) = \cot(\delta) + W/(2L)$.
  - **Bicycle model (xe đạp):** gộp hai bánh trước/sau thành một bánh giữa với góc lái tương đương $\delta$ và bán kính quay tới tâm trục sau $R = L / \tan(\delta)$.
- Bắt buộc dùng `ax.set_aspect("equal")` để các đường vuông góc và bán kính quay phản ánh đúng hình học.
- Vẽ đường kéo dài **vuông góc** với trục bánh sau và trục hai bánh trước (Ackermann) hoặc bánh giữa tương đương (bicycle model); mọi đường phải cắt nhau tại cùng một tâm quay tức thời **ICR (Instantaneous Center of Rotation)**.
- Ghi rõ ký hiệu góc vuông ở trục sau, nhãn $\delta_i, \delta_o, \delta, L, W, R$ trực tiếp trên hình.

## 2. Hybrid A* (Không gian trạng thái `(x, y, θ)`)

- Không gian trạng thái là $(x, y, \theta)$, vì vậy **không** vẽ như A* lưới 2D điểm thuần túy.
- Vẽ lưới ô $(x, y)$ mờ (`alpha=0.22`) kèm quỹ đạo cong có bán kính quay tối thiểu (Reeds–Shepp / cung tròn + đoạn thẳng) tính từ mô hình động học.
- Thể hiện hướng $\theta$ bằng mũi tên ngắn tại các node mẫu; phân biệt rõ node đã mở rộng (Secondary, `alpha=0.55`), chướng ngại vật (đặc tối/viền `#FC6255`), và đường đi tối ưu (Primary, `#5CD0B3` hoặc `#F4D03F`).
- Nếu cần minh họa phân tầng góc $\theta$, đặt thêm một panel nhỏ (Small Multiple) hoặc icon la bàn rời thể hiện các bin góc rời rạc.

## 3. RMS / EDF Real-Time Timeline

- Dùng trục ngang chung là **thời gian** (`t`, đơn vị `ms` hoặc `s`) với ticks rõ ràng; xếp các tác vụ (`τ₁`, `τ₂`, ...) thành các hàng ngang song song.
- Ký hiệu trực quan nhất quán, **không chỉ dựa vào màu**:
  - **Release time:** mũi tên hướng lên ($\uparrow$) trên đường cơ sở của task.
  - **Deadline:** mũi tên hướng xuống ($\downarrow$) kèm đường đứt mảnh nếu cần.
  - **Khoảng thực thi:** thanh chữ nhật bo góc nhẹ, ghi tên task hoặc khoảng `Cᵢ`.
  - **Preemption:** vẽ khe hở hoặc đường gióng dọc mảnh nối từ thời điểm task ưu tiên cao ngắt task ưu tiên thấp.
  - **Deadline miss:** chỉ tô viền `#FC6255` và nhãn cảnh báo tại vị trí vi phạm.

## 4. Finite State Machine (FSM)

- Giữ bố cục phẳng, hạn chế tối đa đường chuyển trạng thái cắt nhau.
- Biểu diễn trạng thái bằng vòng tròn/ellipse (`aspect="equal"` cho vòng tròn), trạng thái khởi đầu có mũi tên vào không nguồn, trạng thái kết thúc/chấp nhận có hai vòng tròn đồng tâm.
- Nhãn trên mũi tên theo chuẩn `điều kiện / hành động` (hoặc ký hiệu đầu vào ngắn), uốn cong `connectionstyle="arc3,rad=0.2"` cho cặp chuyển đổi ngược chiều `A ↔ B`.
- Đánh dấu trạng thái lỗi/an toàn nếu có bằng nét khác biệt kèm màu ngữ nghĩa.

## 5. Mạch LC (Dao động điện từ)

- Dùng **Small Multiples** 3–4 trạng thái trong một chu kỳ (`t=0`, `T/4`, `T/2`, `3T/4`) hoặc ghép với đồ thị năng lượng $E_C(t), E_L(t)$ bên dưới có cùng trục thời gian.
- Giữ màu ngữ nghĩa nhất quán giữa sơ đồ mạch và đồ thị năng lượng:
  - Tụ điện / điện tích $q$ / điện trường $E_C$: `#58C4DD`.
  - Cuộn cảm / dòng điện $i$ / từ trường $E_L$: `#F4D03F`.
- Tính $q(t) = Q_0 \cos(\omega t)$, $i(t) = -\omega Q_0 \sin(\omega t)$ và năng lượng $E_C = \frac{1}{2C}q^2$, $E_L = \frac{1}{2}Li^2$ từ công thức thật; đảm bảo đường tổng $E_C + E_L$ nằm ngang (bảo toàn năng lượng).
