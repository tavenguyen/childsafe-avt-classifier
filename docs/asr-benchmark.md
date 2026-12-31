# Benchmark ASR tiếng Việt: `PhoWhisper-medium` vs `bkai-gipformer-int8`

- **Loại tài liệu:** Reference / Benchmark Report
- **Đối tượng đọc:** Kỹ sư backend, người triển khai self-host, và thành viên nghiên cứu muốn kiểm chứng lựa chọn ASR tiếng Việt
- **Mục tiêu:** Ghi lại số liệu đo thực tế trên CPU local giữa `qbsmlabs/PhoWhisper-medium` và `bkai-foundation-models/bkai-gipformer-rs` (`onnx-int8`), kèm bằng chứng về chuẩn hóa `.lower()` cho `nd-khoa/vihsd-uit-visobert`

## Kết luận nhanh

`bkai-gipformer-int8` vượt trội `PhoWhisper-medium` trên cấu hình CPU local ở mọi chỉ số vận hành đã đo: nhanh hơn **29.9x** ở median latency (`217.9 ms` vs `6,514.4 ms`), nhanh hơn **78.1x** ở `p95` (`233.6 ms` vs `18,255.5 ms`), nhẹ hơn **4.7x** về `ΔRSS` (`260.5 MB` vs `1,230.7 MB`), nhỏ hơn ~**38.7x** về dung lượng trọng số (`75.39 MiB` vs `2,917.9 MiB`), không phát sinh timeout `>= 15s` (`0/26` vs `5/26`), bắt được nhiều từ bậy hơn trên 12 chunk tiếng Việt có từ bậy (`6/12` chunk / `17` strict hits vs `5/12` chunk / `8` strict hits), và không gây false positive trên cả 10 chunk tiếng Việt sạch lẫn 4 chunk non-VI ép `--lang vi`.

Điểm đánh đổi pháp lý: trọng số `bkai-gipformer-rs` dùng giấy phép `CC BY-NC 4.0` (chỉ nghiên cứu và phi thương mại). Với triển khai thương mại, hệ thống cung cấp biến môi trường fallback `CHILDSAFE_VI_ASR_BACKEND=phowhisper` (`qbsmlabs/PhoWhisper-medium`, `BSD-3-Clause`).

## 1. Cấu hình đo thực tế

| Thông số | Giá trị |
|---|---|
| Môi trường | CPU local, Windows 64-bit |
| Script | `eval_transcript_debug.py --benchmark-models phowhisper-medium,bkai-gipformer-int8 --local-visobert --skip-helper` |
| Dữ liệu đo | `n = 5` video / `26` chunk độ dài `8 s` (lưu local tại `cache/gipformer_bench_*.json`, không commit) |
| Model 1 (baseline) | `qbsmlabs/PhoWhisper-medium@bcca5d7a`, FP32, `beam_size = 1` |
| Model 2 (candidate) | `bkai-foundation-models/bkai-gipformer-rs:int8@130795a0` (pinned SHA `130795a0ec4410b7b88c248db27506dd73e3971e`), INT8 ONNX, `beam_size = 4` |
| Toxicity classifier | `nd-khoa/vihsd-uit-visobert` (chạy local) |
| Nguồn dung lượng & license | Hugging Face API (`?blobs=true`) |

## 2. Bảng tổng hợp gộp (`n = 5` video / `26` chunk `8 s`)

