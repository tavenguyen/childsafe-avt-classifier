"""Example 1: 2D Linear Transformation y = Wx in 3Blue1Brown style."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import FancyBboxPatch

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from drawing_utils import (  # noqa: E402
    check_text_overlaps,
    configure_minimal_axes,
    draw_grid_lines,
    draw_vector,
    export_figure,
)
from style import (  # noqa: E402
    ALPHA,
    BG_BLACK,
    BLUE_C,
    FONT_SIZES,
    GOLD,
    MUTED,
    RED_C,
    SURFACE,
    TEAL_C,
    TEXT,
    style_context,
)


def build_figure() -> plt.Figure:
    """Create the 16x9 2D linear transformation diagram."""
    w_mat = np.array([[1.5, 0.8], [0.2, 1.1]], dtype=float)
    e1 = np.array([1.0, 0.0], dtype=float)
    e2 = np.array([0.0, 1.0], dtype=float)
    c1, c2 = 2.0, 1.5
    x_vec = c1 * e1 + c2 * e2
    we1 = w_mat @ e1
    we2 = w_mat @ e2
    y_vec = w_mat @ x_vec

    fig = plt.figure(figsize=(16, 9), facecolor=BG_BLACK)

    # Title and concise subtitle
    fig.text(
        0.5,
        0.935,
        r"Biến đổi tuyến tính 2D: $y = Wx$",
        color=TEXT,
        fontsize=FONT_SIZES["title"],
        fontweight="bold",
        ha="center",
        va="center",
    )
    fig.text(
        0.5,
        0.875,
        r"Vector đầu ra giữ nguyên hệ số tổ hợp tuyến tính trên cơ sở mới",
        color=MUTED,
        fontsize=FONT_SIZES["label"],
        ha="center",
        va="center",
    )

    # Two equal-aspect coordinate panels
    ax_in = fig.add_axes([0.05, 0.21, 0.41, 0.59])
    ax_out = fig.add_axes([0.54, 0.21, 0.41, 0.59])

    for ax in (ax_in, ax_out):
        ax.set_facecolor(BG_BLACK)
        configure_minimal_axes(
            ax,
            mode="geometry",
            xlim=(-1.4, 5.2),
            ylim=(-1.1, 3.6),
        )

    # Left panel: Input space
    draw_grid_lines(
        ax_in,
        xlim=(-2.0, 6.0),
        ylim=(-2.0, 4.0),
        step=1.0,
        color=BLUE_C,
        alpha=ALPHA["BACKGROUND"],
        lw=0.9,
    )
    ax_in.set_title(
        r"Không gian đầu vào",
        color=TEXT,
        fontsize=FONT_SIZES["group"],
        pad=14,
    )
    # Dashed decomposition for x = 2 e1 + 1.5 e2
    ax_in.plot(
        [c1, x_vec[0]],
        [0.0, x_vec[1]],
        color=TEAL_C,
        alpha=ALPHA["REFERENCE"],
        ls="--",
        lw=1.4,
        zorder=2,
    )
    ax_in.plot(
        [0.0, x_vec[0]],
        [c2, x_vec[1]],
        color=RED_C,
        alpha=ALPHA["REFERENCE"],
        ls="--",
        lw=1.4,
        zorder=2,
    )
    draw_vector(
        ax_in,
        (0.0, 0.0),
        e1,
        color=RED_C,
        lw=2.8,
        label=r"$e_1$",
        label_offset=(0.0, -0.34),
        label_fontsize=FONT_SIZES["label"] + 1,
    )
    draw_vector(
        ax_in,
        (0.0, 0.0),
        e2,
        color=TEAL_C,
        lw=2.8,
        label=r"$e_2$",
        label_offset=(-0.38, 0.0),
        label_fontsize=FONT_SIZES["label"] + 1,
    )
    draw_vector(
        ax_in,
        (0.0, 0.0),
        x_vec,
        color=BLUE_C,
        lw=3.0,
        label=r"$x = (2,\; 1.5)^T$",
        label_offset=(0.75, 0.25),
        label_fontsize=FONT_SIZES["label"],
    )
    ax_in.scatter([0.0], [0.0], color=TEXT, s=28, zorder=6)

    # Transition arrow and drawn 2x2 matrix between panels (mathtext lacks bmatrix)
    fig.text(
        0.483,
        0.585,
        r"$W =$",
        color=GOLD,
        fontsize=FONT_SIZES["label"] + 1,
        ha="right",
        va="center",
    )
    ax_mat = fig.add_axes([0.485, 0.545, 0.052, 0.08])
    ax_mat.set_facecolor(BG_BLACK)
    configure_minimal_axes(ax_mat, mode="illustration", xlim=(0.0, 2.0), ylim=(0.0, 2.0))
    # Left and right square brackets
    b_kw = {"color": GOLD, "lw": 1.6, "solid_capstyle": "butt"}
    ax_mat.plot([0.22, 0.08, 0.08, 0.22], [1.85, 1.85, 0.15, 0.15], **b_kw)
    ax_mat.plot([1.78, 1.92, 1.92, 1.78], [1.85, 1.85, 0.15, 0.15], **b_kw)
    ax_mat.text(0.58, 1.40, r"$1.5$", color=RED_C, fontsize=12.5, ha="center", va="center")
    ax_mat.text(1.42, 1.40, r"$0.8$", color=TEAL_C, fontsize=12.5, ha="center", va="center")
    ax_mat.text(0.58, 0.60, r"$0.2$", color=RED_C, fontsize=12.5, ha="center", va="center")
    ax_mat.text(1.42, 0.60, r"$1.1$", color=TEAL_C, fontsize=12.5, ha="center", va="center")
    fig.text(
        0.5,
        0.485,
        r"$\longrightarrow$",
        color=GOLD,
        fontsize=30,
        ha="center",
        va="center",
    )

    # Right panel: Ghosted original grid + transformed grid
    draw_grid_lines(
        ax_out,
        xlim=(-2.0, 6.0),
        ylim=(-2.0, 4.0),
        step=1.0,
        color=MUTED,
        alpha=0.14,
        lw=0.75,
        ls="--",
        zorder=0,
    )
    draw_grid_lines(
        ax_out,
        transform=w_mat,
        xlim=(-3.0, 5.0),
        ylim=(-2.5, 4.0),
        step=1.0,
        color=BLUE_C,
        alpha=0.26,
        lw=0.95,
        zorder=1,
    )
    ax_out.set_title(
        r"Không gian sau biến đổi $W$",
        color=TEXT,
        fontsize=FONT_SIZES["group"],
        pad=14,
    )

    # Ghosted original x vector for direct comparison
    draw_vector(
        ax_out,
        (0.0, 0.0),
        x_vec,
        color=MUTED,
        alpha=ALPHA["REFERENCE"],
        lw=1.8,
        ls="--",
        label=r"$x$",
        label_offset=(-0.38, -0.02),
        label_fontsize=FONT_SIZES["note"],
        zorder=2,
    )

    # Parallelogram decomposition: y = 2 * We1 + 1.5 * We2
    p_e1 = c1 * we1
    p_e2 = c2 * we2
    ax_out.plot(
        [p_e1[0], y_vec[0]],
        [p_e1[1], y_vec[1]],
        color=TEAL_C,
        alpha=0.55,
        ls="--",
        lw=1.5,
        zorder=2,
    )
    ax_out.plot(
        [p_e2[0], y_vec[0]],
        [p_e2[1], y_vec[1]],
        color=RED_C,
        alpha=0.55,
        ls="--",
        lw=1.5,
        zorder=2,
    )

    draw_vector(
        ax_out,
        (0.0, 0.0),
        we1,
        color=RED_C,
        lw=2.8,
        label=r"$We_1$",
        label_offset=(0.1, -0.34),
        label_fontsize=FONT_SIZES["label"],
    )
    draw_vector(
        ax_out,
        (0.0, 0.0),
        we2,
        color=TEAL_C,
        lw=2.8,
        label=r"$We_2$",
        label_offset=(-0.38, 0.22),
        label_fontsize=FONT_SIZES["label"],
    )
    draw_vector(
        ax_out,
        (0.0, 0.0),
        y_vec,
        color=BLUE_C,
        lw=3.0,
        label=r"$Wx = (4.2,\; 2.05)^T$",
        label_offset=(-0.55, 0.42),
        label_fontsize=FONT_SIZES["label"],
    )
    ax_out.text(
        p_e1[0] + 0.08,
        p_e1[1] - 0.32,
        r"$2\,We_1$",
        color=RED_C,
        alpha=ALPHA["SECONDARY"],
        fontsize=FONT_SIZES["note"],
        ha="center",
        va="center",
    )
    ax_out.text(
        p_e2[0] - 0.34,
        p_e2[1] + 0.24,
        r"$1.5\,We_2$",
        color=TEAL_C,
        alpha=ALPHA["SECONDARY"],
        fontsize=FONT_SIZES["note"],
        ha="center",
        va="center",
    )
    ax_out.scatter([0.0], [0.0], color=TEXT, s=28, zorder=6)

    # Bottom callout bar with semantic colors
    callout = FancyBboxPatch(
        (0.10, 0.055),
        0.80,
        0.095,
        boxstyle="round,pad=0.008,rounding_size=0.012",
        transform=fig.transFigure,
        facecolor=SURFACE,
        edgecolor=BLUE_C,
        linewidth=1.2,
    )
    fig.patches.append(callout)

    eq_y = 0.102
    eq_fs = FONT_SIZES["equation"] - 4
    fig.text(0.220, eq_y, r"$Wx$", color=BLUE_C, fontsize=eq_fs, ha="center", va="center")
    fig.text(0.280, eq_y, r"$=$", color=TEXT, fontsize=eq_fs, ha="center", va="center")
    fig.text(0.355, eq_y, r"$2\,We_1$", color=RED_C, fontsize=eq_fs, ha="center", va="center")
    fig.text(0.432, eq_y, r"$+$", color=TEXT, fontsize=eq_fs, ha="center", va="center")
    fig.text(0.520, eq_y, r"$1.5\,We_2$", color=TEAL_C, fontsize=eq_fs, ha="center", va="center")
    fig.text(0.608, eq_y, r"$=$", color=TEXT, fontsize=eq_fs, ha="center", va="center")
    fig.text(
        0.745,
        eq_y,
        r"$(4.2,\; 2.05)^T \in \mathbb{R}^2$",
        color=BLUE_C,
        fontsize=eq_fs,
        ha="center",
        va="center",
    )

    return fig


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Render 2D linear transformation diagram."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("linear_transformation.png"),
        help="Output image path.",
    )
    args = parser.parse_args()

    with style_context():
        fig = build_figure()
        overlaps = check_text_overlaps(fig, pad_px=2.0)
        export_figure(fig, args.out, dpi=240)
        plt.close(fig)

    print(f"Saved: {args.out}")
    print(f"overlaps={len(overlaps)}")
    for msg in overlaps:
        print(f"  - {msg}")


if __name__ == "__main__":
    main()
