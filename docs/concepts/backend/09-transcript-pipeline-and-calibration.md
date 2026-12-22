---
doc_id: CONCEPT-BACK-009
title: "Kiến trúc Nhánh Transcript: Whisper small, RoBERTa ONNX INT8 và Lexicon Hybrid"
subtitle: "Quy trình Silero VAD, Faster-Whisper small, giải thích dễ hiểu về Lexicon + RoBERTa, khử trùng chunk chồng lấn và Silent Mute fallback"
version: "0.1.0"
status: draft
date: "2026-12-22"
language: vi
scope: "Đặc tả chi tiết nhánh Transcript (Toxic Speech — trạng thái external) giải quyết câu hỏi mở A-16 và quyết định DD-16 trên hai hạ tầng Modal Starter và Google Colab T4"
related: "docs/00-idea.md (mục 5.7, DD-15, DD-16, A-16), docs/concepts/backend/00-backend-architecture-overview.md, docs/concepts/backend/08-deployment-modal-and-selfhost.md, docs/concepts/client/03-extension-ui-ux-and-beep-mechanism.md"
---

# Kiến trúc Nhánh Transcript: Whisper small, RoBERTa ONNX INT8 và Lexicon Hybrid

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + Design Reference |
| Đối tượng đọc | Kỹ sư Backend, người viết chương Kiến trúc Hệ thống và Thực nghiệm trong báo cáo |
| Mục tiêu | Chốt cấu hình cụ thể cho nhánh Transcript (`A-16`), giải thích trực quan vai trò của Lexicon phối hợp RoBERTa (`DD-16`) và cách khử trùng trên cửa sổ chồng lấn |
| Tài liệu liên quan | [00-idea.md](../../00-idea.md) · [08-deployment-modal-and-selfhost.md](./08-deployment-modal-and-selfhost.md) · [03-extension-ui-ux-and-beep-mechanism.md](../client/03-extension-ui-ux-and-beep-mechanism.md) |

---

## 1. Kết luận cấu hình đã chốt (`A-16` & `DD-16`)

Nhánh Transcript đọc các lát âm thanh **`8.0 s`** (bước trượt `6.0 s`, chồng lấn `2.0 s`) cắt từ đệm RAM `16 kHz` của `media_fetcher.py` và chạy song song độc lập với nhánh Audio-Visual theo bốn lựa chọn đã chốt:

1. **VAD + ASR:** **Silero VAD** chặn khoảng lặng/nhạc nền (`< 5 ms`) trước khi đưa vào **`faster-whisper` cỡ `small`** (`word_timestamps=True`).
2. **Classifier tiếng Anh:** **`s-nlp/roberta_toxicity_classifier`** nén **`ONNX INT8`** (`~350 MB`, chạy CPU `~60–120 ms`/câu trên Modal) và hỗ trợ `FP16` trên GPU cho Colab (`2 vCPU`).
3. **Khoanh từ (`Hybrid Lexicon`):** Đối chiếu câu vi phạm với danh sách từ thô tục tiếng Anh **`LDNOOBW`** (bảng tra `set` `< 0.01 ms`) để lấy chính xác mốc `[start_sec, end_sec]` cấp từ cho tiếng Beep.
4. **Fallback câu độc hại ngầm (`DD-16`):** Nếu RoBERTa báo độc hại (`>= τ_toxic`) nhưng Lexicon không tìm thấy từ chửi thề nào trong câu, hệ thống trả về cờ **Silent Mute** đúng khoảng **câu/segment Whisper đó (`1.5–3.0 s`)** thay vì tắt tiếng cả chunk `8.0 s`.

![Pipeline nhánh Transcript: Silero VAD, Whisper small, RoBERTa ONNX INT8 và Lexicon Hybrid](./assets/fig08_transcript_pipeline_and_word_beep.png)

---

## 2. Chạy trên Modal (`4 vCPU`) vs. Google Colab (`2 vCPU`)

Để không tranh chấp hàng đợi CUDA và VRAM với nhánh Audio-Visual trên GPU T4 (`16 GB`), cấu hình thiết bị của nhánh Transcript tự động thích ứng theo biến môi trường `TRANSCRIPT_DEVICE`:

| Thành phần | Modal Starter (`4 vCPU, 12 GB RAM, T4`) | Google Colab T4 (`2 vCPU, 16 GB VRAM`) |
|---|---|---|
| **Cỡ model ASR** | `faster-whisper` **`small`** | `faster-whisper` **`small`** |
| **Chế độ chạy ASR** | `cpu`, `compute_type="int8"` (`~0.8–1.6 s` / đoạn `8 s`) | `cuda`, `compute_type="int8_float16"`, `beam_size=1` (`~0.25–0.45 s`) |
| **Toxic Classifier (EN)** | `roberta_toxicity_classifier` **`ONNX INT8`** trên CPU (`~60–120 ms`) | `roberta_toxicity_classifier` **`FP16`** trên GPU (`~20–40 ms`) |
| **VRAM T4 dùng thêm** | `0 MB` (dành 100% T4 cho nhánh Audio-Visual) | `~1.5 GB` (còn dư `> 10 GB` cho nhánh AV) |

