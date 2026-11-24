---
name: dataset-audit
description: >
  Kiểm tra manifest dữ liệu huấn luyện đa nhãn trước khi train: phát hiện nhãn
  pending bị gán giá trị, nhãn active thiếu mẫu dương, rò rỉ video giữa các
  split, nhãn chỉ có một nguồn hoặc một miền, mất cân bằng gradient và thiếu
  modality. Dùng khi chuẩn bị huấn luyện, sau khi thêm hoặc đổi tập dữ liệu,
  hoặc khi nghi ngờ chỉ số đánh giá đẹp giả tạo.
---

# Dataset Audit

Audit tĩnh trên manifest JSONL, đối soát với label registry. Skill chỉ đọc và báo cáo, không sửa dữ liệu và không chạy huấn luyện.

## Khi nào dùng

- Trước mỗi lần huấn luyện, đặc biệt sau khi thêm tập dữ liệu mới.
- Khi một nhãn có chỉ số bất thường hoặc không hội tụ.
- Khi nghi ngờ rò rỉ dữ liệu giữa train và test.
- Khi cần chứng minh các nhãn được giám sát cân bằng và đúng nguồn.

## Quy trình

1. Kiểm tra manifest theo `references/manifest-schema.md`.
2. Chạy audit, đọc phần cảnh báo trước, sau đó mới đọc bảng thống kê.
3. Blocker phải xử lý xong mới được train. Warning cần ghi lại quyết định, không nhất thiết chặn.
4. Lưu `summary.json` để lần sau so sánh drift bằng `--baseline`.

## Cách chạy

```bash
# kiểm tra script còn đúng
python3 .agents/skills/dataset-audit/scripts/audit_manifest.py --self-test

# audit manifest thật, có label registry
python3 .agents/skills/dataset-audit/scripts/audit_manifest.py data/manifest.jsonl \
  --labels data/label-registry.json --out reports/data-audit

# so sánh với lần chạy trước
python3 .agents/skills/dataset-audit/scripts/audit_manifest.py data/manifest.jsonl \
  --labels data/label-registry.json \
  --baseline reports/data-audit/data-audit-20260101-000000.json

# chạy thử trên manifest mẫu (ngưỡng hạ thấp vì mẫu nhỏ)
python3 .agents/skills/dataset-audit/scripts/audit_manifest.py \
  .agents/skills/dataset-audit/assets/manifest.example.jsonl \
  --labels .agents/skills/dataset-audit/assets/label-registry.example.json \
  --out /tmp/opencode/audit-demo --min-positives 3
```

Mã thoát: `0` đạt, `1` có cảnh báo, `2` có blocker.

## Label registry

Registry là file JSON ánh xạ bốn nhãn sang trạng thái phủ sóng:

```json
{
  "violence": "active",
  "disturbing_horror": "pending",
  "nsfw": "active",
  "toxic": "external"
}
```

- `active`: phải có ít nhất một tập khai báo active và có mẫu dương.
- `pending`: không tập nào được khai báo active.
- `external`: do mô hình ngoài đảm nhận; không cần dataset và không tập nào được khai báo active.

Không truyền `--labels` thì audit tự suy trạng thái từ các tập, và nhãn `external` sẽ bị coi là `pending`.

## Mã kiểm tra

| Mã | Mức | Ý nghĩa |
|---|---|---|
| `E-SCHEMA` | Blocker | Sai schema, sai kiểu, thiếu khoá |
| `E-PENDING-LABEL` | Blocker | Nhãn `pending` có giá trị khác `null`, tức đã bị biến thành âm giả |
| `E-STATUS-CONFLICT` | Blocker | Cùng một tập nhưng `dataset_status` khác nhau giữa các dòng |
| `E-DUP-SAMPLE` | Blocker | Trùng `sample_id` |
| `E-LEAK` | Blocker | Cùng `video_id` xuất hiện ở nhiều split |
| `E-MIN-POS` | Blocker | Nhãn `active` có ít hơn ngưỡng mẫu dương |
| `E-STATUS-NO-VALUES` | Blocker | Nhãn `active` nhưng không có mẫu dương hoặc âm nào |
| `E-REGISTRY` | Blocker | Registry sai định dạng hoặc thiếu khoá |
| `E-REGISTRY-CONFLICT` | Blocker | Registry và manifest mâu thuẫn về trạng thái nhãn |
| `W-SINGLE-SOURCE` | Warning | Nhãn `active` chỉ có một tập giám sát |
| `W-GRAD-SHARE` | Warning | Một tập chiếm quá nhiều gradient của một nhãn |
| `W-POS-RATE` | Warning | Tỉ lệ dương lệch mạnh giữa các tập cùng nhãn |
| `W-DOMAIN` | Warning | Nhãn thị giác chỉ có mẫu dương ở một miền |
| `W-MODALITY` | Warning | Tỉ lệ mẫu thiếu audio vượt ngưỡng |
| `W-DRIFT` | Warning | Phân bố cửa sổ thay đổi so với baseline |

## Ngưỡng mặc định

| Tham số | Mặc định | Ý nghĩa |
|---|---|---|
| `--min-positives` | 50 | Số mẫu dương tối thiểu cho nhãn `active` |
| `--max-gradient-share` | 0.60 | Tỉ lệ gradient tối đa một tập được chiếm trong một nhãn |
| `--max-pos-rate-ratio` | 2.0 | Chênh lệch tỉ lệ dương tối đa giữa hai tập cùng nhãn |
| `--max-missing-modality` | 0.20 | Tỉ lệ mẫu video thiếu audio tối đa |
| `--stride-sec` | 2.0 | Độ dài cửa sổ dùng để ước lượng số cửa sổ |

Ngưỡng là mặc định khởi đầu, không phải chân lý. Khi đổi ngưỡng phải ghi lý do vào báo cáo.

## Guardrails

- Không tự sửa manifest, không tự đổi nhãn `null` thành `0`.
- Không kết luận "dữ liệu cân bằng" chỉ từ số dòng; phải đọc tỉ lệ gradient theo nhãn.
- `W-SINGLE-SOURCE` là cảnh báo nghiêm trọng với nhãn thị giác: một nhãn một nguồn rất dễ học shortcut miền.
- Không dùng báo cáo này thay cho đánh giá mô hình; audit chỉ nói về dữ liệu.
