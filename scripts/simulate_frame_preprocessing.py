"""Simulate 224x224 frame preprocessing and ViT 16x16 patch tokenization on a real video frame."""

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
    grid: str = "#272D42"
    text: str = "#EAECEF"
    muted: str = "#888888"
    blue: str = "#58C4DD"
    yellow: str = "#F4D03F"
    green: str = "#5CD0B3"
    red: str = "#FC6255"
    orange: str = "#FF862F"


PALETTE = Palette()
ASSETS_DIR = Path(__file__).resolve().parent.parent / "docs" / "concepts" / "architecture" / "assets"
SAMPLE_IMAGE_PATH = ASSETS_DIR / "sample_frame_raw.jpg"

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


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


def resize_short_side(image: Image.Image, short_side: int = 256) -> Image.Image:
    """Resize image preserving aspect ratio so the shorter edge equals short_side."""
    w, h = image.size
    if h <= w:
        new_h = short_side
        new_w = round(w * (short_side / h))
    else:
        new_w = short_side
        new_h = round(h * (short_side / w))
    return image.resize((new_w, new_h), Image.Resampling.BICUBIC)


def center_crop(image: Image.Image, size: int = 224) -> tuple[Image.Image, tuple[int, int, int, int]]:
    """Center-crop a square region of (size x size) and return crop box (left, top, right, bottom)."""
    w, h = image.size
    left = (w - size) // 2
    top = (h - size) // 2
    right = left + size
    bottom = top + size
    return image.crop((left, top, right, bottom)), (left, top, right, bottom)


def normalize_image(cropped: Image.Image) -> np.ndarray:
    """Convert uint8 RGB [0, 255] image to float32 normalized tensor (H, W, 3)."""
    arr = np.asarray(cropped, dtype=np.float32) / 255.0
    return (arr - IMAGENET_MEAN) / IMAGENET_STD


def _save_figure(fig: plt.Figure, filename: str) -> Path:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = ASSETS_DIR / filename
    fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.25, facecolor=PALETTE.bg)
    plt.close(fig)
    return out_path


