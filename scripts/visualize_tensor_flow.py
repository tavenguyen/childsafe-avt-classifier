"""Render a 3Blue1Brown-styled diagram of tensor shape transformations across VideoMAE and CLIP/SigLIP branches."""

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


def _draw_vector_bar(
    ax: plt.Axes,
    x_center: float,
    y_center: float,
    colors: list[str],
    height: float = 0.13,
    width: float = 0.018,
    border_color: str = "#58C4DD",
) -> None:
    """Draw a vertical column of mini-cells representing a 1x768 feature vector."""
    n_cells = len(colors)
    gap = 0.0025
    cell_h = (height - gap * (n_cells - 1)) / n_cells
    y_top = y_center + height / 2
    x0 = x_center - width / 2

    # Subtle outer frame
    ax.add_patch(
        patches.FancyBboxPatch(
            (x0 - 0.003, y_center - height / 2 - 0.003),
            width + 0.006,
            height + 0.006,
            boxstyle="round,pad=0.001,rounding_size=0.004",
            facecolor=PALETTE.panel,
            edgecolor=border_color,
            linewidth=1.0,
            zorder=4,
        )
    )
    for idx, col in enumerate(colors):
        cy = y_top - (idx + 1) * cell_h - idx * gap
        ax.add_patch(
            patches.Rectangle(
                (x0, cy),
                width,
                cell_h,
                facecolor=col,
                edgecolor=PALETTE.bg,
                linewidth=0.4,
                alpha=0.92,
                zorder=5,
            )
        )


def _draw_frame_stack(
    ax: plt.Axes,
    x_start: float,
    y_center: float,
    n_frames: int,
    highlight_indices: set[int] | None = None,
    w: float = 0.045,
    h: float = 0.11,
    dx: float = 0.0045,
    dy: float = 0.0035,
) -> tuple[float, float]:
    """Draw stacked 2D-projected frame slices and return (right_edge, top_edge)."""
    highlight = highlight_indices or set()
    # Center the stack around y_center
    total_dy = (n_frames - 1) * dy
    base_y = y_center - h / 2 - total_dy / 2

    for i in range(n_frames):
        fx = x_start + i * dx
        fy = base_y + i * dy
        is_hi = i in highlight
        edge = PALETTE.yellow if is_hi else PALETTE.blue
        face = "#26210C" if is_hi else PALETTE.panel
        lw = 1.4 if is_hi else 0.9
        alpha = 0.95 if is_hi else 0.78
        ax.add_patch(
            patches.Rectangle(
                (fx, fy),
                w,
                h,
                facecolor=face,
                edgecolor=edge,
                linewidth=lw,
                alpha=alpha,
                zorder=10 + i,
            )
        )
    right_edge = x_start + (n_frames - 1) * dx + w
    top_edge = base_y + (n_frames - 1) * dy + h
    return right_edge, top_edge


