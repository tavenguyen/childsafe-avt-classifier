"""Render 3Blue1Brown-styled diagrams for Production Runtime Bottlenecks and Optimizations."""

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


def _style_axis(ax: plt.Axes) -> None:
    ax.set_facecolor(PALETTE.panel)
    ax.tick_params(colors=PALETTE.muted, labelsize=8.0)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for spine in ("bottom", "left"):
        ax.spines[spine].set_color(PALETTE.grid)
    ax.grid(True, color=PALETTE.grid, linestyle="--", linewidth=0.55, alpha=0.5)


def draw_fig21_sliding_buffer_fifo_and_ablation() -> Path:
    """Draw O(T^2) vs O(L^2), Ablation curve for L, and Client-Server FIFO Sliding Buffer with Seek Reset."""
    fig = plt.figure(figsize=(14.6, 8.2), dpi=300)

    fig.text(
        0.5,
        0.96,
        "Điểm nghẽn 1 — Bùng nổ $\\mathcal{O}(T^2)$ & Hàng đợi trượt FIFO ($L$ cửa sổ)",
        ha="center",
        va="top",
        fontsize=15.0,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.912,
        "Giữ cố định $L$ cửa sổ quá khứ trên Server giúp bộ nhớ và độ trễ luôn là $\\mathcal{O}(L^2)$ dù video dài $2$ giờ",
        ha="center",
        va="top",
        fontsize=10.3,
        color=PALETTE.blue,
    )

    # --- TOP-LEFT: O(T^2) vs O(L^2) Scaling ---
    ax_sc = fig.add_axes([0.065, 0.525, 0.38, 0.305])
    _style_axis(ax_sc)
    mins = np.linspace(1, 60, 60)
    t_windows = mins * 15.0  # W = 4s -> 15 windows/min
    ops_full = (t_windows ** 2) / 1000.0
    ops_fixed = np.full_like(mins, (8 ** 2) / 1000.0)
    ax_sc.plot(mins, ops_full, color=PALETTE.red, linewidth=2.2, label="Giữ toàn bộ: $\\mathcal{O}(T^2)$")
    ax_sc.plot(mins, ops_fixed, color=PALETTE.teal, linewidth=2.2, label="Sliding Buffer ($L=8$): $\\mathcal{O}(L^2)$")
    ax_sc.annotate(
        "Phút $60$ ($T=900$):\n$900 \\times 900 = 810.000$ ô\n(Tràn VRAM / Chậm)",
        xy=(60, ops_full[-1]),
        xytext=(24, 520),
        arrowprops={"arrowstyle": "->", "color": PALETTE.red, "lw": 1.3},
        fontsize=8.0,
        fontweight="bold",
        color=PALETTE.red,
    )
    ax_sc.text(32, 38, "Cố định $8 \\times 8 = 64$ ô ($< 1\\text{–}2\\text{ ms}$)", fontsize=8.0, fontweight="bold", color=PALETTE.teal)
    ax_sc.set_title("A. Chi phí Attention theo thời lượng video", fontsize=9.8, fontweight="bold", color=PALETTE.yellow, pad=8)
    ax_sc.set_xlabel("Thời gian xem (phút, $W=4\\text{s}$)", fontsize=8.3, color=PALETTE.text)
    ax_sc.set_ylabel("Số ô chú ý ($\\times 10^3$)", fontsize=8.3, color=PALETTE.text)
    ax_sc.legend(loc="upper left", frameon=True, facecolor=PALETTE.bg, edgecolor=PALETTE.grid, fontsize=8.0)

    # --- BOTTOM-LEFT: Ablation L in {4, 8, 16, 32} ---
    ax_ab = fig.add_axes([0.065, 0.135, 0.38, 0.285])
    _style_axis(ax_ab)
    L_vals = [1, 2, 4, 8, 16, 32]
    L_pos = np.arange(len(L_vals))
    # Illustrative conceptual curve matching L_min ~ 3-4, saturation ~ 8-16
    pr_auc = [0.64, 0.71, 0.78, 0.835, 0.842, 0.838]
    ax_ab.plot(L_pos, pr_auc, marker="o", markersize=6.5, color=PALETTE.blue, linewidth=2.2, zorder=5)
    ax_ab.axvspan(-0.3, 1.5, color=PALETTE.red, alpha=0.14)
    ax_ab.axvspan(1.8, 4.2, color=PALETTE.teal, alpha=0.14)
    ax_ab.scatter([3], [pr_auc[3]], color=PALETTE.yellow, s=110, zorder=7)
    ax_ab.annotate(
        "Điểm bão hòa tối ưu ($L^* = 8$)\nBắt đủ lệch pha ($32\\text{s}$), khớp PE lúc train",
        xy=(3, pr_auc[3]),
        xytext=(2.1, 0.69),
        arrowprops={"arrowstyle": "->", "color": PALETTE.yellow, "lw": 1.3},
        fontsize=7.9,
        fontweight="bold",
        color=PALETTE.yellow,
    )
    ax_ab.text(0.55, 0.775, "Chặn dưới $L_{\\min}$\n(Mất lệch pha)", ha="center", va="bottom", fontsize=7.6, color=PALETTE.red, fontweight="bold")
    ax_ab.text(4.6, 0.79, "Vượt PE\nlúc train", ha="center", va="top", fontsize=7.5, color=PALETTE.muted)
    ax_ab.set_xticks(L_pos)
    ax_ab.set_xticklabels([f"L={v}" for v in L_vals], fontsize=8.0, color=PALETTE.text)
    ax_ab.set_ylim(0.60, 0.89)
    ax_ab.set_title("B. Ablation Study chọn $L \\in \\{4, 8, 16, 32\\}$ (Minh họa xu hướng)", fontsize=9.6, fontweight="bold", color=PALETTE.blue, pad=8)
    ax_ab.set_ylabel("Macro PR-AUC (minh họa)", fontsize=8.3, color=PALETTE.text)

    # --- RIGHT HALF: Client-Server FIFO Sliding Buffer + Seek Reset ---
    ax_r = fig.add_axes([0.485, 0.115, 0.485, 0.745])
    ax_r.set_xlim(0.0, 1.0)
    ax_r.set_ylim(0.0, 1.0)
    ax_r.axis("off")

    ax_r.add_patch(
        patches.FancyBboxPatch((0.02, 0.02), 0.96, 0.96, boxstyle="round,pad=0.008,rounding_size=0.018", facecolor="#070E14", edgecolor=PALETTE.teal, linewidth=1.35)
    )
    ax_r.text(0.50, 0.935, "C. Kiến trúc FIFO Sliding Buffer ($L=8$) giữa Client & Server", ha="center", va="center", fontsize=10.3, fontweight="bold", color=PALETTE.teal)

    # Step 1: Extension sends only 1 new window
    ax_r.add_patch(patches.FancyBboxPatch((0.06, 0.76), 0.88, 0.12, boxstyle="round,pad=0.005,rounding_size=0.012", facecolor=PALETTE.panel, edgecolor=PALETTE.blue, linewidth=1.2))
    ax_r.text(0.50, 0.845, "1. Web Extension (Client) — Không gửi lại $7$ cửa sổ cũ", ha="center", va="center", fontsize=9.0, fontweight="bold", color=PALETTE.blue)
    ax_r.text(0.50, 0.795, "Chỉ gửi $1$ đoạn mới nhất $W_t$ ($t=600$) + $\\mathrm{video\\_id}$ (+ cờ $\\mathrm{seek=true}$ nếu vừa tua)", ha="center", va="center", fontsize=8.0, color=PALETTE.text)

    ax_r.add_patch(patches.FancyArrowPatch((0.50, 0.755), (0.50, 0.695), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.blue, linewidth=1.4))

    # Step 2: Frozen Backbones extract only 1 vector
    ax_r.add_patch(patches.FancyBboxPatch((0.06, 0.585), 0.88, 0.105, boxstyle="round,pad=0.005,rounding_size=0.012", facecolor=PALETTE.panel, edgecolor=PALETTE.yellow, linewidth=1.2))
    ax_r.text(0.50, 0.658, "2. Frozen Backbones (Server GPU)", ha="center", va="center", fontsize=8.9, fontweight="bold", color=PALETTE.yellow)
    ax_r.text(0.50, 0.613, "Trích xuất đúng $1$ cặp vector mới: $\\mathbf{v}_{600}$ ($1\\times 1536$) & $\\mathbf{a}_{600}$ ($1\\times 768$)", ha="center", va="center", fontsize=8.0, color=PALETTE.text)

    ax_r.add_patch(patches.FancyArrowPatch((0.50, 0.580), (0.50, 0.520), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.yellow, linewidth=1.4))

    # Step 3: Redis / Session FIFO Queue visualization
    ax_r.add_patch(patches.FancyBboxPatch((0.06, 0.255), 0.88, 0.26, boxstyle="round,pad=0.005,rounding_size=0.012", facecolor="#0B1B22", edgecolor=PALETTE.teal, linewidth=1.3))
    ax_r.text(0.50, 0.485, "3. Hàng đợi trượt phiên làm việc (Session FIFO Queue, $L = 8$)", ha="center", va="center", fontsize=8.9, fontweight="bold", color=PALETTE.teal)

    # Evicted slot t-8 = 592
    ax_r.add_patch(patches.Rectangle((0.08, 0.345), 0.082, 0.095, facecolor="#240D0E", edgecolor=PALETTE.red, linewidth=1.1, linestyle="--"))
    ax_r.text(0.121, 0.392, "$t=592$\n(Đẩy ra)", ha="center", va="center", fontsize=7.2, fontweight="bold", color=PALETTE.red)

    # Active 8 slots: 593 .. 600
    for idx, t_val in enumerate(range(593, 601)):
        sx = 0.185 + idx * 0.089
        is_new = t_val == 600
        fc = "#0B241E" if is_new else PALETTE.panel
        ec = PALETTE.yellow if is_new else PALETTE.teal
        lw = 1.5 if is_new else 1.0
        ax_r.add_patch(patches.Rectangle((sx, 0.345), 0.078, 0.095, facecolor=fc, edgecolor=ec, linewidth=lw))
        lbl = f"$t={t_val}$\n(Mới)" if is_new else f"$t={t_val}$"
        ax_r.text(sx + 0.039, 0.392, lbl, ha="center", va="center", fontsize=7.1, fontweight="bold" if is_new else "normal", color=ec if is_new else PALETTE.text)

    # Seek Reset callout inside queue box
    ax_r.add_patch(patches.FancyBboxPatch((0.09, 0.272), 0.82, 0.052, boxstyle="round,pad=0.002,rounding_size=0.006", facecolor="#2B1111", edgecolor=PALETTE.red, linewidth=0.9))
    ax_r.text(0.50, 0.298, "Xử lý Tua video (Seek / Scrub): Nếu $|t_{\\mathrm{new}} - t_{\\mathrm{prev}}| > 1 \\Rightarrow$ Xóa sạch Queue (Flush) tránh trộn ngữ cảnh", ha="center", va="center", fontsize=7.4, color=PALETTE.text)

    ax_r.add_patch(patches.FancyArrowPatch((0.50, 0.250), (0.50, 0.190), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.teal, linewidth=1.4))

    # Step 4: Causal Fusion & Prediction for t=600
    ax_r.add_patch(patches.FancyBboxPatch((0.06, 0.05), 0.88, 0.135, boxstyle="round,pad=0.005,rounding_size=0.012", facecolor=PALETTE.panel, edgecolor=PALETTE.teal, linewidth=1.2))
    ax_r.text(0.50, 0.148, "4. Trainable Online Causal Core (Ma trận cố định $8 \\times 1536$ & $8 \\times 768$)", ha="center", va="center", fontsize=8.8, fontweight="bold", color=PALETTE.teal)
    ax_r.text(0.50, 0.092, "Xuất xác suất tức thì cho cửa sổ cuối cùng $p_{600} = (p_{\\mathrm{V}}, p_{\\mathrm{D}}, p_{\\mathrm{N}})$  $\\rightarrow$  Trả JSON về Extension", ha="center", va="center", fontsize=8.0, color=PALETTE.text)

    # Bottom Callout
    ax_call = fig.add_axes([0.04, 0.02, 0.92, 0.055])
    ax_call.axis("off")
    ax_call.add_patch(patches.FancyBboxPatch((0.0, 0.0), 1.0, 1.0, boxstyle="round,pad=0.01,rounding_size=0.08", facecolor=PALETTE.panel, edgecolor=PALETTE.teal, linewidth=1.1))
    ax_call.text(
        0.5,
        0.5,
        "Lợi ích kép:   Tiết kiệm băng thông mạng (gửi $1$ cửa sổ/lượt)   |   Độ phức tạp GPU cố định $\\mathcal{O}(L^2) = \\mathcal{O}(64)$   |   Không trộn ngữ cảnh khi người dùng tua video",
        ha="center",
        va="center",
        fontsize=8.7,
        color=PALETTE.text,
    )

    return _save_figure(fig, "fig21_sliding_buffer_fifo_and_ablation.png")


