---
doc_id: CONCEPT-ELSAGATE-001
title: "Frames (Static) và Motion: tư duy đa luồng trong bài báo Elsagate"
subtitle: "Ghi chú đọc hiểu Ishikawa, Bollis & Ávila (2019)"
version: "0.1.0"
status: draft
date: "2026-11-24"
language: vi
owner: "[?]"
scope: "Giải thích trực giác đằng sau việc kết hợp thông tin tĩnh và chuyển động để phát hiện hoạt hình Elsagate; không phải bản tóm tắt toàn bài"
source_paper: "papers/A Deep Learning Approach to Detect Inappropriate Content in Kids' Videos.pdf"
related: "docs/00-idea.md (mục 2.4, 3.3, DD-04, A-02, A-14)"
---

# Frames (Static) và Motion: tư duy đa luồng trong bài báo Elsagate

> Ghi chú đọc hiểu. Nguồn: A. Ishikawa, E. Bollis, S. Ávila, *Combating the Elsagate Phenomenon: Deep Learning Architectures for Disturbing Cartoons*, IWBF 2019, arXiv:1904.08910.

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation — giải thích ý tưởng, không phải tutorial hay reference |
| Đối tượng đọc | Người mới tiếp cận Machine Learning, đã biết ANN cơ bản trong Deep Learning |
| Mục tiêu | Hiểu vì sao bài báo kết hợp thông tin tĩnh (Frames) với thông tin chuyển động (Motion Vectors), và giới hạn của cách kết hợp đó |
| Phạm vi | Mục III-A, III-C, V-A, V-D và Fig. 2, Fig. 5 của bài báo |
| Không bao gồm | Khảo sát kiến trúc mobile (V-B), quy trình thu thập dữ liệu (IV-A), so sánh với các bài báo khác |

### Lịch sử thay đổi

| Phiên bản | Ngày | Thay đổi |
|---|---|---|
| 0.1.0 | 2026-11-24 | Bản đầu tiên, dựng từ chuỗi hỏi–đáp Socratic và đối chiếu trực tiếp với bản arXiv của bài báo |

### Mục lục

- 0. Tài liệu này để làm gì
- 1. Nhận định cần kiểm chứng
- 2. Bản đồ bài báo: muốn hiểu gì thì đọc ở đâu
- 3. Chuỗi Socratic
- 4. Mở rộng sang ba modality: chỗ phép trung bình cộng sụp đổ
- 5. Bảng tổng hợp mức bằng chứng
- 6. Điều bài báo không chứng minh
- 7. Glossary cho người mới
- 8. Cần kiểm lại
- Phụ lục A. Tóm tắt do AI viết trong hội thoại

## 0. Tài liệu này để làm gì

Note này trả lời một câu hỏi duy nhất: **vì sao nhìn ảnh tĩnh là chưa đủ, và thêm chuyển động thì được gì**. Cách trình bày đi theo đúng mạch Socratic của buổi hỏi–đáp: mỗi mục bắt đầu bằng một câu hỏi, sau đó là câu trả lời, rồi mới tới chỗ kiểm chứng trong bài báo. Trình tự câu hỏi chính là lập luận; đọc lướt các câu hỏi là nắm được tư duy của tác giả.

Ba khối đánh dấu xuất hiện xuyên suốt note:

> **Kết luận của bạn — cần xác nhận**
> Nội dung do người đọc tự rút ra trong hội thoại, giữ gần nguyên văn.

> **Nền tảng (từ bài báo)**
> Kiến thức bài báo cung cấp, luôn kèm mục hoặc bảng tham chiếu.

> **Suy luận ngoài bài báo — cần kiểm chứng**
> Phần hội thoại hoặc AI nói thêm, không có trong bài báo. Không dùng làm trích dẫn.

Việc tách ba khối là để sau này đọc lại, không nhầm điều mình tự suy ra với điều tác giả thực sự chứng minh.

## 1. Nhận định cần kiểm chứng

