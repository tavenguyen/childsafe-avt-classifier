"""Render 3Blue1Brown-styled diagrams for Top-K MIL Pooling and Multi-label Masked BCE Loss."""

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
    ax.grid(axis="y", color=PALETTE.grid, linestyle="--", linewidth=0.6, alpha=0.5)


def draw_fig19_mil_mean_vs_threshold_vs_topk() -> Path:
    """Compare Mean Pooling vs Hard Threshold vs Top-K MIL on toxic (y=1) and clean (y=0) videos."""
    fig = plt.figure(figsize=(14.4, 8.2), dpi=300)

    fig.text(
        0.5,
        0.96,
        "Vì sao dùng $\\mathrm{Top}\\text{-}K$ MIL Pooling ($K = \\lfloor T/q \\rfloor + 1$) thay Mean hay Ngưỡng cứng?",
        ha="center",
        va="top",
        fontsize=15.0,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.912,
        "Video $10$ phút ($T = 150$ cửa sổ, $W = 4\\text{s}$) chỉ có nhãn yếu cấp video  $\\rightarrow$  Cần gom đúng nhóm cửa sổ nổi bật nhất",
        ha="center",
        va="top",
        fontsize=10.3,
        color=PALETTE.blue,
    )

    rng = np.random.default_rng(7)
    x = np.arange(1, 151)

    # Panel 1 (Top-Left): Mean Pooling Dilution (y = 1)
    ax1 = fig.add_axes([0.06, 0.53, 0.40, 0.30])
    _style_axis(ax1)
    y_toxic = rng.uniform(0.005, 0.018, size=150)
    y_toxic[60] = 0.95
    y_toxic[61] = 0.95
    cols1 = [PALETTE.red if i in (60, 61) else "#2B3A4A" for i in range(150)]
    ax1.bar(x, y_toxic, color=cols1, width=0.85, zorder=3)
    mean_val = float(np.mean(y_toxic))
    ax1.axhline(mean_val, color=PALETTE.yellow, linestyle="--", linewidth=1.6, zorder=5)
    ax1.text(105, mean_val + 0.06, f"Mean cả $150$ ô $= {mean_val:.3f}$ (BỊ LOÃNG!)", fontsize=8.3, fontweight="bold", color=PALETTE.yellow)
    ax1.text(61, 0.98, "$2$ ô đánh nhau ($0.95$)", ha="center", va="bottom", fontsize=8.1, fontweight="bold", color=PALETTE.red)
    ax1.set_ylim(0, 1.12)
    ax1.set_xlim(0, 152)
    ax1.set_title("1. Mean Pooling toàn video ($y = 1$): Thất bại do loãng tín hiệu", fontsize=10.0, fontweight="bold", color=PALETTE.red, pad=8)
    ax1.set_ylabel("Xác suất dự đoán $p_t$", fontsize=8.5, color=PALETTE.text)

    # Panel 2 (Top-Right): Hard Threshold > 0.5 at Epoch 1 (Dead Gradient)
    ax2 = fig.add_axes([0.55, 0.53, 0.41, 0.30])
    _style_axis(ax2)
    y_epoch1 = rng.uniform(0.08, 0.21, size=150)
    y_epoch1[60] = 0.24
    y_epoch1[61] = 0.22
    ax2.bar(x, y_epoch1, color="#3A475E", width=0.85, zorder=3)
    ax2.axhline(0.50, color=PALETTE.red, linestyle="-", linewidth=1.6, zorder=5)
    ax2.text(75, 0.54, "Ngưỡng cứng $\\tau = 0.50$", ha="center", va="bottom", fontsize=8.5, fontweight="bold", color=PALETTE.red)
    ax2.add_patch(patches.FancyBboxPatch((22, 0.68), 106, 0.26, boxstyle="round,pad=0.02,rounding_size=0.03", facecolor="#2B1111", edgecolor=PALETTE.red, linewidth=1.1))
    ax2.text(75, 0.81, "Epoch đầu: $0$ cửa sổ vượt $0.50$\n$\\Rightarrow$ Tập chọn RỖNG $\\Rightarrow$ Gradient $= 0$ (Không học được!)", ha="center", va="center", fontsize=8.2, color=PALETTE.text, linespacing=1.35)
    ax2.set_ylim(0, 1.12)
    ax2.set_xlim(0, 152)
    ax2.set_title("2. Ngưỡng cứng ($p_t > 0.5$): Chết Gradient ở các Epoch đầu", fontsize=10.0, fontweight="bold", color=PALETTE.orange, pad=8)

    # Panel 3 (Bottom-Left): Top-K MIL on Toxic Video (y = 1)
    ax3 = fig.add_axes([0.06, 0.13, 0.40, 0.30])
    _style_axis(ax3)
    y_topk_pos = rng.uniform(0.01, 0.04, size=150)
    y_topk_pos[58:64] = [0.22, 0.48, 0.95, 0.94, 0.52, 0.25]
    y_topk_pos[110:114] = [0.18, 0.30, 0.24, 0.19]
    top_idx_pos = set(np.argsort(y_topk_pos)[-10:])
    cols3 = [PALETTE.teal if i in top_idx_pos else "#24303F" for i in range(150)]
    ax3.bar(x, y_topk_pos, color=cols3, width=0.85, zorder=3)
    topk_mean_pos = float(np.mean(np.sort(y_topk_pos)[-10:]))
    ax3.axhline(topk_mean_pos, color=PALETTE.teal, linestyle="--", linewidth=1.5, zorder=5)
    ax3.text(105, topk_mean_pos + 0.05, f"Top-$K$ ($K=10$) $= {topk_mean_pos:.2f}$", fontsize=8.4, fontweight="bold", color=PALETTE.teal)
    ax3.text(61, 0.98, "Bắt trúng cụm độc hại", ha="center", va="bottom", fontsize=8.1, fontweight="bold", color=PALETTE.teal)
    ax3.set_ylim(0, 1.12)
    ax3.set_xlim(0, 152)
    ax3.set_title("3. $\\mathrm{Top}\\text{-}K$ MIL trên Video độc hại ($y = 1$): Bảo toàn tín hiệu đỉnh", fontsize=10.0, fontweight="bold", color=PALETTE.teal, pad=8)
    ax3.set_xlabel("Chỉ số cửa sổ $t$ ($1 \\rightarrow 150$)", fontsize=8.5, color=PALETTE.text)
    ax3.set_ylabel("Xác suất dự đoán $p_t$", fontsize=8.5, color=PALETTE.text)

    # Panel 4 (Bottom-Right): Top-K MIL on Clean Video (y = 0) -> Hard Negative Mining
    ax4 = fig.add_axes([0.55, 0.13, 0.41, 0.30])
    _style_axis(ax4)
    y_clean = rng.uniform(0.02, 0.08, size=150)
    # Sports / strong action false alarms in a clean video
    y_clean[35:40] = [0.35, 0.56, 0.62, 0.51, 0.30]
    y_clean[95:100] = [0.28, 0.45, 0.58, 0.49, 0.31]
    top_idx_neg = set(np.argsort(y_clean)[-10:])
    cols4 = [PALETTE.yellow if i in top_idx_neg else "#24303F" for i in range(150)]
    ax4.bar(x, y_clean, color=cols4, width=0.85, zorder=3)
    ax4.annotate(
        "Chơi thể thao mạnh\n(Hard Negatives $\\rightarrow$ ép về $0$)",
        xy=(37, 0.63),
        xytext=(68, 0.84),
        arrowprops={"arrowstyle": "->", "color": PALETTE.yellow, "lw": 1.3},
        fontsize=8.1,
        fontweight="bold",
        color=PALETTE.yellow,
    )
    ax4.set_ylim(0, 1.12)
    ax4.set_xlim(0, 152)
    ax4.set_title("4. $\\mathrm{Top}\\text{-}K$ MIL trên Video sạch ($y = 0$): Giảm False Positive", fontsize=10.0, fontweight="bold", color=PALETTE.yellow, pad=8)
    ax4.set_xlabel("Chỉ số cửa sổ $t$ ($1 \\rightarrow 150$)", fontsize=8.5, color=PALETTE.text)

    # Bottom Callout
    ax_call = fig.add_axes([0.04, 0.02, 0.92, 0.058])
    ax_call.axis("off")
    ax_call.add_patch(patches.FancyBboxPatch((0.0, 0.0), 1.0, 1.0, boxstyle="round,pad=0.01,rounding_size=0.08", facecolor=PALETTE.panel, edgecolor=PALETTE.blue, linewidth=1.1))
    ax_call.text(
        0.5,
        0.5,
        "Công thức chuẩn:  $K = \\lfloor T / q \\rfloor + 1$ (với $T=150, q=16 \\Rightarrow K=10$)   |   Lúc chạy thật (Online Inference): Bỏ $\\mathrm{Top}\\text{-}K$, chấm từng cửa sổ $t$ đơn lẻ",
        ha="center",
        va="center",
        fontsize=8.8,
        color=PALETTE.text,
    )

    return _save_figure(fig, "fig19_mil_mean_vs_threshold_vs_topk.png")


