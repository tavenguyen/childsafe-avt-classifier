"""Generate 3Blue1Brown-styled concept diagrams for window size (W) and frame sampling (N, N_CLIP)."""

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


def _new_canvas(figsize: tuple[float, float], title: str, subtitle: str) -> tuple[plt.Figure, plt.Axes]:
    fig, ax = plt.subplots(figsize=figsize, dpi=300)
    ax.set_xlim(0.0, 1.0)
    ax.set_ylim(0.0, 1.0)
    ax.axis("off")
    fig.text(0.5, 0.945, title, ha="center", va="top", fontsize=15.5, fontweight="bold", color=PALETTE.text)
    fig.text(0.5, 0.895, subtitle, ha="center", va="top", fontsize=10.8, fontweight="normal", color=PALETTE.blue)
    return fig, ax


def _save_figure(fig: plt.Figure, filename: str) -> Path:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / filename
    fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.22, facecolor=PALETTE.bg)
    plt.close(fig)
    return out_path


def draw_fig1_frame_sampling_fps() -> Path:
    """Illustrate uniform sampling of N=16 frames from 120 raw frames in W=4s (3B1B style)."""
    fig, ax = _new_canvas(
        figsize=(12.4, 6.4),
        title="Lấy mẫu khung hình: từ Video thô ($30$ FPS) sang Đầu vào AI ($N = 16$)",
        subtitle="Cửa sổ $W = 4.0\\text{s}$  |  $120$ khung hình thô  $\\rightarrow$  $N = 16$ khung hình đều nhau  |  $\\mathrm{FPS}_{\\mathrm{eff}} = N / W = 4.0$",
    )

    x_left, x_right = 0.08, 0.92
    y_raw = 0.68
    y_sampled = 0.30

    # Raw stream panel
    ax.add_patch(
        patches.FancyBboxPatch(
            (x_left - 0.02, y_raw - 0.068),
            (x_right - x_left) + 0.04,
            0.136,
            boxstyle="round,pad=0.008,rounding_size=0.012",
            facecolor=PALETTE.panel,
            edgecolor=PALETTE.grid,
            linewidth=1.1,
        )
    )
    ax.text(x_left - 0.02, y_raw + 0.10, "Luồng gốc: $30\\text{ FPS} \\times 4\\text{s} = 120$ khung hình", fontsize=10.2, color=PALETTE.muted)

    n_raw = 120
    n_sampled = 16
    raw_xs = np.linspace(x_left, x_right, n_raw)
    sampled_raw_idx = np.round(np.linspace(0, n_raw - 1, n_sampled)).astype(int)
    sampled_set = set(sampled_raw_idx.tolist())

    for idx, x in enumerate(raw_xs):
        if idx in sampled_set:
            ax.plot([x, x], [y_raw - 0.045, y_raw + 0.045], color=PALETTE.yellow, linewidth=1.9, zorder=4)
        else:
            ax.plot([x, x], [y_raw - 0.032, y_raw + 0.032], color=PALETTE.muted, alpha=0.28, linewidth=0.8, zorder=2)

    # Clean endpoint time ticks
    for sec in range(5):
        tx = x_left + (sec / 4.0) * (x_right - x_left)
        ax.text(tx, y_raw - 0.09, f"${sec}.0\\text{{s}}$", ha="center", va="top", fontsize=9.2, color=PALETTE.muted)

    # Sampled N=16 boxes
    ax.text(
        x_left - 0.02,
        y_sampled + 0.092,
        "Đầu vào Decoder ($N = 16$ khung hình cách đều, chỉ số $0 \\rightarrow 15$)",
        fontsize=10.2,
        color=PALETTE.blue,
        fontweight="bold",
        bbox={"facecolor": PALETTE.bg, "edgecolor": "none", "pad": 2.0},
        zorder=7,
    )

    box_xs = np.linspace(x_left, x_right, n_sampled)
    box_w = 0.036
    box_h = 0.082

    for idx, (rx, bx) in enumerate(zip(raw_xs[sampled_raw_idx], box_xs)):
        arrow = patches.FancyArrowPatch(
            (rx, y_raw - 0.05),
            (bx, y_sampled + box_h / 2 + 0.007),
            arrowstyle="-|>,head_length=4.2,head_width=2.3",
            color=PALETTE.blue,
            alpha=0.55,
            linewidth=1.0,
            zorder=3,
        )
        ax.add_patch(arrow)

        ax.add_patch(
            patches.FancyBboxPatch(
                (bx - box_w / 2, y_sampled - box_h / 2),
                box_w,
                box_h,
                boxstyle="round,pad=0.002,rounding_size=0.007",
                facecolor=PALETTE.panel,
                edgecolor=PALETTE.blue,
                linewidth=1.3,
                zorder=5,
            )
        )
        ax.text(bx, y_sampled, f"${idx}$", ha="center", va="center", fontsize=10.0, fontweight="bold", color=PALETTE.yellow, zorder=6)

    # Delta t bracket between frame 0 and frame 1
    x0, x1 = box_xs[0], box_xs[1]
    yb = y_sampled - 0.072
    ax.plot([x0, x0, x1, x1], [yb + 0.015, yb, yb, yb + 0.015], color=PALETTE.teal, linewidth=1.3)
    ax.text((x0 + x1) / 2, yb - 0.015, "$\\Delta t = W / N = 0.25\\text{s}$", ha="center", va="top", fontsize=9.8, color=PALETTE.teal)

    # Bottom formula callout
    ax.add_patch(
        patches.FancyBboxPatch(
            (0.22, 0.052),
            0.56,
            0.082,
            boxstyle="round,pad=0.006,rounding_size=0.012",
            facecolor=PALETTE.panel,
            edgecolor=PALETTE.teal,
            linewidth=1.2,
        )
    )
    ax.text(
        0.50,
        0.093,
        "Mật độ thời gian hiệu dụng:   $\\mathrm{FPS}_{\\mathrm{eff}} = \\frac{N}{W} = \\frac{16}{4.0\\text{s}} = 4.0\\text{ FPS}$",
        ha="center",
        va="center",
        fontsize=11.0,
        color=PALETTE.teal,
    )

    return _save_figure(fig, "fig1_frame_sampling_fps.png")


