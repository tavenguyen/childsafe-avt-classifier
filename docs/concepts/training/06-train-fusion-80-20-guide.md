---
doc_id: CONCEPT-TRAIN-006
title: "Bản đồ kiến trúc Train Fusion theo quy tắc 80/20"
subtitle: "20% thành phần cốt lõi giải thích 80% cách mạng hợp nhất nhân quả và pipeline huấn luyện hoạt động"
version: "0.1.0"
status: active
date: "2026-12-24"
language: vi
scope: "Tổng hợp 80/20 cho causal_fusion_model.py, train_fusion.py và cấu hình causal_fusion_v3 để nghiên cứu nhanh"
related: "scripts/training/causal_fusion_model.py, scripts/training/train_fusion.py, runs/causal_fusion_v3/model_config.json, docs/concepts/training/05-post-training-diagnostics-and-v2-strategy.md"
---

# Bản đồ kiến trúc Train Fusion theo quy tắc 80/20

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation (Diátaxis) — bản đồ học nhanh theo quy tắc 80/20 |
| Đối tượng đọc | Người học, kỹ sư ML mới đọc phần Train Fusion |
| Mục tiêu | Nắm trọn 5 khối cốt lõi tạo ra 80% hành vi của hệ thống trước khi đi sâu vào chi tiết tối ưu và hạ tầng |
| Mã nguồn đối chiếu | [causal_fusion_model.py](../../../scripts/training/causal_fusion_model.py), [train_fusion.py](../../../scripts/training/train_fusion.py), [model_config.json](../../../runs/causal_fusion_v3/model_config.json) |

---

## 1. Kết luận cốt lõi

> Train Fusion không huấn luyện lại `VideoMAE`, `CLIP/SigLIP` hay `AST`. Hệ thống đọc các vector đặc trưng đóng băng từ file `.pt`, sau đó huấn luyện một mạng hợp nhất nhân quả nhỏ gọn (~dựa trên `d_model = 256`, `num_heads = 4`, `max_history = 16`, `window_sec = 2.0`, `n_clip = 4`) qua **5 khối cốt lõi**:
> 1. `CausalConv1d` chống nhìn trộm tương lai.
> 2. `SafeCausalCrossModalAttention` căn chỉnh chéo Audio–Visual và chống `NaN` khi thiếu audio.
> 3. `mil_topk_pooling` (chỉ dùng lúc train offline; bỏ hẳn lúc inference online).
> 4. `masked_bce_two_level` + Cross-Domain Safe Sharing chống nhãn âm giả và Shortcut Learning.
> 5. Calibration (Temperature Scaling + ngưỡng F2 + Hysteresis) và Shortcut Probe.

---

## 2. Sơ đồ tổng thể Train Fusion

```mermaid
flowchart TD
    IN["Đầu vào từ file .pt (đóng băng)\nV_dyn: (B, T, 768) | V_stat: (B, T, 768) | A: (B, T, 768)"]

    subgraph CORE["1. Biểu diễn & Chiếu nhân quả"]
        LN["LayerNorm độc lập\n+ Feature Dropout/Noise (lúc train)\n+ missing_audio_emb nếu thiếu audio"]
        CAT["Concat [V_dyn, V_stat] -> (B, T, 1536)"]
        CV["CausalConv1d (k=3, left-pad)\nVisual 1536->256 | Audio 768->256\n+ GELU + Dropout + Sinusoidal PE"]
    end

    subgraph FUSE["2. Hợp nhất chéo nhân quả"]
        AV["SafeCausalCrossModalAttention\nA -> V (kv_valid=aud_v, L=16)\n-> out_v: (B, T, 256)"]
        VA["SafeCausalCrossModalAttention\nV -> A (kv_valid=seq_v, L=16)\n-> out_a: (B, T, 256)"]
    end

    subgraph HEAD["3. Chuỗi thời gian & Đầu ra"]
        TC["Concat [out_v, out_a] -> (B, T, 512)\n+ Residual CausalConv1d(512->512)"]
        CLS["Linear(512 -> 3)\nwindow_logits: (B, T, 3)"]
    end

    subgraph TRAIN["4. Chỉ dùng lúc Train (Offline)"]
        MIL["mil_topk_pooling (q=16)\n-> video_logits: (B, 3)"]
        LOSS["masked_bce_two_level\n(+ label_smoothing, pos_weight, sample_weight)\n+ temporal_smoothness + sparsity"]
    end

    subgraph CAL["5. Hậu huấn luyện"]
        EVAL["Calibration trên val\nTemperature Scaling + tau + tau_med/tau_high\n+ Shortcut Probe"]
    end

    IN --> LN --> CAT --> CV
    CV --> AV
    CV --> VA
    AV --> TC
    VA --> TC
    TC --> CLS
    CLS --> MIL --> LOSS
    CLS -.->|"Online inference bỏ MIL"| EVAL
```

