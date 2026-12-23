"""Stage a pre-cached Demo Pack compatible with ``LocalDemoCache`` (Phase 4).

Prepares a directory layout under ``--output-dir`` (default: ``cache/demo_pack``,
gitignored) with one subdirectory per validated 11-character YouTube video ID:

    <output_dir>/<video_id>/
        meta.json           # video metadata, canonical watch URL, and cache schema info
        media.mp4           # staged local file (copy/symlink) or <=240p yt-dlp download

Inference cache bundles (``av.json`` / ``av_<idx>.json`` and ``transcript.json`` /
``tr_<idx>.json``) can later be placed in the same ``<video_id>/`` directory for
``childsafe_api.adapters.demo_cache.LocalDemoCache``.

Usage examples:
    uv run python scripts/prepare_demo_cache.py --init-manifest
    uv run python scripts/prepare_demo_cache.py --manifest cache/demo_pack/manifest.example.json
    uv run python scripts/prepare_demo_cache.py --manifest my_demo.json --source-dir ./raw_demo
    uv run python scripts/prepare_demo_cache.py --manifest my_demo.json --download --cookies cookies.txt
    uv run python scripts/prepare_demo_cache.py --manifest my_demo.json --upload-modal
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil

# subprocess is used only with fixed argv and shell=False for explicit --upload-modal.
import subprocess  # nosec B404
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
YOUTUBE_WATCH_PREFIX = "https://www.youtube.com/watch?v="
DEFAULT_OUTPUT_DIR = Path("cache/demo_pack")
DEFAULT_MANIFEST_TEMPLATE = DEFAULT_OUTPUT_DIR / "manifest.example.json"
DEFAULT_MODAL_VOLUME = "childsafe-demo-cache"
ALLOWED_LOCAL_EXTENSIONS = frozenset({".mp4", ".mkv", ".webm", ".mov", ".m4a", ".wav"})
MAX_MANIFEST_ENTRIES = 20

# Placeholder IDs intentionally match ^[A-Za-z0-9_-]{11}$ so the template validates cleanly.
# Replace each entry with your own authorized/licensed demo clip before downloading or staging.
TEMPLATE_MANIFEST: list[dict[str, str]] = [
    {
        "video_id": "cleanAnim01",
        "label": "safe",
        "title": "REPLACE: Clean animation clip (no harm)",
        "domain": "clean_animation",
        "source": "clean_animation.mp4",
    },
    {
        "video_id": "violHorr002",
        "label": "violence_horror",
        "title": "REPLACE: Violence / horror action scene",
        "domain": "violence_horror",
        "source": "violence_horror.mp4",
    },
    {
        "video_id": "toxicSpch03",
        "label": "toxic_speech",
        "title": "REPLACE: Toxic speech demo (beep + silent mute)",
        "domain": "toxic_speech",
        "source": "toxic_speech.mp4",
    },
    {
        "video_id": "ytShorts004",
        "label": "youtube_shorts",
        "title": "REPLACE: Vertical YouTube Shorts clip",
        "domain": "youtube_shorts",
        "source": "youtube_shorts.mp4",
    },
    {
        "video_id": "hardNeg0005",
        "label": "safe_hard_negative",
        "title": "REPLACE: Optional fast-paced benign/hard-negative clip",
        "domain": "hard_negative",
        "source": "hard_negative.mp4",
    },
]


@dataclass(frozen=True)
class DemoManifestEntry:
    """Validated metadata for a single video in the pre-cached Demo Pack."""

    video_id: str
    label: str
    title: str
    domain: str
    source: str = ""

    @property
    def watch_url(self) -> str:
        """Return the canonical YouTube watch URL built from the validated video ID."""
        return build_youtube_watch_url(self.video_id)


def build_youtube_watch_url(video_id: str) -> str:
    """Validate a YouTube video ID and prepend the fixed watch URL prefix (prevents CWE-88)."""
    if not isinstance(video_id, str) or not VIDEO_ID_RE.fullmatch(video_id):
        raise ValueError(f"Invalid video_id {video_id!r}: must match ^[A-Za-z0-9_-]{{11}}$")
    return f"{YOUTUBE_WATCH_PREFIX}{video_id}"


def safe_resolve_under(base_dir: Path, candidate: Path) -> Path:
    """Resolve ``candidate`` and ensure it stays within ``base_dir`` (prevents CWE-22)."""
    resolved_base = base_dir.resolve()
    resolved_target = candidate.resolve()
    if not resolved_target.is_relative_to(resolved_base):
        raise ValueError(
            f"Path escapes allowed base directory: {candidate} is outside {resolved_base}"
        )
    return resolved_target


def write_manifest_template(target_path: Path) -> Path:
    """Write the example Demo Pack manifest JSON template to ``target_path``."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(
        json.dumps(TEMPLATE_MANIFEST, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return target_path


def load_manifest(manifest_path: Path) -> list[DemoManifestEntry]:
    """Load and validate a Demo Pack manifest JSON list."""
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifest file not found: {manifest_path}")

    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw, list) or not raw:
        raise ValueError("Manifest JSON must be a non-empty list of video entries.")
    if len(raw) > MAX_MANIFEST_ENTRIES:
        raise ValueError(f"Manifest exceeds maximum allowed entries ({MAX_MANIFEST_ENTRIES}).")

    entries: list[DemoManifestEntry] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(f"Manifest entry #{idx} must be a JSON object.")

        video_id = item.get("video_id", "")
        # Validate immediately so downstream URL and path builders only see safe IDs.
        build_youtube_watch_url(video_id)
        if video_id in seen_ids:
            raise ValueError(f"Duplicate video_id in manifest: {video_id}")
        seen_ids.add(video_id)

        label = str(item.get("label", "")).strip()
        title = str(item.get("title", "")).strip()
        domain = str(item.get("domain", "")).strip()
        source = str(item.get("source", "")).strip()
        if not label or not title or not domain:
            raise ValueError(
                f"Manifest entry '{video_id}' requires non-empty label, title, and domain."
            )

        entries.append(
            DemoManifestEntry(
                video_id=video_id,
                label=label,
                title=title,
                domain=domain,
                source=source,
            )
        )
    return entries


