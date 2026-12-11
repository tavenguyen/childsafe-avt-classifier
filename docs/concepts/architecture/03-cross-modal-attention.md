---
doc_id: CONCEPT-ARCH-003
title: "Cross-Modal Attention: Động lực, Quy trình 4 bước và Ràng buộc trực tuyến"
subtitle: "Từ kiểm chứng chéo Audio–Visual đến Causal Masking khi chạy online trên Extension"
version: "0.2.0"
status: draft
date: "2026-12-06"
language: vi
scope: "Động lực kiểm chứng chéo, nguyên nhân lệch pha Audio–Visual, quy trình 4 bước Cross-Modal Attention và hai kỹ thuật khóa tương lai khi chạy trực tuyến"
related: "docs/00-idea.md (mục 3.6, DD-04, DD-17), docs/concepts/architecture/00-architecture-overview.md, docs/concepts/architecture/04-look-ahead-buffering.md, docs/concepts/architecture/05-visual-fusion-and-causal-conv1d.md, docs/concepts/architecture/06-weakly-supervised-mil-and-topk-head.md, papers/Multimodal Transformer for Unaligned Multimodal Language Sequences (MulT).pdf"
---

# Cross-Modal Attention: Động lực, Quy trình 4 bước và Ràng buộc trực tuyến

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation — ghi chú theo mạch hỏi–đáp |
| Đối tượng đọc | Nhóm nghiên cứu và kỹ sư ML |
| Mục tiêu | Hiểu lý do hai nhánh Visual–Audio phải kiểm chứng chéo, quy trình 4 bước Cross-Modal Attention và cách xử lý khi chạy trực tuyến (không có dữ liệu tương lai) |
| Phạm vi | Động lực thiết kế, lệch pha thời gian, `Conv1D` + `Positional Encoding`, $Q/K/V$ nhân quả và Teacher–Student Causal Convolution |
| Liên quan | Tiền xử lý Visual + Causal `Conv1D`: [05-visual-fusion-and-causal-conv1d.md](./05-visual-fusion-and-causal-conv1d.md) · Đầu ra MIL: [06-weakly-supervised-mil-and-topk-head.md](./06-weakly-supervised-mil-and-topk-head.md) · Look-ahead: [04-look-ahead-buffering.md](./04-look-ahead-buffering.md) |

### Mục lục

