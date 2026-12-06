"""Render a 3Blue1Brown-styled 3D visualization of the 16x3x224x224 video tensor."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import matplotlib.patches as patches
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image


@dataclass(frozen=True)
class Palette:
    """3Blue1Brown (Manim) high-contrast black-background palette."""

    bg: str = "#000000"
    panel: str = "#0E1117"
    text: str = "#EAECEF"
    muted: str = "#888888"
    blue: str = "#58C4DD"
    yellow: str = "#F4D03F"
    teal: str = "#5CD0B3"
    red: str = "#FC6255"
    green: str = "#83C167"


PALETTE = Palette()
ASSETS_DIR = Path(__file__).resolve().parent.parent / "docs" / "concepts" / "architecture" / "assets"
SAMPLE_IMAGE_PATH = ASSETS_DIR / "sample_frame_raw.jpg"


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


def prepare_224_rgb(path: Path, display_res: int = 64) -> np.ndarray:
    """Load, resize short=256, center-crop 224x224, and downsample for crisp 3D surface rendering."""
    img = Image.open(path).convert("RGB")
    w, h = img.size
    short = 256
    if h <= w:
        new_h, new_w = short, round(w * (short / h))
    else:
        new_w, new_h = short, round(h * (short / w))
    resized = img.resize((new_w, new_h), Image.Resampling.BICUBIC)
    left, top = (new_w - 224) // 2, (new_h - 224) // 2
    cropped = resized.crop((left, top, left + 224, top + 224))
    small = cropped.resize((display_res, display_res), Image.Resampling.BICUBIC)
    return np.asarray(small, dtype=np.float32) / 255.0


def _style_3d_axis(ax: plt.Axes) -> None:
    ax.set_facecolor(PALETTE.bg)
    ax.set_axis_off()


def _draw_plane_border(ax: plt.Axes, x0: float, x1: float, y0: float, y1: float, z: float, color: str, lw: float = 1.4) -> None:
    xs = [x0, x1, x1, x0, x0]
    ys = [y0, y0, y1, y1, y0]
    zs = [z, z, z, z, z]
    ax.plot(xs, ys, zs, color=color, linewidth=lw, zorder=10)


def draw_fig6_tensor_3d(rgb_small: np.ndarray) -> Path:
    """Create 2-panel 3D diagram explaining channel=3 (RGB) and 16x3x224x224 volume."""
    res = rgb_small.shape[0]
    y_grid, x_grid = np.meshgrid(np.linspace(0, 1, res), np.linspace(0, 1, res), indexing="ij")
    # Flip vertically so image top appears at top in 3D view
    rgb_disp = np.flipud(rgb_small)

    fig = plt.figure(figsize=(14.0, 7.4), dpi=300)
    fig.text(
        0.5,
        0.955,
        "Giải phẫu 4D Tensor: Ý nghĩa con số $3$ trong $16 \\times 3 \\times 224 \\times 224$",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.905,
        "Mỗi khung hình màu ($3 \\times 224 \\times 224$) gồm 3 lớp ma trận R–G–B xếp chồng  |  Gom $16$ khung hình tạo khối không gian–thời gian",
        ha="center",
        va="top",
        fontsize=10.5,
        fontweight="normal",
        color=PALETTE.blue,
    )

    # Panel 1 (Left): 1 RGB Frame = 3 x 224 x 224 (exploded 3D layers along depth)
    ax1 = fig.add_axes([0.02, 0.14, 0.45, 0.72], projection="3d")
    _style_3d_axis(ax1)
    ax1.view_init(elev=18, azim=-52)

    z_layers = [0.0, 1.0, 2.0]
    channel_specs = [
        (0, "Lớp 1: Red ($R$)", PALETTE.red),
        (1, "Lớp 2: Green ($G$)", PALETTE.green),
        (2, "Lớp 3: Blue ($B$)", PALETTE.blue),
    ]

    for ch_idx, label, col in channel_specs:
        z_val = z_layers[ch_idx]
        z_mat = np.full_like(x_grid, z_val)
        rgba = np.zeros((res, res, 4), dtype=np.float32)
        rgba[..., ch_idx] = rgb_disp[..., ch_idx]
        rgba[..., 3] = 0.92
        ax1.plot_surface(
            x_grid,
            z_mat,
            y_grid,
            facecolors=rgba,
            rstride=1,
            cstride=1,
            shade=False,
            antialiased=False,
        )
        ax1.plot([0, 1, 1, 0, 0], [z_val, z_val, z_val, z_val, z_val], [0, 0, 1, 1, 0], color=col, linewidth=1.4)

    # Labels placed cleanly in 2D overlay or outside 3D surface occlusion
    ax1.text2D(0.11, 0.725, "Lớp 1: Red ($R$)", transform=ax1.transAxes, color=PALETTE.red, fontsize=9.5, fontweight="bold", zorder=100)
    ax1.text2D(0.30, 0.795, "Lớp 2: Green ($G$)", transform=ax1.transAxes, color=PALETTE.green, fontsize=9.5, fontweight="bold", zorder=100)
    ax1.text2D(0.47, 0.855, "Lớp 3: Blue ($B$)", transform=ax1.transAxes, color=PALETTE.blue, fontsize=9.5, fontweight="bold", zorder=100)

    # Ray piercing through pixel (x=0.45, y=0.48) across all 3 RGB planes
    px, py = 0.45, 0.48
    ax1.plot([px, px], [-0.28, 2.25], [py, py], color=PALETTE.yellow, linestyle="--", linewidth=1.6, zorder=20)
    for z_val in z_layers:
        ax1.scatter([px], [z_val], [py], color=PALETTE.yellow, s=28, zorder=25)
    ax1.text2D(0.03, 0.38, "Pixel $(x, y)$\n$= (R, G, B)$", transform=ax1.transAxes, color=PALETTE.yellow, fontsize=8.8, fontweight="bold")

    # Dimension labels on front plane
    ax1.text(0.5, -0.05, -0.10, "$W = 224$", color=PALETTE.muted, fontsize=9.2, ha="center", va="top")
    ax1.text(-0.08, -0.05, 0.5, "$H = 224$", color=PALETTE.muted, fontsize=9.2, ha="right", va="center")
    ax1.set_xlim(-0.15, 1.45)
    ax1.set_ylim(-0.4, 2.4)
    ax1.set_zlim(-0.15, 1.15)
    ax1.set_title("1 Khung hình màu: $3 \\times 224 \\times 224$", fontsize=11.5, fontweight="bold", color=PALETTE.yellow, y=0.96)

    # Panel 2 (Right): 16 Frames stacked along Time axis = 16 x (3 x 224 x 224)
    ax2 = fig.add_axes([0.49, 0.14, 0.49, 0.72], projection="3d")
    _style_3d_axis(ax2)
    ax2.view_init(elev=18, azim=-50)

    n_frames = 16
    ts = np.linspace(0.0, 3.6, n_frames)

    for t_idx, t_val in enumerate(ts):
        if t_idx in (0, n_frames - 1):
            rgba = np.ones((res, res, 4), dtype=np.float32)
            rgba[..., :3] = rgb_disp
            rgba[..., 3] = 0.96
            ax2.plot_surface(
                x_grid,
                np.full_like(x_grid, t_val),
                y_grid,
                facecolors=rgba,
                rstride=1,
                cstride=1,
                shade=False,
                antialiased=False,
            )
            border_col = PALETTE.yellow if t_idx == 0 else PALETTE.teal
            ax2.plot([0, 1, 1, 0, 0], [t_val] * 5, [0, 0, 1, 1, 0], color=border_col, linewidth=1.8)
        else:
            # Translucent intermediate frame slices showing temporal volume
            rgba = np.zeros((res, res, 4), dtype=np.float32)
            rgba[..., 0] = 0.12
            rgba[..., 1] = 0.35
            rgba[..., 2] = 0.48
            rgba[..., 3] = 0.14
            ax2.plot_surface(
                x_grid,
                np.full_like(x_grid, t_val),
                y_grid,
                facecolors=rgba,
                rstride=8,
                cstride=8,
                shade=False,
            )
            ax2.plot([0, 1, 1, 0, 0], [t_val] * 5, [0, 0, 1, 1, 0], color=PALETTE.blue, linewidth=0.75, alpha=0.55)

    # Bounding volume edges connecting t=0 to t=15
    for cx, cz in [(0, 0), (1, 0), (1, 1), (0, 1)]:
        ax2.plot([cx, cx], [ts[0], ts[-1]], [cz, cz], color=PALETTE.blue, linestyle=":", linewidth=1.1, alpha=0.7)

    # Time axis arrow and labels
    ax2.plot([1.14, 1.14], [ts[0], ts[-1]], [0.0, 0.0], color=PALETTE.teal, linewidth=1.8)
    ax2.text(1.18, ts[0], 0.0, "$t = 0$", color=PALETTE.yellow, fontsize=9.0, ha="left", va="center")
    ax2.text(1.18, ts[-1], 0.0, "$t = 15$", color=PALETTE.teal, fontsize=9.0, ha="left", va="center")
    ax2.text(1.22, (ts[0] + ts[-1]) / 2, -0.06, "Trục thời gian: $N = 16$ khung hình", color=PALETTE.teal, fontsize=9.2, fontweight="bold", ha="left", va="top")

    ax2.text(0.5, -0.05, -0.10, "$W = 224$", color=PALETTE.muted, fontsize=9.2, ha="center", va="top")
    ax2.text(-0.08, -0.05, 0.5, "$H = 224$", color=PALETTE.muted, fontsize=9.2, ha="right", va="center")
    ax2.set_xlim(-0.15, 1.65)
    ax2.set_ylim(-0.2, 4.0)
    ax2.set_zlim(-0.15, 1.15)
    ax2.set_title("Khối Tensor cửa sổ: $16 \\times 3 \\times 224 \\times 224$", fontsize=11.5, fontweight="bold", color=PALETTE.teal, y=0.96)

    # Bottom Callout summarizing PyTorch / VideoMAE axis order
    ax_call = fig.add_axes([0.10, 0.03, 0.80, 0.075])
    ax_call.set_xlim(0, 10)
    ax_call.set_ylim(0, 1)
    ax_call.axis("off")
    ax_call.add_patch(
        patches.FancyBboxPatch(
            (0.05, 0.08),
            9.9,
            0.84,
            boxstyle="round,pad=0.02,rounding_size=0.15",
            facecolor=PALETTE.panel,
            edgecolor=PALETTE.blue,
            linewidth=1.2,
        )
    )
    ax_call.text(
        5.0,
        0.5,
        "4D Tensor $= (T, C, H, W) = (16, 3, 224, 224)$   |   VideoMAE hoán đổi trục kênh màu lên đầu: $(C, T, H, W) = (3, 16, 224, 224)$",
        ha="center",
        va="center",
        fontsize=9.8,
        color=PALETTE.text,
    )

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = ASSETS_DIR / "fig6_tensor_16x3x224x224_3d.png"
    fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.2, facecolor=PALETTE.bg)
    plt.close(fig)
    return out_path


def main() -> None:
    """Generate 3D tensor visualization."""
    if not SAMPLE_IMAGE_PATH.exists():
        raise FileNotFoundError(f"Sample image not found at {SAMPLE_IMAGE_PATH}")
    configure_matplotlib()
    rgb_small = prepare_224_rgb(SAMPLE_IMAGE_PATH, display_res=64)
    out_path = draw_fig6_tensor_3d(rgb_small)
    print(f"Generated: {out_path}")


if __name__ == "__main__":
    main()