def _stage_local_media(
    source_path: Path,
    base_dir: Path,
    video_dir: Path,
    link_mode: str,
) -> tuple[str, str]:
    """Validate and copy or symlink a local source media file into ``video_dir``."""
    candidate = source_path if source_path.is_absolute() else base_dir / source_path
    resolved_src = safe_resolve_under(base_dir, candidate)
    if not resolved_src.is_file():
        raise FileNotFoundError(f"Local source media file not found: {resolved_src}")

    suffix = resolved_src.suffix.lower()
    if suffix not in ALLOWED_LOCAL_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_LOCAL_EXTENSIONS))
        raise ValueError(f"Unsupported local media extension '{suffix}'. Allowed: {allowed}")

    dest_name = f"media{suffix}"
    dest_path = safe_resolve_under(video_dir, video_dir / dest_name)
    if dest_path.exists() or dest_path.is_symlink():
        dest_path.unlink()

    if link_mode == "symlink":
        os.symlink(resolved_src, dest_path)
        return dest_name, "local_symlink"

    shutil.copy2(resolved_src, dest_path)
    return dest_name, "local_copy"


def _download_with_ytdlp(
    entry: DemoManifestEntry,
    video_dir: Path,
    cookies_path: Path | None,
) -> tuple[str, str]:
    """Download <=240p MP4+audio using yt-dlp with the Node.js JS runtime."""
    try:
        import yt_dlp
    except ImportError as exc:
        raise RuntimeError(
            "yt-dlp is not installed. Run `uv sync --extra ml` or pass local media instead."
        ) from exc

    node_path = shutil.which("node")
    if node_path is None:
        raise RuntimeError("Node.js runtime (`node`) not found in PATH; required for yt-dlp.")

    out_template = str(safe_resolve_under(video_dir, video_dir / "media.%(ext)s"))
    opts: dict[str, Any] = {
        "format": (
            "bestvideo[height<=240][ext=mp4]+bestaudio[ext=m4a]/"
            "best[height<=240][ext=mp4]/best[height<=240]"
        ),
        "merge_output_format": "mp4",
        "outtmpl": out_template,
        "noplaylist": True,
        "restrictfilenames": True,
        "socket_timeout": 30,
        "js_runtimes": {"node": {"path": node_path}},
        "remote_components": ["ejs:github"],
    }

    if cookies_path is not None:
        resolved_cookies = cookies_path.resolve()
        if not resolved_cookies.is_file():
            raise FileNotFoundError(f"Cookies file not found: {resolved_cookies}")
        opts["cookiefile"] = str(resolved_cookies)

    url = entry.watch_url
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([url])

    for candidate in sorted(video_dir.glob("media.*")):
        if candidate.is_file() and candidate.suffix.lower() in ALLOWED_LOCAL_EXTENSIONS:
            return candidate.name, "yt_dlp_240p"

    raise RuntimeError(f"yt-dlp finished for {entry.video_id} but no media file was produced.")


