---
doc_id: CONCEPT-ARCH-001
title: "Hai thông số W và N trong kiến trúc suy luận cửa sổ trượt"
subtitle: "Cách chọn Window size (W), Frame sampling (N, N_CLIP) và hàm chấm điểm tổ hợp thực nghiệm"
version: "0.1.0"
status: draft
date: "2026-12-06"
language: vi
scope: "Giải thích trực giác, ràng buộc kỹ thuật từ YouTube DASH/HLS và phương pháp đánh giá tổ hợp (W, N_CLIP) trong luồng Audio-Visual"
related: "docs/00-idea.md (mục 2.1, 2.5, 5.3, 5.4, DD-06, DD-10)"
---

# Hai thông số W và N trong kiến trúc suy luận cửa sổ trượt

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation — giải thích nguyên lý thiết kế thông số kiến trúc |
| Đối tượng đọc | Nhóm nghiên cứu, kỹ sư ML và kỹ sư backend/extension |
| Mục tiêu | Hiểu rõ ý nghĩa của $W$, $N$, $N_{\text{CLIP}}$; lý do $W \in [2\text{s}, 6\text{s}]$ và $N_{\text{CLIP}} \mid 16$; và cách dựng bảng chấm điểm chọn cấu hình tối ưu |
| Phạm vi | Cơ chế trích xuất khung hình VideoMAE + CLIP/SigLIP, ràng buộc YouTube DASH/HLS, Safe Start UX và hàm điểm thực nghiệm |
| Không bao gồm | Mã nguồn training loop MIL, cấu hình huấn luyện chi tiết hoặc benchmark phần cứng thực tế |

### Mục lục

