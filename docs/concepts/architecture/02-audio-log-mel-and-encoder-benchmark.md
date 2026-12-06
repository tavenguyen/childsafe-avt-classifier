---
doc_id: CONCEPT-ARCH-002
title: "Nhánh Audio: Log-Mel Spectrogram và Khung đánh giá Audio Encoder"
subtitle: "Quy trình biến đổi sóng âm 16 kHz thành ma trận 2D và tiêu chí Benchmark AST, CLAP, VGGish, Whisper"
version: "0.1.0"
status: draft
date: "2026-12-06"
language: vi
scope: "Giải thích quy trình xử lý của nhánh Audio phi ngôn ngữ, cách đọc biểu đồ Log-Mel Spectrogram và bộ 4 tiêu chí chấm điểm chọn mô hình Audio Encoder"
related: "docs/00-idea.md (mục 2.2, 2.4, 2.5), docs/concepts/architecture/01-window-size-and-frame-sampling.md"
---

# Nhánh Audio: Log-Mel Spectrogram và Khung đánh giá Audio Encoder

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation — giải thích nguyên lý xử lý nhánh Audio và phương pháp Benchmark Encoder |
| Đối tượng đọc | Nhóm nghiên cứu, kỹ sư ML và kỹ sư backend |
| Mục tiêu | Hiểu quy trình biến đổi sóng âm $16\text{ kHz}$ sang Log-Mel Spectrogram 2D, đầu ra vector `1 × 768` và 4 nhóm tiêu chí chọn Audio Encoder |
| Phạm vi | Nhánh Audio trong luồng Audio-Visual (AST, CLAP, VGGish, Whisper Encoder) |
| Không bao gồm | Nhánh Transcript (Faster-Whisper + toxic text classifier) và chi tiết tầng Fusion |

### Mục lục

