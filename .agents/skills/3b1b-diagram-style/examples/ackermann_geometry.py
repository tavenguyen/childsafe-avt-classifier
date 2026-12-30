"""Example 4: Exact Ackermann steering bicycle-model geometry."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Arc, FancyArrowPatch, FancyBboxPatch, Polygon
from matplotlib.transforms import Affine2D

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from drawing_utils import (  # noqa: E402
    check_text_overlaps,
    configure_minimal_axes,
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


def draw_wheel(
    ax: plt.Axes,
    center: tuple[float, float],
    angle_rad: float,
    *,
    length: float = 0.66,
    width: float = 0.24,
    edgecolor: str = BLUE_C,
    facecolor: str = "#162A36",
) -> None:
    """Draw a rotated rectangular wheel centered at ``center``."""
    cx, cy = center
    corners = np.array(
        [
            [-width / 2, -length / 2],
            [width / 2, -length / 2],
            [width / 2, length / 2],
            [-width / 2, length / 2],
        ],
        dtype=float,
    )
    rot = Affine2D().rotate(angle_rad).translate(cx, cy)
    world = rot.transform(corners)
    patch = Polygon(
        world,
        closed=True,
        facecolor=facecolor,
        edgecolor=edgecolor,
        linewidth=1.8,
        zorder=6,
    )
    ax.add_patch(patch)


def build_figure() -> plt.Figure:
    """Create the 16x9 exact Ackermann steering geometry diagram."""
    wheelbase = 2.6  # L (m)
    track = 1.6  # W (m)
    turn_r = 5.5  # R to rear axle center (m)

    # Exact Ackermann steering angles (left turn around ICR at origin)
    delta_i = float(np.arctan(wheelbase / (turn_r - track / 2.0)))
    delta_o = float(np.arctan(wheelbase / (turn_r + track / 2.0)))
    delta_i_deg = float(np.degrees(delta_i))
    delta_o_deg = float(np.degrees(delta_o))

    # Coordinates in meters (ICR at (0, 0))
    icr = np.array([0.0, 0.0])
    x_i = turn_r - track / 2.0  # 4.7 m
    x_o = turn_r + track / 2.0  # 6.3 m
    rl = np.array([x_i, 0.0])
    rr = np.array([x_o, 0.0])
    rc = np.array([turn_r, 0.0])
    fl = np.array([x_i, wheelbase])
    fr = np.array([x_o, wheelbase])

    fig = plt.figure(figsize=(16, 9), facecolor=BG_BLACK)

    fig.text(
        0.5,
        0.935,
        r"Hình học lái Ackermann (4 bánh)",
        color=TEXT,
        fontsize=FONT_SIZES["title"],
        fontweight="bold",
        ha="center",
        va="center",
    )
    fig.text(
        0.5,
        0.875,
        r"Pháp tuyến của cả 4 bánh xe giao nhau chính xác tại tâm quay tức thời (ICR)",
        color=MUTED,
        fontsize=FONT_SIZES["label"],
        ha="center",
        va="center",
    )

    ax = fig.add_axes([0.04, 0.09, 0.62, 0.72])
    ax.set_facecolor(BG_BLACK)
    configure_minimal_axes(
        ax,
        mode="geometry",
        xlim=(-0.9, 7.6),
        ylim=(-1.25, 4.15),
    )

    # Chassis body outline
    body_pad_x = 0.22
    body_pad_y = 0.55
    chassis = FancyBboxPatch(
        (x_i - body_pad_x, -body_pad_y),
        track + 2 * body_pad_x,
        wheelbase + 2 * body_pad_y,
        boxstyle="round,pad=0.0,rounding_size=0.22",
        facecolor=SURFACE,
        edgecolor=MUTED,
        linewidth=1.4,
        alpha=0.88,
        zorder=2,
    )
    ax.add_patch(chassis)

    # Rear and front axles
    ax.plot([x_i, x_o], [0.0, 0.0], color=MUTED, lw=1.6, zorder=3)
    ax.plot([x_i, x_o], [wheelbase, wheelbase], color=MUTED, lw=1.6, zorder=3)
    ax.plot(
        [turn_r, turn_r],
        [0.0, wheelbase],
        color=MUTED,
        ls=":",
        lw=1.3,
        alpha=0.75,
        zorder=3,
    )
    # Right-angle marker between rear axle and vehicle centerline
    sq = 0.20
    ax.plot(
        [turn_r - sq, turn_r - sq, turn_r],
        [0.0, sq, sq],
        color=MUTED,
        lw=1.2,
        alpha=0.85,
        zorder=4,
    )

    # Extension normals meeting EXACTLY at ICR (0, 0)
    ax.plot(
        [icr[0], rr[0]],
        [icr[1], rr[1]],
        color=BLUE_C,
        ls="--",
        lw=1.8,
        alpha=0.85,
        zorder=4,
    )
    ax.plot(
        [icr[0], fl[0]],
        [icr[1], fl[1]],
        color=RED_C,
        ls="--",
        lw=1.9,
        alpha=0.90,
        zorder=4,
    )
    ax.plot(
        [icr[0], fr[0]],
        [icr[1], fr[1]],
        color=TEAL_C,
        ls="--",
        lw=1.9,
        alpha=0.90,
        zorder=4,
    )

    # Vertical heading reference lines at front wheels for angle arcs
    ax.plot(
        [fl[0], fl[0]],
        [fl[1], fl[1] + 0.95],
        color=RED_C,
        ls=":",
        lw=1.2,
        alpha=0.7,
        zorder=4,
    )
    ax.plot(
        [fr[0], fr[0]],
        [fr[1], fr[1] + 0.95],
        color=TEAL_C,
        ls=":",
        lw=1.2,
        alpha=0.7,
        zorder=4,
    )

    # Subtle turning arc from ICR around rear center
    arc_r = Arc(
        (0.0, 0.0),
        2 * turn_r,
        2 * turn_r,
        theta1=-5,
        theta2=16,
        color=BLUE_C,
        alpha=ALPHA["BACKGROUND"] * 1.6,
        lw=1.5,
        zorder=1,
    )
    ax.add_patch(arc_r)

    # Steering angle arcs at ICR between rear-axle line and front wheel normals
    # (equal by alternate interior angles to the wheel steering angles delta_i, delta_o)
    ang_arc_i = Arc(
        (0.0, 0.0),
        3.2,
        3.2,
        theta1=0.0,
        theta2=delta_i_deg,
        color=RED_C,
        lw=2.0,
        zorder=5,
    )
    ang_arc_o = Arc(
        (0.0, 0.0),
        4.6,
        4.6,
        theta1=0.0,
        theta2=delta_o_deg,
        color=TEAL_C,
        lw=2.0,
        zorder=5,
    )
    ax.add_patch(ang_arc_i)
    ax.add_patch(ang_arc_o)

    ax.text(
        1.55,
        1.35,
        rf"$\delta_i = {delta_i_deg:.2f}^\circ$",
        color=RED_C,
        fontsize=FONT_SIZES["note"],
        ha="right",
        va="center",
        zorder=7,
    )
    ax.text(
        2.75,
        0.34,
        rf"$\delta_o = {delta_o_deg:.2f}^\circ$",
        color=TEAL_C,
        fontsize=FONT_SIZES["note"],
        ha="left",
        va="center",
        zorder=7,
    )

    # Draw 4 wheels with exact steering angles (CCW positive for left turn)
    draw_wheel(ax, (rl[0], rl[1]), 0.0, edgecolor=BLUE_C)
    draw_wheel(ax, (rr[0], rr[1]), 0.0, edgecolor=BLUE_C)
    draw_wheel(ax, (fl[0], fl[1]), delta_i, edgecolor=RED_C)
    draw_wheel(ax, (fr[0], fr[1]), delta_o, edgecolor=TEAL_C)

    # ICR marker
    ax.scatter([0.0], [0.0], color=GOLD, s=110, zorder=8)
    ax.text(
        0.0,
        -0.42,
        r"$\mathrm{ICR}$",
        color=GOLD,
        fontsize=FONT_SIZES["label"],
        fontweight="bold",
        ha="center",
        va="center",
    )

    # Dimension arrows: R = 5.5 m, W = 1.6 m, L = 2.6 m
    ax.add_patch(
        FancyArrowPatch(
            (0.0, -0.82),
            (turn_r, -0.82),
            arrowstyle="<|-|>,head_length=6,head_width=3.5",
            color=BLUE_C,
            lw=1.4,
            zorder=5,
        )
    )
    ax.text(
        turn_r * 0.5,
        -1.08,
        rf"$R = {turn_r:.1f}\,\mathrm{{m}}$",
        color=BLUE_C,
        fontsize=FONT_SIZES["note"],
        ha="center",
        va="center",
    )

    ax.add_patch(
        FancyArrowPatch(
            (x_i, 3.55),
            (x_o, 3.55),
            arrowstyle="<|-|>,head_length=6,head_width=3.5",
            color=TEXT,
            lw=1.3,
            zorder=5,
        )
    )
    ax.text(
        turn_r,
        3.82,
        rf"$W = {track:.1f}\,\mathrm{{m}}$",
        color=TEXT,
        fontsize=FONT_SIZES["note"],
        ha="center",
        va="center",
    )

    ax.add_patch(
        FancyArrowPatch(
            (7.02, 0.0),
            (7.02, wheelbase),
            arrowstyle="<|-|>,head_length=6,head_width=3.5",
            color=GOLD,
            lw=1.4,
            zorder=5,
        )
    )
    ax.text(
        7.35,
        wheelbase * 0.5,
        rf"$L = {wheelbase:.1f}\,\mathrm{{m}}$",
        color=GOLD,
        fontsize=FONT_SIZES["note"],
        ha="center",
        va="center",
        rotation=90,
    )

    ax.scatter([rc[0]], [rc[1]], color=BLUE_C, s=36, zorder=7)

    # Right-hand formula card
    card = FancyBboxPatch(
        (0.685, 0.17),
        0.275,
        0.59,
        boxstyle="round,pad=0.012,rounding_size=0.016",
        transform=fig.transFigure,
        facecolor=SURFACE,
        edgecolor=BLUE_C,
        linewidth=1.3,
    )
    fig.patches.append(card)

    cx = 0.822
    fig.text(
        cx,
        0.70,
        r"Thông số & Công thức",
        color=TEXT,
        fontsize=FONT_SIZES["group"] - 2,
        fontweight="bold",
        ha="center",
        va="center",
    )
    fig.text(
        cx,
        0.615,
        rf"$L = {wheelbase:.1f}\,\mathrm{{m}},\quad W = {track:.1f}\,\mathrm{{m}}$",
        color=MUTED,
        fontsize=FONT_SIZES["label"] - 1,
        ha="center",
        va="center",
    )
    fig.text(
        cx,
        0.555,
        rf"$R = {turn_r:.1f}\,\mathrm{{m}}$",
        color=BLUE_C,
        fontsize=FONT_SIZES["label"] - 1,
        ha="center",
        va="center",
    )
    fig.text(
        cx,
        0.445,
        r"$\delta_i = \arctan\!\left(\frac{L}{R - W/2}\right)$",
        color=RED_C,
        fontsize=FONT_SIZES["label"],
        ha="center",
        va="center",
    )
    fig.text(
        cx,
        0.382,
        rf"$= {delta_i_deg:.2f}^\circ$",
        color=RED_C,
        fontsize=FONT_SIZES["label"] - 1,
        ha="center",
        va="center",
    )
    fig.text(
        cx,
        0.292,
        r"$\delta_o = \arctan\!\left(\frac{L}{R + W/2}\right)$",
        color=TEAL_C,
        fontsize=FONT_SIZES["label"],
        ha="center",
        va="center",
    )
    fig.text(
        cx,
        0.229,
        rf"$= {delta_o_deg:.2f}^\circ$",
        color=TEAL_C,
        fontsize=FONT_SIZES["label"] - 1,
        ha="center",
        va="center",
    )

    return fig


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Render exact Ackermann steering geometry diagram."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("ackermann_geometry.png"),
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
