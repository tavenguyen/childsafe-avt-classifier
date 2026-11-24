#!/usr/bin/env python3
"""Audit a dataset manifest for label coverage, balance and leakage.

Reads a JSONL manifest, validates the annotation contract, reconciles it with
an optional label registry, and writes a Markdown report plus a JSON summary.
Read-only: never modifies the manifest.

Exit codes: 0 = clean, 1 = warnings, 2 = blockers.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

LABELS = ("violence", "disturbing_horror", "nsfw", "toxic")
LABEL_NAMES = {
    "violence": "Violence",
    "disturbing_horror": "Disturbing/Horror",
    "nsfw": "NSFW/Sexual",
    "toxic": "Toxic Speech",
}
VISUAL_LABELS = ("violence", "disturbing_horror", "nsfw")
DATASET_STATUSES = ("active", "pending")
REGISTRY_STATUSES = ("active", "pending", "external")
SPLITS = ("train", "val", "test")
MODALITIES = ("video", "audio", "transcript")
REQUIRED = (
    "sample_id",
    "video_id",
    "dataset",
    "split",
    "domain",
    "granularity",
    "duration_sec",
    "modalities",
    "labels",
    "dataset_status",
)

DEFAULTS = {
    "window_sec": 2.0,
    "stride_sec": 2.0,
    "min_positives": 50,
    "max_gradient_share": 0.60,
    "max_pos_rate_ratio": 2.0,
    "max_missing_modality": 0.20,
}

LEVEL_BLOCKER = "blocker"
LEVEL_WARNING = "warning"


@dataclass
class Issue:
    level: str
    code: str
    message: str


@dataclass
class Row:
    sample_id: str
    video_id: str
    dataset: str
    split: str
    domain: str
    granularity: str
    duration_sec: float
    modalities: tuple
    labels: dict
    dataset_status: dict
    line: int


@dataclass
class Audit:
    rows: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    windows: int = 0
    videos: int = 0
    hours: float = 0.0
    registry: dict = field(default_factory=dict)
    per_dataset: dict = field(default_factory=dict)
    per_label: dict = field(default_factory=dict)
    gradient: dict = field(default_factory=dict)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _windows(row: Row, cfg: dict) -> int:
    if row.granularity == "window":
        return 1
    return max(1, int(round(row.duration_sec / cfg["stride_sec"])))


def load_registry(path: Path) -> tuple:
    """Load an optional label registry: {label: active|pending|external}."""
    if path is None:
        return {}, []
    if not path.exists():
        return {}, [Issue(LEVEL_BLOCKER, "E-REGISTRY", f"Không tìm thấy label registry: {path}")]
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {}, [Issue(LEVEL_BLOCKER, "E-REGISTRY", f"Registry JSON lỗi: {exc.msg}")]
    if not isinstance(raw, dict) or set(raw) != set(LABELS):
        return {}, [Issue(LEVEL_BLOCKER, "E-REGISTRY",
                          f"Registry phải có đúng khoá {', '.join(LABELS)}")]
    bad = {k: v for k, v in raw.items() if v not in REGISTRY_STATUSES}
    if bad:
        return {}, [Issue(LEVEL_BLOCKER, "E-REGISTRY",
                          f"Registry có giá trị không hợp lệ: {bad}")]
    return dict(raw), []


def load(path: Path, cfg: dict) -> Audit:
    audit = Audit()
    if not path.exists():
        audit.issues.append(Issue(LEVEL_BLOCKER, "E-MISSING", f"Không tìm thấy manifest: {path}"))
        return audit

    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError as exc:
            audit.issues.append(Issue(LEVEL_BLOCKER, "E-JSON", f"Dòng {lineno}: JSON lỗi ({exc.msg})"))
            continue
        row, issues = _parse_row(obj, lineno)
        audit.issues.extend(issues)
        if row is not None:
            audit.rows.append(row)

    audit.windows = sum(_windows(r, cfg) for r in audit.rows)
    audit.videos = len({r.video_id for r in audit.rows})
    audit.hours = sum(r.duration_sec for r in audit.rows) / 3600.0
    return audit


def _parse_row(obj: dict, lineno: int) -> tuple:
    issues: list = []
    prefix = f"Dòng {lineno}"

    if not isinstance(obj, dict):
        return None, [Issue(LEVEL_BLOCKER, "E-SCHEMA", f"{prefix}: bản ghi phải là object")]
    missing = [k for k in REQUIRED if k not in obj]
    if missing:
        return None, [Issue(LEVEL_BLOCKER, "E-SCHEMA", f"{prefix}: thiếu khoá {', '.join(missing)}")]

    labels = obj["labels"]
    status = obj["dataset_status"]
    if not isinstance(labels, dict) or set(labels) != set(LABELS):
        return None, [Issue(LEVEL_BLOCKER, "E-SCHEMA",
                            f"{prefix}: `labels` phải có đúng khoá {', '.join(LABELS)}")]
    if not isinstance(status, dict) or set(status) != set(LABELS):
        return None, [Issue(LEVEL_BLOCKER, "E-SCHEMA",
                            f"{prefix}: `dataset_status` phải có đúng khoá {', '.join(LABELS)}")]

    for label, value in labels.items():
        if value is None:
            continue
        if isinstance(value, bool) or value not in (0, 1):
            issues.append(Issue(LEVEL_BLOCKER, "E-SCHEMA",
                                f"{prefix}: nhãn `{label}` phải là 0, 1 hoặc null"))
        elif status.get(label) == "pending":
            issues.append(Issue(LEVEL_BLOCKER, "E-PENDING-LABEL",
                                f"{prefix}: nhãn `{label}` đang pending nhưng có giá trị {value}; "
                                "pending chỉ được chứa null"))

    for label, value in status.items():
        if value not in DATASET_STATUSES:
            issues.append(Issue(LEVEL_BLOCKER, "E-SCHEMA",
                                f"{prefix}: `dataset_status.{label}` phải là active hoặc pending"))

    if obj["split"] not in SPLITS:
        issues.append(Issue(LEVEL_BLOCKER, "E-SCHEMA", f"{prefix}: split `{obj['split']}` không hợp lệ"))
    if not _is_number(obj["duration_sec"]) or obj["duration_sec"] <= 0:
        issues.append(Issue(LEVEL_BLOCKER, "E-SCHEMA", f"{prefix}: duration_sec phải là số dương"))
    mods = obj["modalities"]
    if not isinstance(mods, list) or any(m not in MODALITIES for m in mods):
        issues.append(Issue(LEVEL_BLOCKER, "E-SCHEMA", f"{prefix}: modalities không hợp lệ"))

    if issues:
        return None, issues

    return Row(
        sample_id=str(obj["sample_id"]),
        video_id=str(obj["video_id"]),
        dataset=str(obj["dataset"]),
        split=obj["split"],
        domain=str(obj["domain"]),
        granularity=str(obj["granularity"]),
        duration_sec=float(obj["duration_sec"]),
        modalities=tuple(mods),
        labels=dict(labels),
        dataset_status=dict(status),
        line=lineno,
    ), []


def analyse(audit: Audit, cfg: dict) -> None:
    by_dataset = defaultdict(list)
    for row in audit.rows:
        by_dataset[row.dataset].append(row)

    for dataset, rows in by_dataset.items():
        first = rows[0].dataset_status
        for row in rows[1:]:
            if row.dataset_status != first:
                audit.issues.append(Issue(
                    LEVEL_BLOCKER, "E-STATUS-CONFLICT",
                    f"Tập `{dataset}` có dataset_status khác nhau giữa các dòng (ví dụ dòng {row.line})"))
                break

    seen = {}
    splits_of_video = defaultdict(set)
    for row in audit.rows:
        if row.sample_id in seen:
            audit.issues.append(Issue(LEVEL_BLOCKER, "E-DUP-SAMPLE",
                                      f"sample_id trùng: {row.sample_id} (dòng {seen[row.sample_id]} và {row.line})"))
        seen[row.sample_id] = row.line
        splits_of_video[row.video_id].add(row.split)
    for video, splits in splits_of_video.items():
        if len(splits) > 1:
            audit.issues.append(Issue(LEVEL_BLOCKER, "E-LEAK",
                                      f"video_id {video} xuất hiện ở nhiều split: {', '.join(sorted(splits))}"))

    for dataset, rows in sorted(by_dataset.items()):
        windows = sum(_windows(r, cfg) for r in rows)
        video_rows = [r for r in rows if "video" in r.modalities]
        missing_audio = sum(1 for r in video_rows if "audio" not in r.modalities)
        audit.per_dataset[dataset] = {
            "rows": len(rows),
            "videos": len({r.video_id for r in rows}),
            "hours": sum(r.duration_sec for r in rows) / 3600.0,
            "windows": windows,
            "status": rows[0].dataset_status,
            "splits": sorted({r.split for r in rows}),
            "video_rows": len(video_rows),
            "missing_audio_rate": (missing_audio / len(video_rows)) if video_rows else 0.0,
        }
        if video_rows and missing_audio / len(video_rows) > cfg["max_missing_modality"]:
            audit.issues.append(Issue(
                LEVEL_WARNING, "W-MODALITY",
                f"Tập `{dataset}` thiếu audio ở {missing_audio}/{len(video_rows)} mẫu video "
                f"(> {cfg['max_missing_modality']:.0%})"))

    for label in LABELS:
        data_active = any(r.dataset_status[label] == "active" for r in audit.rows)
        if audit.registry:
            status = audit.registry[label]
            if status == "external" and data_active:
                audit.issues.append(Issue(
                    LEVEL_BLOCKER, "E-REGISTRY-CONFLICT",
                    f"Nhãn `{label}` là external nhưng có tập khai báo active"))
            if status == "pending" and data_active:
                audit.issues.append(Issue(
                    LEVEL_BLOCKER, "E-REGISTRY-CONFLICT",
                    f"Nhãn `{label}` là pending nhưng có tập khai báo active"))
            if status == "active" and not data_active:
                audit.issues.append(Issue(
                    LEVEL_BLOCKER, "E-REGISTRY-CONFLICT",
                    f"Nhãn `{label}` là active nhưng không tập nào khai báo active"))
        else:
            status = "active" if data_active else "pending"

        pos = neg = unknown = 0
        datasets = set()
        domains_with_pos = set()
        per_dataset_valid = defaultdict(int)
        per_dataset_pos = defaultdict(int)
        per_dataset_neg = defaultdict(int)
        for row in audit.rows:
            value = row.labels[label]
            if value is None:
                unknown += 1
                continue
            datasets.add(row.dataset)
            w = _windows(row, cfg)
            per_dataset_valid[row.dataset] += w
            if value == 1:
                pos += 1
                domains_with_pos.add(row.domain)
                per_dataset_pos[row.dataset] += w
            else:
                neg += 1
                per_dataset_neg[row.dataset] += w

        audit.per_label[label] = {
            "status": status,
            "positives": pos,
            "negatives": neg,
            "unknown": unknown,
            "pos_rate": (pos / (pos + neg)) if (pos + neg) else None,
            "datasets": sorted(datasets),
            "domains_with_positives": sorted(domains_with_pos),
        }
        total_valid = sum(per_dataset_valid.values())
        audit.gradient[label] = {
            ds: (per_dataset_valid[ds] / total_valid if total_valid else 0.0)
            for ds in per_dataset_valid
        }

        if status != "active":
            continue
        if pos == 0:
            audit.issues.append(Issue(
                LEVEL_BLOCKER, "E-STATUS-NO-VALUES",
                f"Nhãn `{label}` đang active nhưng không có mẫu dương hoặc âm nào"))
            continue
        if pos < cfg["min_positives"]:
            audit.issues.append(Issue(
                LEVEL_BLOCKER, "E-MIN-POS",
                f"Nhãn `{label}` đang active nhưng chỉ có {pos} mẫu dương "
                f"(< {cfg['min_positives']})"))
        if len(datasets) == 1:
            only = next(iter(datasets))
            audit.issues.append(Issue(
                LEVEL_WARNING, "W-SINGLE-SOURCE",
                f"Nhãn `{label}` chỉ được giám sát bởi một tập (`{only}`); "
                "nguy cơ học đặc trưng của tập thay vì nội dung"))
        if len(datasets) >= 2:
            for ds, share in audit.gradient[label].items():
                if share > cfg["max_gradient_share"]:
                    audit.issues.append(Issue(
                        LEVEL_WARNING, "W-GRAD-SHARE",
                        f"Nhãn `{label}`: tập `{ds}` chiếm {share:.0%} gradient "
                        f"(> {cfg['max_gradient_share']:.0%})"))
            rates = {}
            for ds in datasets:
                p, n = per_dataset_pos[ds], per_dataset_neg[ds]
                if p + n:
                    rates[ds] = p / (p + n)
            if len(rates) >= 2:
                lo, hi = min(rates.values()), max(rates.values())
                if lo > 0 and hi / lo > cfg["max_pos_rate_ratio"]:
                    audit.issues.append(Issue(
                        LEVEL_WARNING, "W-POS-RATE",
                        f"Nhãn `{label}`: tỉ lệ dương lệch {hi / lo:.1f}× giữa các tập"))
        if label in VISUAL_LABELS and len(domains_with_pos) < 2:
            audit.issues.append(Issue(
                LEVEL_WARNING, "W-DOMAIN",
                f"Nhãn `{label}` chỉ có mẫu dương ở {len(domains_with_pos)} miền; "
                "nguy cơ học đặc trưng miền thay vì nội dung"))


def compare_baseline(audit: Audit, baseline_path: Path) -> None:
    if not baseline_path or not baseline_path.exists():
        return
    try:
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        audit.issues.append(Issue(LEVEL_WARNING, "W-BASELINE", "Baseline không đọc được, bỏ qua so sánh"))
        return
    old = baseline.get("per_dataset", {})
    total_new = sum(d["windows"] for d in audit.per_dataset.values()) or 1
    total_old = sum(d["windows"] for d in old.values()) or 1
    for dataset, stats in audit.per_dataset.items():
        if dataset not in old:
            audit.issues.append(Issue(LEVEL_WARNING, "W-DRIFT", f"Tập mới xuất hiện: `{dataset}`"))
            continue
        share_new = stats["windows"] / total_new
        share_old = old[dataset]["windows"] / total_old
        if abs(share_new - share_old) > 0.10:
            audit.issues.append(Issue(
                LEVEL_WARNING, "W-DRIFT",
                f"Tỉ lệ cửa sổ của `{dataset}` đổi từ {share_old:.0%} sang {share_new:.0%}"))


def _fmt(value, pattern="{:.1%}"):
    return "—" if value is None else pattern.format(value)


def render(audit: Audit, manifest: Path, cfg: dict) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    out = []
    out.append("# Báo cáo audit manifest dữ liệu\n")
    out.append(f"- Manifest: `{manifest}`")
    out.append(f"- Thời điểm: {now}")
    out.append(f"- Số bản ghi hợp lệ: {len(audit.rows)}")
    out.append(f"- Số video: {audit.videos}")
    out.append(f"- Tổng thời lượng: {audit.hours:.1f} giờ")
    out.append(f"- Tổng cửa sổ ước tính: {audit.windows}\n")

    out.append("## Tổng quan theo tập\n")
    out.append("| Tập | Dòng | Video | Giờ | Cửa sổ | Thiếu audio | Split |")
    out.append("|---|---|---|---|---|---|---|")
    for dataset, stats in sorted(audit.per_dataset.items()):
        audio = f"{stats['missing_audio_rate']:.0%}" if stats["video_rows"] else "—"
        out.append(f"| {dataset} | {stats['rows']} | {stats['videos']} | {stats['hours']:.1f} | "
                   f"{stats['windows']} | {audio} | {', '.join(stats['splits'])} |")

    out.append("\n## Theo nhãn\n")
    out.append("| Nhãn | Trạng thái | Dương | Âm | Không biết | Tỉ lệ dương | Tập | Miền có dương |")
    out.append("|---|---|---|---|---|---|---|---|")
    for label in LABELS:
        s = audit.per_label[label]
        out.append(f"| {LABEL_NAMES[label]} | {s['status']} | "
                   f"{s['positives']} | {s['negatives']} | {s['unknown']} | "
                   f"{_fmt(s['pos_rate'])} | {', '.join(s['datasets']) or '—'} | "
                   f"{len(s['domains_with_positives'])} |")

    out.append("\n## Cân bằng gradient theo nhãn\n")
    out.append("Tỉ lệ cửa sổ hợp lệ mà mỗi tập đóng góp cho từng nhãn.\n")
    out.append("| Nhãn | Tập | Tỉ lệ |")
    out.append("|---|---|---|")
    for label in LABELS:
        if not audit.gradient[label]:
            out.append(f"| {LABEL_NAMES[label]} | — | — |")
            continue
        for dataset, share in sorted(audit.gradient[label].items()):
            out.append(f"| {LABEL_NAMES[label]} | {dataset} | {share:.1%} |")

    blockers = [i for i in audit.issues if i.level == LEVEL_BLOCKER]
    warnings = [i for i in audit.issues if i.level == LEVEL_WARNING]
    out.append("\n## Cảnh báo\n")
    if not audit.issues:
        out.append("Không phát hiện vấn đề.")
    else:
        out.append("| Mức | Mã | Mô tả |")
        out.append("|---|---|---|")
        for issue in audit.issues:
            out.append(f"| {issue.level} | `{issue.code}` | {issue.message} |")

    out.append("\n## Kết luận\n")
    out.append(f"- Blocker: {len(blockers)}")
    out.append(f"- Warning: {len(warnings)}")
    out.append(f"- Kết quả: {'KHÔNG ĐẠT' if blockers else ('CÓ CẢNH BÁO' if warnings else 'ĐẠT')}")
    return "\n".join(out) + "\n"


def run(manifest: Path, out_dir: Path, cfg: dict, baseline: Path | None = None,
        registry: Path | None = None) -> tuple:
    audit = load(manifest, cfg)
    reg, reg_issues = load_registry(registry)
    audit.registry = reg
    audit.issues.extend(reg_issues)
    analyse(audit, cfg)
    if baseline:
        compare_baseline(audit, baseline)

    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    md_path = out_dir / f"data-audit-{stamp}.md"
    json_path = out_dir / f"data-audit-{stamp}.json"
    md_path.write_text(render(audit, manifest, cfg), encoding="utf-8")
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "manifest": str(manifest),
        "rows": len(audit.rows),
        "videos": audit.videos,
        "hours": round(audit.hours, 2),
        "windows": audit.windows,
        "registry": audit.registry,
        "per_dataset": audit.per_dataset,
        "per_label": audit.per_label,
        "gradient_share": audit.gradient,
        "issues": [i.__dict__ for i in audit.issues],
    }
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    code = 2 if any(i.level == LEVEL_BLOCKER for i in audit.issues) else (
        1 if audit.issues else 0)
    return code, audit, md_path, json_path


def _self_test() -> int:
    base = {
        "sample_id": "s1", "video_id": "v1", "dataset": "d", "split": "train",
        "domain": "live_action", "granularity": "video", "duration_sec": 120.0,
        "modalities": ["video", "audio"],
        "labels": {"violence": 1, "disturbing_horror": None, "nsfw": None, "toxic": None},
        "dataset_status": {"violence": "active", "disturbing_horror": "pending",
                           "nsfw": "pending", "toxic": "pending"},
    }

    def variant(**changes):
        row = json.loads(json.dumps(base))
        row.update(changes)
        return json.dumps(row)

    registry_external = {"violence": "active", "disturbing_horror": "pending",
                         "nsfw": "pending", "toxic": "external"}
    registry_conflict = {"violence": "pending", "disturbing_horror": "pending",
                         "nsfw": "pending", "toxic": "pending"}

    clean_rows = [
        variant(),
        variant(sample_id="s2", video_id="v2", domain="animation",
                labels={"violence": 1, "disturbing_horror": None, "nsfw": None, "toxic": None}),
        variant(sample_id="s3", video_id="v3", dataset="d2", domain="animation",
                labels={"violence": 1, "disturbing_horror": None, "nsfw": None, "toxic": None}),
        variant(sample_id="s4", video_id="v4", dataset="d2", domain="game",
                labels={"violence": 1, "disturbing_horror": None, "nsfw": None, "toxic": None}),
    ]
    cases = [
        ("clean", clean_rows, 1, None, None, 0, None),
        ("pending-with-value",
         [variant(labels={"violence": 1, "disturbing_horror": 1, "nsfw": None, "toxic": None})],
         50, None, None, 2, "E-PENDING-LABEL"),
        ("leak", [variant(), variant(sample_id="s2", split="test")], 50, None, None, 2, "E-LEAK"),
        ("min-pos", [variant()], 50, None, None, 2, "E-MIN-POS"),
        ("external", clean_rows, 1, registry_external, None, 0, None),
        ("registry-conflict", clean_rows, 1, registry_conflict, None, 2, "E-REGISTRY-CONFLICT"),
    ]
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        for name, rows, min_pos, registry, _, expected, code in cases:
            path = tmpdir / f"{name}.jsonl"
            path.write_text("\n".join(rows) + "\n", encoding="utf-8")
            reg_path = None
            if registry is not None:
                reg_path = tmpdir / f"{name}.registry.json"
                reg_path.write_text(json.dumps(registry), encoding="utf-8")
            cfg = dict(DEFAULTS)
            cfg["min_positives"] = min_pos
            code_actual, audit, _, _ = run(path, tmpdir / name, cfg, registry=reg_path)
            codes = {i.code for i in audit.issues}
            ok = code_actual == expected and (code is None or code in codes)
            if name == "external":
                ok = ok and audit.per_label["toxic"]["status"] == "external"
            print(f"  [{'ok' if ok else 'FAIL'}] {name}: exit={code_actual}, codes={sorted(codes)}")
            failures += 0 if ok else 1
    print(f"Self-test: {len(cases) - failures}/{len(cases)} đạt")
    return 0 if failures == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit manifest dữ liệu cho huấn luyện đa nhãn.")
    parser.add_argument("manifest", nargs="?", type=Path, help="Đường dẫn manifest JSONL")
    parser.add_argument("--out", type=Path, default=Path("reports/data-audit"))
    parser.add_argument("--baseline", type=Path, default=None, help="summary.json của lần chạy trước")
    parser.add_argument("--labels", type=Path, default=None, help="Label registry JSON")
    parser.add_argument("--window-sec", type=float, default=DEFAULTS["window_sec"])
    parser.add_argument("--stride-sec", type=float, default=DEFAULTS["stride_sec"])
    parser.add_argument("--min-positives", type=int, default=DEFAULTS["min_positives"])
    parser.add_argument("--max-gradient-share", type=float, default=DEFAULTS["max_gradient_share"])
    parser.add_argument("--max-pos-rate-ratio", type=float, default=DEFAULTS["max_pos_rate_ratio"])
    parser.add_argument("--max-missing-modality", type=float, default=DEFAULTS["max_missing_modality"])
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()

    if args.self_test:
        return _self_test()
    if not args.manifest:
        parser.error("cần đường dẫn manifest hoặc --self-test")

    cfg = {
        "window_sec": args.window_sec,
        "stride_sec": args.stride_sec,
        "min_positives": args.min_positives,
        "max_gradient_share": args.max_gradient_share,
        "max_pos_rate_ratio": args.max_pos_rate_ratio,
        "max_missing_modality": args.max_missing_modality,
    }
    code, audit, md_path, json_path = run(args.manifest, args.out, cfg, args.baseline, args.labels)
    print(f"Báo cáo: {md_path}")
    print(f"Tóm tắt: {json_path}")
    print(f"Kết quả: {code} (0 đạt, 1 cảnh báo, 2 blocker)")
    for issue in audit.issues:
        print(f"  [{issue.level}] {issue.code}: {issue.message}")
    return code


if __name__ == "__main__":
    sys.exit(main())