def draw_fig2_nclip_divisors() -> Path:
    """Show why N_CLIP must divide N=16 symmetrically rather than dividing W (3B1B style)."""
    fig, ax = _new_canvas(
        figsize=(12.4, 7.2),
        title="Tại sao $N_{\\mathrm{CLIP}}$ phải là ước của $N = 16$ (thay vì ước của $W$)?",
        subtitle="Decoder giải mã đúng $16$ khung hình $[0..15]$ cho VideoMAE — nhánh CLIP/SigLIP tái sử dụng từ chính tập này",
    )

    n_total = 16
    x_left, x_right = 0.27, 0.94
    xs = np.linspace(x_left, x_right, n_total)
    cell_w = 0.032
    cell_h = 0.054

    rows = [
        ("VideoMAE\n($N = 16$ cố định)", list(range(16)), PALETTE.blue, "Toàn bộ $16$ khung hình"),
        ("$N_{\\mathrm{CLIP}} = 1$\n(Ước của $16$)", [8], PALETTE.yellow, "Tâm cửa sổ $[8]$"),
        ("$N_{\\mathrm{CLIP}} = 2$\n(Ước của $16$)", [4, 12], PALETTE.teal, "Đối xứng 2 nửa $[4, 12]$"),
        ("$N_{\\mathrm{CLIP}} = 4$\n(Ước của $16$)", [2, 6, 10, 14], PALETTE.teal, "Phủ đều 4 phần $[2, 6, 10, 14]$"),
        ("$N_{\\mathrm{CLIP}} = 8$\n(Ước của $16$)", [0, 2, 4, 6, 8, 10, 12, 14], PALETTE.teal, "Cách $1$ bỏ $1$ $[0, 2, \\dots, 14]$"),
        ("$N_{\\mathrm{CLIP}} = 3$\n(Không là ước $16$)", [0, 5, 11], PALETTE.red, "Khoảng cách lệch $(5, 6, 5)$ — mất đối xứng"),
    ]
    ys = np.linspace(0.76, 0.14, len(rows))

    for row_idx, (label, active, color, note) in enumerate(rows):
        y = ys[row_idx]
        active_set = set(active)

        if row_idx == len(rows) - 1:
            ax.plot([0.04, 0.96], [y + 0.048, y + 0.048], color=PALETTE.red, linestyle="--", alpha=0.45, linewidth=1.0)

        ax.text(0.05, y, label, ha="left", va="center", fontsize=10.0, fontweight="bold", color=color)

        for i, x in enumerate(xs):
            is_active = i in active_set
            facecolor = color if is_active else PALETTE.panel
            edgecolor = color if is_active else PALETTE.grid
            text_color = PALETTE.bg if is_active else PALETTE.muted
            alpha = 0.95 if is_active else 0.55

            ax.add_patch(
                patches.FancyBboxPatch(
                    (x - cell_w / 2, y - cell_h / 2),
                    cell_w,
                    cell_h,
                    boxstyle="round,pad=0.002,rounding_size=0.006",
                    facecolor=facecolor,
                    edgecolor=edgecolor,
                    alpha=alpha,
                    linewidth=1.2 if is_active else 0.8,
                )
            )
            ax.text(
                x,
                y,
                f"${i}$",
                ha="center",
                va="center",
                fontsize=9.2,
                fontweight="bold" if is_active else "normal",
                color=text_color,
            )

        ax.text(x_left, y - 0.044, note, ha="left", va="top", fontsize=8.8, color=PALETTE.muted if row_idx < 5 else PALETTE.red)

    return _save_figure(fig, "fig2_nclip_divisors.png")


