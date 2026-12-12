"""Render Training Blueprint diagrams (fig01, fig02, fig05) in 3Blue1Brown style."""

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
    panel_alt: str = "#131926"
    grid: str = "#272D42"
    text: str = "#EAECEF"
    muted: str = "#888888"
    blue: str = "#58C4DD"
    yellow: str = "#F4D03F"
    teal: str = "#5CD0B3"
    red: str = "#FC6255"
    orange: str = "#FF862F"


P = Palette()
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "concepts" / "training" / "assets"


def configure_matplotlib() -> None:
    """Apply consistent typography, Computer Modern mathfont, and black-theme defaults."""
    plt.rcParams.update(
        {
            "font.sans-serif": ["Segoe UI", "DejaVu Sans", "Arial"],
            "mathtext.fontset": "cm",
            "axes.unicode_minus": False,
            "figure.facecolor": P.bg,
            "axes.facecolor": P.bg,
            "savefig.facecolor": P.bg,
            "text.color": P.text,
        }
    )


def _save_figure(fig: plt.Figure, filename: str) -> Path:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / filename
    fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.22, facecolor=P.bg)
    plt.close(fig)
    return out_path


def _zone(
    ax: plt.Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    subtitle: str,
    edge: str,
    face: str = "#06090F",
) -> None:
    ax.add_patch(
        patches.FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.004,rounding_size=0.015",
            facecolor=face,
            edgecolor=edge,
            linewidth=1.35,
            linestyle="--",
            zorder=1,
        )
    )
    ax.text(x + w / 2, y + h - 0.032, title, ha="center", va="center", fontsize=10.5, fontweight="bold", color=edge, zorder=3)
    if subtitle:
        ax.text(x + w / 2, y + h - 0.065, subtitle, ha="center", va="center", fontsize=8.0, color=P.muted, zorder=3)


def _node(
    ax: plt.Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    body: str,
    edge: str,
    face: str = P.panel,
    title_fs: float = 9.0,
    body_fs: float = 7.8,
) -> None:
    ax.add_patch(
        patches.FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.003,rounding_size=0.012",
            facecolor=face,
            edgecolor=edge,
            linewidth=1.25,
            zorder=4,
        )
    )
    if body:
        ax.text(x + w / 2, y + h * 0.69, title, ha="center", va="center", fontsize=title_fs, fontweight="bold", color=edge, zorder=5)
        ax.text(x + w / 2, y + h * 0.30, body, ha="center", va="center", fontsize=body_fs, color=P.text, linespacing=1.32, zorder=5)
    else:
        ax.text(x + w / 2, y + h * 0.50, title, ha="center", va="center", fontsize=title_fs, fontweight="bold", color=edge, zorder=5)


def _arrow(
    ax: plt.Axes,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    color: str = P.blue,
    label: str = "",
    lx: float | None = None,
    ly: float | None = None,
    lw: float = 1.6,
    rad: float = 0.0,
) -> None:
    ax.annotate(
        "",
        xy=(x2, y2),
        xytext=(x1, y1),
        arrowprops={
            "arrowstyle": "-|>,head_length=0.5,head_width=0.28",
            "color": color,
            "lw": lw,
            "connectionstyle": f"arc3,rad={rad}",
        },
        zorder=6,
    )
    if label:
        tx = (x1 + x2) / 2 if lx is None else lx
        ty = (y1 + y2) / 2 if ly is None else ly
        ax.text(
            tx,
            ty,
            label,
            ha="center",
            va="center",
            fontsize=7.6,
            color=color,
            bbox={"boxstyle": "round,pad=0.22", "facecolor": P.bg, "edgecolor": "none", "alpha": 0.9},
            zorder=7,
        )


def _callout(ax: plt.Axes, x: float, y: float, w: float, h: float, text: str, edge: str = P.teal, face: str = "#0B1E1B") -> None:
    ax.add_patch(
        patches.FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.003,rounding_size=0.01",
            facecolor=face,
            edgecolor=edge,
            linewidth=1.15,
            zorder=4,
        )
    )
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=8.4, color=P.text, zorder=5)


