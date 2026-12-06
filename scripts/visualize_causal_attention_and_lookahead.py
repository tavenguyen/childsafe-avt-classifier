"""Render 3Blue1Brown-styled diagrams for Causal Cross-Modal Attention and Online Look-ahead Buffering."""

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


def draw_fig13_cross_modal_qkv_causal_mask() -> Path:
    """Draw Bước 2-3-4 (Q/K/V, Causal Attention Mask, Teacher-Student 1D Causal Conv)."""
    fig, ax = plt.subplots(figsize=(14.0, 7.6), dpi=300)
    ax.set_xlim(0.0, 1.0)
    ax.set_ylim(0.0, 1.0)
    ax.axis("off")

    fig.text(
        0.5,
        0.955,
        "Bước 2–4: Cross-Modal Attention ($Q, K, V$) & Khóa tương lai khi chạy trực tuyến",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.903,
        "Tại cửa sổ số $3$, cửa sổ $4$ và $5$ chưa tồn tại  $\\rightarrow$  Dùng Causal Mask ($-\\infty$) và Teacher–Student Causal Conv",
        ha="center",
        va="top",
        fontsize=10.5,
        fontweight="normal",
        color=PALETTE.blue,
    )

    # --- TOP FLOW: Step 2 (Q, K, V) -> Step 3 (Causal Softmax) -> Step 4 (Residual + Fusion) ---
    ax.text(0.04, 0.835, "A. Luồng tính toán Bước 2–3–4 (Chiều Visual $\\rightarrow$ Audio)", ha="left", va="bottom", fontsize=10.8, fontweight="bold", color=PALETTE.yellow)

    # Step 2: Q_V and K_A, V_A
    ax.add_patch(patches.FancyBboxPatch((0.04, 0.69), 0.14, 0.10, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor="#0B222B", edgecolor=PALETTE.blue, linewidth=1.2))
    ax.text(0.11, 0.755, "$\\hat{X}_V \\rightarrow Q_V$", ha="center", va="center", fontsize=10.2, fontweight="bold", color=PALETTE.blue)
    ax.text(0.11, 0.715, "Người đi hỏi", ha="center", va="center", fontsize=8.3, color=PALETTE.muted)

    ax.add_patch(patches.FancyBboxPatch((0.04, 0.55), 0.14, 0.10, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor="#0B241E", edgecolor=PALETTE.teal, linewidth=1.2))
    ax.text(0.11, 0.615, "$\\hat{X}_A \\rightarrow K_A, V_A$", ha="center", va="center", fontsize=10.2, fontweight="bold", color=PALETTE.teal)
    ax.text(0.11, 0.575, "Kho chứa thông tin", ha="center", va="center", fontsize=8.3, color=PALETTE.muted)

    # Arrows into Attention Equation
    ax.add_patch(patches.FancyArrowPatch((0.188, 0.74), (0.245, 0.695), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.blue, linewidth=1.3))
    ax.add_patch(patches.FancyArrowPatch((0.188, 0.60), (0.245, 0.645), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.teal, linewidth=1.3))

    # Step 3: Causal Attention Equation Box
    ax.add_patch(patches.FancyBboxPatch((0.250, 0.575), 0.30, 0.19, boxstyle="round,pad=0.006,rounding_size=0.012", facecolor=PALETTE.panel, edgecolor=PALETTE.yellow, linewidth=1.3))
    ax.text(0.40, 0.725, "Bước 3: Chú ý nhân quả", ha="center", va="center", fontsize=10.0, fontweight="bold", color=PALETTE.yellow)
    ax.text(0.40, 0.655, "$\\mathrm{Softmax}\\!\\left(\\frac{Q_V K_A^\\top}{\\sqrt{d_k}} + M_{\\mathrm{causal}}\\right) V_A$", ha="center", va="center", fontsize=11.0, color=PALETTE.text)
    ax.text(0.40, 0.598, "Gán $-\\infty$ cho tương lai ($j > i$) $\\rightarrow$ Softmax $= 0$", ha="center", va="center", fontsize=8.3, color=PALETTE.red)

    # Arrow to Step 4
    ax.add_patch(patches.FancyArrowPatch((0.558, 0.67), (0.605, 0.67), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.teal, linewidth=1.4))

    # Step 4: Residual + LayerNorm + FFN
    ax.add_patch(patches.FancyBboxPatch((0.610, 0.585), 0.21, 0.17, boxstyle="round,pad=0.006,rounding_size=0.012", facecolor=PALETTE.panel, edgecolor=PALETTE.teal, linewidth=1.2))
    ax.text(0.715, 0.715, "Bước 4: Cộng dư & Hợp nhất", ha="center", va="center", fontsize=9.8, fontweight="bold", color=PALETTE.teal)
    ax.text(0.715, 0.655, "$\\hat{X}_V + \\mathrm{Attn}_{A\\rightarrow V}$\n$\\rightarrow \\mathrm{LayerNorm} + \\mathrm{FFN}$", ha="center", va="center", fontsize=9.0, color=PALETTE.text, linespacing=1.4)

    ax.add_patch(patches.FancyArrowPatch((0.828, 0.67), (0.865, 0.67), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.teal, linewidth=1.4))

    ax.add_patch(patches.FancyBboxPatch((0.870, 0.605), 0.09, 0.13, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor="#0B241E", edgecolor=PALETTE.teal, linewidth=1.3))
    ax.text(0.915, 0.685, "$Z_{A\\rightarrow V}$", ha="center", va="center", fontsize=11.5, fontweight="bold", color=PALETTE.teal)
    ax.text(0.915, 0.635, "Chiều $T_V \\times d$", ha="center", va="center", fontsize=8.2, color=PALETTE.text)

    # Horizontal divider
    ax.plot([0.04, 0.96], [0.515, 0.515], color=PALETTE.grid, linewidth=1.0)

    # --- BOTTOM LEFT: 5x5 Causal Attention Mask Matrix ---
    ax.text(0.04, 0.47, "B. Mặt nạ nhân quả ($M_{\\mathrm{causal}}$) tại cửa sổ $i = 3$", ha="left", va="bottom", fontsize=10.5, fontweight="bold", color=PALETTE.yellow)

    grid_x0, grid_y0 = 0.09, 0.14
    cell = 0.056
    n = 5
    for i in range(n):  # Visual row (1..5), top to bottom
        row_y = grid_y0 + (n - 1 - i) * cell
        ax.text(grid_x0 - 0.012, row_y + cell / 2, f"$V_{{{i+1}}}$", ha="right", va="center", fontsize=9.2, fontweight="bold", color=PALETTE.yellow if i == 2 else PALETTE.blue)
        for j in range(n):  # Audio col (1..5)
            col_x = grid_x0 + j * cell
            if i == 0:
                ax.text(col_x + cell / 2, grid_y0 + n * cell + 0.012, f"$A_{{{j+1}}}$", ha="center", va="bottom", fontsize=9.2, fontweight="bold", color=PALETTE.teal)

            is_future = j > i
            is_active_row = i == 2 and not is_future
            if is_future:
                face, edge, txt, tcol = "#2B1111", PALETTE.red, "$-\\infty$", PALETTE.red
            elif is_active_row:
                face, edge, txt, tcol = "#12382D", PALETTE.yellow, f"$w_{{3{j+1}}}$", PALETTE.yellow
            else:
                face, edge, txt, tcol = PALETTE.panel, PALETTE.grid, "$\\checkmark$", PALETTE.teal

            ax.add_patch(patches.Rectangle((col_x, row_y), cell - 0.004, cell - 0.004, facecolor=face, edgecolor=edge, linewidth=1.2 if is_active_row else 0.8))
            ax.text(col_x + (cell - 0.004) / 2, row_y + (cell - 0.004) / 2, txt, ha="center", va="center", fontsize=8.8, fontweight="bold" if is_active_row else "normal", color=tcol)

    ax.text(grid_x0 + n * cell + 0.018, grid_y0 + 2.5 * cell, "Cửa sổ $V_3$ chỉ nhìn\nđược $A_1, A_2, A_3$.\n$A_4, A_5 \\rightarrow 0$!", ha="left", va="center", fontsize=8.8, color=PALETTE.yellow, linespacing=1.45)

    # Vertical divider
    ax.plot([0.525, 0.525], [0.12, 0.49], color=PALETTE.grid, linewidth=1.0)

    # --- BOTTOM RIGHT: 1D Causal Conv + Knowledge Distillation (XD-Violence) ---
    ax.text(0.55, 0.47, "C. 1D Causal Conv + Chưng cất tri thức (XD-Violence)", ha="left", va="bottom", fontsize=10.5, fontweight="bold", color=PALETTE.teal)

    # Teacher box (Offline)
    ax.add_patch(patches.FancyBboxPatch((0.555, 0.315), 0.39, 0.11, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor=PALETTE.panel, edgecolor=PALETTE.blue, linewidth=1.2))
    ax.text(0.75, 0.39, "Thầy (Teacher — HL-Net Offline)", ha="center", va="center", fontsize=9.6, fontweight="bold", color=PALETTE.blue)
    ax.text(0.75, 0.345, "Nhìn toàn bộ video $[1 \\dots T]$ $\\rightarrow$ Dự đoán chuẩn $C^P$", ha="center", va="center", fontsize=8.6, color=PALETTE.text)

    # Student box (Online Causal Left-Padding)
    ax.add_patch(patches.FancyBboxPatch((0.555, 0.14), 0.39, 0.11, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor="#0B241E", edgecolor=PALETTE.teal, linewidth=1.3))
    ax.text(0.75, 0.215, "Trò (Student — HLC Approximator Online)", ha="center", va="center", fontsize=9.6, fontweight="bold", color=PALETTE.teal)
    ax.text(0.75, 0.17, "Đệm trái (Left-Pad): chỉ nhìn $[t-k, \\dots, t]$ để chạy trực tuyến", ha="center", va="center", fontsize=8.6, color=PALETTE.text)

    # Distillation arrow Teacher -> Student
    ax.add_patch(patches.FancyArrowPatch((0.75, 0.310), (0.75, 0.258), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.yellow, linewidth=1.5))
    ax.text(0.765, 0.284, "Chưng cất $\\mathcal{L}_{\\mathrm{Distill}}$", ha="left", va="center", fontsize=9.0, fontweight="bold", color=PALETTE.yellow)

    # Bottom Callout
    ax.add_patch(patches.FancyBboxPatch((0.04, 0.025), 0.92, 0.068, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor=PALETTE.panel, edgecolor=PALETTE.blue, linewidth=1.1))
    ax.text(
        0.50,
        0.059,
        "Ví dụ lệch pha:   Súng nổ ở cửa sổ $3$ (Audio báo ngay)   |   Hình bạo lực tới cửa sổ $4$ mới hiện $\\rightarrow$ $V_4$ nhìn ngược quá khứ lấy tiếng súng ở $A_3$",
        ha="center",
        va="center",
        fontsize=8.9,
        color=PALETTE.text,
    )

    return _save_figure(fig, "fig13_cross_modal_qkv_causal_mask.png")


