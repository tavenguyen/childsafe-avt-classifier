"""Render 3Blue1Brown-styled diagrams for Post-Backbone Visual Fusion and Causal Conv1D."""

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


def _save_figure(fig: plt.Figure, filename: str) -> Path:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / filename
    fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.22, facecolor=PALETTE.bg)
    plt.close(fig)
    return out_path


def _draw_vector_column(
    ax: plt.Axes,
    x_center: float,
    y_center: float,
    colors: list[str],
    height: float = 0.09,
    width: float = 0.016,
    border: str = "#58C4DD",
) -> None:
    """Draw a vertical column of color cells representing a feature vector."""
    n_cells = len(colors)
    gap = 0.0022
    cell_h = (height - gap * (n_cells - 1)) / n_cells
    y_top = y_center + height / 2
    x0 = x_center - width / 2

    ax.add_patch(
        patches.FancyBboxPatch(
            (x0 - 0.0025, y_center - height / 2 - 0.0025),
            width + 0.005,
            height + 0.005,
            boxstyle="round,pad=0.001,rounding_size=0.004",
            facecolor=PALETTE.panel,
            edgecolor=border,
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
                linewidth=0.35,
                alpha=0.92,
                zorder=5,
            )
        )


def _draw_box(
    ax: plt.Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    subtitle: str,
    edge: str,
    face: str = "#0E1117",
    title_fs: float = 9.0,
    sub_fs: float = 7.9,
) -> None:
    ax.add_patch(
        patches.FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.004,rounding_size=0.01",
            facecolor=face,
            edgecolor=edge,
            linewidth=1.25,
            zorder=3,
        )
    )
    if subtitle:
        ax.text(x + w / 2, y + h * 0.65, title, ha="center", va="center", fontsize=title_fs, fontweight="bold", color=edge, zorder=5)
        ax.text(x + w / 2, y + h * 0.30, subtitle, ha="center", va="center", fontsize=sub_fs, color=PALETTE.text, linespacing=1.3, zorder=5)
    else:
        ax.text(x + w / 2, y + h / 2, title, ha="center", va="center", fontsize=title_fs, fontweight="bold", color=edge, zorder=5)


def _arrow(ax: plt.Axes, p0: tuple[float, float], p1: tuple[float, float], color: str, lw: float = 1.35) -> None:
    ax.add_patch(
        patches.FancyArrowPatch(
            p0,
            p1,
            arrowstyle="-|>,head_length=5,head_width=3",
            color=color,
            linewidth=lw,
            zorder=6,
        )
    )


