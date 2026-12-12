"""Fast multi-threaded video duration & size scanner using ffprobe."""

from __future__ import annotations

import argparse
import collections
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".webm"}


def probe_duration(path: Path) -> tuple[Path, float | None, int]:
    """Read video duration in seconds from container header using ffprobe."""
    size_bytes = path.stat().st_size
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
        val = res.stdout.strip()
        return path, (float(val) if val else None), size_bytes
    except Exception:  # noqa: BLE001
        return path, None, size_bytes


def scan_root(root: Path, workers: int) -> None:
    """Scan all videos under root and print per-dataset and total duration/size."""
    files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in VIDEO_EXTS)
    if not files:
        print(f"No video files found under {root}")
        return

    print(f"Found {len(files)} video files under {root}. Scanning headers with {workers} workers...")
    stats: dict[str, dict[str, float | int]] = collections.defaultdict(
        lambda: {"count": 0, "bytes": 0, "seconds": 0.0, "errors": 0}
    )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(probe_duration, p) for p in files]
        for idx, fut in enumerate(as_completed(futures), start=1):
            path, dur, size_b = fut.result()
            rel = path.relative_to(root)
            dataset = rel.parts[0] if len(rel.parts) > 1 else "root"
            stats[dataset]["count"] += 1
            stats[dataset]["bytes"] += size_b
            if dur is None:
                stats[dataset]["errors"] += 1
            else:
                stats[dataset]["seconds"] += dur
            if idx % 500 == 0 or idx == len(files):
                print(f"  Progress: {idx}/{len(files)}")

    print("\n=== Video Duration Summary ===")
    print(f"{'Dataset':<28} {'Files':>7} {'Size (GB)':>10} {'Hours':>9} {'Errors':>7}")
    print("-" * 66)
    tot_files = tot_bytes = tot_errors = 0
    tot_secs = 0.0
    for ds in sorted(stats):
        s = stats[ds]
        gb = s["bytes"] / (1024 ** 3)
        hrs = s["seconds"] / 3600.0
        print(f"{ds:<28} {s['count']:>7} {gb:>10.2f} {hrs:>9.2f} {s['errors']:>7}")
        tot_files += int(s["count"])
        tot_bytes += int(s["bytes"])
        tot_secs += float(s["seconds"])
        tot_errors += int(s["errors"])

    print("-" * 66)
    print(f"{'TOTAL':<28} {tot_files:>7} {tot_bytes / (1024 ** 3):>10.2f} {tot_secs / 3600.0:>9.2f} {tot_errors:>7}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Scan total video hours and size under data/raw.")
    parser.add_argument("--root", type=Path, default=Path("data/raw"))
    parser.add_argument("--workers", type=int, default=12, help="Concurrent ffprobe workers (default: 12)")
    args = parser.parse_args()
    scan_root(args.root, args.workers)


if __name__ == "__main__":
    main()