- [1. Vì sao cần Cross-Modal Attention, không để hai nhánh chạy độc lập?](#1-vì-sao-cần-cross-modal-attention-không-để-hai-nhánh-chạy-độc-lập)
- [2. Vì sao pipeline Audio và Visual lại lệch pha nhau?](#2-vì-sao-pipeline-audio-và-visual-lại-lệch-pha-nhau)
- [3. Quy trình 4 bước của Cross-Modal Attention](#3-quy-trình-4-bước-của-cross-modal-attention)
- [4. Ranh giới Đóng băng (Frozen) và Tự huấn luyện (Trainable)](#4-ranh-giới-đóng-băng-frozen-và-tự-huấn-luyện-trainable)

---

## 1. Vì sao cần Cross-Modal Attention, không để hai nhánh chạy độc lập?

Nếu nhánh Hình ảnh và nhánh Âm thanh phân loại riêng rồi mới cộng điểm ở bước cuối (Late Fusion đơn giản), hai luồng dữ liệu không trao đổi ngữ cảnh với nhau trước khi ra quyết định. Cách làm này vấp phải ba tình huống lỗi thực tế:

1. **Mù thị giác nhưng thính giác rõ ràng:** Video quay ban đêm tối om, camera rung nhòe, hoặc cảnh đánh nhau xảy ra sau vật cản khuất tầm nhìn. Nhánh Hình ảnh trả về điểm an toàn cao, trong khi âm thanh ngay lúc đó có tiếng nổ lớn kèm tiếng la hét thất thanh. Nếu nhánh Hình ảnh không lấy tín hiệu cảnh báo từ Âm thanh, cửa sổ đó sẽ bị bỏ sót (False Negative).
2. **Giả mạo thị giác nhưng thính giác tố cáo (thường gặp ở Elsagate):** Khung hình chiếu các nhân vật hoạt hình quen thuộc như Elsa hay Spiderman đứng cạnh nhau trông vô hại, nhưng nhạc nền là âm thanh rùng rợn hoặc tiếng khóc ré lên để hù dọa trẻ nhỏ. Nhìn ảnh đơn lẻ rất dễ đoán nhầm là hoạt hình lành mạnh; mô hình cần đối chiếu sang luồng âm thanh mới phát hiện được bản chất độc hại.
3. **Giải oan cho cảnh "giả bạo lực" (giảm báo động giả):** Hai người đùa giỡn vật lộn hoặc chơi thể thao va chạm mạnh tạo ra quỹ đạo chuyển động giống đánh nhau ở nhánh Hình ảnh, nhưng âm thanh đi kèm lại là tiếng cười đùa và tiếng cổ vũ. Đối chiếu sang Âm thanh giúp hệ thống nhận ra bối cảnh an toàn thay vì chặn nhầm video (False Positive).

Vì vậy, hai pipeline phải kiểm chứng chéo lẫn nhau ở tầng đặc trưng trước khi tầng phân loại đưa ra xác suất cuối.

---

## 2. Vì sao pipeline Audio và Visual lại lệch pha nhau?

Ngay cả khi cùng cắt từ một cửa sổ thời gian $W$, tín hiệu Hình ảnh và Âm thanh hiếm khi khớp nhau từng nhịp một vì hai nguyên nhân chính:

- **Khác biệt về tần số lấy mẫu (Sampling Rate):** Hai luồng được đo trên hai thang thời gian rất khác nhau. Hình ảnh lấy mẫu thưa theo khung hình/giây (ví dụ $4\text{ FPS}$ với $N = 16, W = 4\text{s}$), còn Âm thanh lấy mẫu dày đặc ở mức $16.000\text{ Hz}$ rồi nén qua các lát cắt phổ tần số Log-Mel. Khi cắt thành các cửa sổ trượt cố định, ranh giới thời gian giữa một khung hình và một lát phổ âm thanh không khớp nhau tuyệt đối.
- **Cố tình chỉnh sửa để lách kiểm duyệt:** Người đăng tải nội dung độc hại thường tách rời hoặc làm lệch nhịp giữa tiếng và hình để đánh lừa các bộ lọc đối chiếu cứng theo từng giây, chẳng hạn ghép âm thanh kinh dị vào đoạn hình tĩnh lặng hoặc tắt tiếng ngay tại khung hình bạo lực.

![Vì sao cần Cross-Modal Attention: Lệch pha thời gian và Kiểm chứng chéo](./assets/fig10_audio_visual_misalignment.png)

---

## 3. Quy trình 4 bước của Cross-Modal Attention

Kiến trúc hợp nhất đa phương thức (tham chiếu MulT, `papers/Multimodal Transformer for Unaligned Multimodal Language Sequences (MulT).pdf`) xử lý hai chuỗi đặc trưng Hình ảnh ($X_V$) và Âm thanh ($X_A$) theo bốn bước tuần tự:

1. **Bước 1 — Đồng bộ chiều và vị trí (`Conv1D` + `Positional Encoding`).**
2. **Bước 2 — Tạo Query, Key, Value chéo ($Q, K, V$).**
3. **Bước 3 — Tính Attention Map và căn chỉnh chuỗi (kèm khóa nhân quả trực tuyến).**
4. **Bước 4 — Cộng dư, chuẩn hóa và hợp nhất đầu ra.**

### 3.1 Bước 1 — Đồng bộ chiều và vị trí (`Conv1D` + `Positional Encoding`)

Hai chuỗi đầu vào đã được gộp nội bộ Thị giác và chiếu ở bước trước (chi tiết tại [05-visual-fusion-and-causal-conv1d.md](./05-visual-fusion-and-causal-conv1d.md)): $X_V \in \mathbb{R}^{T \times 1536}$ (ghép `LayerNorm` của VideoMAE `768` và CLIP `768`) và $X_A \in \mathbb{R}^{T \times 768}$ (AST kèm cờ khuyết âm thanh). Trước khi tương tác chéo, mỗi chuỗi đi qua hai lớp đệm:

- **Tích chập 1D nhân quả ($\text{Causal Conv1D}$):** Lớp này làm hai việc cùng lúc. Thứ nhất, cửa sổ trượt (`kernel_size = 3`, **Left Causal Padding** chỉ gom $[t-2, t-1, t]$) làm mượt ngữ cảnh quá khứ lân cận mà không nhìn trộm $t+1$ và giữ nguyên độ dài $T$ (không Max Pooling). Thứ hai, nó chiếu cả hai luồng về cùng một số chiều ẩn chuẩn $d = 256$, tạo ra $\tilde{X}_V, \tilde{X}_A \in \mathbb{R}^{T \times 256}$ để nhân ma trận với nhau ở các bước sau.

![Bước 1a: Conv1D gom ngữ cảnh lân cận và đồng bộ chiều d](./assets/fig11_conv1d_shape_and_kernel.png)

- **Mã hóa vị trí ($\text{Positional Encoding}$):** Vì Transformer xử lý song song toàn bộ chuỗi thay vì đọc tuần tự từng bước, mô hình tự thân không biết đoạn nào diễn ra trước, đoạn nào diễn ra sau. Cộng thêm ma trận $\text{PE} \in \mathbb{R}^{T \times d}$ (tạo từ các sóng sin/cosin có tần số khác nhau) giúp giữ nguyên kích thước $(T \times d)$ nhưng gắn cho mỗi bước $t$ một dấu thời gian duy nhất.

![Bước 1b: Positional Encoding gắn dấu thời gian cho từng vị trí](./assets/fig12_positional_encoding_explained.png)

### 3.2 Bước 2 — Tạo Query, Key, Value chéo

Sau khi có hai chuỗi cùng chiều $\hat{X}_V$ và $\hat{X}_A$, mô hình tách vai trò tương tác theo từng chiều (ví dụ chiều Hình ảnh sang hỏi Âm thanh):

- **Query ($Q_V = \hat{X}_V W_Q$):** Đại diện cho câu hỏi xuất phát từ luồng Hình ảnh (cảnh này đang có rủi ro gì?).
- **Key ($K_A = \hat{X}_A W_K$) và Value ($V_A = \hat{X}_A W_V$):** Đại diện cho chỉ mục và nội dung đặc trưng của luồng Âm thanh để Hình ảnh đối chiếu và rút thông tin về.

Chiều ngược lại (Âm thanh hỏi Hình ảnh) thực hiện đối xứng với $Q_A, K_V, V_V$.

### 3.3 Bước 3 — Tính Attention Map và nút thắt chạy trực tuyến (Online)

Về mặt toán học, ma trận trọng số chú ý được tính qua tích vô hướng có chuẩn hóa:

$$\mathrm{Attn}_{A \rightarrow V} = \mathrm{Softmax}\!\left(\frac{Q_V K_A^\top}{\sqrt{d_k}} + M_{\mathrm{causal}}\right) V_A$$

Trong bài báo **MulT** gốc, mô hình chạy ngoại tuyến (offline) nên mỗi cửa sổ được phép nhìn cả quá khứ lẫn tương lai. Khi đưa lên Extension chạy **trực tuyến (online)**, tại thời điểm trình duyệt phát ở cửa sổ số 3, dữ liệu của cửa sổ 4 và 5 chưa tải tới. Nếu bắt mô hình chờ tương lai, luồng phát sẽ bị treo.

Hai kỹ thuật dưới đây giải quyết nút thắt này:

1. **Mặt nạ nhân quả (Causal Attention Masking):** Trước khi qua Softmax, hệ thống áp ma trận mặt nạ tam giác trên $M_{\mathrm{causal}}$ gán giá trị $-\infty$ cho toàn bộ các ô tương lai ($j > i$). Sau Softmax, trọng số chú ý tới cửa sổ 4 và 5 tự động về $0$. Cửa sổ Hình ảnh số 3 lúc này chỉ mượn thông tin từ các cửa sổ Âm thanh số 1, 2 và 3 (hiện tại và quá khứ trong bộ đệm).
   - *Ví dụ lệch pha:* Nếu tiếng súng nổ ở cửa sổ 3 nhưng hình ảnh bạo lực tới cửa sổ 4 mới xuất hiện, ngay tại cửa sổ 3 nhánh Audio đã tự cảnh báo; khi trình duyệt chạy tới cửa sổ 4, Hình ảnh số 4 nhìn ngược quá khứ lấy được tiếng súng ở cửa sổ 3 để xác nhận chéo.
2. **Tích chập nhân quả 1D và Chưng cất tri thức (từ XD-Violence):** Mạng gốc (HL-Net) nhìn toàn bộ video nên không chạy trực tuyến được, tác giả bổ sung nhánh **HLC Approximator** chỉ đệm dữ liệu về bên trái (quá khứ $[t-k, \dots, t]$). Lúc huấn luyện offline, mạng đầy đủ đóng vai **Thầy (Teacher)** đưa ra dự đoán chuẩn $C^P$, còn mạng nhân quả đóng vai **Trò (Student)** học bắt chước phân phối của Thầy qua hàm mất mát $\mathcal{L}_{\mathrm{Distill}}$. Nhờ vậy khi chạy thật trên Extension, mạng Student chỉ dùng dữ liệu quá khứ vẫn giữ được độ nhạy gần tương đương mạng nhìn toàn cục.

### 3.4 Bước 4 — Cộng dư, chuẩn hóa và hợp nhất

Kết quả $\mathrm{Attn}_{A \rightarrow V}$ được cộng lại với chuỗi gốc qua kết nối tắt ($\hat{X}_V + \mathrm{Attn}_{A \rightarrow V}$), đi qua `LayerNorm` và mạng `Feed-Forward` để tạo ra biểu diễn giàu ngữ cảnh $Z_{A \rightarrow V} \in \mathbb{R}^{T_V \times d}$, sẵn sàng đưa vào tầng phân loại đa nhãn.

![Bước 2-4 Cross-Modal Attention và Causal Masking khi chạy trực tuyến](./assets/fig13_cross_modal_qkv_causal_mask.png)

---

## 4. Ranh giới Đóng băng (Frozen) và Tự huấn luyện (Trainable)

Khối Cross-Modal Attention và toàn bộ các tầng phía sau nó là phần mô hình thực sự được huấn luyện trên dữ liệu của dự án. Pipeline được tách thành hai nửa rõ ràng:

### 4.1 Phần Đóng băng (Frozen — chỉ rút trích 1 lần, không train)

- **Nhánh Visual:** VideoMAE và CLIP/SigLIP.
- **Nhánh Audio:** AST (hoặc CLAP/VGGish).

Các encoder tiền huấn luyện này chỉ chạy một lần để chuyển video và âm thanh thô thành các ma trận vector đặc trưng lưu sẵn trên ổ đĩa, giữ vai trò "người phiên dịch thô" đã biết nhận diện vật thể, chuyển động và âm thanh nói chung.

### 4.2 Phần Tự Huấn Luyện (Trainable — học trên dữ liệu rủi ro của dự án)

Mọi lớp mạng nằm sau bước trích xuất vector đều được khởi tạo và cập nhật trọng số trên tập dữ liệu gộp (*XD-Violence* + *Elsagate* + *Pornography-2k* + *Disturbed YouTube for Kids*):

1. **Lớp Chiếu & Tiền xử lý chuỗi (`Conv1D` + Linear Projection):** Gom ngữ cảnh lân cận và chiếu vector của VideoMAE, CLIP và Audio về cùng một kích thước chuẩn $d$.
2. **Khối Hợp nhất Đa phương thức (Causal Cross-Modal Attention):** Huấn luyện các ma trận $W_Q, W_K, W_V$ cùng mạng Feed-Forward để học mối liên hệ giữa hình và tiếng trên miền dữ liệu rủi ro (như tiếng súng đi kèm cảnh bạo lực, hay nhạc kinh dị ghép vào hoạt hình trá hình).
3. **Khối Xử lý Thời gian Nhân quả (Causal Temporal Layer — 1D Causal Conv / Causal Transformer):** Xâu chuỗi diễn biến của các cửa sổ quá khứ và hiện tại mà không nhìn trước tương lai.
4. **Đầu ra Phân loại Đa nhãn (Multi-label MIL Classification Head):** Lớp Linear cuối kết hợp Sigmoid, **Top-K MIL Pooling** và **Masked Binary Cross-Entropy Loss** để chấm điểm xác suất cho 3 nhãn mục tiêu (**Bạo lực**, **Kinh dị/Ám ảnh**, **Nội dung nhạy cảm**) trên từng cửa sổ trượt.

![Ranh giới phần Đóng băng Frozen và phần Tự huấn luyện Trainable](./assets/fig15_frozen_vs_trainable_split.png)