def draw_fig20_multilabel_masked_bce_matrix() -> Path:
    """Visualize Multi-label T x 3 head, Masked BCE (1 / 0 / null) across 3 datasets, and Train vs Inference split."""
    fig, ax = plt.subplots(figsize=(14.4, 7.8), dpi=300)
    ax.set_xlim(0.0, 1.0)
    ax.set_ylim(0.0, 1.0)
    ax.axis("off")

    fig.text(
        0.5,
        0.96,
        "Đầu ra Đa nhãn ($T \\times 3$) & Chiến lược $\\mathrm{Masked\\ BCE\\ Loss}$ trên $3$ tập dữ liệu",
        ha="center",
        va="top",
        fontsize=15.0,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.91,
        "Mỗi tập chỉ giám sát đúng nhãn nó gán ($1$ hoặc $0$) — Ô khuyết nhãn là $\\mathrm{null}$ ($m_{il} = 0$), tuyệt đối KHÔNG hạ xuống $0$",
        ha="center",
        va="top",
        fontsize=10.2,
        color=PALETTE.blue,
    )

    # --- LEFT: T x 512 -> Linear + Sigmoid -> T x 3 ---
    ax.add_patch(patches.FancyBboxPatch((0.03, 0.49), 0.145, 0.34, boxstyle="round,pad=0.005,rounding_size=0.012", facecolor=PALETTE.panel, edgecolor=PALETTE.blue, linewidth=1.2))
    ax.text(0.1025, 0.785, "Đặc trưng chuỗi", ha="center", va="center", fontsize=9.2, fontweight="bold", color=PALETTE.blue)
    ax.text(0.1025, 0.735, "Causal Temporal\n$T \\times 512$", ha="center", va="center", fontsize=8.3, color=PALETTE.text, linespacing=1.35)
    ax.text(0.1025, 0.62, "$\\downarrow$\nLinear ($512\\rightarrow 3$)\n$+$ Sigmoid", ha="center", va="center", fontsize=8.3, fontweight="bold", color=PALETTE.yellow, linespacing=1.35)
    ax.text(0.1025, 0.525, "Ma trận xác suất\n$T \\times 3$", ha="center", va="center", fontsize=8.5, fontweight="bold", color=PALETTE.teal, linespacing=1.3)

    # Arrow to T x 3 matrix
    ax.add_patch(patches.FancyArrowPatch((0.18, 0.66), (0.225, 0.66), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.teal, linewidth=1.4))

    # T x 3 probability matrix visualization
    ax.add_patch(patches.FancyBboxPatch((0.23, 0.49), 0.25, 0.34, boxstyle="round,pad=0.005,rounding_size=0.012", facecolor="#071216", edgecolor=PALETTE.teal, linewidth=1.3))
    ax.text(0.355, 0.80, "Đầu ra $T \\times 3$ (Độc lập từng nhãn)", ha="center", va="center", fontsize=9.1, fontweight="bold", color=PALETTE.teal)

    headers = ["Violence", "Disturbing", "NSFW"]
    for j, h in enumerate(headers):
        ax.text(0.28 + j * 0.075, 0.752, h, ha="center", va="center", fontsize=8.0, fontweight="bold", color=PALETTE.text)

    sample_probs = [
        ("t=1", [0.04, 0.03, 0.02]),
        ("t=2", [0.89, 0.12, 0.05]),
        ("t=3", [0.92, 0.14, 0.04]),
        ("...", [None, None, None]),
        ("t=T", [0.06, 0.05, 0.03]),
    ]
    for r_idx, (t_lbl, vals) in enumerate(sample_probs):
        ry = 0.705 - r_idx * 0.045
        ax.text(0.242, ry, t_lbl, ha="left", va="center", fontsize=7.6, color=PALETTE.muted)
        for c_idx, val in enumerate(vals):
            cx = 0.28 + c_idx * 0.075
            if val is None:
                ax.text(cx, ry, "...", ha="center", va="center", fontsize=8.5, color=PALETTE.muted)
            else:
                high = val >= 0.5
                fc = "#2B1111" if high else PALETTE.panel
                ec = PALETTE.red if high else PALETTE.grid
                tc = PALETTE.red if high else PALETTE.text
                ax.add_patch(patches.Rectangle((cx - 0.028, ry - 0.016), 0.056, 0.032, facecolor=fc, edgecolor=ec, linewidth=0.9))
                ax.text(cx, ry, f"{val:.2f}", ha="center", va="center", fontsize=7.8, fontweight="bold" if high else "normal", color=tc)

    # --- RIGHT: MASKED BCE SUPERVISION MATRIX ---
    ax.add_patch(patches.FancyBboxPatch((0.515, 0.475), 0.455, 0.355, boxstyle="round,pad=0.005,rounding_size=0.012", facecolor=PALETTE.panel, edgecolor=PALETTE.yellow, linewidth=1.3))
    ax.text(0.7425, 0.805, "Ma trận Giám sát & Mặt nạ Gradient ($m_{il}$)", ha="center", va="center", fontsize=9.4, fontweight="bold", color=PALETTE.yellow)

    col_x = [0.685, 0.790, 0.895]
    for cx, h in zip(col_x, headers):
        ax.text(cx, 0.764, h, ha="center", va="center", fontsize=8.2, fontweight="bold", color=PALETTE.text)

    ds_rows = [
        ("XD-Violence [P1]", [("1 / 0  (m=1)", True), ("null (m=0)", False), ("null (m=0)", False)]),
        ("Elsagate [P5] + [P4]", [("null (m=0)", False), ("1 / 0  (m=1)", True), ("null (m=0)", False)]),
        ("Pornography-2k [P6]", [("null (m=0)", False), ("null (m=0)", False), ("1 / 0  (m=1)", True)]),
    ]
    for r_idx, (ds_name, cells) in enumerate(ds_rows):
        ry = 0.710 - r_idx * 0.062
        ax.text(0.530, ry, ds_name, ha="left", va="center", fontsize=8.2, fontweight="bold", color=PALETTE.text)
        for c_idx, (txt, active) in enumerate(cells):
            cx = col_x[c_idx]
            fc = "#0B241E" if active else "#16161B"
            ec = PALETTE.teal if active else PALETTE.muted
            tc = PALETTE.teal if active else PALETTE.muted
            ax.add_patch(patches.FancyBboxPatch((cx - 0.044, ry - 0.020), 0.088, 0.040, boxstyle="round,pad=0.002,rounding_size=0.006", facecolor=fc, edgecolor=ec, linewidth=1.1, linestyle="-" if active else ":"))
            ax.text(cx, ry, txt, ha="center", va="center", fontsize=7.6, fontweight="bold" if active else "normal", color=tc)

    ax.plot([0.530, 0.955], [0.542, 0.542], color=PALETTE.grid, linewidth=0.8)
    ax.text(0.7425, 0.506, "$\\mathcal{L}_l = \\frac{\\sum_i m_{il}\\,\\mathrm{BCE}(\\bar{p}_{il}^{\\mathrm{Top}\\text{-}K}, y_{il})}{\\max(1, \\sum_i m_{il})}$   (Chuẩn hóa theo từng nhãn $l$)", ha="center", va="center", fontsize=8.8, color=PALETTE.yellow)

    # --- BOTTOM SPLIT: OFFLINE TRAINING vs ONLINE INFERENCE ---
    ax.add_patch(patches.FancyArrowPatch((0.355, 0.485), (0.26, 0.415), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.blue, linewidth=1.35))
    ax.add_patch(patches.FancyArrowPatch((0.355, 0.485), (0.74, 0.415), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.teal, linewidth=1.35))

    # Offline Train Box
    ax.add_patch(patches.FancyBboxPatch((0.03, 0.135), 0.45, 0.275, boxstyle="round,pad=0.006,rounding_size=0.012", facecolor="#07121E", edgecolor=PALETTE.blue, linewidth=1.35))
    ax.text(0.255, 0.382, "LUỒNG HUẤN LUYỆN (Offline Training)", ha="center", va="center", fontsize=9.8, fontweight="bold", color=PALETTE.blue)
    ax.text(
        0.255,
        0.260,
        "1. Có sẵn trọn vẹn $T$ cửa sổ và nhãn tổng cấp video $y_{il}$\n"
        "2. Dùng $\\mathrm{Top}\\text{-}K$ MIL Pooling lấy $\\bar{p}_{il}^{\\mathrm{Top}\\text{-}K}$ cho mỗi nhãn $l$\n"
        "3. Tính Masked BCE với $m_{il} \\in \\{0, 1\\}$  $\\rightarrow$  Cập nhật trọng số\n"
        "    (Không ép nhãn chưa gán thành âm giả)",
        ha="center",
        va="center",
        fontsize=8.3,
        color=PALETTE.text,
        linespacing=1.5,
    )

    # Online Inference Box
    ax.add_patch(patches.FancyBboxPatch((0.515, 0.145), 0.455, 0.27, boxstyle="round,pad=0.006,rounding_size=0.012", facecolor="#071713", edgecolor=PALETTE.teal, linewidth=1.35))
    ax.text(0.7425, 0.382, "LUỒNG SUY LUẬN THỰC TẾ (Online Inference)", ha="center", va="center", fontsize=9.8, fontweight="bold", color=PALETTE.teal)
    ax.text(
        0.7425,
        0.260,
        "1. Video chạy cuốn chiếu — KHÔNG biết tương lai, KHÔNG có nhãn tổng\n"
        "2. BỎ QUA $\\mathrm{Top}\\text{-}K$  $\\rightarrow$  Lấy trực tiếp $p_t = (p_{t,\\mathrm{V}}, p_{t,\\mathrm{D}}, p_{t,\\mathrm{N}})$\n"
        "3. Đẩy vào bộ lọc Hysteresis / Persistence Check trên Extension\n"
        "    (Nếu bất kỳ nhãn nào vượt ngưỡng $\\rightarrow$ Hard Block ngay)",
        ha="center",
        va="center",
        fontsize=8.3,
        color=PALETTE.text,
        linespacing=1.5,
    )

    # Bottom Callout
    ax.add_patch(patches.FancyBboxPatch((0.03, 0.03), 0.94, 0.075, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor=PALETTE.panel, edgecolor=PALETTE.red, linewidth=1.1))
    ax.text(
        0.50,
        0.0675,
        "Quy tắc sống còn:   Nhãn $\\mathrm{null}$ không bao giờ được điền $0$ — nếu gán $0$, mô hình sẽ học rằng mọi video Elsagate đều không có bạo lực",
        ha="center",
        va="center",
        fontsize=8.9,
        color=PALETTE.text,
    )

    return _save_figure(fig, "fig20_multilabel_masked_bce_matrix.png")


def main() -> None:
    """Generate Top-K MIL and Masked BCE diagrams."""
    configure_matplotlib()
    p19 = draw_fig19_mil_mean_vs_threshold_vs_topk()
    p20 = draw_fig20_multilabel_masked_bce_matrix()
    print(f"Generated: {p19}")
    print(f"Generated: {p20}")


if __name__ == "__main__":
    main()