- [1. Trực giác cốt lõi: W, N và mật độ khung hình hiệu dụng](#1-trực-giác-cốt-lõi-w-n-và-mật-độ-khung-hình-hiệu-dụng)
- [2. Đồng bộ hai nhánh VideoMAE và CLIP/SigLIP: vì sao N_CLIP là ước của N?](#2-đồng-bộ-hai-nhánh-videomae-và-clipsiglip-vì-sao-n_clip-là-ước-của-n)
- [3. Dùng đặc thù YouTube Streaming (DASH/HLS) để kẹp phạm vi của W](#3-dùng-đặc-thù-youtube-streaming-dashhls-để-kẹp-phạm-vi-của-w)
- [4. Công cụ và công thức chấm điểm tổ hợp (W, N_CLIP)](#4-công-cụ-và-công-thức-chấm-điểm-tổ-hợp-w-n_clip)
- [5. Chuẩn hóa độ phân giải khung hình về 224 × 224](#5-chuẩn-hóa-độ-phân-giải-khung-hình-về-224--224)
- [6. Điểm cần kiểm chứng thực nghiệm](#6-điểm-cần-kiểm-chứng-thực-nghiệm)

---

## 1. Trực giác cốt lõi: W, N và mật độ khung hình hiệu dụng

Trong kiến trúc xử lý video theo thời gian thực, hệ thống không đưa toàn bộ video vào mô hình một lần mà cắt luồng phát thành các cửa sổ trượt nối tiếp nhau:

- **$W$ (Window size, tính bằng giây):** Chiều dài thời gian của một đoạn video được cắt ra để kiểm tra trong một lần suy luận.
- **$N$ (Number of frames):** Số lượng khung hình rời rạc được trích xuất cách đều nhau từ đoạn video dài $W$ giây để nạp vào mô hình AI.

Một đoạn video $4\text{ giây}$ phát ở tốc độ chuẩn $30\text{ FPS}$ chứa $4 \times 30 = 120$ tấm ảnh. Phần lớn các khung hình liên tiếp gần như trùng lặp về mặt ngữ nghĩa, nên mô hình không cần xử lý toàn bộ $120$ ảnh. Thay vào đó, bộ giải mã (Decoder) rút ra đúng $N$ khung hình cách đều nhau (ví dụ $N = 16$).

Mối liên hệ giữa hai thông số được biểu diễn qua **mật độ khung hình hiệu dụng** ($\text{FPS}_{\text{eff}}$):

$$\text{FPS}_{\text{eff}} = \frac{N}{W}$$

Ví dụ, với $N = 16$ và $W = 4\text{s}$, mô hình quan sát video ở mật độ $\frac{16}{4} = 4\text{ FPS}$ (tức mỗi khung hình cách nhau $\Delta t = \frac{W}{N} = 0.25\text{s}$).

![Lấy mẫu khung hình từ 30 FPS sang N = 16](./assets/fig1_frame_sampling_fps.png)

---

## 2. Đồng bộ hai nhánh VideoMAE và CLIP/SigLIP: vì sao N_CLIP là ước của N?

Nhánh thị giác kết hợp hai loại đặc trưng bổ trợ cho nhau:

- **VideoMAE (nhận diện chuyển động / spatio-temporal):** Kiến trúc VideoMAE cố định số lượng khung hình đầu vào là $N = 16$. Do đó $N = 16$ được giữ cố định để đồng bộ tensor đầu vào.
- **CLIP / SigLIP (nhận diện ngữ nghĩa tĩnh / static):** Chịu trách nhiệm bắt các tín hiệu hình ảnh rõ nét trong từng khung hình đơn lẻ (vũ khí, máu me, nhân vật hoạt hình biến tướng).

> **Nguyên tắc tiết kiệm I/O và giải mã:** Từ cửa sổ dài $W$ giây, Decoder chỉ cắt và giải mã đúng $16$ khung hình (chỉ số `0..15`) cho VideoMAE. Nhánh CLIP/SigLIP **tái sử dụng trực tiếp** một tập con trong chính $16$ khung hình này thay vì mở thêm luồng giải mã thứ hai.

Vì nhánh tĩnh lấy mẫu lại từ mảng $16$ phần tử sẵn có, để các khung hình của CLIP rải đều và **đối xứng phủ kín toàn bộ cửa sổ $W$**, số khung hình $N_{\text{CLIP}}$ phải là **ước của $N = 16$** (tức $N_{\text{CLIP}} \in \{1, 2, 4, 8\}$), chứ không phải ước của $W$:

| $N_{\text{CLIP}}$ | Chỉ số chọn từ mảng `[0..15]` | Đặc điểm phân bố | $\text{FPS}_{\text{CLIP}}$ khi $W = 4\text{s}$ |
|---|---|---|---|
| $1$ | `[8]` | Lấy 1 ảnh ngay tâm cửa sổ | $0.25\text{ FPS}$ |
| $2$ | `[4, 12]` | Đối xứng qua 2 nửa cửa sổ | $0.50\text{ FPS}$ |
| $4$ | `[2, 6, 10, 14]` | Chia đều 4 phần tư, giữ nguyên khoảng cách đều | $1.00\text{ FPS}$ |
| $8$ | `[0, 2, 4, 6, 8, 10, 12, 14]` | Lấy cách 1 bỏ 1 | $2.00\text{ FPS}$ |

Nếu chọn một số không chia hết $16$ (ví dụ $N_{\text{CLIP}} = 3$), khoảng cách giữa các chỉ số sẽ bị lệch (như `0, 5, 11` có bước nhảy `5` và `6`), làm mất tính đối xứng thời gian quanh tâm cửa sổ.

![Tại sao N_CLIP là ước của N = 16](./assets/fig2_nclip_divisors.png)

---

## 3. Dùng đặc thù YouTube Streaming (DASH/HLS) để kẹp phạm vi của W

YouTube không truyền toàn bộ tệp MP4 về trình duyệt mà sử dụng giao thức **Adaptive Bitrate Streaming (DASH/HLS)**: video được cắt thành nhiều phân đoạn độc lập (chunks/segments) kết hợp cơ chế tải đệm trước (**Look-ahead Buffer**). Đặc thù truyền tải này cùng với yêu cầu UX tạo ra hai ngưỡng kẹp cho $W$:

![Cơ chế YouTube Streaming DASH/HLS và trích xuất cửa sổ W](./assets/fig3_youtube_dash_window_extraction.png)

### Chặn dưới: $W_{\min} \approx 2\text{ giây}$

1. **Chuẩn phân mảnh của DASH/HLS:** Mỗi chunk trên YouTube thường dài từ $2\text{–}5\text{ giây}$ và bắt đầu bằng một khung hình khóa (I-frame / keyframe). Nếu đặt $W < 2\text{s}$ (chẳng hạn $0.5\text{s}$), đoạn cắt thường không chứa trọn vẹn chu kỳ keyframe mới để giải mã độc lập, đồng thời làm tăng vọt tần suất request từ Extension gửi lên Backend API.
2. **Ngưỡng hoàn chỉnh hành động:** Một hành vi bạo lực hoặc kinh dị có ngữ nghĩa nhận diện được (vung tay đánh, rút vũ khí) cần tối thiểu $1.5\text{–}2\text{ giây}$ để hình thành quỹ đạo chuyển động rõ ràng.

### Chặn trên: $W_{\max} \approx 5\text{–}6\text{ giây}$

1. **Ràng buộc Safe Start UX ($1\text{–}2\text{ giây}$ đầu):** Khi người dùng mở video, Extension tạm dừng trình phát và hiển thị màn hình kiểm tra trong $1\text{–}2\text{s}$ đầu để chấm điểm cửa sổ $W_1$ trước khi cho phát. Nếu $W$ quá lớn (ví dụ $10\text{–}15\text{s}$), trình duyệt mất nhiều thời gian tải đủ $10\text{–}15\text{s}$ buffer đầu tiên, đẩy thời gian chờ vượt quá ngưỡng chịu đựng của người dùng ($> 2\text{–}3\text{s}$).
2. **Chống loãng tín hiệu (Signal Dilution):** Trong các video Elsagate hoặc XD-Violence, phân đoạn độc hại thường chỉ kéo dài $2\text{–}4\text{ giây}$. Nếu $W = 10\text{s}$, phần lớn thời lượng ($6\text{–}8\text{s}$ lành mạnh) sẽ làm loãng vector đặc trưng trung bình của cửa sổ đó.

**Miền khảo sát đề xuất:** $W \in [2\text{s}, 6\text{s}]$, thử nghiệm tại 3 mốc **$2\text{s}, 4\text{s}, 6\text{s}$**.

---

## 4. Công cụ và công thức chấm điểm tổ hợp (W, N_CLIP)

Thay vì chọn cảm tính giữa "chính xác cao nhưng trễ lớn" và "nhanh nhưng dễ bỏ sót", quá trình chọn cặp $(W, N_{\text{CLIP}})$ cần dựa trên **Benchmark Script** chạy trên tập kiểm thử (như tập Test có nhãn khung hình của XD-Violence) theo 3 tiêu chí:

1. **Chất lượng phân loại ($Q$):** Sử dụng **Macro PR-AUC** (đánh giá độ nhạy trên toàn dải ngưỡng khi dữ liệu mất cân bằng) hoặc **Macro $F_2$-score** (đặt trọng số Recall cao gấp đôi Precision để hạn chế bỏ sót cảnh nguy hiểm).
2. **Tổng độ trễ trên mỗi cửa sổ ($T_{\text{total}}$) & Điều kiện loại trực tiếp (Hard Constraint):**
   Đo bằng `time.perf_counter()` trên GPU mục tiêu (gồm giải mã khung hình + VideoMAE + CLIP/SigLIP + Audio + Fusion). Theo cơ chế Look-ahead Buffering, cửa sổ phải xử lý xong trước khi con trỏ phát chạy tới; mọi cấu hình vi phạm ngân sách thời gian thực (ví dụ $T_{\text{total}} > 500\text{ms}$ hoặc $\text{RTF} = \frac{T_{\text{total}}}{W} > 0.15$) sẽ bị loại trực tiếp.
3. **Hàm điểm tổng hợp (Composite Utility Score):**

$$\text{Score}(W, N_{\text{CLIP}}) = \text{Macro PR-AUC} - \lambda \cdot \left(\frac{T_{\text{total}}}{W}\right)$$

Trong đó $\text{RTF} = \frac{T_{\text{total}}}{W}$ là **Hệ số tải thời gian thực (Real-time Factor)** (tỷ lệ thời gian GPU bận để xử lý $1\text{ giây}$ video) và $\lambda \in [0.1, 0.2]$ là hệ số phạt độ trễ.

### Bảng mẫu ghi nhận thực nghiệm (Ablation Table)

> [!NOTE]
> Các con số dưới đây là **số liệu minh họa giả lập** dùng để mô tả cách đọc bảng và áp dụng quy tắc loại/chọn; khi triển khai thực tế cần thay bằng kết quả đo trực tiếp từ GPU của dự án.

| Tổ hợp $(W, N_{\text{CLIP}})$ | FPS VideoMAE ($16/W$) | FPS CLIP ($N_{\text{CLIP}}/W$) | Độ trễ $T_{\text{total}}$ (ms) | Hệ số tải ($T_{\text{total}}/W$) | Macro PR-AUC | Trạng thái |
|---|---|---|---|---|---|---|
| $(2\text{s}, 8)$ | $8.0$ | $4.0$ | $620\text{ms}$ | $0.310$ | $0.825$ | Loại ($T_{\text{total}} > 500\text{ms}$) |
| $(2\text{s}, 4)$ | $8.0$ | $2.0$ | $410\text{ms}$ | $0.205$ | $0.818$ | Đạt ngưỡng $T_{\text{total}}$, vượt $\text{RTF} > 0.15$ |
| **$(4\text{s}, 4)$** | **$4.0$** | **$1.0$** | **$230\text{ms}$** | **$0.058$** | **$0.812$** | **Cân bằng tối ưu (minh họa)** |
| $(4\text{s}, 2)$ | $4.0$ | $0.5$ | $180\text{ms}$ | $0.045$ | $0.785$ | Đạt |
| $(6\text{s}, 4)$ | $2.67$ | $0.67$ | $235\text{ms}$ | $0.039$ | $0.760$ | Đạt (nguy cơ loãng tín hiệu) |

---

## 5. Chuẩn hóa độ phân giải khung hình về 224 × 224

Video trên YouTube thường có độ phân giải 720p ($1280 \times 720$) hoặc 1080p ($1920 \times 1080$), nhưng mọi khung hình đi vào mô hình đều được chuẩn hóa về **$224 \times 224$ pixel**. Đây là kích thước đầu vào chuẩn (Input Resolution) của mạng nơ-ron tiền huấn luyện, xuất phát từ 3 lý do kỹ thuật:

### 5.1 Ràng buộc kiến trúc của mô hình tiền huấn luyện (ViT)

Cả **VideoMAE** và **CLIP/SigLIP** đều dùng kiến trúc **Vision Transformer (ViT)** tiền huấn luyện trên ảnh $224 \times 224$:

- Ảnh $224 \times 224$ được cắt thành các ô vuông (patch) kích thước $16 \times 16$ pixel, tạo thành đúng $\frac{224}{16} \times \frac{224}{16} = 14 \times 14 = 196$ token không gian.
- Mô hình lưu một bảng **mã hóa vị trí (Positional Embedding)** cố định cho đúng $196$ vị trí này. Nếu đưa thẳng ảnh 1080p vào, số token tăng vọt lên hơn $8.100$ token, làm lệch cấu trúc ma trận của mô hình.

![Cách ViT chia ảnh 224x224 thành 196 token không gian](./assets/fig5_vit_patch_tokenization.png)

### 5.2 Chi phí tính toán bậc hai của Self-Attention

Cơ chế **Self-Attention** tính tương tác giữa mọi cặp token nên độ phức tạp bộ nhớ và thời gian tăng theo **bình phương số token ($O(L^2)$)**:

- **Ở mức $224 \times 224$:** Với $16$ khung hình (VideoMAE dùng tubelet thời gian độ sâu $2$), mô hình xử lý $8 \times 196 = 1.568$ token — chạy mất khoảng $100\text{–}200\text{ms}$ trên GPU tầm trung.
- **Ở mức 1080p ($1920 \times 1080$):** Số lượng token mỗi khung hình tăng gấp ~41 lần ($> 8.100$ token/frame), khiến chi phí tính toán Attention tăng gấp $41^2 \approx 1.681$ lần, gây tràn VRAM và phá vỡ khả năng suy luận thời gian thực.

### 5.3 Mắt mô hình cần "Ngữ nghĩa & Hành động", không cần "Độ sắc nét"

Mục tiêu của hệ thống là nhận diện hành động đánh nhau, nổ bom, máu me hoặc nhân vật hoạt hình biến dạng — không phải đọc chữ nhỏ li ti. Ở kích thước $224 \times 224$, cấu trúc vật thể, bảng màu và quỹ đạo chuyển động được giữ lại đủ để phân loại chính xác.

### 5.4 Quy trình 3 bước chuẩn hóa luồng video

Khi Extension bắt được luồng video trên trình duyệt (dù người dùng đang xem 480p, 720p hay 1080p), pipeline tiền xử lý thực hiện theo 3 bước (mô phỏng qua [simulate_frame_preprocessing.py](file:///d:/Scripting/childsafe-avt-classfier/scripts/simulate_frame_preprocessing.py)):

1. **Rút gọn chất lượng tải:** Extension ưu tiên chọn stream thấp nhất của YouTube (thường là 360p hoặc 480p) để tiết kiệm băng thông mạng và giải mã nhanh hơn.
2. **Resize & Center Crop:** Thu nhỏ cạnh ngắn của khung hình về $256\text{ pixel}$ (giữ nguyên tỷ lệ khung hình), sau đó cắt phần trung tâm ra đúng $224 \times 224\text{ pixel}$.
3. **Chuẩn hóa màu (Normalize):** Chuyển giá trị điểm ảnh từ `[0, 255]` sang dải chuẩn hóa theo `mean` và `std` của mô hình trước khi ghép $16$ khung hình thành tensor `(3, 16, 224, 224)` nạp vào VideoMAE.

![Mô phỏng quy trình 3 bước chuẩn hóa về 224x224](./assets/fig4_preprocessing_224x224_pipeline.png)

### 5.5 Giải phẫu Tensor đầu vào `16 × 3 × 224 × 224` (ý nghĩa con số 3)

Con số **3** trong `16 × 3 × 224 × 224` là **3 kênh màu RGB (Red, Green, Blue)** của ảnh màu kỹ thuật số:

- Mỗi khung hình không phải một bảng số 2 chiều phẳng mà được chồng từ 3 lớp ma trận kích thước $224 \times 224$: **Red**, **Green** và **Blue** (`3 × 224 × 224`). Tại cùng tọa độ $(x, y)$, sự pha trộn 3 giá trị `(R, G, B)` tạo nên màu sắc của điểm ảnh đó.
- Khi gom **16 khung hình** liên tiếp của một cửa sổ trượt lại với nhau, dữ liệu đầu vào trở thành một **4D Tensor** kích thước `16 × 3 × 224 × 224` (tương ứng `(T, C, H, W)`). Một số thư viện PyTorch như VideoMAE hoán đổi trục kênh màu lên đầu thành `3 × 16 × 224 × 224` (`(C, T, H, W)`), nhưng bản chất dữ liệu vẫn giữ nguyên: 16 ảnh, 3 kênh màu, độ phân giải $224 \times 224$.

![Minh họa 3D Tensor 16x3x224x224 và 3 lớp màu RGB](./assets/fig6_tensor_16x3x224x224_3d.png)

### 5.6 Biến đổi kích thước Tensor qua hai nhánh VideoMAE và CLIP/SigLIP

Sau bước tiền xử lý, cửa sổ video trở thành khối tensor chung kích thước `16 × 3 × 224 × 224` và đi song song vào hai nhánh thị giác:

| Nhánh | Kích thước đầu vào | Đầu ra trung gian | Phép gom (Pooling) | Đầu ra cuối của cửa sổ |
|---|---|---|---|---|
| **VideoMAE (Chuyển động)** | `16 × 3 × 224 × 224` (hoặc `3 × 16 × 224 × 224`) | — | Nội tại trong mô hình | **`1 × 768`** (đại diện chuyển động) |
| **CLIP / SigLIP (Ngữ nghĩa tĩnh)** | `N_CLIP × 3 × 224 × 224` | `N_CLIP × 768` (mỗi ảnh 1 vector 768 chiều) | **Mean Pooling** theo trục khung hình ($\frac{1}{N_{\text{CLIP}}}\sum v_i$) | **`1 × 768`** (đại diện ngữ nghĩa tĩnh) |

Điểm cần lưu ý để tránh nhầm lẫn: **CLIP/SigLIP xử lý từng ảnh độc lập**, nên đầu ra ngay sau encoder là $N_{\text{CLIP}}$ vector 768 chiều chứ chưa phải 1 vector duy nhất. Phép **Mean Pooling** (lấy trung bình cộng theo chiều khung hình) giúp nén $N_{\text{CLIP}}$ vector này về cùng kích thước `1 × 768` để đồng bộ với nhánh VideoMAE trước khi đi qua tầng hợp nhất đa phương thức với Audio.

![Sơ đồ biến đổi kích thước Tensor qua VideoMAE và CLIP/SigLIP](./assets/fig7_dual_branch_tensor_flow.png)

---

## 6. Điểm cần kiểm chứng thực nghiệm

- Đối chiếu với câu hỏi mở `A-03` và `A-05` trong `docs/00-idea.md`: đo $T_{\text{total}}$ thực tế (bao gồm cả overhead giải mã + mạng từ Extension về Backend API) để chốt ngưỡng cứng $500\text{ms}$ và $\text{RTF} \le 0.15$.
- Đối chiếu với `A-16`: kiểm tra xem luồng `faster-whisper` (Transcript) có hoàn thành kịp trong cửa sổ $W \in [2\text{s}, 6\text{s}]$ hay cần gom nhiều cửa sổ nhỏ hơn khi chạy ASR.
- Đồng bộ lại mô tả khoảng nhìn trước `5–10 giây` trong `docs/00-idea.md` nếu thí nghiệm chốt $W \le 6\text{s}$.
