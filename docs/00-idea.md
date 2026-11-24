---
doc_id: IDEA-001
title: "Phát hiện nội dung video không an toàn cho trẻ em trên trình duyệt"
subtitle: "Đặc tả bài toán và kiến trúc hệ thống"
version: "0.1.0"
status: draft
date: "2026-11-24"
language: vi
owner: "[?]"
scope: "Ý tưởng nghiên cứu; đặc tả bài toán, dữ liệu, đánh giá và kiến trúc mức hệ thống"
---

# IDEA-001 — Phát hiện nội dung video không an toàn cho trẻ em trên trình duyệt

> Đặc tả bài toán và kiến trúc hệ thống. Bản nháp 0.1.0.
> Thân tài liệu là bản biên tập lại ý tưởng gốc; nguyên văn được giữ nguyên tại [Phụ lục A](#phụ-lục-a-nguyên-văn-ý-tưởng-gốc).

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Ý tưởng nghiên cứu kiêm đặc tả kiến trúc hệ thống (idea + system specification) |
| Đối tượng đọc | Nhóm nghiên cứu, kỹ sư ML và backend, người hướng dẫn |
| Mục tiêu | Chốt phạm vi bài toán, định nghĩa đầu vào và đầu ra, chiến lược dữ liệu và đánh giá, kiến trúc vận hành realtime, chính sách phản ứng |
| Trạng thái | Nháp; các điểm chưa kiểm chứng được theo dõi ở mục 9 |
| Phạm vi | Trình duyệt web; tiếng Anh ở giai đoạn đầu |
| Tài liệu liên quan | `papers/` (5 bài báo, xem mục 8) |

### Lịch sử thay đổi

| Phiên bản | Ngày | Thay đổi |
|---|---|---|
| 0.1.0 | 2026-11-24 | Bản đầu tiên: biên tập ý tưởng gốc; bổ sung truy vết tài liệu, nhật ký quyết định, câu hỏi mở, roadmap và glossary |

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
- **Đầu ra.** Bốn xác suất độc lập qua Sigmoid — Bạo lực, Kinh dị/Ám ảnh, Nội dung nhạy cảm, Ngôn từ độc hại — tính theo từng cửa sổ thời gian. Một cửa sổ chỉ an toàn khi cả bốn xác suất dưới ngưỡng.
- **Kiến trúc AI.** Hai luồng song song: luồng Audio-Visual tự huấn luyện cho ba nhãn nặng; luồng Transcript dùng mô hình tiền huấn luyện cho nhãn chửi thề.
- **Dữ liệu.** XD-Violence (4.754 video, 217 giờ) là nguồn nòng cốt, bổ sung dữ liệu Elsagate; huấn luyện bằng học giám sát yếu MIL với Top-K pooling, xử lý khuyết thiếu bằng Modality Dropout, Zero-padding và Masked BCE, hợp nhất bằng Cross-Modal Attention.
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

### 1.4 Ranh giới phạm vi của phiên bản 0.1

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
- Mỗi cửa sổ gồm `N` khung hình cố định (ví dụ 16), đoạn âm thanh tương ứng và khoảng transcript phủ cùng mốc thời gian.
- Mô hình trả về vector `p = (p_violence, p_disturbing, p_nsfw, p_toxic)`, trong đó mỗi thành phần là xác suất độc lập qua hàm kích hoạt Sigmoid.
- Cửa sổ được coi là an toàn khi `p_i < τ_i` với mọi nhãn `i`.
- Video chỉ được coi là an toàn khi mọi cửa sổ đã kiểm tra đều an toàn.

### 2.2 Ba luồng tín hiệu đầu vào

| Luồng | Nội dung | Ví dụ tín hiệu | Vai trò |
|---|---|---|---|
| Hình ảnh | Chuỗi khung hình trong cửa sổ | Bạo lực, máu me, nội dung nhạy cảm, phong cách hoạt hình | Tín hiệu chính cho ba nhãn nặng |
| Âm thanh phi ngôn ngữ | Âm thanh không phải lời thoại | Tiếng la hét, tiếng súng nổ, nhạc nền rùng rợn | Bổ trợ và xác nhận ngữ cảnh nguy hiểm |
| Lời thoại | Văn bản chuyển từ giọng nói, có dấu thời gian cấp từ | Chửi thề, ngôn từ thô tục, lời đe doạ | Nguồn duy nhất cho nhãn ngôn từ độc hại |

### 2.3 Bốn nhãn rủi ro đầu ra

| Nhãn | Nội dung | Luồng phát hiện | Mức phản ứng |
|---|---|---|---|
| Violence | Bạo lực: đánh nhau, hành hung, vũ khí, máu me | Audio-Visual | Hard Block |
| Disturbing/Horror | Kinh dị hoặc gây ám ảnh, kể cả nội dung trá hình | Audio-Visual | Hard Block |
| NSFW/Sexual | Nội dung nhạy cảm, hướng tới người lớn | Audio-Visual | Hard Block |
| Toxic Speech/Profanity | Ngôn từ độc hại hoặc chửi thề | Transcript | Soft Intervention khi là nhãn duy nhất |

Một phân đoạn chỉ được xem là an toàn khi xác suất của cả bốn nhãn đều nằm dưới ngưỡng kích hoạt.

### 2.4 Tách lõi AI thành hai luồng song song

Nếu gộp cả bốn nhãn vào một mô hình video, nhãn chửi thề sẽ buộc dự án phải thu thập và gán nhãn một khối lượng lớn video có lời thoại thô tục — loại dữ liệu vừa khó chia sẻ, vừa lệch khỏi trọng tâm thị giác. Vì vậy lõi AI trên Backend API được tách thành hai luồng xử lý song song:

- **Luồng Audio-Visual (tự huấn luyện).** Kết hợp hình ảnh và âm thanh phi ngôn ngữ để dự đoán ba nhãn rủi ro nặng: Bạo lực, Kinh dị/Ám ảnh và Nội dung nhạy cảm.
- **Luồng Transcript (dùng mô hình tiền huấn luyện).** Dùng mô hình nhận dạng giọng nói (Speech-to-Text) có xuất dấu thời gian cấp từ (word-level timestamps), nối trực tiếp với một mô hình phân loại văn bản độc hại đa ngôn ngữ chạy song song để bắt nhãn Ngôn từ độc hại/Chửi thề.

Cách tách này mang lại ba lợi ích: không cần dữ liệu video gán nhãn chửi thề, tái sử dụng được mô hình văn bản đa ngôn ngữ, và có sẵn mốc thời gian cấp từ để can thiệp cục bộ chính xác.

### 2.5 Sơ đồ luồng suy luận

```text
Cửa sổ trượt W_t (16 khung hình + audio + khoảng transcript)
│
├── Nhánh Audio-Visual (tự huấn luyện)
│   ├── frames ──► video encoder (không gian-thời gian)
│   ├── audio  ──► audio encoder
│   ├── hợp nhất: cross-modal attention
│   └── đầu ra: 3 xác suất — Violence, Disturbing/Horror, NSFW/Sexual
│
├── Nhánh Transcript (tiền huấn luyện)
│   ├── audio ──► ASR có word-level timestamps
│   ├── văn bản ──► toxic text classifier đa ngôn ngữ
│   └── đầu ra: 1 xác suất — Toxic Speech/Profanity
│
└── Hợp nhất quyết định
    ├── 4 xác suất độc lập qua Sigmoid
    ├── an toàn khi p_i < τ_i với mọi i
    └── nếu không: Hard Block hoặc Soft Intervention
```

*Hình 1. Luồng suy luận hai nhánh cho một cửa sổ thời gian.*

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

Các bộ dữ liệu quy mô lớn như XD-Violence chỉ cung cấp nhãn ở cấp độ cả video (video-level weak labels) trong tập huấn luyện, không có nhãn gán tay cho từng giây. Khi huấn luyện, mỗi video được coi là một tập hợp các cửa sổ thời gian (bag of instances). Mô hình tính điểm rủi ro cho từng cửa sổ, sau đó lấy trung bình các cửa sổ có điểm kích hoạt cao nhất (Top-K pooling) để tính hàm mất mát đối chiếu với nhãn tổng của video.

Cơ chế này phù hợp với giả định rằng cảnh độc hại thường chỉ chiếm vài giây trong một video dài: nếu lấy trung bình toàn bộ cửa sổ, tín hiệu của vài giây nguy hiểm sẽ bị pha loãng bởi hàng nghìn giây lành mạnh.

### 3.5 Khuyết thiếu luồng tín hiệu và khuyết nhãn

Khi gộp nhiều bộ dữ liệu có cấu trúc khác nhau, hai dạng khuyết thiếu xuất hiện thường xuyên:

| Tình huống | Ví dụ | Cơ chế xử lý |
|---|---|---|
| Khuyết modality | Mẫu không có âm thanh; video chỉ có hình | Modality Dropout khi huấn luyện; Zero-padding khi suy luận |
| Khuyết nhãn | Tập chỉ có nhãn bạo lực, không có nhãn nội dung nhạy cảm | Masked Binary Cross-Entropy: bỏ qua cập nhật gradient trên nhãn không có thông tin |

Modality Dropout đóng vai trò điều chuẩn: mô hình học cách đưa ra dự đoán hợp lý khi một luồng bị thiếu, thay vì phụ thuộc tuyệt đối vào luồng đó. Masked BCE đảm bảo nhãn không được gán không bị hiểu nhầm thành nhãn âm.

### 3.6 Lệch pha thời gian giữa các modality

Tín hiệu hình ảnh và âm thanh thường không diễn ra đồng thời từng mili-giây: tiếng la hét có thể vang lên trước hoặc sau khung hình tương ứng trong một khoảng thời gian ngắn. Khối hợp nhất sử dụng cơ chế chú ý chéo (Cross-Modal Attention) để các luồng tự căn chỉnh và trao đổi thông tin qua lại theo chuỗi thời gian, thay vì ghép cứng các đặc trưng cùng chỉ số khung hình. MulT [P2] là tham chiếu cho việc hợp nhất chuỗi đa phương thức chưa căn chỉnh.

### 3.7 Tổng hợp nguồn dữ liệu

| Nguồn | Quy mô | Modality | Kiểu nhãn | Nhãn phủ | Vai trò |
|---|---|---|---|---|---|
| XD-Violence [P1] | 4.754 video, 217 giờ | Hình + âm thanh | Yếu, cấp video | Violence | Nòng cốt |
| Disturbed YouTube for Kids [P4] | `[?]` | Metadata, ảnh thu nhỏ | Cấp video | Disturbing | Tham chiếu taxonomy và đặc trưng |
| Elsagate cartoons [P5] | `[?]` | Hình ảnh | Cấp video | Disturbing | Bổ sung cho hoạt hình |

## 4. Thước đo đánh giá

### 4.1 Vì sao loại Accuracy và ROC-AUC

Dữ liệu thực tế mất cân bằng lớn vì nội dung lành mạnh chiếm đa số, trong khi hậu quả của việc bỏ sót cảnh độc hại (False Negative) nghiêm trọng hơn nhiều so với việc chặn nhầm (False Positive).

- **Accuracy** dễ đạt điểm cao một cách vô nghĩa: một mô hình luôn dự đoán “an toàn” vẫn đúng trên phần lớn cửa sổ.
- **ROC-AUC** có trục hoành là tỉ lệ dương tính giả. Khi số mẫu âm rất lớn, tỉ lệ này tăng rất chậm, khiến đường cong trông đẹp dù precision ở vùng ngưỡng vận hành vẫn thấp.

Cả hai chỉ số đều cho kết quả lạc quan giả tạo trong bối cảnh này.

### 4.2 Macro PR-AUC

Macro PR-AUC đo lường chất lượng phân loại qua mọi ngưỡng cắt bằng cách tập trung trực tiếp vào độ chính xác (precision) và độ phủ (recall) của các nhãn rủi ro. Phép lấy trung bình Macro giúp mỗi nhãn có trọng số ngang nhau, để nhãn hiếm như Disturbing không bị nhãn phổ biến lấn át.

### 4.3 Macro F2-score

Macro F2-score dùng để chốt ngưỡng vận hành. Hệ số β = 2 đặt trọng số cho Recall cao hơn Precision, nhằm ép giảm tối đa False Negative nhưng vẫn giữ ràng buộc tránh báo động giả tràn lan.

```text
F_beta = (1 + beta^2) * P * R / (beta^2 * P + R),   beta = 2
```

### 4.4 Quy trình chọn ngưỡng (đề xuất)

1. Huấn luyện trên tập train; chọn mô hình theo Macro PR-AUC trên tập validation.
2. Với mỗi nhãn, quét ngưỡng `τ_i` trên validation và chọn giá trị tối đa hoá F2, đồng thời giữ tỉ lệ chặn nhầm trong giới hạn đã định.
3. Báo cáo trên tập test: Macro PR-AUC, Macro F2 tại ngưỡng đã chốt, kèm precision và recall từng nhãn.
4. Kiểm tra độ ổn định của ngưỡng theo từng thể loại (người thật, hoạt hình, trò chơi điện tử), vì phân bố rủi ro giữa các thể loại khác nhau.

Bước 2 cần một ràng buộc False Positive cụ thể; giá trị này chưa được chốt và nằm ở câu hỏi mở A-02.

### 4.5 Bảng chỉ số

| Chỉ số | Dùng cho | Ghi chú |
|---|---|---|
| Macro PR-AUC | So sánh mô hình, báo cáo khoa học | Không phụ thuộc ngưỡng |
| Macro F2 (β = 2) | Chốt ngưỡng, đánh giá vận hành | Ưu tiên Recall |
| Precision, Recall từng nhãn | Chẩn đoán lỗi | Bắt buộc báo cáo kèm |
| Accuracy, ROC-AUC | Không sử dụng | Lạc quan giả tạo khi mẫu âm chiếm đa số |

## 5. Kiến trúc hệ thống và vận hành thời gian thực

### 5.1 Phân tách Client và Server

Hệ thống tách biệt thành hai thành phần: Web Extension (Client) xử lý giao diện trên trình duyệt và Backend API (Server) chạy các mô hình học sâu trên GPU.

| Thành phần | Trách nhiệm |
|---|---|
| Web Extension | Giao diện chặn và cảnh báo; tạm dừng và phát video; gửi phân đoạn buffer; giữ hàng đợi thực thi theo mốc thời gian |
| Backend API | Nhận dạng giọng nói; suy luận audio-visual; phân loại văn bản độc hại; trả kết quả theo cửa sổ |

### 5.2 Ba tầng lọc phân cấp

Để giảm chi phí tính toán cho Server, lưu lượng duyệt web đi qua ba tầng lọc:

| Tầng | Đầu vào | Cơ chế | Kết quả | Chi phí |
|---|---|---|---|---|
| 1. Chặn tên miền | URL | Đối chiếu với danh sách tên miền đen mã nguồn mở | Chặn ngay ở tầng mạng các trang người lớn hoặc mã độc | Rất thấp |
| 2. Lọc siêu dữ liệu | Tiêu đề, mô tả, từ khoá | Luật heuristic và từ khoá | Chặn, hoặc đẩy tiếp sang tầng 3 | Thấp |
| 3. Học sâu đa phương thức | Phân đoạn video | Mô hình hai nhánh | Hard Block hoặc Soft Intervention | Cao; chỉ chạy trên nền tảng phát video hợp pháp |

Tầng 3 chỉ kích hoạt trên các nền tảng phát video hợp pháp như YouTube, bằng cơ chế cửa sổ trượt cuốn chiếu.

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

Hệ quả trực tiếp: độ trễ end-to-end của một vòng gửi — nhận — quyết định phải nhỏ hơn khoảng nhìn trước. Nếu không, hàng đợi sẽ luôn hành động muộn hơn thời điểm cần thiết.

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

Chỉ áp dụng khi phân đoạn vi phạm có duy nhất nhãn Ngôn từ độc hại/Chửi thề, ví dụ video giải trí hoặc hướng dẫn chơi game lành mạnh nhưng người nói vô tình văng tục.

Hành động: hệ thống lấy dấu thời gian cấp từ từ luồng Transcript để tắt tiếng hoặc chèn âm thanh thay thế (beep), kết hợp làm mờ vùng phụ đề trong đúng khoảng thời gian chứa từ ngữ vi phạm, rồi cho video tiếp tục phát bình thường.

### 6.4 Ánh xạ nhãn sang hành động

| Trạng thái cửa sổ | Hành động | Phạm vi tác động |
|---|---|---|
| Không nhãn nào vượt ngưỡng | Cho phát | Không |
| Có ít nhất một nhãn nặng vượt ngưỡng | Hard Block | Toàn bộ video |
| Chỉ nhãn Ngôn từ độc hại vượt ngưỡng | Soft Intervention | Đúng khoảng thời gian chứa từ vi phạm |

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

## 8. Truy vết tài liệu

Năm bài báo dưới đây có trong `papers/`. Thông tin thư mục lấy từ trang đầu của từng PDF; riêng [P5] xác nhận mã arXiv trong file.

| ID | Tài liệu | Nội dung sử dụng | Mục liên quan |
|---|---|---|---|
| [P1] | Wu et al., *Not Only Look, But Also Listen: Learning Multimodal Violence Detection under Weak Supervision*, ECCV 2020 — `papers/Not Only Look, But Also Listen - Learning Multimodal Violence Detection under Weak Supervision.pdf` | Tập XD-Violence (4.754 video, 217 giờ, có âm thanh); thiết lập học giám sát yếu ở cấp video; giao thức đánh giá | 3.2, 3.4, 4 |
| [P2] | Tsai et al., *Multimodal Transformer for Unaligned Multimodal Language Sequences*, ACL 2019 — `papers/Multimodal Transformer for Unaligned Multimodal Language Sequences (MulT).pdf` | Hợp nhất chuỗi đa phương thức chưa căn chỉnh; cơ chế chú ý chéo | 3.6, DD-04 |
| [P3] | Tong et al., *VideoMAE: Masked Autoencoders are Data-Efficient Learners for Self-Supervised Video Pre-Training*, NeurIPS 2022 — `papers/VideoMAE - Masked Autoencoders are Data-Efficient Learners for Self-Supervised Video Pre-Training.pdf` | Ứng viên backbone video huấn luyện tiết kiệm dữ liệu; tiền huấn luyện tự giám sát | 3.4, 5.3 |
| [P4] | Papadamou et al., *Disturbed YouTube for Kids: Characterizing and Detecting Inappropriate Videos Targeting Young Children*, ICWSM 2020 — `papers/Disturbed YouTube for Kids Characterizing and Detecting Inappropriate Videos Targeting Young Children.pdf` | Đặc trưng và taxonomy video không phù hợp nhắm trẻ nhỏ; tiền lệ phát hiện dựa trên metadata | 1.2, 3.3 |
| [P5] | Ishikawa, Bollis, Ávila, *Combating the Elsagate Phenomenon: Deep Learning Architectures for Disturbing Cartoons*, arXiv:1904.08910, 2019 — `papers/A Deep Learning Approach to Detect Inappropriate Content in Kids' Videos.pdf` | Tập dữ liệu hoạt hình Elsagate; phân loại trực tiếp trên khung hình; bằng chứng về nhầm lẫn do tương đồng bảng màu và chuyển động | 1.3, 3.3 |

Ghi chú: ý tưởng gốc không chỉ định [P3] làm backbone; đây là tham chiếu kỹ thuật có sẵn trong workspace, cần chốt ở giai đoạn thực nghiệm.

## 9. Giả định và câu hỏi mở

| ID | Nội dung | Ảnh hưởng | Hướng xử lý |
|---|---|---|---|
| A-01 | Tập dữ liệu Elsagate nào thực sự công khai, có giấy phép và đủ lớn? | Không có dữ liệu thì không huấn luyện được nhãn Disturbing | Khảo sát [P4], [P5]; xin quyền sử dụng; hoặc thu thập có kiểm soát |
| A-02 | Ngưỡng `τ_i` và ràng buộc False Positive cụ thể là bao nhiêu? | Quyết định tỉ lệ chặn nhầm và độ nhạy | Hiệu chỉnh trên validation, báo cáo theo từng thể loại |
| A-03 | Tạm dừng 1–2 giây có thắng được race với autoplay của trình phát? | Safe Start có thể không kịp che khung hình đầu | Đo trên Chrome và YouTube; phương án dự phòng là phủ lớp che ngay từ khung đầu |
| A-04 | Trích phân đoạn qua MSE/DASH có vướng DRM (EME/Widevine)? | Không lấy được khung hình từ nội dung được bảo vệ | Khảo sát giới hạn kỹ thuật; giới hạn phạm vi ở nội dung không DRM |
| A-05 | Throughput GPU và chi phí trên mỗi giờ video? | Tính khả thi kinh tế của backend | Benchmark với 16 khung hình mỗi cửa sổ |
| A-06 | Phân biệt bạo lực trong trò chơi điện tử với bạo lực người thật? | Nhãn Violence có thể quá rộng | Bổ sung nhãn con hoặc dùng metadata thể loại làm ngữ cảnh |
| A-07 | Phụ đề là track có sẵn hay ghi cứng vào hình? | Soft Intervention cần che đúng vùng phụ đề | Ưu tiên track phụ đề; dùng OCR khi phụ đề ghi cứng |
| A-08 | Đánh giá window-level thế nào khi huấn luyện chỉ có nhãn cấp video? | Không đo được F2 theo cửa sổ nếu thiếu ground truth thời gian | Dùng tập test có mốc thời gian; báo cáo song song chỉ số cấp video |
| A-09 | Cơ chế cho phụ huynh ghi đè và chống trẻ tự tắt extension? | Hiệu lực thực tế của sản phẩm | Thiết kế sau khi có MVP |
| A-10 | Có lưu frame hoặc audio gửi lên server không? | Tuân thủ quyền riêng tư và niềm tin người dùng | Mặc định không lưu; chỉ ghi log ẩn danh |

## 10. Roadmap

Đây là đề xuất thứ tự thực hiện, không phải cam kết trong ý tưởng gốc.

| Giai đoạn | Mục tiêu | Đầu ra | Phụ thuộc |
|---|---|---|---|
| 0 | Chốt phạm vi, khảo sát dữ liệu, dựng baseline | Báo cáo dữ liệu; baseline MIL trên XD-Violence | A-01 |
| 1 | Hoàn thiện luồng Audio-Visual cho ba nhãn nặng | Mô hình và bảng Macro PR-AUC, Macro F2 trên XD-Violence | Giai đoạn 0 |
| 2 | Hoàn thiện luồng Transcript | ASR có mốc từ, bộ phân loại văn bản độc hại, cơ chế đồng bộ mốc | Giai đoạn 1 |
| 3 | Backend API và Extension MVP | Ba tầng lọc, Safe Start, hàng đợi, Hard Block | Giai đoạn 1, 2 |
| 4 | Thích ứng miền Elsagate và hiệu chỉnh ngưỡng | Cải thiện nhãn Disturbing trên hoạt hình | Giai đoạn 3, A-01 |
| 5 | Mở rộng tiếng Việt | ASR tiếng Việt và mô hình văn bản tiếng Việt | Giai đoạn 2, 4 |

## 11. Glossary

| Thuật ngữ | Định nghĩa |
|---|---|
| Adaptive Bitrate Streaming (DASH/HLS) | Cách truyền video chia thành nhiều phân đoạn nhỏ; trình phát chọn bitrate và tải đệm trước theo băng thông |
| Bag / Instance | Trong MIL, bag là một video, instance là một cửa sổ thời gian bên trong video |
| Cross-Modal Attention | Cơ chế chú ý cho phép một modality truy vấn thông tin từ modality khác, dùng để căn chỉnh chuỗi lệch pha |
| Domain Gap | Khác biệt phân bố dữ liệu giữa các miền, ở đây là người thật, trò chơi điện tử và hoạt hình |
| Elsagate | Hiện tượng video dùng nhân vật hoạt hình quen thuộc nhưng lồng ghép nội dung rùng rợn hoặc phản cảm, nhắm vào trẻ nhỏ |
| False Negative (FN) | Bỏ sót nội dung độc hại; hậu quả nghiêm trọng hơn trong bài toán này |
| False Positive (FP) | Chặn nhầm nội dung lành mạnh |
| F2-score | Trung bình điều hoà của precision và recall với β = 2, ưu tiên recall |
| Hard Block | Chặn toàn bộ video khi phát hiện nhãn rủi ro nặng |
| Look-ahead Sliding Window | Cửa sổ trượt được gửi đi trước con trỏ phát một khoảng, để kết quả có sẵn trước khi nội dung tới màn hình |
| Macro averaging | Lấy trung bình chỉ số trên từng nhãn với trọng số bằng nhau, không phụ thuộc tần suất nhãn |
| Masked Binary Cross-Entropy | BCE có mặt nạ, bỏ qua các nhãn không có thông tin khi cập nhật gradient |
| MIL (Multiple Instance Learning) | Học trên tập hợp các instance khi chỉ có nhãn ở cấp tập hợp |
| Modality Dropout | Kỹ thuật tắt ngẫu nhiên một modality khi huấn luyện để tăng khả năng chịu khuyết thiếu |
| Modality Asynchrony | Hiện tượng các modality không khớp mốc thời gian chính xác |
| Multi-label classification | Bài toán gán nhiều nhãn cho cùng một mẫu, các nhãn không loại trừ nhau |
| NSFW | Nội dung không phù hợp nơi công sở, ở đây chỉ nội dung nhạy cảm hoặc hướng tới người lớn |
| PR-AUC | Diện tích dưới đường cong precision–recall, tập trung vào lớp dương |
| Safe Start UX | Quy trình tạm dừng ngắn lúc mở video để chấm điểm cửa sổ đầu trước khi phát |
| Sigmoid | Hàm kích hoạt đưa từng logit về khoảng (0, 1) một cách độc lập |
| Soft Intervention | Can thiệp cục bộ: tắt tiếng hoặc chèn beep và che phụ đề trong khoảng thời gian vi phạm |
| Top-K pooling | Lấy trung bình K cửa sổ có điểm cao nhất trong một video để tính mất mát |
| Transcript | Văn bản chuyển từ lời thoại, kèm dấu thời gian |
| Untrimmed video | Video chưa cắt gọt, có thể dài hàng giờ và chứa nhiều cảnh rời rạc |
| Weak label | Nhãn chỉ có ở cấp video, không có ở cấp giây hoặc khung hình |
| Word-level timestamp | Mốc thời gian bắt đầu và kết thúc của từng từ trong bản chuyển lời thoại |
| Zero-padding | Điền giá trị 0 vào luồng tín hiệu bị thiếu để giữ kích thước tensor |

## Phụ lục A. Nguyên văn ý tưởng gốc

Khối dưới đây giữ nguyên văn nội dung tác giả cung cấp, không chỉnh sửa câu chữ, để đối chiếu với bản biên tập ở thân tài liệu.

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