| Chỉ số | `PhoWhisper-medium` | `bkai-gipformer-int8` | So sánh |
|---|---:|---:|---|
| Model size (HF API `?blobs=true`) | `2,917.9 MiB` | `75.39 MiB` | Nhỏ hơn ~`38.7x` |
| License trọng số | `bsd-3-clause` | `cc-by-nc-4.0` | Khác điều kiện thương mại |
| `med_lat` | `6,514.4 ms` | `217.9 ms` | `29.9x` faster |
| `p95_lat` | `18,255.5 ms` | `233.6 ms` | `78.1x` faster |
| `avg_rtf` | `1.1737` | `0.0271` | Dưới real-time sâu |
| `ΔRSS` median `[min–max]` | `1,230.7 MB [1217.6–1236.0]` | `260.5 MB [254.4–264.2]` | `4.7x` lighter |
| Recall trên 12 chunk VI có từ bậy (`kfbiwQ2Hdg8` + `2Oz5pQPcaYY`) | `5/12` chunk (`8` strict hits, `10` spans) | `6/12` chunk (`17` strict hits, `18` spans) | `+1` chunk, `+9` strict hits, `+8` spans |
| FP trên 10 chunk VI sạch (`8-cGs88KTRw` + `J1Im-hNJXZs`) | `0/10` | `0/10` | Ngang nhau |
| FP trên 4 chunk non-VI ép `--lang vi` (`t1uqWobr6E0`) | `1/4` (`"oi xí."`, `tox = 0.8832`) | `0/4` (`tox <= 0.0019`) | Không gây báo động giả |
| Timeout `>= 15s` | `5/26` | `0/26` | Không vượt ngưỡng |
| `Δstart` vs `json3` | `n = 5`, `med = +0.121 s` | `n = 7`, `med = +0.090 s` | Bám mốc sát hơn |

## 3. Chi tiết theo từng video

Dữ liệu lấy trực tiếp từ mục `summary` và `models` của 5 file `cache/gipformer_bench_<video_id>.json`.

| Video ID | Nhóm | Chunks | Model | `med_lat` (ms) | `p95_lat` (ms) | `avg_rtf` | `ΔRSS` (MB) | Strict hits | Triggered | Beep spans | Ghi chú / `Δstart` vs `json3` |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---|
| `kfbiwQ2Hdg8` | VI có từ bậy (`metadata`) | 6 | `phowhisper-medium` | `9,051.6` | `16,681.8` | `1.2618` | `1,236.0` | 1 | 2/6 | 5 | `4` contextual hits; `Δstart`: `n=2, med=+0.146 s` |
| `kfbiwQ2Hdg8` | VI có từ bậy (`metadata`) | 6 | `bkai-gipformer-int8` | `218.2` | `220.4` | `0.0272` | `254.4` | 12 | 3/6 | 12 | `2` contextual hits; `Δstart`: `n=4, med=+0.375 s` |
| `2Oz5pQPcaYY` | VI có từ bậy (`metadata`) | 6 | `phowhisper-medium` | `7,403.0` | `18,424.3` | `1.3133` | `1,232.9` | 7 | 3/6 | 5 | `Δstart`: `n=3, med=+0.100 s` |
| `2Oz5pQPcaYY` | VI có từ bậy (`metadata`) | 6 | `bkai-gipformer-int8` | `226.3` | `235.1` | `0.0280` | `260.5` | 5 | 3/6 | 6 | `Δstart`: `n=3, med=+0.000 s` |
| `8-cGs88KTRw` | VI sạch (`metadata`) | 5 | `phowhisper-medium` | `6,457.7` | `15,995.2` | `1.1002` | `1,230.7` | 0 | 0/5 | 0 | Không có FP |
| `8-cGs88KTRw` | VI sạch (`metadata`) | 5 | `bkai-gipformer-int8` | `213.1` | `223.2` | `0.0267` | `257.9` | 0 | 0/5 | 0 | Không có FP |
| `J1Im-hNJXZs` | VI sạch (`metadata`) | 5 | `phowhisper-medium` | `11,154.0` | `11,575.4` | `1.1433` | `1,227.4` | 0 | 0/5 | 0 | Không có FP |
| `J1Im-hNJXZs` | VI sạch (`metadata`) | 5 | `bkai-gipformer-int8` | `205.7` | `221.8` | `0.0264` | `262.9` | 0 | 0/5 | 0 | Không có FP |
| `t1uqWobr6E0` | Non-VI ép `--lang vi` (`cli_override`) | 4 | `phowhisper-medium` | `7,832.4` | `14,322.9` | `0.9619` | `1,217.6` | 0 | 1/4 | 1 | Chunk 9: `"oi xí."` (`tox=0.8832`) |
| `t1uqWobr6E0` | Non-VI ép `--lang vi` (`cli_override`) | 4 | `bkai-gipformer-int8` | `214.6` | `221.4` | `0.0268` | `264.2` | 0 | 0/4 | 0 | `tox <= 0.0019` |