---

## 3. Bảng biến đổi Shape Tensor qua từng tầng (`causal_fusion_v3`)

Cấu hình tham chiếu từ [model_config.json](../../../runs/causal_fusion_v3/model_config.json): `visual_dim=1536`, `audio_dim=768`, `d_model=256`, `num_heads=4`, `conv_kernel_size=3`, `dropout=0.3`, `feature_dropout=0.2`, `feature_noise_std=0.02`, `max_history=16`, `num_classes=3`, `window_sec=2.0`, `n_clip=4`.

| Tầng | Đầu vào | Đầu ra | Ghi chú chính |
|---|---|---|---|
| Nạp `.pt` | `V_dyn`, `V_stat`, `A` | 3 tensor `(B, T, 768)` | Kèm `seq_mask`, `audio_valid` dạng bool `(B, T)` |
| `LayerNorm` + Regularize | `(B, T, 768)` mỗi nhánh | `(B, T, 768)` mỗi nhánh | Chỉ thêm noise/feature dropout khi `self.training` |
| Xử lý thiếu audio | `a_norm`, `aud_v` | `a_clean: (B, T, 768)` | Thay vị trí `~aud_v` bằng `missing_audio_emb` học được |
| Gộp Thị giác | `vd_n`, `vs_n` | `v_cat: (B, T, 1536)` | Đồng bộ sẵn trong cùng cửa sổ nên gộp trước cross-attn |
| `CausalConv1d` + `PE` | `v_cat`, `a_clean` | `h_v`, `h_a`: `(B, T, 256)` | Đệm `k-1=2` cột 0 bên trái, cắt bỏ bên phải |
| `SafeCausalCrossModalAttention` | `h_v`, `h_a` | `out_v`, `out_a`: `(B, T, 256)` | 2 nhánh đối xứng `A -> V` và `V -> A` với `max_history=16` |
| Residual `temporal_conv` | `cat([out_v, out_a])` | `fused: (B, T, 512)` | Nhân `seq_mask` để zero-out phần padding |
| `classifier` | `fused: (B, T, 512)` | `window_logits: (B, T, 3)` | Logit thô cho `[violence, disturbing, nsfw]` |
| `mil_topk_pooling` *(train)* | `window_logits: (B, T, 3)` | `video_logits: (B, 3)` | `k_i = min(t_i, t_i // 16 + 1)` theo từng video |

---

## 4. Top 5 thành phần cốt lõi (20% -> 80% hiểu biết)