> **Kết luận của bạn — cần xác nhận**
> "Bài báo Elsagate (Ishikawa et al.) chứng minh việc kết hợp thông tin tĩnh (Static) và thông tin chuyển động (Motion) vượt trội hơn hẳn chỉ dùng một loại."

**Trả lời ngắn: đúng, nhưng hẹp hơn câu chữ.** Bằng chứng nằm ở **Table I, mục V-A**, không phải ở con số 92,6% nổi tiếng trong Abstract.

| Features | ImageNet (%) | Pornography (%) |
|---|---|---|
| Frames (thông tin tĩnh) | 92,7 | 91,9 |
| Motion Vectors (thông tin chuyển động) | 91,3 | 92,3 |
| Late Fusion (kết hợp cả hai) | **96,1** | **94,8** |

Đọc bảng này đúng cách cần ba lưu ý:

1. **Đây là accuracy chuẩn hoá**, không phải accuracy thường. Mục IV-B định nghĩa `ACC = (TPR + TNR) / 2`, tức trung bình của tỉ lệ đoán đúng trên lớp dương và lớp âm, để không bị lớp đông hơn chi phối.
2. **Đây là cross-validation 2 fold trên tập train/validation** (thu thập tháng 2/2018), không phải tập test thu thập tháng 9/2018. Con số 92,6% trong Abstract và mục VI là chuyện khác: đó là **NASNet finetune** đánh giá trên tập test (Table II).
3. **Mô hình ở Table I không phải mạng hai nhánh end-to-end.** Mục V-A nói rõ: "in our pipeline, the deep neural network is used only as a feature extractor. In the classification step, we trained SVM models using our data." Tức mỗi luồng gồm một CNN trích đặc trưng và một SVM phân loại; "mạng 1 / mạng 2" trong hội thoại là cách nói đơn giản hoá.

Về chữ "vượt trội hơn hẳn": mức tăng là 2,5 đến 3,4 điểm accuracy chuẩn hoá, và fusion thắng ở **cả hai** nguồn pre-train (ImageNet và Pornography). Đó là bằng chứng nhất quán, nhưng là bằng chứng của một thí nghiệm duy nhất, một bộ dữ liệu, hai fold, không có kiểm định ý nghĩa thống kê. Cách phát biểu chính xác hơn: *"kết hợp hai loại thông tin cho accuracy cao hơn đơn luồng một cách nhất quán trên cả hai nguồn pre-train, mức tăng 2,5–3,4 điểm"*.

Một chi tiết đáng chú ý: luồng nào mạnh hơn **phụ thuộc nguồn pre-train**. Với ImageNet, Frames nhỉnh hơn Motion (92,7 so với 91,3); với Pornography thì ngược lại (91,9 so với 92,3). Điều này củng cố lập luận fusion: hai luồng không mạnh như nhau ở mọi điều kiện, nên cộng lại thì ổn định hơn chọn một.

## 2. Bản đồ bài báo: muốn hiểu gì thì đọc ở đâu

| Muốn hiểu | Đọc mục | Nội dung cốt lõi |
|---|---|---|
| Thông tin tĩnh lấy thế nào | III-A1 | Cắt 1 khung hình mỗi giây (1 fps), resize 224×224 giữ tỉ lệ, crop phần dư |
| Thông tin chuyển động là gì | III-A2 + Fig. 2 | MPEG motion vectors: offset dịch chuyển của macroblock từ khung tham chiếu sang khung hiện tại |
| Vì sao chọn motion vectors | III (đoạn mở đầu) | Rẻ về tính toán, phù hợp mục tiêu chạy trên mobile |
| Cách kết hợp hai luồng | III-C | Mỗi luồng có bộ phân loại riêng, lấy trung bình xác suất |
| Bằng chứng fusion thắng | V-A + Table I | 96,1 / 94,8 so với 92,7 / 91,3 và 91,9 / 92,3 |
| Vì sao mô hình vẫn sai | V-D + Fig. 5 | Nursery rhyme, nhân vật Elsagate trong cảnh không ghê rợn, bảng màu và kiểu chuyển động giống nhau, cảnh đánh nhau hài hước |

