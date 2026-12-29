"""Performance guardrail tests for Local Helper ffmpeg threading and concurrency.

All tests run with 0 GPU, 0 real network calls, and 0 real ffmpeg execution.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

_SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import local_helper  # noqa: E402

_FAKE_CDN_URL = "https://rr1---sn-test.googlevideo.com/videoplayback?id=abc123"
_FAKE_WAV_BYTES = (
    b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
    b"\x80\x3e\x00\x00\x00\x7d\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00"
    + b"\x00" * 512
)


def _assert_has_threads_pair(cmd: list[str], expected: str = "2") -> None:
    """Assert that cmd contains the consecutive pair ['-threads', expected] before output."""
    assert "-threads" in cmd, f"Missing -threads in ffmpeg cmd: {cmd}"
    idx = cmd.index("-threads")
    assert idx + 1 < len(cmd) - 1, f"-threads must be placed before output path: {cmd}"
    assert cmd[idx + 1] == expected, f"Expected -threads {expected}, got {cmd[idx + 1]}"


def _assert_decoder_and_encoder_threads(cmd: list[str], expected: str = "2") -> None:
    """Assert exactly one '-threads <N>' before first -i (decoder) and one after -i (encoder)."""
    first_input = cmd.index("-i")
    thread_indices = [i for i, arg in enumerate(cmd) if arg == "-threads"]
    assert len(thread_indices) == 2, f"Expected 2 -threads flags (decode + encode), got {cmd}"
    dec_idx, enc_idx = thread_indices
    assert dec_idx < first_input, f"Decoder -threads must precede -i: {cmd}"
    assert enc_idx > first_input, f"Encoder -threads must follow -i: {cmd}"
    assert enc_idx + 1 < len(cmd) - 1, f"Encoder -threads must precede output path: {cmd}"
    assert cmd[dec_idx + 1] == expected, f"Expected decoder -threads {expected}: {cmd}"
    assert cmd[enc_idx + 1] == expected, f"Expected encoder -threads {expected}: {cmd}"
    if "-c:a" in cmd:
        audio_codec_idx = cmd.index("-c:a")
        assert enc_idx < audio_codec_idx, f"Unexpected trailing -threads after -c:a: {cmd}"


class _FakeProcess:
    def __init__(
        self,
        *,
        on_start: Any = None,
        on_finish: Any = None,
        delay_sec: float = 0.03,
        stdout: bytes = b"ok",
        stderr: bytes = b"",
        returncode: int = 0,
    ) -> None:
        self._on_start = on_start
        self._on_finish = on_finish
        self._delay_sec = delay_sec
        self._stdout = stdout
        self._stderr = stderr
        self.returncode = returncode
        self.pid = 99999

    async def communicate(self) -> tuple[bytes, bytes]:
        if self._on_start is not None:
            self._on_start()
        try:
            await asyncio.sleep(self._delay_sec)
            return self._stdout, self._stderr
        finally:
            if self._on_finish is not None:
                self._on_finish()

    async def wait(self) -> int:
        return self.returncode

    def kill(self) -> None:
        return None


def test_av_chunk_ffmpeg_cmd_limits_threads_to_2(tmp_path: Path) -> None:
    out_path = tmp_path / "chunk.mp4"

    remote_cmd = local_helper.build_av_chunk_ffmpeg_cmd(_FAKE_CDN_URL, 10.0, out_path)
    _assert_decoder_and_encoder_threads(remote_cmd, "2")
    assert "-protocol_whitelist" in remote_cmd

    local_cmd = local_helper.build_av_chunk_ffmpeg_cmd(
        str(tmp_path / "in.mp4"), 10.0, out_path, is_local=True
    )
    _assert_decoder_and_encoder_threads(local_cmd, "2")
    assert local_cmd[local_cmd.index("-protocol_whitelist") + 1] == "file"

    copy_cmd = local_helper.build_av_chunk_ffmpeg_cmd(
        str(tmp_path / "in.mp4"), 10.0, out_path, is_local=True, stream_copy=True
    )
    assert "-c" in copy_cmd
    assert copy_cmd[copy_cmd.index("-c") + 1] == "copy"
    assert "-threads" not in copy_cmd


def test_tr_chunk_ffmpeg_cmd_limits_threads_to_2(tmp_path: Path) -> None:
    out_path = tmp_path / "chunk.wav"

    remote_cmd = local_helper.build_tr_chunk_ffmpeg_cmd(_FAKE_CDN_URL, 0.0, 6.0, out_path)
    _assert_has_threads_pair(remote_cmd, "2")

    local_cmd = local_helper.build_tr_chunk_ffmpeg_cmd(
        str(tmp_path / "in.mp4"), 0.0, 6.0, out_path, is_local=True
    )
    _assert_has_threads_pair(local_cmd, "2")


def test_rolling_segment_ffmpeg_cmd_limits_threads_to_2(tmp_path: Path) -> None:
    out_path = tmp_path / "seg.mp4"
    cmd = local_helper.build_rolling_segment_ffmpeg_cmd(_FAKE_CDN_URL, 30.0, out_path)
    _assert_decoder_and_encoder_threads(cmd, "2")


@pytest.mark.asyncio
async def test_compress_wav_to_m4a_bytes_limits_threads_to_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured_cmds: list[list[str]] = []

    async def fake_run(
        cmd: list[str],
        out_path: Path,
        *,
        max_bytes: int,
        timeout_sec: float,
        proc_registry: Any = None,
    ) -> bytes:
        captured_cmds.append(cmd)
        return b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00M4A isom"

    monkeypatch.setattr(local_helper, "_run_ffmpeg_to_bytes", fake_run)

    result = await local_helper.compress_wav_to_m4a_bytes(_FAKE_WAV_BYTES, tmp_path)
    assert result is not None
    assert len(captured_cmds) == 1
    _assert_has_threads_pair(captured_cmds[0], "2")


@pytest.mark.asyncio
async def test_ffmpeg_semaphore_caps_concurrency_at_2(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active = 0
    max_active = 0

    def on_start() -> None:
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)

    def on_finish() -> None:
        nonlocal active
        active -= 1

    async def fake_exec(*args: Any, **kwargs: Any) -> _FakeProcess:
        return _FakeProcess(on_start=on_start, on_finish=on_finish, delay_sec=0.04)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    results = await asyncio.gather(
        *(local_helper._run_ffmpeg_to_stdout(["ffmpeg", "-version"], timeout_sec=2.0) for _ in range(5))
    )
    assert len(results) == 5
    assert all(rc == 0 for rc, _ in results)
    assert max_active == 2


@pytest.mark.asyncio
async def test_ffmpeg_semaphore_shared_across_runners(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    active = 0
    max_active = 0

    def on_start() -> None:
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)

    def on_finish() -> None:
        nonlocal active
        active -= 1

    async def fake_exec(*args: Any, **kwargs: Any) -> _FakeProcess:
        return _FakeProcess(on_start=on_start, on_finish=on_finish, delay_sec=0.04)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    out_bytes = tmp_path / "b.mp4"
    out_bytes.write_bytes(b"1234")
    out_file = tmp_path / "f.mp4"
    out_file.write_bytes(b"1234")

    await asyncio.gather(
        local_helper._run_ffmpeg_to_stdout(["ffmpeg"], timeout_sec=2.0),
        local_helper._run_ffmpeg_to_stdout(["ffmpeg"], timeout_sec=2.0),
        local_helper._run_ffmpeg_to_bytes(["ffmpeg"], out_bytes, max_bytes=1024, timeout_sec=2.0),
        local_helper._run_ffmpeg_to_file(["ffmpeg"], out_file, max_bytes=1024, timeout_sec=2.0),
        local_helper._run_ffmpeg_to_stdout(["ffmpeg"], timeout_sec=2.0),
    )
    assert max_active == 2


def test_ffmpeg_semaphore_works_across_fresh_event_loops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_exec(*args: Any, **kwargs: Any) -> _FakeProcess:
        return _FakeProcess(delay_sec=0.01)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    sems: list[asyncio.Semaphore] = []

    async def run_once() -> tuple[int | None, bytes]:
        sems.append(local_helper._get_ffmpeg_semaphore())
        return await local_helper._run_ffmpeg_to_stdout(["ffmpeg"], timeout_sec=2.0)

    rc1, _ = asyncio.run(run_once())
    rc2, _ = asyncio.run(run_once())

    assert rc1 == 0
    assert rc2 == 0
    assert len(sems) == 2
    assert sems[0] is not sems[1]