---

## 3. Giải thích dễ hiểu: `Lexicon` là gì và vì sao phải phối hợp với `RoBERTa`?

### 3.1 `Lexicon` là gì?

Hiểu đơn giản, **Lexicon** chỉ là một **tệp danh sách (từ điển) các từ ngữ thô tục hoặc chửi thề đã biết sẵn** — ví dụ bộ danh sách mở `LDNOOBW` gồm vài trăm từ tiếng Anh. Khi kiểm tra một từ có nằm trong danh sách này không, Python dùng bảng tra `set` mất chưa tới `0.01 ms`.

### 3.2 Tại sao có `RoBERTa` rồi mà vẫn cần `Lexicon`?

- `s-nlp/roberta_toxicity_classifier` đọc **cả một câu** (ví dụ: *"Get out you stupid `<từ tục>` right now"*) và chỉ trả về **1 xác suất chung cho cả câu** (`0.94 — độc hại`). Mô hình này **không biết** từ nào ở giây thứ mấy là từ chửi thề để chèn tiếng Beep.
- Lúc này, `faster-whisper` đã xuất sẵn mốc thời gian cho từng từ trong câu: `Get [10.0–10.2]`, `out [10.2–10.4]`, ..., `<từ tục> [11.1–11.5]`, `right [11.5–11.7]`, `now [11.7–11.9]`.
- Hệ thống quét câu đó qua **Lexicon** $\rightarrow$ khoanh trúng `<từ tục>` $\rightarrow$ chỉ chèn tiếng Beep đúng `0.4 s` tại `[11.1, 11.5]` thay vì tắt tiếng cả câu.

### 3.3 Tại sao không bỏ luôn `RoBERTa` mà chỉ dùng `Lexicon`?

Vì nếu chỉ dò từ khóa đơn thuần, hệ thống rất dễ bắt nhầm trong ngữ cảnh trò chơi điện tử hoặc hoạt hình lành mạnh (ví dụ: *"Nice shot, double kill!"*). Do đó, `RoBERTa` đóng vai trò **người gác cổng theo ngữ cảnh câu**: chỉ khi cả câu vượt ngưỡng `τ_toxic` thì hệ thống mới dùng Lexicon để chỉ điểm chính xác từ cần Beep.

### 3.4 Tình huống câu độc hại ngầm không có từ trong Lexicon (`DD-16`)

Với những câu mang tính đe dọa hoặc miệt thị như *"I hate you, go die!"*, `RoBERTa` chấm điểm rất cao (`0.92`), nhưng từng chữ rời (`I`, `hate`, `you`, `go`, `die`) lại **không nằm trong danh sách từ chửi thề (Lexicon)**. Nếu bỏ qua thì trẻ vẫn nghe trọn câu đe dọa; còn nếu tắt tiếng cả đoạn `8.0 s` thì mất quá nhiều nội dung xung quanh. Vì vậy, hệ thống dùng **Silent Mute** (tắt tiếng êm, không phát tiếng bíp) đúng khoảng **`[segment_start, segment_end]` của câu Whisper đó** (`~1.5–3.0 s`).

---

## 4. Định tuyến ngôn ngữ, Khử trùng chồng lấn và Hiệu chỉnh `τ_toxic`

1. **Định tuyến ngôn ngữ theo từng segment:**
   - `en`: chạy `roberta_toxicity_classifier` + Lexicon tiếng Anh (`LDNOOBW`).
   - `vi`: hiện giữ làm hướng mở rộng ở giai đoạn sau (`uitnlp/visobert` cần xin phép sử dụng và fine-tune trên dữ liệu thoại tiếng Việt); tạm thời đối chiếu lexicon tiếng Việt cơ bản nếu gặp.
   - Ngôn ngữ khác hoặc không chắc (`no_speech_prob` cao): bỏ qua classifier, chỉ đối chiếu lexicon cơ bản để không sinh dự đoán sai lệch.