Câu hỏi nghiên cứu của bài, phát biểu ở mục III, gồm hai vế: (1) nên transfer từ tập liên quan (Pornography) hay không liên quan (ImageNet), và (2) kiến trúc nào tốt nhất cho mobile. Câu hỏi về Static và Motion không phải câu hỏi nghiên cứu của bài — nó là **giả định kế thừa** từ Perez et al. [12], và Table I là phép kiểm tra giả định đó trên dữ liệu Elsagate. Đây là lý do vì sao phần fusion chỉ chiếm mục III-C ngắn và một bảng, chứ không được phân tích sâu.

## 3. Chuỗi Socratic

### 3.1 Nếu chỉ nhìn ảnh tĩnh, mô hình nhầm kiểu gì?

Trong bài toán phân loại nhị phân (Elsagate là lớp dương, hoạt hình lành mạnh là lớp âm), chỉ có hai kiểu nhầm:

- **False Negative — bỏ sót:** video thật là Elsagate nhưng mô hình đoán là lành mạnh.
- **False Positive — bắt nhầm:** video thật là lành mạnh nhưng mô hình đoán là Elsagate.

> **Kết luận của bạn — cần xác nhận**
> "Ta sẽ xem Positive là không lành mạnh, nếu mô hình chỉ nhìn vào từng frames mà không nhìn vào chuỗi hành động thì mô hình sẽ bỏ sót các video Elsagate, hậu quả rất nặng nề. Vì frame của Elsagate rất giống hoạt hình lành mạnh, nếu chỉ lấy frame để dự đoán thì ta sẽ bỏ sót rất nhiều."

Kết luận này khớp với lý do bài báo chọn thước đo. Mục IV-B viết: "F2-measure is crucial since the false negatives are unacceptable as it means the sensitive material passed the filtering. It is considered less harmful to wrongly deny the access to non-sensitive material than to expose sensitive content by mistake." Nói cách khác, bài báo cũng đặt FN nặng hơn FP, và vì thế dùng F2 (recall có trọng số gấp đôi precision) chứ không dùng F1.

> **Nền tảng (từ bài báo)**
> Mục I: "the similitude among them and non-sensitive cartoons" — Elsagate và hoạt hình lành mạnh giống nhau đến mức việc phân loại tự nó đã là thách thức. Mục V-D: phần lớn video bị phân loại sai là nursery rhyme hoặc counting rhyme, và loại video này xuất hiện ở **cả hai** lớp.

Chiều ngược lại, FP, cũng có cơ sở trong bài: mục V-D ghi "we had many non-sensitive videos containing controversial scenes (e.g., fighting, naughtiness, accidents) that could be considered Elsagate content." Một khung hình cắt đúng khoảnh khắc nhân vật đánh nhau trông rất giống cảnh bạo lực bị gắn nhãn Elsagate.

> **Ghi chú về mức bằng chứng**
> Bài báo **không** đo riêng tỉ lệ FN do thiếu motion, cũng **không** chứng minh cơ chế bù trừ. Phần V-D là phân tích định tính trên các mẫu bị cả ba kiến trúc phân loại sai (Fig. 5). Vì vậy câu "chỉ dùng frame sẽ bỏ sót rất nhiều" là suy luận hợp lý từ mô tả dữ liệu, không phải số liệu đo được trong bài.

### 3.2 Vì sao ảnh tĩnh lại nhầm?

Vì thứ tạo nên "chất Elsagate" thường không nằm trong một khung hình, mà nằm ở **điều đang được làm ra** qua nhiều khung hình. Một khung hình cho biết: nhân vật nào, bảng màu nào, bố cục nào. Nó không cho biết: hành động kéo dài bao lâu, lặp lại ra sao, có phi logic không.

