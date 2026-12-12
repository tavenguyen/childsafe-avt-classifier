"""Audit label distribution and co-occurrence from XD-Violence video filenames."""

from __future__ import annotations

import argparse
import collections
import re
from pathlib import Path


LABEL_PATTERN = re.compile(r"_label_([A-Za-z0-9-]+)$")
KNOWN_CODES = ("A", "B1", "B2", "B4", "B5", "B6", "G")
CODE_NAMES = {
    "A": "Normal",
    "B1": "Fighting",
    "B2": "Shooting",
    "B4": "Riot",
    "B5": "Abuse",
    "B6": "Car accident",
    "G": "Explosion",
}


def parse_label_codes(stem: str) -> list[str] | None:
    """Extract label codes from filename stem (ignoring trailing '-0' placeholders)."""
    match = LABEL_PATTERN.search(stem)
    if not match:
        return None
    raw_codes = match.group(1).split("-")
    return [c for c in raw_codes if c and c != "0"]


def audit_directory(root: Path) -> None:
    """Scan .mp4 files under root and print binary, per-code, and co-occurrence stats."""
    mp4_files = sorted(root.rglob("*.mp4"))
    if not mp4_files:
        print(f"No .mp4 files found under {root}")
        return

    binary_counts: collections.Counter[str] = collections.Counter()
    code_counts: collections.Counter[str] = collections.Counter()
    combo_counts: collections.Counter[tuple[str, ...]] = collections.Counter()
    cooccur: dict[str, collections.Counter[str]] = {c: collections.Counter() for c in KNOWN_CODES}
    unmatched: list[str] = []

    for path in mp4_files:
        codes = parse_label_codes(path.stem)
        if not codes:
            unmatched.append(path.name)
            continue

        is_normal = codes == ["A"]
        binary_counts["Normal (A)" if is_normal else "Violence (B1-B6,G)"] += 1
        combo_counts[tuple(sorted(set(codes)))] += 1

        unique_codes = sorted(set(codes))
        for c in unique_codes:
            code_counts[c] += 1
            for other in unique_codes:
                if c in cooccur:
                    cooccur[c][other] += 1

    total = sum(binary_counts.values())
    print(f"=== XD-Violence Filename Audit ({root}) ===")
    print(f"Total .mp4: {len(mp4_files)} | Parsed: {total} | Unmatched: {len(unmatched)}\n")

    print("--- 1. Can bang nhi phan (Violence vs Normal) ---")
    for label, cnt in binary_counts.items():
        print(f"  {label:<22}: {cnt:>5} ({cnt / total * 100:5.1f}%)")

    print("\n--- 2. Tan suat tung ma nhan ---")
    for code in KNOWN_CODES:
        cnt = code_counts[code]
        print(f"  {code:<3} ({CODE_NAMES[code]:<12}): {cnt:>5} ({cnt / total * 100:5.1f}%)")

    print("\n--- 3. Top 10 to hop nhan xuat hien nhieu nhat ---")
    for combo, cnt in combo_counts.most_common(10):
        print(f"  {'+'.join(combo):<18}: {cnt:>5}")

    print("\n--- 4. Ma tran dong xuat hien (Co-occurrence) giua cac nhan bao luc ---")
    v_codes = [c for c in KNOWN_CODES if c != "A"]
    header = "      " + " ".join(f"{c:>5}" for c in v_codes)
    print(header)
    for c1 in v_codes:
        row = " ".join(f"{cooccur[c1][c2]:>5}" for c2 in v_codes)
        print(f"  {c1:<3} {row}")

    if unmatched:
        print(f"\nSample unmatched filenames ({len(unmatched)} total): {unmatched[:5]}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit XD-Violence label distribution from filenames.")
    parser.add_argument("--root", type=Path, default=Path("data/raw/xd-violence"))
    args = parser.parse_args()
    audit_directory(args.root)


if __name__ == "__main__":
    main()
