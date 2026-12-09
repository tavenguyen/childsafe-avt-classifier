---
doc_id: DATA-001
title: "Quyền sử dụng, bảo vệ dữ liệu và trích dẫn Dataset"
version: "0.1.0"
status: active
date: "2026-12-09"
language: vi
scope: "Quy định bảo vệ bản quyền 4 bộ dữ liệu huấn luyện, cấu trúc giao thức gốc và trích dẫn tác giả chuẩn học thuật"
related: "docs/00-idea.md (mục 3.2, 3.3, 3.7, 8)"
---

# Quyền sử dụng, bảo vệ dữ liệu và trích dẫn Dataset

## 1. Chính sách bảo vệ quyền dữ liệu

> [!CAUTION]
> **Không đưa dữ liệu thô lên repository công khai.**
> Toàn bộ 4 bộ dữ liệu nghiên cứu đã được cấp quyền hoặc tải về phục vụ nghiên cứu nội bộ. Các tệp video gốc (`.mp4`), âm thanh (`.wav`, `.mp3`), tensor đặc trưng (`.pt`, `.npy`), danh sách/nhãn gốc (`.json`, `.txt`) đều bị chặn bởi [.gitignore](../.gitignore) và **không được tái phân phối** dưới bất kỳ hình thức nào.

Mọi người đóng góp vào dự án phải:
- Lưu dữ liệu cục bộ hoặc trên không gian lưu trữ riêng tư (Google Drive / máy chủ huấn luyện cá nhân).
- Chỉ lưu mã nguồn tiền xử lý, cấu hình đường dẫn và tài liệu kỹ thuật trên Git.
- Trích dẫn đầy đủ tác giả gốc của từng bộ dữ liệu trong mọi báo cáo, luận văn hoặc ấn phẩm công bố.

---

## 2. Chi tiết 4 bộ dữ liệu và trích dẫn bắt buộc

### 2.1 XD-Violence

- **Vai trò trong dự án:** Nguồn chính cho nhãn **Violence** (4.754 video chưa cắt gọt, 217 giờ, có âm thanh).
- **Trích dẫn chuẩn (BibTeX):**

```bibtex
@inproceedings{Wu2020not,
  title={Not only Look, but also Listen: Learning Multimodal Violence Detection under Weak Supervision},
  author={Wu, Peng and Liu, Jing and Shi, Yujia and Sun, Yujia and Shao, Fangtao and Wu, Zhaoyang and Yang, Zhiwei},
  booktitle={European Conference on Computer Vision (ECCV)},
  year={2020}
}
```

### 2.2 Pornography-2k

- **Vai trò trong dự án:** Nguồn chính cho nhãn **NSFW/Sexual**.
- **Quy mô & Cấu trúc gốc:**
  - Phiên bản mở rộng của Pornography-800 [1], gồm gần **140 giờ** với **1.000 video pornographic** (`vPorn[NUMBER].mp4`) và **1.000 video non-pornographic** (`vNonPorn[NUMBER].mp4`, `NUMBER = 000001..001000`), thời lượng từ 6 giây đến 33 phút.
  - **Giao thức đánh giá gốc:** 5×2-fold cross-validation (`Fold[N]x1`, `Fold[N]x2` với `N = 1..5`, các tệp `s[N]_positive_*.txt`, `s[N]_negative_*.txt`).
  - **Thước đo gốc:** Normalized Accuracy $\text{ACC} = \frac{\text{TPR} + \text{TNR}}{2}$ và $F_2$-score ($\beta = 2$).
- **Trích dẫn chuẩn:**
  - D. Moreira, S. Avila, M. Perez, D. Moraes, V. Testoni, E. Valle, S. Goldenstein, A. Rocha, *"Pornography classification: The hidden clues in video space-time"*, Forensic Science International, vol. 268, pp. 46–61, 2016, DOI: `10.1016/j.forsciint.2016.09.010`.
  - [1] S. Avila, N. Thome, M. Cord, E. Valle, A. Araújo, *"Pooling in image representation: the visual codeword point of view"*, Computer Vision and Image Understanding (CVIU), vol. 117, pp. 453–465, 2013, DOI: `10.1016/j.cviu.2012.09.007`.

### 2.3 Elsagate Dataset

- **Vai trò trong dự án:** Nguồn chính cho nhãn **Disturbing/Horror** trên miền hoạt hình (1.396 video Elsagate + 1.898 video không nhạy cảm, 285 giờ).
- **Quyền sử dụng:** Được cấp quyền truy cập riêng tư qua Google Drive bởi tác giả **Sandra Avila** (`avilas@unicamp.br`), yêu cầu trích dẫn bắt buộc trên mọi ấn phẩm sử dụng bộ dữ liệu. Repo chính thức: [AkariUeda/DLAforElsagate](https://github.com/AkariUeda/DLAforElsagate).
- **Trích dẫn chuẩn (BibTeX):**

```bibtex
@inproceedings{ishikawa2019dlaelsagate,
  title={Combating the {Elsagate} Phenomenon: {D}eep Learning Architectures for Disturbing Cartoons},
  author={Akari Ishikawa and Edson Bollis and Sandra Avila},
  booktitle={7th IAPR/IEEE International Workshop on Biometrics and Forensics (IWBF)},
  year={2019}
}
```

### 2.4 Disturbed YouTube for Kids

- **Vai trò trong dự án:** Đóng góp nhánh **Disturbing** cho nhãn **Disturbing/Horror** (không dùng nhánh Restricted cho NSFW/Sexual).
- **Cấu trúc 5 tệp JSON gốc:**
  1. `groundtruth_videos.json`: **4.797** video gán tay theo 4 lớp (`1.513 suitable`, `929 disturbing`, `419 restricted`, `1.936 irrelevant` trong trường `classification_label`).
  2. `elsagate_related_videos.json`: 233K video liên quan Elsagate (1K seed + 232K recommended).
  3. `other_child_related_videos.json`: 155K video thiếu nhi khác (2K seed + 153K recommended).
  4. `random_videos.json`: 482K video ngẫu nhiên (8K seed + 474K recommended).
  5. `popular_videos.json`: 11K video phổ biến (500 seed + 10.5K recommended, thu thập 18–21/11/2018).
- **Trích dẫn chuẩn:**
  - Kostantinos Papadamou et al., *"Dataset for: 'Disturbed YouTube for Kids: Characterizing and Detecting Inappropriate Videos Targeting Young Children'"*, Zenodo, Jan. 31, 2020, DOI: `10.5281/zenodo.3632781`.