2. **Khử trùng từ ở vùng chồng lấn `2.0 s`:**
   - Vì các đoạn audio `8.0 s` trượt mỗi `6.0 s` (ví dụ Chunk 0 `[0, 8]` và Chunk 1 `[6, 14]` giao nhau đoạn `[6, 8]`), một từ rơi ở `6.8 s` có thể bị nhận dạng ở cả hai chunk.
   - Quy tắc lọc trên Backend: với chunk $k > 0$, chỉ giữ các từ/segment có điểm giữa nằm trong vùng sở hữu chuẩn `[chunk_start + 1.0, chunk_end - 1.0]`, sau đó `Span Merger` trên Extension gộp nốt các khoảng cách nhau `< 0.25 s`.
3. **Hiệu chỉnh ngưỡng `τ_toxic` cho báo cáo:**
   - `s-nlp/roberta_toxicity_classifier` được huấn luyện trên bình luận văn bản (Jigsaw), khác với lời thoại chuyển từ giọng nói (không có dấu câu chuẩn). Khi thực nghiệm báo cáo, cần quét `τ_toxic` trên tập mẫu lời thoại video thật (tương tự cách chọn ngưỡng của nhánh AV) để cân bằng tỷ lệ bắt trúng câu độc hại và tránh tắt tiếng nhầm.

---

## 5. Bảng tổng hợp 6 điểm yếu thực tế (`T1–T6`) & hướng gia cố

| Mã | Mức độ | Điểm yếu phát hiện | Hậu quả thực tế | Hướng xử lý chốt |
|---|---|---|---|---|
| **T1** | Blocker | **Khớp Lexicon thô trượt từ bị Whisper che sao (`f***`), dấu câu & biến thể hậu tố** | Câu vi phạm bị đẩy nhầm sang `Silent Mute` tắt cả câu `3 s` thay vì Beep gọn `0.4 s` | Chuẩn hóa token (bỏ dấu câu hai đầu, lowercase), bắt mẫu che sao `^[a-z]\*{2,}$` $\rightarrow$ Beep, và hỗ trợ khớp biến thể an toàn (tránh bắt nhầm kiểu *Scunthorpe* như `"class"`, `"assassin"`) |
| **T2** | Blocker | **Đứt biên ở vùng Overlap `7.0 s` & thiếu trường `mode` trong hợp đồng API** | Câu vắt qua ranh giới `7.0 s` dễ lặp/cụt `Silent Mute`; Extension không phân biệt được `beep` hay `silent_mute` | Chấm RoBERTa trên **cả câu đầy đủ**, sau đó kẹp đầu ra (`beep` theo trung điểm token, `silent_mute` kẹp vào `[own_start, own_end]`); thêm `"mode": "beep" \| "silent_mute"` vào `BeepSpan` ở tài liệu `06` |
| **T3** | Major | **Silero VAD cắt sát đầu/cuối từ & Whisper bịa chữ khi có nhạc nền (Hallucination)** | Lệch `word_timestamps` (`200–400 ms`) làm rò âm đầu từ tục, hoặc bịa câu *"Thank you for watching"* trên nhạc game | Đặt `speech_pad_ms=200`, `min_silence_duration_ms=300`; bật `condition_on_previous_text=False`, `repetition_penalty=1.1`, lọc `no_speech_prob > 0.6` và `avg_logprob < -1.0`; cho phép cấu hình độ nới `±0.15–0.20 s` |
| **T4** | Major | **Segment Whisper dài (`6–8 s`) làm `Silent Mute` tắt tiếng quá lâu & 1 ngưỡng chung** | Tắt tiếng liên tục `5–7 s` vì một câu miệt thị nhẹ ở ngưỡng mấp mé | Tách segment dài thành các câu nhỏ khi có khoảng ngưng giữa 2 từ `> 0.5 s`; tách 2 ngưỡng `τ_toxic_beep` (nhạy hơn) và `τ_toxic_mute` (chặt hơn cho tắt cả câu) |
| **T5** | Major | **Sai số lượng tử hóa `ONNX INT8` trên `RoBERTa-large`** | Trượt phân phối xác suất trên Modal (`ONNX INT8`) so với Colab (`FP16`), làm lệch ngưỡng `τ_toxic` | Kiểm chứng đối chiếu `FP32 vs ONNX INT8` trên `200` câu mẫu khi build artifact (sai lệch trung bình `< 0.02`, giữ nguyên PR-AUC), bake sẵn file `.onnx` vào Image / Drive |
| **T6** | Major | **Thiếu Shared Cache & Single-Flight cho nhánh Transcript** | 10 người xem cùng video: AV trúng Cache `2 ms`, nhưng Transcript phải chạy lại Whisper/RoBERTa từ đầu cho mọi chunk | Bổ sung khóa Cache lượng tử hóa **`tr_v1:{source}:{video_id}:c8:{chunk_idx}`** (`~100 B` JSON, TTL `1800–21600 s`) + Single-Flight theo `(video_id, chunk_idx)` |
