"""Read-only authenticated HTTP Range server for streaming local videos via Cloudflare Tunnel."""

from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

CHUNK_SIZE_BYTES = 1024 * 1024  # 1 MiB streaming chunk
TRYCLOUDFLARE_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
PUBLIC_MANIFEST_FIELDS = (
    "video_id",
    "dataset",
    "split",
    "group_id",
    "domain",
    "duration_sec",
    "size_bytes",
    "has_audio",
    "label",
    "mask",
)


def _sanitize_record(record: dict[str, Any]) -> dict[str, Any]:
    """Strip internal filesystem paths before exposing manifest entries to Colab."""
    return {k: record[k] for k in PUBLIC_MANIFEST_FIELDS if k in record}


def _load_manifest_map(
    manifest_path: Path,
    raw_dir: Path,
) -> tuple[list[dict[str, Any]], dict[str, Path]]:
    """Load manifest JSON and validate every video path stays under raw_dir."""
    raw_root = raw_dir.resolve()
    entries: list[dict[str, Any]] = json.loads(manifest_path.read_text(encoding="utf-8"))
    public_entries: list[dict[str, Any]] = []
    video_map: dict[str, Path] = {}

    for item in entries:
        vid = str(item["video_id"])
        rel = str(item["rel_path"])
        candidate = (raw_root / rel).resolve()
        if not candidate.is_relative_to(raw_root) or candidate == raw_root:
            raise ValueError(f"Unsafe manifest path outside raw_dir for {vid}")
        if not candidate.is_file():
            raise FileNotFoundError(f"Missing media file for {vid}: {candidate}")
        video_map[vid] = candidate
        public_entries.append(_sanitize_record(item))

    return public_entries, video_map


def _load_optional_manifest(path: Path | None) -> list[dict[str, Any]]:
    if path is None or not path.exists():
        return []
    entries: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return [_sanitize_record(item) for item in entries]


def _parse_range_header(range_header: str, file_size: int) -> tuple[int, int] | None:
    """Parse HTTP Range header ('bytes=start-end'); return inclusive (start, end) or None if invalid."""
    if not range_header.startswith("bytes="):
        return None
    spec = range_header[6:].strip()
    if "," in spec or "-" not in spec:
        return None
    start_str, end_str = spec.split("-", 1)
    if not start_str and not end_str:
        return None
    try:
        if not start_str:
            suffix = int(end_str)
            if suffix <= 0:
                return None
            start = max(0, file_size - suffix)
            end = file_size - 1
            return (start, end)
        start = int(start_str)
        end = file_size - 1 if not end_str else min(int(end_str), file_size - 1)
    except ValueError:
        return None
    if start < 0 or start >= file_size or end < start:
        return None
    return (start, end)


class TunnelServerState:
    """Immutable state shared across HTTP handler threads."""

    def __init__(
        self,
        auth_token: str,
        manifests: dict[str, list[dict[str, Any]]],
        video_map: dict[str, Path],
    ) -> None:
        self.auth_token = auth_token
        self.manifests = manifests
        self.video_map = video_map


def _make_handler(state: TunnelServerState) -> type[BaseHTTPRequestHandler]:
    class TunnelRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Keep logs concise without ever printing auth tokens or full headers.
            msg = format % args
            print(f"[tunnel] {self.address_string()} - {msg}")

        def _is_authorized(self) -> bool:
            provided = self.headers.get("X-Auth-Token", "")
            return bool(provided) and hmac.compare_digest(provided, state.auth_token)

        def _send_json(self, status: HTTPStatus, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if not self._is_authorized():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return

            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/health":
                self._send_json(
                    HTTPStatus.OK,
                    {"status": "ok", "videos": len(state.video_map)},
                )
                return

            if path == "/manifest":
                qs = parse_qs(parsed.query)
                mode = qs.get("mode", ["full"])[0]
                if mode not in state.manifests:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "unknown_manifest_mode"})
                    return
                items = state.manifests[mode]
                ds_filter = qs.get("dataset", [None])[0]
                if ds_filter:
                    items = [row for row in items if row.get("dataset") == ds_filter]
                self._send_json(HTTPStatus.OK, items)
                return

            if path.startswith("/video/"):
                video_id = path[len("/video/") :]
                # Reject any path separators or traversal characters in video_id.
                if not video_id or "/" in video_id or "\\" in video_id or ".." in video_id:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_video_id"})
                    return
                file_path = state.video_map.get(video_id)
                if file_path is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "video_not_found"})
                    return
                self._serve_video_file(file_path)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

        def _serve_video_file(self, file_path: Path) -> None:
            file_size = file_path.stat().st_size
            range_hdr = self.headers.get("Range")

            if range_hdr is not None:
                parsed_range = _parse_range_header(range_hdr, file_size)
                if parsed_range is None:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                start, end = parsed_range
                status = HTTPStatus.PARTIAL_CONTENT
            else:
                start, end = 0, max(0, file_size - 1)
                status = HTTPStatus.OK

            content_length = (end - start + 1) if file_size > 0 else 0
            self.send_response(status)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(content_length))
            if status == HTTPStatus.PARTIAL_CONTENT:
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            self.end_headers()

            if content_length == 0:
                return

            remaining = content_length
            with file_path.open("rb") as fh:
                fh.seek(start)
                while remaining > 0:
                    chunk = fh.read(min(CHUNK_SIZE_BYTES, remaining))
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        break
                    remaining -= len(chunk)

    return TunnelRequestHandler


