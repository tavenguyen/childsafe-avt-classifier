"""Render a 3Blue1Brown-styled diagram explaining Cross-Modal Attention motivation and A/V misalignment."""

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


def draw_fig10_audio_visual_misalignment() -> Path:
    """Draw 2-panel diagram: (Top) A/V sampling & shift misalignment; (Bottom) 3 cross-check scenarios."""
    fig, ax = plt.subplots(figsize=(13.6, 7.6), dpi=300)
    ax.set_xlim(0.0, 1.0)
    ax.set_ylim(0.0, 1.0)
    ax.axis("off")

    fig.text(
        0.5,
        0.955,
        "Vì sao cần Cross-Modal Attention: Lệch pha thời gian & Kiểm chứng chéo",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.905,
        "Hai luồng đo trên thang thời gian khác nhau và có thể bị cố tình dịch nhịp — không thể đối chiếu cứng từng giây",
        ha="center",
        va="top",
        fontsize=10.5,
        fontweight="normal",
        color=PALETTE.blue,
    )

    # --- PANEL TOP: Sampling rate mismatch & intentional phase shift ---
    x_l, x_r = 0.22, 0.93
    ax.text(0.05, 0.83, "A. Hai nguyên nhân gây lệch pha Audio–Visual", ha="left", va="bottom", fontsize=11.0, fontweight="bold", color=PALETTE.yellow)

    # Row 1: Visual stream (4 FPS sparse)
    y_vis = 0.74
    ax.text(0.05, y_vis, "Visual ($4\\text{ FPS}$)\nLấy mẫu thưa", ha="left", va="center", fontsize=9.5, fontweight="bold", color=PALETTE.blue)
    ax.plot([x_l, x_r], [y_vis, y_vis], color=PALETTE.grid, linewidth=1.5, zorder=1)
    vis_xs = np.linspace(x_l + 0.02, x_r - 0.02, 16)
    for idx, vx in enumerate(vis_xs):
        is_event = idx in (6, 7)
        col = PALETTE.yellow if is_event else PALETTE.blue
        ax.add_patch(
            patches.FancyBboxPatch(
                (vx - 0.009, y_vis - 0.026),
                0.018,
                0.052,
                boxstyle="round,pad=0.001,rounding_size=0.004",
                facecolor=PALETTE.panel,
                edgecolor=col,
                linewidth=1.3 if is_event else 1.0,
                zorder=4,
            )
        )
    ax.text(vis_xs[6] + 0.015, y_vis + 0.042, "Khung hình hành động ($t \\approx 1.6\\text{s}$)", ha="center", va="bottom", fontsize=8.4, color=PALETTE.yellow)

    # Row 2: Audio stream (16,000 Hz dense Log-Mel + intentional shift)
    y_aud = 0.59
    ax.text(0.05, y_aud, "Audio ($16.000\\text{ Hz}$)\nPhổ Log-Mel dày", ha="left", va="center", fontsize=9.5, fontweight="bold", color=PALETTE.teal)
    ax.plot([x_l, x_r], [y_aud, y_aud], color=PALETTE.grid, linewidth=1.5, zorder=1)
    aud_xs = np.linspace(x_l + 0.01, x_r - 0.01, 64)
    for idx, ax_pos in enumerate(aud_xs):
        is_shifted_event = 38 <= idx <= 47
        col = PALETTE.red if is_shifted_event else PALETTE.teal
        h = 0.038 if is_shifted_event else 0.018
        ax.plot([ax_pos, ax_pos], [y_aud - h, y_aud + h], color=col, linewidth=1.4 if is_shifted_event else 0.9, alpha=0.9 if is_shifted_event else 0.55, zorder=3)

    ax.text(aud_xs[42], y_aud - 0.048, "Âm thanh bị dịch pha ($t \\approx 2.6\\text{s}$) hoặc lệch ranh giới chunk", ha="center", va="top", fontsize=8.4, color=PALETTE.red)

    # Cross-alignment dashed arrows (Visual event <-> Shifted Audio event)
    ax.add_patch(
        patches.FancyArrowPatch(
            (vis_xs[6], y_vis - 0.032),
            (aud_xs[42], y_aud + 0.042),
            arrowstyle="<->,head_length=5,head_width=3",
            linestyle="--",
            color=PALETTE.yellow,
            linewidth=1.3,
            alpha=0.85,
            zorder=5,
        )
    )
    ax.text(0.57, 0.672, "Đối chiếu chéo không cần trùng khớp từng mili-giây", ha="center", va="center", fontsize=8.6, color=PALETTE.yellow, bbox={"facecolor": PALETTE.bg, "edgecolor": "none", "pad": 2.5}, zorder=10)

    # Separator line
    ax.plot([0.05, 0.95], [0.475, 0.475], color=PALETTE.grid, linewidth=1.0, linestyle="-")

    # --- PANEL BOTTOM: 3 Scenarios where independent branches fail ---
    ax.text(0.05, 0.425, "B. Ba tình huống thất bại nếu hai nhánh hoạt động độc lập", ha="left", va="bottom", fontsize=11.0, fontweight="bold", color=PALETTE.teal)

    cards = [
        (
            0.05,
            "1. Mù thị giác, thính giác rõ",
            PALETTE.red,
            "Visual: Tối om / rung nhòe\n(Đoán: An toàn)",
            "Audio: Tiếng nổ + la hét\n(Bắt được tín hiệu rủi ro)",
            "Hình mượn cảnh báo từ Tiếng\n$\\rightarrow$ Tránh bỏ sót (FN)",
        ),
        (
            0.365,
            "2. Giả mạo thị giác (Elsagate)",
            PALETTE.red,
            "Visual: Hoạt hình quen thuộc\n(Đoán: Lành mạnh)",
            "Audio: Nhạc rùng rợn, khóc ré\n(Tố cáo bối cảnh hù dọa)",
            "Ghép chéo lộ bản chất độc hại\n$\\rightarrow$ Chặn nội dung trá hình",
        ),
        (
            0.68,
            "3. Giải oan cảnh giả bạo lực",
            PALETTE.teal,
            "Visual: Vật lộn / va chạm\n(Dễ đoán nhầm: Đánh nhau)",
            "Audio: Tiếng cười đùa, cổ vũ\n(Xác nhận bối cảnh vui vẻ)",
            "Hình đối chiếu sang Tiếng\n$\\rightarrow$ Giảm báo động giả (FP)",
        ),
    ]

    card_w = 0.275
    card_h = 0.305
    card_y = 0.085
    for cx, title, border_col, vis_txt, aud_txt, res_txt in cards:
        ax.add_patch(
            patches.FancyBboxPatch(
                (cx, card_y),
                card_w,
                card_h,
                boxstyle="round,pad=0.008,rounding_size=0.012",
                facecolor=PALETTE.panel,
                edgecolor=border_col,
                linewidth=1.2,
            )
        )
        ax.text(cx + card_w / 2, card_y + card_h - 0.025, title, ha="center", va="top", fontsize=9.8, fontweight="bold", color=border_col)
        ax.text(cx + 0.015, card_y + card_h - 0.072, vis_txt, ha="left", va="top", fontsize=8.4, color=PALETTE.blue, linespacing=1.35)
        ax.text(cx + 0.015, card_y + card_h - 0.155, aud_txt, ha="left", va="top", fontsize=8.4, color=PALETTE.teal, linespacing=1.35)
        ax.plot([cx + 0.015, cx + card_w - 0.015], [card_y + 0.078, card_y + 0.078], color=PALETTE.grid, linewidth=0.9)
        ax.text(cx + card_w / 2, card_y + 0.040, res_txt, ha="center", va="center", fontsize=8.4, fontweight="bold", color=PALETTE.text, linespacing=1.35)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / "fig10_audio_visual_misalignment.png"
    fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.22, facecolor=PALETTE.bg)
    plt.close(fig)
    return out_path


def main() -> None:
    """Generate Cross-Modal Attention motivation diagram."""
    configure_matplotlib()
    out_path = draw_fig10_audio_visual_misalignment()
    print(f"Generated: {out_path}")


if __name__ == "__main__":
    main()