def draw_fig4_preprocessing_pipeline(raw_img: Image.Image) -> Path:
    """Visualize the 3-step normalization pipeline from raw stream to 224x224 tensor (3B1B style)."""
    resized_img = resize_short_side(raw_img, short_side=256)
    cropped_img, (left, top, right, bottom) = center_crop(resized_img, size=224)
    norm_arr = normalize_image(cropped_img)

    fig = plt.figure(figsize=(13.5, 6.4), dpi=300)
    fig.text(
        0.5,
        0.95,
        "Mô phỏng quy trình chuẩn hóa khung hình YouTube về đầu vào $224 \\times 224$",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.90,
        f"Ảnh mẫu gốc (${raw_img.width}\\times{raw_img.height}$)  $\\rightarrow$  Resize cạnh ngắn $256\\text{{px}}$ (${resized_img.width}\\times{resized_img.height}$)  $\\rightarrow$  Center Crop ($224\\times224$)  $\\rightarrow$  Normalize",
        ha="center",
        va="top",
        fontsize=10.5,
        fontweight="normal",
        color=PALETTE.blue,
    )

    ax1 = fig.add_axes([0.04, 0.22, 0.27, 0.56])
    ax2 = fig.add_axes([0.365, 0.22, 0.27, 0.56])
    ax3 = fig.add_axes([0.69, 0.22, 0.27, 0.56])

    # Step 1: Raw / Low-bitrate stream selection
    ax1.imshow(raw_img)
    ax1.set_title("Bước 1: Chọn stream thấp (360p/480p)", fontsize=10.8, fontweight="bold", color=PALETTE.yellow, pad=10)
    ax1.set_xticks([])
    ax1.set_yticks([])
    for spine in ax1.spines.values():
        spine.set_edgecolor(PALETTE.grid)
        spine.set_linewidth(1.2)
    ax1.text(
        0.5,
        -0.10,
        f"Khung hình gốc: ${raw_img.width}\\times{raw_img.height}\\text{{ px}}$\nƯu tiên $360\\text{{p}}/480\\text{{p}}$ thay $1080\\text{{p}}$ để tải & decode nhanh",
        transform=ax1.transAxes,
        ha="center",
        va="top",
        fontsize=8.8,
        color=PALETTE.muted,
        linespacing=1.4,
    )

    # Step 2: Resize short=256 + Center Crop 224x224 overlay
    ax2.imshow(resized_img)
    if left > 0:
        ax2.add_patch(patches.Rectangle((0, 0), left, resized_img.height, facecolor="#000000", alpha=0.58, linewidth=0))
        ax2.add_patch(
            patches.Rectangle(
                (right, 0),
                resized_img.width - right,
                resized_img.height,
                facecolor="#000000",
                alpha=0.58,
                linewidth=0,
            )
        )
    if top > 0:
        ax2.add_patch(patches.Rectangle((0, 0), resized_img.width, top, facecolor="#000000", alpha=0.58, linewidth=0))
        ax2.add_patch(
            patches.Rectangle(
                (0, bottom),
                resized_img.width,
                resized_img.height - bottom,
                facecolor="#000000",
                alpha=0.58,
                linewidth=0,
            )
        )
    ax2.add_patch(
        patches.Rectangle((left, top), 224, 224, fill=False, edgecolor=PALETTE.yellow, linewidth=1.8, linestyle="-")
    )
    ax2.set_title("Bước 2: Resize $256\\text{px}$ & Center Crop", fontsize=10.8, fontweight="bold", color=PALETTE.green, pad=10)
    ax2.set_xticks([])
    ax2.set_yticks([])
    for spine in ax2.spines.values():
        spine.set_edgecolor(PALETTE.green)
        spine.set_linewidth(1.2)
    ax2.text(
        0.5,
        -0.10,
        f"Cạnh ngắn $= 256\\text{{px}}$ (${resized_img.width}\\times{resized_img.height}$)\nCắt vùng trung tâm $224\\times224$ (viền vàng)",
        transform=ax2.transAxes,
        ha="center",
        va="top",
        fontsize=8.8,
        color=PALETTE.muted,
        linespacing=1.4,
    )

    # Step 3: Cropped 224x224 + Normalize stats
    ax3.imshow(cropped_img)
    ax3.set_title("Bước 3: Normalize $\\rightarrow$ Tensor đầu vào", fontsize=10.8, fontweight="bold", color=PALETTE.blue, pad=10)
    ax3.set_xticks([])
    ax3.set_yticks([])
    for spine in ax3.spines.values():
        spine.set_edgecolor(PALETTE.blue)
        spine.set_linewidth(1.3)
    ax3.text(
        0.5,
        -0.10,
        f"Pixel $[0, 255] \\rightarrow [{norm_arr.min():.2f}, +{norm_arr.max():.2f}]$\nGhép $16$ frames $\\rightarrow$ Tensor $(3, 16, 224, 224)$",
        transform=ax3.transAxes,
        ha="center",
        va="top",
        fontsize=8.8,
        color=PALETTE.text,
        linespacing=1.4,
    )

    # Projection lines from Center Crop box in Step 2 to Step 3
    for (crop_xy, dst_xy) in [((right, top), (0, 0)), ((right, bottom), (0, 224))]:
        fig.add_artist(
            patches.ConnectionPatch(
                xyA=crop_xy,
                coordsA=ax2.transData,
                xyB=dst_xy,
                coordsB=ax3.transData,
                linestyle="--",
                color=PALETTE.yellow,
                linewidth=1.1,
                alpha=0.7,
            )
        )

    # Connecting arrow between Step 1 and Step 2
    fig.add_artist(
        patches.FancyArrowPatch(
            (0.318, 0.50),
            (0.358, 0.50),
            transform=fig.transFigure,
            arrowstyle="-|>,head_length=5.5,head_width=3.5",
            color=PALETTE.blue,
            lw=1.8,
        )
    )

    return _save_figure(fig, "fig4_preprocessing_224x224_pipeline.png")