def draw_fig7_dual_branch_tensor_flow() -> Path:
    """Create 3B1B diagram showing 16x3x224x224 splitting into VideoMAE and CLIP/SigLIP -> 1x768."""
    fig, ax = plt.subplots(figsize=(13.8, 7.2), dpi=300)
    ax.set_xlim(0.0, 1.0)
    ax.set_ylim(0.0, 1.0)
    ax.axis("off")

    fig.text(
        0.5,
        0.955,
        "Biến đổi kích thước Tensor qua hai nhánh VideoMAE và CLIP/SigLIP",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.903,
        "Đầu vào chung $16 \\times 3 \\times 224 \\times 224$  $\\rightarrow$  Trích đặc trưng động & tĩnh  $\\rightarrow$  Cùng hội tụ về vector $1 \\times 768$",
        ha="center",
        va="top",
        fontsize=10.6,
        fontweight="normal",
        color=PALETTE.blue,
    )

    # 1. Shared Input Tensor (Left): 16 x 3 x 224 x 224
    y_mid = 0.50
    clip_indices = {2, 6, 10, 14}
    in_right, _ = _draw_frame_stack(
        ax,
        x_start=0.045,
        y_center=y_mid,
        n_frames=16,
        highlight_indices=clip_indices,
        w=0.052,
        h=0.125,
        dx=0.0042,
        dy=0.0032,
    )
    ax.text(0.102, 0.655, "Khối Tensor đầu vào", ha="center", va="bottom", fontsize=10.2, fontweight="bold", color=PALETTE.text)
    ax.text(0.102, 0.355, "$16 \\times 3 \\times 224 \\times 224$", ha="center", va="top", fontsize=11.0, color=PALETTE.blue, fontweight="bold")
    ax.text(0.102, 0.312, "(Tô vàng $4$ khung cho CLIP)", ha="center", va="top", fontsize=8.4, color=PALETTE.yellow)

    # Branch Y coordinates
    y_top = 0.69
    y_bot = 0.29

    # Arrows splitting from input tensor to Branch 1 & Branch 2
    ax.add_patch(
        patches.FancyArrowPatch(
            (in_right + 0.008, y_mid + 0.03),
            (0.245, y_top),
            connectionstyle="angle,angleA=0,angleB=90,rad=8",
            arrowstyle="-|>,head_length=5,head_width=3",
            color=PALETTE.blue,
            linewidth=1.4,
        )
    )
    ax.add_patch(
        patches.FancyArrowPatch(
            (in_right + 0.008, y_mid - 0.03),
            (0.245, y_bot),
            connectionstyle="angle,angleA=0,angleB=-90,rad=8",
            arrowstyle="-|>,head_length=5,head_width=3",
            color=PALETTE.yellow,
            linewidth=1.4,
        )
    )

    # --- BRANCH 1 (TOP): VideoMAE -> 1 x 768 ---
    ax.text(0.255, y_top + 0.105, "Nhánh 1: Ngữ nghĩa động (Chuyển động)", ha="left", va="bottom", fontsize=9.8, fontweight="bold", color=PALETTE.blue)

    # Input spec box for VideoMAE
    ax.add_patch(
        patches.FancyBboxPatch(
            (0.250, y_top - 0.065),
            0.195,
            0.13,
            boxstyle="round,pad=0.006,rounding_size=0.012",
            facecolor=PALETTE.panel,
            edgecolor=PALETTE.blue,
            linewidth=1.2,
        )
    )
    ax.text(0.3475, y_top + 0.022, "$16 \\times 3 \\times 224 \\times 224$", ha="center", va="center", fontsize=9.8, color=PALETTE.text)
    ax.text(0.3475, y_top - 0.025, "(hoặc $3 \\times 16 \\times 224 \\times 224$)", ha="center", va="center", fontsize=8.8, color=PALETTE.muted)

    ax.add_patch(
        patches.FancyArrowPatch((0.453, y_top), (0.505, y_top), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.blue, linewidth=1.4)
    )

    # VideoMAE encoder box
    ax.add_patch(
        patches.FancyBboxPatch(
            (0.510, y_top - 0.060),
            0.145,
            0.12,
            boxstyle="round,pad=0.006,rounding_size=0.012",
            facecolor="#0B222B",
            edgecolor=PALETTE.blue,
            linewidth=1.3,
        )
    )
    ax.text(0.5825, y_top + 0.012, "VideoMAE", ha="center", va="center", fontsize=11.0, fontweight="bold", color=PALETTE.blue)
    ax.text(0.5825, y_top - 0.026, "Spatio-Temporal", ha="center", va="center", fontsize=8.4, color=PALETTE.muted)

    ax.add_patch(
        patches.FancyArrowPatch((0.663, y_top), (0.815, y_top), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.blue, linewidth=1.4)
    )

    # Output Vector 1 x 768 (Motion)
    blue_cells = [PALETTE.blue, "#3E9FB8", "#70D1E6", "#2E8296", PALETTE.blue, "#4CB5CF", "#8BE0F2", PALETTE.blue]
    _draw_vector_bar(ax, x_center=0.845, y_center=y_top, colors=blue_cells, height=0.135, width=0.022, border_color=PALETTE.blue)
    ax.text(0.875, y_top + 0.02, "$1 \\times 768$", ha="left", va="center", fontsize=11.5, fontweight="bold", color=PALETTE.blue)
    ax.text(0.875, y_top - 0.025, "Vector chuyển động\ncủa cả cửa sổ", ha="left", va="center", fontsize=8.5, color=PALETTE.text, linespacing=1.35)

    # --- BRANCH 2 (BOTTOM): CLIP/SigLIP -> N_CLIP x 768 -> Mean Pooling -> 1 x 768 ---
    ax.text(0.255, y_bot + 0.115, "Nhánh 2: Ngữ nghĩa tĩnh (minh họa $N_{\\mathrm{CLIP}} = 4$)", ha="left", va="bottom", fontsize=9.8, fontweight="bold", color=PALETTE.teal)

    # Sub-sampled N_CLIP stack
    clip_right, _ = _draw_frame_stack(
        ax,
        x_start=0.255,
        y_center=y_bot + 0.015,
        n_frames=4,
        highlight_indices={0, 1, 2, 3},
        w=0.044,
        h=0.095,
        dx=0.008,
        dy=0.005,
    )
    ax.text(0.295, y_bot - 0.068, "$N_{\\mathrm{CLIP}} \\times 3 \\times 224 \\times 224$", ha="center", va="top", fontsize=9.5, color=PALETTE.yellow, fontweight="bold")

    ax.add_patch(
        patches.FancyArrowPatch((clip_right + 0.010, y_bot), (0.388, y_bot), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.yellow, linewidth=1.4)
    )

    # CLIP / SigLIP box
    ax.add_patch(
        patches.FancyBboxPatch(
            (0.394, y_bot - 0.055),
            0.135,
            0.11,
            boxstyle="round,pad=0.006,rounding_size=0.012",
            facecolor="#0B241E",
            edgecolor=PALETTE.teal,
            linewidth=1.3,
        )
    )
    ax.text(0.4615, y_bot + 0.012, "CLIP / SigLIP", ha="center", va="center", fontsize=10.5, fontweight="bold", color=PALETTE.teal)
    ax.text(0.4615, y_bot - 0.026, "Frame-wise", ha="center", va="center", fontsize=8.4, color=PALETTE.muted)

    ax.add_patch(
        patches.FancyArrowPatch((0.537, y_bot), (0.573, y_bot), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.teal, linewidth=1.4)
    )

    # N_CLIP parallel 768-dim vectors
    teal_cells = [PALETTE.teal, "#3DA38A", "#7CE0C6", "#2D8570", PALETTE.teal, "#4BB89E", PALETTE.yellow, PALETTE.teal]
    vx_positions = [0.588, 0.614, 0.640, 0.666]
    for vx in vx_positions:
        _draw_vector_bar(ax, x_center=vx, y_center=y_bot, colors=teal_cells, height=0.11, width=0.014, border_color=PALETTE.teal)
    ax.text(0.627, y_bot - 0.075, "$N_{\\mathrm{CLIP}} \\times 768$", ha="center", va="top", fontsize=9.6, color=PALETTE.teal, fontweight="bold")

    ax.add_patch(
        patches.FancyArrowPatch((0.684, y_bot), (0.715, y_bot), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.teal, linewidth=1.4)
    )

    # Mean Pooling box
    ax.add_patch(
        patches.FancyBboxPatch(
            (0.720, y_bot - 0.052),
            0.088,
            0.104,
            boxstyle="round,pad=0.004,rounding_size=0.01",
            facecolor=PALETTE.panel,
            edgecolor=PALETTE.yellow,
            linewidth=1.2,
        )
    )
    ax.text(0.764, y_bot + 0.018, "Mean\nPooling", ha="center", va="center", fontsize=8.8, fontweight="bold", color=PALETTE.yellow, linespacing=1.15)
    ax.text(0.764, y_bot - 0.030, "$\\frac{1}{N_{\\mathrm{CLIP}}}\\sum v_i$", ha="center", va="center", fontsize=8.8, color=PALETTE.text)

    ax.add_patch(
        patches.FancyArrowPatch((0.814, y_bot), (0.830, y_bot), arrowstyle="-|>,head_length=4.5,head_width=2.8", color=PALETTE.teal, linewidth=1.4)
    )

    # Output Vector 1 x 768 (Static)
    _draw_vector_bar(ax, x_center=0.845, y_center=y_bot, colors=teal_cells, height=0.135, width=0.022, border_color=PALETTE.teal)
    ax.text(0.875, y_bot + 0.02, "$1 \\times 768$", ha="left", va="center", fontsize=11.5, fontweight="bold", color=PALETTE.teal)
    ax.text(0.875, y_bot - 0.025, "Vector ngữ nghĩa tĩnh\ncủa cả cửa sổ", ha="left", va="center", fontsize=8.5, color=PALETTE.text, linespacing=1.35)

    # Bottom Callout
    ax.add_patch(
        patches.FancyBboxPatch(
            (0.06, 0.035),
            0.88,
            0.082,
            boxstyle="round,pad=0.006,rounding_size=0.012",
            facecolor=PALETTE.panel,
            edgecolor=PALETTE.blue,
            linewidth=1.2,
        )
    )
    ax.text(
        0.50,
        0.076,
        "Kết quả nhánh Hình ảnh:   VideoMAE ($1 \\times 768$, chuyển động)   $+$   CLIP/SigLIP ($1 \\times 768$, ngữ nghĩa tĩnh)   $\\rightarrow$   Hợp nhất với Audio",
        ha="center",
        va="center",
        fontsize=9.6,
        color=PALETTE.text,
    )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / "fig7_dual_branch_tensor_flow.png"
    fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.22, facecolor=PALETTE.bg)
    plt.close(fig)
    return out_path


def main() -> None:
    """Generate dual-branch tensor shape flow diagram."""
    configure_matplotlib()
    out_path = draw_fig7_dual_branch_tensor_flow()
    print(f"Generated: {out_path}")


if __name__ == "__main__":
    main()