Ở chiều Elsagate, nhân vật và bảng màu là thứ **được mượn nguyên** từ hoạt hình chính thống — đó chính là định nghĩa của hiện tượng này. Nên nhìn tĩnh thì lớp vỏ trông vô hại.

Ở chiều ngược lại, hoạt hình lành mạnh có cảnh va chạm, ngã, nghịch phá; nhìn tĩnh thì trông như bạo lực.

Cả hai chiều đều dẫn tới cùng một kết luận: **khung hình đơn lẻ không đủ ngữ cảnh thời gian**. Đây là chỗ cần thêm một luồng tín hiệu thứ hai, và câu hỏi tiếp theo là luồng đó nhìn cái gì.

### 3.3 Motion Vectors nhìn thấy gì?

> **Nền tảng (từ bài báo)**
> Mục III-A2: motion vector là "a translation offset from the reference frame to the target frame", biểu diễn chuyển động của một macroblock. Macroblock là vùng nhỏ trên khung hình, kích thước M×N, thường 8 hoặc 16 pixel mỗi chiều. Fig. 2 minh hoạ một macroblock ở toạ độ (X, Y) trong khung tham chiếu và (X′, Y′) trong khung hiện tại.

Ba điểm cần nắm để không hiểu sai luồng này:

1. **Đây không phải ảnh.** Đầu vào là trường vector: mỗi ô vuông nhỏ có một mũi tên cho biết nó đã trượt đi đâu giữa hai khung hình. Không có màu sắc, không có chi tiết nhân vật.
2. **Đây là dữ liệu có sẵn trong file nén.** MPEG đã tính motion vector trong quá trình nén, nên chỉ cần giải mã là lấy được. Bài báo chọn cách này thay vì optical flow vì "computationally very cheap" (mục III), phù hợp mục tiêu chạy trên điện thoại. Đây là đánh đổi có ý thức: optical flow chính xác hơn nhưng đắt hơn nhiều, và Perez et al. [12] cho kết quả tốt nhất với frames + optical flow.
3. **Nó mã hoá động học, không mã hoá ngữ nghĩa.** Nó không biết đó là Elsa hay Spider-Man; nó biết vùng đó dịch chuyển nhanh hay chậm, đều hay giật, theo hướng nào. Vì thế nó bổ sung đúng cái mà frame thiếu.

### 3.4 Motion bù được gì — và bài báo dừng ở đâu

Đây là mục cần cẩn thận nhất, vì hội thoại đã đi xa hơn bài báo. Tách thành ba tầng:

| Điều được nói | Nguồn | Mức bằng chứng |
|---|---|---|
| Video Elsagate thường được sản xuất kém chất lượng | V-D: "the low-quality production of the video classifies it as an Elsagate" | Tác giả **phỏng đoán** ("we could say that..."), không đo |
| "Appearance (e.g., color-palette, motion patterns) resembles Elsagate" | V-D, mô tả Fig. 5(d) | Quan sát định tính trên mẫu bị phân loại sai |
| Nursery rhyme trong lớp lành mạnh có chất lượng cao hơn hẳn lớp Elsagate | V-D, so sánh Fig. 5(a) và 5(b) | Bài báo nói, nhưng so trong cùng nhóm nursery rhyme |
| Elsagate chuyển động "giật cục, lặp đi lặp lại", Disney "vẽ mượt, nhiều chi tiết tinh tế" | Hội thoại / AI | **Suy diễn thêm**, không có trong bài |

Vậy bài báo thực sự lập luận gì? Rằng có hai nguồn tín hiệu **thống kê khác nhau**: một bên là diện mạo (nhân vật, bảng màu), một bên là kiểu chuyển động. Khi hai bộ phân loại độc lập nhìn hai khía cạnh khác nhau và cùng cho điểm, lấy trung bình sẽ giảm phương sai của quyết định. Đó là lập luận thống kê, không phải lập luận "Elsagate chuyển động xấu".

