"""Render 3Blue1Brown-styled diagrams for the Audio branch and Log-Mel Spectrogram."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import matplotlib.patches as patches
import matplotlib.pyplot as plt
import numpy as np


@dataclass(frozen=True)
class Palette:
    """3Blue1Brown (Manim) high-contrast black-background palette."""

    bg: str = "#000000"
    panel: str = "#0E1117"
    grid: str = "#272D42"
    text: str = "#EAECEF"
    muted: str = "#888888"
    blue: str = "#58C4DD"
    yellow: str = "#F4D03F"
    teal: str = "#5CD0B3"
    red: str = "#FC6255"
    orange: str = "#FF862F"


PALETTE = Palette()
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "concepts" / "architecture" / "assets"


def configure_matplotlib() -> None:
    """Apply consistent typography, Computer Modern mathfont, and black-theme defaults."""
    plt.rcParams.update(
        {
            "font.sans-serif": ["Segoe UI", "DejaVu Sans", "Arial"],
            "mathtext.fontset": "cm",
            "axes.unicode_minus": False,
            "figure.facecolor": PALETTE.bg,
            "axes.facecolor": PALETTE.bg,
            "savefig.facecolor": PALETTE.bg,
            "text.color": PALETTE.text,
        }
    )


def synthesize_audio_window(sr: int = 16_000, duration: float = 4.0) -> tuple[np.ndarray, np.ndarray]:
    """Generate a 4s (64,000 samples) synthetic audio clip with bass impact, high scream, and silence."""
    rng = np.random.default_rng(42)
    n_samples = int(sr * duration)
    t = np.linspace(0.0, duration, n_samples, endpoint=False)
    wave = np.zeros_like(t, dtype=np.float32)

    # 0.2s - 1.3s: Low-frequency impact / rumble + mid harmonics
    m1 = (t >= 0.2) & (t < 1.3)
    env1 = np.exp(-2.8 * (t[m1] - 0.2))
    wave[m1] = env1 * (
        0.65 * np.sin(2 * np.pi * 140 * t[m1])
        + 0.45 * np.sin(2 * np.pi * 320 * t[m1])
        + 0.25 * rng.normal(0.0, 0.5, m1.sum())
    )

    # 1.5s - 2.9s: High-pitched scream / siren-like sweep (1200 Hz -> 3400 Hz)
    m2 = (t >= 1.5) & (t < 2.9)
    local_t = t[m2] - 1.5
    freq_sweep = 1100.0 + 1700.0 * (0.5 + 0.5 * np.sin(2 * np.pi * 2.2 * local_t))
    phase = 2 * np.pi * np.cumsum(freq_sweep) / sr
    env2 = np.sin(np.pi * local_t / 1.4) ** 0.5
    wave[m2] += env2 * (
        0.55 * np.sin(phase)
        + 0.35 * np.sin(2.0 * phase)
        + 0.15 * np.sin(0.5 * phase)
    )

    # 3.0s - 4.0s: Near-silence background floor (very low so Log-Mel looks truly dark)
    wave += rng.normal(0.0, 0.0005, n_samples).astype(np.float32)
    wave = np.clip(wave, -1.0, 1.0)
    return t, wave


def compute_log_mel_spectrogram(
    wave: np.ndarray,
    sr: int = 16_000,
    n_fft: int = 512,
    hop_length: int = 160,
    n_mels: int = 80,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute 2D Log-Mel Spectrogram (n_mels, n_frames) in dB using pure NumPy."""
    window = np.hanning(n_fft).astype(np.float32)
    n_frames = 1 + (len(wave) - n_fft) // hop_length
    frames = np.lib.stride_tricks.sliding_window_view(wave, n_fft)[::hop_length][:n_frames]
    spectrum = np.fft.rfft(frames * window, axis=1)
    power = (np.abs(spectrum) ** 2) / n_fft  # (n_frames, n_fft//2 + 1)

    # Mel filterbank
    def hz_to_mel(hz: np.ndarray | float) -> np.ndarray | float:
        return 2595.0 * np.log10(1.0 + np.asarray(hz) / 700.0)

    def mel_to_hz(mel: np.ndarray | float) -> np.ndarray | float:
        return 700.0 * (10.0 ** (np.asarray(mel) / 2595.0) - 1.0)

    mel_points = np.linspace(hz_to_mel(0.0), hz_to_mel(sr / 2.0), n_mels + 2)
    hz_points = mel_to_hz(mel_points)
    bins = np.floor((n_fft + 1) * hz_points / sr).astype(int)

    fbank = np.zeros((n_mels, n_fft // 2 + 1), dtype=np.float32)
    for m in range(1, n_mels + 1):
        f_left, f_center, f_right = bins[m - 1], bins[m], bins[m + 1]
        if f_center > f_left:
            fbank[m - 1, f_left:f_center] = (np.arange(f_left, f_center) - f_left) / (f_center - f_left)
        if f_right > f_center:
            fbank[m - 1, f_center:f_right] = (f_right - np.arange(f_center, f_right)) / (f_right - f_center)

    mel_spec = power @ fbank.T  # (n_frames, n_mels)
    log_mel = 10.0 * np.log10(np.maximum(mel_spec, 1e-8))
    log_mel -= log_mel.max()
    log_mel = np.clip(log_mel, -80.0, 0.0)
    return log_mel.T, hz_points[1:-1]


def _save_figure(fig: plt.Figure, filename: str) -> Path:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / filename
    fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.22, facecolor=PALETTE.bg)
    plt.close(fig)
    return out_path


def draw_fig8_log_mel_explained() -> Path:
    """Visualize 1D 16kHz waveform transforming into a 2D Log-Mel Spectrogram with clear annotations."""
    sr = 16_000
    duration = 4.0
    t, wave = synthesize_audio_window(sr=sr, duration=duration)
    log_mel, mel_hz = compute_log_mel_spectrogram(wave, sr=sr)

    fig = plt.figure(figsize=(13.4, 7.6), dpi=300)
    fig.text(
        0.5,
        0.96,
        "Biến đổi sóng âm 1D ($16\\text{ kHz}$) thành ma trận 2D Log-Mel Spectrogram",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.91,
        "Cửa sổ $W = 4.0\\text{s} \\rightarrow 64.000$ điểm dao động  $\\rightarrow$  Ma trận ảnh phổ ($80$ dải Mel $\\times$ thời gian)",
        ha="center",
        va="top",
        fontsize=10.6,
        fontweight="normal",
        color=PALETTE.blue,
    )

    # Top panel: 1D Waveform
    ax_wav = fig.add_axes([0.10, 0.65, 0.72, 0.18])
    ax_wav.set_facecolor(PALETTE.panel)
    # Subsample for crisp plotting
    step = 8
    ax_wav.plot(t[::step], wave[::step], color=PALETTE.blue, linewidth=0.7, alpha=0.92)
    ax_wav.set_xlim(0.0, duration)
    ax_wav.set_ylim(-1.1, 1.38)
    ax_wav.set_xticks([])
    ax_wav.set_yticks([-1.0, 0.0, 1.0])
    ax_wav.tick_params(axis="y", colors=PALETTE.muted, labelsize=8.5, length=0)
    ax_wav.set_ylabel("Biên độ", fontsize=9.5, color=PALETTE.muted)
    for spine in ax_wav.spines.values():
        spine.set_edgecolor(PALETTE.grid)
        spine.set_linewidth(1.1)
    ax_wav.set_title("Bước 1: Sóng âm thô $16\\text{ kHz}$ ($64.000$ mẫu liên tiếp)", loc="left", fontsize=10.5, fontweight="bold", color=PALETTE.yellow, pad=8)

    # Highlight 3 time regions cleanly above waveform peak
    ax_wav.text(0.75, 1.28, "Tiếng trầm / va đập", ha="center", va="top", fontsize=8.6, color=PALETTE.orange)
    ax_wav.text(2.20, 1.28, "Âm bổng / tiếng hét", ha="center", va="top", fontsize=8.6, color=PALETTE.yellow)
    ax_wav.text(3.50, 1.28, "Khoảng lặng", ha="center", va="top", fontsize=8.6, color=PALETTE.muted)

    # Bottom panel: 2D Log-Mel Spectrogram
    ax_spec = fig.add_axes([0.10, 0.16, 0.72, 0.40])
    im = ax_spec.imshow(
        log_mel,
        origin="lower",
        aspect="auto",
        extent=[0.0, duration, 0, log_mel.shape[0]],
        cmap="inferno",
        vmin=-80.0,
        vmax=0.0,
    )
    ax_spec.set_title("Bước 2: Biểu đồ Log-Mel Spectrogram (Đầu vào của AST / VGGish)", loc="left", fontsize=10.5, fontweight="bold", color=PALETTE.teal, pad=8)
    ax_spec.set_xlabel("Trục $X$: Thời gian trôi qua (giây)", fontsize=10.0, color=PALETTE.text, labelpad=8)
    ax_spec.set_ylabel("Trục $Y$: Cao độ tần số (Mel / Hz)", fontsize=10.0, color=PALETTE.text, labelpad=8)

    # Clean frequency ticks mapped to Mel indices
    tick_indices = [0, 20, 40, 60, 79]
    tick_labels = ["$0$", "$512$", "$1024$", "$2048$", "$4096+$"]
    ax_spec.set_yticks(tick_indices)
    ax_spec.set_yticklabels(tick_labels, fontsize=8.8, color=PALETTE.muted)
    ax_spec.set_xticks([0.0, 1.0, 2.0, 3.0, 4.0])
    ax_spec.set_xticklabels(["$0.0\\text{s}$", "$1.0\\text{s}$", "$2.0\\text{s}$", "$3.0\\text{s}$", "$4.0\\text{s}$"], fontsize=9.0, color=PALETTE.muted)
    ax_spec.tick_params(length=0)
    for spine in ax_spec.spines.values():
        spine.set_edgecolor(PALETTE.teal)
        spine.set_linewidth(1.2)

    # Projection lines from Waveform -> Spectrogram
    for tx in [0.0, 4.0]:
        fig.add_artist(
            patches.ConnectionPatch(
                xyA=(tx, -1.05),
                coordsA=ax_wav.transData,
                xyB=(tx, log_mel.shape[0]),
                coordsB=ax_spec.transData,
                linestyle="--",
                color=PALETTE.blue,
                linewidth=1.0,
                alpha=0.55,
            )
        )

    # Annotations inside Spectrogram explaining Y-axis zones & silence
    ax_spec.text(0.75, 10, "Đáy: Âm trầm ù ù", ha="center", va="bottom", fontsize=8.5, fontweight="bold", color=PALETTE.text, bbox={"facecolor": "#000000", "alpha": 0.6, "edgecolor": "none", "pad": 2})
    ax_spec.text(2.20, 64, "Đỉnh: Âm bổng chói tai", ha="center", va="top", fontsize=8.5, fontweight="bold", color=PALETTE.yellow, bbox={"facecolor": "#000000", "alpha": 0.6, "edgecolor": "none", "pad": 2})
    ax_spec.text(3.50, 38, "Nền tối =\nIm lặng", ha="center", va="center", fontsize=8.8, color=PALETTE.muted)

    # Colorbar explaining energy (dB)
    cax = fig.add_axes([0.84, 0.16, 0.02, 0.36])
    cbar = fig.colorbar(im, cax=cax)
    cbar.set_ticks([-80, -40, 0])
    cbar.set_ticklabels(["$-80\\text{ dB}$\n(Im lặng)", "$-40\\text{ dB}$", "$0\\text{ dB}$\n(Rất lớn)"], fontsize=8.5, color=PALETTE.text)
    cbar.outline.set_edgecolor(PALETTE.grid)
    cbar.outline.set_linewidth(1.0)
    cax.tick_params(length=0)
    cax.set_title("Độ sáng\n(Năng lượng)", fontsize=8.8, color=PALETTE.yellow, pad=14)

    # Bottom Callout
    ax_call = fig.add_axes([0.10, 0.02, 0.76, 0.062])
    ax_call.set_xlim(0, 10)
    ax_call.set_ylim(0, 1)
    ax_call.axis("off")
    ax_call.add_patch(
        patches.FancyBboxPatch((0.02, 0.06), 9.96, 0.88, boxstyle="round,pad=0.02,rounding_size=0.14", facecolor=PALETTE.panel, edgecolor=PALETTE.blue, linewidth=1.1)
    )
    ax_call.text(
        5.0,
        0.5,
        "Mẹo đọc nhanh:   Trục ngang $=$ Thời gian   |   Trục dọc $=$ Trầm $\\rightarrow$ Bổng   |   Vệt sáng vàng/trắng $=$ Âm thanh năng lượng lớn",
        ha="center",
        va="center",
        fontsize=9.2,
        color=PALETTE.text,
    )

    return _save_figure(fig, "fig8_audio_log_mel_explained.png")


def draw_fig9_audio_branch_pipeline() -> Path:
    """Draw 3B1B architecture flow of Audio branch: 16kHz Waveform -> Log-Mel -> AST -> 1x768."""
    _, wave = synthesize_audio_window(sr=16_000, duration=4.0)
    log_mel, _ = compute_log_mel_spectrogram(wave, sr=16_000)

    fig, ax = plt.subplots(figsize=(13.6, 5.8), dpi=300)
    ax.set_xlim(0.0, 1.0)
    ax.set_ylim(0.0, 1.0)
    ax.axis("off")

    fig.text(
        0.5,
        0.95,
        "Quy trình xử lý nhánh Audio: từ Sóng âm $16\\text{ kHz}$ đến Vector đặc trưng $1 \\times 768$",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.895,
        "Âm thanh $W = 4.0\\text{s}$ ($64.000$ mẫu)  $\\rightarrow$  Ma trận 2D Log-Mel  $\\rightarrow$  Audio Encoder (AST / VGGish)  $\\rightarrow$  Vector $1 \\times 768$",
        ha="center",
        va="top",
        fontsize=10.5,
        fontweight="normal",
        color=PALETTE.blue,
    )

    # Step 1: Waveform inset
    ax_w = fig.add_axes([0.05, 0.37, 0.19, 0.25])
    ax_w.set_facecolor(PALETTE.panel)
    ax_w.plot(wave[::32], color=PALETTE.blue, linewidth=0.8)
    ax_w.set_xticks([])
    ax_w.set_yticks([])
    for sp in ax_w.spines.values():
        sp.set_edgecolor(PALETTE.blue)
        sp.set_linewidth(1.2)
    ax_w.set_title("1. Lấy mẫu $16\\text{ kHz}$", fontsize=10.2, fontweight="bold", color=PALETTE.yellow, pad=10)
    ax.text(0.145, 0.30, "$1 \\times 64.000$ mẫu ($W = 4\\text{s}$)", ha="center", va="top", fontsize=9.2, color=PALETTE.text)

    # Arrow 1 -> 2
    ax.add_patch(patches.FancyArrowPatch((0.25, 0.50), (0.295, 0.50), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.blue, linewidth=1.5))

    # Step 2: Log-Mel Spectrogram inset
    ax_s = fig.add_axes([0.30, 0.37, 0.21, 0.25])
    ax_s.imshow(log_mel, origin="lower", aspect="auto", cmap="inferno", vmin=-80.0, vmax=0.0)
    ax_s.set_xticks([])
    ax_s.set_yticks([])
    for sp in ax_s.spines.values():
        sp.set_edgecolor(PALETTE.teal)
        sp.set_linewidth(1.2)
    ax_s.set_title("2. Log-Mel Spectrogram", fontsize=10.2, fontweight="bold", color=PALETTE.teal, pad=10)
    ax.text(0.405, 0.30, "Ma trận 2D ($F_{\\mathrm{mel}} \\times T'$)", ha="center", va="top", fontsize=9.2, color=PALETTE.text)

    # Arrow 2 -> 3
    ax.add_patch(patches.FancyArrowPatch((0.52, 0.50), (0.565, 0.50), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.teal, linewidth=1.5))

    # Step 3: Audio Encoder Box
    ax.add_patch(
        patches.FancyBboxPatch(
            (0.57, 0.38),
            0.18,
            0.24,
            boxstyle="round,pad=0.008,rounding_size=0.015",
            facecolor="#0B222B",
            edgecolor=PALETTE.blue,
            linewidth=1.3,
        )
    )
    ax.text(0.66, 0.53, "Audio Encoder", ha="center", va="center", fontsize=11.0, fontweight="bold", color=PALETTE.blue)
    ax.text(0.66, 0.46, "AST / VGGish / CLAP\n(Ưu tiên phi ngôn ngữ)", ha="center", va="center", fontsize=8.6, color=PALETTE.text, linespacing=1.4)
    ax.text(0.66, 0.68, "3. Trích xuất đặc trưng", ha="center", va="bottom", fontsize=10.2, fontweight="bold", color=PALETTE.blue)

    # Arrow 3 -> 4
    ax.add_patch(patches.FancyArrowPatch((0.76, 0.50), (0.81, 0.50), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.teal, linewidth=1.5))

    # Step 4: Output Vector 1 x 768 (column cells)
    vec_x, vec_y = 0.835, 0.50
    vec_h, vec_w = 0.24, 0.024
    cell_cols = [PALETTE.teal, "#3DA38A", PALETTE.yellow, PALETTE.blue, PALETTE.teal, "#4BB89E", PALETTE.yellow, PALETTE.teal]
    n_cells = len(cell_cols)
    gap = 0.004
    ch = (vec_h - gap * (n_cells - 1)) / n_cells
    ax.add_patch(
        patches.FancyBboxPatch(
            (vec_x - vec_w / 2 - 0.004, vec_y - vec_h / 2 - 0.004),
            vec_w + 0.008,
            vec_h + 0.008,
            boxstyle="round,pad=0.001,rounding_size=0.006",
            facecolor=PALETTE.panel,
            edgecolor=PALETTE.teal,
            linewidth=1.1,
        )
    )
    for idx, col in enumerate(cell_cols):
        cy = vec_y + vec_h / 2 - (idx + 1) * ch - idx * gap
        ax.add_patch(patches.Rectangle((vec_x - vec_w / 2, cy), vec_w, ch, facecolor=col, edgecolor=PALETTE.bg, linewidth=0.4))

    ax.text(0.87, 0.535, "$1 \\times 768$", ha="left", va="center", fontsize=12.0, fontweight="bold", color=PALETTE.teal)
    ax.text(0.87, 0.465, "Vector âm thanh\n(ví dụ AST)", ha="left", va="center", fontsize=8.8, color=PALETTE.text, linespacing=1.35)

    # Bottom Callout
    ax.add_patch(
        patches.FancyBboxPatch(
            (0.05, 0.05),
            0.90,
            0.11,
            boxstyle="round,pad=0.006,rounding_size=0.012",
            facecolor=PALETTE.panel,
            edgecolor=PALETTE.blue,
            linewidth=1.2,
        )
    )
    ax.text(
        0.50,
        0.105,
        "Đồng bộ kiến trúc:   Nhánh Transcript (Faster-Whisper) đã lo lời nói  $\\rightarrow$  Nhánh Audio tập trung tiếng súng, la hét, nhạc kinh dị rồi hợp nhất với VideoMAE & CLIP",
        ha="center",
        va="center",
        fontsize=9.1,
        color=PALETTE.text,
    )

    return _save_figure(fig, "fig9_audio_branch_pipeline.png")


def main() -> None:
    """Generate Audio Log-Mel and pipeline diagrams."""
    configure_matplotlib()
    p8 = draw_fig8_log_mel_explained()
    p9 = draw_fig9_audio_branch_pipeline()
    print(f"Generated: {p8}")
    print(f"Generated: {p9}")


if __name__ == "__main__":
    main()