def draw_fig22_minibatch_lookahead_and_hysteresis() -> Path:
    """Draw Mini-Batching + Shared Decoding (Top) and Hysteresis Persistence Check (Bottom)."""
    fig = plt.figure(figsize=(14.6, 8.4), dpi=300)

    fig.text(
        0.5,
        0.962,
        "Điểm nghẽn 2 & 3 — Gom lô Look-ahead ($B=2\\text{–}3$) & Bộ lọc Hysteresis",
        ha="center",
        va="top",
        fontsize=15.0,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.914,
        "Shared Decoding + Mini-Batching tối ưu thông lượng 3 Backbones  |  Hysteresis Check triệt tiêu nhảy điểm đơn lẻ khi không có $\\mathrm{Top}\\text{-}K$",
        ha="center",
        va="top",
        fontsize=10.1,
        color=PALETTE.blue,
    )

    # --- TOP PANEL: Shared Decoding + Safe Start (B=1) vs Look-ahead Mini-Batching (B=3) ---
    ax_top = fig.add_axes([0.04, 0.54, 0.92, 0.33])
    ax_top.set_xlim(0.0, 1.0)
    ax_top.set_ylim(0.0, 1.0)
    ax_top.axis("off")

    ax_top.add_patch(patches.FancyBboxPatch((0.0, 0.02), 1.0, 0.95, boxstyle="round,pad=0.005,rounding_size=0.015", facecolor="#070D14", edgecolor=PALETTE.blue, linewidth=1.2))
    ax_top.text(0.02, 0.90, "A. Tối ưu 3 Frozen Backbones: Shared Decoding ($16 \\rightarrow 4$ frames) + Look-ahead Mini-Batching", ha="left", va="center", fontsize=10.2, fontweight="bold", color=PALETTE.yellow)

    # Left: Safe Start B=1
    ax_top.add_patch(patches.FancyBboxPatch((0.02, 0.14), 0.24, 0.66, boxstyle="round,pad=0.005,rounding_size=0.012", facecolor=PALETTE.panel, edgecolor=PALETTE.yellow, linewidth=1.2))
    ax_top.text(0.14, 0.72, "Giây $0\\text{s}$: Safe Start UX", ha="center", va="center", fontsize=9.1, fontweight="bold", color=PALETTE.yellow)
    ax_top.text(0.14, 0.56, "Gửi ngay $B = 1$ cửa sổ $W_1$\n(Mở khóa phát sau $1\\text{–}2\\text{s}$)", ha="center", va="center", fontsize=8.1, color=PALETTE.text, linespacing=1.4)
    ax_top.add_patch(patches.Rectangle((0.095, 0.22), 0.09, 0.17, facecolor="#26210C", edgecolor=PALETTE.yellow, linewidth=1.2))
    ax_top.text(0.14, 0.305, "$W_1$\n($4\\text{s}$)", ha="center", va="center", fontsize=8.2, fontweight="bold", color=PALETTE.yellow)

    # Arrow -> Steady Playback Mini-Batch B=3
    ax_top.add_patch(patches.FancyArrowPatch((0.268, 0.47), (0.315, 0.47), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.blue, linewidth=1.5))

    # Middle: Look-ahead Mini-Batch B=3
    ax_top.add_patch(patches.FancyBboxPatch((0.32, 0.14), 0.33, 0.66, boxstyle="round,pad=0.005,rounding_size=0.012", facecolor=PALETTE.panel, edgecolor=PALETTE.teal, linewidth=1.2))
    ax_top.text(0.485, 0.72, "Đang phát: Gom lô Look-ahead ($B = 3$)", ha="center", va="center", fontsize=9.1, fontweight="bold", color=PALETTE.teal)
    ax_top.text(0.485, 0.57, "Trình duyệt đệm sẵn $15\\text{–}30\\text{s}$ phía trước\n$\\Rightarrow$ Gom $3$ cửa sổ ($12\\text{s}$) / $1$ HTTP Request", ha="center", va="center", fontsize=8.0, color=PALETTE.text, linespacing=1.4)

    for idx, lbl in enumerate(["$W_t$", "$W_{t+1}$", "$W_{t+2}$"]):
        bx = 0.355 + idx * 0.09
        ax_top.add_patch(patches.Rectangle((bx, 0.22), 0.075, 0.17, facecolor="#0B241E", edgecolor=PALETTE.teal, linewidth=1.2))
        ax_top.text(bx + 0.0375, 0.305, lbl, ha="center", va="center", fontsize=8.2, fontweight="bold", color=PALETTE.teal)

    ax_top.add_patch(patches.FancyArrowPatch((0.658, 0.47), (0.705, 0.47), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.teal, linewidth=1.5))

    # Right: GPU Server Shared Decoding + FP16 Parallel
    ax_top.add_patch(patches.FancyBboxPatch((0.71, 0.14), 0.27, 0.66, boxstyle="round,pad=0.005,rounding_size=0.012", facecolor="#0B222B", edgecolor=PALETTE.blue, linewidth=1.25))
    ax_top.text(0.845, 0.72, "GPU Server (FP16 + inference_mode)", ha="center", va="center", fontsize=8.9, fontweight="bold", color=PALETTE.blue)
    ax_top.text(
        0.845,
        0.43,
        "1. Giải mã $1$ lần: $B \\times 16$ frames\n"
        "   • VideoMAE dùng đủ $16$ frames\n"
        "   • CLIP lấy mẫu con $4$ frames (tái sử dụng)\n"
        "2. Audio AST chạy song song CUDA Stream\n"
        "3. Thời gian $B=3$ $\\approx$ chạy lẻ $1$ cửa sổ!",
        ha="center",
        va="center",
        fontsize=7.9,
        color=PALETTE.text,
        linespacing=1.55,
    )

    # --- BOTTOM PANEL: Hysteresis / Persistence Check Curve ---
    ax_bot = fig.add_axes([0.07, 0.135, 0.89, 0.335])
    _style_axis(ax_bot)

    t_steps = np.arange(1, 17)
    # 3 distinct scenarios along timeline:
    # t=3: single spike 0.75 (transition noise -> ignored!)
    # t=7,8: 2 consecutive >= 0.55 (0.68, 0.73 -> Hard Block!)
    # t=13: extreme spike 0.92 >= 0.85 (immediate Hard Block!)
    probs = np.array([0.08, 0.11, 0.75, 0.10, 0.09, 0.14, 0.68, 0.73, 0.15, 0.11, 0.07, 0.13, 0.92, 0.18, 0.09, 0.06])

    ax_bot.axhspan(0.85, 1.06, color=PALETTE.red, alpha=0.12)
    ax_bot.axhspan(0.55, 0.85, color=PALETTE.yellow, alpha=0.09)
    ax_bot.axhline(0.85, color=PALETTE.red, linestyle="--", linewidth=1.4)
    ax_bot.axhline(0.55, color=PALETTE.yellow, linestyle="--", linewidth=1.4)

    ax_bot.text(16.25, 0.95, "$\\tau_{\\mathrm{high}} = 0.85$\n(Chặn NGAY $1$ ô)", ha="right", va="center", fontsize=8.1, fontweight="bold", color=PALETTE.red)
    ax_bot.text(16.25, 0.70, "$\\tau_{\\mathrm{med}} = 0.55$\n(Cần $2$ ô liên tiếp)", ha="right", va="center", fontsize=8.1, fontweight="bold", color=PALETTE.yellow)

    ax_bot.plot(t_steps, probs, color=PALETTE.blue, linewidth=2.0, zorder=4)

    for t_i, p_i in zip(t_steps, probs):
        if t_i == 3:
            col, mk, sz = PALETTE.orange, "o", 75
        elif t_i in (7, 8):
            col, mk, sz = PALETTE.yellow, "s", 75
        elif t_i == 13:
            col, mk, sz = PALETTE.red, "X", 105
        else:
            col, mk, sz = PALETTE.teal, "o", 42
        ax_bot.scatter([t_i], [p_i], color=col, marker=mk, s=sz, zorder=6)

    ax_bot.annotate(
        "Gai nhiễu chuyển cảnh ($p_3 = 0.75$)\nChỉ $1$ ô trong vùng nghi ngờ $\\Rightarrow$ BỎ QUA",
        xy=(3, 0.76),
        xytext=(3.2, 0.95),
        arrowprops={"arrowstyle": "->", "color": PALETTE.orange, "lw": 1.3},
        fontsize=8.0,
        fontweight="bold",
        color=PALETTE.orange,
    )
    ax_bot.annotate(
        "$2$ cửa sổ liên tiếp ($0.68 \\rightarrow 0.73$)\nVượt $\\tau_{\\mathrm{med}}$ $2$ lần $\\Rightarrow$ HARD BLOCK",
        xy=(8, 0.74),
        xytext=(8.6, 0.89),
        arrowprops={"arrowstyle": "->", "color": PALETTE.yellow, "lw": 1.3},
        fontsize=8.0,
        fontweight="bold",
        color=PALETTE.yellow,
    )
    ax_bot.annotate(
        "Đỉnh rõ rệt ($p_{13} = 0.92 \\geq 0.85$)\nChặn TỨC THÌ sau $1$ ô",
        xy=(13, 0.92),
        xytext=(10.2, 0.41),
        arrowprops={"arrowstyle": "->", "color": PALETTE.red, "lw": 1.3},
        fontsize=8.0,
        fontweight="bold",
        color=PALETTE.red,
    )

    ax_bot.set_xticks(t_steps)
    ax_bot.set_xticklabels([f"W{i}" for i in t_steps], fontsize=7.9, color=PALETTE.text)
    ax_bot.set_xlim(0.4, 16.5)
    ax_bot.set_ylim(0.0, 1.06)
    ax_bot.set_title("B. Bộ lọc xác nhận liên tiếp (Hysteresis / Persistence Check) sau bước hiệu chỉnh Calibration", fontsize=10.1, fontweight="bold", color=PALETTE.teal, pad=8)
    ax_bot.set_ylabel("Xác suất đã hiệu chỉnh $p_t$", fontsize=8.5, color=PALETTE.text)

    # Bottom Callout
    ax_call = fig.add_axes([0.04, 0.02, 0.92, 0.055])
    ax_call.axis("off")
    ax_call.add_patch(patches.FancyBboxPatch((0.0, 0.0), 1.0, 1.0, boxstyle="round,pad=0.01,rounding_size=0.08", facecolor=PALETTE.panel, edgecolor=PALETTE.yellow, linewidth=1.1))
    ax_call.text(
        0.5,
        0.5,
        "Lưu ý triển khai:   Hiệu chỉnh xác suất (Temperature Scaling) trên Validation trước khi áp hai ngưỡng $\\tau_{\\mathrm{med}}, \\tau_{\\mathrm{high}}$ để xác suất nhất quán giữa các nhãn",
        ha="center",
        va="center",
        fontsize=8.6,
        color=PALETTE.text,
    )

    return _save_figure(fig, "fig22_minibatch_lookahead_and_hysteresis.png")


def main() -> None:
    """Generate runtime bottleneck and optimization diagrams."""
    configure_matplotlib()
    p21 = draw_fig21_sliding_buffer_fifo_and_ablation()
    p22 = draw_fig22_minibatch_lookahead_and_hysteresis()
    print(f"Generated: {p21}")
    print(f"Generated: {p22}")


if __name__ == "__main__":
    main()
