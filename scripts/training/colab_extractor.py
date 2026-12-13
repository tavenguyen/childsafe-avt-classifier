"""3-Stage Streaming Feature Extractor for Google Colab T4 (Downloader -> CPU Decoder -> GPU FP16)."""

from __future__ import annotations

import argparse
import json
import os
import queue
import random
import re
import shutil
import subprocess
import tarfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import torch

from scripts.training import (
    AUDIO_SAMPLE_RATE,
    DEFAULT_BACKBONES,
    DEFAULT_N_CLIP,
    DEFAULT_WINDOW_SEC,
    FEATURE_DIM,
    N_CLIP_FRAME_INDICES,
    NUM_VIDEOMAE_FRAMES,
)

# Within the 8-frame SigLIP superset (0, 2, 4, 6, 8, 10, 12, 14), indices for each N_CLIP:
SUPERSET_8_SUBSETS: dict[int, tuple[int, ...]] = {
    1: (4,),
    2: (2, 6),
    4: (1, 3, 5, 7),
    8: (0, 1, 2, 3, 4, 5, 6, 7),
}


@dataclass
class DecodedChunk:
    """Bounded RAM chunk of decoded frames and audio passed from CPU thread to GPU thread."""

    record: dict[str, Any]
    frames_uint8: np.ndarray  # (C_win, 16, 224, 224, 3)
    audio_windows: list[np.ndarray]
    audio_valid: list[bool]
    is_first: bool
    is_last: bool
    total_windows: int
    duration_sec: float


@dataclass
class VideoTiming:
    """Per-video timing across 3 pipeline stages for Pilot Benchmark."""

    video_id: str
    dataset: str
    duration_sec: float
    size_bytes: int
    download_sec: float = 0.0
    cpu_decode_sec: float = 0.0
    gpu_extract_sec: float = 0.0


def load_done_ids(drive_dataset_dir: Path) -> set[str]:
    """Read already-extracted video_ids from done_ids.jsonl and existing tar shards."""
    done: set[str] = set()
    done_log = drive_dataset_dir / "done_ids.jsonl"
    if done_log.exists():
        for line in done_log.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                done.add(str(json.loads(line)["video_id"]))
            except (json.JSONDecodeError, KeyError):
                continue

    for tar_path in sorted(drive_dataset_dir.glob("shard_*.tar")):
        try:
            with tarfile.open(tar_path, "r") as tf:
                for member in tf.getmembers():
                    if member.isfile() and member.name.endswith(".pt"):
                        done.add(Path(member.name).stem)
        except tarfile.TarError:
            continue
    return done


def _next_shard_index(drive_dataset_dir: Path) -> int:
    existing = []
    for p in drive_dataset_dir.glob("shard_*.tar"):
        match = re.search(r"shard_(\d+)\.tar$", p.name)
        if match:
            existing.append(int(match.group(1)))
    return (max(existing) + 1) if existing else 1


def sync_pt_batch_to_drive(
    local_pt_dir: Path,
    drive_dataset_dir: Path,
    pending_items: list[tuple[Path, str]],
) -> None:
    """Pack up to 50 .pt files into an uncompressed tar shard and append done_ids.jsonl."""
    if not pending_items:
        return
    drive_dataset_dir.mkdir(parents=True, exist_ok=True)
    shard_idx = _next_shard_index(drive_dataset_dir)
    shard_name = f"shard_{shard_idx:04d}.tar"
    tmp_tar = local_pt_dir / f".{shard_name}.tmp"
    dest_tar = drive_dataset_dir / shard_name

    with tarfile.open(tmp_tar, "w") as tf:
        for pt_path, _ in pending_items:
            tf.add(pt_path, arcname=pt_path.name)

    shutil.copy2(tmp_tar, dest_tar)
    tmp_tar.unlink(missing_ok=True)

    done_log = drive_dataset_dir / "done_ids.jsonl"
    with done_log.open("a", encoding="utf-8") as fh:
        for pt_path, vid in pending_items:
            fh.write(json.dumps({"video_id": vid, "shard": shard_name}) + "\n")
            pt_path.unlink(missing_ok=True)


