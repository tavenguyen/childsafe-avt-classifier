"""Offline multi-domain generalization audit CLI for ChildSafe Web Guard.

Runs the extension Node test suites and backend Python integration/security
suites via safe list-arg subprocess calls (no shell=True) and prints a
structured scorecard table.

Usage:
    uv run python scripts/eval_web_guard_audit.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class AuditTarget:
    """Single suite mapped to a generalization domain row."""

    domain: str
    runner: str
    rel_path: str
    optional: bool = False


AUDIT_TARGETS: tuple[AuditTarget, ...] = (
    AuditTarget(
        domain="Privacy Gate",
        runner="node",
        rel_path="tests/extension/test_phase_e1_hybrid_and_diagnostic.mjs",
        optional=False,
    ),
    AuditTarget(
        domain="Search Images",
        runner="node",
        rel_path="tests/extension/test_search_image_and_comic18_guard.mjs",
    ),
    AuditTarget(
        domain="Comic 18+",
        runner="node",
        rel_path="tests/extension/test_visual_layer4_guard.mjs",
    ),
    AuditTarget(
        domain="Forum Hybrid AI (Ext)",
        runner="node",
        rel_path="tests/extension/test_forum_text_guard.mjs",
    ),
    AuditTarget(
        domain="Non-YouTube Video (Ext)",
        runner="node",
        rel_path="tests/extension/test_phase_b_player_watch.mjs",
    ),
    AuditTarget(
        domain="Forum Hybrid AI (API)",
        runner="pytest",
        rel_path="tests/integration/test_text_batch_api.py",
    ),
    AuditTarget(
        domain="Non-YouTube Video (API)",
        runner="pytest",
        rel_path="tests/integration/test_phase_b_backend_wake.py",
    ),
    AuditTarget(
        domain="E2E Contract",
        runner="pytest",
        rel_path="tests/integration/test_visual_l4_e2e_contract.py",
    ),
    AuditTarget(
        domain="Per-Media Scroll Guard",
        runner="node",
        rel_path="tests/extension/test_media_feed_guard.mjs",
        optional=False,
    ),
)


@dataclass(frozen=True)
class AuditResult:
    """Outcome for one audit target."""

    domain: str
    target: str
    status: str
    elapsed_ms: float
    detail: str = ""


def _run_target(target: AuditTarget, *, node_bin: str | None) -> AuditResult:
    abs_path = REPO_ROOT / target.rel_path
    if not abs_path.is_file():
        return AuditResult(
            domain=target.domain,
            target=target.rel_path,
            status="SKIP" if target.optional else "FAIL",
            elapsed_ms=0.0,
            detail="file not present yet" if target.optional else "required test file missing",
        )

    if target.runner == "node":
        if not node_bin:
            return AuditResult(
                domain=target.domain,
                target=target.rel_path,
                status="SKIP",
                elapsed_ms=0.0,
                detail="node binary not found",
            )
        cmd = [node_bin, "--test", str(abs_path)]
    else:
        cmd = [sys.executable, "-m", "pytest", "-q", str(abs_path)]

    t0 = time.perf_counter()
    proc = subprocess.run(  # noqa: S603
        cmd,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if proc.returncode == 0:
        return AuditResult(
            domain=target.domain,
            target=target.rel_path,
            status="PASS",
            elapsed_ms=elapsed_ms,
        )

    tail = (proc.stderr or proc.stdout or "").strip().splitlines()
    summary = tail[-1][:80] if tail else f"exit={proc.returncode}"
    return AuditResult(
        domain=target.domain,
        target=target.rel_path,
        status="FAIL",
        elapsed_ms=elapsed_ms,
        detail=summary,
    )


def _format_table(results: list[AuditResult]) -> str:
    header = f"{'Domain':<26} | {'Status':<6} | {'Time (ms)':>9} | {'Suite'}"
    sep = "-" * len(header)
    lines = [header, sep]
    for res in results:
        extra = f" ({res.detail})" if res.detail else ""
        lines.append(
            f"{res.domain:<26} | {res.status:<6} | {res.elapsed_ms:>9.1f} | {res.target}{extra}"
        )
    return "\n".join(lines)


def main() -> int:
    node_bin = shutil.which("node")
    results = [_run_target(target, node_bin=node_bin) for target in AUDIT_TARGETS]
    print(_format_table(results))

    passed = sum(1 for r in results if r.status == "PASS")
    failed = sum(1 for r in results if r.status == "FAIL")
    skipped = sum(1 for r in results if r.status == "SKIP")
    print(f"\nSummary: {passed} PASS, {failed} FAIL, {skipped} SKIP")
    return 1 if failed > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
