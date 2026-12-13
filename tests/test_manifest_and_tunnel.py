"""Unit tests for manifest parsing, anti-leakage splits, authenticated HTTP Range tunnel, and tar sync."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import httpx
import torch

from scripts.training.build_manifest import (
    ProbeResult,
    _is_valid_media_file,
    _parse_elsagate,
    _parse_xd_violence,
    _select_stratified_subset,
)
from scripts.training.colab_extractor import load_done_ids, sync_pt_batch_to_drive
from scripts.training.local_tunnel_server import create_server


def test_xd_violence_no_movie_leakage(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    files = [
        raw / "xd-violence" / "training" / "1-1004" / "MovieA__#00-01-00_00-02-00_label_B1-0-0.mp4",
        raw / "xd-violence" / "training" / "1-1004" / "MovieA__#00-03-00_00-04-00_label_B1-0-0.mp4",
        raw / "xd-violence" / "training" / "1-1004" / "MovieB__#00-01-00_00-02-00_label_A.mp4",
        raw / "xd-violence" / "training" / "1-1004" / "MovieC__#00-01-00_00-02-00_label_G-0-0.mp4",
        raw / "xd-violence" / "training" / "1-1004" / "MovieD__#00-01-00_00-02-00_label_A.mp4",
        raw / "xd-violence" / "videos" / "videos" / "TestFilm__#00-01-00_00-02-00_label_B2-0-0.mp4",
    ]
    for f in files:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"mp4")

    probes = {f: ProbeResult(duration_sec=12.0, has_audio=True, size_bytes=3) for f in files}
    records = _parse_xd_violence(raw, files, probes, seed=42)
    assert len(records) == 6

    movie_a_splits = {r.split for r in records if "MovieA" in r.rel_path}
    assert len(movie_a_splits) == 1
    test_recs = [r for r in records if r.split == "test"]
    assert len(test_recs) == 1
    assert test_recs[0].label == [1, 0, 0]
    assert test_recs[0].mask == [1, 0, 0]


def test_elsagate_nested_safe_test_and_macos_filter(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    valid_files = [
        raw / "elsagate" / "train-set" / "elsagate_videos_fold1" / "e1.mp4",
        raw / "elsagate" / "train-set" / "safe_videos_fold1" / "s1.mp4",
        raw / "elsagate" / "train-set" / "elsagate_videos_fold2" / "e2.mp4",
        raw / "elsagate" / "train-set" / "safe_videos_fold2" / "s2.mp4",
        raw / "elsagate" / "test-set" / "elsagate_videos_test" / "et1.mp4",
        raw / "elsagate" / "test-set" / "safe_videos_test" / "safe_videos_test" / "st1.mp4",
    ]
    junk = raw / "elsagate" / "__MACOSX" / "._e1.mp4"
    for f in [*valid_files, junk]:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"mp4")

    assert _is_valid_media_file(valid_files[0]) is True
    assert _is_valid_media_file(junk) is False

    probes = {f: ProbeResult(duration_sec=16.0, has_audio=True, size_bytes=3) for f in valid_files}
    records = _parse_elsagate(raw, valid_files, probes, seed=42)
    assert len(records) == 6
    test_recs = [r for r in records if r.split == "test"]
    assert len(test_recs) == 2
    assert {tuple(r.label) for r in test_recs} == {(0, 1, 0), (0, 0, 0)}


def test_local_tunnel_server_auth_range_and_traversal(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    media = raw / "pornography-2k" / "vPorn000001.mp4"
    media.parent.mkdir(parents=True, exist_ok=True)
    payload_bytes = bytes(range(256)) * 4  # 1024 bytes
    media.write_bytes(payload_bytes)

    manifest_dir = tmp_path / "manifests"
    manifest_dir.mkdir()
    manifest_path = manifest_dir / "manifest.json"
    pilot_path = manifest_dir / "pilot_manifest.json"
    entries = [
        {
            "video_id": "pornography_2k__abc123",
            "dataset": "pornography-2k",
            "split": "train",
            "group_id": "pornography_2k__abc123",
            "rel_path": "pornography-2k/vPorn000001.mp4",
            "domain": "live_action",
            "duration_sec": 20.0,
            "size_bytes": len(payload_bytes),
            "has_audio": False,
            "label": [0, 0, 1],
            "mask": [0, 0, 1],
        }
    ]
    manifest_path.write_text(json.dumps(entries), encoding="utf-8")
    pilot_path.write_text(json.dumps(entries), encoding="utf-8")

    server, token = create_server(manifest_path=manifest_path, raw_dir=raw, host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"

    try:
        with httpx.Client(timeout=5.0) as client:
            # Unauthorized
            r_unauth = client.get(f"{base}/health")
            assert r_unauth.status_code == 401
            r_bad = client.get(f"{base}/health", headers={"X-Auth-Token": "wrong"})
            assert r_bad.status_code == 401

            hdr = {"X-Auth-Token": token}
            r_ok = client.get(f"{base}/health", headers=hdr)
            assert r_ok.status_code == 200
            assert r_ok.json()["videos"] == 1

            # Manifest strips rel_path
            r_man = client.get(f"{base}/manifest?mode=pilot", headers=hdr)
            assert r_man.status_code == 200
            assert "rel_path" not in r_man.json()[0]

            # Path traversal blocked
            r_trav = client.get(f"{base}/video/..%2Fsecret.txt", headers=hdr)
            assert r_trav.status_code in (400, 404)

            # Full download
            r_full = client.get(f"{base}/video/pornography_2k__abc123", headers=hdr)
            assert r_full.status_code == 200
            assert r_full.content == payload_bytes

            # Range 206 partial download
            r_rng = client.get(
                f"{base}/video/pornography_2k__abc123",
                headers={**hdr, "Range": "bytes=100-199"},
            )
            assert r_rng.status_code == 206
            assert r_rng.headers["Content-Range"] == f"bytes 100-199/{len(payload_bytes)}"
            assert r_rng.content == payload_bytes[100:200]

            # Invalid range -> 416
            r_416 = client.get(
                f"{base}/video/pornography_2k__abc123",
                headers={**hdr, "Range": "bytes=5000-6000"},
            )
            assert r_416.status_code == 416
    finally:
        server.shutdown()
        server.server_close()


def test_batch_tar_sync_and_resume_ids(tmp_path: Path) -> None:
    local_pt = tmp_path / "local_pts"
    drive_ds = tmp_path / "drive" / "elsagate"
    local_pt.mkdir(parents=True)

    pending: list[tuple[Path, str]] = []
    for idx in range(3):
        vid = f"elsagate__id{idx}"
        p = local_pt / f"{vid}.pt"
        torch.save({"x": torch.ones(2, 2)}, p)
        pending.append((p, vid))

    sync_pt_batch_to_drive(local_pt, drive_ds, pending)
    assert (drive_ds / "shard_0001.tar").exists()
    assert not any(local_pt.glob("*.pt"))

    done = load_done_ids(drive_ds)
    assert done == {"elsagate__id0", "elsagate__id1", "elsagate__id2"}


def test_select_stratified_subset_balance(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    files = []
    for i in range(10):
        f = raw / "pornography-2k" / f"{'vPorn' if i < 5 else 'vNonPorn'}00000{i}.mp4"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"mp4")
        files.append(f)

    from scripts.training.build_manifest import _parse_binary_folder_dataset

    probes = {f: ProbeResult(duration_sec=10.0 + i * 5.0, has_audio=False, size_bytes=3) for i, f in enumerate(files)}
    recs = _parse_binary_folder_dataset(
        raw,
        "pornography-2k",
        "live_action",
        2,
        lambda p: 1 if p.name.startswith("vPorn") else 0,
        files,
        probes,
        seed=42,
    )
    sub = _select_stratified_subset(recs, per_dataset=4, seed=42, prefer_pilot_diversity=True)
    assert len(sub) == 4
    assert sum(r.label[2] for r in sub) == 2