Điểm quan trọng: **cơ chế bù trừ không được kiểm chứng riêng**. Bài báo không có ablation kiểu "lấy các mẫu FN của nhánh Frames, xem nhánh Motion chấm bao nhiêu". Nó chỉ cho thấy fusion thắng về tổng thể. Phần giải thích định tính nằm ở V-D và dừng ở mức giả thuyết.

### 3.5 Late Fusion hoạt động thế nào?

> **Nền tảng (từ bài báo)**
> Mục III-C: "each information is processed by a separate decision-making approach ... generating independent classification scores that are combined on a single score for the final classification. Similarly to Perez et al., we employ late fusion taking the mean of the probabilities from static and motion information, making a more precise classification."

Công thức:

```
P_final = (P_static + P_motion) / 2
```

"Late" nghĩa là hợp nhất **sau khi** mỗi luồng đã ra quyết định, khác với "early fusion" (ghép đặc trưng trước khi đưa vào mạng) hay "middle fusion" (ghép ở tầng trung gian).

Hai đính chính so với cách diễn đạt trong hội thoại:

1. **Không phải hai mạng nơ-ron cùng xuất xác suất.** Trong thí nghiệm ở Table I, mỗi luồng là CNN trích đặc trưng + **SVM** phân loại (V-A). Nên gọi là "hai nhánh", mỗi nhánh gồm extractor và classifier, chính xác hơn là "hai mạng".
2. **Bài báo nói "probabilities" nhưng không mô tả cách SVM sinh ra xác suất.** SVM mặc định cho decision score, không cho xác suất hiệu chỉnh. Cần đánh dấu `[?]` cho chi tiết này.

Ưu điểm của late fusion: mỗi nhánh huấn luyện độc lập, dễ thay thế, dễ debug, chi phí thấp. Nhược điểm: **giả định hai nhánh đóng góp ngang nhau**, và không học được tương tác giữa hai nhánh. Chính giả định này là thứ sẽ sụp đổ ở mục 4.

### 3.6 Tính thử 0,55 / 0,45 — chỗ bạn tự bắt lỗi

> **Suy luận ngoài bài báo — cần kiểm chứng**
> Các con số 0,20 / 0,90 / 0,75 / 0,15 dưới đây là **ví dụ sư phạm tự đặt**, không lấy từ bài báo. Bài báo chỉ có Fig. 5 là ảnh minh hoạ định tính, không kèm xác suất. Ngưỡng 0,5 cũng không được nêu trong bài; đó là quy ước chuẩn của phân loại nhị phân.

| | P_static | P_motion | P_final | So với 0,5 | Fusion kết luận | Nếu chỉ dùng Frames |
|---|---|---|---|---|---|---|
| Tình huống 1 (video thật: Elsagate) | 0,20 | 0,90 | 0,55 | lớn hơn | Elsagate — đúng | Lành mạnh — **FN** |
| Tình huống 2 (video thật: lành mạnh) | 0,75 | 0,15 | 0,45 | nhỏ hơn | Lành mạnh — đúng | Elsagate — **FP** |

> **Kết luận của bạn — cần xác nhận**
> "Đối với tình huống 1, P_final = 1.01/2 = 0.55 > 0.5 nên mô hình nhận diện là Elsagate, tôi thấy nó có bỏ sót đâu ta."
>
> "Đối với tình huống 2: P_final = 0.45 < 0.5 -> đây là True Negative rồi, bạn nói 'vượt ngưỡng 0.5 thì là Elsagate' là sai à, nãy giờ tôi thấy tính toán ra đều đúng mà."

Bạn đúng, và chỗ vướng là **nhãn dán lên tình huống**, không phải phép tính. Nhãn "Bỏ sót — False Negative" và "Bắt nhầm — False Positive" mô tả **lỗi mà mô hình đơn luồng (chỉ dùng Frames) sẽ mắc phải**, tức trạng thái *trước khi* fusion. Kết quả *sau khi* fusion mới là cột "Fusion kết luận", và ở đó cả hai đều đúng:

