"""Example 2: Small-multiples gradient descent on a quadratic loss surface."""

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


def loss_fn(t1: np.ndarray | float, t2: np.ndarray | float) -> np.ndarray | float:
    """Convex quadratic objective J(theta_1, theta_2)."""
    return 0.5 * t1**2 + 1.8 * t2**2


def grad_fn(theta: np.ndarray) -> np.ndarray:
    """Exact analytical gradient of J(theta_1, theta_2)."""
    return np.array([theta[0], 3.6 * theta[1]], dtype=float)


def build_figure() -> plt.Figure:
    """Create the 16x9 three-panel gradient descent diagram."""
    theta_t = np.array([2.4, 1.25], dtype=float)
    grad_t = grad_fn(theta_t)
    eta = 0.22
    step_vec = -eta * grad_t
    theta_next = theta_t + step_vec

    # Scaled arrow solely for illustrating gradient direction cleanly inside axes
    grad_vis = grad_t * 0.20

    j_t = float(loss_fn(theta_t[0], theta_t[1]))
    j_next = float(loss_fn(theta_next[0], theta_next[1]))

    grid_x = np.linspace(-3.2, 3.2, 240)
    grid_y = np.linspace(-2.2, 2.2, 240)
    xx, yy = np.meshgrid(grid_x, grid_y)
    zz = loss_fn(xx, yy)
    levels = np.array([0.4, 1.1, 2.2, 3.8, 5.7, 8.2])

    fig = plt.figure(figsize=(16, 9), facecolor=BG_BLACK)

    fig.text(
        0.5,
        0.935,
        r"Gradient Descent trên hàm lồi bậc hai",
        color=TEXT,
        fontsize=FONT_SIZES["title"],
        fontweight="bold",
        ha="center",
        va="center",
    )
    fig.text(
        0.5,
        0.875,
        r"$J(\theta_1,\theta_2) = 0.5\,\theta_1^2 + 1.8\,\theta_2^2"
        r"\qquad \nabla J(\theta) = (\theta_1,\; 3.6\,\theta_2)^T$",
        color=MUTED,
        fontsize=FONT_SIZES["label"],
        ha="center",
        va="center",
    )

    panel_specs = [
        (0.055, r"1. Trạng thái $\theta_t$"),
        (0.365, r"2. Tính gradient $\nabla J(\theta_t)$"),
        (0.675, r"3. Cập nhật $\theta_{t+1}$"),
    ]

    axes: list[plt.Axes] = []
    for left, title in panel_specs:
        ax = fig.add_axes([left, 0.23, 0.27, 0.56])
        ax.set_facecolor(BG_BLACK)
        ax.contourf(
            xx,
            yy,
            zz,
            levels=[0.0, *levels.tolist(), 16.0],
            colors=[
                "#06141C",
                "#081C27",
                "#0B2532",
                "#0E2F3E",
                "#113A4B",
                "#144457",
                "#185066",
            ],
            alpha=0.85,
            zorder=0,
        )
        ax.contour(
            xx,
            yy,
            zz,
            levels=levels,
            colors=BLUE_C,
            linewidths=0.9,
            alpha=ALPHA["REFERENCE"],
            zorder=1,
        )
        configure_minimal_axes(
            ax,
            mode="qualitative",
            xlim=(-3.2, 3.2),
            ylim=(-2.2, 2.2),
            x_label=r"$\theta_1$",
            y_label=r"$\theta_2$" if left < 0.1 else None,
            end_ticks=((-3.0, 3.0), (-2.0, 2.0)),
        )
        ax.set_aspect("equal", adjustable="box")
        ax.set_title(
            title,
            color=TEXT,
            fontsize=FONT_SIZES["group"] - 2,
            pad=14,
        )
        # Global minimum marker
        ax.scatter(
            [0.0],
            [0.0],
            marker="+",
            s=95,
            linewidths=2.0,
            color=GOLD,
            zorder=4,
        )
        ax.text(
            0.0,
            -0.36,
            r"$\theta^*$",
            color=GOLD,
            fontsize=FONT_SIZES["note"],
            ha="center",
            va="center",
            zorder=5,
        )
        axes.append(ax)

    # Panel 1: Current theta_t
    ax1, ax2, ax3 = axes
    ax1.scatter([theta_t[0]], [theta_t[1]], color=GOLD, s=78, zorder=6)
    ax1.text(
        theta_t[0] - 0.1,
        theta_t[1] + 0.42,
        rf"$\theta_t = ({theta_t[0]:.2f},\; {theta_t[1]:.2f})$",
        color=GOLD,
        fontsize=FONT_SIZES["note"],
        ha="right",
        va="center",
        zorder=7,
    )
    ax1.text(
        -2.9,
        -1.65,
        rf"$J(\theta_t) = {j_t:.2f}$",
        color=TEXT,
        fontsize=FONT_SIZES["note"],
        ha="left",
        va="center",
    )

    # Panel 2: Exact gradient direction at theta_t
    ax2.scatter([theta_t[0]], [theta_t[1]], color=GOLD, s=78, zorder=6)
    draw_vector(
        ax2,
        theta_t,
        grad_vis,
        color=RED_C,
        lw=2.6,
        label=r"$\nabla J(\theta_t)$",
        label_offset=(-1.15, -0.35),
        label_fontsize=FONT_SIZES["note"],
        zorder=5,
    )
    draw_vector(
        ax2,
        theta_t,
        -grad_vis,
        color=TEAL_C,
        lw=2.6,
        label=r"$-\nabla J(\theta_t)$",
        label_offset=(-0.78, -0.38),
        label_fontsize=FONT_SIZES["note"],
        zorder=5,
    )
    ax2.text(
        -2.9,
        -1.65,
        rf"$\nabla J = ({grad_t[0]:.2f},\; {grad_t[1]:.2f})^T$",
        color=RED_C,
        fontsize=FONT_SIZES["note"],
        ha="left",
        va="center",
    )

    # Panel 3: Exact update step to theta_{t+1}
    ax3.scatter(
        [theta_t[0]],
        [theta_t[1]],
        color=GOLD,
        alpha=ALPHA["REFERENCE"],
        s=66,
        zorder=5,
    )
    ax3.text(
        theta_t[0],
        theta_t[1] + 0.36,
        r"$\theta_t$",
        color=GOLD,
        alpha=ALPHA["SECONDARY"],
        fontsize=FONT_SIZES["note"],
        ha="center",
        va="center",
    )
    draw_vector(
        ax3,
        theta_t,
        step_vec,
        color=TEAL_C,
        lw=2.8,
        label=r"$-\eta\nabla J$",
        label_offset=(0.68, 0.32),
        label_fontsize=FONT_SIZES["note"],
        zorder=6,
    )
    ax3.scatter([theta_next[0]], [theta_next[1]], color=TEAL_C, s=82, zorder=7)
    ax3.text(
        theta_next[0],
        theta_next[1] - 0.65,
        rf"$\theta_{{t+1}} = ({theta_next[0]:.2f},\; {theta_next[1]:.2f})$",
        color=TEAL_C,
        fontsize=FONT_SIZES["note"],
        ha="center",
        va="center",
        zorder=7,
    )
    ax3.text(
        -2.9,
        -1.65,
        rf"$J(\theta_{{t+1}}) = {j_next:.2f}$",
        color=TEAL_C,
        fontsize=FONT_SIZES["note"],
        ha="left",
        va="center",
    )

    # Transition arrows between panels
    fig.text(
        0.345, 0.51, r"$\longrightarrow$", color=MUTED, fontsize=24, ha="center"
    )
    fig.text(
        0.655, 0.51, r"$\longrightarrow$", color=MUTED, fontsize=24, ha="center"
    )

    # Bottom summary callout
    callout = FancyBboxPatch(
        (0.11, 0.055),
        0.78,
        0.095,
        boxstyle="round,pad=0.008,rounding_size=0.012",
        transform=fig.transFigure,
        facecolor=SURFACE,
        edgecolor=TEAL_C,
        linewidth=1.2,
    )
    fig.patches.append(callout)
    fig.text(
        0.5,
        0.102,
        r"$\theta_{t+1} = \theta_t - \eta\,\nabla J(\theta_t)"
        rf"\qquad (\eta = {eta:.2f},\quad "
        rf"J:\; {j_t:.2f} \rightarrow {j_next:.2f})$",
        color=TEXT,
        fontsize=FONT_SIZES["equation"] - 6,
        ha="center",
        va="center",
    )

    return fig


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Render 3-panel gradient descent diagram."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("gradient_descent.png"),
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