def draw_fig17_visual_fusion_2stream_vs_3stream() -> Path:
    """Compare Option A (2-stream: merge Visual first) vs Option B (3-stream: 6 cross-attention blocks)."""
    fig, ax = plt.subplots(figsize=(14.4, 8.0), dpi=300)
    ax.set_xlim(0.0, 1.0)
    ax.set_ylim(0.0, 1.0)
    ax.axis("off")

    fig.text(
        0.5,
        0.96,
        "Tư duy hợp nhất 3 đặc trưng: Gộp Thị giác (2 luồng) vs Tách 3 luồng",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.91,
        "$\\mathbf{v}_{\\mathrm{dyn}}$ (VideoMAE) và $\\mathbf{v}_{\\mathrm{stat}}$ (CLIP) trích từ cùng $16$ khung hình nên đã đồng bộ sẵn  $\\rightarrow$  Chỉ cần kiểm chứng chéo với Âm thanh",
        ha="center",
        va="top",
        fontsize=10.3,
        color=PALETTE.blue,
    )

    # --- LEFT PANEL: HƯỚNG A (CHỌN) ---
    ax.add_patch(
        patches.FancyBboxPatch(
            (0.03, 0.145),
            0.555,
            0.71,
            boxstyle="round,pad=0.006,rounding_size=0.014",
            facecolor="#071216",
            edgecolor=PALETTE.teal,
            linewidth=1.5,
        )
    )
    ax.text(0.3075, 0.822, "HƯỚNG A (CHỌN) — Gộp nội bộ Thị giác trước (2 luồng $V \\leftrightarrow A$)", ha="center", va="center", fontsize=10.6, fontweight="bold", color=PALETTE.teal)
    ax.text(0.3075, 0.785, "Động & Tĩnh cùng $16$ khung hình (đồng bộ sẵn)  $\\Rightarrow$  Đúng $2$ khối Cross-Modal Attention", ha="center", va="center", fontsize=8.4, color=PALETTE.text)

    # Shared 16 frames badge
    _draw_box(ax, 0.048, 0.56, 0.095, 0.175, "Cửa sổ $W$", "$16$ khung\nhình chung\n(đã đồng bộ)", PALETTE.yellow, "#1C1A0B", title_fs=8.8, sub_fs=7.6)

    # 2 visual vectors + LayerNorm
    v_dyn_cols = [PALETTE.blue, "#3B95B0", PALETTE.blue, "#7BD5EA", "#2B6D82"]
    v_stat_cols = [PALETTE.yellow, "#C4A326", PALETTE.yellow, "#F9E784", "#9E8219"]
    a_cols = [PALETTE.teal, "#3B9C84", PALETTE.teal, "#8DE8D2", "#2A7864"]

    _draw_vector_column(ax, 0.195, 0.695, v_dyn_cols, height=0.085, border=PALETTE.blue)
    ax.text(0.195, 0.752, "$\\mathbf{v}_{\\mathrm{dyn}}$ ($1\\times 768$)", ha="center", va="bottom", fontsize=8.1, fontweight="bold", color=PALETTE.blue)
    ax.text(0.195, 0.638, "VideoMAE + LN", ha="center", va="top", fontsize=7.5, color=PALETTE.muted)

    _draw_vector_column(ax, 0.195, 0.545, v_stat_cols, height=0.085, border=PALETTE.yellow)
    ax.text(0.195, 0.602, "$\\mathbf{v}_{\\mathrm{stat}}$ ($1\\times 768$)", ha="center", va="bottom", fontsize=8.1, fontweight="bold", color=PALETTE.yellow)
    ax.text(0.195, 0.488, "CLIP/SigLIP + LN", ha="center", va="top", fontsize=7.5, color=PALETTE.muted)

    _arrow(ax, (0.146, 0.68), (0.178, 0.695), PALETTE.blue, 1.2)
    _arrow(ax, (0.146, 0.60), (0.178, 0.555), PALETTE.yellow, 1.2)

    # Concat 1 x 1536
    _draw_vector_column(ax, 0.285, 0.62, v_dyn_cols + v_stat_cols, height=0.17, width=0.020, border=PALETTE.blue)
    ax.text(0.285, 0.722, "Concat\n$1 \\times 1536$", ha="center", va="bottom", fontsize=8.3, fontweight="bold", color=PALETTE.text, linespacing=1.2)
    _arrow(ax, (0.212, 0.695), (0.268, 0.655), PALETTE.blue, 1.25)
    _arrow(ax, (0.212, 0.545), (0.268, 0.585), PALETTE.yellow, 1.25)

    # Causal Conv1D Projection (V)
    _draw_box(ax, 0.340, 0.565, 0.105, 0.11, "Causal $\\mathrm{Conv1D}$", "Chiếu $1536 \\rightarrow 256$\n(Visual chung $V$)", PALETTE.blue, "#0B222B", title_fs=8.6, sub_fs=7.6)
    _arrow(ax, (0.302, 0.62), (0.336, 0.62), PALETTE.blue, 1.3)

    # Audio Stream
    _draw_box(ax, 0.048, 0.255, 0.095, 0.125, "Âm thanh", "$16\\text{ kHz}$\nLog-Mel\n(+ Cờ câm)", PALETTE.teal, "#0B241E", title_fs=8.6, sub_fs=7.5)
    _draw_vector_column(ax, 0.195, 0.318, a_cols, height=0.085, border=PALETTE.teal)
    ax.text(0.195, 0.375, "$\\mathbf{a}$ ($1\\times 768$)", ha="center", va="bottom", fontsize=8.1, fontweight="bold", color=PALETTE.teal)
    ax.text(0.195, 0.262, "AST + LN", ha="center", va="top", fontsize=7.5, color=PALETTE.muted)
    _arrow(ax, (0.146, 0.318), (0.178, 0.318), PALETTE.teal, 1.25)

    _draw_box(ax, 0.340, 0.262, 0.105, 0.11, "Causal $\\mathrm{Conv1D}$", "Chiếu $768 \\rightarrow 256$\n(Audio $A$)", PALETTE.teal, "#0B241E", title_fs=8.6, sub_fs=7.6)
    _arrow(ax, (0.212, 0.318), (0.336, 0.318), PALETTE.teal, 1.3)

    # 2 Bidirectional Cross-Modal Attention Blocks
    _draw_box(ax, 0.478, 0.545, 0.092, 0.145, "Attn $A \\rightarrow V$", "Hình hỏi Tiếng\n$1 \\times 256$", PALETTE.teal, "#0D241E", title_fs=8.5, sub_fs=7.6)
    _draw_box(ax, 0.478, 0.255, 0.092, 0.145, "Attn $V \\rightarrow A$", "Tiếng hỏi Hình\n$1 \\times 256$", PALETTE.blue, "#0B222B", title_fs=8.5, sub_fs=7.6)

    # Orthogonal/clean arrows into Attn blocks (avoid crossing text)
    _arrow(ax, (0.448, 0.625), (0.474, 0.625), PALETTE.blue, 1.3)
    _arrow(ax, (0.448, 0.320), (0.474, 0.320), PALETTE.teal, 1.3)
    _arrow(ax, (0.448, 0.355), (0.474, 0.575), PALETTE.teal, 1.1)
    _arrow(ax, (0.448, 0.585), (0.474, 0.365), PALETTE.blue, 1.1)

    # Concat output 512 badge (routed cleanly around the right side / below Attn V->A)
    _draw_box(ax, 0.340, 0.165, 0.230, 0.055, "Đầu ra: Nối $2$ nhánh $\\rightarrow$ Ma trận $T \\times 512$", "", PALETTE.teal, "#0B241E", title_fs=8.3, sub_fs=0.0)
    _arrow(ax, (0.524, 0.250), (0.524, 0.224), PALETTE.blue, 1.2)
    ax.add_patch(
        patches.FancyArrowPatch(
            (0.572, 0.618),
            (0.572, 0.192),
            connectionstyle="arc3,rad=-0.20",
            arrowstyle="-|>,head_length=5,head_width=3",
            color=PALETTE.teal,
            linewidth=1.2,
            zorder=6,
        )
    )

    # --- RIGHT PANEL: HƯỚNG B (LOẠI) ---
    ax.add_patch(
        patches.FancyBboxPatch(
            (0.61, 0.145),
            0.36,
            0.71,
            boxstyle="round,pad=0.006,rounding_size=0.014",
            facecolor="#160A0B",
            edgecolor=PALETTE.red,
            linewidth=1.35,
            linestyle="--",
        )
    )
    ax.text(0.79, 0.822, "HƯỚNG B (LOẠI) — 3 luồng tách biệt", ha="center", va="center", fontsize=10.6, fontweight="bold", color=PALETTE.red)
    ax.text(0.79, 0.785, "Ép Động & Tĩnh chú ý chéo $\\Rightarrow$ Phình $6$ khối (gấp $3\\times$)", ha="center", va="center", fontsize=8.4, color=PALETTE.text)

    # Triangle nodes for 3-stream MulT
    nodes = {
        "dyn": (0.79, 0.665, "$V_{\\mathrm{dyn}}$\n$T\\times 256$", PALETTE.blue),
        "stat": (0.68, 0.445, "$V_{\\mathrm{stat}}$\n$T\\times 256$", PALETTE.yellow),
        "aud": (0.90, 0.445, "$A$\n$T\\times 256$", PALETTE.teal),
    }
    for cx, cy, lbl, col in nodes.values():
        ax.add_patch(patches.Circle((cx, cy), 0.052, facecolor=PALETTE.panel, edgecolor=col, linewidth=1.4, zorder=5))
        ax.text(cx, cy, lbl, ha="center", va="center", fontsize=8.4, fontweight="bold", color=col, zorder=6)

    # 6 bidirectional edges (curved)
    pairs = [
        ((0.745, 0.635), (0.695, 0.495), PALETTE.red, 0.18, "Lãng phí\n(đã đồng bộ)"),
        ((0.765, 0.625), (0.715, 0.485), PALETTE.red, -0.18, ""),
        ((0.835, 0.635), (0.885, 0.495), PALETTE.muted, -0.18, "2 khối"),
        ((0.815, 0.625), (0.865, 0.485), PALETTE.muted, 0.18, ""),
        ((0.735, 0.455), (0.845, 0.455), PALETTE.muted, -0.22, "2 khối"),
        ((0.845, 0.435), (0.735, 0.435), PALETTE.muted, -0.22, ""),
    ]
    for p0, p1, col, rad, _ in pairs:
        ax.add_patch(
            patches.FancyArrowPatch(
                p0,
                p1,
                connectionstyle=f"arc3,rad={rad}",
                arrowstyle="-|>,head_length=4.5,head_width=2.6",
                color=col,
                linewidth=1.25,
                zorder=4,
            )
        )

    ax.text(0.678, 0.585, "2 khối dư thừa\n($V_{\\mathrm{dyn}} \\leftrightarrow V_{\\mathrm{stat}}$)", ha="center", va="center", fontsize=8.0, fontweight="bold", color=PALETTE.red)
    ax.text(0.902, 0.585, "2 khối\n($V_{\\mathrm{dyn}} \\leftrightarrow A$)", ha="center", va="center", fontsize=7.8, color=PALETTE.muted)
    ax.text(0.790, 0.365, "2 khối ($V_{\\mathrm{stat}} \\leftrightarrow A$)", ha="center", va="center", fontsize=7.8, color=PALETTE.muted)

    _draw_box(
        ax,
        0.635,
        0.165,
        0.31,
        0.15,
        "Hệ quả khi chọn Hướng B",
        "• Số khối Attention: $2 \\rightarrow 6$ khối ($3\\times$)\n• Tăng vọt VRAM & độ trễ Inference\n• Cặp $V_{\\mathrm{dyn}} \\leftrightarrow V_{\\mathrm{stat}}$ không giải quyết lệch pha",
        PALETTE.red,
        "#240D0E",
        title_fs=8.8,
        sub_fs=7.9,
    )

    # Bottom Callout
    ax.add_patch(patches.FancyBboxPatch((0.03, 0.03), 0.94, 0.075, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor="#0B241E", edgecolor=PALETTE.teal, linewidth=1.2))
    ax.text(
        0.50,
        0.0675,
        "Nguyên tắc thiết kế:   Chỉ dùng Cross-Modal Attention giữa các giác quan KHÁC NHAU (Visual $\\leftrightarrow$ Audio) — cùng giác quan đã đồng bộ sẵn thì nối Concat ($768 + 768 \\rightarrow 1536$)",
        ha="center",
        va="center",
        fontsize=8.9,
        color=PALETTE.text,
    )

    return _save_figure(fig, "fig17_visual_fusion_2stream_vs_3stream.png")