| # | Khối cốt lõi | Vị trí trong code | Vì sao bắt buộc phải hiểu |
|---|---|---|---|
| **1** | **Input Contract & `CausalConv1d`** | [causal_fusion_model.py](../../../scripts/training/causal_fusion_model.py#L36-L57) | Khóa nhân quả từ lớp chiếu đầu tiên: cửa sổ `t` chỉ nhìn `[t-2, t-1, t]`, giữ nguyên độ dài `T` (không Max Pooling) nên chạy được ngay từ giây đầu khi phát online. |
| **2** | **`SafeCausalCrossModalAttention`** | [causal_fusion_model.py](../../../scripts/training/causal_fusion_model.py#L106-L236) | Giải lệch pha Audio–Visual trong phạm vi `L = 16` cửa sổ quá khứ (`O(B*H*T*L)` thay vì `O(T^2)`). Chống `softmax(-inf) -> NaN` khi toàn bộ cửa sổ mất audio (`safe_kv_win`), đồng thời để luồng audio mang `missing_audio_emb` tự query Visual (`kv_valid=seq_v`) để phân biệt "không có track audio" với "cảnh im lặng". |
| **3** | **`mil_topk_pooling` (Offline vs Online)** | [causal_fusion_model.py](../../../scripts/training/causal_fusion_model.py#L335-L350) | Nhãn thật chỉ có ở cấp video. Lúc **train**, lấy trung bình Top-K cửa sổ cao nhất vừa giữ đỉnh cho video độc hại (`y=1`), vừa ép nhóm đỉnh dễ nhầm ở video sạch (`y=0`) xuống thấp (hard-negative mining). Lúc **inference online**, bỏ hẳn MIL và đọc trực tiếp `window_logits`. |
| **4** | **`masked_bce_two_level` & Cross-Domain Safe Sharing** | [causal_fusion_model.py](../../../scripts/training/causal_fusion_model.py#L353-L415), [train_fusion.py](../../../scripts/training/train_fusion.py#L371-L407) | Mỗi nguồn dữ liệu chỉ gán 1 nhãn; ô khuyết nhãn (`null`) bị mask hoàn toàn (tuyệt đối không điền `0`). Loss chuẩn hóa **theo từng nhãn** rồi mới lấy trung bình có trọng số. Từ `v2`, các mẫu `Safe` trên `train` được chia sẻ `[0, 0, 0]` với `mask=[1, 1, 1]` để giảm **Shortcut Learning** chéo miền. |
| **5** | **Calibration, Hysteresis & Shortcut Probe** | [train_fusion.py](../../../scripts/training/train_fusion.py#L652-L790), [train_fusion.py](../../../scripts/training/train_fusion.py#L998-L1020) | Logit thô dễ quá tự tin trên đặc trưng đóng băng. Hệ thống hiệu chỉnh bằng **Temperature Scaling**, quét `tau` tối ưu **F2** (ưu tiên Recall) kèm ràng buộc FPR, tính `tau_med`/`tau_high` cho bộ lọc Hysteresis online, và chạy **Shortcut Probe** (`LogisticRegression` đoán tên dataset từ `pooled_features`) để kiểm tra dấu vân tay nguồn. |

---

## 5. Phần 20% chi tiết phụ (biết tên để tra cứu sau)

Khi chưa cần đi sâu, bạn có thể tạm bỏ qua các phần sau trong lần đọc đầu:

- **I/O & Batching**: `prepare_local_pt_cache` (giải nén `.tar` sang SSD bằng `filter="data"`), `.pt_index_v1.json`, `LengthBucketBatchSampler` (gom chuỗi có độ dài `T` gần nhau để giảm padding), `collate_variable_length`.
- **Regularization bổ sung**: `_apply_audio_modality_dropout`, `_apply_visual_modality_dropout`, `temporal_smoothness_loss`, `sparsity_loss`, `label_smoothing`, `_load_extra_train_hard_negatives`.
- **Tối ưu & Calibration theo miền**: `_build_adamw_param_groups` (miễn `weight_decay` cho `bias`/`LayerNorm`), `_build_scheduler`, `tau_by_domain` trong [calibration.json](../../../runs/causal_fusion_v3/calibration.json).
- **Đánh giá phụ trợ**: `evaluate_xd_window_level`, `compute_threshold_sweep`, `ablation_L_report.json`.

---

## 6. Lộ trình tự học gợi ý (4 bước, ~45–60 phút)

1. **Bước 1 (10 phút)**: Đọc [05-visual-fusion-and-causal-conv1d.md](../architecture/05-visual-fusion-and-causal-conv1d.md) và [06-weakly-supervised-mil-and-topk-head.md](../architecture/06-weakly-supervised-mil-and-topk-head.md) để nắm trực giác.
2. **Bước 2 (15 phút)**: Lần theo `CausalMultimodalClassifier.forward()` và `mil_topk_pooling()` tại [causal_fusion_model.py](../../../scripts/training/causal_fusion_model.py#L239-L350) cùng bảng shape ở mục 3.
3. **Bước 3 (10 phút)**: Đọc [05-post-training-diagnostics-and-v2-strategy.md](./05-post-training-diagnostics-and-v2-strategy.md) để hiểu bài học thực nghiệm `v1 -> v2` về Shortcut Learning và Overconfidence.
4. **Bước 4 (10–20 phút)**: Đọc `train_and_evaluate()` tại [train_fusion.py](../../../scripts/training/train_fusion.py#L1126) và đối chiếu kết quả trong [calibration.json](../../../runs/causal_fusion_v3/calibration.json).
