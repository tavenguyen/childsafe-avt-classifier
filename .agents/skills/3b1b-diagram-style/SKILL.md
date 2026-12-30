---
name: 3b1b-diagram-style
description: >
  Create and refine static scientific illustrations using Python,
  Matplotlib and NumPy, inspired by the visual explanation principles
  of 3Blue1Brown (3B1B). Emphasize geometric intuition, mathematical
  accuracy, semantic coloring, visual hierarchy, direct labeling,
  and step-by-step visual transformations. Use when generating
  Python drawing scripts or educational diagrams for mathematics,
  machine learning, computer science, algorithms, robotics, physics,
  electronics and engineering. Supports Vietnamese labels and
  Computer Modern mathematical notation. Includes rendering,
  visual inspection and iterative correction when execution
  tools are available. Skip for ordinary business charts,
  dashboards or unrelated Python programming tasks.
---

# 3Blue1Brown Diagram Style (Matplotlib)

> **Nguyên tắc trung tâm:** *Mỗi quyết định về màu sắc, vị trí, kích thước, hình dạng và đường nối phải phục vụ việc giúp người xem hiểu một quan hệ toán học hoặc kỹ thuật. Nếu một chi tiết không đóng góp vào khả năng hiểu, hãy cân nhắc loại bỏ nó.*

Skill này chuẩn hóa cách tạo và tinh chỉnh hình minh họa khoa học tĩnh bằng **Python, Matplotlib và NumPy**, lấy cảm hứng từ triết lý giải thích trực quan của 3Blue1Brown (3B1B).

---

## 0. Core Principles (Visual Explanation)

- Ưu tiên **trực giác hình học** và **quan hệ nhân quả** hơn là trang trí.
- Làm cho biến đổi giữa các bước nhìn thấy được thay vì bắt người xem tự tưởng tượng từ chữ.
- Giữ tính trung thực toán học: hình vẽ phải phản ánh đúng công thức, không vẽ "cho giống".
- Tối giản có chủ đích: loại bỏ khung, lưới phụ, nhãn trùng lặp và hiệu ứng không phục vụ lập luận.

---

## 1. Visual Planning

Trước khi viết code, trả lời 4 câu hỏi ngắn:

1. **Một câu hỏi cốt lõi:** Người xem cần hiểu *duy nhất* điều gì sau 5 giây nhìn hình?
2. **Đối tượng & quan hệ:** Các đại lượng nào là biến đầu vào, phép biến đổi, trạng thái trung gian, kết quả?
3. **Biểu diễn phù hợp:** Hình học, luồng xử lý, timeline, hay so sánh nhiều trạng thái?
4. **Dữ liệu nguồn:** Tính từ công thức thật, kết quả mô phỏng, dữ liệu thực nghiệm hay chỉ minh họa khái niệm?

### Bảng chọn dạng hình (`Diagram Selection`)

| Loại nội dung | Dạng biểu diễn ưu tiên | Trọng tâm thị giác |
| --- | --- | --- |
| Phép biến đổi tuyến tính, hình học vector | Lưới tọa độ + basis vectors (`aspect="equal"`) | Ghosting trạng thái cũ → trạng thái mới |
| Hàm số, đạo hàm, tối ưu hóa | Đồ thị / contour + tiếp tuyến / quỹ đạo | Mũi tên hướng gradient và bước cập nhật |
| Kiến trúc ML, tensor, tokenization | Pipeline tuyến tính + `ConnectionPatch` | Trích xuất vùng chọn, kích thước thực |
| Thuật toán, FSM, lịch trình real-time | Small Multiples / timeline / đồ thị trạng thái | Thứ tự thời gian, ràng buộc, chuyển trạng thái |
| So sánh phương pháp / ablation | Small Multiples cùng thang đo | Đặt song song, giữ nguyên trục để đối chiếu |

---

## 2. Mathematical & Scientific Integrity

