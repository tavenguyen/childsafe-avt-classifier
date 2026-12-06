"""Render a 3Blue1Brown-styled diagram comparing Offline Training vs Online Inference phases."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import matplotlib.patches as patches
import matplotlib.pyplot as plt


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


def _draw_box(
    ax: plt.Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    body: str,
    edge_col: str,
    face_col: str = "#0E1117",
    title_col: str | None = None,
) -> None:
    ax.add_patch(
        patches.FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.005,rounding_size=0.012",
            facecolor=face_col,
            edgecolor=edge_col,
            linewidth=1.25,
        )
    )
    ax.text(x + w / 2, y + h - 0.032, title, ha="center", va="center", fontsize=9.4, fontweight="bold", color=title_col or edge_col)
    ax.text(x + w / 2, y + h / 2 - 0.022, body, ha="center", va="center", fontsize=8.2, color=PALETTE.text, linespacing=1.4)


def draw_fig16_training_vs_inference() -> Path:
    """Draw 2-row comparison of Offline Training Phase vs Online Inference Phase."""
    fig, ax = plt.subplots(figsize=(14.2, 7.4), dpi=300)
    ax.set_xlim(0.0, 1.0)
    ax.set_ylim(0.0, 1.0)
    ax.axis("off")

    fig.text(
        0.5,
        0.955,
        "Hai giai đoạn vận hành: Huấn luyện (Offline) vs Suy luận Thực tế (Online)",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.903,
        "Khác nhau về nguồn dữ liệu thô, nơi lưu trữ trung gian (Ổ đĩa vs RAM) và trạng thái cập nhật trọng số",
        ha="center",
        va="top",
        fontsize=10.5,
        fontweight="normal",
        color=PALETTE.blue,
    )

    # --- ROW 1: TRAINING PHASE (OFFLINE) ---
    ax.add_patch(
        patches.FancyBboxPatch((0.03, 0.525), 0.94, 0.32, boxstyle="round,pad=0.006,rounding_size=0.014", facecolor="#070B12", edgecolor=PALETTE.blue, linewidth=1.2, linestyle="--")
    )
    ax.text(0.045, 0.818, "1. GIAI ĐOẠN HUẤN LUYỆN (Training Phase — Offline trên Colab / Kaggle)", ha="left", va="center", fontsize=10.5, fontweight="bold", color=PALETTE.blue)

    y1, h1 = 0.56, 0.21
    boxes_r1 = [
        (0.045, 0.19, "Nguồn: Tập dữ liệu", "File $.mp4$ trên Drive/Server\n(XD-Violence, Elsagate,\nPornography-2k)", PALETTE.yellow, PALETTE.panel),
        (0.280, 0.20, "Bước 1: Frozen Backbones", "VideoMAE, CLIP, AST\n(Chạy $1$ lần duy nhất,\nKHÔNG cập nhật trọng số)", PALETTE.muted, PALETTE.panel),
        (0.525, 0.18, "Lưu trung gian ra Đĩa", "Nén thành tensor đặc trưng\n($.pt$ hoặc $.npy$)\nkèm nhãn của tập dữ liệu", PALETTE.blue, "#0B222B"),
        (0.750, 0.205, "Bước 2: Train Fusion + MIL", "Cross-Modal Attention\n$+$ Causal Temporal $+$ MIL Head\n(Cập nhật trọng số)", PALETTE.teal, "#0B241E"),
    ]
    for bx, bw, btitle, bbody, bcol, bface in boxes_r1:
        _draw_box(ax, bx, y1, bw, h1, btitle, bbody, bcol, face_col=bface)

    for ax0, ax1 in [(0.240, 0.275), (0.485, 0.520), (0.710, 0.745)]:
        ax.add_patch(patches.FancyArrowPatch((ax0, y1 + h1 / 2), (ax1, y1 + h1 / 2), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.blue, linewidth=1.4))

    # --- ROW 2: INFERENCE PHASE (ONLINE) ---
    ax.add_patch(
        patches.FancyBboxPatch((0.03, 0.145), 0.94, 0.32, boxstyle="round,pad=0.006,rounding_size=0.014", facecolor="#07120F", edgecolor=PALETTE.teal, linewidth=1.2, linestyle="-")
    )
    ax.text(0.045, 0.438, "2. GIAI ĐOẠN SUY LUẬN THỰC TẾ (Inference Phase — Online trên Extension + Backend API)", ha="left", va="center", fontsize=10.5, fontweight="bold", color=PALETTE.teal)

    y2, h2 = 0.18, 0.21
    boxes_r2 = [
        (0.045, 0.19, "Nguồn: YouTube / Web", "Web Extension cắt buffer $W$ giây\nGửi trước con trỏ phát $5\\text{–}10\\text{s}$\n(Khi trẻ đang xem video)", PALETTE.orange, PALETTE.panel),
        (0.280, 0.20, "1. Giải mã trên RAM", "Không lưu file ra ổ đĩa\nẢnh $16 \\times 3 \\times 224 \\times 224$\n$+$ Sóng âm $16\\text{ kHz}$", PALETTE.blue, "#0B222B"),
        (0.525, 0.20, "2. Xuyên suốt toàn mạng", "Frozen Backbones $\\rightarrow$ Trained\nFusion (khóa cứng toàn bộ)\n$\\rightarrow$ Xác suất $3$ nhãn rủi ro", PALETTE.teal, "#0B241E"),
        (0.770, 0.185, "3. Phản hồi JSON", "Extension nhận kết quả\nĐưa vào hàng đợi kích hoạt\nHard Block / Blur / Beep", PALETTE.red, "#2B1111"),
    ]
    for bx, bw, btitle, bbody, bcol, bface in boxes_r2:
        _draw_box(ax, bx, y2, bw, h2, btitle, bbody, bcol, face_col=bface)

    for ax0, ax1 in [(0.240, 0.275), (0.485, 0.520), (0.730, 0.765)]:
        ax.add_patch(patches.FancyArrowPatch((ax0, y2 + h2 / 2), (ax1, y2 + h2 / 2), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.teal, linewidth=1.4))

    # Bottom Callout
    ax.add_patch(
        patches.FancyBboxPatch((0.03, 0.028), 0.94, 0.072, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor=PALETTE.panel, edgecolor=PALETTE.yellow, linewidth=1.1)
    )
    ax.text(
        0.50,
        0.064,
        "Điểm khác biệt cốt lõi:   Training tách $2$ bước qua ổ đĩa ($.pt/.npy$) để train nhanh   |   Inference chạy thẳng trên RAM trong vài trăm mili-giây",
        ha="center",
        va="center",
        fontsize=9.1,
        color=PALETTE.text,
    )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / "fig16_training_vs_inference_phases.png"
    fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.22, facecolor=PALETTE.bg)
    plt.close(fig)
    return out_path


def main() -> None:
    """Generate Training vs Inference phases diagram."""
    configure_matplotlib()
    out_path = draw_fig16_training_vs_inference()
    print(f"Generated: {out_path}")


if __name__ == "__main__":
    main()
