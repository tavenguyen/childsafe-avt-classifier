# Render & Visual QA

Quy trình kiểm tra chất lượng bắt buộc khi môi trường có thể chạy Python và xem ảnh đầu ra.

## 1. Vòng lặp kiểm tra

```text
Render → Inspect → Fix → Re-render
```

1. **Render:** Chạy script xuất file ảnh đúng định dạng mục tiêu (PNG/PDF/SVG).
2. **Inspect:** Mở trực tiếp file ảnh vừa xuất để kiểm tra bằng mắt (và chạy kiểm tra warning/bbox trong script).
3. **Fix:** Sửa nguyên nhân gốc (offset tọa độ, cỡ chữ, alpha, font, `aspect`, raw string).
4. **Re-render:** Chạy lại và xác nhận lỗi đã biến mất trước khi bàn giao.

> Nếu môi trường không thể chạy Python hoặc không có công cụ xem ảnh, **nói rõ giới hạn này** với người dùng thay vì khẳng định hình không lỗi.

## 2. Bắt warning `missing glyph` & lỗi MathText trong Python

Chạy script kiểm tra với `warnings.catch_warnings(record=True)` để phát hiện sớm ký tự tiếng Việt thiếu glyph hoặc công thức MathText sai cú pháp:

```python
import warnings
import matplotlib.pyplot as plt

with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter("always")
    fig.canvas.draw()

for w in caught:
    msg = str(w.message)
    if any(k in msg.lower() for k in ("glyph", "mathtext", "missing", "parse")):
        print(f"[QA WARNING] {msg}")
```

**Lỗi thường gặp & cách sửa:**
- **Thiếu dấu tiếng Việt (`Glyph ... missing`):** Đổi font chữ sang font có đầy đủ ký tự Latin Extended Vietnamese (`Segoe UI`, `Inter`, `Noto Sans`, `DejaVu Sans`).
- **Lỗi parse MathText:** Kiểm tra đã dùng raw string `r"$...$"` chưa, có thừa/thiếu cặp `$` hoặc dấu ngoặc nhọn `{}` không, hoặc dùng lệnh chỉ LaTeX đầy đủ hỗ trợ thay vì MathText.

## 3. Kiểm tra overlap và clipping bằng `get_window_extent()`

Có thể dùng trực tiếp `check_text_overlaps(fig)` từ `scripts/drawing_utils.py`, hoặc chạy đoạn kiểm tra sau `fig.canvas.draw()`:

```python
from matplotlib.text import Text

def check_text_overlaps_and_clipping(fig) -> None:
    renderer = fig.canvas.get_renderer()
    fig_bbox = fig.get_window_extent(renderer=renderer)
    boxes = []

    for txt in fig.findobj(Text):
        if not txt.get_visible() or not txt.get_text().strip():
            continue
        bb = txt.get_window_extent(renderer=renderer)
        if bb.width == 0 or bb.height == 0:
            continue
        if (bb.x0 < fig_bbox.x0 or bb.x1 > fig_bbox.x1 or
                bb.y0 < fig_bbox.y0 or bb.y1 > fig_bbox.y1):
            print(f"[CLIPPING] {txt.get_text()!r}")
        for prev_txt, prev_bb in boxes:
            if bb.overlaps(prev_bb):
                print(f"[OVERLAP] {prev_txt!r} <-> {txt.get_text()!r}")
        boxes.append((txt.get_text(), bb))
```

## 4. Checklist 3 nhóm

### A. Khoa học
- [ ] Mọi đường cong, giao điểm, trục chính, góc, năng lượng đều tính từ công thức thật.
- [ ] Đã bật `aspect="equal"` cho hình mà góc/độ dài/đường tròn mang ý nghĩa.
- [ ] Đầy đủ đơn vị vật lý và chú thích rõ kích thước thật cho vector/tensor rút gọn (`...`).
- [ ] Phân biệt rõ dữ liệu thực, mô phỏng hay minh họa khái niệm.

### B. Thị giác
- [ ] Đọc lướt 5 giây hiểu ngay thông điệp chính.
- [ ] Không chồng chữ, không dính nét, không chạm đường vẽ gây khó đọc.
- [ ] Giữ tối đa 3–5 màu ngữ nghĩa nổi bật; không chỉ dùng màu làm dấu hiệu duy nhất.
- [ ] Phân cấp alpha rõ (Primary / Secondary / Reference / Background).
- [ ] Không lạm dụng hộp viền, mũi tên hoặc callout đỏ.

### C. Kỹ thuật
- [ ] Không có warning `missing glyph` hoặc lỗi MathText parse.
- [ ] Không bị cắt lề (`clipping`) ở tiêu đề, nhãn trục, callout.
- [ ] Xuất đúng kích thước/độ phân giải; lưu ý `bbox_inches="tight"` làm đổi tỷ lệ `16:9`.
- [ ] Script dùng OO API, `rc_context`, seed cố định và đường dẫn tương đối.