def _download_with_resume(
    client: httpx.Client,
    url: str,
    dest_path: Path,
    auth_token: str,
    max_retries: int = 5,
) -> int:
    """Stream video over HTTPS tunnel with Range resume and exponential backoff."""
    part_path = dest_path.with_suffix(".mp4.part")
    headers_base = {"X-Auth-Token": auth_token}

    for attempt in range(max_retries):
        existing_bytes = part_path.stat().st_size if part_path.exists() else 0
        headers = dict(headers_base)
        if existing_bytes > 0:
            headers["Range"] = f"bytes={existing_bytes}-"

        try:
            with client.stream("GET", url, headers=headers, timeout=httpx.Timeout(30.0, read=120.0)) as resp:
                if resp.status_code == 416:
                    part_path.unlink(missing_ok=True)
                    continue
                if resp.status_code >= 500:
                    raise httpx.HTTPStatusError("Server/tunnel error", request=resp.request, response=resp)
                resp.raise_for_status()

                mode = "ab" if resp.status_code == 206 and existing_bytes > 0 else "wb"
                with part_path.open(mode) as fh:
                    for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                        if chunk:
                            fh.write(chunk)
                part_path.replace(dest_path)
                return dest_path.stat().st_size
        except (httpx.RequestError, httpx.HTTPStatusError) as exc:
            if attempt == max_retries - 1:
                raise RuntimeError(f"Failed downloading {url} after {max_retries} retries: {exc}") from exc
            sleep_sec = (2**attempt) + random.uniform(0.1, 0.8)  # noqa: S311 - retry jitter
            time.sleep(sleep_sec)
    raise RuntimeError(f"Unreachable retry exit for {url}")


def _extract_audio_pcm_16k(mp4_path: Path) -> np.ndarray | None:
    """Decode mono 16 kHz float32 PCM waveform via ffmpeg safely; return None if silent/no audio."""
    resolved = mp4_path.resolve()
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-i",
        str(resolved),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(AUDIO_SAMPLE_RATE),
        "-f",
        "f32le",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=120, check=False, shell=False)  # noqa: S603
    if proc.returncode != 0 or not proc.stdout:
        return None
    pcm = np.frombuffer(proc.stdout, dtype=np.float32)
    if pcm.size == 0:
        return None
    return pcm


def _probe_duration_ffprobe(mp4_path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(mp4_path.resolve()),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=False, shell=False)  # noqa: S603
    val = proc.stdout.strip()
    if not val:
        raise ValueError(f"ffprobe failed to read duration: {mp4_path}")
    return max(0.1, float(val))