def create_server(
    manifest_path: Path,
    raw_dir: Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    auth_token: str | None = None,
    pilot_manifest_path: Path | None = None,
    ablation_manifest_path: Path | None = None,
) -> tuple[ThreadingHTTPServer, str]:
    """Create a configured read-only ThreadingHTTPServer bound to loopback."""
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError(f"Refusing to bind non-loopback host '{host}' without tunnel")

    token = auth_token or os.environ.get("TUNNEL_AUTH_TOKEN") or secrets.token_urlsafe(32)
    full_items, video_map = _load_manifest_map(manifest_path, raw_dir)

    manifest_dir = manifest_path.parent
    pilot_path = pilot_manifest_path or (manifest_dir / "pilot_manifest.json")
    ablation_path = ablation_manifest_path or (manifest_dir / "ablation_wn_manifest.json")

    manifests = {
        "full": full_items,
        "pilot": _load_optional_manifest(pilot_path),
        "ablation_wn": _load_optional_manifest(ablation_path),
    }
    state = TunnelServerState(auth_token=token, manifests=manifests, video_map=video_map)
    server = ThreadingHTTPServer((host, port), _make_handler(state))
    return server, token


def _spawn_cloudflared(local_url: str) -> subprocess.Popen[str]:
    exe = shutil.which("cloudflared")
    if not exe:
        raise FileNotFoundError(
            "cloudflared not found in PATH. Install on Windows via: "
            "winget install --id Cloudflare.cloudflared"
        )
    proc = subprocess.Popen(  # noqa: S603 - fixed binary path from shutil.which
        [exe, "tunnel", "--url", local_url],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        shell=False,
    )

    def _watch_logs() -> None:
        if proc.stdout is None:
            return
        announced = False
        for line in proc.stdout:
            if not announced:
                match = TRYCLOUDFLARE_RE.search(line)
                if match:
                    announced = True
                    print(f"\n[cloudflared] Public Quick Tunnel URL: {match.group(0)}")
                    print("[cloudflared] Paste this URL and X-Auth-Token into Google Colab.\n")

    threading.Thread(target=_watch_logs, daemon=True).start()
    return proc


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve local videos safely to Colab via Cloudflare Tunnel.")
    parser.add_argument("--manifest", type=Path, default=Path("data/manifests/manifest.json"))
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--token", type=str, default=None, help="Optional X-Auth-Token (default: random 32-byte)")
    parser.add_argument("--spawn-cloudflared", action="store_true", help="Also launch cloudflared quick tunnel")
    args = parser.parse_args()

    server, token = create_server(
        manifest_path=args.manifest,
        raw_dir=args.raw_dir,
        host=args.host,
        port=args.port,
        auth_token=args.token,
    )
    local_url = f"http://{args.host}:{server.server_address[1]}"
    print(f"Serving manifest ({args.manifest}) on {local_url} (loopback only)")
    print(f"X-Auth-Token: {token}")

    cf_proc: subprocess.Popen[str] | None = None
    if args.spawn_cloudflared:
        cf_proc = _spawn_cloudflared(local_url)
    else:
        print(f"Run in another terminal: cloudflared tunnel --url {local_url}")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down tunnel server...")
    finally:
        server.server_close()
        if cf_proc is not None and cf_proc.poll() is None:
            cf_proc.terminate()


if __name__ == "__main__":
    main()