def draw_fig18_causal_conv1d_vs_standard() -> Path:
    """Visualize CNN 2D vs MulT Conv1D and Standard Padding vs Left Causal Padding at t=1 and t=3."""
    fig, ax = plt.subplots(figsize=(14.4, 8.2), dpi=300)
    ax.set_xlim(0.0, 1.0)
    ax.set_ylim(0.0, 1.0)
    ax.axis("off")

    fig.text(
        0.5,
        0.96,
        "$\\mathrm{Causal\\ Conv1D}$ ($k=3$): Giữ nguyên độ dài $T$ và chặn rò rỉ tương lai",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.91,
        "Khác CNN 2D truyền thống (không Max Pooling) và dùng Left Causal Padding để chạy ngay từ giây $0$ (Safe Start UX)",
        ha="center",
        va="top",
        fontsize=10.3,
        color=PALETTE.blue,
    )

    # --- TOP PANEL: CNN 2D vs 1-Layer MulT Conv1D ---
    ax.text(0.035, 0.855, "A. Phân biệt CNN 2D truyền thống và 1 lớp $\\mathrm{Conv1D}$ trong kiến trúc MulT", ha="left", va="center", fontsize=10.5, fontweight="bold", color=PALETTE.yellow)

    _draw_box(
        ax,
        0.035,
        0.675,
        0.445,
        0.15,
        "CNN 2D truyền thống (ResNet / VGG)",
        "Conv2D $\\rightarrow$ MaxPool $\\rightarrow$ Conv2D $\\rightarrow$ MaxPool\nTrượt 2D trên $(H \\times W)$ điểm ảnh  |  MaxPool làm CO NHỎ kích thước",
        PALETTE.muted,
        PALETTE.panel,
        title_fs=9.1,
        sub_fs=8.1,
    )
    _draw_box(
        ax,
        0.520,
        0.675,
        0.445,
        0.15,
        "1 lớp $\\mathrm{Conv1D}$ (Kiến trúc MulT — Dùng ở Tầng 1)",
        "Chỉ trượt 1D dọc trục thời gian $T$ (bảng $T \\times 1536$ hoặc $T \\times 768$)\nKHÔNG MaxPool  $\\rightarrow$  Giữ nguyên $T$ và nén đồng bộ về $T \\times 256$",
        PALETTE.blue,
        "#0B222B",
        title_fs=9.1,
        sub_fs=8.1,
    )

    ax.plot([0.035, 0.965], [0.64, 0.64], color=PALETTE.grid, linewidth=1.0)

    # --- BOTTOM LEFT: STANDARD CONV1D (OFFLINE / LEAKY) ---
    ax.add_patch(
        patches.FancyBboxPatch((0.035, 0.145), 0.445, 0.465, boxstyle="round,pad=0.006,rounding_size=0.014", facecolor="#160A0B", edgecolor=PALETTE.red, linewidth=1.35, linestyle="--")
    )
    ax.text(0.2575, 0.580, "B. Standard $\\mathrm{Conv1D}$ (Đệm đối xứng — RÒ RỈ TƯƠNG LAI)", ha="center", va="center", fontsize=9.8, fontweight="bold", color=PALETTE.red)

    def _draw_step_row(x_start: float, y_base: float, cells: list[tuple[str, str, str]], kernel_range: tuple[int, int], out_text: str, out_col: str) -> None:
        cw, ch, gap = 0.048, 0.055, 0.008
        for i, (lbl, fc, ec) in enumerate(cells):
            cx = x_start + i * (cw + gap)
            ax.add_patch(patches.Rectangle((cx, y_base), cw, ch, facecolor=fc, edgecolor=ec, linewidth=1.2, zorder=4))
            ax.text(cx + cw / 2, y_base + ch / 2, lbl, ha="center", va="center", fontsize=8.0, fontweight="bold", color=PALETTE.text, zorder=5)
        kx0 = x_start + kernel_range[0] * (cw + gap) - 0.004
        kw = (kernel_range[1] - kernel_range[0] + 1) * (cw + gap) - gap + 0.008
        ax.add_patch(patches.Rectangle((kx0, y_base - 0.007), kw, ch + 0.014, facecolor="none", edgecolor=PALETTE.yellow, linewidth=1.8, linestyle="-", zorder=6))
        ax.text(x_start + len(cells) * (cw + gap) + 0.008, y_base + ch / 2, out_text, ha="left", va="center", fontsize=8.0, fontweight="bold", color=out_col)

    # Standard at t=3
    ax.text(0.055, 0.525, "Tại $t = 3$ (người xem mới tải tới $t = 3$):", ha="left", va="center", fontsize=8.3, color=PALETTE.text)
    std_t3 = [
        ("$t=1$", PALETTE.panel, PALETTE.blue),
        ("$t=2$", "#102833", PALETTE.blue),
        ("$t=3$", "#102833", PALETTE.blue),
        ("$t=4$", "#331214", PALETTE.red),
        ("$t=5$", "#1A0B0C", PALETTE.muted),
    ]
    _draw_step_row(0.055, 0.440, std_t3, (1, 3), "Nhìn trộm $t=4$\n(chưa tải tới!)", PALETTE.red)

    # Standard at t=1 (Safe Start UX blocked)
    ax.text(0.055, 0.375, "Tại giây $0$ ($t = 1$ — Safe Start UX):", ha="left", va="center", fontsize=8.3, color=PALETTE.text)
    std_t1 = [
        ("Pad $0$", "#1A1A1A", PALETTE.muted),
        ("$t=1$", "#102833", PALETTE.blue),
        ("$t=2$", "#331214", PALETTE.red),
        ("...", "#111111", PALETTE.muted),
    ]
    _draw_step_row(0.055, 0.290, std_t1, (0, 2), "Bị TREO đợi $t=2$\n(hỏng Safe Start)", PALETTE.red)

    ax.text(0.2575, 0.200, "Hệ quả: Sai lệch Train vs Online trên YouTube\nMô hình dựa vào $t+1$ để đoán $t$", ha="center", va="center", fontsize=8.2, color=PALETTE.red, linespacing=1.35)

    # --- BOTTOM RIGHT: CAUSAL CONV1D (ONLINE SAFE) ---
    ax.add_patch(
        patches.FancyBboxPatch((0.520, 0.145), 0.445, 0.465, boxstyle="round,pad=0.006,rounding_size=0.014", facecolor="#071216", edgecolor=PALETTE.teal, linewidth=1.5)
    )
    ax.text(0.7425, 0.580, "C. $\\mathrm{Causal\\ Conv1D}$ (Đệm trái — AN TOÀN TRỰC TUYẾN)", ha="center", va="center", fontsize=9.8, fontweight="bold", color=PALETTE.teal)

    # Causal at t=3
    ax.text(0.540, 0.525, "Tại $t = 3$ (chỉ gom $t-2, t-1, t$):", ha="left", va="center", fontsize=8.3, color=PALETTE.text)
    cau_t3 = [
        ("$t=1$", "#0B241E", PALETTE.teal),
        ("$t=2$", "#0B241E", PALETTE.teal),
        ("$t=3$", "#0B241E", PALETTE.teal),
        ("$t=4$", "#11141B", PALETTE.muted),
        ("$t=5$", "#11141B", PALETTE.muted),
    ]
    _draw_step_row(0.540, 0.440, cau_t3, (0, 2), "Khóa phải $t\\geq 4$\n(100% quá khứ)", PALETTE.teal)

    # Causal at t=1 (Safe Start UX instant)
    ax.text(0.540, 0.375, "Tại giây $0$ ($t = 1$ — Chèn $k-1 = 2$ cột $0$ bên trái):", ha="left", va="center", fontsize=8.3, color=PALETTE.text)
    cau_t1 = [
        ("Pad $0$", "#1A1A1A", PALETTE.muted),
        ("Pad $0$", "#1A1A1A", PALETTE.muted),
        ("$t=1$", "#0B241E", PALETTE.teal),
        ("...", "#11141B", PALETTE.muted),
    ]
    _draw_step_row(0.540, 0.290, cau_t1, (0, 2), "Tính NGAY lập tức\nvới $T=1$ cửa sổ!", PALETTE.teal)

    ax.text(
        0.7425,
        0.200,
        "PyTorch: nn.Conv1d(in_c, 256, k=3, padding=2)  $\\rightarrow$  cắt [:, :, :-2]\n3 chốt chặn nhân quả: Causal Conv1D  $\\rightarrow$  Causal Attn  $\\rightarrow$  Causal Temporal",
        ha="center",
        va="center",
        fontsize=8.0,
        color=PALETTE.text,
        linespacing=1.4,
    )

    # Bottom Callout
    ax.add_patch(patches.FancyBboxPatch((0.035, 0.03), 0.93, 0.075, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor=PALETTE.panel, edgecolor=PALETTE.blue, linewidth=1.1))
    ax.text(
        0.50,
        0.0675,
        "Chốt thiết kế:   Khi chuỗi $T$ tăng dần từ $1, 2, \\dots, t$ trên YouTube, $\\mathrm{Causal\\ Conv1D}$ luôn hoạt động đồng nhất giữa lúc Train (Offline) và chạy thật (Online)",
        ha="center",
        va="center",
        fontsize=8.8,
        color=PALETTE.text,
    )

    return _save_figure(fig, "fig18_causal_conv1d_vs_standard.png")


def main() -> None:
    """Generate visual fusion and causal Conv1D diagrams."""
    configure_matplotlib()
    p17 = draw_fig17_visual_fusion_2stream_vs_3stream()
    p18 = draw_fig18_causal_conv1d_vs_standard()
    print(f"Generated: {p17}")
    print(f"Generated: {p18}")


if __name__ == "__main__":
    main()
