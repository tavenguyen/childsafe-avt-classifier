---
doc_id: CONCEPT-TRAIN-002
title: "Cơ chế Truyền Dữ liệu từ Máy cá nhân lên Google Colab qua Tunnel"
subtitle: "Giải thích kiến trúc Pull theo nhịp GPU với local_tunnel_server.py và Cloudflare Tunnel (cloudflared)"
version: "0.1.0"
status: draft
date: "2026-12-12"
language: vi
scope: "Lý do không upload .mp4 lên Google Drive, cơ chế hoạt động của Cloudflare Outbound Tunnel, giao thức HTTP Range (206), phòng vệ bảo mật và vòng đời tệp nhạy cảm"
related: "docs/datasets-and-citations.md, docs/concepts/training/03-colab-producer-consumer-and-extraction.md"
---

# Cơ chế Truyền Dữ liệu từ Máy cá nhân lên Google Colab qua Tunnel

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation — giải thích kiến trúc mạng và bảo mật giữa Local Windows PC và Colab |
| Đối tượng đọc | Kỹ sư ML, kỹ sư hệ thống, người vận hành quá trình trích xuất |
| Mục tiêu | Hiểu rõ cách máy tính Windows sau NAT/Router gửi `157,73 GB` video lên Google Colab T4 an toàn, không cần upload lên Drive và không mở port mạng |

---

## 1. Kết luận cốt lõi

> **Máy cá nhân không "đẩy" (Push) toàn bộ 157 GB lên mạng trước, mà mở một cổng đọc chỉ-đọc qua Cloudflare Tunnel để Colab "kéo" (Pull) cuốn chiếu theo đúng tốc độ xử lý của GPU T4.** Video `.mp4` gốc chỉ nằm trên đĩa máy Windows và tồn tại tạm trên Colab trong vài chục giây trước khi bị xóa vĩnh viễn. Google Drive 5TB chỉ nhận các tệp tensor số thực `.pt` vô danh (`FP16`), triệt tiêu hoàn toàn rủi ro bị hệ thống kiểm duyệt tự động của Google quét nhầm nội dung nhạy cảm và khóa tài khoản.

![Kiến trúc Truyền Dữ liệu Local Windows sang Google Colab T4 qua Cloudflare Tunnel](./assets/fig03_local_pc_to_colab_tunnel_flow.png)

---

## 2. Vì sao không Upload `.mp4` lên Google Drive?

| Phương án | Rủi ro khóa tài khoản (NSFW/Bạo lực) | Tốc độ & I/O trên Colab | Chi phí & Thời gian chuẩn bị |
|---|---|---|---|
| **Upload 157,73 GB `.mp4` lên Drive** | **Rất cao** — `Pornography-2K` & `XD-Violence` dễ kích hoạt bộ quét tự động của Google | Chậm do nghẽn FUSE mount khi đọc hàng nghìn file lớn | Tốn thời gian upload toàn bộ trước khi chạy dù nhiều file có thể lỗi |
| **Thuê Cloud Object Storage (S3/R2)** | Thấp (nếu private) | Nhanh và ổn định | Tốn phí lưu trữ + phí egress bandwidth |
| **Local HTTP + Cloudflare Tunnel (Đã chọn)** | **Bằng 0** — Drive 5TB không bao giờ chạm vào `.mp4` gốc | Tốc độ truyền trực tiếp tới SSD `/content/` của Colab | **0 đồng**, chạy ngay từ kho `data/raw/` sẵn có trên Windows |

---

## 3. Cách Cloudflare Tunnel (`cloudflared`) vượt qua NAT/Router

Máy tính Windows ở nhà thường nằm sau Router NAT và tường lửa, không có IP tĩnh công cộng và không thể tự ý mở port (`port forwarding`). **Cloudflare Quick Tunnel** giải quyết điều này theo cơ chế đảo chiều kết nối:

1. **Bước 1 — Khởi động Server cục bộ:** Trên Windows, `local_tunnel_server.py` chỉ lắng nghe ở địa chỉ nội bộ `127.0.0.1:<PORT>` (máy ngoài mạng LAN không truy cập trực tiếp được).
2. **Bước 2 — Mở kết nối đi ra (*Outbound TLS*):** Tiến trình `cloudflared.exe tunnel --url http://127.0.0.1:<PORT>` chủ động mở một đường hầm mã hóa TLS **từ máy Windows đi ra** máy chủ biên (Edge) của Cloudflare. Vì là kết nối đi ra giống như truy cập web thông thường, Router/NAT cho phép đi qua mà không cần cấu hình gì thêm.
3. **Bước 3 — Cấp URL công cộng tạm thời:** Cloudflare cấp một tên miền HTTPS ngẫu nhiên dạng `https://<random-slug>.trycloudflare.com` và định tuyến mọi HTTP request gửi vào URL đó đi ngược qua đường hầm về `local_tunnel_server.py`.