- **Tính từ công thức:** Đường cong, tiếp tuyến, giao điểm, trục chính, góc lái, năng lượng phải được tính bằng NumPy từ phương trình thật; không ước lượng tọa độ bằng mắt.
- **Tỷ lệ khung hình (`aspect="equal"`):** Bắt buộc dùng `ax.set_aspect("equal")` khi góc, tính vuông góc, hình tròn, khoảng cách Euclid hoặc biến đổi hình học mang ý nghĩa khoa học.
- **Đơn vị & ký hiệu:** Ghi rõ đơn vị vật lý (`m`, `rad`, `s`, `ms`, `Hz`, `V`, `A`, `J`) khi có đại lượng đo lường; nhất quán ký hiệu giữa hình và văn bản.
- **Phân biệt bản chất dữ liệu:** Ghi chú rõ trên phụ đề hoặc chú thích nếu hình là *dữ liệu thực*, *kết quả mô phỏng* hay *minh họa khái niệm*.
- **Rút gọn tensor trung thực:** Khi không vẽ hết hàng trăm chiều của vector/tensor, dùng dấu `...` để biểu thị phần rút gọn và **bắt buộc ghi rõ kích thước thực** (ví dụ `D=768`, `(196, 768)`).

---

## 3. Semantic Coloring

Gán màu theo **vai trò ngữ nghĩa**, giữ **nhất quán giữa ký hiệu toán học và đối tượng hình học** (ví dụ biến `v` trong phương trình màu `#58C4DD` thì mũi tên `v` cũng màu `#58C4DD`).

- **Nền canvas:** `#000000` (đen tuyệt đối); bề mặt thẻ/hộp nổi khi cần: `#0E1117`.
- **Bảng màu cơ bản:**
  - `BLUE_C = "#58C4DD"` — cấu trúc chính, vector/đối tượng đầu vào, đường nối chính
  - `YELLOW_C = "#FFFF00"` — điểm nhấn chính, tiêu điểm hiện tại
  - `GOLD = "#F4D03F"` — vùng chọn, giá trị trọng tâm dịu mắt hơn trên nền tối/ảnh thật
  - `TEAL_C = "#5CD0B3"` — kết quả đầu ra, thành phần phụ trợ, trục/nhánh thứ hai
  - `RED_C = "#FC6255"` — dùng cho cảnh báo, lỗi, giới hạn vật lý hoặc chi phí lớn trong callout và trạng thái hệ thống; trong hình học/đại số tuyến tính (theo truyền thống Manim), được phép dùng `RED_C` để phân biệt cặp trục/basis/vector đối xứng (như $e_1$, bánh trong $\delta_i$)
  - `GREEN_C = "#83C167"` — điều kiện đạt, trạng thái hợp lệ, thành phần thứ ba
  - `PURPLE_C = "#9A72AC"` — thành phần bổ trợ thứ tư, không gian ẩn hoặc nhóm phân loại phụ
  - `TEXT = "#EAECEF"`, `MUTED = "#888888"`, `GRID_LIGHT = "#FFFFFF"` (dùng kèm alpha thấp)
- **Giới hạn mật độ màu:** Tối đa **3–5 màu ngữ nghĩa nổi bật** trong một hình. Phần còn lại dùng thang xám.
- **Không chỉ dùng màu làm dấu hiệu duy nhất:** Kết hợp thêm nét đứt/liền (`linestyle`), độ dày nét (`linewidth`), marker hoặc nhãn trực tiếp để đảm bảo phân biệt được khi in đen trắng hoặc với người mù màu.

---

## 4. Visual Hierarchy

Điều khiển sự chú ý bằng **alpha**, độ dày nét và độ tương phản — không dùng nhiều hộp viền.

| Cấp độ | Vai trò | Alpha gợi ý | Độ dày nét gợi ý |
| --- | --- | --- | --- |
| **Primary** | Đối tượng trọng tâm, kết quả, biến đổi chính | `1.0` | `2.0–2.8 pt` |
| **Secondary** | Nhãn giải thích, trục chính, nhánh phụ trợ | `0.65–0.85` | `1.2–1.8 pt` |
| **Reference** | Lưới phụ, đường gióng, trạng thái cũ (ghosting) | `0.30–0.50` | `0.8–1.2 pt` |
| **Background** | Vùng nền, lưới ảnh thật, đường dẫn mờ | `0.10–0.25` | `0.5–0.8 pt` |

---

## 5. Typography

- **MathText (không cần LaTeX rời):** Bật bộ render Computer Modern tích hợp sẵn của Matplotlib và tắt LaTeX hệ thống:
  ```python
  plt.rcParams.update({
      "mathtext.fontset": "cm",
      "text.usetex": False,
  })
  ```