def draw_fig3_youtube_dash_window_extraction() -> Path:
    """Illustrate YouTube DASH/HLS segmented streaming, Look-ahead Buffer, and W extraction (3B1B style)."""
    fig, ax = _new_canvas(
        figsize=(12.6, 7.4),
        title="Cơ chế YouTube Streaming (DASH/HLS) & Cách trích xuất cửa sổ $W$",
        subtitle="Video được chia thành các chunk độc lập ($2\\text{–}5\\text{s}$) kèm I-frame — Extension cắt cửa sổ $W$ từ Look-ahead Buffer",
    )

    t_min, t_max = 0.0, 14.0
    x_left, x_right = 0.08, 0.94

    def t_to_x(t: float) -> float:
        return x_left + (t - t_min) / (t_max - t_min) * (x_right - x_left)

    # Layer 1: DASH/HLS Segments
    y_seg = 0.74
    seg_h = 0.082
    segments = [
        (0.0, 3.0, "Chunk $S_1$\n$(0\\text{–}3\\text{s})$"),
        (3.0, 6.0, "Chunk $S_2$\n$(3\\text{–}6\\text{s})$"),
        (6.0, 9.0, "Chunk $S_3$\n$(6\\text{–}9\\text{s})$"),
        (9.0, 12.0, "Chunk $S_4$\n$(9\\text{–}12\\text{s})$"),
        (12.0, 14.0, "$S_5\\dots$"),
    ]
    ax.text(x_left, y_seg + 0.072, "1. Luồng YouTube DASH/HLS trên mạng (chia đoạn độc lập $2\\text{–}5\\text{s}$)", fontsize=10.3, fontweight="bold", color=PALETTE.text)

    for idx, (t0, t1, label) in enumerate(segments):
        x0, x1 = t_to_x(t0), t_to_x(t1)
        ax.add_patch(
            patches.FancyBboxPatch(
                (x0 + 0.002, y_seg - seg_h / 2),
                (x1 - x0) - 0.004,
                seg_h,
                boxstyle="round,pad=0.002,rounding_size=0.009",
                facecolor=PALETTE.panel,
                edgecolor=PALETTE.blue if idx < 3 else PALETTE.grid,
                linewidth=1.3 if idx < 3 else 0.9,
            )
        )
        ax.text((x0 + x1) / 2, y_seg, label, ha="center", va="center", fontsize=9.2, color=PALETTE.text if idx < 3 else PALETTE.muted)
        ax.plot([x0 + 0.003, x0 + 0.003], [y_seg - seg_h / 2, y_seg + seg_h / 2], color=PALETTE.yellow, linewidth=2.4)
        if idx < 4:
            ax.text(x0 + 0.004, y_seg - seg_h / 2 - 0.012, "I-frame", ha="left", va="top", fontsize=7.8, color=PALETTE.yellow)

    # Layer 2: Browser Look-ahead Buffer & Playhead
    y_buf = 0.52
    buf_h = 0.072
    t_play = 2.0
    t_buf_end = 9.0
    x_play = t_to_x(t_play)
    x_buf_end = t_to_x(t_buf_end)

    ax.text(x_left, y_buf + 0.062, "2. Trình duyệt & Extension Look-ahead Buffer (tải trước con trỏ phát)", fontsize=10.3, fontweight="bold", color=PALETTE.text)
    ax.plot([x_left, x_right], [y_buf, y_buf], color=PALETTE.grid, linewidth=3.5, solid_capstyle="round")
    ax.add_patch(
        patches.FancyBboxPatch(
            (x_play, y_buf - buf_h / 2),
            x_buf_end - x_play,
            buf_h,
            boxstyle="round,pad=0.002,rounding_size=0.008",
            facecolor="#0B222B",
            edgecolor=PALETTE.blue,
            linewidth=1.3,
        )
    )
    ax.text((x_play + x_buf_end) / 2, y_buf, "Buffer đã tải sẵn ($t = 2\\text{s} \\rightarrow 9\\text{s}$) — đủ dữ liệu giải mã", ha="center", va="center", fontsize=9.2, color=PALETTE.blue)

    ax.plot([x_play, x_play], [y_buf - 0.045, y_seg + 0.045], color=PALETTE.orange, linewidth=1.8, linestyle="--")
    ax.scatter([x_play], [y_buf], color=PALETTE.orange, s=65, zorder=7)
    ax.text(x_play - 0.012, y_buf - 0.048, "Playhead ($t = 2.0\\text{s}$)", ha="right", va="top", fontsize=8.8, fontweight="bold", color=PALETTE.orange)

    # Layer 3: Extracted Sliding Window W = 4s
    y_win = 0.30
    win_h = 0.070
    t_w0, t_w1 = 3.0, 7.0
    x_w0, x_w1 = t_to_x(t_w0), t_to_x(t_w1)

    ax.text(x_left, y_win + 0.065, "3. Trích xuất cửa sổ trượt $W$ gửi Backend API (ví dụ $W = 4.0\\text{s}$)", fontsize=10.3, fontweight="bold", color=PALETTE.teal)

    # ConnectionPatch-like dashed projection lines from Look-ahead Buffer to Window W
    ax.plot([x_w0, x_w0], [y_buf - buf_h / 2, y_win + win_h / 2], color=PALETTE.teal, linestyle="--", linewidth=1.1, alpha=0.75)
    ax.plot([x_w1, x_w1], [y_buf - buf_h / 2, y_win + win_h / 2], color=PALETTE.teal, linestyle="--", linewidth=1.1, alpha=0.75)

    ax.add_patch(
        patches.FancyBboxPatch(
            (x_w0, y_win - win_h / 2),
            x_w1 - x_w0,
            win_h,
            boxstyle="round,pad=0.002,rounding_size=0.009",
            facecolor="#0B241E",
            edgecolor=PALETTE.teal,
            linewidth=1.5,
        )
    )
    ax.text(
        (x_w0 + x_w1) / 2,
        y_win,
        "Cửa sổ $W = 4.0\\text{s}$  $[3\\text{s} \\rightarrow 7\\text{s}]$",
        ha="center",
        va="center",
        fontsize=10.2,
        fontweight="bold",
        color=PALETTE.teal,
    )
    ax.text(
        (x_w0 + x_w1) / 2,
        y_win - win_h / 2 - 0.015,
        "Chứa I-frame đầu $S_2$  |  Rút $16$ frames + Audio $\\rightarrow$ Suy luận xong trước khi Playhead tới $3\\text{s}$",
        ha="center",
        va="top",
        fontsize=8.6,
        color=PALETTE.text,
    )

    # Bottom constraint callout cards (3B1B dark-red callout style)
    card_y = 0.04
    card_h = 0.14
    ax.add_patch(
        patches.FancyBboxPatch(
            (x_left, card_y),
            0.40,
            card_h,
            boxstyle="round,pad=0.006,rounding_size=0.012",
            facecolor="#2B1111",
            edgecolor=PALETTE.red,
            linewidth=1.2,
        )
    )
    ax.text(x_left + 0.015, card_y + card_h - 0.024, "Chặn dưới: Nếu $W < 2\\text{s}$ (quá ngắn)", fontsize=9.8, fontweight="bold", color=PALETTE.red, va="top")
    ax.text(
        x_left + 0.015,
        card_y + card_h - 0.060,
        "• Thiếu I-frame độc lập trong chu kỳ DASH chunk\n• Tăng vọt số request API & cắt cụt hành động ($1.5\\text{–}2\\text{s}$)",
        fontsize=8.6,
        color=PALETTE.text,
        va="top",
        linespacing=1.45,
    )

    ax.add_patch(
        patches.FancyBboxPatch(
            (0.52, card_y),
            0.42,
            card_h,
            boxstyle="round,pad=0.006,rounding_size=0.012",
            facecolor="#2B1111",
            edgecolor=PALETTE.red,
            linewidth=1.2,
        )
    )
    ax.text(0.535, card_y + card_h - 0.024, "Chặn trên: Nếu $W > 6\\text{s}$ (quá dài)", fontsize=9.8, fontweight="bold", color=PALETTE.red, va="top")
    ax.text(
        0.535,
        card_y + card_h - 0.060,
        "• Phải đợi tải buffer lâu $\\rightarrow$ phá vỡ Safe Start UX ($1\\text{–}2\\text{s}$ đầu)\n• Loãng tín hiệu (Signal Dilution) với cảnh độc hại $2\\text{–}4\\text{s}$",
        fontsize=8.6,
        color=PALETTE.text,
        va="top",
        linespacing=1.45,
    )

    return _save_figure(fig, "fig3_youtube_dash_window_extraction.png")


def main() -> None:
    """Generate all concept diagrams."""
    configure_matplotlib()
    paths = [
        draw_fig1_frame_sampling_fps(),
        draw_fig2_nclip_divisors(),
        draw_fig3_youtube_dash_window_extraction(),
    ]
    for path in paths:
        print(f"Generated: {path}")


if __name__ == "__main__":
    main()