- Tình huống 1: `P_static = 0,20 < 0,5` → nếu chỉ có Frames thì đoán lành mạnh, video Elsagate lọt qua = FN. Fusion cho 0,55 > 0,5 → bắt được = True Positive.
- Tình huống 2: `P_static = 0,75 > 0,5` → nếu chỉ có Frames thì chặn nhầm = FP. Fusion cho 0,45 < 0,5 → cho qua = True Negative.

Bài học tổng quát: **nhãn của một tình huống phải nói rõ đang xét mô hình nào**. Cùng một video, cùng một bộ xác suất, có thể là FN với mô hình một luồng và TP với mô hình hai luồng. Đây là lỗi diễn đạt rất dễ gặp khi đọc bảng kết quả, và là lý do nên ghi rõ "so với baseline nào" mỗi khi nói tăng hay giảm lỗi.

### 3.7 Giới hạn: fusion không xoá hết lỗi

Fig. 5 có caption: "Sample frames of videos misclassified by **all the architectures**." Đây là điểm hội thoại bỏ qua. Nghĩa là những mẫu trong hình vẫn bị phân loại sai kể cả khi đã dùng late fusion. Fusion cải thiện trung bình, không xoá bỏ kiểu lỗi hệ thống.

Các kiểu lỗi còn lại, theo V-D:

- Nursery rhyme và counting rhyme — thể loại mà chính cộng đồng `/r/Elsagate` còn tranh cãi có tính là Elsagate hay không.
- Nhân vật Elsagate xuất hiện trong cảnh **không** ghê rợn (Fig. 5c).
- Video lành mạnh có bảng màu và kiểu chuyển động giống Elsagate (Fig. 5d).
- Video lành mạnh có cảnh đánh nhau, nghịch ngợm, tai nạn.

Đọc cùng với mục IV-B (FN đắt hơn FP), có thể thấy tác giả chấp nhận một số FP ở nhóm nursery rhyme vì "even if considered Elsagate, they are much less harmful than the average". Đó là một quyết định thiết kế, không phải sai sót.

## 4. Mở rộng sang ba modality: chỗ phép trung bình cộng sụp đổ

Giả sử mở rộng sang ba luồng: hình ảnh, âm thanh, lời thoại. Một video có hình ảnh bình thường, âm thanh êm dịu, nhưng lời thoại xúi giục trẻ làm điều nguy hiểm:

```
P_video = 0,10    P_audio = 0,10    P_text = 0,95

P_final = (0,10 + 0,10 + 0,95) / 3 = 0,383 < 0,5  →  kết luận: lành mạnh
```

> **Kết luận của bạn — cần xác nhận**
> "Điểm yếu chí mạng của lấy trung bình cộng là P_video và P_audio nhỏ, kéo trung bình cộng xuống dưới ngưỡng mặc dù P_text rất lớn, tôi nghĩ đối với mô hình của tôi phải gán trọng số nhỉ."

Đúng. Vấn đề không phải số học mà là **giả định ngầm**: trung bình cộng đều giả định mọi luồng có cùng độ tin cậy và cùng tầm quan trọng ở mọi mẫu. Giả định này tạm ổn với hai luồng tương đương (frame và motion cùng mô tả một cảnh), nhưng sai rõ khi các luồng **không độc lập về thông tin** và **có độ tin cậy khác nhau theo ngữ cảnh**.

Hai hướng khắc phục, tăng dần độ phức tạp:

1. **Weighted fusion:** `P_final = Σ w_i · P_i` với `Σ w_i = 1`, trọng số học trên validation. Đơn giản, nhưng trọng số cố định cho mọi mẫu.
2. **Attention / gating:** trọng số phụ thuộc từng mẫu, để mô hình tự dồn chú ý vào luồng đang có tín hiệu rủi ro. Đây là hướng của `docs/00-idea.md` DD-04 (Cross-Modal Attention) và MulT [P2].