def _write_meta_json(
    entry: DemoManifestEntry,
    video_dir: Path,
    media_file: str | None,
    media_mode: str,
) -> Path:
    """Write ``<output_dir>/<video_id>/meta.json`` matching the ``LocalDemoCache`` layout."""
    meta_path = safe_resolve_under(video_dir, video_dir / "meta.json")
    payload: dict[str, Any] = {
        "video_id": entry.video_id,
        "url": entry.watch_url,
        "label": entry.label,
        "title": entry.title,
        "domain": entry.domain,
        "source": entry.source,
        "media_file": media_file,
        "media_mode": media_mode,
        "staged_at_utc": datetime.now(tz=UTC).isoformat(),
        "cache_layout": {
            "av_files": ["av.json", "av_<window_idx>.json"],
            "transcript_files": ["transcript.json", "tr_<chunk_idx>.json"],
        },
    }
    meta_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return meta_path


def stage_demo_pack(
    entries: list[DemoManifestEntry],
    output_dir: Path,
    *,
    source_video: Path | None,
    source_dir: Path | None,
    link_mode: str,
    download: bool,
    cookies_path: Path | None,
) -> list[dict[str, str]]:
    """Stage each manifest entry into ``<output_dir>/<video_id>/``."""
    output_dir.mkdir(parents=True, exist_ok=True)
    if source_video is not None and len(entries) != 1:
        raise ValueError("--source-video can only be used with a single-entry manifest.")

    base_source_dir = (source_dir or Path.cwd()).resolve()
    summary: list[dict[str, str]] = []

    for entry in entries:
        video_dir = safe_resolve_under(output_dir, output_dir / entry.video_id)
        video_dir.mkdir(parents=True, exist_ok=True)

        media_file: str | None = None
        media_mode = "metadata_only"

        if source_video is not None:
            media_file, media_mode = _stage_local_media(
                source_video,
                base_source_dir,
                video_dir,
                link_mode,
            )
        elif source_dir is not None and entry.source:
            media_file, media_mode = _stage_local_media(
                Path(entry.source),
                base_source_dir,
                video_dir,
                link_mode,
            )
        elif download:
            media_file, media_mode = _download_with_ytdlp(entry, video_dir, cookies_path)

        meta_path = _write_meta_json(entry, video_dir, media_file, media_mode)
        summary.append(
            {
                "video_id": entry.video_id,
                "mode": media_mode,
                "meta_path": str(meta_path),
            }
        )

    return summary


def upload_to_modal_volume(output_dir: Path, volume_name: str) -> None:
    """Upload staged Demo Pack directory to a Modal Volume without a shell."""
    modal_bin = shutil.which("modal")
    if modal_bin is None:
        raise RuntimeError("`modal` CLI not found in PATH. Run `uv sync --extra deploy` first.")
    cmd = [modal_bin, "volume", "put", volume_name, str(output_dir), "/"]
    subprocess.run(cmd, shell=False, check=True)  # noqa: S603  # nosec B603