## 4. Tác động của chuẩn hóa `.lower()` với `nd-khoa/vihsd-uit-visobert`

`nd-khoa/vihsd-uit-visobert` dùng `XLMRobertaTokenizerFast` (phân biệt chữ hoa/thường). Nếu ASR xuất văn bản IN HOA toàn bộ, xác suất độc hại có thể tụt mạnh và bỏ sót vi phạm. Pipeline vì vậy cần chuẩn hóa `.lower()` trước khi đưa qua classifier tiếng Việt.

| Câu đầu vào | Xác suất khi giữ `UPPER` | Xác suất sau `.lower()` |
|---|---:|---:|
| `ĐIÊN MẸ MÀY` | `0.0240` | `0.9999` |
| `MÀY NGU VÃI ĐÁI RA ĐẤY` | `0.1363` | `0.9996` |
| `ĐỤ MÁ LỒN ĐỊT` | `0.9939` | `0.9999` |
| `VIỆT NAM VÔ ĐỊCH HÔM NAY TRỜI ĐẸP QUÁ` | `0.0003` | `0.0001` |

## 5. Lệnh tái lập benchmark

```powershell
uv run python scripts/eval_transcript_debug.py `
  --benchmark-models phowhisper-medium,bkai-gipformer-int8 `
  --local-visobert `
  --skip-helper `
  --video-id <VIDEO_ID> `
  --lang vi
```

## 6. Giới hạn phương pháp đo

1. **So sánh trên CPU local, khác độ chính xác và `beam_size`:** Benchmark chạy trên CPU local Windows 64-bit giữa `phowhisper-medium` FP32 (`beam=1`) và `bkai-gipformer-int8` INT8 ONNX (`beam=4`). Không nên suy diễn tuyến tính tỷ lệ tốc độ sang môi trường GPU.
2. **Chưa đo đối chứng GPU:** Chưa có số liệu benchmark `PhoWhisper-medium` chạy trên CUDA T4 so với `bkai-gipformer-int8` chạy trên CPU.
3. **Chưa có nhãn ground-truth do người gán:** Cột "Recall trên 12 chunk VI có từ bậy" và `Δstart` dựa trên phụ đề `json3` / từ khóa nghiêm ngặt (`strict_hits`), chưa có tập ground-truth human labels để báo cáo `Precision / Recall / F1` chuẩn.
4. **Cỡ mẫu nhỏ:** Kết quả phản ánh `n = 5` video (`26` chunk `8 s`). Cần mở rộng thêm video đa giọng vùng miền, nhạc nền lớn và nhiễu hội thoại để đánh giá độ bền tổng quát.

## 7. Ghi công & giấy phép trọng số

- `bkai-foundation-models/bkai-gipformer-rs` (BKAI-HUST Foundation Models Lab, base model `g-group-ai-lab/gipformer1.5-68M-rnnt` theo `NOTICE` của tác giả): `CC BY-NC 4.0` — chỉ dùng cho mục đích nghiên cứu và phi thương mại.
- `qbsmlabs/PhoWhisper-medium`: `BSD-3-Clause` — có thể dùng làm phương án thay thế khi cần thương mại hóa bằng cách đặt `CHILDSAFE_VI_ASR_BACKEND=phowhisper`.
- Trọng số `.onnx` không được commit vào repository mà tải ở bước build image / runtime từ Hugging Face.