def _decode_video_windows_ffmpeg(
    mp4_path: Path,
    window_sec: float,
    chunk_windows: int,
) -> tuple[float, int, list[tuple[int, np.ndarray]]]:
    """Single-pass streaming ffmpeg decoder for AV1/VP9 or streams unsupported by decord."""
    duration_sec = _probe_duration_ffprobe(mp4_path)
    total_windows = max(1, int(duration_sec // window_sec))
    fps_eff = NUM_VIDEOMAE_FRAMES / window_sec
    frame_bytes = 224 * 224 * 3
    win_bytes = NUM_VIDEOMAE_FRAMES * frame_bytes

    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-i",
        str(mp4_path.resolve()),
        "-vf",
        f"fps={fps_eff:.6f},scale=224:224:flags=bilinear",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, shell=False)  # noqa: S603
    chunks: list[tuple[int, np.ndarray]] = []
    try:
        assert proc.stdout is not None
        for start_w in range(0, total_windows, chunk_windows):
            end_w = min(total_windows, start_w + chunk_windows)
            c_win = end_w - start_w
            need_bytes = c_win * win_bytes
            raw = proc.stdout.read(need_bytes)
            arr = np.zeros((c_win, NUM_VIDEOMAE_FRAMES, 224, 224, 3), dtype=np.uint8)
            n_frames = len(raw) // frame_bytes
            if n_frames > 0:
                flat = np.frombuffer(raw[: n_frames * frame_bytes], dtype=np.uint8).reshape(n_frames, 224, 224, 3)
                for w_i in range(c_win):
                    f0 = w_i * NUM_VIDEOMAE_FRAMES
                    f1 = min(n_frames, f0 + NUM_VIDEOMAE_FRAMES)
                    if f0 < n_frames:
                        k = f1 - f0
                        arr[w_i, :k] = flat[f0:f1]
                        if k < NUM_VIDEOMAE_FRAMES:
                            arr[w_i, k:] = flat[f1 - 1 : f1]
            chunks.append((start_w, arr))
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
        proc.wait(timeout=30)
    return duration_sec, total_windows, chunks


def _decode_video_windows_chunked(
    mp4_path: Path,
    window_sec: float,
    chunk_windows: int,
) -> tuple[float, int, list[tuple[int, np.ndarray]]]:
    """Decode video into (C_win, 16, 224, 224, 3) chunks using decord with ffmpeg fallback."""
    try:
        from decord import VideoReader, cpu  # type: ignore[import-not-found]

        vr = VideoReader(str(mp4_path), ctx=cpu(0), width=224, height=224)
        total_frames = len(vr)
        if total_frames <= 0:
            raise ValueError(f"Empty video stream: {mp4_path}")
        fps = float(vr.get_avg_fps() or 30.0)
        duration_sec = total_frames / max(1e-3, fps)
        total_windows = max(1, int(duration_sec // window_sec))

        chunks: list[tuple[int, np.ndarray]] = []
        for start_w in range(0, total_windows, chunk_windows):
            end_w = min(total_windows, start_w + chunk_windows)
            frame_indices: list[int] = []
            for w_idx in range(start_w, end_w):
                t0 = w_idx * window_sec
                t1 = min(duration_sec, (w_idx + 1) * window_sec)
                if t1 <= t0:
                    t1 = duration_sec
                f0 = min(total_frames - 1, max(0, int(round(t0 * fps))))
                f1 = min(total_frames - 1, max(f0, int(round(t1 * fps)) - 1))
                lin = np.linspace(f0, f1, num=NUM_VIDEOMAE_FRAMES, dtype=np.int64)
                frame_indices.extend(lin.tolist())

            batch_arr = vr.get_batch(frame_indices).asnumpy()  # (C_win * 16, 224, 224, 3) uint8
            batch_arr = batch_arr.reshape(end_w - start_w, NUM_VIDEOMAE_FRAMES, 224, 224, 3)
            chunks.append((start_w, batch_arr))
        return duration_sec, total_windows, chunks
    except Exception:  # noqa: BLE001
        return _decode_video_windows_ffmpeg(mp4_path, window_sec, chunk_windows)


class FrozenBackboneBundle:
    """Holds VideoMAE, SigLIP/CLIP, and AST frozen encoders in FP16 inference mode."""

    def __init__(
        self,
        videomae_id: str,
        static_vision_id: str,
        audio_id: str,
        revision: str | None = None,
        device: str = "cuda",
    ) -> None:
        from transformers import (
            ASTFeatureExtractor,
            ASTModel,
            AutoImageProcessor,
            AutoModel,
            VideoMAEImageProcessor,
            VideoMAEModel,
        )

        self.device = torch.device(device if torch.cuda.is_available() else "cpu")
        self.dtype = torch.float16 if self.device.type == "cuda" else torch.float32
        hf_kwargs: dict[str, Any] = {"revision": revision} if revision else {}

        self.vmae_proc = VideoMAEImageProcessor.from_pretrained(videomae_id, **hf_kwargs)
        self.vmae = VideoMAEModel.from_pretrained(videomae_id, **hf_kwargs).to(self.device, dtype=self.dtype).eval()

        self.stat_proc = AutoImageProcessor.from_pretrained(static_vision_id, **hf_kwargs)
        self.stat_model = AutoModel.from_pretrained(static_vision_id, **hf_kwargs).to(self.device, dtype=self.dtype).eval()

        self.ast_proc = ASTFeatureExtractor.from_pretrained(audio_id, **hf_kwargs)
        self.ast = ASTModel.from_pretrained(audio_id, **hf_kwargs).to(self.device, dtype=self.dtype).eval()

    @torch.inference_mode()
    def encode_videomae_batch(self, frames_uint8: np.ndarray) -> torch.Tensor:
        """frames_uint8: (B, 16, 224, 224, 3) -> (B, 768) float16 on CPU."""
        videos = [list(clip) for clip in frames_uint8]
        inputs = self.vmae_proc(videos, return_tensors="pt")
        pixel_values = inputs["pixel_values"].to(self.device, dtype=self.dtype, non_blocking=True)
        out = self.vmae(pixel_values=pixel_values)
        feats = out.last_hidden_state.mean(dim=1)
        return feats.to(dtype=torch.float16).cpu()

    @torch.inference_mode()
    def encode_static_batch(
        self,
        frames_uint8: np.ndarray,
        n_clip: int,
        export_all_nclip: bool = False,
    ) -> dict[int, torch.Tensor]:
        """Encode static frames using SigLIP/CLIP; returns dict {n_clip: (B, 768)}."""
        batch_size = frames_uint8.shape[0]
        if export_all_nclip:
            indices = N_CLIP_FRAME_INDICES[8]
            target_n_list = (1, 2, 4, 8)
        else:
            indices = N_CLIP_FRAME_INDICES[n_clip]
            target_n_list = (n_clip,)

        selected = frames_uint8[:, indices, :, :, :]  # (B, K, 224, 224, 3)
        flat_imgs = list(selected.reshape(-1, 224, 224, 3))
        inputs = self.stat_proc(images=flat_imgs, return_tensors="pt")
        pixel_values = inputs["pixel_values"].to(self.device, dtype=self.dtype, non_blocking=True)

        if hasattr(self.stat_model, "get_image_features"):
            emb_out = self.stat_model.get_image_features(pixel_values=pixel_values)
            if isinstance(emb_out, torch.Tensor):
                emb = emb_out
            else:
                emb = emb_out.pooler_output if getattr(emb_out, "pooler_output", None) is not None else emb_out.last_hidden_state.mean(dim=1)
        elif hasattr(self.stat_model, "vision_model"):
            v_out = self.stat_model.vision_model(pixel_values=pixel_values)
            emb = v_out.pooler_output if getattr(v_out, "pooler_output", None) is not None else v_out.last_hidden_state.mean(dim=1)
        else:
            v_out = self.stat_model(pixel_values=pixel_values)
            emb = v_out.pooler_output if getattr(v_out, "pooler_output", None) is not None else v_out.last_hidden_state.mean(dim=1)

        emb = emb.view(batch_size, len(indices), -1).to(dtype=torch.float16).cpu()
        if not export_all_nclip:
            return {n_clip: emb.mean(dim=1)}

        return {
            n_val: emb[:, SUPERSET_8_SUBSETS[n_val], :].mean(dim=1)
            for n_val in target_n_list
        }

    @torch.inference_mode()
    def encode_audio_batch(
        self,
        audio_windows: list[np.ndarray],
        audio_valid: list[bool],
    ) -> torch.Tensor:
        """Encode 16 kHz audio windows via AST; silent windows become exact zeros."""
        batch_size = len(audio_windows)
        out_tensor = torch.zeros((batch_size, FEATURE_DIM), dtype=torch.float16)
        valid_indices = [i for i, ok in enumerate(audio_valid) if ok and audio_windows[i].size > 0]
        if not valid_indices:
            return out_tensor

        waves = [audio_windows[i] for i in valid_indices]
        inputs = self.ast_proc(waves, sampling_rate=AUDIO_SAMPLE_RATE, return_tensors="pt")
        input_values = inputs["input_values"].to(self.device, dtype=self.dtype, non_blocking=True)
        ast_out = self.ast(input_values=input_values)
        pooled = (
            ast_out.pooler_output
            if getattr(ast_out, "pooler_output", None) is not None
            else ast_out.last_hidden_state[:, 0, :]
        )
        out_tensor[valid_indices] = pooled.to(dtype=torch.float16).cpu()
        return out_tensor


def run_extraction(args: argparse.Namespace) -> None:
    """Run the 3-stage pipeline and optionally print Pilot Benchmark ETA table."""
    auth_token = args.token or os.environ.get("TUNNEL_AUTH_TOKEN") or ""
    if not auth_token:
        raise ValueError("Missing auth token: pass --token or set TUNNEL_AUTH_TOKEN")

    base_url = args.tunnel_url.rstrip("/")
    headers = {"X-Auth-Token": auth_token}

    with httpx.Client(verify=True, follow_redirects=False, timeout=30.0) as client:
        params: dict[str, str] = {"mode": args.mode}
        if args.dataset:
            params["dataset"] = args.dataset
        resp = client.get(f"{base_url}/manifest", params=params, headers=headers)
        resp.raise_for_status()
        manifest: list[dict[str, Any]] = resp.json()

    drive_out_dir = Path(args.drive_out_dir) / (args.dataset or args.mode)
    done_ids = load_done_ids(drive_out_dir)
    todo = [row for row in manifest if row["video_id"] not in done_ids]
    print(f"Manifest ({args.mode}, dataset={args.dataset or 'all'}): {len(manifest)} total | {len(done_ids)} done | {len(todo)} todo")

    if not todo:
        print("Nothing to extract — all videos already synced.")
        return

    queue_dir = Path(args.queue_dir)
    pt_dir = Path(args.pt_dir)
    queue_dir.mkdir(parents=True, exist_ok=True)
    pt_dir.mkdir(parents=True, exist_ok=True)

    raw_queue: queue.Queue[tuple[dict[str, Any], Path, float] | None] = queue.Queue(maxsize=8)
    decoded_queue: queue.Queue[DecodedChunk | None] = queue.Queue(maxsize=3)
    stop_event = threading.Event()
    failures: list[dict[str, str]] = []
    timings: dict[str, VideoTiming] = {
        row["video_id"]: VideoTiming(
            video_id=row["video_id"],
            dataset=row["dataset"],
            duration_sec=float(row["duration_sec"]),
            size_bytes=int(row["size_bytes"]),
        )
        for row in todo
    }

    bundles = FrozenBackboneBundle(
        videomae_id=args.videomae_id,
        static_vision_id=args.clip_id,
        audio_id=args.ast_id,
        revision=args.revision,
    )

    def _downloader_worker() -> None:
        try:
            with httpx.Client(verify=True, follow_redirects=False) as dl_client:
                for row in todo:
                    if stop_event.is_set():
                        break
                    vid = row["video_id"]
                    dest = queue_dir / f"{vid}.mp4"
                    t0 = time.perf_counter()
                    try:
                        _download_with_resume(dl_client, f"{base_url}/video/{vid}", dest, auth_token)
                        timings[vid].download_sec = time.perf_counter() - t0
                        raw_queue.put((row, dest, timings[vid].download_sec))
                    except Exception as exc:  # noqa: BLE001
                        failures.append({"video_id": vid, "stage": "download", "error": str(exc)})
        finally:
            raw_queue.put(None)

    def _cpu_decoder_worker() -> None:
        try:
            while not stop_event.is_set():
                item = raw_queue.get()
                if item is None:
                    break
                row, mp4_path, _ = item
                vid = row["video_id"]
                t0 = time.perf_counter()
                try:
                    pcm = _extract_audio_pcm_16k(mp4_path)
                    dur_sec, total_win, win_chunks = _decode_video_windows_chunked(
                        mp4_path,
                        window_sec=args.window_sec,
                        chunk_windows=args.decode_chunk_windows,
                    )
                    sr_win = int(round(args.window_sec * AUDIO_SAMPLE_RATE))

                    for c_idx, (start_w, frames_arr) in enumerate(win_chunks):
                        c_win = frames_arr.shape[0]
                        audio_list: list[np.ndarray] = []
                        valid_list: list[bool] = []
                        for local_w in range(c_win):
                            w_idx = start_w + local_w
                            if pcm is None:
                                audio_list.append(np.zeros(0, dtype=np.float32))
                                valid_list.append(False)
                            else:
                                a0 = w_idx * sr_win
                                a1 = a0 + sr_win
                                seg = pcm[a0:a1]
                                if seg.size < sr_win:
                                    seg = np.pad(seg, (0, sr_win - seg.size))
                                audio_list.append(seg)
                                valid_list.append(True)

                        decoded_queue.put(
                            DecodedChunk(
                                record=row,
                                frames_uint8=frames_arr,
                                audio_windows=audio_list,
                                audio_valid=valid_list,
                                is_first=(c_idx == 0),
                                is_last=(c_idx == len(win_chunks) - 1),
                                total_windows=total_win,
                                duration_sec=dur_sec,
                            )
                        )
                    timings[vid].cpu_decode_sec = time.perf_counter() - t0
                except Exception as exc:  # noqa: BLE001
                    failures.append({"video_id": vid, "stage": "cpu_decode", "error": str(exc)})
                finally:
                    # Zero-Retention Cleanup immediately after decoding
                    mp4_path.unlink(missing_ok=True)
        finally:
            decoded_queue.put(None)

    def _gpu_extractor_worker() -> None:
        buffers: dict[str, dict[str, list[torch.Tensor] | list[bool]]] = {}
        pending_sync: list[tuple[Path, str]] = []
        wb = args.window_batch_size

        while not stop_event.is_set():
            chunk = decoded_queue.get()
            if chunk is None:
                break
            row = chunk.record
            vid = row["video_id"]
            t0 = time.perf_counter()

            if chunk.is_first:
                buffers[vid] = {
                    "V_dyn": [],
                    "A": [],
                    "audio_valid": [],
                    **({f"V_stat_{k}": [] for k in (1, 2, 4, 8)} if args.export_all_nclip else {"V_stat": []}),
                }
            elif vid not in buffers:
                # Previous chunk of this video failed and was dropped; skip remaining chunks.
                continue

            buf = buffers[vid]
            c_win = chunk.frames_uint8.shape[0]
            try:
                for b0 in range(0, c_win, wb):
                    b1 = min(c_win, b0 + wb)
                    sub_frames = chunk.frames_uint8[b0:b1]
                    buf["V_dyn"].append(bundles.encode_videomae_batch(sub_frames))  # type: ignore[arg-type]
                    stat_dict = bundles.encode_static_batch(
                        sub_frames,
                        n_clip=args.n_clip,
                        export_all_nclip=args.export_all_nclip,
                    )
                    if args.export_all_nclip:
                        for k, ten in stat_dict.items():
                            buf[f"V_stat_{k}"].append(ten)  # type: ignore[arg-type]
                    else:
                        buf["V_stat"].append(stat_dict[args.n_clip])  # type: ignore[arg-type]

                    sub_audio = chunk.audio_windows[b0:b1]
                    sub_valid = chunk.audio_valid[b0:b1]
                    buf["A"].append(bundles.encode_audio_batch(sub_audio, sub_valid))  # type: ignore[arg-type]
                    buf["audio_valid"].extend(sub_valid)  # type: ignore[arg-type]

                timings[vid].gpu_extract_sec += time.perf_counter() - t0

                if chunk.is_last:
                    v_dyn = torch.cat(buf["V_dyn"], dim=0)  # type: ignore[arg-type]
                    a_ten = torch.cat(buf["A"], dim=0)  # type: ignore[arg-type]
                    aud_valid_t = torch.tensor(buf["audio_valid"], dtype=torch.bool)
                    t_len = v_dyn.shape[0]

                    if t_len < 1 or not torch.isfinite(v_dyn).all() or not torch.isfinite(a_ten).all():
                        raise ValueError(f"Integrity Gate failed for {vid}: T={t_len}")

                    payload: dict[str, Any] = {
                        "V_dyn": v_dyn,
                        "A": a_ten,
                        "audio_valid": aud_valid_t,
                        "label": torch.tensor(row["label"], dtype=torch.float32),
                        "mask": torch.tensor(row["mask"], dtype=torch.float32),
                        "meta": {
                            "video_id": vid,
                            "dataset": row["dataset"],
                            "split": row["split"],
                            "group_id": row["group_id"],
                            "domain": row.get("domain", "unknown"),
                            "duration_sec": chunk.duration_sec,
                            "window_sec": float(args.window_sec),
                            "n_clip": int(args.n_clip),
                            "num_windows": int(t_len),
                        },
                    }
                    if args.export_all_nclip:
                        for k in (1, 2, 4, 8):
                            s_ten = torch.cat(buf[f"V_stat_{k}"], dim=0)  # type: ignore[arg-type]
                            if not torch.isfinite(s_ten).all():
                                raise ValueError(f"Non-finite V_stat_{k} for {vid}")
                            payload[f"V_stat_{k}"] = s_ten
                        payload["V_stat"] = payload[f"V_stat_{args.n_clip}"]
                    else:
                        v_stat = torch.cat(buf["V_stat"], dim=0)  # type: ignore[arg-type]
                        if not torch.isfinite(v_stat).all():
                            raise ValueError(f"Non-finite V_stat for {vid}")
                        payload["V_stat"] = v_stat

                    pt_path = pt_dir / f"{vid}.pt"
                    torch.save(payload, pt_path)
                    pending_sync.append((pt_path, vid))
                    buffers.pop(vid, None)

                    if len(pending_sync) >= args.sync_batch_size:
                        sync_pt_batch_to_drive(pt_dir, drive_out_dir, pending_sync)
                        pending_sync.clear()
            except Exception as exc:  # noqa: BLE001
                print(f"[gpu_extract] Failed on {vid}: {exc}")
                failures.append({"video_id": vid, "stage": "gpu_extract", "error": str(exc)})
                buffers.pop(vid, None)

        if pending_sync:
            sync_pt_batch_to_drive(pt_dir, drive_out_dir, pending_sync)

    wall_start = time.perf_counter()
    t_dl = threading.Thread(target=_downloader_worker, name="DownloaderThread", daemon=True)
    t_cpu = threading.Thread(target=_cpu_decoder_worker, name="CPUDecoderThread", daemon=True)
    t_gpu = threading.Thread(target=_gpu_extractor_worker, name="GPUExtractorThread", daemon=True)

    t_dl.start()
    t_cpu.start()
    t_gpu.start()
    t_dl.join()
    t_cpu.join()
    t_gpu.join()
    wall_total = time.perf_counter() - wall_start

    if failures:
        fail_path = drive_out_dir / "failed_videos.jsonl"
        drive_out_dir.mkdir(parents=True, exist_ok=True)
        with fail_path.open("a", encoding="utf-8") as fh:
            for f in failures:
                fh.write(json.dumps(f) + "\n")
        print(f"Completed with {len(failures)} failures (logged to {fail_path}).")

    if args.mode == "pilot":
        _report_pilot_benchmark(timings, wall_total, drive_out_dir)


def _report_pilot_benchmark(
    timings: dict[str, VideoTiming],
    wall_total_sec: float,
    out_dir: Path,
) -> None:
    completed = [t for t in timings.values() if t.gpu_extract_sec > 0.0]
    if not completed:
        print("Pilot benchmark: no completed videos.")
        return

    tot_mb = sum(t.size_bytes for t in completed) / (1024**2)
    tot_vid_hrs = sum(t.duration_sec for t in completed) / 3600.0
    dl_sec = max(1e-3, sum(t.download_sec for t in completed))
    cpu_sec = max(1e-3, sum(t.cpu_decode_sec for t in completed))
    gpu_sec = max(1e-3, sum(t.gpu_extract_sec for t in completed))

    v_net = tot_mb / dl_sec
    s_cpu = tot_vid_hrs / (cpu_sec / 3600.0)
    s_gpu = tot_vid_hrs / (gpu_sec / 3600.0)
    peak_vram_mb = torch.cuda.max_memory_allocated() / (1024**2) if torch.cuda.is_available() else 0.0

    # Full dataset sizes from manifest blueprint (GB, Hours)
    sessions = [
        ("disturbed-youtube-kids", 15.47, 79.46),
        ("elsagate", 34.67, 165.63),
        ("pornography-2k", 44.82, 140.94),
        ("xd-violence", 66.08, 176.14),
    ]
    bottleneck = max(
        [("Network-Bound", (161.04 * 1024 / v_net) / 3600.0), ("CPU-Bound", 562.17 / s_cpu), ("GPU-Bound", 562.17 / s_gpu)],
        key=lambda x: x[1],
    )[0]

    print("\n=== PILOT BENCHMARK REPORT ===")
    print(f"Wall Time: {wall_total_sec:.1f}s | V_net: {v_net:.2f} MB/s | S_cpu: {s_cpu:.1f}x | S_gpu: {s_gpu:.1f}x | Peak VRAM: {peak_vram_mb:.0f} MB")
    print(f"Primary Bottleneck: {bottleneck}")
    print(f"{'Session':<26} {'T_net (h)':>10} {'T_cpu (h)':>10} {'T_gpu (h)':>10} {'ETA max (h)':>12}")
    print("-" * 72)
    eta_sum = 0.0
    for name, gb, hrs in sessions:
        t_n = (gb * 1024.0 / v_net) / 3600.0
        t_c = hrs / s_cpu
        t_g = hrs / s_gpu
        eta = max(t_n, t_c, t_g)
        eta_sum += eta
        print(f"{name:<26} {t_n:>10.2f} {t_c:>10.2f} {t_g:>10.2f} {eta:>12.2f}")
    print("-" * 72)
    print(f"{'TOTAL (562.17h / 161.04GB)':<26} {'':>10} {'':>10} {'':>10} {eta_sum:>12.2f}")

    out_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "v_net_mb_s": round(v_net, 3),
        "s_cpu_x": round(s_cpu, 2),
        "s_gpu_x": round(s_gpu, 2),
        "peak_vram_mb": round(peak_vram_mb, 1),
        "bottleneck": bottleneck,
        "estimated_total_hours": round(eta_sum, 2),
    }
    (out_dir / "pilot_benchmark.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="3-Stage Colab Feature Extractor (VideoMAE + SigLIP + AST).")
    parser.add_argument("--tunnel-url", type=str, required=True)
    parser.add_argument("--token", type=str, default=None)
    parser.add_argument("--mode", choices=("pilot", "ablation_wn", "full"), default="full")
    parser.add_argument("--dataset", type=str, default=None, help="Filter one dataset (for 4 independent sessions)")
    parser.add_argument("--drive-out-dir", type=Path, default=Path("/content/drive/MyDrive/childsafe_features"))
    parser.add_argument("--queue-dir", type=Path, default=Path("/content/queue"))
    parser.add_argument("--pt-dir", type=Path, default=Path("/content/extracted_pts"))
    parser.add_argument("--window-sec", type=float, default=DEFAULT_WINDOW_SEC)
    parser.add_argument("--n-clip", type=int, choices=(1, 2, 4, 8), default=DEFAULT_N_CLIP)
    parser.add_argument("--export-all-nclip", action="store_true", help="Export V_stat_1/2/4/8 in a single pass")
    parser.add_argument("--decode-chunk-windows", type=int, default=32)
    parser.add_argument("--window-batch-size", type=int, default=16)
    parser.add_argument("--sync-batch-size", type=int, default=50)
    parser.add_argument("--videomae-id", type=str, default=DEFAULT_BACKBONES["videomae"])
    parser.add_argument("--clip-id", type=str, default=DEFAULT_BACKBONES["static_vision"])
    parser.add_argument("--ast-id", type=str, default=DEFAULT_BACKBONES["audio"])
    parser.add_argument("--revision", type=str, default=None)
    args = parser.parse_args()
    run_extraction(args)


if __name__ == "__main__":
    main()