> [!NOTE]
> **Tính chất của Quick Tunnel:** URL `*.trycloudflare.com` là tạm thời và đổi mới mỗi lần khởi động lại `cloudflared`. Điều này thực chất lại **tăng tính bảo mật**, vì đường hầm tự đóng ngay khi bạn tắt script trên Windows sau khi xong phiên trích xuất.

---

## 4. Giao thức HTTP giữa Colab và `local_tunnel_server.py`

Server phía Windows được thiết kế tối giản theo chuẩn HTTP/1.1 nhưng bắt buộc hỗ trợ **tải nối tiếp (`Range Requests`)** và **xác thực theo phiên**.

### 4.1 Các Endpoint tối thiểu

| Endpoint | Phương thức | Mô tả & Phản hồi |
|---|---|---|
| `/health` | `GET` | Kiểm tra tunnel còn sống; trả `200 OK` cùng số lượng video sẵn sàng |
| `/manifest` | `GET` | Trả danh sách `manifest.json` (hoặc `pilot_manifest.json` khi truyền `?mode=pilot`) để Colab biết danh sách `video_id` cần kéo |
| `/video/<video_id>` | `GET` | Phát luồng byte của tệp `.mp4` tương ứng; hỗ trợ header `Range: bytes=<start>-` (trả mã `206 Partial Content`) |

### 4.2 Tại sao `HTTP Range (206)` là bắt buộc?

Một số video trong *Pornography-2K* hoặc *XD-Violence* có thời lượng tới 20–33 phút (dung lượng hàng trăm MB). Khi truyền qua mạng gia đình + Quick Tunnel, kết nối có thể đứt giữa chừng. Nếu server chỉ trả `200 OK` từ đầu, Colab phải tải lại từ byte `0` mỗi khi rớt mạng. Với `206 Partial Content`, luồng tải trên Colab giữ phần đã tải vào tệp `.part` và gửi `Range: bytes=<offset>-` để nối tiếp ngay tại điểm đứt.

---

## 5. Ba lớp Phòng vệ An toàn cho Tunnel Công cộng

Dù URL `trycloudflare.com` khó đoán, khi mở một dịch vụ HTTP nối trực tiếp vào ổ đĩa máy cá nhân, `local_tunnel_server.py` phải tuân thủ 3 quy tắc bảo mật cứng:

1. **Xác thực `X-Auth-Token`:** Mỗi lần khởi động, server sinh một chuỗi token ngẫu nhiên (hoặc đọc từ biến môi trường cục bộ, không hardcode trong repo). Mọi request tới `/manifest` và `/video/<video_id>` thiếu header `X-Auth-Token` khớp đều bị từ chối ngay với mã `401 Unauthorized`.
2. **Ánh xạ kín theo `video_id` (Chống Path Traversal):** Client trên Colab chỉ gửi `video_id` (ví dụ `xd_violence__v_abc123`). Server tra cứu từ điển `{video_id: absolute_path}` đã lập chỉ mục sẵn từ `manifest.json` — tuyệt đối không ghép chuỗi đường dẫn từ URL để ngăn tấn công `../../`.
3. **Chỉ đọc & Khóa loopback (`127.0.0.1`):** Server không có bất kỳ endpoint `POST/PUT/DELETE` nào, chỉ mở file ở chế độ đọc nhị phân (`rb`) và chỉ bind vào `127.0.0.1`.

---

## 6. Vòng đời Vật lý của Tệp Nhạy cảm (Zero-Persistence Policy)

Để đảm bảo an toàn tuyệt đối cho tài khoản Google và quyền sử dụng dữ liệu:

1. **Tại Windows PC:** Kho `.mp4` gốc nằm yên trên ổ đĩa cục bộ (`data/raw/`).
2. **Trên đường truyền:** Dữ liệu được mã hóa TLS đầu-cuối bởi Cloudflare.
3. **Tại Colab `/content/queue/`:** Mỗi tệp `.mp4` chỉ tồn tại trên ổ đĩa tạm của VM Colab trong khoảng thời gian chờ đến lượt GPU (~vài chục giây đến vài phút), tối đa **8 tệp** cùng lúc. Ngay khi hàm kiểm tra toàn vẹn tensor xác nhận tệp `.pt` hợp lệ, tệp `.mp4` tạm bị xóa (`Path.unlink()`) ngay lập tức.
4. **Tại Google Drive 5TB:** Chỉ lưu các tệp `.pt` chứa ma trận số thực `FP16` — hoàn toàn không thể khôi phục ngược lại hình ảnh hay video gốc, và không chứa tên file gốc nhạy cảm nếu `video_id` được chuẩn hóa.
