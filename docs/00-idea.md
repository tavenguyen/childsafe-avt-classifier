---
doc_id: IDEA-001
title: "Phát hiện nội dung video không an toàn cho trẻ em trên trình duyệt"
subtitle: "Đặc tả bài toán và kiến trúc hệ thống"
version: "0.5.0"
status: draft
date: "2026-12-11"
language: vi
owner: "[?]"
scope: "Ý tưởng nghiên cứu; đặc tả bài toán, dữ liệu, đánh giá và kiến trúc mức hệ thống"
---

# IDEA-001 — Phát hiện nội dung video không an toàn cho trẻ em trên trình duyệt

> Đặc tả bài toán và kiến trúc hệ thống. Bản nháp 0.5.0.
> Thân tài liệu là bản biên tập lại ý tưởng gốc; nguyên văn được giữ nguyên tại [Phụ lục A](#phụ-lục-a-nguyên-văn-ý-tưởng-gốc).

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Ý tưởng nghiên cứu kiêm đặc tả kiến trúc hệ thống (idea + system specification) |
| Đối tượng đọc | Nhóm nghiên cứu, kỹ sư ML và backend, người hướng dẫn |
| Mục tiêu | Chốt phạm vi bài toán, định nghĩa đầu vào và đầu ra, chiến lược dữ liệu và đánh giá, kiến trúc vận hành realtime, chính sách phản ứng |
| Trạng thái | Nháp; các điểm chưa kiểm chứng được theo dõi ở mục 9 |
| Phạm vi | Trình duyệt web; tiếng Anh ở giai đoạn đầu |
| Tài liệu liên quan | `papers/` (6 bài báo, xem mục 8) |

### Lịch sử thay đổi

| Phiên bản | Ngày | Thay đổi |
|---|---|---|
| 0.1.0 | 2026-11-24 | Bản đầu tiên: biên tập ý tưởng gốc; bổ sung truy vết tài liệu, nhật ký quyết định, câu hỏi mở, roadmap và glossary |
| 0.2.0 | 2026-11-24 | Thu gọn taxonomy từ 4 xuống 3 nhãn; thêm trạng thái nhãn active/pending; thêm chiến lược giám sát đa tập (mục 3.8); thêm DD-11 đến DD-13 và A-11 đến A-13 |
| 0.3.0 | 2026-11-24 | Quay lại 4 nhãn; thêm trạng thái `external`; chốt nguồn dữ liệu từng nhãn; bổ sung cờ thiếu modality và DD-14 |
| 0.4.0 | 2026-11-24 | Chốt pipeline Transcript: faster-whisper, classifier tiếng Anh, fine-tune ViSoBERT cho tiếng Việt; đổi tên nhãn thành Toxic Speech; thêm DD-15, DD-16 và A-15, A-16 |
| 0.5.0 | 2026-12-11 | Tổng quát hóa đặc tả kiến trúc; nhúng sơ đồ toàn hệ thống (`fig23`); gắn link chi tiết tới bộ concepts (`00`–`07`); bổ sung DD-17, DD-18 và A-17, A-18 |

### Mục lục

- 0. Tóm tắt điều hành
- 1. Bối cảnh và phạm vi
- 2. Định nghĩa bài toán
- 3. Dữ liệu và chiến lược huấn luyện
- 4. Thước đo đánh giá
- 5. Kiến trúc hệ thống và vận hành thời gian thực
- 6. Chính sách phản ứng phân cấp
- 7. Nhật ký quyết định thiết kế
- 8. Truy vết tài liệu
- 9. Giả định và câu hỏi mở
- 10. Roadmap
- 11. Glossary
- Phụ lục A. Nguyên văn ý tưởng gốc

## 0. Tóm tắt điều hành

- **Bài toán.** Phát hiện và ngăn chặn video không an toàn cho trẻ em ngay trên trình duyệt web (YouTube và các nền tảng phát video trực tuyến khác), theo thời gian thực, trên nguồn video chưa cắt gọt.
- **Hai nhóm nội dung.** Nội dung trá hình nhắm trẻ em (Disturbing, tiêu biểu là Elsagate) và nội dung hạn chế độ tuổi nói chung (Restricted) mà trẻ có thể vô tình bấm vào.
- **Đầu ra.** Bốn xác suất độc lập qua Sigmoid — Bạo lực, Kinh dị/Ám ảnh, Nội dung nhạy cảm, Ngôn từ độc hại — tính theo từng cửa sổ thời gian. Một cửa sổ chỉ được coi là an toàn trong phạm vi các nhãn đang kích hoạt.
- **Kiến trúc AI.** Hai luồng song song: luồng Audio-Visual tự huấn luyện cho ba nhãn nặng; luồng Transcript dùng faster-whisper và classifier văn bản độc hại cho nhãn Toxic Speech.
- **Dữ liệu.** XD-Violence (4.754 video, 217 giờ), Pornography-2k (2.000 video, 140 giờ), Elsagate (1.396 + 1.898 video, 285 giờ) và Disturbed YouTube for Kids (4.797 video gán tay) đều đã có sẵn dữ liệu và quyền truy cập; chi tiết bản quyền và trích dẫn xem tại [datasets-and-citations.md](datasets-and-citations.md). Huấn luyện bằng học giám sát yếu MIL với Top-K pooling, xử lý khuyết thiếu bằng Modality Dropout, Zero-padding và Masked BCE, hợp nhất bằng kiến trúc 2 luồng Causal Cross-Modal Attention. Toàn bộ bản đồ kiến trúc và các ghi chú chuyên sâu xem tại [00-architecture-overview.md](concepts/architecture/00-architecture-overview.md).
- **Chiến lược dữ liệu.** Mỗi tập chỉ giám sát nhãn mà nó thực sự gán; nhãn không gán là `unknown` và bị mask, không phải âm. Cân bằng lớp và cân bằng miền đo trong từng nhãn, trên đơn vị cửa sổ, không chia đều theo tập.
- **Trạng thái phủ sóng.** Mỗi nhãn là `active`, `pending` hoặc `external`; nhãn `pending` không xuất xác suất, nhãn `external` do mô hình ngoài đảm nhận và báo cáo chỉ số riêng.
- **Đánh giá.** Macro PR-AUC và Macro F2 (β = 2); không dùng Accuracy hay ROC-AUC vì dễ lạc quan giả tạo trên dữ liệu mất cân bằng.
- **Vận hành.** Ba tầng lọc phân cấp, cơ chế cửa sổ trượt nhìn trước thay cho tải toàn bộ video, và quy trình Safe Start UX.
- **Phản ứng.** Hard Block cho ba nhóm rủi ro nặng; Soft Intervention chỉ dành cho trường hợp vi phạm duy nhất là ngôn từ độc hại.

## 1. Bối cảnh và phạm vi

### 1.1 Bài toán

Hệ thống đặt mục tiêu phát hiện và ngăn chặn nội dung video không an toàn cho trẻ em ngay trên trình duyệt web, bao gồm YouTube và các nền tảng phát video trực tuyến khác, theo thời gian thực. Điểm khó không nằm ở việc phân loại một clip ngắn đã cắt sẵn, mà ở chỗ nội dung phải được đánh giá trong khi video vẫn đang phát, trên nguồn chưa cắt gọt, và kết quả phải có trước khi khung hình nguy hiểm tới mắt trẻ.

### 1.2 Hai nhóm nội dung độc hại

| Nhóm | Mô tả | Biểu hiện điển hình | Rủi ro chính |
|---|---|---|---|
| Disturbing — trá hình nhắm trẻ em | Video khoác vỏ nội dung thiếu nhi: nhân vật hoạt hình quen thuộc, tiêu đề và ảnh thu nhỏ lành mạnh, nhằm đánh lừa trẻ nhỏ và phụ huynh | Lồng ghép cảnh bạo lực, máu me, tiêm chích, tình huống phản cảm, âm thanh kinh dị (hiện tượng Elsagate) | Trẻ tin tưởng vì bề ngoài giống hoạt hình bình thường; phụ huynh khó phát hiện nếu chỉ nhìn thumbnail |
| Restricted — hạn chế độ tuổi nói chung | Video không hướng tới trẻ em nhưng trẻ vẫn có thể vô tình bấm vào qua danh sách đề xuất | Phim hành động người thật, đánh nhau, tai nạn, trò chơi điện tử bạo lực, cờ bạc, nội dung 18+, ngôn từ thô tục | Phơi nhiễm tình cờ, ngoài ý muốn của người xem |

### 1.3 Khoảng cách miền dữ liệu (Domain Gap)

Do phải bao phủ đồng thời video người thật, trò chơi điện tử và hoạt hình, hệ thống đối mặt với khoảng cách miền dữ liệu. Đặc trưng thị giác của hoạt hình độc hại — bảng màu, nét vẽ, kiểu chuyển động — khác rõ rệt so với video người thật, trong khi ngoại hình của chúng lại gần như trùng khớp với hoạt hình lành mạnh. Hệ quả là hai chiều:

- Huấn luyện chỉ trên dữ liệu người thật khiến mô hình bỏ sót cảnh nguy hiểm trong hoạt hình.
- Khi đã nhìn thấy hoạt hình, mô hình dễ nhầm hoạt hình lành mạnh sang nhãn độc hại vì đặc trưng bề mặt quá giống.

Bài báo [P5] ghi nhận đúng hiện tượng thứ hai: các kiến trúc của họ nhầm một số nursery rhyme lành mạnh thành Elsagate do tương đồng về bảng màu và kiểu chuyển động.

### 1.4 Ranh giới phạm vi của phiên bản 0.3

- **Môi trường:** trình duyệt web. Ứng dụng native và ứng dụng trên TV thông minh nằm ngoài phạm vi phiên bản này.
- **Ngôn ngữ:** tiếng Anh ở giai đoạn đầu, nhằm tận dụng các bộ dữ liệu đa phương thức công khai chuẩn; tiếng Việt ở giai đoạn sau (mục 10).
- **Thể loại:** video người thật, trò chơi điện tử và hoạt hình.
- **Nhãn rủi ro:** bốn nhóm ở mục 2.3. Taxonomy không mở rộng trước khi có dữ liệu tương ứng.
- **Chính sách phản ứng:** không làm mờ tạm thời rồi cho phát tiếp với nội dung nặng (mục 6.1).

Các giới hạn kỹ thuật khác — DRM, điều khoản sử dụng nền tảng, quyền riêng tư dữ liệu gửi lên server — được theo dõi ở mục 9.

## 2. Định nghĩa bài toán

### 2.1 Đơn vị dự đoán

Bài toán được phát biểu là phân loại đa nhãn (multi-label classification) theo từng cửa sổ thời gian (window-level). Hệ thống không phân loại toàn bộ video trong một lần, cũng không dự đoán ở cấp khung hình.

- Một video được cắt thành các cửa sổ trượt, ký hiệu `W_t`.
- Mỗi cửa sổ gồm `N` khung hình cố định (ví dụ `16` khung hình $224 \times 224$ cho VideoMAE và `N_CLIP` khung hình tái sử dụng cho nhánh tĩnh), đoạn âm thanh tương ứng và khoảng transcript phủ cùng mốc thời gian. Chi tiết chọn $W \in [2\text{s}, 6\text{s}]$, `N_CLIP`, chuẩn hóa $224 \times 224$ và công cụ Benchmark tối ưu $(W, N_{\text{CLIP}})$ xem tại [01-window-size-and-frame-sampling.md](concepts/architecture/01-window-size-and-frame-sampling.md).
- Mô hình trả về vector `p = (p_violence, p_disturbing, p_nsfw, p_toxic)`, trong đó mỗi thành phần là xác suất độc lập qua hàm kích hoạt Sigmoid.
- Cửa sổ được coi là an toàn khi `p_i < τ_i` với mọi nhãn `i` đang ở trạng thái `active`.
- Video chỉ được coi là an toàn khi mọi cửa sổ đã kiểm tra đều an toàn trong phạm vi các nhãn đang phủ.

### 2.2 Ba luồng tín hiệu đầu vào

| Luồng | Nội dung | Ví dụ tín hiệu | Vai trò |
|---|---|---|---|
| Hình ảnh | Chuỗi khung hình trong cửa sổ | Bạo lực, máu me, nội dung nhạy cảm, phong cách hoạt hình | Tín hiệu chính cho ba nhãn nặng |
| Âm thanh phi ngôn ngữ | Âm thanh không phải lời thoại | Tiếng la hét, tiếng súng nổ, nhạc nền rùng rợn | Bổ trợ và xác nhận ngữ cảnh nguy hiểm |
| Lời thoại | Văn bản chuyển từ giọng nói, có dấu thời gian cấp từ | Chửi thề, ngôn từ thô tục, lời đe doạ | Nguồn duy nhất cho nhãn ngôn từ độc hại |

Chi tiết quy trình xử lý nhánh âm thanh phi ngôn ngữ ($16\text{ kHz}$ $\rightarrow$ Log-Mel Spectrogram $\rightarrow$ `1 × 768`) và tiêu chí Benchmark chọn Audio Encoder (AST, CLAP, VGGish, Whisper) xem tại [02-audio-log-mel-and-encoder-benchmark.md](concepts/architecture/02-audio-log-mel-and-encoder-benchmark.md).

### 2.3 Bốn nhãn rủi ro đầu ra

| Nhãn | Nội dung | Luồng phát hiện | Trạng thái phủ sóng | Mức phản ứng |
|---|---|---|---|---|
| Violence | Bạo lực: đánh nhau, hành hung, vũ khí, máu me | Audio-Visual | `active` | Hard Block |
| Disturbing/Horror | Kinh dị hoặc gây ám ảnh, kể cả nội dung trá hình nhắm trẻ em | Audio-Visual | `active` | Hard Block |
| NSFW/Sexual | Nội dung nhạy cảm, hướng tới người lớn | Audio-Visual | `active` | Hard Block |
| Toxic Speech | Ngôn từ độc hại, bao gồm chửi thề, miệt thị và đe doạ | Transcript | `external` | Soft Intervention khi là nhãn duy nhất |

Ba trạng thái phủ sóng:

- `active`: có dữ liệu huấn luyện và head được huấn luyện.
- `pending`: chưa có dữ liệu; không xuất xác suất, API trả `not_covered`.
- `external`: do mô hình ngoài đảm nhận, không có head huấn luyện và không có dataset huấn luyện tương ứng.

Một phân đoạn chỉ được xem là an toàn khi xác suất của mọi nhãn `active` đều nằm dưới ngưỡng kích hoạt.

### 2.4 Tách lõi AI thành hai luồng song song

Nếu gộp cả bốn nhãn vào một mô hình video, nhãn ngôn từ độc hại sẽ buộc dự án phải thu thập và gán nhãn một khối lượng lớn video có lời thoại thô tục — loại dữ liệu vừa khó chia sẻ, vừa lệch khỏi trọng tâm thị giác. Vì vậy lõi AI trên Backend API được tách thành hai luồng xử lý song song:

- **Luồng Audio-Visual (tự huấn luyện).** Kết hợp hình ảnh và âm thanh phi ngôn ngữ để dự đoán ba nhãn rủi ro nặng: Bạo lực, Kinh dị/Ám ảnh và Nội dung nhạy cảm.
- **Luồng Transcript (dùng mô hình tiền huấn luyện).** Dùng faster-whisper để nhận dạng giọng nói kèm dấu thời gian cấp từ, nối với một classifier văn bản độc hại theo ngôn ngữ để bắt nhãn Toxic Speech. Chi tiết ở mục 5.7.

Cách tách này mang lại ba lợi ích: không cần dữ liệu video gán nhãn ngôn từ độc hại, tái sử dụng được mô hình văn bản đa ngôn ngữ, và có sẵn mốc thời gian cấp từ để can thiệp cục bộ.

### 2.5 Sơ đồ kiến trúc tổng thể và luồng suy luận

![Kiến trúc hoàn chỉnh ChildSafe Audio-Visual-Transcript Online Causal](concepts/architecture/assets/fig23_complete_system_architecture.png)

*Hình 1. Kiến trúc tổng thể từ Client (Web Extension), 3 Backbones đóng băng, 4 tầng mạng Online Causal Audio-Visual đến nhánh Transcript song song và chính sách phản ứng. Bản đồ chi tiết từng tầng và bảng tra cứu tensor xem tại [00-architecture-overview.md](concepts/architecture/00-architecture-overview.md).*

## 3. Dữ liệu và chiến lược huấn luyện

### 3.1 Chiến lược ngôn ngữ

Giai đoạn đầu chốt phạm vi tiếng Anh để tận dụng các bộ dữ liệu đa phương thức công khai chuẩn. Giai đoạn sau mở rộng sang tiếng Việt, dựa vào các mô hình nhận dạng giọng nói và mô hình ngôn ngữ đa ngôn ngữ hiện đại ở luồng Transcript.

### 3.2 XD-Violence — dữ liệu nòng cốt

Tập XD-Violence [P1] gồm 4.754 video chưa cắt gọt với tổng thời lượng 217 giờ, thu thập từ nhiều nguồn như phim ảnh, hoạt hình, trò chơi điện tử và camera giám sát, kèm tín hiệu âm thanh. Đây là nguồn nòng cốt vì đáp ứng cùng lúc ba yêu cầu: đa cảnh, có âm thanh, và có nhãn yếu ở cấp video phù hợp với thiết lập học giám sát yếu.

| Thuộc tính | Giá trị |
|---|---|
| Số video | 4.754 |
| Tổng thời lượng | 217 giờ |
| Nguồn | Phim ảnh, hoạt hình, trò chơi điện tử, camera giám sát |
| Modality | Hình ảnh + âm thanh |
| Kiểu nhãn huấn luyện | Nhãn yếu ở cấp video |

### 3.3 Dữ liệu Elsagate

XD-Violence không bao phủ nhãn Disturbing theo nghĩa Elsagate, nên cần bổ sung các tập dữ liệu chuyên biệt. Hai hướng tham chiếu có sẵn trong `papers/`:

- **Disturbed YouTube for Kids [P4]** tiếp cận bài toán qua tiêu đề, thẻ, ảnh thu nhỏ và thống kê video. Cách này nhẹ và nhanh nhưng bị giới hạn ở chỗ người đăng tải có thể làm giả các đặc trưng đó; [P5] chỉ ra rằng một giải pháp chỉ dựa trên metadata có thể bị đánh lừa vì không xét nội dung khung hình.
- **Combating the Elsagate Phenomenon [P5]** xây dựng tập dữ liệu hoạt hình Elsagate và huấn luyện trực tiếp trên khung hình. Đây là tiền lệ gần nhất với nhãn Disturbing của dự án.

Việc tiếp cận, giấy phép và quy mô thực tế của các tập Elsagate là câu hỏi mở A-01.

### 3.4 Học đa thực thể giám sát yếu (MIL)

Các bộ dữ liệu quy mô lớn (*XD-Violence*, *Elsagate*, *Pornography-2k*) chỉ cung cấp nhãn yếu ở cấp độ cả video (video-level weak labels), không có nhãn gán tay theo từng giây. Khi huấn luyện, mỗi video được coi là một bag gồm $T$ cửa sổ thời gian; mô hình tính xác suất cho từng cửa sổ rồi chọn trung bình $K = \lfloor \frac{T}{q} \rfloor + 1$ cửa sổ có điểm cao nhất (**$\text{Top-}K$ MIL pooling**) để tính mất mát.

Cách gom này tránh pha loãng tín hiệu trên video dài có cảnh độc hại ngắn (so với Mean Pooling), tránh chết gradient ở epoch đầu (so với ngưỡng cứng), và đóng vai trò *Hard Negative Mining* trên video sạch ($y=0$) để giảm báo động giả. Khi suy luận trực tuyến, bước $\text{Top-}K$ được bỏ qua để chấm điểm trực tiếp từng cửa sổ. Chi tiết xem tại [06-weakly-supervised-mil-and-topk-head.md](concepts/architecture/06-weakly-supervised-mil-and-topk-head.md).

### 3.5 Khuyết thiếu luồng tín hiệu và khuyết nhãn

Khi gộp nhiều bộ dữ liệu có cấu trúc khác nhau, hai dạng khuyết thiếu xuất hiện thường xuyên:

| Tình huống | Ví dụ | Cơ chế xử lý |
|---|---|---|
| Khuyết modality | Mẫu không có âm thanh; video chỉ có hình | Modality Dropout khi huấn luyện; Zero-padding kèm cờ đánh dấu modality bị thiếu khi suy luận |
| Khuyết nhãn | Tập chỉ có nhãn bạo lực, không có nhãn Kinh dị/Ám ảnh hay Nhạy cảm | Masked Binary Cross-Entropy: bỏ qua cập nhật gradient trên nhãn không có thông tin |

Modality Dropout đóng vai trò điều chuẩn: mô hình học cách đưa ra dự đoán hợp lý khi một luồng bị thiếu, thay vì phụ thuộc tuyệt đối vào luồng đó. Masked BCE đảm bảo nhãn không được gán không bị hiểu nhầm thành nhãn âm.

Khi suy luận, chỉ đệm số 0 là chưa đủ: mô hình sẽ nhầm "không có track âm thanh" với "âm thanh im lặng". Cần thêm một kênh hoặc token đánh dấu modality bị thiếu để hai trường hợp này tách được trong biểu diễn.

### 3.6 Lệch pha thời gian & Kiến trúc 4 tầng Online Causal

Tín hiệu hình ảnh và âm thanh thường lệch pha (tiếng la hét hoặc tiếng súng có thể xuất hiện trước/sau khung hình bạo lực). Sau bước trích xuất 3 vector đóng băng (`VideoMAE 768`, `CLIP/SigLIP 768`, `AST 768`), mạng lõi tự huấn luyện hợp nhất chúng qua 4 tầng khóa nhân quả (**Online Causal**) để không nhìn trộm tương lai lúc chạy trên trình duyệt:

1. **Gộp Thị giác & Chiếu nhân quả (`Causal Conv1D` + PE):** Vì đặc trưng động và tĩnh cùng trích từ một khối 16 khung hình (đã đồng bộ sẵn), hai vector được chuẩn hóa (`LayerNorm`), nối thành luồng Visual thống nhất `T × 1536`, rồi cùng luồng Audio `T × 768` đi qua `Causal Conv1D` (đệm `0` bên trái, $k=3$, không Max Pooling) để nén về chiều ẩn $d = 256$ (chi tiết tại [05-visual-fusion-and-causal-conv1d.md](concepts/architecture/05-visual-fusion-and-causal-conv1d.md)).
2. **Hợp nhất chéo nhân quả (`Causal Cross-Modal Attention`):** Chạy 2 nhánh chú ý chéo đối xứng ($A \rightarrow V$ và $V \rightarrow A$, thay vì 6 nhánh của thiết kế 3 luồng) kèm mặt nạ $-\infty$ khóa tương lai, nối ra `T × 512` (chi tiết tại [03-cross-modal-attention.md](concepts/architecture/03-cross-modal-attention.md)).
3. **Mô hình hóa chuỗi thời gian nhân quả (`Causal Temporal`):** Tổng hợp diễn biến quá khứ $\rightarrow$ hiện tại qua `1D Causal Conv` / `Causal Transformer`.
4. **Đầu ra đa nhãn (`Linear + Sigmoid`):** Xuất `T × 3` xác suất độc lập cho *Violence*, *Disturbing/Horror* và *NSFW/Sexual*.

### 3.7 Ma trận giám sát của các nguồn dữ liệu

| Nguồn | Quy mô | Miền | Violence | Disturbing/Horror | NSFW/Sexual | Toxic | Trạng thái |
|---|---|---|---|---|---|---|---|
| XD-Violence [P1] | 4.754 video, 217 giờ | Người thật, hoạt hình, game, giám sát | `+` | `–` | `–` | `–` | `active` |
| Elsagate [P5] | 1.396 + 1.898 video, 285 giờ | Hoạt hình | `–` | `+` | `–` | `–` | `active` |
| Disturbed YouTube for Kids [P4], nhánh Disturbing | 4.797 video gán tay theo 4 lớp | YouTube thiếu nhi | `–` | `+` | `–` | `–` | `active` |
| Pornography-2k [P6] | 2.000 video, 140 giờ | Người thật | `–` | `–` | `+` | `–` | `active` |
| Mô hình văn bản độc hại ngoài | `[?]` | Văn bản | `–` | `–` | `–` | `ext` | `external` |

Ký hiệu: `+` có cả mẫu dương và mẫu âm đã xác nhận; `–` không giám sát nhãn đó nên bị mask; `ext` do mô hình ngoài đảm nhận, không huấn luyện.

Nhánh Restricted của [P4] không được dùng cho NSFW/Sexual: định nghĩa của tác giả là nội dung tương đương R và NC-17 của MPAA, bao gồm cả bạo lực và ngôn từ thô tục, không chỉ nội dung tình dục. Dùng nhánh này sẽ làm nhiễu ngữ nghĩa của nhãn.

Hiện cả ba nhãn nặng (**Violence**, **Disturbing/Horror**, **NSFW/Sexual**) đều đã có dữ liệu sẵn sàng; **Toxic Speech** chạy bằng mô hình ngoài. Quy định bảo vệ quyền dữ liệu (không đưa lên Git public) và trích dẫn tác giả xem tại [datasets-and-citations.md](datasets-and-citations.md).

### 3.8 Chiến lược giám sát đa tập dữ liệu

> Ý tưởng gốc của tác giả (2026-11-24): "mỗi tập sẽ có thế mạnh riêng, ta sẽ dùng đúng thế mạnh của tập đó cho từng nhãn, ta sẽ dùng masked binary cross-entropy loss để cập nhật gradient, đảm bảo sự cân bằng giữa các tập dữ liệu."

#### 3.8.1 Nguyên tắc

Mỗi tập dữ liệu được dùng đúng theo miền giám sát của nó: nhãn nào tập đó gán đầy đủ thì mới dùng để huấn luyện nhãn đó. Không suy diễn nhãn ngoài những gì tập đã gán.

"Thế mạnh" không phải là "tập này hay chứa nội dung X", mà là "tập này gán nhãn X cho toàn bộ mẫu, kể cả mẫu âm". Một tập thu thập theo từ khoá thường chỉ có mẫu dương và không đủ điều kiện làm nguồn giám sát nhị phân.

#### 3.8.2 Ba trạng thái của một ô nhãn

Mỗi cặp (mẫu, nhãn) có đúng một trong ba trạng thái giá trị:

| Trạng thái | Ý nghĩa | Gradient |
|---|---|---|
| `1` | Dương, đã xác nhận | Có |
| `0` | Âm, đã xác nhận | Có |
| `null` | Không biết | Không, bị mask |

Quy tắc cứng: `null` không bao giờ được hạ xuống `0`. Nếu điền `0` cho nhãn không gán, mô hình sẽ học rằng mọi video Elsagate đều không có bạo lực, và toàn bộ chiến lược mất hiệu lực.

Tập được phân thành ba nhóm:

| Nhóm | Dấu hiệu | Cách dùng |
|---|---|---|
| A | Có cả lớp dương và lớp âm cho nhãn | Masked BCE bình thường |
| B | Chỉ có mẫu dương | Chỉ tính loss trên mẫu dương; không dùng làm âm |
| C | Không gán nhãn | Mask hoàn toàn |

#### 3.8.3 Xác minh nhãn âm

Khi chưa rõ một tập có lớp âm hay không, lấy ngẫu nhiên `n` mẫu thuộc lớp "âm" dự kiến, gán tay, rồi ước lượng tỉ lệ dương bị bỏ sót bằng khoảng tin cậy Wilson. Chỉ chấp nhận tập đó ở nhóm A khi cận trên của khoảng tin cậy dưới ngưỡng cho phép (mặc định 5%). Đây là cách biến "chưa rõ" thành quyết định có bằng chứng thay vì giả định.

#### 3.8.4 Masked Binary Cross-Entropy hai cấp

Công thức chuẩn hoá theo nhãn, không theo mẫu:

```text
L = Σ_l w_l * L_l
L_l = Σ_i m_il * BCE(p_il, y_il) / max(1, Σ_i m_il)
```

Trong đó `m_il` là mặt nạ (1 nếu nhãn có thông tin), `p_il` là xác suất dự đoán, `y_il` là nhãn thật.

- Chỉ lấy trung bình trên các nhãn có ít nhất một entry hợp lệ trong batch; nhãn không có entry nào không được chiếm trọng số.
- Trọng số nhãn có chặn trên để tập nhỏ không chi phối: `w_l ∝ min(1, sqrt(N_ref / N_l))`.
- Hệ số `N_ref` và cách chọn `w_l` là quyết định thực nghiệm, cần ghi lại trong nhật ký huấn luyện.

#### 3.8.5 Bốn trục cân bằng

Cân bằng không có nghĩa là chia đều batch cho các tập. Đơn vị đo là cửa sổ, không phải video: một video dài hai giờ đóng góp hàng nghìn cửa sổ, một video mười giây chỉ đóng góp vài cửa sổ.

| Trục | Câu hỏi | Cách đo |
|---|---|---|
| Số cửa sổ mỗi tập | Tập nào chiếm phần lớn batch? | Đếm cửa sổ, không đếm video |
| Số nhãn hợp lệ mỗi mẫu | Mẫu nhiều nhãn có lấn át mẫu một nhãn? | Chuẩn hoá loss theo nhãn |
| Tỉ lệ dương/âm trong nhãn | Nhãn nào mất cân bằng nặng? | pos_rate từng nhãn, dùng pos_weight hoặc sampler |
| Số miền giám sát mỗi nhãn | Nhãn nào chỉ học từ một miền? | Đếm domain có ít nhất một mẫu dương |

Cân bằng miền phải làm trong từng nhãn, không phải trên tổng thể. Violence có cả người thật và hoạt hình, nhưng Disturbing chỉ có hoạt hình và NSFW chỉ có người thật. Cân bằng toàn cục không phá được confound của từng nhãn; phải đo riêng và đánh giá chéo miền.

#### 3.8.6 Rủi ro cần kiểm soát

- **Dataset shortcut.** Mô hình nhận ra tập qua artifact nén, watermark, intro hoặc độ phân giải thay vì nội dung. Kiểm tra bằng cách huấn luyện một bộ phân loại phụ dự đoán tên tập từ đặc trưng; nếu chính xác cao, đặc trưng đang mang thông tin miền.
- **Domain confound.** Nếu Disturbing chỉ có hoạt hình, mô hình học "hoạt hình là disturbing". Đánh giá chéo miền là bắt buộc, không chỉ đánh giá trong miền.
- **Rò rỉ giữa các split.** Trùng `video_id` hoặc gần trùng nội dung giữa train và test làm chỉ số đẹp giả tạo.
- **Lệch calibration.** Huấn luyện cân bằng nhưng validation không cân bằng sẽ làm ngưỡng `τ_i` chọn sai. Ngưỡng phải chốt trên phân bố tự nhiên của tập validation.

## 4. Thước đo đánh giá

### 4.1 Vì sao loại Accuracy và ROC-AUC

Dữ liệu thực tế mất cân bằng lớn vì nội dung lành mạnh chiếm đa số, trong khi hậu quả của việc bỏ sót cảnh độc hại (False Negative) nghiêm trọng hơn nhiều so với việc chặn nhầm (False Positive).

- **Accuracy** dễ đạt điểm cao một cách vô nghĩa: một mô hình luôn dự đoán “an toàn” vẫn đúng trên phần lớn cửa sổ.
- **ROC-AUC** có trục hoành là tỉ lệ dương tính giả. Khi số mẫu âm rất lớn, tỉ lệ này tăng rất chậm, khiến đường cong trông đẹp dù precision ở vùng ngưỡng vận hành vẫn thấp.

Cả hai chỉ số đều cho kết quả lạc quan giả tạo trong bối cảnh này.

### 4.2 Macro PR-AUC

Macro PR-AUC đo lường chất lượng phân loại qua mọi ngưỡng cắt bằng cách tập trung trực tiếp vào độ chính xác (precision) và độ phủ (recall) của các nhãn rủi ro. Phép lấy trung bình Macro giúp mỗi nhãn có trọng số ngang nhau, để nhãn hiếm như Disturbing không bị nhãn phổ biến lấn át. Chỉ các nhãn `active` được đưa vào trung bình; nhãn `pending` không có dự đoán, nhãn `external` báo cáo riêng bằng chỉ số của mô hình ngoài.

### 4.3 Macro F2-score

Macro F2-score dùng để chốt ngưỡng vận hành. Hệ số β = 2 đặt trọng số cho Recall cao hơn Precision, nhằm ép giảm tối đa False Negative nhưng vẫn giữ ràng buộc tránh báo động giả tràn lan. Như với PR-AUC, chỉ nhãn `active` tham gia phép trung bình; nhãn `external` không trộn vào macro.

```text
F_beta = (1 + beta^2) * P * R / (beta^2 * P + R),   beta = 2
```

### 4.4 Quy trình chọn ngưỡng (đề xuất)

1. Huấn luyện trên tập train; chọn mô hình theo Macro PR-AUC trên tập validation.
2. Với mỗi nhãn `active`, quét ngưỡng `τ_i` trên validation và chọn giá trị tối đa hoá F2, đồng thời giữ tỉ lệ chặn nhầm trong giới hạn đã định.
3. Báo cáo trên tập test: Macro PR-AUC, Macro F2 tại ngưỡng đã chốt, kèm precision và recall từng nhãn.
4. Kiểm tra độ ổn định của ngưỡng theo từng thể loại (người thật, hoạt hình, trò chơi điện tử), vì phân bố rủi ro giữa các thể loại khác nhau.

Bước 2 cần một ràng buộc False Positive cụ thể; giá trị này chưa được chốt và nằm ở câu hỏi mở A-02.

### 4.5 Bảng chỉ số

| Chỉ số | Dùng cho | Ghi chú |
|---|---|---|
| Macro PR-AUC | So sánh mô hình, báo cáo khoa học | Không phụ thuộc ngưỡng; chỉ trên nhãn active |
| Macro F2 (β = 2) | Chốt ngưỡng, đánh giá vận hành | Ưu tiên Recall; chỉ trên nhãn active |
| Precision, Recall từng nhãn | Chẩn đoán lỗi | Bắt buộc báo cáo kèm |
| Accuracy, ROC-AUC | Không sử dụng | Lạc quan giả tạo khi mẫu âm chiếm đa số |

## 5. Kiến trúc hệ thống và vận hành thời gian thực

### 5.0 Hai giai đoạn vận hành: Huấn luyện (Offline) và Suy luận (Online)

Nguồn video đầu vào và luồng xử lý dữ liệu tách biệt hoàn toàn giữa hai giai đoạn:

| Giai đoạn | Nguồn dữ liệu thô | Luồng xử lý cốt lõi | Trạng thái trọng số |
|---|---|---|---|
| **Huấn luyện (Offline — Colab/Kaggle)** | File `.mp4` từ tập dữ liệu nghiên cứu (*XD-Violence*, *Elsagate*, *Pornography-2k*) | Tách 2 bước: (1) Backbones đóng băng (VideoMAE, CLIP/SigLIP, AST) nén thành `.pt`/`.npy` trên ổ đĩa; (2) Huấn luyện khối Multimodal Fusion + MIL Head trên các file đặc trưng đó | Backbones đóng băng; Fusion + MIL Head cập nhật trọng số |
| **Suy luận (Online — Extension + API)** | Buffer chunks $W$ giây cắt từ YouTube qua Web Extension, gửi đón đầu $5\text{–}10\text{ giây}$ | Giải mã trên RAM thành `16 × 3 × 224 × 224` và `16 kHz` (không lưu đĩa) $\rightarrow$ đi xuyên suốt Backbones + Fusion $\rightarrow$ trả JSON về Extension kích hoạt Hard Block hoặc Blur/Beep | Toàn bộ trọng số khóa cứng |

![Hai giai đoạn vận hành Huấn luyện Offline và Suy luận Online](concepts/architecture/assets/fig16_training_vs_inference_phases.png)

### 5.1 Phân tách Client và Server

Hệ thống tách biệt thành hai thành phần theo **Hướng 2 (Thin Extension + Server-Fetch Gọn `240p`/Audio Prefetch)**: Web Extension (`BaseVideoAdapter` + `YouTubeAdapter`, hỗ trợ `/watch?v=` và `/shorts/`) chỉ gửi tín hiệu nhẹ (`source`, `video_id`, `session_id`, `timestamp_sec`, `playback_rate`, `is_ad`, `audio_lang`) — không dùng `<video>` ẩn, không chụp `<canvas>` và không upload ảnh/audio.

| Thành phần | Trách nhiệm |
|---|---|
| Web Extension (Thin Client) | Lọc URL 2 lớp (`StevenBlack/hosts` tĩnh + gọi `/api/v1/url/check`); giao diện Safe Curtain 2 ngưỡng (`8 s` cold-start / `3 s` steady-state); bắn sớm `/api/v1/video/prepare` lúc `onCommitted`; debounce Seek `350 ms`; tạm dừng/phát và giữ hàng đợi thực thi |
| Backend API | `media_fetcher.py` kéo đệm `20–30 s` (`240p` nén ~2–4 MB + PCM `16 kHz` ~960 KB) vào RAM; giải mã cuốn chiếu `16 -> 4`; chạy song song nhánh Audio-Visual + Transcript; proxy kiểm tra URL lớp 2; trả kết quả theo cửa sổ kèm trạng thái từng nhãn |

Chi tiết thiết kế Backend API xem tại [00-backend-architecture-overview.md](concepts/backend/00-backend-architecture-overview.md); ranh giới Client–Server Hướng 2 xem tại [00-client-server-boundary-and-overview.md](concepts/client/00-client-server-boundary-and-overview.md).

### 5.2 Ba tầng lọc phân cấp

Để giảm chi phí tính toán cho Server, lưu lượng duyệt web đi qua bộ lọc URL 2 lớp phía Client trước khi kích hoạt AI đa phương thức (bỏ hẳn tầng lọc từ khóa Metadata do dễ bị lách và không đáng tin cậy):

| Tầng | Đầu vào | Cơ chế | Kết quả | Chi phí |
|---|---|---|---|---|
| 1. Chặn tên miền tĩnh (Client) | URL | `StevenBlack/hosts` chọn lọc (Adult/Gambling/Malware, nén eTLD+1 `<= 30.000` rules cho `declarativeNetRequest`) | Chặn ngay ở tầng mạng trên trình duyệt | Rất thấp |
| 2. Kiểm tra tên miền trực tuyến (Client → Server) | Chỉ `hostname` (không path/query) | Background Service Worker gọi `POST /api/v1/url/check` (proxy Google Safe Browsing + long-tail blocklist + Redis Cache `6–24 h`) | Chặn tên miền nguy hiểm mới phát sinh | Thấp |
| 3. Học sâu đa phương thức (Server) | Đệm `240p` + PCM `16 kHz` kéo qua `media_fetcher.py` | Mô hình hai nhánh song song (`causal_fusion_v3` + Transcript) | Hard Block hoặc Soft Intervention | Cao; chỉ chạy trên nền tảng video hợp pháp |

Tầng 3 chỉ kích hoạt trên các nền tảng phát video hợp pháp như YouTube (`/watch?v=` và `/shorts/`), bằng cơ chế cửa sổ trượt cuốn chiếu.

### 5.3 Cơ chế cửa sổ trượt nhìn trước

Hệ thống xử lý theo cơ chế cửa sổ trượt nhìn trước (Look-ahead Sliding Window) thay vì tải toàn bộ video để phân tích một lần trước khi phát, vì bốn lý do kỹ thuật:

- **Cơ chế truyền tải streaming.** Các nền tảng video dùng giao thức Adaptive Bitrate Streaming (DASH/HLS), chia video thành hàng trăm mảnh nhỏ dài 2 đến 5 giây và chỉ tải đệm trước khoảng 15 đến 30 giây. Ép tải toàn bộ video dài hàng giờ để quét trước sẽ gây độ trễ lớn, làm hỏng trải nghiệm người dùng và lãng phí băng thông khi người xem chuyển video sớm.
- **Đặc thù video chưa cắt gọt.** Cảnh độc hại thường chỉ xuất hiện cục bộ trong vài giây giữa video. Nếu chỉ quét vài giây đầu trước khi bấm phát, các video có phần mở đầu lành mạnh sẽ vượt qua bộ lọc.
- **Giới hạn bộ nhớ phần cứng.** Các mạng học sâu xử lý không gian-thời gian nhận đầu vào là tensor có số khung hình cố định (ví dụ 16 khung hình cho mỗi cửa sổ). Đưa toàn bộ hàng chục ngàn khung hình vào một lần suy luận sẽ gây tràn bộ nhớ GPU.
- **Khả năng áp dụng cho livestream.** Với luồng phát trực tiếp, dữ liệu tương lai chưa tồn tại, nên cửa sổ trượt theo luồng đệm là phương thức duy nhất để giám sát trực tuyến.

### 5.4 Safe Start UX

Khi người dùng mở một video, Extension áp dụng quy trình khởi động an toàn:

1. Trình phát tạm dừng trong 1 đến 2 giây đầu.
2. Giữ nguyên ảnh thu nhỏ gốc và hiển thị lớp phủ giao diện gọn gàng (Loading Overlay) thông báo hệ thống đang kiểm tra độ an toàn.
3. Nếu cửa sổ đầu tiên an toàn, Extension tự động phát video và ẩn thông báo.
4. Nếu phát hiện độc hại, hệ thống chuyển thẳng sang màn hình chặn mà không để lọt khung hình nguy hiểm nào ở những giây đầu tiên.

Mục tiêu của bước 1 và 2 là tạo ra một khe thời gian đủ để cửa sổ đầu tiên được chấm điểm trước khi khung hình đầu tiên hiển thị.

### 5.5 Vòng lặp trong lúc phát

Trong quá trình phát, Extension liên tục gửi các phân đoạn buffer nằm trước thời điểm phát hiện tại 5 đến 10 giây về Backend API để dự đoán. Kết quả sau đó được ghi vào hàng đợi thực thi (Queue), gắn với mốc thời gian của cửa sổ, để kích hoạt hành động đúng lúc con trỏ phát chạm mốc đó.

Hệ quả trực tiếp: độ trễ end-to-end của một vòng gửi — nhận — quyết định phải nhỏ hơn khoảng nhìn trước. Để giữ tốc độ suy luận ổn định trên video dài hàng giờ và triệt tiêu nhiễu đơn lẻ khi bỏ $\text{Top-}K$, pipeline online áp dụng thêm ba cơ chế: **FIFO Sliding Buffer** giữ cố định $L$ cửa sổ quá khứ trên Server (đưa chi phí từ $\mathcal{O}(T^2)$ về $\mathcal{O}(L^2)$, kèm cơ chế xóa queue khi người dùng tua video), **Shared Decoding + Mini-Batching** ($B = 2\text{–}3$ cửa sổ trong buffer đón đầu; riêng giây `0s` giữ $B = 1$ cho Safe Start UX), và **Bộ lọc Hysteresis / Persistence Check** hai ngưỡng (chặn ngay ở $\tau_{\text{high}}$ hoặc cần 2 cửa sổ liên tiếp vượt $\tau_{\text{med}}$). Chi tiết xem tại [04-look-ahead-buffering.md](concepts/architecture/04-look-ahead-buffering.md) và [07-production-bottlenecks-and-runtime-optimization.md](concepts/architecture/07-production-bottlenecks-and-runtime-optimization.md).

### 5.6 Dòng thời gian xử lý một video

| Mốc | Sự kiện | Thành phần |
|---|---|---|
| `t = 0` | Người dùng mở video | Extension |
| 0 đến 1–2 giây | Tạm dừng, giữ nguyên thumbnail, hiện Loading Overlay | Extension |
| Cuối khoảng tạm dừng | Cửa sổ `W_1` được gửi và chấm điểm | Extension, Backend API |
| `W_1` an toàn | Tự động phát, ẩn overlay | Extension |
| Suốt quá trình phát | Gửi cửa sổ trước con trỏ phát 5–10 giây, ghi kết quả vào queue | Extension, Backend API |
| Cửa sổ vượt ngưỡng nhãn nặng | Hard Block trước khi thanh thời gian chạm phân đoạn vi phạm | Extension |
| Cửa sổ chỉ vượt ngưỡng ngôn từ độc hại | Tắt tiếng hoặc chèn beep, che vùng phụ đề đúng khoảng thời gian | Extension |

### 5.7 Pipeline Transcript

Nhánh Transcript không huấn luyện trên video. Nó là một pipeline gồm nhận dạng giọng nói và phân loại văn bản, chạy song song với nhánh Audio-Visual.

#### 5.7.1 Nhận dạng giọng nói

Dùng **faster-whisper**, bản triển khai Whisper trên CTranslate2, thay vì Whisper gốc. Lý do: suy luận nhanh hơn, bộ nhớ thấp hơn, và hỗ trợ `word_timestamps=True` để lấy mốc thời gian cấp từ.

- Chạy trên các cửa sổ 5–10 giây khớp với cơ chế nhìn trước ở mục 5.5.
- Đặt VAD (Voice Activity Detection) phía trước để cắt khoảng lặng và nhạc, tránh việc Whisper sinh chữ trên đoạn không có lời.
- Dùng trường `no_speech_prob` để loại segment không có lời thoại.
- Nhận diện ngôn ngữ theo từng segment, không theo cả video, để xử lý video trộn Việt–Anh.

Phiên bản và kích thước model chưa chốt; xem A-16.

#### 5.7.2 Định tuyến ngôn ngữ

Mỗi segment sau ASR được gắn nhãn ngôn ngữ:

| Ngôn ngữ | Xử lý |
|---|---|
| `en` | Đưa qua classifier tiếng Anh |
| `vi` | Đưa qua classifier tiếng Việt |
| Khác hoặc không chắc | Bỏ qua classifier, chỉ đối chiếu lexicon; không kết luận |

Bước này bắt buộc: đưa transcript tiếng Việt qua classifier tiếng Anh sẽ cho xác suất vô nghĩa.

#### 5.7.3 Classifier tiếng Anh

Dùng `s-nlp/roberta_toxicity_classifier`:

| Thuộc tính | Giá trị |
|---|---|
| Kiến trúc | RoBERTa-large |
| Ngôn ngữ | Tiếng Anh |
| Đầu ra | Nhị phân, xác suất neutral hoặc toxic |
| Huấn luyện | Ghép Jigsaw 2018, 2019, 2020, khoảng 2 triệu mẫu |
| Chỉ số công bố | AUC-ROC 0,98 và F1 0,76 trên test Jigsaw 2018 |
| Giấy phép | OpenRAIL++ |

Lưu ý miền dữ liệu: Jigsaw là bình luận mạng, còn đầu vào ở đây là lời thoại đã chuyển thành văn bản. F1 0,76 là mức khởi đầu, không phải trần; cần hiệu chỉnh ngưỡng trên dữ liệu video thật.

#### 5.7.4 Classifier tiếng Việt

`uitnlp/visobert` là **encoder nền**, kiến trúc XLM-R, huấn luyện trên văn bản mạng xã hội tiếng Việt. Bản thân nó không phải bộ phân loại độc hại. Muốn dùng phải:

1. Gắn classification head lên encoder.
2. Fine-tune trên dữ liệu độc hại tiếng Việt, dự kiến ViHSD hoặc ViCTSD của UIT.
3. Đánh giá lại trên lời thoại video, không chỉ trên văn bản mạng xã hội.

Hai ràng buộc cần ghi nhớ:

- Model card ghi ViSoBERT chỉ dùng cho mục đích nghiên cứu. Dùng trong sản phẩm thương mại cần xin phép hoặc thay encoder khác.
- Head tiếng Việt là một bước huấn luyện riêng, không nằm trong pipeline video. Nhãn vẫn giữ trạng thái `external` vì không có dataset video nào giám sát nhãn này.

#### 5.7.5 Ghép mốc thời gian để can thiệp

Classifier trả xác suất cho cả câu, không cho từng từ. Quy trình gồm ba bước:

1. Câu có xác suất vượt ngưỡng `τ_toxic` được đánh dấu.
2. Lexicon của ngôn ngữ tương ứng đối chiếu với token trong câu để tìm từ vi phạm.
3. Nếu tìm thấy, lấy mốc `start` và `end` của token từ word timestamps, nới mỗi đầu một khoảng đệm, rồi đưa vào hàng đợi thực thi. Nếu không tìm thấy, mute toàn bộ segment.

Word timestamps của faster-whisper là kết quả căn chỉnh DTW nên có sai số. Độ nới chính xác và ngưỡng `τ_toxic` cần đo trên dữ liệu thật, xem A-16.

#### 5.7.6 Tổng hợp mô hình

| Thành phần | Mô hình | Ngôn ngữ | Nhiệm vụ | Giấy phép |
|---|---|---|---|---|
| ASR | faster-whisper | Đa ngôn ngữ | Nhận dạng giọng nói, mốc từ | MIT |
| Toxic EN | `s-nlp/roberta_toxicity_classifier` | Tiếng Anh | Phân loại nhị phân | OpenRAIL++ |
| Toxic VI | `uitnlp/visobert` cộng head | Tiếng Việt | Encoder và phân loại | Chỉ nghiên cứu |

## 6. Chính sách phản ứng phân cấp

### 6.1 Vì sao không làm mờ tạm thời

Hệ thống không áp dụng việc làm mờ (blur) tạm thời vài giây rồi cho phát tiếp đối với các nội dung độc hại nặng, vì ba nguyên nhân:

- **Rò rỉ biên thời gian (Temporal Boundary Leakage).** Do huấn luyện giám sát yếu theo từng khối cửa sổ trượt, mô hình khó xác định biên độ chính xác đến từng khung hình. Sai lệch dù chỉ nửa giây lúc bật hoặc tắt lớp làm mờ cũng đủ để trẻ nhìn thấy trực tiếp hình ảnh bạo lực hoặc kinh dị.
- **Bất đồng bộ âm thanh và tác động tâm lý.** Âm thanh la hét hoặc nhạc nền rùng rợn có thể vang lên lệch pha so với hình ảnh. Việc màn hình bị che mờ đột ngột trong khi âm thanh vẫn phát, hoặc chớp tắt liên tục, dễ gây sợ hãi và kích thích trẻ tò mò tua lại đoạn bị che.
- **Bản chất nguồn phát độc hại.** Một video cố tình chèn cảnh bạo lực hoặc kinh dị vào nội dung thiếu nhi cho thấy chủ đích xấu từ người đăng tải. Cho phép phát tiếp phần còn lại tạo ra nguy cơ tiếp xúc với các đoạn độc hại khác ở phía sau.

### 6.2 Hard Block

Kích hoạt ngay khi có bất kỳ cửa sổ nào vượt ngưỡng ở ba nhóm rủi ro nghiêm trọng: Bạo lực, Kinh dị/Ám ảnh hoặc Nội dung nhạy cảm.

Hành động: Extension lập tức ngắt luồng phát, khóa video và hiển thị cảnh báo cho phụ huynh trước khi thanh thời gian chạy tới phân đoạn vi phạm.

### 6.3 Soft Intervention

Chỉ áp dụng khi phân đoạn vi phạm có duy nhất nhãn Toxic Speech, ví dụ video giải trí hoặc hướng dẫn chơi game lành mạnh nhưng người nói vô tình văng tục.

Hành động theo ba bước:

1. Câu có xác suất vượt ngưỡng được đánh dấu.
2. Lexicon của ngôn ngữ tương ứng khoanh từ vi phạm trong câu.
3. Nếu tìm thấy từ, lấy mốc `start` và `end` từ word timestamps, nới mỗi đầu một khoảng đệm, rồi tắt tiếng hoặc chèn beep và che vùng phụ đề trong đúng khoảng đó. Nếu không tìm thấy, mute toàn bộ segment.

Sau can thiệp, video tiếp tục phát bình thường. Pipeline chi tiết ở mục 5.7.

### 6.4 Ánh xạ nhãn sang hành động

| Trạng thái cửa sổ | Hành động | Phạm vi tác động |
|---|---|---|
| Không nhãn active nào vượt ngưỡng | Cho phát trong phạm vi đã phủ | Không |
| Violence, Disturbing/Horror hoặc NSFW/Sexual vượt ngưỡng | Hard Block | Toàn bộ video |
| Chỉ nhãn Ngôn từ độc hại vượt ngưỡng | Soft Intervention | Đúng khoảng thời gian chứa từ vi phạm |
| Nhãn còn `pending` | Không kết luận an toàn toàn phần | Ghi nhận khoảng trống phủ sóng |

Thứ tự ưu tiên: khi một cửa sổ vừa vượt ngưỡng nhãn nặng vừa chứa ngôn từ độc hại, Hard Block thắng. Soft Intervention chỉ có nghĩa khi ngôn từ độc hại là lý do duy nhất khiến cửa sổ bị đánh dấu.

## 7. Nhật ký quyết định thiết kế

Mỗi quyết định dưới đây giữ nguyên kết luận trong ý tưởng gốc, bổ sung bối cảnh áp dụng và điều kiện xem xét lại.

### DD-01 — Bốn đầu ra Sigmoid độc lập

- **Bối cảnh:** một cửa sổ có thể vừa bạo lực vừa chửi thề; các nhãn không loại trừ nhau.
- **Quyết định:** dùng bốn đầu ra Sigmoid độc lập thay vì softmax bốn lớp.
- **Lý do:** phản ánh đúng bản chất đồng xuất hiện của rủi ro; cho phép đặt ngưỡng riêng cho từng nhãn.
- **Đánh đổi:** mất ràng buộc tổng xác suất bằng một; cần hiệu chỉnh ngưỡng từng nhãn và theo dõi tương quan giữa các nhãn.
- **Xem xét lại khi:** taxonomy chuyển sang quan hệ loại trừ hoặc phân cấp cha — con.

### DD-02 — Tách lõi thành hai luồng

- **Bối cảnh:** cần nhãn ngôn từ độc hại nhưng thiếu video có nhãn chửi thề để huấn luyện chung.
- **Quyết định:** luồng Audio-Visual tự huấn luyện cho ba nhãn nặng; luồng Transcript dùng ASR cộng mô hình văn bản tiền huấn luyện cho nhãn còn lại.
- **Lý do:** tránh gánh nặng thu thập dữ liệu video có nhãn chửi thề; tái sử dụng mô hình văn bản đa ngôn ngữ; có word-level timestamps cho can thiệp cục bộ.
- **Đánh đổi:** hai pipeline phải đồng bộ mốc thời gian; lỗi ASR lan trực tiếp sang nhãn ngôn từ độc hại; thêm một điểm hỏng trong hệ thống.
- **Xem xét lại khi:** có bộ dữ liệu video đa nhãn đủ lớn cho cả bốn nhãn.

### DD-03 — Học giám sát yếu với MIL và Top-K pooling

- **Bối cảnh:** XD-Violence chỉ cung cấp nhãn cấp video trong tập huấn luyện.
- **Quyết định:** coi mỗi video là một bag, mỗi cửa sổ là một instance; dùng Top-K pooling để tính mất mát.
- **Lý do:** cảnh độc hại thưa; trung bình toàn bộ cửa sổ sẽ pha loãng tín hiệu của vài giây nguy hiểm.
- **Đánh đổi:** biên thời gian thô, phụ thuộc vào lựa chọn K; hệ quả trực tiếp là chính sách không làm mờ cục bộ ở DD-07.
- **Xem xét lại khi:** có nhãn mịn hơn, hoặc attention pooling cho kết quả tốt hơn trên cùng ngân sách tính toán.

### DD-04 — Hợp nhất bằng Cross-Modal Attention

- **Bối cảnh:** hình ảnh và âm thanh lệch pha; tiếng hét có thể đến trước khung hình tương ứng.
- **Quyết định:** hợp nhất hai luồng bằng chú ý chéo thay vì nối đặc trưng theo cùng chỉ số khung hình.
- **Lý do:** cho phép các luồng tự căn chỉnh và trao đổi thông tin theo chuỗi thời gian; [P2] là tham chiếu cho thiết lập chưa căn chỉnh.
- **Đánh đổi:** chi phí tính toán và bộ nhớ tăng; cần nhiều dữ liệu để học căn chỉnh.
- **Xem xét lại khi:** độ trễ vượt ngân sách nhìn trước 5–10 giây.

### DD-05 — Đánh giá bằng Macro PR-AUC và Macro F2

- **Bối cảnh:** dữ liệu mất cân bằng mạnh; False Negative nguy hiểm hơn False Positive.
- **Quyết định:** dùng Macro PR-AUC để so sánh mô hình và Macro F2 (β = 2) để chốt ngưỡng; loại Accuracy và ROC-AUC.
- **Lý do:** PR-AUC tập trung vào lớp rủi ro; F2 ép giảm False Negative trong khi vẫn ràng buộc False Positive; Macro averaging không để nhãn hiếm bị lấn át.
- **Đánh đổi:** PR-AUC phụ thuộc tỉ lệ mẫu dương, nên phải báo cáo kèm phân bố nhãn; F2 hy sinh precision.
- **Xem xét lại khi:** phân bố nhãn thay đổi lớn giữa các nền tảng hoặc giữa các ngôn ngữ.

### DD-06 — Cửa sổ trượt nhìn trước thay vì quét toàn bộ

- **Bối cảnh:** nền tảng dùng DASH/HLS, chỉ đệm trước 15–30 giây; video chưa cắt gọt; VRAM hữu hạn; livestream không có dữ liệu tương lai.
- **Quyết định:** phân tích theo cửa sổ trượt, gửi trước con trỏ phát 5–10 giây.
- **Lý do:** giữ độ trễ trong ngưỡng chấp nhận được, không lãng phí băng thông, và là cách duy nhất khả thi cho livestream.
- **Đánh đổi:** phát hiện phụ thuộc khoảng nhìn trước; cần cơ chế hàng đợi chính xác theo mốc thời gian; phụ thuộc khả năng truy cập phân đoạn của trình duyệt.
- **Xem xét lại khi:** có API chính thức cho phép truy cập luồng video ổn định hơn.

### DD-07 — Hard Block thay vì làm mờ tạm thời

- **Bối cảnh:** biên thời gian từ mô hình giám sát yếu không đủ chính xác để bật tắt lớp che.
- **Quyết định:** chặn toàn bộ video khi có cửa sổ vượt ngưỡng nhãn nặng.
- **Lý do:** tránh rò rỉ biên, tránh bất đồng bộ âm thanh, và tránh phát tiếp nội dung từ nguồn có chủ đích chèn cảnh độc hại.
- **Đánh đổi:** chặn nhầm một video lành mạnh gây mất niềm tin nhiều hơn che nhầm một đoạn ngắn.
- **Xem xét lại khi:** có nhãn thời gian mịn và độ trễ đủ thấp để che chính xác đến từng khung hình.

### DD-08 — Soft Intervention chỉ cho ngôn từ độc hại

- **Bối cảnh:** nhiều video lành mạnh có vài từ thô tục, không đáng chặn toàn bộ.
- **Quyết định:** chỉ tắt tiếng hoặc chèn beep và che phụ đề khi nhãn ngôn từ độc hại là vi phạm duy nhất.
- **Lý do:** can thiệp đúng mức, giữ trải nghiệm; word-level timestamps cho phép khoanh đúng từ.
- **Đánh đổi:** phụ thuộc chất lượng ASR và dấu thời gian; nhạc lời hoặc nhiều người nói chồng có thể làm lệch mốc.
- **Xem xét lại khi:** tỉ lệ che lệch mốc vượt ngưỡng chấp nhận trên tập đánh giá.

### DD-09 — Ba tầng lọc phân cấp

- **Bối cảnh:** chi phí GPU cao; phần lớn lưu lượng không cần đến mô hình học sâu.
- **Quyết định:** chặn theo tên miền, rồi lọc metadata, cuối cùng mới chạy mô hình đa phương thức trên nền tảng hợp pháp.
- **Lý do:** giảm tải server và thời gian phản hồi; tầng trước rẻ hơn tầng sau.
- **Đánh đổi:** blocklist cần cập nhật thường xuyên; lọc metadata có thể chặn nhầm tiêu đề giật tít.
- **Xem xét lại khi:** tỉ lệ chặn nhầm ở tầng 2 cao hơn ngưỡng cho phép.

### DD-10 — Safe Start UX

- **Bối cảnh:** cửa sổ đầu tiên cần thời gian chấm điểm, nhưng không được để lọt khung hình nguy hiểm.
- **Quyết định:** tạm dừng 1–2 giây, giữ thumbnail gốc, phủ Loading Overlay, chỉ phát khi cửa sổ đầu an toàn.
- **Lý do:** tạo khe thời gian cho suy luận mà không lộ nội dung; giữ nguyên ảnh thu nhỏ để người dùng biết video đang tải.
- **Đánh đổi:** mỗi video có thêm độ trễ cố định 1–2 giây; phụ thuộc khả năng can thiệp trình phát của trình duyệt.
- **Xem xét lại khi:** đo được rằng không thể tạm dừng đủ sớm trước khi khung hình đầu hiển thị.

### DD-11 — Cân bằng theo nhãn, không theo tập

- **Bối cảnh:** các tập khác nhau về số cửa sổ, số nhãn được gán và tỉ lệ dương/âm.
- **Quyết định:** đo và cân bằng theo nhãn trên đơn vị cửa sổ; không chia đều batch theo tập.
- **Lý do:** nhãn mới là thứ cần giám sát. Chia đều batch theo tập có thể bỏ đói một nhãn trong khi làm đầy một nhãn khác đã dư dữ liệu.
- **Đánh đổi:** sampler và logging phức tạp hơn; phải theo dõi loss và gradient theo từng nhãn thay vì chỉ loss tổng.
- **Xem xét lại khi:** một nhãn vẫn hội tụ kém dù đã cân bằng, hoặc chi phí theo dõi vượt lợi ích.

### DD-12 — Unknown không phải âm

- **Bối cảnh:** các tập chỉ gán một phần nhãn; có tập thu thập theo từ khoá nên chỉ có mẫu dương.
- **Quyết định:** dùng ba trạng thái nhãn và mask nhãn không gán; tập chỉ có mẫu dương không được dùng làm nguồn âm.
- **Lý do:** tránh dạy mô hình nhãn âm giả; masked BCE chỉ cập nhật trên thông tin thật.
- **Đánh đổi:** mất một phần tín hiệu âm; nhãn thiếu mẫu âm sẽ khó hiệu chỉnh ngưỡng hơn.
- **Xem xét lại khi:** xác minh được lớp âm của tập bằng quy trình lấy mẫu ở mục 3.8.3.

### DD-13 — Gộp Disturbing và NSFW thành một nhãn

- **Trạng thái:** đã đảo ngược ở phiên bản 0.3.0; xem DD-14.
- **Bối cảnh:** Pornography-2k chưa có quyền truy cập; chỉ XD-Violence đang mở; hai nhãn cũ đều thuộc Hard Block.
- **Quyết định:** gộp thành Disturbing/Sensitive và giữ dạng gộp lâu dài; nhãn `pending` không xuất xác suất.
- **Lý do:** giảm phụ thuộc vào một tập chưa có quyền; không làm thay đổi chính sách phản ứng vì cả hai nhóm cũ đều chặn cứng.
- **Đánh đổi:** mất khả năng phân biệt loại rủi ro trong báo cáo; nếu chỉ huấn luyện bằng dữ liệu Elsagate thì nhãn gộp không phủ nội dung khiêu dâm.
- **Xem xét lại khi:** có đủ dữ liệu cho cả hai nguồn và cần phân loại chi tiết. Đánh giá phải báo cáo tách nguồn Elsagate và NSFW để phát hiện việc chỉ học được một nửa.

### DD-14 — Quay lại bốn nhãn

- **Bối cảnh:** Pornography-2k đã có quyền truy cập; báo cáo cho phụ huynh cần phân biệt loại rủi ro; nhãn gộp ở DD-13 làm mất thông tin đó.
- **Quyết định:** tách lại Disturbing/Horror và NSFW/Sexual; không dùng nhánh Restricted của [P4] cho NSFW; giữ nguyên chính sách Hard Block cho cả ba nhãn thị giác.
- **Lý do:** hai nguồn dữ liệu đều nhị phân và đúng ngữ nghĩa; nhãn Restricted của [P4] bao gồm cả bạo lực và ngôn từ thô tục nên không thể đại diện cho nội dung tình dục.
- **Đánh đổi:** tăng confound miền vì Disturbing chỉ có hoạt hình còn NSFW chỉ có người thật; NSFW chỉ có một nguồn dữ liệu; chỉ số trong miền có thể cao hơn năng lực thật.
- **Xem xét lại khi:** PR-AUC ngoài miền thấp, hoặc cần thêm một head phụ "unsafe visual" dùng chung để chia sẻ biểu diễn giữa hai miền.

### DD-15 — Dùng faster-whisper cho ASR

- **Bối cảnh:** ASR phải chạy trong cửa sổ 5–10 giây và cần mốc thời gian cấp từ để can thiệp cục bộ.
- **Quyết định:** dùng faster-whisper (CTranslate2) thay Whisper gốc.
- **Lý do:** suy luận nhanh hơn, bộ nhớ thấp hơn, hỗ trợ `word_timestamps` và tích hợp VAD.
- **Đánh đổi:** phụ thuộc CTranslate2; chất lượng vẫn giới hạn bởi Whisper; kích thước model ảnh hưởng trực tiếp độ trễ.
- **Xem xét lại khi:** benchmark cho thấy không kịp cửa sổ nhìn trước, hoặc cần streaming thật thay vì xử lý theo chunk.

### DD-16 — Mute hybrid: classifier cấp câu cộng lexicon

- **Bối cảnh:** classifier trả nhãn cho cả câu, không cho từng từ; lexicon chỉ phủ được chửi thề, không phủ hate speech.
- **Quyết định:** dùng classifier để gắn cờ câu, lexicon để khoanh từ, và mute toàn bộ segment khi lexicon không khớp.
- **Lý do:** giữ được độ chính xác khi nhận ra từ cụ thể, không bỏ sót khi không nhận ra.
- **Đánh đổi:** phải bảo trì lexicon theo từng ngôn ngữ; fallback che nhiều hơn mức cần thiết.
- **Xem xét lại khi:** có bộ phân loại cấp token đủ tin cậy để thay thế lexicon.

### DD-17 — Gộp nội bộ Thị giác thành 2 luồng và khóa Causal Conv1D toàn tuyến

- **Bối cảnh:** có 3 vector đầu vào (`VideoMAE`, `CLIP/SigLIP`, `AST`); cần vừa hợp nhất đa phương thức vừa chạy trực tuyến từ giây `0s` mà không rò rỉ tương lai.
- **Quyết định:** chuẩn hóa (`LayerNorm`) và nối hai đặc trưng thị giác (cùng trích từ 16 khung hình) thành luồng Visual `1536` trước khi qua `Causal Conv1D` (đệm trái, không Max Pooling), giữ đúng 2 khối chú ý chéo $A \leftrightarrow V$ thay vì 6 khối của kiến trúc 3 luồng.
- **Lý do:** tránh phình tham số và độ trễ gấp $3\times$ cho cặp động–tĩnh vốn đã đồng bộ; đồng bộ điều kiện giữa Offline Training và Online Inference ngay tại $T = 1$.
- **Đánh đổi:** phụ thuộc chất lượng căn chỉnh thang đo của `LayerNorm` trước khi nối; không nhìn trước được ngữ cảnh tương lai nên có thể giảm nhẹ trần chính xác so với mô hình offline.
- **Xem xét lại khi:** các backbone thị giác tách rời số khung hình đầu vào không đồng bộ, hoặc triển khai chế độ quét offline toàn file.

### DD-18 — FIFO Sliding Buffer cố định L, Mini-Batching và Hysteresis Check khi chạy Online

- **Bối cảnh:** chuỗi lịch sử $T$ tăng dài gây bùng nổ $\mathcal{O}(T^2)$; 3 backbone đóng băng có độ trễ suy luận lớn; bỏ $\text{Top-}K$ lúc chạy thật dễ gây báo động giả do gai nhiễu chuyển cảnh đơn lẻ.
- **Quyết định:** Extension gửi 1 cửa sổ/lượt (hoặc gom lô $B = 2\text{–}3$ trên vùng Look-ahead, giữ $B=1$ ở giây `0s`); Server dùng Shared Decoding và FIFO Sliding Buffer độ dài cố định $L$ (flush khi user Seek); hậu xử lý qua Calibration và bộ lọc Hysteresis hai ngưỡng ($\tau_{\text{med}}$, $\tau_{\text{high}}$).
- **Lý do:** cố định độ phức tạp $\mathcal{O}(L^2)$, giảm $2\text{–}3\times$ chi phí mạng/GPU và triệt tiêu nhiễu đơn lẻ mà vẫn đảm bảo chặn trước Playhead.
- **Đánh đổi:** cần quản lý trạng thái phiên (`video_id`) và sự kiện `Seek` trên Server; phải hiệu chỉnh Calibration và hai ngưỡng Hysteresis trên tập validation.
- **Xem xét lại khi:** chuyển sang mô hình nhẹ hơn đủ chạy hoàn toàn phía trình duyệt (WebGPU) không cần giữ session trên Server.

## 8. Truy vết tài liệu

Sáu bài báo dưới đây có trong `papers/`. Thông tin thư mục lấy từ trang đầu của từng PDF; riêng [P5] xác nhận mã arXiv trong file.

| ID | Tài liệu | Nội dung sử dụng | Mục liên quan |
|---|---|---|---|
| [P1] | Wu et al., *Not Only Look, But Also Listen: Learning Multimodal Violence Detection under Weak Supervision*, ECCV 2020 — `papers/Not Only Look, But Also Listen - Learning Multimodal Violence Detection under Weak Supervision.pdf` | Tập XD-Violence (4.754 video, 217 giờ, có âm thanh); thiết lập học giám sát yếu ở cấp video; giao thức đánh giá | 3.2, 3.4, 4 |
| [P2] | Tsai et al., *Multimodal Transformer for Unaligned Multimodal Language Sequences*, ACL 2019 — `papers/Multimodal Transformer for Unaligned Multimodal Language Sequences (MulT).pdf` | Hợp nhất chuỗi đa phương thức chưa căn chỉnh; cơ chế chú ý chéo | 3.6, DD-04 |
| [P3] | Tong et al., *VideoMAE: Masked Autoencoders are Data-Efficient Learners for Self-Supervised Video Pre-Training*, NeurIPS 2022 — `papers/VideoMAE - Masked Autoencoders are Data-Efficient Learners for Self-Supervised Video Pre-Training.pdf` | Ứng viên backbone video huấn luyện tiết kiệm dữ liệu; tiền huấn luyện tự giám sát | 3.4, 5.3 |
| [P4] | Papadamou et al., *Disturbed YouTube for Kids: Characterizing and Detecting Inappropriate Videos Targeting Young Children*, ICWSM 2020 — `papers/Disturbed YouTube for Kids Characterizing and Detecting Inappropriate Videos Targeting Young Children.pdf` | 5K video gán tay theo 4 lớp Suitable, Disturbing, Restricted, Irrelevant; chỉ dùng nhánh Disturbing cho nhãn Disturbing/Horror | 1.2, 3.3 |
| [P5] | Ishikawa, Bollis, Ávila, *Combating the Elsagate Phenomenon: Deep Learning Architectures for Disturbing Cartoons*, arXiv:1904.08910, 2019 — `papers/A Deep Learning Approach to Detect Inappropriate Content in Kids' Videos.pdf` | Tập Elsagate 285 giờ gồm 1.396 video Elsagate và 1.898 video không nhạy cảm; phân loại trực tiếp trên khung hình; bằng chứng về nhầm lẫn do tương đồng bảng màu và chuyển động | 1.3, 3.3 |
| [P6] | Moreira, Ávila et al., *Pornography classification: The hidden clues in video space–time*, venue và năm `[?]` — `papers/pornography-classification-the-hidden-clues-in-video-space--time.pdf` | Đặc trưng không gian–thời gian cho phân loại khiêu dâm; tập Pornography-2k gồm 2.000 video, 140 giờ, trong đó 99,5 giờ khiêu dâm và 40,5 giờ không khiêu dâm; nguồn cho nhãn NSFW/Sexual | 3.7, DD-14, A-01 |

Ghi chú: ý tưởng gốc không chỉ định [P3] làm backbone; đây là tham chiếu kỹ thuật có sẵn trong workspace, cần chốt ở giai đoạn thực nghiệm. [P4] chỉ dùng nhánh Disturbing; nhánh Restricted không dùng cho huấn luyện vì ngữ nghĩa R/NC-17 bao gồm cả bạo lực và ngôn từ thô tục.

## 9. Giả định và câu hỏi mở

| ID | Nội dung | Ảnh hưởng | Hướng xử lý |
|---|---|---|---|
| A-01 | Elsagate [P5] và ground truth của [P4] đã sẵn sàng chưa? | Disturbing/Horror vẫn `pending` nếu chưa có quyền | Theo dõi email xin quyền; xác minh ground truth [P4] đã công bố; ghi lại điều kiện cấp phép |
| A-02 | Ngưỡng `τ_i` và ràng buộc False Positive cụ thể là bao nhiêu? | Quyết định tỉ lệ chặn nhầm và độ nhạy | Hiệu chỉnh trên validation, báo cáo theo từng thể loại |
| A-03 | Tạm dừng 1–2 giây có thắng được race với autoplay của trình phát? | Safe Start có thể không kịp che khung hình đầu | Đo trên Chrome và YouTube; phương án dự phòng là phủ lớp che ngay từ khung đầu |
| A-04 | Trích phân đoạn qua MSE/DASH có vướng DRM (EME/Widevine)? | Không lấy được khung hình từ nội dung được bảo vệ | Khảo sát giới hạn kỹ thuật; giới hạn phạm vi ở nội dung không DRM |
| A-05 | Throughput GPU và chi phí trên mỗi giờ video? | Tính khả thi kinh tế của backend | Dùng công cụ Benchmark (Macro PR-AUC và hệ số tải $T_{\text{total}}/W$) để tìm cặp $(W, N_{\text{CLIP}})$ tối ưu với 16 khung hình mỗi cửa sổ |
| A-06 | Phân biệt bạo lực trong trò chơi điện tử với bạo lực người thật? | Nhãn Violence có thể quá rộng | Bổ sung nhãn con hoặc dùng metadata thể loại làm ngữ cảnh |
| A-07 | Phụ đề là track có sẵn hay ghi cứng vào hình? | Soft Intervention cần che đúng vùng phụ đề | Ưu tiên track phụ đề; dùng OCR khi phụ đề ghi cứng |
| A-08 | Đánh giá window-level thế nào khi huấn luyện chỉ có nhãn cấp video? | Không đo được F2 theo cửa sổ nếu thiếu ground truth thời gian | Dùng tập test có mốc thời gian; báo cáo song song chỉ số cấp video |
| A-09 | Cơ chế cho phụ huynh ghi đè và chống trẻ tự tắt extension? | Hiệu lực thực tế của sản phẩm | Thiết kế sau khi có MVP |
| A-10 | Có lưu frame hoặc audio gửi lên server không? | Tuân thủ quyền riêng tư và niềm tin người dùng | Mặc định không lưu; chỉ ghi log ẩn danh |
| A-11 | Từng tập đã có nhãn âm tường minh cho nhãn nó phụ trách chưa? | Quyết định tập thuộc nhóm A hay B trong mục 3.8, tức có được dùng masked BCE đầy đủ hay không | Lấy mẫu ngẫu nhiên lớp âm dự kiến, gán tay, ước lượng bằng khoảng tin cậy Wilson |
| A-12 | Ngưỡng cân bằng cụ thể là bao nhiêu: số cửa sổ dương tối thiểu mỗi nhãn, tỉ lệ gradient tối đa mỗi tập? | Ảnh hưởng trực tiếp tới việc một nhãn có được học đủ hay không | Chốt sau khi có manifest thật và chạy audit |
| A-13 | Kiểm soát dataset shortcut bằng cách nào và ở ngưỡng nào? | Mô hình có thể học đặc trưng của tập thay vì nội dung | Huấn luyện bộ phân loại phụ dự đoán tên tập; đánh giá chéo miền |
| A-14 | Disturbing chỉ có hoạt hình, NSFW chỉ có người thật; mô hình có thể học phong cách thay vì nội dung? | PR-AUC trong miền cao nhưng năng lực ngoài miền thấp | Đánh giá chéo miền, thêm domain tag, hoặc head phụ `unsafe visual` dùng chung |
| A-15 | ViHSD hoặc ViCTSD có giấy phép cho fine-tune và dùng trong sản phẩm không, trong khi ViSoBERT chỉ cho nghiên cứu? | Phase 2 tiếng Việt có thể bị chặn về pháp lý | Xin phép nhóm UIT, hoặc thay bằng encoder có giấy phép thương mại |
| A-16 | ASR và classifier có kịp trong cửa sổ nhìn trước 5–10 giây? Chọn `large-v3`, `distil-large-v3` hay `medium`? | Nếu không kịp, phải tăng khoảng nhìn trước hoặc giảm kích thước model | Benchmark với int8, đo độ trễ p95 trên GPU mục tiêu |
| A-17 | Kích thước cửa sổ ngữ cảnh trượt $L$ tối ưu là bao nhiêu (`4`, `8`, `16` hay `32`)? | Ảnh hưởng đồng thời khả năng bắt lệch pha Audio–Visual và độ trễ GPU | Chạy Ablation trên tập test XD-Violence với $L \in \{4, 8, 16, 32\}$, chọn điểm bão hòa Macro PR-AUC |
| A-18 | Bộ tham số Calibration và cặp ngưỡng Hysteresis ($\tau_{\text{med}}, \tau_{\text{high}}$) tối ưu trên từng nhãn? | Quyết định mức giảm gai nhiễu đơn lẻ so với độ trễ phản ứng Hard Block | Chỉnh Temperature Scaling và quét cặp ngưỡng trên validation không cân bằng |

## 10. Roadmap

Đây là đề xuất thứ tự thực hiện mức nghiên cứu, không phải cam kết trong ý tưởng gốc. Lộ trình triển khai kỹ thuật chi tiết (`Goals`, `Non-Goals`, `ADR-001`–`ADR-010`, checklist `Phase 0`–`Phase 5`, `Verification Gates` và `Rollback`) xem tại [implementation-roadmap.md](./implementation-roadmap.md).

| Giai đoạn | Mục tiêu | Đầu ra | Phụ thuộc |
|---|---|---|---|
| 0 | Chốt phạm vi, xin quyền dữ liệu, dựng baseline | Danh sách tập khả dụng; baseline MIL trên XD-Violence | A-01 |
| 1 | Huấn luyện song song Violence và NSFW/Sexual | Mô hình và Macro PR-AUC, Macro F2 cho hai nhãn trên XD-Violence và Pornography-2k | Giai đoạn 0 |
| 2 | Hoàn thiện luồng Transcript | ASR có mốc từ, bộ phân loại văn bản độc hại, cơ chế đồng bộ mốc | Giai đoạn 1 |
| 3 | Backend API và Extension MVP | Ba tầng lọc, Safe Start, hàng đợi, Hard Block | Giai đoạn 1, 2 |
| 4 | Kích hoạt Disturbing/Horror bằng Elsagate và [P4] | Nhãn chuyển sang `active`; báo cáo tách nguồn và đánh giá chéo miền | Giai đoạn 3, A-01 |
| 5 | Mở rộng tiếng Việt | ASR tiếng Việt và mô hình văn bản tiếng Việt | Giai đoạn 2, 4 |

## 11. Glossary

| Thuật ngữ | Định nghĩa |
|---|---|
| Adaptive Bitrate Streaming (DASH/HLS) | Cách truyền video chia thành nhiều phân đoạn nhỏ; trình phát chọn bitrate và tải đệm trước theo băng thông |
| Annotation mask | Mặt nạ đánh dấu nhãn có thông tin; nhãn bị mask không đóng góp gradient |
| Bag / Instance | Trong MIL, bag là một video, instance là một cửa sổ thời gian bên trong video |
| Causal Conv1D | Tích chập 1D trượt dọc trục thời gian với đệm `0` chỉ ở bên trái (Left Causal Padding), chặn nhìn trộm tương lai |
| Cross-Modal Attention | Cơ chế chú ý cho phép một modality truy vấn thông tin từ modality khác, dùng để căn chỉnh chuỗi lệch pha |
| Dataset shortcut | Mô hình học đặc trưng nhận dạng tập dữ liệu thay vì học nội dung |
| Domain Gap | Khác biệt phân bố dữ liệu giữa các miền, ở đây là người thật, trò chơi điện tử và hoạt hình |
| Domain balance | Cân bằng số mẫu giữa các miền trong từng nhãn, nhằm chặn đường tắt học phong cách đồ hoạ thay vì nội dung |
| Effective supervision | Lượng tín hiệu giám sát thực sự đi vào gradient của một nhãn, tính trên số cửa sổ hợp lệ |
| Elsagate | Hiện tượng video dùng nhân vật hoạt hình quen thuộc nhưng lồng ghép nội dung rùng rợn hoặc phản cảm, nhắm vào trẻ nhỏ |
| External label | Nhãn do mô hình ngoài đảm nhận, không có head huấn luyện và không có dataset huấn luyện tương ứng |
| False Negative (FN) | Bỏ sót nội dung độc hại; hậu quả nghiêm trọng hơn trong bài toán này |
| False Positive (FP) | Chặn nhầm nội dung lành mạnh |
| F2-score | Trung bình điều hoà của precision và recall với β = 2, ưu tiên recall |
| Faster-whisper | Bản triển khai Whisper trên CTranslate2, hỗ trợ word timestamps và chạy nhanh hơn bản gốc |
| Hard Block | Chặn toàn bộ video khi phát hiện nhãn rủi ro nặng |
| Hard Negative Mining | Cơ chế ép các cửa sổ sạch có điểm giả cao nhất (như chơi thể thao mạnh) về `0` khi chạy $\text{Top-}K$ trên video âm ($y=0$) |
| Hysteresis / Persistence Check | Bộ lọc hậu xử lý hai ngưỡng khi chạy online: chặn ngay ở ngưỡng cao $\tau_{\text{high}}$, hoặc yêu cầu 2 cửa sổ liên tiếp vượt $\tau_{\text{med}}$ |
| Label status | Trạng thái phủ sóng `active`, `pending` hoặc `external` của một nhãn |
| Look-ahead Sliding Window | Cửa sổ trượt được gửi đi trước con trỏ phát một khoảng, để kết quả có sẵn trước khi nội dung tới màn hình |
| Macro averaging | Lấy trung bình chỉ số trên từng nhãn với trọng số bằng nhau, không phụ thuộc tần suất nhãn |
| Masked Binary Cross-Entropy | BCE có mặt nạ, bỏ qua các nhãn không có thông tin khi cập nhật gradient |
| Missing-modality indicator | Cờ hoặc token đánh dấu luồng tín hiệu bị thiếu, để mô hình phân biệt với tín hiệu im lặng |
| MIL (Multiple Instance Learning) | Học trên tập hợp các instance khi chỉ có nhãn ở cấp tập hợp |
| Modality Dropout | Kỹ thuật tắt ngẫu nhiên một modality khi huấn luyện để tăng khả năng chịu khuyết thiếu |
| Modality Asynchrony | Hiện tượng các modality không khớp mốc thời gian chính xác |
| Multi-label classification | Bài toán gán nhiều nhãn cho cùng một mẫu, các nhãn không loại trừ nhau |
| not_covered | Trạng thái API trả về khi một nhãn chưa có dữ liệu huấn luyện, thay cho xác suất |
| NSFW | Nội dung không phù hợp nơi công sở, ở đây chỉ nội dung nhạy cảm hoặc hướng tới người lớn |
| PR-AUC | Diện tích dưới đường cong precision–recall, tập trung vào lớp dương |
| Safe Start UX | Quy trình tạm dừng ngắn lúc mở video để chấm điểm cửa sổ đầu trước khi phát |
| Sigmoid | Hàm kích hoạt đưa từng logit về khoảng (0, 1) một cách độc lập |
| Sliding Context Buffer ($L$) | Hàng đợi trượt FIFO trên Server giữ cố định $L$ cửa sổ gần nhất $[t-L+1 \dots t]$ để giữ độ phức tạp $\mathcal{O}(L^2)$ |
| Soft Intervention | Can thiệp cục bộ: tắt tiếng hoặc chèn beep và che phụ đề trong khoảng thời gian vi phạm |
| Top-K pooling | Lấy trung bình K cửa sổ có điểm cao nhất trong một video để tính mất mát |
| Transcript | Văn bản chuyển từ lời thoại, kèm dấu thời gian |
| Untrimmed video | Video chưa cắt gọt, có thể dài hàng giờ và chứa nhiều cảnh rời rạc |
| VAD | Voice Activity Detection, phát hiện đoạn có lời nói để cắt khoảng lặng trước khi đưa vào ASR |
| ViSoBERT | Encoder XLM-R tiền huấn luyện trên văn bản mạng xã hội tiếng Việt; cần gắn head để phân loại |
| Weak label | Nhãn chỉ có ở cấp video, không có ở cấp giây hoặc khung hình |
| Word-level timestamp | Mốc thời gian bắt đầu và kết thúc của từng từ trong bản chuyển lời thoại; với Whisper là kết quả căn chỉnh DTW nên có sai số |
| Zero-padding | Điền giá trị 0 vào luồng tín hiệu bị thiếu để giữ kích thước tensor |

## Phụ lục A. Nguyên văn ý tưởng gốc

Khối dưới đây giữ nguyên văn nội dung tác giả cung cấp, không chỉnh sửa câu chữ, để đối chiếu với bản biên tập ở thân tài liệu. Bản gốc dùng bốn nhãn; thân tài liệu 0.3.0 cũng dùng bốn nhãn nhưng khác nguồn dữ liệu và trạng thái phủ sóng, xem DD-14.

```markdown
# Đặc tả bài toán và kiến trúc hệ thống phát hiện nội dung video không an toàn cho trẻ em

## 1. Phạm vi và mục tiêu bài toán

Hệ thống phát hiện và ngăn chặn các video không an toàn cho trẻ em trên trình duyệt web (YouTube và các nền tảng phát video trực tuyến khác) theo thời gian thực. Phạm vi bài toán bao phủ hai nhóm nội dung độc hại chính:

* Nội dung trá hình nhắm vào trẻ em (Disturbing, tiêu biểu là hiện tượng Elsagate): các video sử dụng nhân vật hoạt hình quen thuộc, tiêu đề và ảnh thu nhỏ lành mạnh nhằm đánh lừa trẻ nhỏ và phụ huynh, nhưng bên trong lồng ghép cảnh bạo lực, máu me, tiêm chích, tình huống phản cảm hoặc âm thanh kinh dị.


* Nội dung hạn chế độ tuổi nói chung (Restricted): các video không hướng tới trẻ em như phim hành động người thật, đánh nhau, tai nạn, trò chơi điện tử bạo lực, cờ bạc, nội dung 18+ hoặc ngôn từ thô tục mà trẻ em vẫn có thể vô tình bấm vào qua danh sách đề xuất.



Do bao phủ đồng thời nhiều thể loại video (người thật, trò chơi điện tử và hoạt hình), hệ thống cần giải quyết khoảng cách miền dữ liệu (Domain Gap). Đặc trưng thị giác của hoạt hình độc hại về bảng màu, nét vẽ và chuyển động khác biệt rõ rệt so với video người thật, trong khi ngoại hình lại gần giống hoạt hình lành mạnh. Nếu chỉ huấn luyện trên dữ liệu người thật, mô hình dễ bỏ sót các cảnh nguy hiểm trong hoạt hình.

## 2. Định nghĩa đầu vào, đầu ra và cấu trúc hai luồng song song

Hệ thống giải quyết bài toán phân loại đa nhãn (Multi-label Classification) theo từng cửa sổ thời gian (Window-level). Đầu vào gồm ba luồng tín hiệu: hình ảnh (Video frames), âm thanh phi ngôn ngữ (Audio, như tiếng la hét, súng nổ, nhạc nền rùng rợn) và lời thoại chuyển từ giọng nói (Transcript).

Đầu ra dự đoán xác suất độc lập qua hàm kích hoạt Sigmoid cho 4 nhóm rủi ro: Bạo lực (Violence), Kinh dị hoặc gây ám ảnh (Disturbing/Horror), Nội dung nhạy cảm (NSFW/Sexual) và Ngôn từ độc hại hoặc chửi thề (Toxic Speech/Profanity). Một phân đoạn chỉ được xem là an toàn khi xác suất của cả 4 nhãn rủi ro đều nằm dưới ngưỡng kích hoạt.

Để tránh gánh nặng thu thập dữ liệu video có sẵn nhãn chửi thề để huấn luyện chung, lõi AI trên Backend API được tách thành hai luồng xử lý song song:

* Luồng Audio-Visual (tự huấn luyện): kết hợp hình ảnh và âm thanh phi ngôn ngữ để dự đoán 3 nhãn rủi ro nặng gồm Bạo lực, Kinh dị/Ám ảnh và Nội dung nhạy cảm.
* Luồng Transcript (sử dụng mô hình tiền huấn luyện): dùng mô hình nhận dạng giọng nói (Speech-to-Text) có xuất dấu thời gian cấp độ từ (Word-level Timestamps), nối trực tiếp với một mô hình phân loại văn bản độc hại đa ngôn ngữ chạy song song để bắt nhãn Ngôn từ độc hại/Chửi thề.

## 3. Chiến lược dữ liệu, giám sát yếu và thước đo đánh giá

Ở giai đoạn đầu, hệ thống chốt phạm vi ngôn ngữ tiếng Anh để tận dụng các bộ dữ liệu đa phương thức công khai chuẩn. Tập dữ liệu XD-Violence (gồm 4.754 video chưa cắt gọt với tổng thời lượng 217 giờ, thu thập từ nhiều nguồn như phim ảnh, hoạt hình, trò chơi điện tử và camera giám sát kèm tín hiệu âm thanh) đóng vai trò dữ liệu nòng cốt, kết hợp với các tập dữ liệu về nội dung Elsagate. Giai đoạn sau sẽ mở rộng sang tiếng Việt nhờ các mô hình nhận dạng giọng nói và mô hình ngôn ngữ đa ngôn ngữ hiện đại ở luồng Transcript.

Khi xử lý và gộp nhiều nguồn dữ liệu thực tế, mô hình phải giải quyết ba vấn đề kỹ thuật:

* Học đa thực thể giám sát yếu (Weakly-Supervised Multiple Instance Learning, MIL): các bộ dữ liệu quy mô lớn như XD-Violence chỉ cung cấp nhãn ở cấp độ cả video (video-level weak labels) trong tập huấn luyện, không có nhãn gán tay cho từng giây. Khi huấn luyện, mỗi video được coi là một tập hợp các cửa sổ thời gian; mô hình tính điểm rủi ro cho từng cửa sổ và lấy trung bình các cửa sổ có điểm kích hoạt cao nhất (Top-K pooling) để tính hàm mất mát đối chiếu với nhãn tổng của video.


* Khuyết thiếu luồng tín hiệu và khuyết nhãn: khi kết hợp nhiều bộ dữ liệu có cấu trúc khác nhau (ví dụ một tập chỉ có nhãn bạo lực mà không có nhãn nội dung nhạy cảm, hoặc một số mẫu thiếu âm thanh), quá trình huấn luyện áp dụng Modality Dropout hoặc Zero-padding cho luồng bị thiếu, kèm hàm mất mát có mặt nạ (Masked Binary Cross-Entropy Loss) để bỏ qua việc cập nhật gradient trên các nhãn không có thông tin.
* Lệch pha thời gian (Modality Asynchrony): tín hiệu hình ảnh và âm thanh thường không diễn ra đồng thời từng mili-giây. Khối hợp nhất sử dụng cơ chế chú ý chéo (Cross-Modal Attention) để các luồng tự căn chỉnh và trao đổi thông tin qua lại theo chuỗi thời gian.

Về thước đo đánh giá, dữ liệu thực tế mất cân bằng lớn do nội dung lành mạnh chiếm đa số, trong khi hậu quả của việc bỏ sót cảnh độc hại (False Negative) nghiêm trọng hơn nhiều so với việc chặn nhầm (False Positive). Hệ thống không dùng Accuracy hoặc ROC-AUC vì các chỉ số này dễ cho kết quả lạc quan giả tạo khi số lượng mẫu an toàn (True Negative) quá lớn. Thay vào đó, quá trình đánh giá và chọn ngưỡng dựa trên hai chỉ số:

* Macro PR-AUC: đo lường chất lượng phân loại qua mọi ngưỡng cắt bằng cách tập trung trực tiếp vào độ chính xác và độ phủ của các nhãn rủi ro.


* Macro F2-score: chốt ngưỡng vận hành với hệ số $\beta = 2$, đặt trọng số cho Recall cao hơn Precision để ép giảm tối đa False Negative nhưng vẫn giữ ràng buộc tránh báo động giả tràn lan. Phép tính trung bình Macro giúp các nhãn rủi ro hiếm gặp có trọng số ngang bằng với nhãn phổ biến.

## 4. Kiến trúc hệ thống và luồng vận hành thời gian thực

Hệ thống tách biệt thành Web Extension (Client) xử lý giao diện trên trình duyệt và Backend API (Server) chạy các mô hình học sâu trên GPU. Để giảm chi phí tính toán cho Server, lưu lượng duyệt web đi qua ba tầng lọc phân cấp:

1. Tầng chặn tên miền (Domain Blocklist): đối chiếu URL với các danh sách tên miền đen mã nguồn mở để chặn lập tức các trang web người lớn hoặc mã độc ngay ở tầng mạng.
2. Tầng lọc siêu dữ liệu (Heuristic và Metadata Filter): quét nhanh thẻ tiêu đề, mô tả và từ khóa trên các trang web chưa có trong danh sách đen.
3. Tầng học sâu đa phương thức: chỉ kích hoạt trên các nền tảng phát video hợp pháp (như YouTube) bằng cơ chế cửa sổ trượt cuốn chiếu.

Hệ thống xử lý theo cơ chế cửa sổ trượt nhìn trước (Look-ahead Sliding Window) thay vì tải toàn bộ video để phân tích một lần trước khi phát vì bốn lý do kỹ thuật:

* Cơ chế truyền tải Streaming: các nền tảng video dùng giao thức Adaptive Bitrate Streaming (DASH/HLS), chia video thành hàng trăm mảnh nhỏ dài 2 đến 5 giây và chỉ tải đệm trước khoảng 15 đến 30 giây. Ép tải toàn bộ video dài hàng giờ để quét trước sẽ gây độ trễ lớn, làm hỏng trải nghiệm người dùng và lãng phí băng thông khi người xem chuyển video sớm.
* Đặc thù video chưa cắt gọt (Untrimmed Videos): cảnh độc hại thường chỉ xuất hiện cục bộ trong vài giây giữa video. Nếu chỉ quét vài giây đầu trước khi bấm phát, các video có phần mở đầu lành mạnh sẽ vượt qua bộ lọc.


* Giới hạn bộ nhớ phần cứng (VRAM): các mạng học sâu xử lý không-thời gian nhận đầu vào là tensor có số khung hình cố định (ví dụ 16 khung hình cho mỗi cửa sổ). Đưa toàn bộ hàng chục ngàn khung hình vào một lần suy luận sẽ gây tràn bộ nhớ GPU.


* Khả năng áp dụng cho Livestream: với các luồng phát trực tiếp, dữ liệu tương lai chưa tồn tại nên cửa sổ trượt theo luồng đệm là phương thức duy nhất để giám sát trực tuyến.

Khi người dùng mở một video, Extension áp dụng quy trình khởi động an toàn (Safe Start UX). Trình phát video tạm dừng (Pause) trong 1 đến 2 giây đầu, giữ nguyên ảnh thu nhỏ (Thumbnail) gốc và hiển thị một lớp phủ giao diện gọn gàng (Loading Overlay) với thông báo hệ thống đang kiểm tra độ an toàn. Nếu cửa sổ đầu tiên an toàn, Extension tự động phát video và ẩn thông báo. Nếu phát hiện độc hại, hệ thống chuyển thẳng sang màn hình chặn mà không để lọt khung hình nguy hiểm nào ở những giây đầu tiên. Trong quá trình phát, Extension liên tục gửi các phân đoạn buffer đi trước thời điểm phát hiện tại 5 đến 10 giây về Backend API để dự đoán, sau đó ghi kết quả vào hàng đợi thực thi (Queue) để kích hoạt hành động đúng mốc thời gian.

## 5. Chính sách phản ứng phân cấp theo mức độ rủi ro

Hệ thống không áp dụng việc làm mờ (Blur) tạm thời vài giây rồi cho phát tiếp đối với các nội dung độc hại nặng vì ba nguyên nhân:

* Rò rỉ biên thời gian (Temporal Boundary Leakage): do huấn luyện giám sát yếu theo từng khối cửa sổ trượt, mô hình khó xác định biên độ chính xác đến từng khung hình. Sai lệch dù chỉ nửa giây lúc bật hoặc tắt lớp làm mờ cũng đủ để trẻ nhìn thấy trực tiếp hình ảnh bạo lực hoặc kinh dị.


* Bất đồng bộ âm thanh và tác động tâm lý: âm thanh la hét hoặc nhạc nền rùng rợn có thể vang lên lệch pha so với hình ảnh. Việc màn hình bị che mờ đột ngột trong khi âm thanh vẫn phát hoặc chớp tắt liên tục dễ gây sợ hãi và kích thích trẻ tò mò tua lại đoạn bị che.


* Bản chất nguồn phát độc hại: một video cố tình chèn cảnh bạo lực hoặc kinh dị vào nội dung thiếu nhi cho thấy chủ đích xấu từ người đăng tải. Cho phép phát tiếp phần còn lại tạo ra nguy cơ tiếp xúc với các đoạn độc hại khác ở phía sau.



Dựa trên kết quả đa nhãn của từng cửa sổ, hàng đợi thực thi trên Extension chia làm hai cấp độ phản ứng:

* Chặn cứng toàn bộ video (Hard Block): kích hoạt ngay khi có bất kỳ cửa sổ nào vượt ngưỡng ở ba nhóm rủi ro nghiêm trọng gồm Bạo lực, Kinh dị/Ám ảnh hoặc Nội dung nhạy cảm. Extension lập tức ngắt luồng phát, khóa video và hiển thị cảnh báo cho phụ huynh trước khi thanh thời gian chạy tới phân đoạn vi phạm.
* Can thiệp cục bộ (Soft Intervention): chỉ áp dụng khi phân đoạn vi phạm duy nhất nhãn Ngôn từ độc hại/Chửi thề (như trường hợp video giải trí hoặc hướng dẫn chơi game lành mạnh nhưng người nói vô tình văng tục). Hệ thống lấy dấu thời gian cấp độ từ từ luồng Transcript để tắt tiếng hoặc chèn âm thanh thay thế (Beep), kết hợp làm mờ vùng phụ đề trong đúng khoảng thời gian chứa từ ngữ vi phạm rồi cho video tiếp tục phát bình thường.
```