def draw_fig14_online_avt_pipeline_and_lookahead() -> Path:
    """Draw combined Audio-Visual-Transcript pipeline + Extension Look-ahead Buffering timeline."""
    fig, ax = plt.subplots(figsize=(14.0, 7.8), dpi=300)
    ax.set_xlim(0.0, 1.0)
    ax.set_ylim(0.0, 1.0)
    ax.axis("off")

    fig.text(
        0.5,
        0.955,
        "Pipeline Audio–Visual–Transcript & Cơ chế Look-ahead Buffering trên Extension",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.903,
        "Audio & Visual hợp nhất qua Cross-Modal Attention, chạy song song Transcript, đón đầu thanh phát vài giây",
        ha="center",
        va="top",
        fontsize=10.5,
        fontweight="normal",
        color=PALETTE.blue,
    )

    # --- TOP PANEL: Audio-Visual-Transcript Pipeline ---
    ax.text(0.04, 0.84, "A. Kiến trúc 3 luồng xử lý cho mỗi cửa sổ trượt $W$", ha="left", va="bottom", fontsize=10.8, fontweight="bold", color=PALETTE.yellow)

    # Input window box
    ax.add_patch(patches.FancyBboxPatch((0.04, 0.56), 0.13, 0.24, boxstyle="round,pad=0.006,rounding_size=0.012", facecolor=PALETTE.panel, edgecolor=PALETTE.yellow, linewidth=1.2))
    ax.text(0.105, 0.71, "Cửa sổ $W$\n(ví dụ $[20\\text{s}–25\\text{s}]$)", ha="center", va="center", fontsize=9.4, fontweight="bold", color=PALETTE.yellow, linespacing=1.4)
    ax.text(0.105, 0.61, "16 frames + Audio\n16 kHz + Transcript", ha="center", va="center", fontsize=8.2, color=PALETTE.muted, linespacing=1.35)

    # 3 parallel branches
    branches = [
        (0.765, "Visual: VideoMAE + CLIP", "$16\\times3\\times224\\times224 \\rightarrow 1\\times768$", PALETTE.blue),
        (0.665, "Audio: Log-Mel + AST", "$16\\text{ kHz} \\rightarrow 1\\times768$", PALETTE.teal),
        (0.555, "Transcript: Faster-Whisper", "ASR + Toxic Classifier", PALETTE.orange),
    ]
    # Dashed zone box: Frozen Extractors
    ax.add_patch(
        patches.FancyBboxPatch(
            (0.228, 0.508),
            0.254,
            0.305,
            boxstyle="round,pad=0.004,rounding_size=0.012",
            fill=False,
            edgecolor=PALETTE.muted,
            linewidth=1.1,
            linestyle="--",
            zorder=2,
        )
    )
    ax.text(0.355, 0.822, "Frozen (Đóng băng — Không train)", ha="center", va="bottom", fontsize=8.3, color=PALETTE.muted)

    # Dashed zone box: Trainable Head
    ax.add_patch(
        patches.FancyBboxPatch(
            (0.525, 0.628),
            0.240,
            0.185,
            boxstyle="round,pad=0.004,rounding_size=0.012",
            fill=False,
            edgecolor=PALETTE.yellow,
            linewidth=1.2,
            linestyle="--",
            zorder=2,
        )
    )
    ax.text(0.645, 0.822, "Trainable (Tự huấn luyện)", ha="center", va="bottom", fontsize=8.3, fontweight="bold", color=PALETTE.yellow)

    for by, btitle, bsub, bcol in branches:
        ax.add_patch(patches.FancyArrowPatch((0.178, 0.68), (0.235, by), arrowstyle="-|>,head_length=4.5,head_width=2.6", color=bcol, linewidth=1.2))
        ax.add_patch(patches.FancyBboxPatch((0.24, by - 0.036), 0.23, 0.072, boxstyle="round,pad=0.004,rounding_size=0.009", facecolor=PALETTE.panel, edgecolor=bcol, linewidth=1.2))
        ax.text(0.355, by + 0.011, btitle, ha="center", va="center", fontsize=9.1, fontweight="bold", color=bcol)
        ax.text(0.355, by - 0.017, bsub, ha="center", va="center", fontsize=8.0, color=PALETTE.text)

    # Cross-Modal Attention for Visual + Audio
    ax.add_patch(patches.FancyArrowPatch((0.478, 0.765), (0.535, 0.725), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.blue, linewidth=1.3))
    ax.add_patch(patches.FancyArrowPatch((0.478, 0.665), (0.535, 0.705), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.teal, linewidth=1.3))

    ax.add_patch(patches.FancyBboxPatch((0.54, 0.645), 0.21, 0.14, boxstyle="round,pad=0.006,rounding_size=0.012", facecolor="#0B222B", edgecolor=PALETTE.blue, linewidth=1.3))
    ax.text(0.645, 0.738, "Cross-Modal Attention", ha="center", va="center", fontsize=9.8, fontweight="bold", color=PALETTE.blue)
    ax.text(0.645, 0.688, "Causal Mask ($-\\infty$)\nKiểm chứng chéo A–V", ha="center", va="center", fontsize=8.3, color=PALETTE.text, linespacing=1.35)

    # Transcript bypasses Cross-Modal straight to Decision Queue
    ax.add_patch(patches.FancyArrowPatch((0.478, 0.555), (0.785, 0.555), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.orange, linewidth=1.3))
    ax.text(0.635, 0.573, "Toxic Speech (nhánh song song)", ha="center", va="bottom", fontsize=8.2, color=PALETTE.orange)

    # Cross-Modal -> Decision Queue
    ax.add_patch(patches.FancyArrowPatch((0.758, 0.715), (0.785, 0.685), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.teal, linewidth=1.3))

    # Decision Queue Box
    ax.add_patch(patches.FancyBboxPatch((0.79, 0.535), 0.17, 0.24, boxstyle="round,pad=0.006,rounding_size=0.012", facecolor="#2B1111", edgecolor=PALETTE.red, linewidth=1.3))
    ax.text(0.875, 0.72, "Hàng đợi quyết định", ha="center", va="center", fontsize=9.6, fontweight="bold", color=PALETTE.red)
    ax.text(0.875, 0.645, "Hard Block\n(3 nhãn nặng)", ha="center", va="center", fontsize=8.4, color=PALETTE.text, linespacing=1.35)
    ax.text(0.875, 0.57, "Soft Intervention\n(chỉ Toxic Speech)", ha="center", va="center", fontsize=8.2, color=PALETTE.orange, linespacing=1.35)

    # Divider
    ax.plot([0.04, 0.96], [0.475, 0.475], color=PALETTE.grid, linewidth=1.0)

    # --- BOTTOM PANEL: Look-ahead Buffering Timeline on Extension ---
    ax.text(0.04, 0.425, "B. Cơ chế Look-ahead Buffering: Luôn xử lý đón đầu thanh thời gian", ha="left", va="bottom", fontsize=10.8, fontweight="bold", color=PALETTE.teal)

    t_min, t_max = 0.0, 32.0
    xl, xr = 0.06, 0.94

    def tx(t: float) -> float:
        return xl + (t - t_min) / (t_max - t_min) * (xr - xl)

    y_line = 0.25
    ax.plot([xl, xr], [y_line, y_line], color=PALETTE.grid, linewidth=4.0, solid_capstyle="round")

    # Safe Start UX at 0s
    ax.scatter([tx(0.0)], [y_line], color=PALETTE.yellow, s=70, zorder=8)
    ax.text(tx(0.0), y_line - 0.045, "$0\\text{s}$\nSafe Start UX\n(Tạm dừng $1\\text{–}2\\text{s}$)", ha="center", va="top", fontsize=8.2, color=PALETTE.yellow, linespacing=1.3)

    # Buffered zone 15s -> 30s
    ax.add_patch(patches.FancyBboxPatch((tx(15.0), y_line - 0.025), tx(30.0) - tx(15.0), 0.05, boxstyle="round,pad=0.002,rounding_size=0.006", facecolor="#0B222B", edgecolor=PALETTE.blue, linewidth=1.2, zorder=3))
    ax.text(tx(27.5), y_line + 0.045, "Buffer tải sẵn ($15\\text{s} \\rightarrow 30\\text{s}$)", ha="center", va="bottom", fontsize=8.5, color=PALETTE.blue)

    # Active Playhead at 15s
    ax.scatter([tx(15.0)], [y_line], color=PALETTE.orange, s=85, zorder=9)
    ax.text(tx(15.0), y_line - 0.045, "$15\\text{s}$\nNgười dùng đang xem\n(Playhead)", ha="center", va="top", fontsize=8.4, fontweight="bold", color=PALETTE.orange, linespacing=1.3)

    # Sent Window [20s - 25s]
    ax.add_patch(patches.FancyBboxPatch((tx(20.0), y_line - 0.032), tx(25.0) - tx(20.0), 0.064, boxstyle="round,pad=0.002,rounding_size=0.006", facecolor="#0B241E", edgecolor=PALETTE.teal, linewidth=1.6, zorder=5))
    ax.text(tx(22.5), y_line + 0.095, "Gửi đoạn $[20\\text{s}–25\\text{s}]$ về Server\n(Phân tích xong khi người xem ở $15\\text{s}–16\\text{s}$)", ha="center", va="bottom", fontsize=8.6, fontweight="bold", color=PALETTE.teal, linespacing=1.35)
    ax.plot([tx(22.5), tx(22.5)], [y_line + 0.035, y_line + 0.088], color=PALETTE.teal, linestyle="--", linewidth=1.1)

    # Danger at 22s & Hard Block queued at 21.5s
    ax.scatter([tx(22.0)], [y_line], color=PALETTE.red, marker="X", s=90, zorder=10)
    ax.plot([tx(21.5), tx(21.5)], [y_line - 0.06, y_line + 0.045], color=PALETTE.red, linewidth=2.0, zorder=9)
    ax.text(tx(21.5), y_line - 0.068, "Khóa Hard Block tại $21.5\\text{s}$\ntrước cảnh độc hại ở $22\\text{s}$", ha="center", va="top", fontsize=8.4, fontweight="bold", color=PALETTE.red, linespacing=1.3)

    # Bottom Callout
    ax.add_patch(patches.FancyBboxPatch((0.04, 0.02), 0.92, 0.065, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor=PALETTE.panel, edgecolor=PALETTE.teal, linewidth=1.1))
    ax.text(
        0.50,
        0.0525,
        "Nguyên tắc thời gian thực:   Độ trễ suy luận $T_{\\mathrm{total}}$ nhỏ hơn khoảng nhìn trước  $\\rightarrow$  Không giật hình và chặn kịp trước khi mắt trẻ thấy",
        ha="center",
        va="center",
        fontsize=8.9,
        color=PALETTE.text,
    )

    return _save_figure(fig, "fig14_online_avt_pipeline_and_lookahead.png")


