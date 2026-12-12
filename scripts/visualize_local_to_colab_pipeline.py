"""Render Local-to-Colab Tunnel & Producer-Consumer diagrams (fig03, fig04) in 3Blue1Brown style."""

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
    ax.text(x + w / 2, y + h - 0.032, title, ha="center", va="center", fontsize=10.2, fontweight="bold", color=edge, zorder=3)
    if subtitle:
        ax.text(x + w / 2, y + h - 0.065, subtitle, ha="center", va="center", fontsize=7.9, color=P.muted, zorder=3)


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
    title_fs: float = 8.8,
    body_fs: float = 7.7,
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
            fontsize=7.5,
            color=color,
            bbox={"boxstyle": "round,pad=0.2", "facecolor": P.bg, "edgecolor": "none", "alpha": 0.92},
            zorder=7,
        )


def render_fig03_local_to_colab_tunnel() -> Path:
    """Fig 03: Local Windows PC -> Cloudflare Tunnel -> Colab T4 -> Drive 5TB security & protocol flow."""
    fig, ax = plt.subplots(figsize=(15.5, 8.2))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    ax.text(
        0.5,
        0.96,
        "Kiến trúc Truyền Dữ liệu Local Windows $\\rightarrow$ Google Colab T4 qua Cloudflare Tunnel",
        ha="center",
        va="center",
        fontsize=14.0,
        fontweight="bold",
        color=P.text,
    )
    ax.text(
        0.5,
        0.922,
        "Cơ chế Pull theo nhịp GPU: không mở port Router, hỗ trợ HTTP Range (206), không lưu .mp4 thô trên Google Drive",
        ha="center",
        va="center",
        fontsize=9.4,
        color=P.muted,
    )

    # Zone A: Windows PC behind NAT
    _zone(ax, 0.02, 0.16, 0.27, 0.72, "WINDOWS PC (Sau NAT / Firewall)", "Chỉ lắng nghe 127.0.0.1 (Read-Only)", P.blue, "#070D14")
    _node(
        ax,
        0.04,
        0.64,
        0.23,
        0.14,
        "data/raw/ & manifest.json",
        "9.164 .mp4 ánh xạ qua video_id\nChống Path Traversal (không nhận path)",
        P.blue,
    )
    _node(
        ax,
        0.04,
        0.42,
        0.23,
        0.16,
        "local_tunnel_server.py",
        "GET /manifest | GET /video/<id>\nXác thực X-Auth-Token + Range: bytes=",
        P.yellow,
    )
    _node(
        ax,
        0.04,
        0.20,
        0.23,
        0.15,
        "cloudflared.exe (Client)",
        "Chủ động mở kết nối ra ngoài (Outbound)\nKhông cần NAT port forwarding",
        P.orange,
    )
    _arrow(ax, 0.155, 0.64, 0.155, 0.58, P.blue)
    _arrow(ax, 0.155, 0.42, 0.155, 0.35, P.yellow)

    # Zone B: Cloudflare Edge
    _zone(ax, 0.33, 0.25, 0.16, 0.63, "CLOUDFLARE EDGE", "HTTPS Proxy công cộng", P.orange, "#120D06")
    _node(
        ax,
        0.345,
        0.44,
        0.13,
        0.24,
        "Quick Tunnel URL",
        "https://<rand>\n.trycloudflare.com\n\nBọc TLS đầu-cuối\nChuyển tiếp Header",
        P.orange,
    )
    _arrow(ax, 0.27, 0.275, 0.345, 0.50, P.orange, "Outbound TLS", lx=0.305, ly=0.35, rad=0.14)

    # Zone C: Google Colab T4
    _zone(ax, 0.53, 0.16, 0.24, 0.72, "GOOGLE COLAB T4 (Worker)", "Lưu tạm tối đa 8 .mp4 rồi xóa", P.teal, "#06110F")
    _node(
        ax,
        0.55,
        0.63,
        0.20,
        0.15,
        "HTTP Pull Client",
        "Gửi X-Auth-Token\nResume nếu rớt qua HTTP 206",
        P.teal,
    )
    _node(
        ax,
        0.55,
        0.41,
        0.20,
        0.16,
        "/content/queue/ (Tạm)",
        "Giữ gối đầu 8 .mp4\nXóa ngay lập tức sau extract",
        P.red,
    )
    _node(
        ax,
        0.55,
        0.20,
        0.20,
        0.15,
        "GPU Extract -> .pt (FP16)",
        "/content/extracted_pts/\nGom đủ 50 file mới đẩy Drive",
        P.yellow,
    )
    _arrow(ax, 0.55, 0.72, 0.475, 0.59, P.teal, "1. Request + Token", lx=0.51, ly=0.71, rad=0.15)
    _arrow(ax, 0.475, 0.53, 0.55, 0.67, P.blue, "2. 206 Stream", lx=0.51, ly=0.55, rad=0.12)
    _arrow(ax, 0.65, 0.63, 0.65, 0.57, P.teal)
    _arrow(ax, 0.65, 0.41, 0.65, 0.35, P.red, "Xóa .mp4", lx=0.695, ly=0.38)

    # Zone D: Google Drive 5TB
    _zone(ax, 0.805, 0.16, 0.175, 0.72, "DRIVE 5TB", "Vùng An toàn Tuyệt đối", P.yellow, "#121006")
    _node(
        ax,
        0.82,
        0.42,
        0.145,
        0.26,
        "Kho Tensor .pt",
        "Chỉ chứa số thực\nFP16 (~1,5–3 GB)\n\n0 tệp .mp4 thô\nKhông bị quét nhầm",
        P.yellow,
    )
    _arrow(ax, 0.75, 0.275, 0.82, 0.52, P.yellow, "Batch Sync\n(50 .pt)", lx=0.788, ly=0.43, rad=-0.12)

    # Security boundary callout
    ax.add_patch(
        patches.FancyBboxPatch(
            (0.02, 0.03),
            0.96,
            0.08,
            boxstyle="round,pad=0.003,rounding_size=0.01",
            facecolor="#240E0E",
            edgecolor=P.red,
            linewidth=1.15,
            zorder=4,
        )
    )
    ax.text(
        0.50,
        0.07,
        "Ranh giới An toàn Tài khoản & Dữ liệu: Video gốc chỉ lưu trên máy Windows và vùng tạm Colab trong vài chục giây rồi xóa vĩnh viễn. Drive 5TB chỉ lưu vector toán học FP16.",
        ha="center",
        va="center",
        fontsize=8.4,
        color=P.text,
        zorder=5,
    )

    return _save_figure(fig, "fig03_local_pc_to_colab_tunnel_flow.png")


