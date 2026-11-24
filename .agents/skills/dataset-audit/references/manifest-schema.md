# Manifest schema

Manifest là file JSONL, mỗi dòng một mẫu. Dùng UTF-8, không có dấu phẩy thừa.

## Trường bắt buộc

| Trường | Kiểu | Ghi chú |
|---|---|---|
| `sample_id` | string | Duy nhất toàn manifest |
| `video_id` | string | Dùng để phát hiện rò rỉ giữa các split |
| `dataset` | string | Tên tập, ví dụ `xd-violence` |
| `split` | `train` \| `val` \| `test` | |
| `domain` | string | `live_action`, `animation`, `game`, `surveillance`, `speech` |
| `granularity` | `video` \| `clip` \| `window` | Đơn vị của một dòng |
| `duration_sec` | number > 0 | Thời lượng mẫu |
| `modalities` | array | Tập con của `video`, `audio`, `transcript` |
| `labels` | object | Đúng bốn khoá, xem bên dưới |
| `dataset_status` | object | Đúng bốn khoá, giá trị `active` hoặc `pending` |

## Nhãn

Bốn khoá cố định:

- `violence`
- `disturbing_horror`
- `nsfw`
- `toxic`

Mỗi giá trị là một trong ba trạng thái ô:

| Giá trị | Ý nghĩa | Gradient |
|---|---|---|
| `1` | Dương, đã xác nhận | Có |
| `0` | Âm, đã xác nhận | Có |
| `null` | Không biết | Không, bị mask |

## Trạng thái của tập

`dataset_status[label]` cho biết tập có giám sát nhãn đó hay không:

| Giá trị | Ý nghĩa |
|---|---|
| `active` | Tập có gán nhãn này, kể cả mẫu âm |
| `pending` | Tập không có nhãn này; mọi giá trị phải là `null` |

Quy tắc cứng:

1. `null` không bao giờ được thay bằng `0`.
2. Nếu `dataset_status[label]` là `pending` thì `labels[label]` phải là `null`.
3. `dataset_status` phải giống nhau trên mọi dòng của cùng một tập.

## Label registry

File JSON riêng, truyền qua `--labels`:

```json
{
  "violence": "active",
  "disturbing_horror": "active",
  "nsfw": "active",
  "toxic": "external"
}
```

| Trạng thái | Ý nghĩa | Ràng buộc |
|---|---|---|
| `active` | Có head huấn luyện | Phải có ít nhất một tập khai báo active |
| `pending` | Chờ dữ liệu | Không tập nào được khai báo active |
| `external` | Mô hình ngoài đảm nhận | Không cần dataset; không tập nào được khai báo active |

Ví dụ đầy đủ: `assets/label-registry.example.json`.

## Ví dụ một dòng

```json
{
  "sample_id": "xdv-0001",
  "video_id": "xdv-v001",
  "dataset": "xd-violence",
  "split": "train",
  "domain": "live_action",
  "granularity": "video",
  "duration_sec": 120.0,
  "modalities": ["video", "audio"],
  "labels": {"violence": 1, "disturbing_horror": null, "nsfw": null, "toxic": null},
  "dataset_status": {"violence": "active", "disturbing_horror": "pending", "nsfw": "pending", "toxic": "pending"}
}
```

Manifest mẫu đầy đủ: `assets/manifest.example.jsonl`.

## Cách map từ dữ liệu thật

1. Với mỗi tập, xác định nhãn nào tập đó gán cho **toàn bộ** mẫu, kể cả mẫu âm.
2. Nhãn không gán: điền `null` và đặt trạng thái `pending`.
3. Nhãn chỉ có mẫu dương: điền `1` cho mẫu dương, `null` cho phần còn lại, và ghi chú tập thuộc nhóm B trong mục 3.8 của tài liệu ý tưởng.
4. Chạy audit, xử lý blocker trước khi train.

## Sai thường gặp

| Sai | Hậu quả |
|---|---|
| Điền `0` cho nhãn không gán | Mô hình học âm giả, nhãn bị kéo về 0 trên miền đó |
| Đặt `active` cho nhãn chưa có dữ liệu | Báo cáo metric rỗng nhưng hệ thống tưởng đã phủ |
| Dùng cùng `video_id` ở train và test | Chỉ số đẹp giả tạo do rò rỉ |
| Để `dataset_status` khác nhau giữa các dòng | Không xác định được nhãn nào đang huấn luyện |
| Khai `external` nhưng vẫn có tập active | Mâu thuẫn registry, audit chặn |
