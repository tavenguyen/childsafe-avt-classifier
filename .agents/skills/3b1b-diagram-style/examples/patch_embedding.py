"""Example 3: ViT Patch Embedding (V2) with ConnectionPatch flow."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import ConnectionPatch, FancyArrowPatch, FancyBboxPatch, Rectangle

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from drawing_utils import (  # noqa: E402
    check_text_overlaps,
    configure_minimal_axes,
    draw_vector_column,
    export_figure,
)
from style import (  # noqa: E402
    BG_BLACK,
    BLUE_C,
    FONT_SIZES,
    GOLD,
    MUTED,
    SURFACE,
    TEAL_C,
    TEXT,
    style_context,
)


def make_synthetic_image(seed: int = 42, size: int = 224) -> np.ndarray:
    """Generate a smooth synthetic RGB image with a deterministic seed."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:size, 0:size]
    xn = xx / (size - 1.0)
    yn = yy / (size - 1.0)

    # Smooth sky-to-horizon gradient plus gentle Gaussian blobs for texture
    r = 0.22 + 0.45 * np.exp(-((xn - 0.54) ** 2 + (yn - 0.36) ** 2) / 0.055)
    g = 0.25 + 0.42 * np.exp(-((xn - 0.42) ** 2 + (yn - 0.52) ** 2) / 0.075)
    b = 0.42 + 0.40 * np.exp(-((xn - 0.28) ** 2 + (yn - 0.26) ** 2) / 0.090)

    wave = 0.08 * np.sin(6.0 * np.pi * xn) * np.cos(4.0 * np.pi * yn)
    noise = rng.normal(0.0, 0.015, size=(size, size))

    rgb = np.stack([r + wave + noise, g + 0.5 * wave + noise, b - 0.4 * wave], axis=-1)
    return np.clip(rgb, 0.0, 1.0)


