"""Render 3Blue1Brown-styled diagrams for Cross-Modal Attention Step 1: Conv1D & Positional Encoding."""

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


def _draw_sequence_matrix(
    ax: plt.Axes,
    x0: float,
    y0: float,
    n_steps: int,
    dim_height: float,
    col_w: float,
    gap: float,
    color: str,
    highlight_slice: tuple[int, int] | None = None,
) -> tuple[float, float]:
    """Draw a (T x d) sequence matrix as T vertical vector columns; return (total_w, x_right)."""
    for idx in range(n_steps):
        cx = x0 + idx * (col_w + gap)
        is_hi = highlight_slice is not None and highlight_slice[0] <= idx <= highlight_slice[1]
        edge = PALETTE.yellow if is_hi else color
        face = "#26210C" if is_hi else PALETTE.panel
        lw = 1.4 if is_hi else 0.95
        ax.add_patch(
            patches.Rectangle(
                (cx, y0),
                col_w,
                dim_height,
                facecolor=face,
                edgecolor=edge,
                linewidth=lw,
                zorder=4,
            )
        )
    total_w = n_steps * col_w + (n_steps - 1) * gap
    return total_w, x0 + total_w


def draw_fig11_conv1d_shape_and_kernel() -> Path:
    """Visualize shape projection (X_V, X_A -> d) and Conv1D sliding kernel mechanics."""
    fig, ax = plt.subplots(figsize=(14.0, 7.2), dpi=300)
    ax.set_xlim(0.0, 1.0)
    ax.set_ylim(0.0, 1.0)
    ax.axis("off")

    fig.text(
        0.5,
        0.955,
        "Bước 1a — $\\mathrm{Conv1D}$: Gom ngữ cảnh lân cận & Đồng bộ số chiều $d$",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.903,
        "Hai luồng $X_V$ và $X_A$ có số chiều khác nhau  $\\rightarrow$  Chiếu về cùng chiều chuẩn $d = 256$ để nhân được ma trận",
        ha="center",
        va="top",
        fontsize=10.5,
        fontweight="normal",
        color=PALETTE.blue,
    )

    # --- LEFT PANEL: Shape Transformation of X_V and X_A ---
    ax.text(0.04, 0.825, "A. Biến đổi kích thước (Shape Alignment)", ha="left", va="bottom", fontsize=11.0, fontweight="bold", color=PALETTE.yellow)

    # Row 1: Visual stream X_V (T_V x 1536 -> T_V x 256)
    yv = 0.63
    w_xv, xr_xv = _draw_sequence_matrix(ax, x0=0.045, y0=yv - 0.10, n_steps=6, dim_height=0.20, col_w=0.015, gap=0.005, color=PALETTE.blue)
    ax.text(0.045 + w_xv / 2, yv + 0.115, "$X_V$", ha="center", va="bottom", fontsize=10.5, fontweight="bold", color=PALETTE.blue)
    ax.text(0.045 + w_xv / 2, yv - 0.118, "$T_V \\times 1536$", ha="center", va="top", fontsize=9.2, color=PALETTE.muted)

    ax.add_patch(patches.FancyArrowPatch((xr_xv + 0.012, yv), (0.215, yv), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.blue, linewidth=1.3))

    ax.add_patch(
        patches.FancyBboxPatch((0.220, yv - 0.045), 0.115, 0.09, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor="#0B222B", edgecolor=PALETTE.blue, linewidth=1.2)
    )
    ax.text(0.2775, yv + 0.012, "$\\mathrm{Conv1D}_V$", ha="center", va="center", fontsize=9.8, fontweight="bold", color=PALETTE.blue)
    ax.text(0.2775, yv - 0.020, "$1536 \\rightarrow 256$", ha="center", va="center", fontsize=8.3, color=PALETTE.text)

    ax.add_patch(patches.FancyArrowPatch((0.342, yv), (0.378, yv), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.blue, linewidth=1.3))

    w_zv, xr_zv = _draw_sequence_matrix(ax, x0=0.385, y0=yv - 0.055, n_steps=6, dim_height=0.11, col_w=0.015, gap=0.005, color=PALETTE.blue)
    ax.text(0.385 + w_zv / 2, yv + 0.070, "$\\tilde{X}_V$", ha="center", va="bottom", fontsize=10.5, fontweight="bold", color=PALETTE.blue)
    ax.text(0.385 + w_zv / 2, yv - 0.072, "$T_V \\times 256$", ha="center", va="top", fontsize=9.2, color=PALETTE.blue, fontweight="bold")

    # Row 2: Audio stream X_A (T_A x 128 -> T_A x 256)
    ya = 0.30
    w_xa, xr_xa = _draw_sequence_matrix(ax, x0=0.045, y0=ya - 0.035, n_steps=8, dim_height=0.07, col_w=0.011, gap=0.004, color=PALETTE.teal)
    ax.text(0.045 + w_xa / 2, ya + 0.050, "$X_A$", ha="center", va="bottom", fontsize=10.5, fontweight="bold", color=PALETTE.teal)
    ax.text(0.045 + w_xa / 2, ya - 0.052, "$T_A \\times 128$", ha="center", va="top", fontsize=9.2, color=PALETTE.muted)

    ax.add_patch(patches.FancyArrowPatch((xr_xa + 0.012, ya), (0.215, ya), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.teal, linewidth=1.3))

    ax.add_patch(
        patches.FancyBboxPatch((0.220, ya - 0.045), 0.115, 0.09, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor="#0B241E", edgecolor=PALETTE.teal, linewidth=1.2)
    )
    ax.text(0.2775, ya + 0.012, "$\\mathrm{Conv1D}_A$", ha="center", va="center", fontsize=9.8, fontweight="bold", color=PALETTE.teal)
    ax.text(0.2775, ya - 0.020, "$128 \\rightarrow 256$", ha="center", va="center", fontsize=8.3, color=PALETTE.text)

    ax.add_patch(patches.FancyArrowPatch((0.342, ya), (0.378, ya), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.teal, linewidth=1.3))

    w_za, xr_za = _draw_sequence_matrix(ax, x0=0.385, y0=ya - 0.055, n_steps=8, dim_height=0.11, col_w=0.011, gap=0.004, color=PALETTE.teal)
    ax.text(0.385 + w_za / 2, ya + 0.070, "$\\tilde{X}_A$", ha="center", va="bottom", fontsize=10.5, fontweight="bold", color=PALETTE.teal)
    ax.text(0.385 + w_za / 2, ya - 0.072, "$T_A \\times 256$", ha="center", va="top", fontsize=9.2, color=PALETTE.teal, fontweight="bold")

    # Vertical divider between Panel A and Panel B
    ax.plot([0.535, 0.535], [0.16, 0.85], color=PALETTE.grid, linewidth=1.1, linestyle="-")

    # --- RIGHT PANEL: Inside Conv1D (Sliding Kernel k=3) ---
    ax.text(0.565, 0.825, "B. Bên trong $\\mathrm{Conv1D}$ ($\\text{kernel} = 3$)", ha="left", va="bottom", fontsize=11.0, fontweight="bold", color=PALETTE.teal)

    # Draw 5 input vectors [t-2, t-1, t, t+1, t+2] with kernel window highlighting [t-1, t, t+1]
    in_x0 = 0.585
    in_y0 = 0.54
    in_h = 0.19
    col_w_b = 0.042
    gap_b = 0.018
    labels_in = ["$t-2$", "$t-1$", "$t$", "$t+1$", "$t+2$"]

    for i, lbl in enumerate(labels_in):
        cx = in_x0 + i * (col_w_b + gap_b)
        in_win = 1 <= i <= 3
        col = PALETTE.yellow if in_win else PALETTE.blue
        face = "#26210C" if in_win else PALETTE.panel
        ax.add_patch(patches.Rectangle((cx, in_y0), col_w_b, in_h, facecolor=face, edgecolor=col, linewidth=1.3 if in_win else 0.9, zorder=4))
        ax.text(cx + col_w_b / 2, in_y0 + in_h / 2, lbl, ha="center", va="center", fontsize=9.2, fontweight="bold" if in_win else "normal", color=col, zorder=5)

    # Yellow sliding kernel bracket around [t-1, t, t+1]
    k_left = in_x0 + 1 * (col_w_b + gap_b) - 0.008
    k_w = 3 * col_w_b + 2 * gap_b + 0.016
    ax.add_patch(
        patches.FancyBboxPatch((k_left, in_y0 - 0.012), k_w, in_h + 0.024, boxstyle="round,pad=0.002,rounding_size=0.01", fill=False, edgecolor=PALETTE.yellow, linewidth=1.6, linestyle="--", zorder=6)
    )
    ax.text(k_left + k_w / 2, in_y0 + in_h + 0.025, "Cửa sổ trượt $k = 3$ (gom ngữ cảnh lân cận)", ha="center", va="bottom", fontsize=9.0, fontweight="bold", color=PALETTE.yellow)

    # Output vector at position t (dimension d = 256)
    out_x = in_x0 + 2 * (col_w_b + gap_b)
    out_y0 = 0.21
    out_h = 0.125
    ax.add_patch(patches.Rectangle((out_x, out_y0), col_w_b, out_h, facecolor="#0B241E", edgecolor=PALETTE.teal, linewidth=1.6, zorder=5))
    ax.text(out_x + col_w_b / 2, out_y0 + out_h / 2, "$\\tilde{x}_t$", ha="center", va="center", fontsize=10.5, fontweight="bold", color=PALETTE.teal, zorder=6)
    ax.text(out_x + col_w_b / 2, out_y0 - 0.018, "Chiều mới $d = 256$", ha="center", va="top", fontsize=9.0, fontweight="bold", color=PALETTE.teal)

    # Projection lines from [t-1, t, t+1] converging into out_t
    for i in (1, 2, 3):
        src_x = in_x0 + i * (col_w_b + gap_b) + col_w_b / 2
        ax.add_patch(
            patches.FancyArrowPatch(
                (src_x, in_y0 - 0.014),
                (out_x + col_w_b / 2, out_y0 + out_h + 0.006),
                arrowstyle="-|>,head_length=4.5,head_width=2.5",
                color=PALETTE.yellow,
                linewidth=1.2,
                alpha=0.85,
                zorder=4,
            )
        )
    ax.text(0.75, 0.435, "$\\sum W_j \\cdot x_{t+j} + b$", ha="left", va="center", fontsize=10.0, color=PALETTE.yellow, bbox={"facecolor": PALETTE.bg, "edgecolor": "none", "pad": 2.0})

    # Bottom Callout
    ax.add_patch(
        patches.FancyBboxPatch((0.04, 0.035), 0.92, 0.085, boxstyle="round,pad=0.006,rounding_size=0.012", facecolor=PALETTE.panel, edgecolor=PALETTE.blue, linewidth=1.2)
    )
    ax.text(
        0.50,
        0.0775,
        "Tác dụng kép của $\\mathrm{Conv1D}$:   (1) Trộn thông tin lân cận $[t-1, t, t+1]$ để mượt nhiễu   $+$   (2) Ép $X_V, X_A$ về cùng chiều $d = 256$",
        ha="center",
        va="center",
        fontsize=9.4,
        color=PALETTE.text,
    )

    return _save_figure(fig, "fig11_conv1d_shape_and_kernel.png")