- **Quy tắc bắt buộc raw string:** Mọi chuỗi chứa cú pháp MathText phải dùng prefix `r"..."` để tránh lỗi escape Python (`\t`, `\r`, `\n`, `\b`), ví dụ: `r"$224 \times 224$"`, `r"$\mathcal{O}(L^2)$"`, `r"$\theta_t$"`, `r"$\mathbf{W}\mathbf{x}$"`.
- **Văn bản tiếng Việt:** Dùng font hỗ trợ đủ dấu thanh và nét mảnh rõ (`Segoe UI`, `Inter`, `Noto Sans`, `DejaVu Sans`). Phân biệt tiêu đề chính (`bold`) và tiêu đề phụ (`regular`, nhỏ và nhạt hơn).

### Thang cỡ chữ chuẩn cho canvas `16 × 9 inch`

| Thành phần | Cỡ chữ (pt) | Độ đậm |
| --- | --- | --- |
| Tiêu đề chính (slide / figure title) | `26–32` | `bold` |
| Phương trình trọng tâm (hero equation) | `24–32` | `regular` |
| Tiêu đề panel / subtitle | `18–22` | `semibold` / `regular` |
| Nhãn trực tiếp, nội dung chính | `14–18` | `regular` |
| Nhãn trục, chú giải phụ, tensor dim | `12–14` | `regular` |
| Footnote, nguồn dữ liệu, mốc phụ | `10–12` | `regular` |

---

## 6. Spatial Composition & Simplification

- **Thứ tự ưu tiên khi phân nhóm:** (1) Khoảng cách trống (*proximity*) → (2) Căn chỉnh (*alignment*) → (3) Màu sắc ngữ nghĩa → (4) Bounding box (*chỉ khi 3 cách trên chưa đủ rõ*).
- **Trục & ticks theo loại hình:**
  - *Ảnh minh họa:* bỏ ticks nhô ra ngoài; chỉ giữ mốc đầu/cuối hoặc ẩn hoàn toàn.
  - *Hình định tính:* giữ trục có mũi tên và nhãn đại lượng; bỏ ticks số không mang thông tin.
  - *Hình định lượng:* giữ ticks rõ, đơn vị đầy đủ, lưới mờ cấp Reference/Background.
  - *Hình học:* dùng `aspect="equal"`, trục đi qua gốc `(0, 0)` khi phù hợp, đánh dấu góc vuông / bán kính.
- **Callout kết luận:** Là **tùy chọn**, chỉ thêm khi có một kết luận hoặc cảnh báo cốt lõi cần chốt lại. Trong callout và trạng thái hệ thống, màu đỏ (`#FC6255`) dành cho cảnh báo, lỗi, ràng buộc hoặc giới hạn; trong hình học/đại số tuyến tính, vẫn được dùng `RED_C` để phân biệt trục/basis/vector đối xứng.

---

## 7. Static Storytelling

Hình tĩnh không có hoạt ảnh, nên hãy kể câu chuyện biến đổi bằng một trong các kỹ thuật sau (ưu tiên **2–4 trạng thái** mỗi hình):

- **Before–After:** Đặt trạng thái trước và sau biến đổi cạnh nhau trên cùng hệ quy chiếu.
- **Small Multiples:** Chia lưới 2–4 panel nhỏ theo bước thuật toán hoặc tham số.
- **Ghosting:** Giữ lại trạng thái cũ với `alpha=0.25–0.35` và nét đứt bên dưới trạng thái mới.
- **Overlay:** Chồng quỹ đạo, tiếp tuyến hoặc vùng chọn lên đối tượng gốc để nhấn mạnh sai khác.
- **Zoom-in:** Phóng to vùng chi tiết bằng `ConnectionPatch` nối trực tiếp từ vùng chọn.
- **Progressive Decomposition:** Tách đối tượng phức tạp thành các thành phần cộng dồn.
- **Direct Labeling:** Đặt nhãn ngay cạnh đối tượng thay vì đẩy hết vào hộp `legend`.

---

## 8. Python Implementation

- Dùng **OO API** của Matplotlib (`fig, ax = plt.subplots(...)`), không trộn lẫn `plt.*` trạng thái toàn cục khi vẽ nhiều panel.
- Sử dụng đúng hệ tọa độ: `ax.transData` (dữ liệu), `ax.transAxes` (tương đối trong panel), `fig.transFigure` (toàn canvas), `GridSpec` (bố cục không đều), `ConnectionPatch` (nối giữa hai `Axes`), và `ax.set_aspect("equal")` (hình học).
- Đóng gói style bằng `with plt.rc_context(...):` để không làm nhiễm cấu hình Matplotlib toàn cục.
- Cấu trúc script có hàm `main()`, **seed cố định** (`np.random.default_rng(42)`) khi sinh dữ liệu minh họa, và **không dùng đường dẫn tuyệt đối** (dùng `pathlib.Path` tương đối hoặc nhận tham số CLI).
- Khi dự án đã có module dùng chung, tái sử dụng `scripts/style.py` (palette, font, `rc_context`) và `scripts/drawing_utils.py` (`draw_vector`, `draw_grid_lines`, `draw_vector_column`, `configure_minimal_axes`, `export_figure`, `check_text_overlaps`) nếu chúng tồn tại.

