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
    """3Blue1Brown-inspired high-contrast dark palette."""

    bg: str = "#0F111A"
    panel: str = "#171B29"
    grid: str = "#272D42"
    text: str = "#EAECEF"
    muted: str = "#8A93A6"
    blue: str = "#58C4DD"
    yellow: str = "#F4D03F"
    green: str = "#83C167"
    red: str = "#FC6255"
    orange: str = "#FF862F"


PALETTE = Palette()
ASSETS_DIR = Path(__file__).resolve().parent.parent / "docs" / "concepts" / "architecture" / "assets"
SAMPLE_IMAGE_PATH = ASSETS_DIR / "sample_frame_raw.jpg"

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def configure_matplotlib() -> None:
    """Apply consistent typography and dark-theme defaults."""
    plt.rcParams.update(
        {
            "font.sans-serif": ["Segoe UI", "DejaVu Sans", "Arial"],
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
    """Visualize the 3-step normalization pipeline from raw stream to 224x224 tensor."""
    resized_img = resize_short_side(raw_img, short_side=256)
    cropped_img, (left, top, right, bottom) = center_crop(resized_img, size=224)
    norm_arr = normalize_image(cropped_img)

    fig = plt.figure(figsize=(13.5, 6.4), dpi=300)
    fig.text(
        0.5,
        0.95,
        "Mô phỏng quy trình chuẩn hóa khung hình YouTube về đầu vào 224 × 224",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.90,
        f"Ảnh mẫu gốc ({raw_img.width}×{raw_img.height})  →  Resize cạnh ngắn 256px ({resized_img.width}×{resized_img.height})  →  Center Crop (224×224)  →  Normalize",
        ha="center",
        va="top",
        fontsize=10.5,
        color=PALETTE.blue,
    )

    # 3 image axes + 1 arrow overlay
    ax1 = fig.add_axes([0.04, 0.22, 0.27, 0.56])
    ax2 = fig.add_axes([0.365, 0.22, 0.27, 0.56])
    ax3 = fig.add_axes([0.69, 0.22, 0.27, 0.56])

    # Step 1: Raw / Low-bitrate stream selection
    ax1.imshow(raw_img)
    ax1.set_title("Bước 1: Chọn stream thấp (360p/480p)", fontsize=11, fontweight="bold", color=PALETTE.yellow, pad=10)
    ax1.set_xticks([])
    ax1.set_yticks([])
    for spine in ax1.spines.values():
        spine.set_edgecolor(PALETTE.grid)
        spine.set_linewidth(1.5)
    ax1.text(
        0.5,
        -0.10,
        f"Khung hình gốc: {raw_img.width}×{raw_img.height} px\nƯu tiên 360p/480p thay 1080p để tải & decode nhanh",
        transform=ax1.transAxes,
        ha="center",
        va="top",
        fontsize=8.8,
        color=PALETTE.muted,
        linespacing=1.4,
    )

    # Step 2: Resize short=256 + Center Crop 224x224 overlay
    ax2.imshow(resized_img)
    # Darken cropped-out left/right margins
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
        patches.Rectangle((left, top), 224, 224, fill=False, edgecolor=PALETTE.yellow, linewidth=2.2, linestyle="-")
    )
    ax2.set_title("Bước 2: Resize 256px & Center Crop", fontsize=11, fontweight="bold", color=PALETTE.green, pad=10)
    ax2.set_xticks([])
    ax2.set_yticks([])
    for spine in ax2.spines.values():
        spine.set_edgecolor(PALETTE.green)
        spine.set_linewidth(1.5)
    ax2.text(
        0.5,
        -0.10,
        f"Cạnh ngắn = 256px ({resized_img.width}×{resized_img.height})\nCắt vùng trung tâm 224×224 (viền vàng)",
        transform=ax2.transAxes,
        ha="center",
        va="top",
        fontsize=8.8,
        color=PALETTE.muted,
        linespacing=1.4,
    )

    # Step 3: Cropped 224x224 + Normalize stats
    ax3.imshow(cropped_img)
    ax3.set_title("Bước 3: Normalize → Tensor đầu vào", fontsize=11, fontweight="bold", color=PALETTE.blue, pad=10)
    ax3.set_xticks([])
    ax3.set_yticks([])
    for spine in ax3.spines.values():
        spine.set_edgecolor(PALETTE.blue)
        spine.set_linewidth(1.8)
    ax3.text(
        0.5,
        -0.10,
        f"Pixel [0, 255] → [{norm_arr.min():.2f}, +{norm_arr.max():.2f}]\nGhép 16 frames → Tensor (3, 16, 224, 224)",
        transform=ax3.transAxes,
        ha="center",
        va="top",
        fontsize=8.8,
        color=PALETTE.text,
        linespacing=1.4,
    )

    # Connecting arrows between steps
    arrow_style = dict(arrowstyle="-|>,head_length=6,head_width=4", color=PALETTE.blue, lw=2.0)
    fig.add_artist(patches.FancyArrowPatch((0.318, 0.50), (0.358, 0.50), transform=fig.transFigure, **arrow_style))
    fig.add_artist(patches.FancyArrowPatch((0.643, 0.50), (0.683, 0.50), transform=fig.transFigure, **arrow_style))

    return _save_figure(fig, "fig4_preprocessing_224x224_pipeline.png")


def draw_fig5_vit_patch_tokenization(raw_img: Image.Image) -> Path:
    """Visualize how a 224x224 frame is split into 14x14 patches of 16x16 px = 196 tokens."""
    resized_img = resize_short_side(raw_img, short_side=256)
    cropped_img, _ = center_crop(resized_img, size=224)

    fig = plt.figure(figsize=(13.2, 6.6), dpi=300)
    fig.text(
        0.5,
        0.95,
        "Cách Vision Transformer (ViT) chia ảnh 224 × 224 thành 196 Token không gian",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.90,
        "Mỗi ô vuông (patch) kích thước 16 × 16 pixel  →  (224 / 16) × (224 / 16) = 14 × 14 = 196 vị trí Positional Embedding cố định",
        ha="center",
        va="top",
        fontsize=10.5,
        color=PALETTE.blue,
    )

    # Left axis: 224x224 image with 14x14 grid overlay
    ax_img = fig.add_axes([0.06, 0.16, 0.36, 0.65])
    ax_img.imshow(cropped_img)
    ax_img.set_title("Ảnh chuẩn hóa 224 × 224 chia lưới 14 × 14", fontsize=11, fontweight="bold", color=PALETTE.yellow, pad=10)

    # Draw 14x14 grid lines every 16 pixels
    for pos in range(0, 225, 16):
        ax_img.axhline(pos - 0.5, color=PALETTE.blue, linewidth=0.8, alpha=0.75)
        ax_img.axvline(pos - 0.5, color=PALETTE.blue, linewidth=0.8, alpha=0.75)

    # Highlight two example patches: patch (0,0) -> token #1 and patch (6,5) -> token #(6*14+5+1)=90
    p1_rect = patches.Rectangle((-0.5, -0.5), 16, 16, fill=False, edgecolor=PALETTE.yellow, linewidth=2.2)
    p2_rect = patches.Rectangle((5 * 16 - 0.5, 6 * 16 - 0.5), 16, 16, fill=False, edgecolor=PALETTE.green, linewidth=2.2)
    ax_img.add_patch(p1_rect)
    ax_img.add_patch(p2_rect)
    ax_img.text(8, 8, "1", ha="center", va="center", fontsize=7.5, fontweight="bold", color=PALETTE.yellow)
    ax_img.text(5 * 16 + 8, 6 * 16 + 8, "90", ha="center", va="center", fontsize=7.0, fontweight="bold", color=PALETTE.green)

    ax_img.set_xticks([0, 64, 128, 192, 224])
    ax_img.set_yticks([0, 64, 128, 192, 224])
    ax_img.tick_params(colors=PALETTE.muted, labelsize=8)
    for spine in ax_img.spines.values():
        spine.set_edgecolor(PALETTE.blue)
        spine.set_linewidth(1.5)

    # Right axis: conceptual diagram of Flatten -> Linear Projection -> 196 Token Sequence + Pos Embed
    ax_seq = fig.add_axes([0.46, 0.14, 0.50, 0.68])
    ax_seq.set_xlim(0.0, 1.0)
    ax_seq.set_ylim(0.0, 1.0)
    ax_seq.axis("off")

    # Zoomed sample patch box (top left of right panel)
    ax_seq.add_patch(
        patches.FancyBboxPatch(
            (0.04, 0.64),
            0.34,
            0.26,
            boxstyle="round,pad=0.015,rounding_size=0.02",
            facecolor=PALETTE.panel,
            edgecolor=PALETTE.yellow,
            linewidth=1.5,
        )
    )
    ax_seq.text(0.21, 0.84, "1 Patch = 16 × 16 × 3", ha="center", va="center", fontsize=10.2, fontweight="bold", color=PALETTE.yellow)
    ax_seq.text(
        0.21,
        0.73,
        "Flatten → Vector 768 chiều\nLinear Projection → Token Embedding",
        ha="center",
        va="center",
        fontsize=8.8,
        color=PALETTE.text,
        linespacing=1.45,
    )

    # Arrow from patch box to token sequence
    ax_seq.add_patch(
        patches.FancyArrowPatch(
            (0.40, 0.77),
            (0.54, 0.77),
            arrowstyle="-|>,head_length=6,head_width=3.5",
            color=PALETTE.blue,
            linewidth=2.0,
        )
    )

    # Box explaining 196 tokens + Positional Embedding
    ax_seq.add_patch(
        patches.FancyBboxPatch(
            (0.55, 0.64),
            0.42,
            0.26,
            boxstyle="round,pad=0.015,rounding_size=0.02",
            facecolor=PALETTE.panel,
            edgecolor=PALETTE.green,
            linewidth=1.5,
        )
    )
    ax_seq.text(0.76, 0.84, "Chuỗi 196 Tokens + Pos Embed", ha="center", va="center", fontsize=10.2, fontweight="bold", color=PALETTE.green)
    ax_seq.text(
        0.76,
        0.73,
        "Positional Embedding cố định cho 196 ô\nNếu đưa ảnh 1080p → >8.100 tokens (lệch bảng)",
        ha="center",
        va="center",
        fontsize=8.6,
        color=PALETTE.text,
        linespacing=1.45,
    )

    # Sequence of flattened tokens at bottom of right panel
    ax_seq.text(0.04, 0.50, "Chuỗi token đầu vào Transformer (theo thứ tự từ trái sang phải, trên xuống dưới):", fontsize=9.5, fontweight="bold", color=PALETTE.text)

    token_labels = ["1", "2", "3", "...", "90", "...", "195", "196"]
    token_colors = [PALETTE.yellow, PALETTE.blue, PALETTE.blue, PALETTE.muted, PALETTE.green, PALETTE.muted, PALETTE.blue, PALETTE.blue]
    xs = np.linspace(0.08, 0.92, len(token_labels))

    for x, lbl, col in zip(xs, token_labels, token_colors):
        if lbl == "...":
            ax_seq.text(x, 0.36, "...", ha="center", va="center", fontsize=13, fontweight="bold", color=PALETTE.muted)
            ax_seq.text(x, 0.21, "...", ha="center", va="center", fontsize=11, color=PALETTE.muted)
            continue

        ax_seq.add_patch(
            patches.FancyBboxPatch(
                (x - 0.042, 0.30),
                0.084,
                0.12,
                boxstyle="round,pad=0.004,rounding_size=0.012",
                facecolor=PALETTE.panel,
                edgecolor=col,
                linewidth=1.6,
            )
        )
        ax_seq.text(x, 0.36, f"P{lbl}", ha="center", va="center", fontsize=9.0, fontweight="bold", color=col)
        ax_seq.text(x, 0.26, "+", ha="center", va="center", fontsize=9.0, color=PALETTE.muted)
        ax_seq.add_patch(
            patches.FancyBboxPatch(
                (x - 0.042, 0.14),
                0.084,
                0.09,
                boxstyle="round,pad=0.003,rounding_size=0.01",
                facecolor="#1D2233",
                edgecolor=PALETTE.grid,
                linewidth=1.1,
            )
        )
        ax_seq.text(x, 0.185, f"E{lbl}", ha="center", va="center", fontsize=8.2, color=PALETTE.muted)

    ax_seq.text(
        0.50,
        0.04,
        "Chi phí Self-Attention tỷ lệ O(L²): 196 tokens/frame (224×224) so với >8.100 tokens/frame (1080p) → gấp ~1.681 lần!",
        ha="center",
        va="center",
        fontsize=8.8,
        fontweight="bold",
        color=PALETTE.orange,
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
