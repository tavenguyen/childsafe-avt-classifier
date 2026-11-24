# Ví dụ báo cáo audit

> Sinh từ `assets/manifest.example.jsonl` và `assets/label-registry.example.json` bằng lệnh:
>
> ```bash
> python3 .agents/skills/dataset-audit/scripts/audit_manifest.py \
>   .agents/skills/dataset-audit/assets/manifest.example.jsonl \
>   --labels .agents/skills/dataset-audit/assets/label-registry.example.json \
>   --out /tmp/opencode/audit-demo --min-positives 3
> ```
>
> Manifest mẫu chỉ có 19 dòng nên dùng `--min-positives 3`. Dữ liệu thật giữ mặc định 50.

## Nội dung báo cáo

```markdown
# Báo cáo audit manifest dữ liệu

- Manifest: `.agents/skills/dataset-audit/assets/manifest.example.jsonl`
- Số bản ghi hợp lệ: 19
- Số video: 19
- Tổng thời lượng: 0.7 giờ
- Tổng cửa sổ ước tính: 1296

## Tổng quan theo tập

| Tập | Dòng | Video | Giờ | Cửa sổ | Thiếu audio | Split |
|---|---|---|---|---|---|---|
| elsagate-demo | 6 | 6 | 0.2 | 328 | 0% | test, train, val |
| porn-demo | 6 | 6 | 0.2 | 395 | 0% | test, train, val |
| xd-violence | 7 | 7 | 0.3 | 573 | 0% | test, train, val |

## Theo nhãn

| Nhãn | Trạng thái | Dương | Âm | Không biết | Tỉ lệ dương | Tập | Miền có dương |
|---|---|---|---|---|---|---|---|
| Violence | active | 4 | 3 | 12 | 57.1% | xd-violence | 2 |
| Disturbing/Horror | active | 4 | 2 | 13 | 66.7% | elsagate-demo | 1 |
| NSFW/Sexual | active | 4 | 2 | 13 | 66.7% | porn-demo | 1 |
| Toxic Speech | external | 0 | 0 | 19 | — | — | 0 |

## Cân bằng gradient theo nhãn

| Nhãn | Tập | Tỉ lệ |
|---|---|---|
| Violence | xd-violence | 100.0% |
| Disturbing/Horror | elsagate-demo | 100.0% |
| NSFW/Sexual | porn-demo | 100.0% |
| Toxic Speech | — | — |

## Cảnh báo

| Mức | Mã | Mô tả |
|---|---|---|
| warning | `W-SINGLE-SOURCE` | Nhãn `violence` chỉ được giám sát bởi một tập (`xd-violence`); nguy cơ học đặc trưng của tập thay vì nội dung |
| warning | `W-SINGLE-SOURCE` | Nhãn `disturbing_horror` chỉ được giám sát bởi một tập (`elsagate-demo`); nguy cơ học đặc trưng của tập thay vì nội dung |
| warning | `W-DOMAIN` | Nhãn `disturbing_horror` chỉ có mẫu dương ở 1 miền; nguy cơ học đặc trưng miền thay vì nội dung |
| warning | `W-SINGLE-SOURCE` | Nhãn `nsfw` chỉ được giám sát bởi một tập (`porn-demo`); nguy cơ học đặc trưng của tập thay vì nội dung |
| warning | `W-DOMAIN` | Nhãn `nsfw` chỉ có mẫu dương ở 1 miền; nguy cơ học đặc trưng miền thay vì nội dung |

## Kết luận

- Blocker: 0
- Warning: 5
- Kết quả: CÓ CẢNH BÁO
```

## Cách đọc

- `Toxic Speech` là `external`: không có dòng nào trong manifest, không có gradient, và không bị tính là thiếu dữ liệu.
- Mỗi nhãn thị giác hiện do đúng một tập giám sát, nên cả ba đều nhận `W-SINGLE-SOURCE`. Đây là cảnh báo thật với kế hoạch hiện tại, không phải lỗi cấu hình.
- `W-DOMAIN` của Disturbing và NSFW phản ánh confound miền: hoạt hình chỉ gắn với Disturbing, người thật chỉ gắn với NSFW.
- `Violence` có hai miền dương nên không bị `W-DOMAIN`, nhưng tỉ lệ dương trong mẫu nhỏ nên chỉ số này chỉ có ý nghĩa minh hoạ.