def render_fig01_end_to_end_blueprint() -> Path:
    """Fig 01: End-to-End 2-Stage Training & Extraction Blueprint across 4 infra zones."""
    fig, ax = plt.subplots(figsize=(15.5, 8.2))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    ax.text(
        0.5,
        0.962,
        "Chiến lược Huấn luyện & Trích xuất Đặc trưng End-to-End (2 Giai đoạn)",
        ha="center",
        va="center",
        fontsize=14.5,
        fontweight="bold",
        color=P.text,
    )
    ax.text(
        0.5,
        0.925,
        r"Tách biệt Frozen Backbones (chạy 1 lần: $157.73\ \mathrm{GB} \rightarrow \sim 1.5\text{–}3\ \mathrm{GB}$) và Trainable Causal Core ($\sim 20\text{–}30$ phút)",
        ha="center",
        va="center",
        fontsize=9.6,
        color=P.muted,
    )

    # Zone 1: Local PC
    _zone(ax, 0.02, 0.14, 0.21, 0.74, "1. MÁY CÁ NHÂN (Windows)", "Kho .mp4 gốc — Không upload thô", P.blue, "#070D14")
    _node(
        ax,
        0.038,
        0.64,
        0.174,
        0.14,
        "Kho Dữ liệu Gốc",
        "9.164 .mp4 | 545,71h\n157,73 GB (0 lỗi header)",
        P.blue,
    )
    _node(
        ax,
        0.038,
        0.43,
        0.174,
        0.14,
        "Manifest & Mask",
        "manifest.json (9.164)\npilot_manifest.json (20)",
        P.teal,
    )
    _node(
        ax,
        0.038,
        0.21,
        0.174,
        0.15,
        "local_tunnel_server.py",
        "HTTP Range (206) + Token\nChỉ đọc qua video_id",
        P.yellow,
    )
    _arrow(ax, 0.125, 0.64, 0.125, 0.57, P.blue)
    _arrow(ax, 0.125, 0.43, 0.125, 0.36, P.teal)

    # Zone 2: Cloudflare Tunnel
    _zone(ax, 0.255, 0.14, 0.13, 0.74, "2. TUNNEL", "Outbound TLS", P.orange, "#120D06")
    _node(
        ax,
        0.27,
        0.41,
        0.10,
        0.24,
        "cloudflared",
        "*.trycloudflare\nKhông mở port\nNAT/Firewall\nHTTPS Stream",
        P.orange,
    )
    _arrow(ax, 0.212, 0.285, 0.27, 0.50, P.orange, "TLS Out", lx=0.235, ly=0.39, rad=-0.12)

    # Zone 3: Colab Stage 1
    _zone(ax, 0.41, 0.14, 0.31, 0.74, "3. GOOGLE COLAB T4 — GIAI ĐOẠN 1", "Frozen Feature Extraction (Chạy 1 lần)", P.teal, "#06110F")
    _node(
        ax,
        0.43,
        0.65,
        0.27,
        0.13,
        "Thread 1: Downloader",
        "Hàng đợi tối đa 8 video (/content/queue/)\nRetry + Exponential Backoff",
        P.blue,
    )
    _node(
        ax,
        0.43,
        0.42,
        0.27,
        0.17,
        "Thread 2: GPU Extractor (FP16)",
        r"Cửa sổ $W=4\mathrm{s}$ (~491.139 cửa sổ)" + "\nVideoMAE (16f) + CLIP (4f) + AST (16 kHz)",
        P.teal,
    )
    _node(
        ax,
        0.43,
        0.20,
        0.27,
        0.15,
        "Integrity Gate & Batch Sync",
        r"Kiểm tra $T \geq 1$, không NaN $\rightarrow$ Xóa .mp4" + "\nNén/đẩy lô 50 file .pt lên Drive",
        P.yellow,
    )
    _arrow(ax, 0.37, 0.53, 0.43, 0.715, P.orange, "Pull .mp4", lx=0.395, ly=0.66)
    _arrow(ax, 0.565, 0.65, 0.565, 0.59, P.blue)
    _arrow(ax, 0.565, 0.42, 0.565, 0.35, P.teal)

    # Zone 4: Drive + Stage 2
    _zone(ax, 0.745, 0.14, 0.235, 0.74, "4. DRIVE 5TB & GIAI ĐOẠN 2", "An toàn — Chỉ lưu Tensor FP16", P.yellow, "#121006")
    _node(
        ax,
        0.765,
        0.63,
        0.195,
        0.15,
        "Google Drive 5TB (.pt)",
        r"~1,5–3 GB vector vô danh" + "\n{V_dyn, V_stat, A, label, mask}",
        P.yellow,
    )
    _node(
        ax,
        0.765,
        0.40,
        0.195,
        0.17,
        "train_fusion.py (Colab)",
        r"Causal Conv1D + Cross-Attn ($L=8$)" + "\nTop-K MIL + Masked BCE Loss",
        P.red,
    )
    _node(
        ax,
        0.765,
        0.20,
        0.195,
        0.14,
        "Đánh giá & Xuất FP16",
        r"Macro PR-AUC, Macro $F_2$-score" + "\nAblation $L \\in \\{4, 8, 16\\}$",
        P.teal,
    )
    _arrow(ax, 0.70, 0.275, 0.765, 0.70, P.yellow, "50 .pt/lần", lx=0.732, ly=0.52, rad=-0.12)
    _arrow(ax, 0.862, 0.63, 0.862, 0.57, P.yellow)
    _arrow(ax, 0.862, 0.40, 0.862, 0.34, P.red)

    _callout(
        ax,
        0.02,
        0.03,
        0.96,
        0.075,
        r"Nguyên tắc thiết kế: Video .mp4 thô chỉ tồn tại tạm trên RAM/SSD Colab trong vài chục giây rồi bị xóa ngay; Google Drive 5TB chỉ lưu vector FP16 (~1,5–3 GB) giúp huấn luyện lại nhiều lần chỉ trong 20–30 phút.",
        edge=P.teal,
        face="#091916",
    )

    return _save_figure(fig, "fig01_end_to_end_training_blueprint.png")