def draw_fig12_positional_encoding_explained() -> Path:
    """Visualize Positional Encoding adding temporal sine/cosine fingerprints to X_tilde."""
    fig = plt.figure(figsize=(13.8, 6.8), dpi=300)
    fig.text(
        0.5,
        0.955,
        "Bước 1b — $\\mathrm{Positional\\ Encoding}$: Gắn dấu thời gian để biết thứ tự trước–sau",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.903,
        "Transformer xử lý song song mọi vị trí  $\\rightarrow$  Cần cộng ma trận $\\mathrm{PE}$ (sin/cos) để mỗi bước $t$ có tọa độ duy nhất",
        ha="center",
        va="top",
        fontsize=10.5,
        fontweight="normal",
        color=PALETTE.blue,
    )

    # Generate real Transformer Sinusoidal Positional Encoding matrix (T=16, d=64)
    t_len, d_dim = 16, 64
    pos = np.arange(t_len)[:, None]
    div_term = np.exp(np.arange(0, d_dim, 2) * (-np.log(10000.0) / d_dim))
    pe = np.zeros((t_len, d_dim), dtype=np.float32)
    pe[:, 0::2] = np.sin(pos * div_term)
    pe[:, 1::2] = np.cos(pos * div_term)

    # Synthetic feature matrix X_tilde and output X_hat = X_tilde + PE
    rng = np.random.default_rng(7)
    x_tilde = rng.normal(0.0, 0.55, (t_len, d_dim)).astype(np.float32)
    x_hat = x_tilde + 0.85 * pe

    # Top row: 3 matrices side by side (X_tilde + PE = X_hat)
    ax1 = fig.add_axes([0.05, 0.44, 0.24, 0.34])
    ax2 = fig.add_axes([0.38, 0.44, 0.24, 0.34])
    ax3 = fig.add_axes([0.71, 0.44, 0.24, 0.34])

    for axis, mat, title, col, sub in [
        (ax1, x_tilde, "Đặc trưng sau $\\mathrm{Conv1D}$ ($\\tilde{X}$)", PALETTE.blue, "Shape: $(T \\times d)$ — chưa biết thứ tự"),
        (ax2, pe, "Ma trận dấu thời gian ($\\mathrm{PE}$)", PALETTE.yellow, "Shape: $(T \\times d)$ — sóng sin/cos"),
        (ax3, x_hat, "Đầu vào Attention ($\\hat{X} = \\tilde{X} + \\mathrm{PE}$)", PALETTE.teal, "Giữ nguyên $(T \\times d)$ + dấu vị trí"),
    ]:
        axis.imshow(mat, aspect="auto", cmap="coolwarm", vmin=-1.3, vmax=1.3)
        axis.set_title(title, fontsize=10.2, fontweight="bold", color=col, pad=9)
        axis.set_yticks([0, 15])
        axis.set_yticklabels(["$t=0$", "$t=15$"], fontsize=8.5, color=PALETTE.muted)
        axis.set_xticks([0, 63])
        axis.set_xticklabels(["$0$", "$d$"], fontsize=8.5, color=PALETTE.muted)
        axis.tick_params(length=0)
        for sp in axis.spines.values():
            sp.set_edgecolor(col)
            sp.set_linewidth(1.2)
        axis.text(0.5, -0.14, sub, transform=axis.transAxes, ha="center", va="top", fontsize=8.6, color=PALETTE.text)

    # "+" and "=" operators between matrices
    fig.text(0.335, 0.61, "$+$", ha="center", va="center", fontsize=22, fontweight="bold", color=PALETTE.yellow)
    fig.text(0.665, 0.61, "$=$", ha="center", va="center", fontsize=22, fontweight="bold", color=PALETTE.teal)

    # Bottom panel: Plot 3 sine/cosine waves across t=0..15 to show how each position gets a unique signature
    ax_wave = fig.add_axes([0.09, 0.14, 0.82, 0.17])
    ax_wave.set_facecolor(PALETTE.panel)
    t_smooth = np.linspace(0, 15, 200)
    wave_specs = [
        (0, PALETTE.yellow, "Chiều $0$ (tần số cao)"),
        (8, PALETTE.blue, "Chiều $8$ (tần số trung)"),
        (24, PALETTE.teal, "Chiều $24$ (tần số thấp)"),
    ]
    for dim_i, col, lbl in wave_specs:
        freq = np.exp((dim_i // 2) * (-np.log(10000.0) / (d_dim / 2)))
        vals = np.sin(t_smooth * freq)
        ax_wave.plot(t_smooth, vals, color=col, linewidth=1.6, label=lbl, alpha=0.92)
        # Sampled dots at integer time steps t = 0..15
        ax_wave.scatter(np.arange(16), np.sin(np.arange(16) * freq), color=col, s=18, zorder=5)

    ax_wave.set_xlim(-0.3, 15.3)
    ax_wave.set_ylim(-1.25, 1.35)
    ax_wave.set_xticks([0, 5, 10, 15])
    ax_wave.set_xticklabels(["$t=0$", "$t=5$", "$t=10$", "$t=15$"], fontsize=8.8, color=PALETTE.muted)
    ax_wave.set_yticks([-1, 0, 1])
    ax_wave.set_yticklabels(["$-1$", "$0$", "$+1$"], fontsize=8.5, color=PALETTE.muted)
    ax_wave.tick_params(length=0)
    for sp in ax_wave.spines.values():
        sp.set_edgecolor(PALETTE.grid)
        sp.set_linewidth(1.0)
    ax_wave.set_title("Minh họa sóng $\\mathrm{PE}$: Mỗi mốc thời gian $t$ nhận một tổ hợp giá trị $(y_0, y_8, y_{24}, \\dots)$ duy nhất", loc="left", fontsize=9.5, fontweight="bold", color=PALETTE.yellow, pad=6)
    ax_wave.legend(loc="upper right", frameon=True, facecolor=PALETTE.bg, edgecolor=PALETTE.grid, fontsize=8.2, ncol=3)

    # Bottom Callout
    ax_call = fig.add_axes([0.09, 0.02, 0.82, 0.065])
    ax_call.set_xlim(0, 10)
    ax_call.set_ylim(0, 1)
    ax_call.axis("off")
    ax_call.add_patch(
        patches.FancyBboxPatch((0.02, 0.06), 9.96, 0.88, boxstyle="round,pad=0.02,rounding_size=0.14", facecolor=PALETTE.panel, edgecolor=PALETTE.teal, linewidth=1.1)
    )
    ax_call.text(
        5.0,
        0.5,
        "Kết thúc Bước 1:   $\\hat{X}_V \\in \\mathbb{R}^{T_V \\times d}$ và $\\hat{X}_A \\in \\mathbb{R}^{T_A \\times d}$ đã cùng chiều $d$, có thứ tự thời gian, sẵn sàng tạo $Q, K, V$",
        ha="center",
        va="center",
        fontsize=9.2,
        color=PALETTE.text,
    )

    return _save_figure(fig, "fig12_positional_encoding_explained.png")


def main() -> None:
    """Generate Conv1D and Positional Encoding diagrams."""
    configure_matplotlib()
    p11 = draw_fig11_conv1d_shape_and_kernel()
    p12 = draw_fig12_positional_encoding_explained()
    print(f"Generated: {p11}")
    print(f"Generated: {p12}")


if __name__ == "__main__":
    main()
