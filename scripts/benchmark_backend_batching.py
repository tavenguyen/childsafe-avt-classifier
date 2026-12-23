"""Phase 5 backend stress-test and dynamic batching benchmark harness.

Supports:
- Scenario A: Live Prefetch Cold-Start (/readyz + /api/v1/video/prepare + first /api/v1/infer/av).
- Scenario B: GPU Dynamic Batching sweep across concurrency x (batch_size, wait_ms).
- Scenario C: Resolution sensitivity harness (144p vs 240p vs 360p) when --videos-dir is provided.

Writes JSON and CSV summary reports atomically to --output-dir.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import math
import os
import shutil
import sys
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from childsafe_api.core.config import Settings  # noqa: E402
from childsafe_api.core.rate_limit import TieredRateLimiter  # noqa: E402
from childsafe_api.core.security import VIDEO_ID_RE  # noqa: E402
from childsafe_api.main import create_app  # noqa: E402

DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_OUTPUT_DIR = Path("cache/benchmarks")
DEFAULT_CONCURRENCY = "5,10,20,40"
DEFAULT_BATCH_SIZES = "4,8,16"
DEFAULT_WAIT_MS = "20,35,50"
DEFAULT_REQUESTS_PER_LEVEL = 40
DEFAULT_VIDEO_ID = "dQw4w9WgXcQ"
CLIENT_TIMEOUT_SEC = 40.0
COLD_START_USERS: tuple[int, ...] = (1, 2, 3, 4, 5)
RESOLUTION_TARGETS: tuple[tuple[str, int], ...] = (
    ("144p", 144),
    ("240p", 240),
    ("360p", 360),
)
WINDOW_SEC = 2.0


@dataclass(frozen=True)
class BenchmarkConfig:
    """Validated CLI configuration for a benchmark run."""

    base_url: str
    scenario: str
    output_dir: Path
    demo_code: str | None
    concurrency_levels: tuple[int, ...]
    batch_sizes: tuple[int, ...]
    wait_ms_values: tuple[int, ...]
    requests_per_level: int
    video_id: str
    videos_dir: Path | None
    in_process_mock: bool


@dataclass(frozen=True)
class RequestObservation:
    """Single HTTP request timing and outcome."""

    latency_ms: float
    status_code: int | None
    error: bool
    is_503_504: bool


@dataclass(frozen=True)
class ScenarioARow:
    """Aggregated cold-start row for Scenario A."""

    scenario: str
    phase: str
    concurrency: int
    readyz_ms: float
    p50_ms: float | None
    p95_ms: float | None
    p99_ms: float | None
    prepare_p95_ms: float | None
    first_window_p95_ms: float | None
    throughput_win_per_s: float
    error_rate: float
    error_rate_503_504: float
    total_requests: int


@dataclass(frozen=True)
class ScenarioBRow:
    """Aggregated dynamic-batching row for Scenario B."""

    scenario: str
    phase: str
    concurrency: int
    batch_size: int
    wait_ms: int
    p50_ms: float | None
    p95_ms: float | None
    p99_ms: float | None
    throughput_win_per_s: float
    peak_vram_gb: float | None
    ram_buffer_mb: float | None
    error_rate: float
    error_rate_503_504: float
    total_requests: int


@dataclass(frozen=True)
class ScenarioCRow:
    """Measured resolution sensitivity row for Scenario C."""

    scenario: str
    resolution: str
    height_px: int
    clips_measured: int
    avg_decode_ms: float | None
    p95_decode_ms: float | None
    avg_encoded_mb: float | None


def _parse_positive_int_list(raw: str, flag_name: str) -> tuple[int, ...]:
    values: list[int] = []
    for part in raw.split(","):
        stripped = part.strip()
        if not stripped:
            continue
        try:
            num = int(stripped)
        except ValueError as exc:
            raise ValueError(f"{flag_name} must contain comma-separated integers: {raw!r}") from exc
        if num <= 0:
            raise ValueError(f"{flag_name} values must be positive integers, got {num}")
        values.append(num)
    if not values:
        raise ValueError(f"{flag_name} must contain at least one positive integer")
    return tuple(values)


def _validate_base_url(raw_url: str) -> str:
    parsed = urlparse(raw_url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"--base-url must be a valid http/https URL, got {raw_url!r}")
    return raw_url.rstrip("/")


def _validate_video_id(video_id: str) -> str:
    cleaned = video_id.strip()
    if not VIDEO_ID_RE.fullmatch(cleaned):
        raise ValueError("--video-id must match ^[A-Za-z0-9_-]{11}$")
    return cleaned


def percentile(samples: list[float], pct: float) -> float | None:
    """Compute linear-interpolated percentile in [0, 100]; returns None if empty."""
    if not samples:
        return None
    ordered = sorted(samples)
    if len(ordered) == 1:
        return round(ordered[0], 3)
    rank = (pct / 100.0) * (len(ordered) - 1)
    low_idx = math.floor(rank)
    high_idx = math.ceil(rank)
    if low_idx == high_idx:
        return round(ordered[low_idx], 3)
    weight = rank - low_idx
    value = ordered[low_idx] * (1.0 - weight) + ordered[high_idx] * weight
    return round(value, 3)


def _measure_local_cuda_peak_vram_gb(*, reset: bool = False) -> float | None:
    """Return local PyTorch CUDA peak allocated memory in GB if available, else None."""
    try:
        import torch  # noqa: PLC0415
    except ImportError:
        return None
    if not torch.cuda.is_available():
        return None
    if reset:
        torch.cuda.reset_peak_memory_stats()
        return None
    torch.cuda.synchronize()
    peak_bytes = torch.cuda.max_memory_allocated()
    return round(peak_bytes / (1024.0**3), 4)


def _extract_ram_buffer_mb(response_payload: Any) -> float | None:
    """Extract optional ram_buffer_mb telemetry if backend returns it."""
    if isinstance(response_payload, dict):
        raw = response_payload.get("ram_buffer_mb")
        if isinstance(raw, int | float) and not isinstance(raw, bool):
            return round(float(raw), 3)
    return None


def _build_headers(demo_code: str | None) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if demo_code:
        headers["X-Demo-Code"] = demo_code
    return headers


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.stem}_", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _atomic_write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames: list[str] = []
    for row in rows:
        for key in row:
            if key not in fieldnames:
                fieldnames.append(key)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.stem}_", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            if fieldnames:
                writer = csv.DictWriter(handle, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(rows)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


async def _measure_readyz(client: httpx.AsyncClient, headers: dict[str, str]) -> float:
    start = time.perf_counter()
    resp = await client.get("/readyz", headers=headers)
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    if resp.status_code != 200:
        raise RuntimeError(f"/readyz returned HTTP {resp.status_code}")
    return round(elapsed_ms, 3)


async def _post_prepare(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    video_id: str,
    session_id: uuid.UUID,
) -> RequestObservation:
    payload = {
        "session_id": str(session_id),
        "source": "youtube",
        "video_id": video_id,
        "start_sec": 0.0,
    }
    start = time.perf_counter()
    try:
        resp = await client.post("/api/v1/video/prepare", json=payload, headers=headers)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        status = resp.status_code
        is_err = status >= 400
        return RequestObservation(
            latency_ms=elapsed_ms,
            status_code=status,
            error=is_err,
            is_503_504=status in {503, 504},
        )
    except httpx.HTTPError:
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        return RequestObservation(
            latency_ms=elapsed_ms,
            status_code=None,
            error=True,
            is_503_504=False,
        )


async def _post_infer_av(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    video_id: str,
    session_id: uuid.UUID,
    *,
    timestamp_sec: float,
    priority: str,
) -> tuple[RequestObservation, float | None]:
    payload = {
        "session_id": str(session_id),
        "source": "youtube",
        "video_id": video_id,
        "timestamp_sec": round(timestamp_sec, 3),
        "window_sec": WINDOW_SEC,
        "priority": priority,
        "is_seek": False,
        "is_ad": False,
        "playback_rate": 1.0,
    }
    start = time.perf_counter()
    try:
        resp = await client.post("/api/v1/infer/av", json=payload, headers=headers)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        status = resp.status_code
        is_err = status >= 400
        ram_mb: float | None = None
        if not is_err:
            try:
                ram_mb = _extract_ram_buffer_mb(resp.json())
            except ValueError:
                ram_mb = None
        return (
            RequestObservation(
                latency_ms=elapsed_ms,
                status_code=status,
                error=is_err,
                is_503_504=status in {503, 504},
            ),
            ram_mb,
        )
    except httpx.HTTPError:
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        return (
            RequestObservation(
                latency_ms=elapsed_ms,
                status_code=None,
                error=True,
                is_503_504=False,
            ),
            None,
        )


async def run_scenario_a(
    client: httpx.AsyncClient,
    cfg: BenchmarkConfig,
    headers: dict[str, str],
) -> dict[str, Any]:
    """Scenario A: Cold-start /readyz + /api/v1/video/prepare + first safe_start /infer/av."""
    readyz_ms = await _measure_readyz(client, headers)
    rows: list[ScenarioARow] = []

    for users in COLD_START_USERS:
        wall_start = time.perf_counter()

        async def _single_user_cold_start() -> tuple[RequestObservation, RequestObservation, float]:
            sid = uuid.uuid4()
            prep_obs = await _post_prepare(client, headers, cfg.video_id, sid)
            infer_obs, _ = await _post_infer_av(
                client,
                headers,
                cfg.video_id,
                sid,
                timestamp_sec=0.0,
                priority="safe_start",
            )
            return prep_obs, infer_obs, prep_obs.latency_ms + infer_obs.latency_ms

        results = await asyncio.gather(*(_single_user_cold_start() for _ in range(users)))
        wall_elapsed_s = max(1e-6, time.perf_counter() - wall_start)

        total_latencies = [item[2] for item in results]
        prepare_latencies = [item[0].latency_ms for item in results]
        first_win_latencies = [item[1].latency_ms for item in results]
        error_count = sum(1 for prep, infer, _ in results if prep.error or infer.error)
        err_503_504 = sum(1 for prep, infer, _ in results if prep.is_503_504 or infer.is_503_504)
        ok_windows = sum(1 for _, infer, _ in results if not infer.error)

        rows.append(
            ScenarioARow(
                scenario="A",
                phase="cold_start",
                concurrency=users,
                readyz_ms=readyz_ms,
                p50_ms=percentile(total_latencies, 50.0),
                p95_ms=percentile(total_latencies, 95.0),
                p99_ms=percentile(total_latencies, 99.0),
                prepare_p95_ms=percentile(prepare_latencies, 95.0),
                first_window_p95_ms=percentile(first_win_latencies, 95.0),
                throughput_win_per_s=round(ok_windows / wall_elapsed_s, 3),
                error_rate=round(error_count / users, 4),
                error_rate_503_504=round(err_503_504 / users, 4),
                total_requests=users,
            )
        )

    return {
        "scenario": "A",
        "status": "OK",
        "readyz_ms": readyz_ms,
        "rows": [asdict(row) for row in rows],
    }


async def run_scenario_b(
    client: httpx.AsyncClient,
    cfg: BenchmarkConfig,
    headers: dict[str, str],
) -> dict[str, Any]:
    """Scenario B: Sweep concurrency x (batch_size, wait_ms) against /api/v1/infer/av."""
    rows: list[ScenarioBRow] = []

    for batch_size in cfg.batch_sizes:
        for wait_ms in cfg.wait_ms_values:
            for concurrency in cfg.concurrency_levels:
                sem = asyncio.Semaphore(concurrency)
                _measure_local_cuda_peak_vram_gb(reset=True)
                wall_start = time.perf_counter()

                async def _bounded_call(
                    req_idx: int,
                    limiter: asyncio.Semaphore = sem,
                ) -> tuple[RequestObservation, float | None]:
                    async with limiter:
                        sid = uuid.uuid4()
                        ts = float((req_idx % 30) * WINDOW_SEC)
                        return await _post_infer_av(
                            client,
                            headers,
                            cfg.video_id,
                            sid,
                            timestamp_sec=ts,
                            priority="normal",
                        )

                outcomes = await asyncio.gather(
                    *(_bounded_call(idx) for idx in range(cfg.requests_per_level))
                )
                wall_elapsed_s = max(1e-6, time.perf_counter() - wall_start)
                peak_vram_gb = _measure_local_cuda_peak_vram_gb(reset=False)

                latencies = [obs.latency_ms for obs, _ in outcomes]
                ram_samples = [ram for _, ram in outcomes if ram is not None]
                ok_count = sum(1 for obs, _ in outcomes if not obs.error)
                err_count = sum(1 for obs, _ in outcomes if obs.error)
                err_503_504 = sum(1 for obs, _ in outcomes if obs.is_503_504)
                ram_buffer_mb = (
                    round(sum(ram_samples) / len(ram_samples), 3) if ram_samples else None
                )

                rows.append(
                    ScenarioBRow(
                        scenario="B",
                        phase="steady_state",
                        concurrency=concurrency,
                        batch_size=batch_size,
                        wait_ms=wait_ms,
                        p50_ms=percentile(latencies, 50.0),
                        p95_ms=percentile(latencies, 95.0),
                        p99_ms=percentile(latencies, 99.0),
                        throughput_win_per_s=round(ok_count / wall_elapsed_s, 3),
                        peak_vram_gb=peak_vram_gb,
                        ram_buffer_mb=ram_buffer_mb,
                        error_rate=round(err_count / cfg.requests_per_level, 4),
                        error_rate_503_504=round(err_503_504 / cfg.requests_per_level, 4),
                        total_requests=cfg.requests_per_level,
                    )
                )

    return {
        "scenario": "B",
        "status": "OK",
        "rows": [asdict(row) for row in rows],
    }


async def run_scenario_c(cfg: BenchmarkConfig) -> dict[str, Any]:
    """Scenario C: Optional ffmpeg resolution sensitivity harness (144p vs 240p vs 360p)."""
    if cfg.videos_dir is None:
        return {
            "scenario": "C",
            "status": "SKIPPED",
            "reason": "--videos-dir was not provided",
            "rows": [],
        }

    videos_root = cfg.videos_dir.resolve()
    if not videos_root.is_dir():
        return {
            "scenario": "C",
            "status": "SKIPPED",
            "reason": f"Directory not found: {videos_root}",
            "rows": [],
        }

    video_files = sorted(
        path
        for path in videos_root.iterdir()
        if path.is_file() and path.suffix.lower() in {".mp4", ".webm", ".mkv"}
    )[:10]
    if not video_files:
        return {
            "scenario": "C",
            "status": "SKIPPED",
            "reason": f"No video files found in {videos_root}",
            "rows": [],
        }

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return {
            "scenario": "C",
            "status": "SKIPPED",
            "reason": "ffmpeg binary not found on PATH",
            "rows": [],
        }

    rows: list[ScenarioCRow] = []
    for label, height in RESOLUTION_TARGETS:
        decode_times_ms: list[float] = []
        encoded_sizes_mb: list[float] = []
        for clip_path in video_files:
            resolved_clip = clip_path.resolve()
            if videos_root not in resolved_clip.parents:
                continue
            cmd = (
                ffmpeg_bin,
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(resolved_clip),
                "-t",
                str(int(WINDOW_SEC)),
                "-vf",
                f"scale=-2:{height}",
                "-f",
                "null",
                "-",
            )
            start = time.perf_counter()
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await proc.wait()
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            if proc.returncode == 0:
                decode_times_ms.append(elapsed_ms)
                encoded_sizes_mb.append(resolved_clip.stat().st_size / (1024.0**2))

        avg_decode = (
            round(sum(decode_times_ms) / len(decode_times_ms), 3) if decode_times_ms else None
        )
        avg_size = (
            round(sum(encoded_sizes_mb) / len(encoded_sizes_mb), 4) if encoded_sizes_mb else None
        )
        rows.append(
            ScenarioCRow(
                scenario="C",
                resolution=label,
                height_px=height,
                clips_measured=len(decode_times_ms),
                avg_decode_ms=avg_decode,
                p95_decode_ms=percentile(decode_times_ms, 95.0),
                avg_encoded_mb=avg_size,
            )
        )

    return {
        "scenario": "C",
        "status": "OK",
        "videos_dir": str(videos_root),
        "rows": [asdict(row) for row in rows],
    }


async def _execute_scenarios(
    client: httpx.AsyncClient,
    cfg: BenchmarkConfig,
) -> dict[str, Any]:
    headers = _build_headers(cfg.demo_code)
    results: dict[str, Any] = {}
    selected = {"A", "B", "C"} if cfg.scenario == "all" else {cfg.scenario}

    if "A" in selected:
        results["A"] = await run_scenario_a(client, cfg, headers)
    if "B" in selected:
        results["B"] = await run_scenario_b(client, cfg, headers)
    if "C" in selected:
        results["C"] = await run_scenario_c(cfg)
    return results


async def run_benchmark(cfg: BenchmarkConfig) -> dict[str, Any]:
    """Execute requested benchmark scenarios and write atomic JSON/CSV summaries."""
    started_at = datetime.now(tz=UTC).isoformat()

    if cfg.in_process_mock:
        mock_settings = Settings(
            mock_mode=True,
            max_active_sessions_per_ip=max(100, max(cfg.concurrency_levels) * 2),
            max_sessions=max(500, cfg.requests_per_level * 4),
        )
        app = create_app(mock_settings)
        async with app.router.lifespan_context(app):
            # Disable rate limiter for isolated in-process benchmark throughput measurement.
            app.state.rate_limiter = TieredRateLimiter(rules={})
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://in-process.local",
                verify=True,
                follow_redirects=False,
                timeout=CLIENT_TIMEOUT_SEC,
            ) as client:
                scenarios = await _execute_scenarios(client, cfg)
    else:
        async with httpx.AsyncClient(
            base_url=cfg.base_url,
            verify=True,
            follow_redirects=False,
            timeout=CLIENT_TIMEOUT_SEC,
        ) as client:
            scenarios = await _execute_scenarios(client, cfg)

    report: dict[str, Any] = {
        "started_at_utc": started_at,
        "finished_at_utc": datetime.now(tz=UTC).isoformat(),
        "mode": "in_process_mock" if cfg.in_process_mock else "live_http",
        "base_url": "http://in-process.local" if cfg.in_process_mock else cfg.base_url,
        "video_id": cfg.video_id,
        "scenario_selection": cfg.scenario,
        "scenarios": scenarios,
    }

    csv_rows: list[dict[str, Any]] = []
    for scenario_data in scenarios.values():
        csv_rows.extend(scenario_data.get("rows", []))

    stamp = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%SZ")
    json_path = cfg.output_dir / f"benchmark_{stamp}.json"
    csv_path = cfg.output_dir / f"benchmark_{stamp}.csv"
    _atomic_write_text(json_path, json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    _atomic_write_csv(csv_path, csv_rows)

    report["output_files"] = {
        "json": str(json_path),
        "csv": str(csv_path),
    }
    return report


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Benchmark ChildSafe backend cold-start, dynamic batching, and resolution sensitivity."
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Target backend base URL.")
    parser.add_argument(
        "--scenario",
        choices=("A", "B", "C", "all"),
        default="all",
        help="Scenario to run: A (cold-start), B (dynamic batching), C (resolution), or all.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory where JSON and CSV summaries are written atomically.",
    )
    parser.add_argument(
        "--demo-code",
        default=None,
        help="Optional X-Demo-Code header value for protected demo backends.",
    )
    parser.add_argument(
        "--concurrency",
        default=DEFAULT_CONCURRENCY,
        help="Comma-separated concurrency levels for Scenario B.",
    )
    parser.add_argument(
        "--batch-sizes",
        default=DEFAULT_BATCH_SIZES,
        help="Comma-separated batch size labels for Scenario B sweep metadata.",
    )
    parser.add_argument(
        "--wait-ms",
        default=DEFAULT_WAIT_MS,
        help="Comma-separated batch wait window (ms) labels for Scenario B sweep metadata.",
    )
    parser.add_argument(
        "--requests-per-level",
        type=int,
        default=DEFAULT_REQUESTS_PER_LEVEL,
        help="Number of requests issued per (concurrency, batch_size, wait_ms) cell.",
    )
    parser.add_argument(
        "--video-id",
        default=DEFAULT_VIDEO_ID,
        help="11-char YouTube video ID validated against VIDEO_ID_RE.",
    )
    parser.add_argument(
        "--videos-dir",
        type=Path,
        default=None,
        help="Optional directory of local video clips for Scenario C resolution sensitivity.",
    )
    parser.add_argument(
        "--in-process-mock",
        action="store_true",
        help="Run against childsafe_api.main.create_app() via httpx.ASGITransport (no network/GPU).",
    )
    return parser


def parse_config(argv: list[str] | None = None) -> BenchmarkConfig:
    """Parse and validate CLI arguments into a BenchmarkConfig."""
    args = build_parser().parse_args(argv)
    if args.requests_per_level <= 0:
        raise ValueError("--requests-per-level must be a positive integer")
    return BenchmarkConfig(
        base_url=_validate_base_url(args.base_url),
        scenario=args.scenario,
        output_dir=args.output_dir,
        demo_code=args.demo_code,
        concurrency_levels=_parse_positive_int_list(args.concurrency, "--concurrency"),
        batch_sizes=_parse_positive_int_list(args.batch_sizes, "--batch-sizes"),
        wait_ms_values=_parse_positive_int_list(args.wait_ms, "--wait-ms"),
        requests_per_level=args.requests_per_level,
        video_id=_validate_video_id(args.video_id),
        videos_dir=args.videos_dir,
        in_process_mock=bool(args.in_process_mock),
    )


def _print_summary(report: dict[str, Any]) -> None:
    print(f"Mode: {report['mode']}")
    for key, section in report["scenarios"].items():
        status = section.get("status", "UNKNOWN")
        if status != "OK":
            print(f"Scenario {key}: {status} ({section.get('reason', 'n/a')})")
            continue
        rows = section.get("rows", [])
        print(f"Scenario {key}: OK ({len(rows)} row(s))")
        for row in rows:
            print("  " + json.dumps(row, ensure_ascii=False))
    files = report.get("output_files", {})
    print(f"JSON: {files.get('json')}")
    print(f"CSV:  {files.get('csv')}")


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    try:
        cfg = parse_config(argv)
        report = asyncio.run(run_benchmark(cfg))
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Benchmark failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    _print_summary(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