def render_fig02_data_harmonization() -> Path:
    """Fig 02: Data Harmonization across 4 datasets, Mask matrix, and .pt tensor schema."""
    fig = plt.figure(figsize=(15.5, 8.2), facecolor=P.bg)
    gs = fig.add_gridspec(1, 3, width_ratios=[1.15, 1.05, 1.05], wspace=0.18, top=0.84, bottom=0.14, left=0.05, right=0.97)

    fig.text(
        0.51,
        0.945,
        "Chuẩn hóa 4 Tập dữ liệu, Vector Mặt nạ (Mask) & Cấu trúc Tệp .pt",
        ha="center",
        va="center",
        fontsize=14.2,
        fontweight="bold",
        color=P.text,
    )
    fig.text(
        0.51,
        0.902,
        r"Tổng cộng $9.164$ tệp .mp4 ($157.73\ \mathrm{GB}$ / $545.71\ \mathrm{h}$ / $0$ lỗi header) $\rightarrow$ $\approx 491.139$ cửa sổ trượt $W = 4\mathrm{s}$",
        ha="center",
        va="center",
        fontsize=9.4,
        color=P.muted,
    )

    # Panel 1: Dataset breakdown horizontal bars
    ax1 = fig.add_subplot(gs[0, 0])
    ax1.set_facecolor(P.panel)
    datasets = ["Disturbed YT Kids", "Pornography-2K", "Elsagate", "XD-Violence"]
    hours = [79.46, 140.94, 149.17, 176.14]
    files = [446, 2000, 2964, 3754]
    gbs = [15.47, 44.82, 31.36, 66.08]
    colors = [P.teal, P.red, P.yellow, P.blue]

    y_pos = np.arange(len(datasets))
    ax1.barh(y_pos, hours, height=0.52, color=colors, alpha=0.88, edgecolor=P.text, linewidth=0.6)
    ax1.set_yticks(y_pos)
    ax1.set_yticklabels(datasets, fontsize=9.2, fontweight="bold", color=P.text)
    ax1.set_xlim(0, 275)
    ax1.set_xlabel("Thời lượng (giờ)", fontsize=9.0, color=P.muted)
    ax1.set_title("1. Quy mô Thực tế (data/raw/)", fontsize=10.5, fontweight="bold", color=P.blue, pad=10)
    ax1.grid(axis="x", color=P.grid, linestyle=":", linewidth=0.8)
    for spine in ("top", "right"):
        ax1.spines[spine].set_visible(False)
    for spine in ("bottom", "left"):
        ax1.spines[spine].set_color(P.grid)
    ax1.tick_params(colors=P.muted, labelsize=8.5)

    for i, (h, f, gb) in enumerate(zip(hours, files, gbs)):
        ax1.text(h + 4, i, f"{h:.2f}h\n{f:,} files ({gb:.2f} GB)", va="center", ha="left", fontsize=7.8, color=P.text)

    # Panel 2: Label + Mask Matrix
    ax2 = fig.add_subplot(gs[0, 1])
    ax2.set_facecolor(P.bg)
    ax2.set_xlim(0, 1)
    ax2.set_ylim(0, 1)
    ax2.axis("off")
    ax2.set_title("2. Ma trận Nhãn & Loss Mask [V, D, N]", fontsize=10.5, fontweight="bold", color=P.yellow, pad=10)

    cols = ["Tập dữ liệu", "Violence", "Disturb.", "NSFW"]
    col_x = [0.02, 0.44, 0.64, 0.84]
    col_w = [0.39, 0.17, 0.17, 0.15]
    for cx, cw, cname in zip(col_x, col_w, cols):
        ax2.text(cx + cw / 2, 0.90, cname, ha="center", va="center", fontsize=8.5, fontweight="bold", color=P.text)

    rows = [
        ("XD-Violence", [("1 / 0", P.blue), ("MASKED", P.muted), ("MASKED", P.muted)], "[1, 0, 0]"),
        ("Elsagate", [("MASKED", P.muted), ("1 / 0", P.yellow), ("MASKED", P.muted)], "[0, 1, 0]"),
        ("Disturbed YT", [("MASKED", P.muted), ("1 / 0", P.teal), ("MASKED", P.muted)], "[0, 1, 0]"),
        ("Porn-2K", [("MASKED", P.muted), ("MASKED", P.muted), ("1 / 0", P.red)], "[0, 0, 1]"),
    ]
    row_ys = [0.70, 0.50, 0.30, 0.10]
    for ry, (rname, cells, mstr) in zip(row_ys, rows):
        ax2.text(0.02, ry + 0.065, rname, ha="left", va="center", fontsize=8.4, fontweight="bold", color=P.text)
        ax2.text(0.02, ry + 0.015, f"Mask = {mstr}", ha="left", va="center", fontsize=7.4, color=P.muted)
        for cx, cw, (val, c) in zip(col_x[1:], col_w[1:], cells):
            is_active = val != "MASKED"
            face = "#10202C" if is_active else "#111216"
            ls = "-" if is_active else ":"
            ax2.add_patch(
                patches.FancyBboxPatch(
                    (cx, ry - 0.01),
                    cw,
                    0.12,
                    boxstyle="round,pad=0.002,rounding_size=0.015",
                    facecolor=face,
                    edgecolor=c,
                    linewidth=1.2 if is_active else 0.8,
                    linestyle=ls,
                )
            )
            ax2.text(cx + cw / 2, ry + 0.05, val, ha="center", va="center", fontsize=8.0, fontweight="bold" if is_active else "normal", color=c)

    # Panel 3: .pt file visual tensor stack
    ax3 = fig.add_subplot(gs[0, 2])
    ax3.set_facecolor(P.bg)
    ax3.set_xlim(0, 1)
    ax3.set_ylim(0, 1)
    ax3.axis("off")
    ax3.set_title("3. Giải phẫu tệp <video_id>.pt (FP16)", fontsize=10.5, fontweight="bold", color=P.teal, pad=10)

    ax3.add_patch(
        patches.FancyBboxPatch(
            (0.03, 0.04),
            0.94,
            0.90,
            boxstyle="round,pad=0.004,rounding_size=0.02",
            facecolor=P.panel,
            edgecolor=P.teal,
            linewidth=1.3,
        )
    )

    # Draw tensor blocks as visual grids
    tensor_specs = [
        (0.70, "V_dyn (VideoMAE)", r"$T \times 768$ (fp16)", P.blue),
        (0.49, "V_stat (CLIP/SigLIP)", r"$T \times 768$ (fp16)", P.yellow),
        (0.28, "A (AST 16 kHz / 0 nếu câm)", r"$T \times 768$ (fp16)", P.teal),
    ]
    rng = np.random.default_rng(42)
    for ty, tname, tshape, tcol in tensor_specs:
        ax3.text(0.08, ty + 0.145, tname, ha="left", va="center", fontsize=8.5, fontweight="bold", color=tcol)
        ax3.text(0.92, ty + 0.145, tshape, ha="right", va="center", fontsize=8.0, color=P.text)
        # Draw 4x16 mini cells representing T x 768 matrix
        cell_w = 0.84 / 16
        cell_h = 0.105 / 4
        for r in range(4):
            for c_idx in range(16):
                alpha = 0.22 + 0.65 * float(rng.random())
                ax3.add_patch(
                    patches.Rectangle(
                        (0.08 + c_idx * cell_w, ty + r * cell_h),
                        cell_w * 0.86,
                        cell_h * 0.82,
                        facecolor=tcol,
                        alpha=alpha,
                        edgecolor="none",
                    )
                )

    _node(
        ax3,
        0.08,
        0.08,
        0.84,
        0.14,
        "Metadata & Ground Truth",
        "label: [V, D, N] | mask: [mV, mD, mN]\naudio_valid: bool | W=4.0s | T windows",
        P.orange,
        face=P.panel_alt,
        title_fs=8.3,
        body_fs=7.4,
    )

    fig.text(
        0.51,
        0.045,
        r"Masked BCE Loss chỉ tính gradient tại các đầu ra có $\mathrm{mask}_c = 1$: không ép nhãn âm giả định (ví dụ không ép Violence $= 0$ trên Pornography-2K).",
        ha="center",
        va="center",
        fontsize=8.6,
        color=P.text,
        bbox={"boxstyle": "round,pad=0.45", "facecolor": "#0B1E1B", "edgecolor": P.teal, "linewidth": 1.1},
    )

    return _save_figure(fig, "fig02_data_harmonization_and_pt_schema.png")