Một hệ quả cần nhớ: nếu dùng trung bình cộng, **số luồng càng nhiều thì một tín hiệu đơn lẻ càng dễ bị pha loãng**. Với hai luồng, một tín hiệu 0,9 cần tín hiệu kia ít nhất 0,1 để vượt ngưỡng. Với ba luồng, cần tổng hai luồng kia ít nhất 0,55. Với năm luồng, gần như phải có ít nhất hai luồng cùng báo động. Đây là lý do kỹ thuật, không phải sở thích, để hệ nhiều modality phải dùng hợp nhất có trọng số.

## 5. Bảng tổng hợp mức bằng chứng

| Nhận định | Bằng chứng | Mức |
|---|---|---|
| Fusion cao hơn từng luồng trên Table I | V-A, Table I: 96,1 và 94,8 so với 92,7 / 91,3 / 91,9 / 92,3 | Bài báo đo được |
| Static = frame 1 fps, 224×224 | III-A1 | Bài báo mô tả |
| Motion = MPEG motion vectors | III-A2, Fig. 2 | Bài báo mô tả |
| Fusion = trung bình xác suất | III-C | Bài báo mô tả |
| FN nguy hiểm hơn FP | IV-B (lý do dùng F2) | Bài báo lập luận |
| 92,6% là kết quả của NASNet finetune, không phải fusion | V-C, Table II, VI | Bài báo đo được |
| Phần lớn lỗi là nursery/counting rhyme | V-D | Bài báo quan sát |
| Elsagate sản xuất kém chất lượng nên motion khác biệt | V-D | Bài báo **phỏng đoán** |
| Motion bù trừ đúng những mẫu mà Frames sai | Không có trong bài | Suy luận ngoài bài |
| Ngưỡng quyết định 0,5 | Không nêu trong bài | Quy ước chuẩn |
| Elsagate chuyển động giật cục, Disney mượt mà | Không có trong bài | Suy luận ngoài bài |
| Ví dụ 0,20 / 0,90 / 0,75 / 0,15 | Không có trong bài | Ví dụ tự tạo |

## 6. Điều bài báo không chứng minh

Ghi rõ để không trích dẫn quá mức:

- **Không so sánh fusion trên tập test.** Table II chỉ có SqueezeNet transfer và NASNet finetune, không có hàng late fusion.
- **Không có ablation theo loại lỗi.** Không chứng minh được "Frames sai ở đâu thì Motion đúng ở đó".
- **Không có ý nghĩa thống kê.** Cross-validation 2 fold, một bộ dữ liệu, một lần chia.
- **Không có cơ chế attention hay trọng số.** Mục III-C chỉ có trung bình cộng.
- **Không tối ưu ngưỡng.** Không thấy mô tả chọn ngưỡng theo F2.
- **Không so với baseline phi hình ảnh.** Dù mục II phê bình Papadamou et al. dùng metadata, bài không thực nghiệm so sánh trực tiếp.

## 7. Glossary cho người mới