- [1. Quy trình 3 bước của nhánh Audio](#1-quy-trình-3-bước-của-nhánh-audio)
- [2. Cách đọc hiểu biểu đồ Log-Mel Spectrogram](#2-cách-đọc-hiểu-biểu-đồ-log-mel-spectrogram)
- [3. Công cụ đánh giá chọn Audio Encoder (AST, CLAP, VGGish, Whisper)](#3-công-cụ-đánh-giá-chọn-audio-encoder-ast-clap-vggish-whisper)

---

## 1. Quy trình 3 bước của nhánh Audio

Trong mỗi cửa sổ trượt dài $W$ giây, luồng âm thanh đi qua 3 bước chuẩn hóa trước khi hợp nhất với nhánh Hình ảnh (VideoMAE và CLIP/SigLIP):

1. **Bước 1 — Lấy mẫu âm thanh chuẩn $16\text{ kHz}$:**
   Các mô hình phổ biến như AST, VGGish và Whisper đều dùng tần số lấy mẫu chuẩn $16\text{ kHz}$ (tức $16.000$ điểm dao động mỗi giây). Với cửa sổ $W = 4\text{ giây}$, ta thu được một chuỗi 1 chiều gồm $4 \times 16.000 = 64.000$ con số nối đuôi nhau.
2. **Bước 2 — Biến đổi sang ma trận 2D Log-Mel Spectrogram:**
   Mạng nơ-ron thị giác/âm thanh hiện đại không đọc trực tiếp dãy $64.000$ số rời rạc. Thay vào đó, hệ thống dùng biến đổi STFT kết hợp bộ lọc thang Mel và logarit (dB) để vẽ lại sóng âm thành một **ma trận 2 chiều** (biểu đồ Log-Mel Spectrogram).
3. **Bước 3 — Trích xuất vector đặc trưng (`1 × 768`):**
   Ma trận 2 chiều này được đưa vào Audio Encoder (ví dụ **AST**). Đầu ra cho toàn bộ cửa sổ $W$ là **1 vector số học** kích thước `1 × 768` (hoặc `1 × d` tùy kiến trúc), sẵn sàng đưa vào khối hợp nhất đa phương thức (Cross-Modal Attention).

![Quy trình xử lý nhánh Audio từ 16 kHz đến 1x768](./assets/fig9_audio_branch_pipeline.png)

---

## 2. Cách đọc hiểu biểu đồ Log-Mel Spectrogram

Biểu đồ Log-Mel Spectrogram biến dữ liệu âm thanh theo thời gian thành một bức ảnh phổ 2D gồm 3 thành phần trực quan:

- **Trục ngang ($X$):** Thời gian trôi qua (từ trái sang phải, khớp với trục thời gian của cửa sổ $W$).
- **Trục dọc ($Y$):** Cao độ tần số theo thang Mel (đáy là âm trầm ù ù như tiếng nổ/tiếng trống; vùng giữa là giọng nói và tiếng động thông thường; đỉnh là âm bổng chói tai như tiếng hét hoặc còi báo động).
- **Màu sắc / Độ sáng:** Mức năng lượng (độ to) của âm thanh tại thời điểm và tần số tương ứng (tính bằng dB) — nền tối là khoảng lặng, các vệt sáng rực (cam/vàng/trắng) là âm thanh có năng lượng lớn.

![Biến đổi sóng âm 1D sang ma trận 2D Log-Mel Spectrogram](./assets/fig8_audio_log_mel_explained.png)

---

## 3. Công cụ đánh giá chọn Audio Encoder (AST, CLAP, VGGish, Whisper)

Để so sánh khách quan 4 ứng viên **AST**, **CLAP**, **VGGish** và **Whisper (Encoder)** trên Benchmark Script, hệ thống chấm điểm dựa trên **4 nhóm thông số** gắn trực tiếp với bài toán phát hiện rủi ro thời gian thực:

### 3.1 Chất lượng đặc trưng trên bài toán đích (Downstream Task Quality)

Đóng băng từng mô hình, trích xuất vector đặc trưng trên tập kiểm thử (ví dụ 200 video từ *XD-Violence* và *Elsagate*), sau đó huấn luyện một bộ phân loại tuyến tính (Linear Probe) hoặc nhánh Fusion nhẹ để đo:

- **Macro PR-AUC:** Đo chất lượng phân loại tổng quát qua mọi ngưỡng cắt trên dữ liệu mất cân bằng.
- **Macro $F_2$-score:** Ưu tiên Recall để giảm bỏ sót âm thanh nguy hiểm (tiếng súng, tiếng la hét, nhạc kinh dị) nhưng vẫn kiểm soát tỷ lệ báo nhầm.
- **Mức độ khớp nhiệm vụ tiền huấn luyện (Task Alignment):** **AST** và **VGGish** được huấn luyện chuyên biệt cho sự kiện âm thanh môi trường (AudioSet) nên rất nhạy với tiếng nổ, tiếng hét; **CLAP** mạnh về đối chiếu âm thanh–văn bản đa ngữ cảnh; còn **Whisper** tối ưu cho nhận dạng giọng nói (ASR) nên dễ bỏ qua tiếng động phi ngôn ngữ hoặc nhạc nền rùng rợn.

### 3.2 Chi phí thời gian thực (Runtime & Latency Budget)

Theo cơ chế *Look-ahead Buffering*, mỗi mô hình phải vượt qua bài kiểm tra tốc độ trên GPU thực nghiệm:

- **Thời gian suy luận trung bình mỗi cửa sổ ($T_{\text{audio}}$):** Đo bằng mili-giây cho 1 cửa sổ $W$ giây (gồm cả bước tính Log-Mel Spectrogram và forward qua mạng).
- **Hệ số thời gian thực ($\text{RTF} = \frac{T_{\text{audio}}}{W}$):** Mô hình đạt chuẩn cần có $\text{RTF} \ll 0.1$ (ví dụ cửa sổ $4\text{s}$ chỉ nên tiêu tốn tối đa $50\text{–}100\text{ms}$ cho nhánh Audio để nhường quỹ thời gian cho VideoMAE và CLIP).

### 3.3 Tài nguyên phần cứng & Khả năng đồng bộ kiến trúc (System Footprint)

- **Mức tiêu thụ VRAM đỉnh (Peak GPU Memory):** Đo khi chạy đồng thời cùng VideoMAE và CLIP/SigLIP để đảm bảo không tràn VRAM.
- **Tần số lấy mẫu & Chiều vector ($d$):**
  - **AST**, **VGGish** và **Whisper** đều dùng chuẩn **$16\text{ kHz}$**, khớp thẳng với pipeline chung. Riêng **CLAP** yêu cầu **$48\text{ kHz}$**, làm tăng gấp 3 lần dung lượng âm thanh truyền tải từ Extension về Backend API.
  - **Chiều vector đầu ra:** AST (`768`), CLAP (`512`), VGGish (`128`), Whisper-base/small (`512`–`768`) — ảnh hưởng trực tiếp số tham số ở lớp chiếu đồng bộ (Linear Projection) của khối Fusion.

### 3.4 Độ bền vững trước nhiễu và lệch tần số (Robustness)

Video trên YouTube (đặc biệt là nội dung *Elsagate*) thường bị bóp méo giọng nói (pitch-shift) hoặc lồng nhạc nền ồn ào để lách bản quyền. Công cụ đánh giá cần kiểm tra độ ổn định của Macro PR-AUC khi thêm nhiễu trắng (SNR $5\text{–}10\text{ dB}$) hoặc dịch cao độ ($\pm 2$ bán cung) trên tập kiểm thử.

### Bảng khung chấm điểm mẫu cho công cụ đánh giá

> [!NOTE]
> Các giá trị độ trễ ($T_{\text{audio}}$) và VRAM dưới đây là **mức tham khảo ước lượng**; cột `Macro PR-AUC` cần được điền bằng kết quả đo thực nghiệm từ Benchmark Script trên GPU mục tiêu.

| Mô hình | Chuyên môn gốc | Chuẩn đầu vào | Chiều vector | Độ trễ ($T_{\text{audio}}$) | VRAM (MB) | Macro PR-AUC (Audio-only) |
|---|---|---|---|---|---|---|
| **AST** | Sự kiện âm thanh (AudioSet) | $16\text{ kHz}$ | $768$ | ~35 ms | ~350 MB | *Điền kết quả đo* |
| **CLAP** | Âm thanh – Ngôn ngữ đa năng | $48\text{ kHz}$ | $512$ | ~45 ms | ~450 MB | *Điền kết quả đo* |
| **VGGish** | Sự kiện âm thanh (CNN nhẹ) | $16\text{ kHz}$ | $128$ | ~10 ms | ~150 MB | *Điền kết quả đo* |
| **Whisper (Encoder)** | Giọng nói & Hội thoại (ASR) | $16\text{ kHz}$ | $768$ | ~50 ms | ~400 MB | *Điền kết quả đo* |

> **Lưu ý kiến trúc:** Vì hệ thống đã có nhánh **Transcript** riêng dùng `faster-whisper` để xử lý lời nói và chửi thề, nhánh Audio này cần ưu tiên tối đa khả năng bắt **âm thanh phi ngôn ngữ** (tiếng súng, tiếng la hét, nhạc kinh dị) — nơi **AST** hoặc **VGGish** thường chiếm ưu thế về tốc độ và độ chính xác.