def print_handoff_instructions(output_dir: Path, volume_name: str) -> None:
    """Print Modal Volume upload and Google Drive Colab fallback instructions."""
    modal_cmd = f"modal volume put {volume_name} {output_dir} /"
    print("\n--- Modal Volume Upload Command ---")
    print(modal_cmd)
    print("\n--- Google Drive (Colab T4 Fallback) ---")
    print(f"1. Copy the staged folder `{output_dir}` to Google Drive, e.g.:")
    print("   MyDrive/childsafe-avt/demo_pack/")
    print("2. Mount Google Drive in your Colab T4 notebook:")
    print("   from google.colab import drive; drive.mount('/content/drive')")
    print("3. Point `CHILDSAFE_DEMO_CACHE_DIR` to:")
    print("   /content/drive/MyDrive/childsafe-avt/demo_pack")
    print("4. Remember: `cache/` is gitignored; do not commit raw demo media or labels.")


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for ``prepare_demo_cache.py``."""
    parser = argparse.ArgumentParser(
        description=(
            "Stage a pre-cached Demo Pack matching LocalDemoCache layout "
            "(<output-dir>/<video_id>/meta.json + optional media)."
        )
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Target directory for the staged Demo Pack (default: {DEFAULT_OUTPUT_DIR}).",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        help="Path to JSON manifest list of {video_id, label, title, domain, source}.",
    )
    parser.add_argument(
        "--init-manifest",
        nargs="?",
        const=str(DEFAULT_MANIFEST_TEMPLATE),
        default=None,
        metavar="PATH",
        help=(
            "Write an example template manifest JSON (4-6 demo slots) and exit. "
            f"Defaults to {DEFAULT_MANIFEST_TEMPLATE}."
        ),
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=None,
        help="Base directory containing local source media referenced by manifest `source` fields.",
    )
    parser.add_argument(
        "--source-video",
        type=Path,
        default=None,
        help="Single local source video path (requires a 1-entry manifest; validated under --source-dir or cwd).",
    )
    parser.add_argument(
        "--link-mode",
        choices=("copy", "symlink"),
        default="copy",
        help="How to stage local media files into <output-dir>/<video_id>/ (default: copy).",
    )
    parser.add_argument(
        "--download",
        action="store_true",
        help="Download <=240p mp4+audio via yt-dlp (Node.js runtime) only when explicitly set.",
    )
    parser.add_argument(
        "--cookies",
        type=Path,
        default=None,
        help="Optional Netscape cookies.txt path passed to yt-dlp when --download is enabled.",
    )
    parser.add_argument(
        "--modal-volume",
        default=DEFAULT_MODAL_VOLUME,
        help=f"Modal Volume name printed/used for upload (default: {DEFAULT_MODAL_VOLUME}).",
    )
    parser.add_argument(
        "--upload-modal",
        action="store_true",
        help="Run `modal volume put <volume> <output-dir> /` with shell=False after staging.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.init_manifest is not None:
        template_path = write_manifest_template(Path(args.init_manifest))
        print(f"Wrote template manifest to: {template_path}")
        print("Replace the placeholder 11-char video_id values and titles with your demo clips.")
        return 0

    if args.manifest is None:
        parser.error("Either --manifest or --init-manifest is required.")

    if args.cookies is not None and not args.download:
        parser.error("--cookies is only valid when --download is enabled.")

    entries = load_manifest(args.manifest)
    summary = stage_demo_pack(
        entries,
        args.output_dir,
        source_video=args.source_video,
        source_dir=args.source_dir,
        link_mode=args.link_mode,
        download=args.download,
        cookies_path=args.cookies,
    )

    print(f"Staged {len(summary)} demo cache entries into {args.output_dir}:")
    for item in summary:
        print(f"  - {item['video_id']} [{item['mode']}] -> {item['meta_path']}")

    if args.upload_modal:
        upload_to_modal_volume(args.output_dir, args.modal_volume)
        print(f"Uploaded {args.output_dir} to Modal Volume '{args.modal_volume}'.")

    print_handoff_instructions(args.output_dir, args.modal_volume)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