| Thuật ngữ | Nghĩa trong ngữ cảnh note này |
|---|---|
| Accuracy chuẩn hoá (normalized accuracy) | `(TPR + TNR) / 2`; trung bình tỉ lệ đúng trên hai lớp, dùng khi dữ liệu mất cân bằng |
| Classifier | Bộ phận đưa ra quyết định cuối từ đặc trưng; ở bài này là SVM |
| CNN (Convolutional Neural Network) | Mạng nơ-ron tích chập, chuyên xử lý ảnh; ở bài này đóng vai trò trích đặc trưng |
| Cross-validation | Chia dữ liệu thành các fold, lần lượt dùng một fold để kiểm tra |
| Early / late fusion | Ghép đặc trưng trước khi học / ghép quyết định sau khi mỗi luồng đã dự đoán |
| Feature extractor | Phần mạng biến đầu vào thô thành vector đặc trưng; không tự đưa ra nhãn |
| Fine-tuning | Khởi tạo từ trọng số đã huấn luyện rồi huấn luyện tiếp toàn bộ hoặc một phần mạng |
| FN / FP | Bỏ sót nội dung độc hại / chặn nhầm nội dung lành mạnh |
| Frame | Một khung hình; luồng "static" lấy 1 khung mỗi giây |
| Macroblock | Vùng nhỏ (thường 8×8 hoặc 16×16 pixel) mà bộ nén xử lý như một đơn vị |
| Motion vector | Vector dịch chuyển của macroblock giữa hai khung hình |
| Optical flow | Trường chuyển động ước lượng dày đặc cho từng pixel; chính xác hơn nhưng đắt hơn motion vector |
| Probability & threshold | Xác suất lớp dương và ngưỡng cắt để ra nhãn; ngưỡng 0,5 là quy ước, không phải chân lý |
| SVM | Support Vector Machine, bộ phân loại tuyến tính/hạt nhân; bài này dùng nó trên đặc trưng CNN |
| Transfer learning | Dùng trọng số học từ tập khác (ImageNet hoặc Pornography) làm điểm khởi đầu |

## 8. Cần kiểm lại

| Ký hiệu | Nội dung | Cách xử lý |
|---|---|---|
| `[?]` | F2 của late fusion theo từng kiến trúc mobile: bài chỉ vẽ trong Fig. 4, không in số | Đọc biểu đồ hoặc xin số từ tác giả nếu cần trích dẫn định lượng |
| `[?]` | Cách SVM sinh "probabilities" trong III-C (Platt scaling? decision score chuẩn hoá?) | Kiểm tra code của tác giả tại repo được nêu ở mục IV |
| `[?]` | Ngưỡng quyết định dùng khi báo accuracy | Không thấy nêu; giả định 0,5 |
| `[?]` | "Low-quality production" được đo bằng gì | Không có định nghĩa; chỉ là nhận xét định tính |
| `[?]` | Ý nghĩa thống kê của mức tăng 2,5–3,4 điểm | Không có kiểm định; cần thận trọng khi phát biểu |

## Phụ lục A. Tóm tắt do AI viết trong hội thoại

Giữ nguyên văn để đối chiếu. Đây **không** phải kết luận của người đọc, và có hai chỗ vượt quá bài báo.

> "Tại sao kết hợp Static + Motion lại thắng đơn luồng? Vì Static (Frames) bắt được bối cảnh/đối tượng nhưng dễ bị lừa bởi lớp vỏ hoạt hình tươi sáng (False Negative) hoặc bắt nhầm cảnh hành động hài hước (False Positive), trong khi Motion bắt được quy luật chuyển động cẩu thả/giật cục đặc trưng của video sản xuất ẩu để bù trừ sai số."

Đính chính:

- "Motion bắt được quy luật chuyển động cẩu thả/giật cục" — bài báo **không** nói vậy. V-D chỉ ghi nhận "motion patterns" giống Elsagate ở một mẫu false positive, và phỏng đoán về "low-quality production". Chưa có phép đo nào về độ giật hay độ mượt.
- "để bù trừ sai số" — cơ chế bù trừ là suy luận, không được kiểm chứng riêng trong bài.

> "Điểm giới hạn của Late Fusion trong bài báo: Phép lấy trung bình cộng đều P1+P2/2 giả định các luồng luôn đóng góp ngang nhau — điều này sụp đổ khi mở rộng sang bài toán đa phương thức (Video + Audio + Transcript), buộc chúng ta phải dùng cơ chế hợp nhất có trọng số động (Attention) để không làm loãng tín hiệu nguy hiểm."

Phần này chính xác về mặt lập luận, nhưng là **suy luận mở rộng**, không phải kết luận của bài báo. Bài báo không thử ba modality và không bàn tới attention.