def draw_fig15_frozen_vs_trainable_split() -> Path:
    """Draw 3B1B diagram splitting Frozen Feature Extractors vs Trainable Moderation Stack."""
    fig, ax = plt.subplots(figsize=(14.0, 7.2), dpi=300)
    ax.set_xlim(0.0, 1.0)
    ax.set_ylim(0.0, 1.0)
    ax.axis("off")

    fig.text(
        0.5,
        0.955,
        "Ranh giới Huấn luyện: Phần Đóng băng (Frozen) vs Phần Tự huấn luyện (Trainable)",
        ha="center",
        va="top",
        fontsize=15.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.903,
        "VideoMAE, CLIP và AST chỉ chạy 1 lần rút trích vector  $\\rightarrow$  Từ $\\mathrm{Conv1D}$ đến MIL Head học trực tiếp trên dữ liệu đồ án",
        ha="center",
        va="top",
        fontsize=10.5,
        fontweight="normal",
        color=PALETTE.blue,
    )

    # --- LEFT ZONE: FROZEN ---
    ax.add_patch(
        patches.FancyBboxPatch((0.035, 0.17), 0.285, 0.67, boxstyle="round,pad=0.008,rounding_size=0.015", facecolor="#080A0F", edgecolor=PALETTE.muted, linewidth=1.3, linestyle="--")
    )
    ax.text(0.1775, 0.805, "1. PHẦN ĐÓNG BĂNG (FROZEN)", ha="center", va="center", fontsize=10.2, fontweight="bold", color=PALETTE.muted)
    ax.text(0.1775, 0.768, "Chạy 1 lần rút trích vector — KHÔNG train", ha="center", va="center", fontsize=8.4, color=PALETTE.muted)

    # Frozen Visual Box
    ax.add_patch(patches.FancyBboxPatch((0.055, 0.53), 0.245, 0.17, boxstyle="round,pad=0.006,rounding_size=0.012", facecolor=PALETTE.panel, edgecolor=PALETTE.blue, linewidth=1.2))
    ax.text(0.1775, 0.648, "Nhánh Visual", ha="center", va="center", fontsize=10.0, fontweight="bold", color=PALETTE.blue)
    ax.text(0.1775, 0.585, "VideoMAE + CLIP/SigLIP\n(Nhìn vật thể & chuyển động)", ha="center", va="center", fontsize=8.5, color=PALETTE.text, linespacing=1.4)

    # Frozen Audio Box
    ax.add_patch(patches.FancyBboxPatch((0.055, 0.28), 0.245, 0.17, boxstyle="round,pad=0.006,rounding_size=0.012", facecolor=PALETTE.panel, edgecolor=PALETTE.teal, linewidth=1.2))
    ax.text(0.1775, 0.398, "Nhánh Audio", ha="center", va="center", fontsize=10.0, fontweight="bold", color=PALETTE.teal)
    ax.text(0.1775, 0.335, "AST / CLAP / VGGish\n(Nghe tiếng động nói chung)", ha="center", va="center", fontsize=8.5, color=PALETTE.text, linespacing=1.4)

    ax.text(0.1775, 0.215, "Lưu sẵn vector $X_V, X_A$ ra ổ đĩa", ha="center", va="center", fontsize=8.8, fontweight="bold", color=PALETTE.yellow)

    # Arrows crossing boundary (Frozen -> Trainable)
    ax.add_patch(patches.FancyArrowPatch((0.308, 0.615), (0.378, 0.555), arrowstyle="-|>,head_length=5.5,head_width=3.2", color=PALETTE.blue, linewidth=1.6))
    ax.add_patch(patches.FancyArrowPatch((0.308, 0.365), (0.378, 0.455), arrowstyle="-|>,head_length=5.5,head_width=3.2", color=PALETTE.teal, linewidth=1.6))

    # --- RIGHT ZONE: TRAINABLE ---
    ax.add_patch(
        patches.FancyBboxPatch((0.36, 0.17), 0.605, 0.67, boxstyle="round,pad=0.008,rounding_size=0.015", facecolor="#09151A", edgecolor=PALETTE.yellow, linewidth=1.5, linestyle="-")
    )
    ax.text(0.6625, 0.805, "2. PHẦN TỰ HUẤN LUYỆN (TRAINABLE — BỘ NÃO KIỂM DUYỆT)", ha="center", va="center", fontsize=10.2, fontweight="bold", color=PALETTE.yellow)
    ax.text(0.6625, 0.768, "Cập nhật trọng số trên XD-Violence + Elsagate + Pornography-2k + Disturbed YT Kids", ha="center", va="center", fontsize=8.3, color=PALETTE.text)

    # 4 Trainable stages (2x2 or horizontal 4 cards)
    stages = [
        (0.382, 0.535, "Tầng 1: Chiếu chuỗi", "$\\mathrm{Conv1D}$ + Linear Proj.\nĐồng bộ về chiều $d$", PALETTE.blue),
        (0.678, 0.535, "Tầng 2: Hợp nhất chéo", "Causal Cross-Modal Attn\nHọc $W_Q, W_K, W_V$ + FFN", PALETTE.yellow),
        (0.382, 0.245, "Tầng 3: Thời gian nhân quả", "1D Causal Conv / Transformer\nXâu chuỗi quá khứ–hiện tại", PALETTE.teal),
        (0.678, 0.245, "Tầng 4: MIL Head (3 nhãn)", "Sigmoid + Top-K MIL Pooling\n+ Masked BCE Loss", PALETTE.red),
    ]
    cw, ch = 0.265, 0.175
    for sx, sy, stitle, sbody, scol in stages:
        ax.add_patch(patches.FancyBboxPatch((sx, sy), cw, ch, boxstyle="round,pad=0.006,rounding_size=0.012", facecolor=PALETTE.panel, edgecolor=scol, linewidth=1.3))
        ax.text(sx + cw / 2, sy + ch - 0.038, stitle, ha="center", va="center", fontsize=9.8, fontweight="bold", color=scol)
        ax.text(sx + cw / 2, sy + 0.058, sbody, ha="center", va="center", fontsize=8.6, color=PALETTE.text, linespacing=1.45)

    # Flow arrows among the 4 trainable stages: 1 -> 2 -> 3 -> 4
    ax.add_patch(patches.FancyArrowPatch((0.382 + cw + 0.005, 0.622), (0.673, 0.622), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.yellow, linewidth=1.4))
    ax.add_patch(
        patches.FancyArrowPatch(
            (0.678 + cw / 2, 0.530),
            (0.382 + cw / 2, 0.426),
            connectionstyle="arc3,rad=0.12",
            arrowstyle="-|>,head_length=5,head_width=3",
            color=PALETTE.teal,
            linewidth=1.4,
        )
    )
    ax.add_patch(patches.FancyArrowPatch((0.382 + cw + 0.005, 0.332), (0.673, 0.332), arrowstyle="-|>,head_length=5,head_width=3", color=PALETTE.red, linewidth=1.4))

    # Bottom Callout
    ax.add_patch(patches.FancyBboxPatch((0.035, 0.03), 0.93, 0.08, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor=PALETTE.panel, edgecolor=PALETTE.teal, linewidth=1.1))
    ax.text(
        0.50,
        0.07,
        "Tóm gọn:   Frozen (VideoMAE / CLIP / AST) làm \"người phiên dịch thô\"   |   Trainable (Cross-Modal + Causal Temporal + MIL Head) học tiêu chuẩn rủi ro của đồ án",
        ha="center",
        va="center",
        fontsize=9.0,
        color=PALETTE.text,
    )

    return _save_figure(fig, "fig15_frozen_vs_trainable_split.png")


def main() -> None:
    """Generate Causal Cross-Modal Attention and Look-ahead Buffering diagrams."""
    configure_matplotlib()
    p13 = draw_fig13_cross_modal_qkv_causal_mask()
    p14 = draw_fig14_online_avt_pipeline_and_lookahead()
    p15 = draw_fig15_frozen_vs_trainable_split()
    print(f"Generated: {p13}")
    print(f"Generated: {p14}")
    print(f"Generated: {p15}")


if __name__ == "__main__":
    main()
