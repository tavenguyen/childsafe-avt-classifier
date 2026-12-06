---
doc_id: CONCEPT-ARCH-004
title: "Cơ chế Look-ahead Buffering trên Extension"
subtitle: "Cách hệ thống chạy đón đầu thanh thời gian để chặn nội dung độc hại trước khi hiển thị"
version: "0.1.0"
status: draft
date: "2026-12-06"
language: vi
scope: "Giải thích nguyên lý vận hành bộ đệm đón đầu (Look-ahead Buffering), hàng đợi Hard Block và ngoại lệ Safe Start UX ở giây 0s trên Extension"
related: "docs/00-idea.md (mục 5.3, 5.4, 5.5, DD-06, DD-10), docs/concepts/architecture/03-cross-modal-attention.md"
---

# Cơ chế Look-ahead Buffering trên Extension

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation — cơ chế vận hành thời gian thực trên trình duyệt |
| Đối tượng đọc | Nhóm nghiên cứu, kỹ sư Extension và kỹ sư backend |
| Mục tiêu | Hiểu cách Extension gửi cửa sổ đón đầu thanh thời gian, ghi kết quả vào hàng đợi và chặn kịp thời trước khi mắt trẻ chạm tới cảnh nguy hiểm |
| Phạm vi | Look-ahead Buffering trong lúc phát, hàng đợi thực thi và Safe Start UX ở giây `0s` |

---

## 1. Nguyên lý chạy đón đầu (Ahead of Playback)

Thay vì đợi người dùng xem tới đâu mới cắt video tới đó, Extension luôn chạy **đón đầu** thanh thời gian:

- Giả sử người dùng đang xem ở giây thứ **15s**, trình duyệt đã âm thầm tải trước (buffer) dữ liệu video đến giây **25s–30s**.
- Extension trích xuất cửa sổ nằm phía trước con trỏ phát — ví dụ đoạn **[20s – 25s]** — và gửi về Server để ba nhánh AI (Visual qua VideoMAE + CLIP, Audio qua AST/VGGish hợp nhất qua Cross-Modal Attention, và Transcript qua Faster-Whisper) phân tích xong ngay trong lúc người dùng vẫn đang ở giây **15s–16s**.

Cách chạy đón đầu này giải quyết hai bài toán cùng lúc:

1. **Không làm giật hay đứng hình video:** Mô hình AI có khoảng đệm vài trăm mili-giây để suy luận song song với quá trình phát bình thường.
2. **Chặn trước khi hiển thị (Zero-exposure):** Nếu AI phát hiện cảnh bạo lực hoặc kinh dị ở giây thứ **22s**, lệnh **Hard Block** đã được đưa sẵn vào hàng đợi thực thi để khóa đứng trình phát ngay tại giây **21.5s** — trước khi mắt người xem kịp nhìn thấy cảnh đó.

## 2. Ngoại lệ tại giây thứ 0s (Safe Start UX)

Ở thời điểm **giây thứ 0s** khi người dùng vừa bấm mở video, phía trước con trỏ phát chưa có khoảng đệm nào được phân tích sẵn. Vì vậy, Extension áp dụng quy trình **Safe Start UX**: tạm dừng trình phát và hiển thị màn hình kiểm tra trong **1–2 giây đầu** để quét xong cửa sổ đầu tiên $W_1$, sau đó mới cho video chạy tiếp hoặc chặn ngay từ đầu.

![Pipeline Audio-Visual-Transcript và cơ chế Look-ahead Buffering trên Extension](./assets/fig14_online_avt_pipeline_and_lookahead.png)