def build_figure() -> plt.Figure:
    """Create the 16x9 ViT patch embedding diagram."""
    img_size = 224
    patch_size = 16
    grid_n = img_size // patch_size  # 14 x 14 = 196 patches
    sel_row, sel_col = 5, 7

    img = make_synthetic_image(seed=42, size=img_size)
    y0_px = sel_row * patch_size
    x0_px = sel_col * patch_size
    patch = img[y0_px : y0_px + patch_size, x0_px : x0_px + patch_size]
    flat_vals = patch.reshape(-1)  # 16 * 16 * 3 = 768

    rng = np.random.default_rng(7)
    proj_vals = np.tanh(rng.normal(0.0, 1.0, size=12))

    fig = plt.figure(figsize=(16, 9), facecolor=BG_BLACK)

    # Header
    fig.text(
        0.5,
        0.935,
        r"Vision Transformer: Patch Embedding",
        color=TEXT,
        fontsize=FONT_SIZES["title"],
        fontweight="bold",
        ha="center",
        va="center",
    )
    fig.text(
        0.5,
        0.875,
        r"Ảnh $224 \times 224 \times 3 \rightarrow 196$ patch $16 \times 16 \times 3$"
        r" (Dữ liệu minh họa tổng hợp, $\mathrm{seed}=42$)",
        color=MUTED,
        fontsize=FONT_SIZES["label"] - 1,
        ha="center",
        va="center",
    )

    # Panel 1: Full image with 14x14 translucent white grid
    ax_img = fig.add_axes([0.055, 0.255, 0.295, 0.525])
    ax_img.set_facecolor(BG_BLACK)
    ax_img.imshow(img, origin="upper", extent=(0, img_size, img_size, 0))
    for k in range(grid_n + 1):
        coord = k * patch_size
        ax_img.plot(
            [coord, coord], [0, img_size], color="#FFFFFF", alpha=0.35, lw=0.75, zorder=2
        )
        ax_img.plot(
            [0, img_size], [coord, coord], color="#FFFFFF", alpha=0.35, lw=0.75, zorder=2
        )

    sel_rect = Rectangle(
        (x0_px, y0_px),
        patch_size,
        patch_size,
        facecolor="none",
        edgecolor=GOLD,
        linewidth=2.4,
        zorder=4,
    )
    ax_img.add_patch(sel_rect)

    configure_minimal_axes(
        ax_img,
        mode="qualitative",
        xlim=(0, img_size),
        ylim=(img_size, 0),
        end_ticks=((0, img_size), (0, img_size)),
    )
    ax_img.set_title(
        r"Ảnh gốc $224 \times 224$",
        color=TEXT,
        fontsize=FONT_SIZES["group"] - 2,
        pad=14,
    )
    ax_img.text(
        img_size * 0.5,
        img_size + 26,
        r"$14 \times 14 = 196$ patch",
        color=MUTED,
        fontsize=FONT_SIZES["note"],
        ha="center",
        va="center",
    )

    # Panel 2: Zoomed 16x16x3 patch
    ax_patch = fig.add_axes([0.415, 0.375, 0.16, 0.285])
    ax_patch.set_facecolor(BG_BLACK)
    ax_patch.imshow(patch, origin="upper", extent=(0, patch_size, patch_size, 0))
    for spine in ax_patch.spines.values():
        spine.set_visible(True)
        spine.set_edgecolor(GOLD)
        spine.set_linewidth(2.0)
    ax_patch.set_xticks([])
    ax_patch.set_yticks([])
    ax_patch.set_title(
        r"Patch $P_p$",
        color=GOLD,
        fontsize=FONT_SIZES["group"] - 2,
        pad=12,
    )
    ax_patch.text(
        patch_size * 0.5,
        patch_size + 2.7,
        r"$16 \times 16 \times 3$",
        color=GOLD,
        fontsize=FONT_SIZES["note"],
        ha="center",
        va="center",
    )

    # ConnectionPatch bridges from selected patch to zoomed patch
    con_top = ConnectionPatch(
        xyA=(x0_px + patch_size, y0_px),
        coordsA=ax_img.transData,
        xyB=(0.0, 0.0),
        coordsB=ax_patch.transData,
        color=GOLD,
        linewidth=1.5,
        linestyle="--",
        alpha=0.85,
        zorder=5,
    )
    con_bot = ConnectionPatch(
        xyA=(x0_px + patch_size, y0_px + patch_size),
        coordsA=ax_img.transData,
        xyB=(0.0, patch_size),
        coordsB=ax_patch.transData,
        color=GOLD,
        linewidth=1.5,
        linestyle="--",
        alpha=0.85,
        zorder=5,
    )
    fig.add_artist(con_top)
    fig.add_artist(con_bot)

    # Panel 3: Flattened column vector -> Linear Projection -> Token embedding
    ax_vec = fig.add_axes([0.615, 0.255, 0.34, 0.525])
    ax_vec.set_facecolor(BG_BLACK)
    configure_minimal_axes(ax_vec, mode="illustration", xlim=(0.0, 5.2), ylim=(0.0, 5.2))

    # Truncated flattened vector column (actual length 768)
    vec_x0, vec_y0, vec_x1, vec_y1 = draw_vector_column(
        ax_vec,
        flat_vals,
        origin=(0.45, 4.10),
        cell_w=0.46,
        cell_h=0.38,
        cmap="plasma",
        truncated=True,
        real_dim=768,
        dim_label=r"$P^2 C = 768$",
        label=r"Flatten $x_p$",
        label_fontsize=FONT_SIZES["label"] - 1,
        edge_color=TEXT,
        edge_alpha=0.38,
    )

    # ConnectionPatch from zoomed patch to flattened vector
    con_vec_top = ConnectionPatch(
        xyA=(patch_size, 0.0),
        coordsA=ax_patch.transData,
        xyB=(vec_x0, vec_y1),
        coordsB=ax_vec.transData,
        color=BLUE_C,
        linewidth=1.3,
        linestyle="--",
        alpha=0.8,
        zorder=5,
    )
    con_vec_bot = ConnectionPatch(
        xyA=(patch_size, patch_size),
        coordsA=ax_patch.transData,
        xyB=(vec_x0, vec_y0),
        coordsB=ax_vec.transData,
        color=BLUE_C,
        linewidth=1.3,
        linestyle="--",
        alpha=0.8,
        zorder=5,
    )
    fig.add_artist(con_vec_top)
    fig.add_artist(con_vec_bot)

    # Arrow -> Linear Projection box
    mid_y = (vec_y0 + vec_y1) * 0.5
    ax_vec.add_patch(
        FancyArrowPatch(
            (vec_x1 + 0.14, mid_y),
            (1.68, mid_y),
            arrowstyle="-|>,head_length=7,head_width=4",
            color=BLUE_C,
            lw=1.8,
            zorder=4,
        )
    )

    proj_box = FancyBboxPatch(
        (1.72, mid_y - 0.72),
        1.48,
        1.44,
        boxstyle="round,pad=0.05,rounding_size=0.14",
        facecolor=SURFACE,
        edgecolor=BLUE_C,
        linewidth=1.4,
        zorder=4,
    )
    ax_vec.add_patch(proj_box)
    ax_vec.text(
        2.46,
        mid_y + 0.22,
        r"Linear",
        color=TEXT,
        fontsize=FONT_SIZES["label"] - 1,
        fontweight="bold",
        ha="center",
        va="center",
        zorder=5,
    )
    ax_vec.text(
        2.46,
        mid_y - 0.16,
        r"Projection",
        color=TEXT,
        fontsize=FONT_SIZES["label"] - 1,
        ha="center",
        va="center",
        zorder=5,
    )
    ax_vec.text(
        2.46,
        mid_y - 0.50,
        r"$E \in \mathbb{R}^{768 \times D}$",
        color=MUTED,
        fontsize=FONT_SIZES["tick"],
        ha="center",
        va="center",
        zorder=5,
    )

    # Arrow -> Output embedding column z_p
    ax_vec.add_patch(
        FancyArrowPatch(
            (3.28, mid_y),
            (3.92, mid_y),
            arrowstyle="-|>,head_length=7,head_width=4",
            color=TEAL_C,
            lw=1.8,
            zorder=4,
        )
    )
    ax_vec.text(
        3.60,
        mid_y + 0.30,
        r"$+\,e_{\mathrm{pos}, p}$",
        color=TEAL_C,
        fontsize=FONT_SIZES["tick"],
        ha="center",
        va="center",
        zorder=5,
    )

    draw_vector_column(
        ax_vec,
        proj_vals,
        origin=(4.00, 4.10),
        cell_w=0.46,
        cell_h=0.38,
        cmap="viridis",
        truncated=True,
        real_dim=768,
        dim_label=r"$D = 768$",
        label=r"Token $z_p$",
        label_fontsize=FONT_SIZES["label"] - 1,
        edge_color=TEAL_C,
        edge_alpha=0.55,
    )

    # Bottom takeaway callout
    callout = FancyBboxPatch(
        (0.085, 0.055),
        0.83,
        0.095,
        boxstyle="round,pad=0.008,rounding_size=0.012",
        transform=fig.transFigure,
        facecolor=SURFACE,
        edgecolor=GOLD,
        linewidth=1.2,
    )
    fig.patches.append(callout)
    fig.text(
        0.5,
        0.102,
        r"$z_p = x_p E + e_{\mathrm{pos}, p} \in \mathbb{R}^{D}$"
        r"    (ViT-Base/16: $P^2 C = 16 \times 16 \times 3 = 768,\; D = 768$)",
        color=TEXT,
        fontsize=FONT_SIZES["equation"] - 7,
        ha="center",
        va="center",
    )

    return fig


def main() -> None:
    parser = argparse.ArgumentParser(description="Render ViT patch embedding diagram.")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("patch_embedding.png"),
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