def draw_fig5_vit_patch_tokenization(raw_img: Image.Image) -> Path:
    """Visualize how a 224x224 frame is split into 14x14 patches of 16x16 px = 196 tokens (3B1B style)."""
    resized_img = resize_short_side(raw_img, short_side=256)
    cropped_img, _ = center_crop(resized_img, size=224)

    fig = plt.figure(figsize=(13.6, 6.9), dpi=300)
    fig.text(
        0.5,
        0.955,
        "Cách Vision Transformer (ViT) chia ảnh $224 \\times 224$ thành $196$ Token không gian",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.903,
        "Mỗi ô vuông (patch) kích thước $16 \\times 16$ px  →  $(224/16) \\times (224/16) = 14 \\times 14 = 196$ vị trí Positional Embedding cố định",
        ha="center",
        va="top",
        fontsize=10.8,
        fontweight="normal",
        color=PALETTE.blue,
    )

    # Left axis: 224x224 image with subtle white 14x14 grid overlay
    ax_img = fig.add_axes([0.055, 0.16, 0.355, 0.65])
    ax_img.imshow(cropped_img)
    ax_img.set_title("Ảnh chuẩn hóa $224 \\times 224$ chia lưới $14 \\times 14$", fontsize=11, fontweight="bold", color=PALETTE.yellow, pad=10)

    for pos in range(0, 225, 16):
        ax_img.axhline(pos - 0.5, color="#FFFFFF", linewidth=0.8, alpha=0.35)
        ax_img.axvline(pos - 0.5, color="#FFFFFF", linewidth=0.8, alpha=0.35)

    # Highlight Patch 1 (0,0) and Patch 90 (row=6, col=5)
    p1_rect = patches.Rectangle((-0.5, -0.5), 16, 16, fill=False, edgecolor=PALETTE.yellow, linewidth=1.8)
    p2_rect = patches.Rectangle((5 * 16 - 0.5, 6 * 16 - 0.5), 16, 16, fill=False, edgecolor=PALETTE.green, linewidth=1.8)
    ax_img.add_patch(p1_rect)
    ax_img.add_patch(p2_rect)
    ax_img.text(8, 8, "$1$", ha="center", va="center", fontsize=8.5, fontweight="bold", color=PALETTE.yellow)
    ax_img.text(5 * 16 + 8, 6 * 16 + 8, "$90$", ha="center", va="center", fontsize=7.8, fontweight="bold", color=PALETTE.green)

    # Remove traditional ticks; place clean LaTeX 0 and 224 labels at endpoints
    ax_img.set_xticks([])
    ax_img.set_yticks([])
    ax_img.text(-4, -3, "$0$", ha="right", va="bottom", fontsize=9.5, color=PALETTE.muted)
    ax_img.text(-4, 223, "$224$", ha="right", va="center", fontsize=9.5, color=PALETTE.muted)
    ax_img.text(223, 228, "$224$", ha="center", va="top", fontsize=9.5, color=PALETTE.muted)
    for spine in ax_img.spines.values():
        spine.set_edgecolor(PALETTE.blue)
        spine.set_linewidth(1.3)

    # Right axis: Visual flow -> Patch extraction -> Column Vector 768x1 -> Token Sequence -> Callout
    ax_seq = fig.add_axes([0.45, 0.08, 0.52, 0.75])
    ax_seq.set_xlim(0.0, 1.0)
    ax_seq.set_ylim(0.0, 1.0)
    ax_seq.axis("off")

    # Box 1: 1 Patch + Column Vector 768x1 representation
    b1_x, b1_y, b1_w, b1_h = 0.04, 0.65, 0.42, 0.24
    ax_seq.add_patch(
        patches.FancyBboxPatch(
            (b1_x, b1_y),
            b1_w,
            b1_h,
            boxstyle="round,pad=0.008,rounding_size=0.015",
            facecolor=PALETTE.panel,
            edgecolor=PALETTE.yellow,
            linewidth=1.3,
        )
    )
    ax_seq.text(b1_x + 0.145, b1_y + 0.195, "1 Patch $= 16 \\times 16 \\times 3$", ha="center", va="center", fontsize=10.5, fontweight="bold", color=PALETTE.yellow)
    ax_seq.text(
        b1_x + 0.145,
        b1_y + 0.095,
        "Flatten $\\rightarrow$ Vector $768 \\times 1$\nLinear Projection $\\rightarrow$ Token",
        ha="center",
        va="center",
        fontsize=8.8,
        color=PALETTE.text,
        linespacing=1.5,
    )

    # Draw visual column vector (stacked mini-cells) inside right side of Box 1
    vec_x = b1_x + 0.345
    vec_w = 0.026
    vec_h = 0.018
    vec_colors = [PALETTE.yellow, "#E5B93A", PALETTE.blue, "#429BB0", PALETTE.green, "#46A08A", PALETTE.blue, PALETTE.yellow]
    for k, col in enumerate(vec_colors):
        vy = b1_y + 0.19 - k * (vec_h + 0.003)
        ax_seq.add_patch(
            patches.Rectangle((vec_x, vy), vec_w, vec_h, facecolor=col, edgecolor=PALETTE.bg, linewidth=0.5, alpha=0.9)
        )
    ax_seq.text(vec_x + vec_w / 2, b1_y + 0.018, "$\\mathbb{R}^{768}$", ha="center", va="center", fontsize=8.0, color=PALETTE.yellow)

    # Projection lines from Patch 1 on image to Box 1
    for (img_xy, box_xy) in [((15.5, -0.5), (b1_x, b1_y + b1_h)), ((15.5, 15.5), (b1_x, b1_y))]:
        con = patches.ConnectionPatch(
            xyA=img_xy,
            coordsA=ax_img.transData,
            xyB=box_xy,
            coordsB=ax_seq.transData,
            linestyle="--",
            color=PALETTE.yellow,
            linewidth=1.1,
            alpha=0.7,
        )
        fig.add_artist(con)

    # Arrow from Box 1 to Box 2
    ax_seq.add_patch(
        patches.FancyArrowPatch(
            (b1_x + b1_w + 0.012, b1_y + b1_h / 2),
            (0.555, b1_y + b1_h / 2),
            arrowstyle="-|>,head_length=5.5,head_width=3.2",
            color=PALETTE.blue,
            linewidth=1.6,
        )
    )

    # Box 2: 196 Tokens + Positional Embedding
    b2_x, b2_y, b2_w, b2_h = 0.565, 0.65, 0.40, 0.24
    ax_seq.add_patch(
        patches.FancyBboxPatch(
            (b2_x, b2_y),
            b2_w,
            b2_h,
            boxstyle="round,pad=0.008,rounding_size=0.015",
            facecolor=PALETTE.panel,
            edgecolor=PALETTE.green,
            linewidth=1.3,
        )
    )
    ax_seq.text(b2_x + b2_w / 2, b2_y + 0.195, "Chuỗi $196$ Tokens + Pos Embed", ha="center", va="center", fontsize=10.3, fontweight="bold", color=PALETTE.green)
    ax_seq.text(
        b2_x + b2_w / 2,
        b2_y + 0.095,
        "Positional Embedding cố định cho $196$ ô\nẢnh 1080p $\\rightarrow > 8.100$ tokens (vượt bảng vị trí)",
        ha="center",
        va="center",
        fontsize=8.6,
        color=PALETTE.text,
        linespacing=1.5,
    )

    # Flow arrow connecting Box 2 down to the token sequence row
    ax_seq.add_patch(
        patches.FancyArrowPatch(
            (b2_x + b2_w / 2, b2_y - 0.01),
            (0.08, 0.475),
            connectionstyle="angle,angleA=-90,angleB=0,rad=8",
            arrowstyle="-|>,head_length=5,head_width=3",
            color=PALETTE.green,
            linewidth=1.3,
            alpha=0.85,
        )
    )

    # Token sequence row
    ax_seq.text(0.11, 0.515, "Chuỗi token đầu vào Transformer (trái $\\rightarrow$ phải, trên $\\rightarrow$ dưới):", fontsize=9.3, fontweight="bold", color=PALETTE.text)

    token_labels = ["1", "2", "3", "...", "90", "...", "195", "196"]
    token_colors = [PALETTE.yellow, PALETTE.blue, PALETTE.blue, PALETTE.muted, PALETTE.green, PALETTE.muted, PALETTE.blue, PALETTE.blue]
    xs = np.linspace(0.08, 0.92, len(token_labels))

    for x, lbl, col in zip(xs, token_labels, token_colors):
        if lbl == "...":
            ax_seq.text(x, 0.38, "$\\dots$", ha="center", va="center", fontsize=14, color=PALETTE.muted)
            ax_seq.text(x, 0.225, "$\\dots$", ha="center", va="center", fontsize=12, color=PALETTE.muted)
            continue

        ax_seq.add_patch(
            patches.FancyBboxPatch(
                (x - 0.04, 0.325),
                0.08,
                0.11,
                boxstyle="round,pad=0.003,rounding_size=0.01",
                facecolor=PALETTE.panel,
                edgecolor=col,
                linewidth=1.3,
            )
        )
        ax_seq.text(x, 0.38, f"$P_{{{lbl}}}$", ha="center", va="center", fontsize=10.5, fontweight="bold", color=col)
        ax_seq.text(x, 0.285, "$+$", ha="center", va="center", fontsize=9.5, color=PALETTE.muted)
        ax_seq.add_patch(
            patches.FancyBboxPatch(
                (x - 0.04, 0.175),
                0.08,
                0.08,
                boxstyle="round,pad=0.002,rounding_size=0.008",
                facecolor="#131722",
                edgecolor=PALETTE.grid,
                linewidth=1.0,
            )
        )
        ax_seq.text(x, 0.215, f"$E_{{{lbl}}}$", ha="center", va="center", fontsize=9.2, color=PALETTE.muted)

    # Bottom Callout Box for O(L^2) complexity
    ax_seq.add_patch(
        patches.FancyBboxPatch(
            (0.04, 0.025),
            0.925,
            0.09,
            boxstyle="round,pad=0.006,rounding_size=0.012",
            facecolor="#2B1111",
            edgecolor=PALETTE.red,
            linewidth=1.2,
        )
    )
    ax_seq.text(
        0.502,
        0.07,
        "Chi phí Self-Attention tỷ lệ $\\mathcal{O}(L^2)$: $196$ tokens/frame ($224\\times224$) so với $>8.100$ tokens/frame (1080p) $\\rightarrow$ gấp $\\sim 1.681$ lần!",
        ha="center",
        va="center",
        fontsize=8.9,
        color=PALETTE.red,
    )

    return _save_figure(fig, "fig5_vit_patch_tokenization.png")


def main() -> None:
    """Run preprocessing simulation and export figures."""
    if not SAMPLE_IMAGE_PATH.exists():
        raise FileNotFoundError(f"Sample image not found at {SAMPLE_IMAGE_PATH}")
    configure_matplotlib()
    raw_img = Image.open(SAMPLE_IMAGE_PATH).convert("RGB")
    p4 = draw_fig4_preprocessing_pipeline(raw_img)
    p5 = draw_fig5_vit_patch_tokenization(raw_img)
    print(f"Generated: {p4}")
    print(f"Generated: {p5}")


if __name__ == "__main__":
    main()