def render_fig05_roadmap_and_bottleneck() -> Path:
    """Fig 05: Execution Roadmap (Pilot -> 4 Sessions -> Train) + Network/GPU Bottleneck chart."""
    fig = plt.figure(figsize=(15.5, 8.6), facecolor=P.bg)
    gs = fig.add_gridspec(2, 1, height_ratios=[1.0, 1.18], hspace=0.28, top=0.87, bottom=0.11, left=0.06, right=0.96)

    fig.text(
        0.51,
        0.955,
        "Lộ trình Thực thi 3 Bước & Phân tích Điểm nghẽn (Pilot Benchmark Math)",
        ha="center",
        va="center",
        fontsize=14.2,
        fontweight="bold",
        color=P.text,
    )
    fig.text(
        0.51,
        0.916,
        r"Ước lượng thời gian thực tế qua công thức $T_{\mathrm{total}} = \max(T_{\mathrm{net}}, T_{\mathrm{gpu}})$ trước khi chạy toàn bộ $545.71$ giờ",
        ha="center",
        va="center",
        fontsize=9.4,
        color=P.muted,
    )

    # Top panel: 3-step roadmap
    ax_top = fig.add_subplot(gs[0, 0])
    ax_top.set_facecolor(P.bg)
    ax_top.set_xlim(0, 1)
    ax_top.set_ylim(0, 1)
    ax_top.axis("off")

    _node(
        ax_top,
        0.01,
        0.15,
        0.23,
        0.72,
        "Bước 1: Pilot Benchmark",
        "20 video phân tầng (5/dataset)\nThời gian chạy: ~3–5 phút\nĐo V_net (MB/s) & S_gpu (h/h)\nXuất bảng dự toán ETA chuẩn",
        P.blue,
        title_fs=9.5,
        body_fs=8.0,
    )

    # 4 sessions stacked cleanly with dedicated header space
    ax_top.add_patch(
        patches.FancyBboxPatch(
            (0.28, 0.03),
            0.41,
            0.94,
            boxstyle="round,pad=0.004,rounding_size=0.015",
            facecolor="#06110F",
            edgecolor=P.teal,
            linewidth=1.35,
            linestyle="--",
            zorder=1,
        )
    )
    ax_top.text(0.485, 0.905, "Bước 2: Trích xuất 4 Phiên Độc lập (T4)", ha="center", va="center", fontsize=10.0, fontweight="bold", color=P.teal, zorder=3)
    ax_top.text(0.485, 0.815, "Chạy từ nhỏ đến lớn — Resume-safe theo lô 50 .pt", ha="center", va="center", fontsize=7.8, color=P.muted, zorder=3)

    sessions = [
        ("Phiên 1: disturbed-youtube-kids", "446 files | 15,47 GB", P.teal, 0.60),
        ("Phiên 2: elsagate", "2.964 files | 31,36 GB", P.yellow, 0.425),
        ("Phiên 3: pornography-2k", "2.000 files | 44,82 GB", P.orange, 0.25),
        ("Phiên 4: xd-violence", "3.754 files | 66,08 GB", P.red, 0.075),
    ]
    for sname, sinfo, scol, sy in sessions:
        ax_top.add_patch(
            patches.FancyBboxPatch(
                (0.30, sy),
                0.37,
                0.135,
                boxstyle="round,pad=0.002,rounding_size=0.01",
                facecolor=P.panel,
                edgecolor=scol,
                linewidth=1.1,
                zorder=4,
            )
        )
        ax_top.text(0.315, sy + 0.067, sname, ha="left", va="center", fontsize=8.0, fontweight="bold", color=scol, zorder=5)
        ax_top.text(0.655, sy + 0.067, sinfo, ha="right", va="center", fontsize=7.6, color=P.text, zorder=5)

    _node(
        ax_top,
        0.73,
        0.15,
        0.26,
        0.72,
        "Bước 3: Huấn luyện & Ablation",
        "train_fusion.py (~20–30 phút)\nĐọc ~1,5–3 GB .pt từ Drive 5TB\nEval: Elsagate & XD-Violence test\n" + r"Ablation $L \in \{4, 8, 16\} \rightarrow$ FP16",
        P.yellow,
        title_fs=9.5,
        body_fs=8.0,
    )

    _arrow(ax_top, 0.24, 0.51, 0.28, 0.51, P.blue)
    _arrow(ax_top, 0.69, 0.51, 0.73, 0.51, P.teal)

    # Bottom panel: Bottleneck Roofline-style curve T_total = max(T_net, T_gpu)
    ax_bot = fig.add_subplot(gs[1, 0])
    ax_bot.set_facecolor(P.panel)
    v_net = np.linspace(1.2, 15.0, 300)  # MB/s
    total_mb = 157.73 * 1024.0
    t_net_hrs = total_mb / v_net / 3600.0

    # Illustrative T4 throughput S_gpu = 60x -> ~9.1h GPU time for 545.71h
    t_gpu_const = np.full_like(v_net, 545.71 / 60.0)
    t_total = np.maximum(t_net_hrs, t_gpu_const)

    # Crossover point (~4.9 MB/s)
    v_cross = total_mb / (t_gpu_const[0] * 3600.0)

    ax_bot.plot(v_net, t_net_hrs, color=P.orange, linestyle="--", linewidth=1.6, label=r"$T_{\mathrm{net}} = \frac{157.73\ \mathrm{GB}}{V_{\mathrm{net}}}$ (Thời gian kéo Tunnel)")
    ax_bot.plot(v_net, t_gpu_const, color=P.teal, linestyle="--", linewidth=1.6, label=r"$T_{\mathrm{gpu}} = \frac{545.71\ \mathrm{h}}{S_{\mathrm{gpu}}}$ (Minh họa $S_{\mathrm{gpu}} = 60\times$)")
    ax_bot.plot(v_net, t_total, color=P.blue, linewidth=2.6, label=r"Tổng thời gian gối đầu: $T_{\mathrm{total}} = \max(T_{\mathrm{net}}, T_{\mathrm{gpu}})$")

    ax_bot.axvspan(1.2, v_cross, color=P.red, alpha=0.08)
    ax_bot.axvspan(v_cross, 15.0, color=P.teal, alpha=0.07)
    ax_bot.axvline(v_cross, color=P.yellow, linestyle=":", linewidth=1.3)
    ax_bot.scatter([v_cross], [t_gpu_const[0]], color=P.yellow, s=55, zorder=6)

    ax_bot.text(2.1, 25.0, "Vùng Network-Bound\n(GPU phải chờ tải)", color=P.red, fontsize=8.8, fontweight="bold")
    ax_bot.text(8.5, 16.5, "Vùng GPU-Bound\n(Đường truyền đã bão hòa,\nT4 chạy 100% công suất)", color=P.teal, fontsize=8.8, fontweight="bold")
    ax_bot.annotate(
        rf"Điểm cân bằng $V_{{\mathrm{{net}}}}^{{*}} \approx {v_cross:.1f}\ \mathrm{{MB/s}}$",
        xy=(v_cross, t_gpu_const[0]),
        xytext=(v_cross + 1.4, t_gpu_const[0] - 5.2),
        color=P.yellow,
        fontsize=8.5,
        arrowprops={"arrowstyle": "->", "color": P.yellow, "lw": 1.2},
    )

    ax_bot.set_xlim(1.2, 15.0)
    ax_bot.set_ylim(1.0, 38.0)
    ax_bot.set_xlabel(r"Tốc độ mạng thực tế qua Cloudflare Tunnel $V_{\mathrm{net}}$ ($\mathrm{MB/s}$)", fontsize=9.2, color=P.text)
    ax_bot.set_ylabel("Tổng thời gian trích xuất (giờ)", fontsize=9.2, color=P.text)
    ax_bot.set_title(r"Mô hình Đường bao Hiệu năng: Chống nghẽn bằng Pilot Benchmark", fontsize=10.5, fontweight="bold", color=P.blue, pad=8)
    ax_bot.grid(color=P.grid, linestyle=":", linewidth=0.8)
    ax_bot.tick_params(colors=P.muted, labelsize=8.5)
    for spine in ("top", "right"):
        ax_bot.spines[spine].set_visible(False)
    for spine in ("bottom", "left"):
        ax_bot.spines[spine].set_color(P.grid)
    ax_bot.legend(loc="upper right", facecolor=P.bg, edgecolor=P.grid, fontsize=8.2, labelcolor=P.text)

    fig.text(
        0.51,
        0.032,
        r"Lưu ý: $S_{\mathrm{gpu}} = 60\times$ chỉ là đường minh họa; giá trị thực tế được đo trực tiếp từ Bước 1 (Pilot 20 video) để chốt ETA chính xác cho 4 phiên.",
        ha="center",
        va="center",
        fontsize=8.4,
        color=P.text,
        bbox={"boxstyle": "round,pad=0.4", "facecolor": "#1F140A", "edgecolor": P.orange, "linewidth": 1.1},
    )

    return _save_figure(fig, "fig05_execution_roadmap_and_bottleneck_math.png")


def main() -> None:
    configure_matplotlib()
    paths = [
        render_fig01_end_to_end_blueprint(),
        render_fig02_data_harmonization(),
        render_fig05_roadmap_and_bottleneck(),
    ]
    for p in paths:
        print(f"Generated: {p}")


if __name__ == "__main__":
    main()