def render_fig04_producer_consumer_pipeline() -> Path:
    """Fig 04: Sequential vs Producer-Consumer Gantt comparison + 2-Thread Colab Architecture."""
    fig = plt.figure(figsize=(15.5, 8.8), facecolor=P.bg)
    gs = fig.add_gridspec(2, 1, height_ratios=[0.85, 1.35], hspace=0.26, top=0.87, bottom=0.11, left=0.05, right=0.96)

    fig.text(
        0.505,
        0.955,
        "Kiến trúc Producer–Consumer 2 Luồng & Đồng bộ Batch trên Colab T4",
        ha="center",
        va="center",
        fontsize=14.2,
        fontweight="bold",
        color=P.text,
    )
    fig.text(
        0.505,
        0.918,
        "Che giấu độ trễ mạng bằng hàng đợi gối đầu 8 video và triệt tiêu nghẽn FUSE I/O Drive bằng lô đồng bộ 50 tệp .pt",
        ha="center",
        va="center",
        fontsize=9.4,
        color=P.muted,
    )

    # Top: Gantt comparison
    ax_g = fig.add_subplot(gs[0, 0])
    ax_g.set_facecolor(P.panel)
    ax_g.set_xlim(0, 15.8)
    ax_g.set_ylim(-0.6, 2.7)
    ax_g.set_yticks([0.4, 1.85])
    ax_g.set_yticklabels(["Producer–Consumer\n(2 Luồng Song song)", "Chạy Tuần tự\n(Không Queue)"], fontsize=9.0, fontweight="bold", color=P.text)
    ax_g.set_xlabel("Thời gian thực thi (đơn vị tương đối)", fontsize=8.8, color=P.muted)
    ax_g.set_title("1. So sánh Độ bão hòa GPU (T4 Utilization)", fontsize=10.5, fontweight="bold", color=P.blue, pad=8)
    for spine in ("top", "right"):
        ax_g.spines[spine].set_visible(False)
    for spine in ("bottom", "left"):
        ax_g.spines[spine].set_color(P.grid)
    ax_g.tick_params(colors=P.muted, labelsize=8.3)

    # Sequential bars (y = 1.85)
    seq_blocks = [
        (0.2, 1.8, P.blue, "DL #1"),
        (2.0, 2.2, P.teal, "GPU #1"),
        (4.2, 1.8, P.blue, "DL #2"),
        (6.0, 2.2, P.teal, "GPU #2"),
        (8.2, 1.8, P.blue, "DL #3"),
        (10.0, 2.2, P.teal, "GPU #3"),
        (12.2, 1.1, P.red, "FUSE"),
    ]
    for sx, sw, sc, sl in seq_blocks:
        ax_g.barh(1.85, sw, left=sx, height=0.52, color=sc, alpha=0.85, edgecolor=P.bg, linewidth=1.0)
        ax_g.text(sx + sw / 2, 1.85, sl, ha="center", va="center", fontsize=7.6, fontweight="bold", color=P.bg)

    # Parallel bars (Thread 1 DL at y=0.68, Thread 2 GPU at y=0.12)
    for idx in range(5):
        dl_x = 0.2 + idx * 1.8
        ax_g.barh(0.68, 1.75, left=dl_x, height=0.38, color=P.blue, alpha=0.85, edgecolor=P.bg, linewidth=1.0)
        ax_g.text(dl_x + 0.875, 0.68, f"DL #{idx+1}", ha="center", va="center", fontsize=7.2, fontweight="bold", color=P.bg)
    for idx in range(5):
        gpu_x = 1.95 + idx * 2.05
        ax_g.barh(0.12, 2.0, left=gpu_x, height=0.38, color=P.teal, alpha=0.90, edgecolor=P.bg, linewidth=1.0)
        ax_g.text(gpu_x + 1.0, 0.12, f"GPU #{idx+1}", ha="center", va="center", fontsize=7.2, fontweight="bold", color=P.bg)
    ax_g.barh(0.12, 0.85, left=12.25, height=0.38, color=P.yellow, alpha=0.9, edgecolor=P.bg, linewidth=1.0)
    ax_g.text(12.675, 0.12, "Sync 50", ha="center", va="center", fontsize=6.9, fontweight="bold", color=P.bg)

    ax_g.text(13.5, 1.85, "GPU rảnh ~45%", ha="left", va="center", fontsize=8.3, color=P.red, fontweight="bold")
    ax_g.text(13.5, 0.40, "GPU liên tục ~95%", ha="left", va="center", fontsize=8.3, color=P.teal, fontweight="bold")

    # Bottom: Internal 2-thread pipeline
    ax_p = fig.add_subplot(gs[1, 0])
    ax_p.set_facecolor(P.bg)
    ax_p.set_xlim(0, 1)
    ax_p.set_ylim(0, 1)
    ax_p.axis("off")
    ax_p.text(0.5, 0.96, "2. Luồng Dữ liệu Nội bộ trên Colab T4 (colab_extractor.py)", ha="center", va="center", fontsize=10.5, fontweight="bold", color=P.teal)

    _node(
        ax_p,
        0.01,
        0.26,
        0.18,
        0.58,
        "Thread 1: Downloader",
        "Kéo qua Tunnel\nRetry + Exp. Backoff\nHTTP Range Resume\nBackpressure khi đủ 8",
        P.blue,
    )

    # Queue visual 8 slots
    _zone(ax_p, 0.22, 0.22, 0.15, 0.65, "/content/queue/", "Tối đa 8 .mp4", P.orange, "#120D06")
    for slot in range(8):
        sy = 0.25 + slot * 0.068
        filled = slot < 5
        ax_p.add_patch(
            patches.Rectangle(
                (0.24, sy),
                0.11,
                0.052,
                facecolor=P.orange if filled else P.panel,
                alpha=0.85 if filled else 0.5,
                edgecolor=P.orange,
                linewidth=0.9,
                zorder=4,
            )
        )
        lbl = f"vid_{slot+1}.mp4" if filled else "[trống]"
        ax_p.text(0.295, sy + 0.026, lbl, ha="center", va="center", fontsize=6.9, color=P.bg if filled else P.muted, fontweight="bold" if filled else "normal", zorder=5)

    # Thread 2: GPU Extractor
    _zone(ax_p, 0.40, 0.14, 0.34, 0.76, "Thread 2: GPU Extractor (FP16)", "torch.inference_mode() + Shared Decoding", P.teal, "#06110F")
    _node(ax_p, 0.42, 0.62, 0.30, 0.17, "Shared Decode (W = 4s)", "16 frames -> VideoMAE (768)\nLấy mẫu con 4 frames -> CLIP (768)", P.blue, body_fs=7.4)
    _node(ax_p, 0.42, 0.40, 0.30, 0.17, "Audio Branch (16 kHz)", "AST -> Vector 768\nNếu câm (Porn-2K): điền 0 + valid=0", P.teal, body_fs=7.4)
    _node(ax_p, 0.42, 0.18, 0.30, 0.17, "Integrity Gate + Cleanup", r"Kiểm tra $T \geq 1$, không NaN/Inf" + "\nXóa ngay .mp4 trong queue/", P.red, body_fs=7.4)

    # Batch Sync
    _node(
        ax_p,
        0.78,
        0.54,
        0.21,
        0.30,
        "/content/extracted_pts/",
        "Lưu cục bộ siêu nhanh\nTránh FUSE I/O per-file\nLưu danh sách done_ids",
        P.yellow,
    )
    _node(
        ax_p,
        0.78,
        0.18,
        0.21,
        0.26,
        "Drive 5TB (Batch Sync)",
        "Đủ 50 file .pt -> Nén/Đẩy\nResume an toàn nếu\nColab ngắt phiên",
        P.teal,
    )

    _arrow(ax_p, 0.19, 0.55, 0.22, 0.55, P.blue)
    _arrow(ax_p, 0.37, 0.55, 0.42, 0.70, P.orange)
    _arrow(ax_p, 0.57, 0.62, 0.57, 0.57, P.blue)
    _arrow(ax_p, 0.57, 0.40, 0.57, 0.35, P.teal)
    _arrow(ax_p, 0.72, 0.27, 0.78, 0.68, P.yellow, "Lưu .pt", lx=0.75, ly=0.52, rad=-0.12)
    _arrow(ax_p, 0.885, 0.54, 0.885, 0.44, P.yellow, "Mỗi 50", lx=0.935, ly=0.49)

    fig.text(
        0.505,
        0.032,
        "Cơ chế Backpressure: Nếu GPU xử lý chậm hơn mạng, hàng đợi chạm ngưỡng 8 video sẽ tạm hãm Downloader để không tràn ổ đĩa Colab.",
        ha="center",
        va="center",
        fontsize=8.4,
        color=P.text,
        bbox={"boxstyle": "round,pad=0.4", "facecolor": "#0B1E1B", "edgecolor": P.teal, "linewidth": 1.1},
    )

    return _save_figure(fig, "fig04_colab_producer_consumer_pipeline.png")


def main() -> None:
    configure_matplotlib()
    paths = [
        render_fig03_local_to_colab_tunnel(),
        render_fig04_producer_consumer_pipeline(),
    ]
    for p in paths:
        print(f"Generated: {p}")


if __name__ == "__main__":
    main()