---

## 9. Export Specification

| Mục đích | Định dạng | Thông số khuyến nghị |
| --- | --- | --- |
| Slide / Video 1080p | PNG | `figsize=(16, 9)`, `dpi=120` → `1920 × 1080 px` |
| Báo cáo / Zoom 4K | PNG | `figsize=(16, 9)`, `dpi=240` → `3840 × 2160 px` |
| Paper / LaTeX / In ấn | PDF (vector) | `fig.savefig("out.pdf")` (nhúng font chữ sắc nét) |
| Web / Tài liệu Markdown | SVG (vector) | `fig.savefig("out.svg")` (phóng to không vỡ nét) |

> **Lưu ý:** `bbox_inches="tight"` sẽ cắt bớt lề và làm **thay đổi tỷ lệ canvas** (`16:9` không còn chính xác). Khi xuất slide/video cố định kích thước, ưu tiên chỉnh `subplots_adjust` hoặc `constrained_layout=True` thay vì `bbox_inches="tight"`.

---

## 10. Render & Visual QA

Khi có công cụ thực thi, **bắt buộc** chạy vòng lặp:

```text
Render → Inspect → Fix → Re-render
```

Checklist kiểm tra nhanh 3 nhóm:

1. **Khoa học:** Công thức đúng, `aspect="equal"` cho hình học, đơn vị rõ, không bỏ sót chú thích kích thước tensor rút gọn.
2. **Thị giác:** Không chồng nhãn/trục, phân cấp alpha rõ, đủ tương phản trên nền tối, không lạm dụng khung/màu đỏ.
3. **Kỹ thuật:** Không có warning `missing glyph` hoặc lỗi parse MathText, không bị cắt lề (`clipping`), xuất đúng độ phân giải.

Nếu môi trường hiện tại không chạy được Python hoặc không xem được ảnh đầu ra, hãy **nói rõ giới hạn đó** thay vì khẳng định hình đã kiểm tra hiển thị.

---

## Định tuyến tài liệu tham khảo

| Khi cần | Đọc file |
| --- | --- |
| Bố cục tĩnh, Direct Labeling, chống lạm dụng box/mũi tên/callout | [references/visual-principles.md](references/visual-principles.md) |
| Biến đổi tuyến tính, grid warp, gradient descent, PCA | [references/mathematical-diagrams.md](references/mathematical-diagrams.md) |
| ViT Patch Embedding, CNN/receptive field, tensor slicing, attention heatmap | [references/ml-diagrams.md](references/ml-diagrams.md) |
| Ackermann steering, Hybrid A*, RMS/EDF timeline, FSM, mạch LC | [references/engineering-diagrams.md](references/engineering-diagrams.md) |
| Quy trình QA tự động, bắt warning MathText/glyph, `get_window_extent()` | [references/visual-qa.md](references/visual-qa.md) |
| Tái sử dụng palette, font, `rc_context` và helper vẽ (nếu có) | `scripts/style.py`, `scripts/drawing_utils.py` |
| Tham khảo script mẫu chạy được (nếu có) | `examples/` |

---

## Out of Scope / Anti-Patterns

- Không ép dùng Manim, cài đặt TeX Live/LaTeX hệ thống, hay thư viện vẽ ngoài Matplotlib + NumPy trừ khi người dùng yêu cầu.
- Không ép mọi sơ đồ phải chia 3 cột, bọc bounding box quanh mọi nhóm chữ, hoặc luôn gắn callout đỏ ở đáy.
- Không lạm dụng hiệu ứng phát sáng (glow), đổ bóng nặng hoặc giả lập 3D trang trí làm giảm độ rõ khoa học.
- Không biến skill vẽ hình này thành luồng giảng dạy Socratic; nếu người dùng muốn học qua câu hỏi dẫn dắt, chuyển sang skill tương ứng.
