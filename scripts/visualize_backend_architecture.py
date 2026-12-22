"""Render 9 3Blue1Brown-styled diagrams for ChildSafe Backend API Architecture."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib import patches


@dataclass(frozen=True)
class Palette:
    """3Blue1Brown (Manim) high-contrast black-background palette."""

    bg: str = "#000000"
    panel: str = "#0E1117"
    panel_alt: str = "#141923"
    grid: str = "#272D42"
    text: str = "#EAECEF"
    muted: str = "#8C94A4"
    blue: str = "#58C4DD"
    yellow: str = "#F4D03F"
    teal: str = "#5CD0B3"
    red: str = "#FC6255"
    orange: str = "#FF862F"
    purple: str = "#9A72AC"


PALETTE = Palette()
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "concepts" / "backend" / "assets"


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
    ax.tick_params(colors=PALETTE.muted, labelsize=8.2)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for spine in ("bottom", "left"):
        ax.spines[spine].set_color(PALETTE.grid)
    ax.grid(True, color=PALETTE.grid, linestyle="--", linewidth=0.55, alpha=0.55)


def _zone(
    ax: plt.Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    subtitle: str,
    edge: str,
    face: str = "#090C12",
) -> None:
    ax.add_patch(
        patches.FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.004,rounding_size=0.012",
            facecolor=face,
            edgecolor=edge,
            linewidth=1.3,
            linestyle="--",
            zorder=1,
        )
    )
    ax.text(
        x + w / 2,
        y + h - 0.028,
        title,
        ha="center",
        va="center",
        fontsize=9.6,
        fontweight="bold",
        color=edge,
        zorder=3,
    )
    if subtitle:
        ax.text(
            x + w / 2,
            y + h - 0.056,
            subtitle,
            ha="center",
            va="center",
            fontsize=7.6,
            color=PALETTE.muted,
            zorder=3,
        )


def _node(
    ax: plt.Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    body: str,
    edge: str,
    face: str = "#0E1117",
    title_fs: float = 8.4,
    body_fs: float = 7.4,
) -> None:
    ax.add_patch(
        patches.FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.003,rounding_size=0.01",
            facecolor=face,
            edgecolor=edge,
            linewidth=1.2,
            zorder=4,
        )
    )
    if body:
        ax.text(
            x + w / 2,
            y + h * 0.72,
            title,
            ha="center",
            va="center",
            fontsize=title_fs,
            fontweight="bold",
            color=edge,
            zorder=5,
        )
        ax.text(
            x + w / 2,
            y + h * 0.30,
            body,
            ha="center",
            va="center",
            fontsize=body_fs,
            color=PALETTE.text,
            linespacing=1.32,
            zorder=5,
        )
    else:
        ax.text(
            x + w / 2,
            y + h / 2,
            title,
            ha="center",
            va="center",
            fontsize=title_fs,
            fontweight="bold",
            color=edge,
            zorder=5,
        )


def _arrow(
    ax: plt.Axes,
    p0: tuple[float, float],
    p1: tuple[float, float],
    color: str,
    lw: float = 1.35,
    style: str = "-",
    rad: float = 0.0,
) -> None:
    ax.add_patch(
        patches.FancyArrowPatch(
            p0,
            p1,
            arrowstyle="-|>,head_length=5,head_width=2.8",
            connectionstyle=f"arc3,rad={rad}",
            color=color,
            linewidth=lw,
            linestyle=style,
            zorder=6,
        )
    )


def _callout(fig: plt.Figure, text: str, edge: str = "#58C4DD", face: str = "#0D1A22") -> None:
    ax_c = fig.add_axes([0.04, 0.018, 0.92, 0.068])
    ax_c.set_xlim(0, 1)
    ax_c.set_ylim(0, 1)
    ax_c.axis("off")
    ax_c.add_patch(
        patches.FancyBboxPatch(
            (0.0, 0.05),
            1.0,
            0.90,
            boxstyle="round,pad=0.008,rounding_size=0.08",
            facecolor=face,
            edgecolor=edge,
            linewidth=1.15,
        )
    )
    ax_c.text(
        0.5,
        0.5,
        text,
        ha="center",
        va="center",
        fontsize=8.6,
        color=PALETTE.text,
    )


def _draw_vector_strip(
    ax: plt.Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    n_cells: int,
    base_color: str,
    label: str = "",
) -> None:
    """Draw a visual cell strip representing a dense feature vector."""
    cell_w = w / n_cells
    alphas = np.linspace(0.35, 0.95, n_cells)
    rng = np.random.default_rng(42 + int(x * 100) + int(y * 100))
    order = rng.permutation(n_cells)
    for idx in range(n_cells):
        ax.add_patch(
            patches.Rectangle(
                (x + idx * cell_w, y),
                cell_w * 0.92,
                h,
                facecolor=base_color,
                alpha=float(alphas[order[idx]]),
                edgecolor="#000000",
                linewidth=0.35,
                zorder=5,
            )
        )
    if label:
        ax.text(
            x + w / 2,
            y - 0.018,
            label,
            ha="center",
            va="top",
            fontsize=6.8,
            color=PALETTE.muted,
            zorder=6,
        )


def draw_fig01_backend_4layer_architecture() -> Path:
    """Render the complete 4-layer Backend API architecture with hardened paths."""
    fig = plt.figure(figsize=(15.4, 8.6), dpi=300)
    fig.text(
        0.5,
        0.968,
        "Kiến trúc Backend API 4 tầng — ChildSafe Audio-Visual-Transcript",
        ha="center",
        va="top",
        fontsize=15.0,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.924,
        "Hai luồng bất đồng bộ độc lập · Độ trễ mục tiêu $P_{95} \\leq 500\\text{ ms}$ · Tách Gateway–Worker và gia cố Redis",
        ha="center",
        va="top",
        fontsize=10.0,
        color=PALETTE.blue,
    )

    ax = fig.add_axes([0.02, 0.10, 0.96, 0.80])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # 5 vertical zones: Client + 4 Backend layers (leave clean corridor at bottom for return arrow)
    _zone(ax, 0.01, 0.12, 0.165, 0.84, "Client (Extension)", "Trình duyệt người dùng", PALETTE.blue, "#071118")
    _zone(ax, 0.195, 0.12, 0.175, 0.84, "Tầng 1: FastAPI", "Tiếp nhận & Điều phối", PALETTE.yellow, "#141207")
    _zone(ax, 0.39, 0.12, 0.185, 0.84, "Tầng 2: Redis", "Cache & State nguyên tử", PALETTE.teal, "#071512")
    _zone(ax, 0.595, 0.12, 0.215, 0.84, "Tầng 3: Workers", "Giải mã & Suy luận song song", PALETTE.orange, "#160E07")
    _zone(ax, 0.83, 0.12, 0.16, 0.84, "Tầng 4: Policy", "Hiệu chuẩn & Phản ứng", PALETTE.red, "#170A0A")

    # Client nodes (Thin Extension — Option 2)
    _node(
        ax, 0.022, 0.69, 0.141, 0.17,
        "URL Filter 2 lớp",
        "StevenBlack eTLD+1\n($\\leq 30\\text{k}$ rules, $<1\\text{ ms}$)\nProxy /url/check",
        PALETTE.blue,
    )
    _node(
        ax, 0.022, 0.45, 0.141, 0.18,
        "YouTubeAdapter",
        "Chỉ gửi tín hiệu nhẹ:\nvideo_id + timestamp\n(is_ad, audio_lang)",
        PALETTE.blue,
    )
    _node(
        ax, 0.022, 0.16, 0.141, 0.21,
        "Action Queue &\nSafe Curtain",
        "Cold $\\leq 8\\text{ s}$ | Play $\\leq 3\\text{ s}$\nBlur + Mute + Pause\nBeep theo mốc từ",
        PALETTE.red, "#1A0D0E",
    )

    # Layer 1: FastAPI
    _node(
        ax, 0.207, 0.69, 0.151, 0.17,
        "POST /v1/infer/av",
        "Ưu tiên cao ($W=2\\text{ s}$)\nChỉ nhận video_id + t\nSingle-Flight Stampede",
        PALETTE.yellow,
    )
    _node(
        ax, 0.207, 0.45, 0.151, 0.17,
        "POST /v1/infer/transcript",
        "Chạy nền độc lập\nAudio $8\\text{ s}$ overlap $2\\text{ s}$\nTrả mốc từ [s, e]",
        PALETTE.teal,
    )
    _node(
        ax, 0.207, 0.16, 0.151, 0.22,
        "Prepare & URL Proxy",
        "POST /video/prepare\nPOST /url/check (hostname)\nPOST /session/reset\n/healthz · /readyz",
        PALETTE.muted,
    )

    # Layer 2: Redis
    _node(
        ax, 0.402, 0.67, 0.161, 0.19,
        "Shared Verdict Cache",
        "Lượng tử hóa $\\lfloor t/W \\rfloor$\nav_v3:{src}:{vid}:w2:{idx}\nQuorum + TTL (báo giả)\nmedia_url & url_check",
        PALETTE.teal,
    )
    _node(
        ax, 0.402, 0.42, 0.161, 0.19,
        "Session FIFO ZSET",
        "session:{sid}:{vid}:hist\nSắp theo window_idx\nGiữ $L$ vector ($8$/$16$)\nSeek Flush + TTL $5\\text{ m}$",
        PALETTE.blue,
    )
    _node(
        ax, 0.402, 0.16, 0.161, 0.20,
        "Hot Feature & Hyst",
        "feat:v3 ($4.6\\text{ KB}$, $5\\text{ m}$)\nChống History Hole\nHysteresis Lua atomic\nFallback In-Memory",
        PALETTE.purple,
    )

    # Layer 3: Workers
    _node(
        ax, 0.607, 0.70, 0.191, 0.16,
        "media_fetcher.py (RAM)",
        "yt_dlp persistent (gốc)\nĐệm $20\\text{–}30\\text{ s}$: $240\\text{p}$ nén\n+ PCM $16\\text{ kHz}$ (Single-Flight)",
        PALETTE.orange,
    )
    _node(
        ax, 0.607, 0.45, 0.191, 0.20,
        "GPU Dynamic Batcher",
        "Lô $(B_{\\max}, t_{\\text{wait}})$ + làn $t=0$\nVideoMAE + SigLIP + AST\ncausal_fusion_v3 (FP16)\n1 Process / 1 GPU",
        PALETTE.orange, "#1D130A",
    )
    _node(
        ax, 0.607, 0.16, 0.191, 0.22,
        "Transcript Worker",
        "Tách khỏi GPU AV (CPU INT8\nhoặc GPU riêng)\nSilero VAD $\\rightarrow$ Whisper\nRoBERTa + Lexicon",
        PALETTE.teal, "#0A1715",
    )

    # Layer 4: Policy
    _node(
        ax, 0.842, 0.58, 0.136, 0.28,
        "Calibration &\nHysteresis",
        "Temp Scaling $T$\nSigLIP Domain Router\n(EMA cấp phiên)\n$\\tau_{\\text{med}}$ ($2$ cửa sổ)\n$\\tau_{\\text{high}}$ (chặn ngay)",
        PALETTE.red,
    )
    _node(
        ax, 0.842, 0.19, 0.136, 0.30,
        "Tiered Action\nOutput JSON",
        "ALLOW\nSOFT_INTERVENTION\n(beep_spans [s, e])\nHARD_BLOCK\n(chặn tức thì phiên)",
        PALETTE.yellow, "#191508",
    )

    # Arrows
    _arrow(ax, (0.092, 0.69), (0.092, 0.63), PALETTE.blue)
    _arrow(ax, (0.163, 0.57), (0.207, 0.76), PALETTE.yellow, lw=1.5)
    _arrow(ax, (0.163, 0.52), (0.207, 0.53), PALETTE.teal, lw=1.4)
    _arrow(ax, (0.163, 0.46), (0.207, 0.32), PALETTE.muted, lw=1.0, style="--")

    # FastAPI <-> Redis
    _arrow(ax, (0.358, 0.78), (0.402, 0.78), PALETTE.teal, lw=1.4)
    _arrow(ax, (0.402, 0.74), (0.358, 0.74), PALETTE.teal, lw=1.2, style="--")

    # Cache miss -> CPU -> GPU
    _arrow(ax, (0.563, 0.78), (0.607, 0.78), PALETTE.orange, lw=1.4)
    _arrow(ax, (0.702, 0.70), (0.702, 0.65), PALETTE.orange, lw=1.4)

    # GPU <-> Redis ZSET / Hot Feature
    _arrow(ax, (0.607, 0.53), (0.563, 0.53), PALETTE.blue, lw=1.3)
    _arrow(ax, (0.563, 0.49), (0.607, 0.49), PALETTE.blue, lw=1.3)
    _arrow(ax, (0.563, 0.28), (0.607, 0.46), PALETTE.purple, lw=1.1, style="--")

    # Transcript route routed cleanly between ZSET and Hot Feature corridor (y=0.39)
    ax.plot([0.358, 0.582, 0.582], [0.47, 0.395, 0.27], color=PALETTE.teal, linewidth=1.3, zorder=5)
    _arrow(ax, (0.582, 0.27), (0.607, 0.27), PALETTE.teal, lw=1.35)

    # Workers -> Policy
    _arrow(ax, (0.798, 0.57), (0.842, 0.70), PALETTE.red, lw=1.5)
    _arrow(ax, (0.798, 0.27), (0.842, 0.32), PALETTE.teal, lw=1.4)
    _arrow(ax, (0.910, 0.58), (0.910, 0.49), PALETTE.yellow, lw=1.4)

    # Return verdict to Extension in clean bottom corridor (y = 0.065)
    ax.plot([0.910, 0.910, 0.092], [0.19, 0.065, 0.065], color=PALETTE.yellow, linewidth=1.4, linestyle="--", zorder=5)
    _arrow(ax, (0.092, 0.065), (0.092, 0.16), PALETTE.yellow, lw=1.4, style="--")
    ax.text(
        0.50,
        0.032,
        "Phản hồi JSON bất đồng bộ (AV mở khóa màn che sớm, Transcript bổ sung beep_spans)",
        ha="center",
        va="center",
        fontsize=8.0,
        color=PALETTE.yellow,
        zorder=7,
    )

    _callout(
        fig,
        "Nguyên tắc tách tầng: FastAPI chỉ làm điều phối bất đồng bộ; Redis giữ trạng thái cô lập theo phiên; GPU AV tách khỏi Transcript để bảo toàn trần P95 <= 500 ms.",
        edge=PALETTE.blue,
        face="#0A1820",
    )
    return _save_figure(fig, "fig01_backend_4layer_architecture.png")


def draw_fig02_sync_vs_async_dual_stream() -> Path:
    """Compare Blocking Sync single-request vs Non-blocking Async dual-stream timeline."""
    fig = plt.figure(figsize=(14.4, 8.0), dpi=300)
    fig.text(
        0.5,
        0.965,
        "Giao tiếp Đồng bộ gộp vs. Bất đồng bộ 2 luồng tại giây $t = 0\\text{ s}$",
        ha="center",
        va="top",
        fontsize=14.8,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.918,
        "Pha Steady-State (đọc từ đệm RAM sau prepare): tách AV (<= 500 ms) khỏi Transcript; khác Cold-Start $2.0\\text{–}4.5\\text{ s}$ khi video mới",
        ha="center",
        va="top",
        fontsize=9.4,
        color=PALETTE.blue,
    )

    # Top panel: Blocking Sync
    ax1 = fig.add_axes([0.11, 0.54, 0.84, 0.30])
    _style_axis(ax1)
    ax1.set_xlim(0, 2600)
    ax1.set_ylim(-0.6, 2.6)
    ax1.set_yticks([0.2, 1.1, 2.0])
    ax1.set_yticklabels(["Trình phát\n(UX)", "Nhánh\nTranscript", "Nhánh\nAudio-Visual"], color=PALETTE.text, fontsize=8.8)
    ax1.set_title(
        "A. Thiết kế gộp đồng bộ 1 request (Blocking) — AV xong sớm nhưng vẫn bị kẹt chờ Whisper",
        fontsize=10.0,
        fontweight="bold",
        color=PALETTE.red,
        loc="left",
        pad=8,
    )

    # Bars for Sync
    ax1.barh(2.0, 290, left=30, height=0.52, color=PALETTE.blue, edgecolor=PALETTE.text, linewidth=0.7, alpha=0.9)
    ax1.text(175, 2.0, "AV: $290\\text{ ms}$", ha="center", va="center", fontsize=7.8, fontweight="bold", color="#000000")
    ax1.barh(2.0, 1780, left=320, height=0.52, color=PALETTE.grid, edgecolor=PALETTE.red, linewidth=0.9, hatch="//", alpha=0.6)
    ax1.text(1210, 2.0, "Chờ rảnh (Blocked) theo Transcript...", ha="center", va="center", fontsize=8.0, color=PALETTE.red)

    ax1.barh(1.1, 2070, left=30, height=0.52, color=PALETTE.orange, edgecolor=PALETTE.text, linewidth=0.7, alpha=0.88)
    ax1.text(1065, 1.1, "Gom đoạn thoại + Faster-Whisper + RoBERTa ($\\approx 2100\\text{ ms}$)", ha="center", va="center", fontsize=8.0, fontweight="bold", color="#000000")

    ax1.barh(0.2, 2100, left=0, height=0.52, color=PALETTE.red, edgecolor=PALETTE.text, linewidth=0.7, alpha=0.85)
    ax1.text(1050, 0.2, "Màn che chờ (Safe Start bị kéo dài $> 2.1\\text{ s}$)", ha="center", va="center", fontsize=8.2, fontweight="bold", color=PALETTE.text)
    ax1.barh(0.2, 480, left=2100, height=0.52, color=PALETTE.teal, edgecolor=PALETTE.text, linewidth=0.7, alpha=0.85)
    ax1.text(2340, 0.2, "Phát", ha="center", va="center", fontsize=8.0, fontweight="bold", color="#000000")

    ax1.axvline(500, color=PALETTE.yellow, linestyle="--", linewidth=1.3)
    ax1.text(520, 2.42, "Trần mục tiêu $500\\text{ ms}$", fontsize=7.8, color=PALETTE.yellow)
    ax1.axvline(2100, color=PALETTE.red, linestyle=":", linewidth=1.3)

    # Bottom panel: Non-blocking Async Dual Stream
    ax2 = fig.add_axes([0.11, 0.15, 0.84, 0.30])
    _style_axis(ax2)
    ax2.set_xlim(0, 2600)
    ax2.set_ylim(-0.6, 2.6)
    ax2.set_yticks([0.2, 1.1, 2.0])
    ax2.set_yticklabels(["Trình phát\n(UX)", "Luồng 2:\nTranscript", "Luồng 1:\nAudio-Visual"], color=PALETTE.text, fontsize=8.8)
    ax2.set_xlabel("Thời gian phản hồi tính từ lúc mở video (ms)", fontsize=8.8, color=PALETTE.text)
    ax2.set_title(
        "B. Thiết kế tách 2 luồng bất đồng bộ (Async Dual-Stream) — Mở khóa ngay sau $320\\text{ ms}$",
        fontsize=10.0,
        fontweight="bold",
        color=PALETTE.teal,
        loc="left",
        pad=8,
    )

    ax2.barh(2.0, 290, left=30, height=0.52, color=PALETTE.blue, edgecolor=PALETTE.text, linewidth=0.7, alpha=0.95)
    ax2.text(175, 2.0, "$W_0$: $290\\text{ ms}$", ha="center", va="center", fontsize=7.6, fontweight="bold", color="#000000")
    ax2.barh(2.0, 260, left=600, height=0.52, color=PALETTE.blue, edgecolor=PALETTE.text, linewidth=0.7, alpha=0.75)
    ax2.text(730, 2.0, "$W_1$ (đón đầu)", ha="center", va="center", fontsize=7.3, fontweight="bold", color="#000000")
    ax2.barh(2.0, 260, left=1200, height=0.52, color=PALETTE.blue, edgecolor=PALETTE.text, linewidth=0.7, alpha=0.75)
    ax2.text(1330, 2.0, "$W_2$ (đón đầu)", ha="center", va="center", fontsize=7.3, fontweight="bold", color="#000000")
    ax2.barh(2.0, 260, left=1800, height=0.52, color=PALETTE.blue, edgecolor=PALETTE.text, linewidth=0.7, alpha=0.75)
    ax2.text(1930, 2.0, "$W_3$ (đón đầu)", ha="center", va="center", fontsize=7.3, fontweight="bold", color="#000000")

    ax2.barh(1.1, 1550, left=120, height=0.52, color=PALETTE.purple, edgecolor=PALETTE.text, linewidth=0.7, alpha=0.88)
    ax2.text(895, 1.1, "Chạy nền: VAD $\\rightarrow$ Faster-Whisper $\\rightarrow$ RoBERTa ($8\\text{ s}$ overlap $2\\text{ s}$)", ha="center", va="center", fontsize=7.8, color=PALETTE.text)
    ax2.annotate(
        "Trả beep_spans [s, e]\nvào Action Queue",
        xy=(1670, 1.1),
        xytext=(1820, 1.1),
        arrowprops={"arrowstyle": "->", "color": PALETTE.yellow, "lw": 1.3},
        fontsize=7.8,
        va="center",
        color=PALETTE.yellow,
    )

    ax2.barh(0.2, 320, left=0, height=0.52, color=PALETTE.yellow, edgecolor=PALETTE.text, linewidth=0.7, alpha=0.92)
    ax2.text(160, 0.2, "Safe Start", ha="center", va="center", fontsize=7.5, fontweight="bold", color="#000000")
    ax2.barh(0.2, 2260, left=320, height=0.52, color=PALETTE.teal, edgecolor=PALETTE.text, linewidth=0.7, alpha=0.88)
    ax2.text(1450, 0.2, "Mở khóa và phát video bình thường (Look-ahead chạy song song phía trước)", ha="center", va="center", fontsize=8.3, fontweight="bold", color="#000000")

    ax2.axvline(320, color=PALETTE.teal, linestyle="--", linewidth=1.3)
    ax2.axvline(500, color=PALETTE.yellow, linestyle="--", linewidth=1.2)
    ax2.text(520, 2.42, "Trần $500\\text{ ms}$ (đạt)", fontsize=7.8, color=PALETTE.teal)

    _callout(
        fig,
        "Kết luận: Audio-Visual gánh 3 nhãn rủi ro nặng (Violence, Disturbing, NSFW) nên được ưu tiên mở khóa màn che ở ~320 ms; Transcript chạy song song độc lập để chèn Beep.",
        edge=PALETTE.teal,
        face="#091B17",
    )
    return _save_figure(fig, "fig02_sync_vs_async_dual_stream.png")


def draw_fig03_redis_state_and_cache_hardening() -> Path:
    """Illustrate Redis 2-store architecture fixing Weaknesses #1, #3, #4, #10."""
    fig = plt.figure(figsize=(15.0, 8.4), dpi=300)
    fig.text(
        0.5,
        0.968,
        "Quản lý Trạng thái & Bộ nhớ đệm trên Redis (Gia cố Điểm yếu #1, #3, #4, #10)",
        ha="center",
        va="top",
        fontsize=14.6,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.924,
        "Tách kho trạng thái theo từng phiên (ZSET sắp thứ tự) khỏi kho Cache dùng chung lượng tử hóa theo lưới $W = 2.0\\text{ s}$",
        ha="center",
        va="top",
        fontsize=9.8,
        color=PALETTE.blue,
    )

    ax = fig.add_axes([0.02, 0.10, 0.96, 0.80])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # Left half: Session State (ZSET + Atomic Hysteresis)
    _zone(
        ax, 0.015, 0.05, 0.47, 0.90,
        "Kho 1: Trạng thái Riêng theo Phiên (Session State)",
        "Khóa: session:{session_id}:video:{video_id}:hist  |  TTL = 300 s",
        PALETTE.blue, "#071018",
    )

    # Two isolated sessions
    _node(
        ax, 0.035, 0.69, 0.20, 0.17,
        "Phiên A (Trẻ 1)",
        "Đang xem phút 1\nwindow_idx = 30\nsession_id = a1f9...",
        PALETTE.blue,
    )
    _node(
        ax, 0.265, 0.69, 0.20, 0.17,
        "Phiên B (Trẻ 2)",
        "Đang xem phút 10\nwindow_idx = 300\nsession_id = 7c02...",
        PALETTE.teal,
    )
    ax.text(0.25, 0.775, "Cô lập\n100%", ha="center", va="center", fontsize=7.6, fontweight="bold", color=PALETTE.yellow)

    # ZSET visual queue box
    ax.add_patch(
        patches.FancyBboxPatch(
            (0.035, 0.34), 0.43, 0.29,
            boxstyle="round,pad=0.004,rounding_size=0.01",
            facecolor=PALETTE.panel,
            edgecolor=PALETTE.blue,
            linewidth=1.2,
            zorder=3,
        )
    )
    ax.text(
        0.25, 0.605,
        "Redis Sorted Set (ZSET) — Sắp theo score = window_idx (chống lệch thứ tự)",
        ha="center", va="center", fontsize=8.0, fontweight="bold", color=PALETTE.yellow, zorder=5,
    )
    # Draw 8 vector strips inside ZSET
    slot_xs = np.linspace(0.05, 0.405, 8)
    labels = ["$t-7$", "$t-6$", "$t-5$", "$t-4$", "$t-3$", "$t-2$", "$t-1$", "$t$"]
    for idx, sx in enumerate(slot_xs):
        col = PALETTE.yellow if idx == 7 else PALETTE.blue
        _draw_vector_strip(ax, float(sx), 0.46, 0.042, 0.095, 6, col, labels[idx])
    ax.text(
        0.25, 0.38,
        "Mỗi ô = $2304\\text{ dim}$ (VideoMAE $768$ + SigLIP $768$ + AST $768$, FP16 $\\approx 4.6\\text{ KB}$)\nCửa sổ $t+1$ xong trước $t$ vẫn xếp đúng vị trí nhân quả",
        ha="center", va="center", fontsize=7.2, color=PALETTE.text, linespacing=1.35, zorder=5,
    )

    # Atomic Seek Flush + Hysteresis box
    _node(
        ax, 0.035, 0.09, 0.43, 0.20,
        "Seek Reset & Hysteresis nguyên tử (Redis Lua Script)",
        "Nếu is_seek = true hoặc $|\\text{idx}_{\\text{new}} - \\text{idx}_{\\text{prev}}| > 1$:\nXóa đồng thời cả ZSET hist và bộ đếm hyst (tránh cộng dồn 2 cảnh rời)\nĐệm $0$ khi mới tua tới; không ghi kết quả cold-start vào Shared Cache",
        PALETTE.red, "#1A0D0E",
    )

    _arrow(ax, (0.135, 0.69), (0.18, 0.63), PALETTE.blue, lw=1.3)
    _arrow(ax, (0.25, 0.34), (0.25, 0.29), PALETTE.red, lw=1.3)

    # Right half: Shared Cache & Hardening
    _zone(
        ax, 0.515, 0.05, 0.47, 0.90,
        "Kho 2: Cache Dùng chung toàn Server (Shared Cache)",
        "RAM ước tính: $100\\text{k}$ video $\\approx 5\\text{–}10\\text{ MB}$  |  Eviction: allkeys-lru",
        PALETTE.teal, "#071612",
    )

    # Quantization box
    _node(
        ax, 0.535, 0.68, 0.43, 0.18,
        "1. Lượng tử hóa mốc thời gian (Đa nền tảng #3)",
        "Tua mốc lẻ $120.2\\text{ s},\\ 121.4\\text{ s} \\rightarrow \\lfloor t / 2.0 \\rfloor = 60$\nKhóa chuẩn: av_v3:{source}:{video_id}:w2:60  (gắn model_version)",
        PALETTE.yellow,
    )

    # Hot Feature Cache box
    _node(
        ax, 0.535, 0.40, 0.43, 0.22,
        "2. Hot Feature Cache (Vá History Hole #4)",
        "Khóa: feat:av:v3:{video_id}:w:{idx}  (FP16, $4.6\\text{ KB}$, TTL $5\\text{–}10\\text{ m}$)\nKhi user B đi hết chuỗi Cache Hit sang cửa sổ Cache Miss:\nNạp lại $[w-L+1 \\dots w-1]$ từ Redis trong $< 2\\text{ ms}$ thay vì chạy lại GPU",
        PALETTE.purple,
    )

    # Anti-poisoning Global Verdict box
    _node(
        ax, 0.535, 0.09, 0.43, 0.25,
        "3. Chống báo động giả khóa oan Global HARD_BLOCK",
        "Khóa: video_verdict:v3:{source}:{video_id}  (JSON $\\approx 80\\text{ B}$, TTL $1\\text{–}24\\text{ h}$)\n• Hướng 2 triệt tiêu giả mạo frame từ Client (Server tự tải video thật)\n• Toàn hệ thống: vẫn giữ điều kiện xác nhận để tránh báo động giả\n  (context_len $\\geq L_{\\min}$ + Quorum đa phiên)",
        PALETTE.red, "#1A0D0E",
    )

    _arrow(ax, (0.75, 0.68), (0.75, 0.62), PALETTE.yellow, lw=1.3)
    _arrow(ax, (0.75, 0.40), (0.75, 0.34), PALETTE.purple, lw=1.3)
    # Cross bridge: Hot Feature -> Session ZSET
    _arrow(ax, (0.535, 0.51), (0.465, 0.51), PALETTE.purple, lw=1.5, style="--")
    ax.text(
        0.50,
        0.565,
        "Nạp lại\n$L-1$ vec",
        ha="center",
        va="center",
        fontsize=7.0,
        fontweight="bold",
        color=PALETTE.purple,
        bbox={"boxstyle": "round,pad=0.22", "facecolor": "#000000", "edgecolor": PALETTE.purple, "lw": 0.7},
        zorder=8,
    )

    _callout(
        fig,
        "Ghi chú thiết kế: Tách rạch ròi Session State (TTL 5 phút) khỏi Shared Cache (allkeys-lru) giúp 100.000 video chỉ tốn 5–10 MB RAM mà không xảy ra xung đột hay đầu độc chéo.",
        edge=PALETTE.teal,
        face="#081A16",
    )
    return _save_figure(fig, "fig03_redis_state_and_cache_hardening.png")


def draw_fig04_cpu_decode_and_dynamic_batching() -> Path:
    """Visualize CPU Decode offloading, Batch Window, Shared Decoding and GPU Dynamic Batching."""
    fig = plt.figure(figsize=(15.2, 8.2), dpi=300)
    fig.text(
        0.5,
        0.968,
        "Giải nút thắt CPU Decoding & Cơ chế Dynamic Batching trên GPU Worker",
        ha="center",
        va="top",
        fontsize=14.8,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.924,
        "Gom $B$ cửa sổ từ nhiều video khác nhau trong $t_{\\text{wait}} = 35\\text{ ms}$ (kèm làn ưu tiên $t=0$) để tính song song 1 lượt",
        ha="center",
        va="top",
        fontsize=9.8,
        color=PALETTE.blue,
    )

    ax = fig.add_axes([0.02, 0.10, 0.96, 0.80])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # Stage 1: Incoming requests
    _zone(ax, 0.01, 0.08, 0.19, 0.85, "1. Nhiều video cùng lúc", "10 trẻ mở 10 video", PALETTE.blue, "#071018")
    req_specs = [
        (0.70, "Video #1 (t=0s)", "PRIORITY: video_id + t", PALETTE.yellow),
        (0.51, "Video #2 (t=44s)", "Tín hiệu nhẹ: vid + t", PALETTE.blue),
        (0.32, "Video #3 (t=128s)", "Tín hiệu nhẹ: vid + t", PALETTE.blue),
        (0.13, "Đệm RAM 20–30 s", "media_fetcher.py (240p)", PALETTE.orange),
    ]
    for ry, title, body, col in req_specs:
        _node(ax, 0.024, ry, 0.162, 0.14, title, body, col, title_fs=8.0, body_fs=7.0)

    # Stage 2: Micro-Scheduler / Batch Window
    _zone(ax, 0.23, 0.08, 0.21, 0.85, "2. Dynamic Batcher", "Hàng đợi gom lô có giới hạn", PALETTE.yellow, "#141207")
    _node(
        ax, 0.245, 0.67, 0.18, 0.17,
        "Làn ưu tiên (t = 0s)",
        "Bypass chờ gom lô dài\nƯu tiên xả ngay để\ngỡ Safe Curtain sớm",
        PALETTE.yellow, "#1E1908",
    )
    _node(
        ax, 0.245, 0.37, 0.18, 0.24,
        "Batch Window",
        "Chờ tối đa $t_{\\text{wait}} = 35\\text{ ms}$\nhoặc đủ $B_{\\max} = 8$ cửa sổ\nChống đói GPU\nBackpressure: Semaphore",
        PALETTE.blue,
    )
    _node(
        ax, 0.245, 0.12, 0.18, 0.19,
        "media_fetcher.py",
        "Đệm $20\\text{–}30\\text{ s}$: $240\\text{p}$ nén\n+ PCM $16\\text{ kHz}$ trên RAM\nGiải mã cuốn chiếu $2\\text{ s}$",
        PALETTE.orange,
    )

    # Stage 3: Batched Tensor + GPU Forward
    _zone(ax, 0.47, 0.08, 0.29, 0.85, "3. GPU Worker (1 Process / 1 GPU)", "Shared Decoding + FP16 inference_mode", PALETTE.orange, "#160E07")
    _node(
        ax, 0.486, 0.68, 0.258, 0.16,
        "Xếp chồng Tensor 5D (Batch B)",
        "Visual: $(B, 16, 3, 224, 224)$\nShared Decode lấy 4 khung $(2, 6, 10, 14)$\nAudio: $(B,\\ \\text{Log-Mel } 16\\text{ kHz})$",
        PALETTE.yellow,
    )
    _node(
        ax, 0.486, 0.39, 0.258, 0.23,
        "3 Frozen Backbones (1 lượt GPU)",
        "VideoMAE-base $\\rightarrow (B, 768)$\nSigLIP-base ($N_{\\text{CLIP}}=4$) $\\rightarrow (B, 768)$\nAST-AudioSet $\\rightarrow (B, 768)$\nThời gian $B=8$ chỉ nhỉnh hơn $B=1$ nhẹ",
        PALETTE.orange, "#1F130A",
    )
    _node(
        ax, 0.486, 0.12, 0.258, 0.21,
        "Tách lô & Chạy causal_fusion_v3",
        "Đẩy từng vector $b \\in [1..B]$ vào đúng\nZSET phiên $b$ $\\rightarrow$ tensor $(B, L, 2304)$\nChạy Causal Cross-Modal Attention\n+ SigLIP Domain Router ($< 0.1\\text{ ms}$)",
        PALETTE.teal, "#0A1715",
    )

    # Stage 4: Unbatch & Return
    _zone(ax, 0.79, 0.08, 0.20, 0.85, "4. Trả đúng phiên", "Độc lập từng trình duyệt", PALETTE.teal, "#071612")
    out_specs = [
        (0.68, "Trả Future #1", "Video #1 (t=0s): ALLOW", PALETTE.yellow),
        (0.47, "Trả Future #2", "Video #2 (t=44s): ALLOW", PALETTE.teal),
        (0.26, "Trả Future #3", "Video #3 (t=128s): BLOCK", PALETTE.red),
    ]
    for oy, title, body, col in out_specs:
        _node(ax, 0.805, oy, 0.17, 0.16, title, body, col, title_fs=8.0, body_fs=7.2)

    # Arrows Stage 1 -> Stage 2
    _arrow(ax, (0.186, 0.77), (0.245, 0.755), PALETTE.yellow, lw=1.45)
    _arrow(ax, (0.186, 0.58), (0.245, 0.53), PALETTE.blue, lw=1.3)
    _arrow(ax, (0.186, 0.39), (0.245, 0.45), PALETTE.blue, lw=1.3)
    _arrow(ax, (0.186, 0.20), (0.245, 0.21), PALETTE.orange, lw=1.3)
    _arrow(ax, (0.335, 0.31), (0.335, 0.37), PALETTE.orange, lw=1.3)

    # Stage 2 -> Stage 3
    _arrow(ax, (0.425, 0.755), (0.486, 0.77), PALETTE.yellow, lw=1.45)
    _arrow(ax, (0.425, 0.49), (0.486, 0.73), PALETTE.blue, lw=1.4)
    _arrow(ax, (0.615, 0.68), (0.615, 0.62), PALETTE.yellow, lw=1.4)
    _arrow(ax, (0.615, 0.39), (0.615, 0.33), PALETTE.teal, lw=1.4)

    # Stage 3 -> Stage 4
    _arrow(ax, (0.744, 0.25), (0.805, 0.74), PALETTE.yellow, lw=1.3, rad=-0.12)
    _arrow(ax, (0.744, 0.22), (0.805, 0.54), PALETTE.teal, lw=1.3, rad=-0.06)
    _arrow(ax, (0.744, 0.19), (0.805, 0.33), PALETTE.red, lw=1.3)

    _callout(
        fig,
        "Điểm then chốt: Server tự kéo đệm 240p + PCM 16 kHz (giải mã cuốn chiếu từng 2 s); tách 1 GPU Worker duy nhất khỏi FastAPI tránh nhân N lần VRAM khi chạy đa worker.",
        edge=PALETTE.orange,
        face="#1C1208",
    )
    return _save_figure(fig, "fig04_cpu_decode_and_dynamic_batching.png")


def draw_fig05_tiered_policy_and_fail_closed() -> Path:
    """Visualize Temperature Scaling + Hysteresis curve and Fail-Closed Safe Curtain state machine."""
    fig = plt.figure(figsize=(15.0, 8.2), dpi=300)
    fig.text(
        0.5,
        0.968,
        "Chính sách Phản ứng Phân cấp (Hysteresis) & Cơ chế An toàn Fail-Closed",
        ha="center",
        va="top",
        fontsize=14.8,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.924,
        "Áp ngưỡng hiệu chuẩn từ causal_fusion_v3 (calibration.json) kết hợp Màn che Khởi động (Safe Curtain) khi mất kết nối $\\geq 3\\text{ s}$",
        ha="center",
        va="top",
        fontsize=9.8,
        color=PALETTE.blue,
    )

    # Left: Probability timeline with Hysteresis (violence thresholds from v3: tau_med=0.31, tau_high=0.6578)
    ax_l = fig.add_axes([0.06, 0.16, 0.45, 0.67])
    _style_axis(ax_l)
    windows = np.arange(0, 14)
    probs = np.array([0.05, 0.08, 0.44, 0.11, 0.07, 0.09, 0.36, 0.48, 0.15, 0.10, 0.78, 0.12, 0.06, 0.05])
    tau_med = 0.31
    tau_high = 0.6578

    ax_l.plot(windows, probs, color=PALETTE.blue, marker="o", linewidth=2.0, markersize=6.0, label="$p_t$ sau Temperature Scaling ($T=0.8185$)")
    ax_l.axhline(tau_high, color=PALETTE.red, linestyle="--", linewidth=1.4, label="$\\tau_{\\text{high}} = 0.6578$ (Hard Block tức thì)")
    ax_l.axhline(tau_med, color=PALETTE.yellow, linestyle="--", linewidth=1.3, label="$\\tau_{\\text{med}} = 0.3100$ (cần $2$ cửa sổ liên tiếp)")

    ax_l.axhspan(tau_med, tau_high, color=PALETTE.yellow, alpha=0.07)
    ax_l.axhspan(tau_high, 1.0, color=PALETTE.red, alpha=0.08)

    # Highlight 3 cases
    ax_l.scatter([2], [0.44], color=PALETTE.teal, s=110, zorder=7)
    ax_l.annotate(
        "Gai nhiễu đơn lẻ ($1$ cửa sổ)\nBỏ qua $\\rightarrow$ ALLOW",
        xy=(2, 0.44), xytext=(0.4, 0.54),
        arrowprops={"arrowstyle": "->", "color": PALETTE.teal, "lw": 1.2},
        fontsize=7.6, color=PALETTE.teal, fontweight="bold",
    )

    ax_l.scatter([6, 7], [0.36, 0.48], color=PALETTE.orange, s=110, zorder=7)
    ax_l.annotate(
        "$2$ cửa sổ liên tiếp $> \\tau_{\\text{med}}$\n$\\rightarrow$ HARD BLOCK",
        xy=(7, 0.48), xytext=(4.2, 0.74),
        arrowprops={"arrowstyle": "->", "color": PALETTE.orange, "lw": 1.2},
        fontsize=7.6, color=PALETTE.orange, fontweight="bold",
    )

    ax_l.scatter([10], [0.78], color=PALETTE.red, s=120, zorder=7)
    ax_l.annotate(
        "$p_{10} = 0.78 \\geq \\tau_{\\text{high}}$\nChặn ngay tức thì",
        xy=(10, 0.78), xytext=(8.6, 0.90),
        arrowprops={"arrowstyle": "->", "color": PALETTE.red, "lw": 1.2},
        fontsize=7.6, color=PALETTE.red, fontweight="bold",
    )

    # Soft intervention bar at bottom with clean upward annotation
    ax_l.add_patch(
        patches.Rectangle((3.7, 0.01), 1.6, 0.055, facecolor=PALETTE.purple, alpha=0.82, edgecolor=PALETTE.text, linewidth=0.6)
    )
    ax_l.text(4.5, 0.037, "Beep", ha="center", va="center", fontsize=6.8, fontweight="bold", color=PALETTE.text)
    ax_l.annotate(
        "Soft Intervention\n(chỉ Toxic Speech)",
        xy=(4.5, 0.068), xytext=(4.5, 0.18),
        ha="center", va="bottom",
        arrowprops={"arrowstyle": "->", "color": PALETTE.purple, "lw": 1.1},
        fontsize=7.3, fontweight="bold", color=PALETTE.purple,
    )

    ax_l.set_ylim(-0.02, 1.02)
    ax_l.set_xlim(-0.5, 13.5)
    ax_l.set_xticks(windows)
    ax_l.set_xlabel("Chỉ số cửa sổ $w$ ($W = 2.0\\text{ s}$)", fontsize=8.8, color=PALETTE.text)
    ax_l.set_ylabel("Xác suất đã hiệu chuẩn $p_t$ (nhãn Violence)", fontsize=8.8, color=PALETTE.text)
    ax_l.set_title("A. Lọc nhiễu bằng Hysteresis 2 ngưỡng (causal_fusion_v3)", fontsize=10.0, fontweight="bold", color=PALETTE.yellow, pad=10)
    ax_l.legend(loc="lower right", frameon=True, facecolor=PALETTE.bg, edgecolor=PALETTE.grid, fontsize=7.5)

    # Right: Fail-Closed State Machine
    ax_r = fig.add_axes([0.54, 0.13, 0.44, 0.73])
    ax_r.set_xlim(0, 1)
    ax_r.set_ylim(0, 1)
    ax_r.axis("off")

    _zone(ax_r, 0.01, 0.02, 0.98, 0.95, "B. Máy trạng thái An toàn trên Extension (Fail-Closed)", "Không bao giờ cho phát tiếp không kiểm duyệt khi mất API", PALETTE.red, "#0D090B")

    _node(ax_r, 0.08, 0.74, 0.38, 0.14, "SAFE_START (t = 0s)", "Tạm dừng + Loading Overlay\nChờ cửa sổ đầu $W_0$", PALETTE.yellow)
    _node(ax_r, 0.56, 0.74, 0.38, 0.14, "PLAYING_LOOKAHEAD", "Phát bình thường\nĐệm trước $5\\text{–}10\\text{ s}$", PALETTE.teal)
    _node(ax_r, 0.56, 0.44, 0.38, 0.16, "SOFT_INTERVENTION", "Chỉ dính Toxic Speech\nChèn Beep + che phụ đề\nđúng mốc [start, end]", PALETTE.purple)
    _node(ax_r, 0.08, 0.44, 0.38, 0.16, "SAFE_CURTAIN (Fail-Closed)", "Mất API $\\geq 3\\text{ s}$ / 503 / 504\nPause + Blur + Mute\nRetry Backoff + Jitter", PALETTE.orange, "#1F1409")
    _node(ax_r, 0.25, 0.10, 0.52, 0.19, "HARD_BLOCK (Khóa cứng phiên)", "Dính Violence / Disturbing / NSFW\nKhóa trình phát trước khi Playhead chạm cảnh vi phạm\nHiển thị màn hình cảnh báo an toàn", PALETTE.red, "#200B0C")

    _arrow(ax_r, (0.46, 0.81), (0.56, 0.81), PALETTE.teal, lw=1.5)
    ax_r.text(0.51, 0.855, "$W_0$ an toàn", ha="center", va="center", fontsize=7.2, color=PALETTE.teal)

    _arrow(ax_r, (0.75, 0.74), (0.75, 0.60), PALETTE.purple, lw=1.4)
    _arrow(ax_r, (0.81, 0.60), (0.81, 0.74), PALETTE.teal, lw=1.2, style="--")

    # Playing -> Safe Curtain (>= 3s) and recovery (clean non-overlapping labels)
    _arrow(ax_r, (0.56, 0.76), (0.42, 0.60), PALETTE.orange, lw=1.4, rad=0.14)
    ax_r.text(
        0.41, 0.675, "Lỗi $\\geq 3\\text{ s}$\nhoặc Seek",
        ha="center", va="center", fontsize=7.0, color=PALETTE.orange,
        bbox={"boxstyle": "round,pad=0.15", "facecolor": "#0D090B", "edgecolor": "none"},
        zorder=7,
    )
    _arrow(ax_r, (0.46, 0.58), (0.61, 0.74), PALETTE.teal, lw=1.3, style="--", rad=-0.16)
    ax_r.text(
        0.60, 0.645, "API khỏe lại\n(200 OK)",
        ha="center", va="center", fontsize=7.0, color=PALETTE.teal,
        bbox={"boxstyle": "round,pad=0.15", "facecolor": "#0D090B", "edgecolor": "none"},
        zorder=7,
    )

    # Safe Start -> Hard Block routed cleanly along left edge; Playing -> Hard Block along middle-right
    ax_r.plot([0.08, 0.04, 0.04, 0.25], [0.81, 0.81, 0.19, 0.19], color=PALETTE.red, linewidth=1.35, zorder=5)
    _arrow(ax_r, (0.20, 0.19), (0.25, 0.19), PALETTE.red, lw=1.4)
    ax_r.plot([0.56, 0.51, 0.51], [0.75, 0.75, 0.29], color=PALETTE.red, linewidth=1.35, zorder=5)
    _arrow(ax_r, (0.51, 0.34), (0.51, 0.29), PALETTE.red, lw=1.4)
    ax_r.text(
        0.51, 0.365, "Vượt $\\tau_{\\text{high}}$\nhoặc $2 \\times \\tau_{\\text{med}}$",
        ha="center", va="center", fontsize=7.1, color=PALETTE.red,
        bbox={"boxstyle": "round,pad=0.18", "facecolor": "#0D090B", "edgecolor": PALETTE.red, "lw": 0.6},
        zorder=8,
    )

    _callout(
        fig,
        "Nguyên tắc Fail-Closed: Nếu API chậm dưới 3 s và bộ đệm Look-ahead vẫn còn kết quả an toàn thì phát tiếp; quá 3 s lập tức bật Safe Curtain và tự gỡ khi máy chủ hồi phục.",
        edge=PALETTE.red,
        face="#220D0E",
    )
    return _save_figure(fig, "fig05_tiered_policy_and_fail_closed.png")


def draw_fig06_stress_test_latency_throughput() -> Path:
    """Visualize Stress Test curves: P50/P95/P99 Latency, Throughput, Saturation Point and Peak VRAM."""
    fig = plt.figure(figsize=(15.0, 8.0), dpi=300)
    fig.text(
        0.5,
        0.968,
        "Phân tích Stress Test chọn Kích thước lô $(B_{\\max}, t_{\\text{wait}})$ tối ưu trên GPU",
        ha="center",
        va="top",
        fontsize=14.8,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.924,
        "Đánh đổi Latency phân vị ($P_{95}$) với Throughput và Peak VRAM — Ưu tiên giữ vững trần $P_{95} \\leq 500\\text{ ms}$",
        ha="center",
        va="top",
        fontsize=9.8,
        color=PALETTE.blue,
    )

    batches = np.array([1, 2, 4, 8, 16, 32])
    x_pos = np.arange(len(batches))

    # Illustrative realistic GPU benchmark curves consistent with Config B (B=8, 120 win/s, P95=280ms) vs Config A (B=32, 200 win/s, P95=800ms)
    p50 = np.array([95, 110, 140, 195, 315, 560])
    p95 = np.array([135, 165, 210, 280, 485, 800])
    p99 = np.array([165, 200, 255, 345, 610, 960])
    throughput = np.array([22, 42, 78, 120, 178, 200])
    vram_gb = np.array([2.4, 2.9, 3.8, 5.4, 8.6, 14.2])

    # Left subplot: Latency & Throughput
    ax1 = fig.add_axes([0.065, 0.16, 0.47, 0.66])
    _style_axis(ax1)

    ax1.plot(x_pos, p50, color=PALETTE.teal, marker="o", linewidth=1.9, label="$P_{50}$ Latency (ms)")
    ax1.plot(x_pos, p95, color=PALETTE.yellow, marker="s", linewidth=2.4, label="$P_{95}$ Latency (ms) — chỉ số chốt")
    ax1.plot(x_pos, p99, color=PALETTE.orange, marker="^", linewidth=1.8, linestyle="--", label="$P_{99}$ Latency (ms)")
    ax1.axhline(500, color=PALETTE.red, linestyle="-.", linewidth=1.5, label="Trần cứng Look-ahead ($500\\text{ ms}$)")

    ax1.axvspan(2.6, 3.4, color=PALETTE.teal, alpha=0.14)
    ax1.annotate(
        "Cấu hình B (Chọn: $B=8$)\n$P_{95} = 280\\text{ ms} \\leq 500\\text{ ms}$\nThroughput $= 120\\text{ win/s}$",
        xy=(3, 280), xytext=(0.45, 570),
        arrowprops={"arrowstyle": "->", "color": PALETTE.teal, "lw": 1.4},
        fontsize=8.0, fontweight="bold", color=PALETTE.teal,
        bbox={"boxstyle": "round,pad=0.3", "facecolor": "#091A16", "edgecolor": PALETTE.teal, "lw": 1.0},
    )
    ax1.annotate(
        "Cấu hình A (Loại: $B=32$)\n$P_{95} = 800\\text{ ms}$ (vỡ đệm)\nBão hòa GPU ($200\\text{ win/s}$)",
        xy=(5, 800), xytext=(2.6, 850),
        arrowprops={"arrowstyle": "->", "color": PALETTE.red, "lw": 1.4},
        fontsize=7.9, fontweight="bold", color=PALETTE.red,
        bbox={"boxstyle": "round,pad=0.3", "facecolor": "#200B0C", "edgecolor": PALETTE.red, "lw": 1.0},
    )

    ax1.set_xticks(x_pos)
    ax1.set_xticklabels([f"$B={b}$" for b in batches], color=PALETTE.text, fontsize=8.8)
    ax1.set_ylabel("Độ trễ End-to-End (ms)", fontsize=8.8, color=PALETTE.text)
    ax1.set_xlabel("Kích thước lô tối đa $B_{\\max}$ (với $t_{\\text{wait}} = 35\\text{ ms}$)", fontsize=8.8, color=PALETTE.text)
    ax1.set_ylim(0, 1060)
    ax1.set_title("A. Đường cong Latency phân vị & Throughput (số liệu minh họa kịch bản quét)", fontsize=9.6, fontweight="bold", color=PALETTE.yellow, pad=10)

    ax1_r = ax1.twinx()
    ax1_r.plot(x_pos, throughput, color=PALETTE.blue, marker="D", linewidth=2.0, linestyle=":", label="Throughput (cửa sổ/giây)")
    ax1_r.set_ylabel("Throughput (cửa sổ / giây)", fontsize=8.8, color=PALETTE.blue)
    ax1_r.tick_params(colors=PALETTE.blue, labelsize=8.2)
    ax1_r.spines["top"].set_visible(False)
    ax1_r.spines["right"].set_color(PALETTE.blue)
    ax1_r.set_ylim(0, 260)

    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax1_r.get_legend_handles_labels()
    ax1.legend(lines1 + lines2, labels1 + labels2, loc="upper left", frameon=True, facecolor=PALETTE.bg, edgecolor=PALETTE.grid, fontsize=7.2)

    # Right subplot: Peak VRAM & OOM margin
    ax2 = fig.add_axes([0.62, 0.16, 0.34, 0.66])
    _style_axis(ax2)
    bar_colors = [PALETTE.teal, PALETTE.teal, PALETTE.teal, PALETTE.blue, PALETTE.orange, PALETTE.red]
    bars = ax2.bar(x_pos, vram_gb, width=0.58, color=bar_colors, edgecolor=PALETTE.text, linewidth=0.75, alpha=0.9)
    for rect, val in zip(bars, vram_gb, strict=True):
        ax2.text(
            rect.get_x() + rect.get_width() / 2,
            val + 0.35,
            f"${val:.1f}\\text{{ GB}}$",
            ha="center", va="bottom", fontsize=7.8, fontweight="bold", color=PALETTE.text,
        )

    ax2.axhline(15.0, color=PALETTE.red, linestyle="--", linewidth=1.4, label="Trần VRAM GPU $16\\text{ GB}$ (T4)")
    ax2.axhline(12.0, color=PALETTE.yellow, linestyle=":", linewidth=1.2, label="Vùng an toàn (chừa đệm allocator)")
    ax2.axhspan(12.0, 16.5, color=PALETTE.red, alpha=0.08)

    ax2.set_xticks(x_pos)
    ax2.set_xticklabels([f"$B={b}$" for b in batches], color=PALETTE.text, fontsize=8.8)
    ax2.set_ylabel("Đỉnh bộ nhớ Peak VRAM (GB, FP16)", fontsize=8.8, color=PALETTE.text)
    ax2.set_xlabel("Kích thước lô $B_{\\max}$", fontsize=8.8, color=PALETTE.text)
    ax2.set_ylim(0, 17.0)
    ax2.set_title("B. Peak VRAM & Biên an toàn OOM (torch.cuda.max_memory_allocated)", fontsize=9.4, fontweight="bold", color=PALETTE.yellow, pad=10)
    ax2.legend(loc="upper left", frameon=True, facecolor=PALETTE.bg, edgecolor=PALETTE.grid, fontsize=7.5)

    _callout(
        fig,
        "Quy tắc chọn cấu hình: Chọn cặp (B_max, t_wait) đạt Throughput cao nhất trong miền P95 <= 500 ms và VRAM dưới vùng cảnh báo OOM; muốn tăng tải thì nhân bản GPU Worker (Horizontal Scaling).",
        edge=PALETTE.yellow,
        face="#1B1808",
    )
    return _save_figure(fig, "fig06_stress_test_latency_throughput.png")


def draw_fig07_deployment_modal_vs_selfhost() -> Path:
    """Compare Modal Starter (Primary) and Google Colab T4 + Cloudflare Tunnel (Fallback)."""
    fig = plt.figure(figsize=(15.4, 8.6), dpi=300)
    fig.text(
        0.5,
        0.968,
        "Kiến trúc Hạ tầng Triển khai: Modal Starter (Chính) & Colab T4 Tunnel (Dự phòng)",
        ha="center",
        va="top",
        fontsize=14.6,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.924,
        "100% mô hình chạy trên GPU T4 đám mây (không cần máy cá nhân có GPU) · Extension chỉ nhận JSON",
        ha="center",
        va="top",
        fontsize=9.8,
        color=PALETTE.blue,
    )

    ax = fig.add_axes([0.02, 0.10, 0.96, 0.80])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # Left half: A. Modal Starter (Primary)
    _zone(
        ax, 0.015, 0.04, 0.47, 0.92,
        "A. Modal Starter (Chính — Demo gắn GitHub)",
        "URL cố định · Scale-to-zero · Free Tier (giới hạn 30 USD/tháng)",
        PALETTE.teal, "#061412",
    )
    _node(
        ax, 0.045, 0.72, 0.41, 0.145,
        "Chrome Extension (Mặc định)",
        "Tải nhẹ vài trăm KB · URL cố định https://<app>.modal.run\n"
        "Nút Đánh thức /readyz · Cold-start SERVER_WAKING_UP <= 35 s",
        PALETTE.blue,
    )
    _zone(
        ax, 0.040, 0.25, 0.42, 0.39,
        "1 Container duy nhất",
        "max_containers=1 · scaledown=180 s · limit 30 USD",
        PALETTE.yellow, "#141207",
    )
    _node(
        ax, 0.055, 0.275, 0.195, 0.25,
        "Compute (GPU + CPU)",
        "gpu=\"T4\" (AV FP16)\n"
        "cpu=4.0 (ffmpeg 240p\n"
        "+ Whisper int8 + RoBERTa)\n"
        "memory=12288 MB",
        PALETTE.orange,
    )
    _node(
        ax, 0.260, 0.275, 0.185, 0.25,
        "State & Bảo vệ",
        "STORE_BACKEND=memory\n"
        "Modal Secrets (API Key)\n"
        "Rate Limit 30–60 req/phút\n"
        "DEMO_ACCESS_CODE",
        PALETTE.yellow,
    )
    _node(
        ax, 0.045, 0.065, 0.41, 0.125,
        "Modal Volume (Lưới an toàn D1)",
        "Pre-cached Demo Pack (4–6 video) · Fallback khi YouTube chặn IP cloud",
        PALETTE.red, "#1A0D0E",
    )
    _arrow(ax, (0.25, 0.72), (0.25, 0.64), PALETTE.blue)
    ax.text(0.265, 0.68, "HTTPS JSON", fontsize=7.6, color=PALETTE.blue, va="center")
    _arrow(ax, (0.25, 0.25), (0.25, 0.19), PALETTE.red, style="--")
    ax.text(0.265, 0.22, "Fallback D1", fontsize=7.6, color=PALETTE.red, va="center")

    # Right half: B. Google Colab T4 + Cloudflare Quick Tunnel (Fallback)
    _zone(
        ax, 0.515, 0.04, 0.47, 0.92,
        "B. Google Colab T4 + Cloudflare Tunnel (Dự phòng thực tế)",
        "Thay thế máy cá nhân không có GPU · Dùng chung mã nguồn src/childsafe_api/",
        PALETTE.purple, "#110B19",
    )
    _node(
        ax, 0.545, 0.72, 0.41, 0.145,
        "Chrome Extension (Dán URL vào Popup)",
        "Dán https://<slug>.trycloudflare.com -> Lưu & Kiểm tra /readyz\n"
        "Đã cấp sẵn quyền https://*.trycloudflare.com/* trong host_permissions",
        PALETTE.blue,
    )
    _node(
        ax, 0.545, 0.495, 0.41, 0.15,
        "Cloudflare Quick Tunnel",
        "cloudflared tunnel --url http://127.0.0.1:8000\n"
        "Sinh URL HTTPS tạm thời · Thời gian phản hồi < 3 s (trần 100 s)",
        PALETTE.purple,
    )
    _node(
        ax, 0.545, 0.25, 0.41, 0.175,
        "Google Colab T4 (2 vCPU · 16 GB VRAM · ~12.7 GB RAM)",
        "uvicorn --workers 1 · STORE_BACKEND=memory\n"
        "AV FP16 + TRANSCRIPT_DEVICE=cuda (int8_float16, giảm tải cho 2 vCPU)",
        PALETTE.yellow, "#141207",
    )
    _node(
        ax, 0.545, 0.065, 0.41, 0.125,
        "Google Drive 5TB (Cache CF1/CF3)",
        "Copy weights vào Colab (< 20 s) · Chứa sẵn Pre-cached Demo Pack",
        PALETTE.teal, "#071612",
    )
    _arrow(ax, (0.75, 0.72), (0.75, 0.645), PALETTE.blue)
    ax.text(0.765, 0.682, "HTTPS JSON", fontsize=7.6, color=PALETTE.blue, va="center")
    _arrow(ax, (0.75, 0.495), (0.75, 0.425), PALETTE.purple)
    _arrow(ax, (0.75, 0.25), (0.75, 0.19), PALETTE.teal, style="--")

    _callout(
        fig,
        "Hướng mở rộng tương lai: Mã nguồn tách sẵn giao diện StateStore để chuyển sang Redis + Multi-GPU khi triển khai Production; không cần dựng Docker GPU trong phạm vi đồ án.",
        edge=PALETTE.blue,
        face="#0A1820",
    )
    return _save_figure(fig, "fig07_deployment_modal_vs_selfhost.png")


def draw_fig08_transcript_pipeline_and_word_beep() -> Path:
    """Visualize the Transcript branch: VAD -> Whisper small -> RoBERTa ONNX INT8 -> Lexicon Hybrid & Silent Mute."""
    fig = plt.figure(figsize=(15.4, 8.2), dpi=300)
    fig.text(
        0.5,
        0.968,
        "Kiến trúc Nhánh Transcript: Whisper small · RoBERTa ONNX INT8 · Lexicon Hybrid",
        ha="center",
        va="top",
        fontsize=14.6,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.922,
        "Lát âm thanh 8.0 s (trượt 6.0 s, overlap 2.0 s) · Khoanh từ Beep chính xác hoặc Silent Mute đúng câu độc hại ngầm",
        ha="center",
        va="top",
        fontsize=9.6,
        color=PALETTE.blue,
    )

    ax = fig.add_axes([0.02, 0.10, 0.96, 0.80])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    _zone(ax, 0.012, 0.10, 0.21, 0.84, "1. Tiền xử lý & ASR", "Từ đệm PCM 16 kHz", PALETTE.blue, "#071018")
    _zone(ax, 0.245, 0.10, 0.23, 0.84, "2. Định tuyến & Ngữ cảnh", "Gác cổng bằng RoBERTa", PALETTE.yellow, "#141207")
    _zone(ax, 0.498, 0.10, 0.26, 0.84, "3. Khoanh từ & Fallback", "Quyết định DD-16", PALETTE.purple, "#110B19")
    _zone(ax, 0.780, 0.10, 0.208, 0.84, "4. Đầu ra Extension", "Khử trùng vùng overlap", PALETTE.teal, "#071612")

    # Stage 1
    _node(
        ax, 0.026, 0.64, 0.182, 0.18,
        "Silero VAD (pad 200 ms)",
        "Cắt khoảng lặng / nhạc nền\nGiữ phụ âm đầu/cuối (T3)\nCache tr_v1 + Single-Flight",
        PALETTE.teal,
    )
    _node(
        ax, 0.026, 0.36, 0.182, 0.22,
        "faster-whisper small",
        "Modal: CPU int8 (~0.8–1.6 s)\nColab: CUDA int8_fp16 (~0.35 s)\nLọc hallucination (no_speech)",
        PALETTE.blue,
    )
    _node(
        ax, 0.026, 0.14, 0.182, 0.16,
        "Mốc từ xuất ra",
        "\"Get [10.0], ... <tục> [11.1–11.5]\nright [11.5], now [11.7]\"",
        PALETTE.muted, title_fs=8.0, body_fs=6.9,
    )

    # Stage 2
    _node(
        ax, 0.262, 0.64, 0.196, 0.18,
        "Language Router",
        "en -> RoBERTa EN\nvi -> Phase sau (ViSoBERT)\nKhác -> chỉ tra Lexicon",
        PALETTE.yellow,
    )
    _node(
        ax, 0.262, 0.37, 0.196, 0.21,
        "RoBERTa Toxicity",
        "Tách câu khi gap > 0.5 s (T4)\nModal: ONNX INT8 (< 0.02 diff)\nColab: FP16 GPU (~30 ms)",
        PALETTE.orange,
    )
    _node(
        ax, 0.262, 0.14, 0.196, 0.17,
        "Gác cổng ngữ cảnh",
        "Nếu câu < tau_toxic:\nBỏ qua từ game vô hại\n(\"double kill!\") -> ALLOW",
        PALETTE.teal,
    )

    # Stage 3
    _node(
        ax, 0.515, 0.62, 0.226, 0.20,
        "Tra Lexicon (LDNOOBW)",
        "Chuẩn hóa & bắt f*** (T1)\nBảng set (< 0.01 ms) + biến thể\n2 ngưỡng: tau_beep / tau_mute",
        PALETTE.purple,
    )
    _node(
        ax, 0.515, 0.37, 0.226, 0.19,
        "Nhánh A: Khớp từ Lexicon",
        "Ví dụ: \"... stupid <tục> ...\"\nChỉ lấy đúng mốc từ [11.1, 11.5]\ngửi vào beep_spans",
        PALETTE.teal, "#081714",
    )
    _node(
        ax, 0.515, 0.14, 0.226, 0.18,
        "Nhánh B: Silent Mute (DD-16)",
        "Câu độc hại ngầm (\"go die!\")\nKhông khớp từ Lexicon ->\nTắt tiếng êm cả câu [1.5–3.0 s]",
        PALETTE.red, "#1A0D0E",
    )

    # Stage 4
    _node(
        ax, 0.796, 0.58, 0.176, 0.24,
        "Khử trùng Overlap",
        "Lát 8 s trượt 6 s (overlap 2 s)\nGiữ token có điểm giữa\ntrong vùng [s+1.0, e-1.0]",
        PALETTE.yellow,
    )
    _node(
        ax, 0.796, 0.20, 0.176, 0.30,
        "JSON trả Extension",
        "SOFT_INTERVENTION\nbeep_spans: [{start, end,\nmode: 'beep'|'silent_mute'}]\nNới biên ±0.15 s ở Client",
        PALETTE.teal, "#081A16",
    )

    # Arrows
    _arrow(ax, (0.117, 0.64), (0.117, 0.58), PALETTE.blue)
    _arrow(ax, (0.117, 0.36), (0.117, 0.30), PALETTE.muted)
    _arrow(ax, (0.208, 0.47), (0.262, 0.73), PALETTE.yellow, lw=1.4)
    _arrow(ax, (0.360, 0.64), (0.360, 0.58), PALETTE.orange)
    _arrow(ax, (0.360, 0.37), (0.360, 0.31), PALETTE.teal, style="--")

    # RoBERTa >= tau -> Lexicon
    _arrow(ax, (0.458, 0.48), (0.515, 0.72), PALETTE.purple, lw=1.45)
    ax.text(
        0.486, 0.615, "p >= tau",
        fontsize=6.8, fontweight="bold", color=PALETTE.yellow, ha="center", va="center",
        bbox={"boxstyle": "round,pad=0.14", "facecolor": "#000000", "edgecolor": PALETTE.yellow, "lw": 0.6},
        zorder=8,
    )

    _arrow(ax, (0.628, 0.62), (0.628, 0.56), PALETTE.teal)
    _arrow(ax, (0.741, 0.72), (0.796, 0.70), PALETTE.muted, style=":", lw=1.0)
    # Branch B from Lexicon miss
    ax.plot([0.515, 0.495, 0.495], [0.68, 0.68, 0.23], color=PALETTE.red, linewidth=1.25, linestyle="--", zorder=5)
    _arrow(ax, (0.495, 0.23), (0.515, 0.23), PALETTE.red, lw=1.25, style="--")

    _arrow(ax, (0.741, 0.46), (0.796, 0.66), PALETTE.teal, lw=1.4)
    _arrow(ax, (0.741, 0.23), (0.796, 0.34), PALETTE.red, lw=1.35)
    _arrow(ax, (0.884, 0.58), (0.884, 0.50), PALETTE.yellow, lw=1.35)

    _callout(
        fig,
        "Điểm then chốt: RoBERTa (ONNX INT8 trên CPU Modal) gác cổng theo ngữ cảnh câu để không bắt nhầm từ game; Lexicon khoanh chính xác từ cần Beep, còn câu độc hại ngầm dùng Silent Mute đúng câu.",
        edge=PALETTE.purple,
        face="#120C1A",
    )
    return _save_figure(fig, "fig08_transcript_pipeline_and_word_beep.png")


def draw_fig09_security_threat_model_and_defenses() -> Path:
    """Visualize the 5 attack surfaces and 5 defense-in-depth layers (SEC-1..SEC-5) aligned to Doc 08."""
    fig = plt.figure(figsize=(15.8, 8.6), dpi=300)
    fig.text(
        0.5,
        0.968,
        "An ninh mạng, Chống phá Server & Gia cố Extension (Theo Tài liệu 08)",
        ha="center",
        va="top",
        fontsize=14.6,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.922,
        "5 bề mặt tấn công khi công khai GitHub + Modal Starter (1 container T4 / 12 GB / $30) và 5 lớp phòng thủ SEC-1 đến SEC-5",
        ha="center",
        va="top",
        fontsize=9.4,
        color=PALETTE.blue,
    )

    ax = fig.add_axes([0.02, 0.10, 0.96, 0.79])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    _zone(ax, 0.010, 0.02, 0.252, 0.94, "Vùng Không tin cậy (Attacker)", "Extension công khai / Bot / Web xấu", PALETTE.red, "#170A0C")
    _zone(ax, 0.298, 0.02, 0.394, 0.94, "5 Lớp Phòng thủ (Defense-in-Depth)", "Chốt chặn bắt buộc tại Server & MV3", PALETTE.blue, "#071018")
    _zone(ax, 0.728, 0.02, 0.262, 0.94, "Tài sản Được bảo vệ", "Sống sót trước phá hoại & DoS", PALETTE.teal, "#071612")

    row_ys = [0.72, 0.55, 0.38, 0.21, 0.04]
    row_h = 0.145

    attacks = [
        ("A1. Đốt $30 Credit & Quota", "Flood /prepare, /infer, /url/check\nbằng video_id & domain ngẫu nhiên"),
        ("A2. Dùng / Giả Extension phá", "Bịa 10k session_id gây OOM 12 GB,\nphá Quorum & ép YouTube ban IP"),
        ("A3. SSRF & Argument Injection", "video_id đầu '-', redirect nội bộ\n169.254.169.254, concat:/zombie"),
        ("A4. Body Bomb, Leak & Supply", "Payload > 16 KB, dò IP LAN,\nlộ Secret log, pickle checkpoint"),
        ("A5. Phá rào Chrome MV3", "DevTools xóa overlay, XSS blocked,\ndán URL LAN, giả message"),
    ]
    defenses = [
        (
            "SEC-1 · Tiered Rate Limit & Kill-Switch",
            "IP Token Bucket (prepare 6/m, av 45/m) · Semaphore(3)\nGSB Cap 500/ngày · DEMO_ONLY_MODE · Trần cứng $30",
            PALETTE.yellow,
        ),
        (
            "SEC-2 · IP-Bound State & Bounded LRU",
            "owner_fingerprint · <= 5 phiên/IP · RAM cứng < 280 MB\nQuorum ip_subnet_hash · Negative Cache & Circuit Breaker",
            PALETTE.orange,
        ),
        (
            "SEC-3 · URL Guard & ffmpeg Sandbox",
            "Ghép URL chuẩn · .googlevideo.com + DNS is_global\n-protocol_whitelist https,tls,tcp,crypto · killpg()",
            PALETTE.purple,
        ),
        (
            "SEC-4 · API Cap, Privacy & ML SAST",
            "Body <= 16 KB · RFC-1035 hostname · SecretStr + Filter\nsafetensors · Pin HF SHA · ruff S / bandit / pip-audit",
            PALETTE.blue,
        ),
        (
            "SEC-5 · MV3 Hardening & Self-Healing",
            "Closed Shadow DOM + MutationObserver tự phục hồi\nsender.id check · textContent XSS · Pin manifest key",
            PALETTE.teal,
        ),
    ]

    for y, (at_title, at_body), (df_title, df_body, df_edge) in zip(row_ys, attacks, defenses, strict=True):
        _node(ax, 0.022, y, 0.228, row_h, at_title, at_body, PALETTE.red, "#1E0E10", title_fs=8.1, body_fs=6.9)
        _node(ax, 0.312, y, 0.366, row_h, df_title, df_body, df_edge, PALETTE.panel, title_fs=8.2, body_fs=6.9)
        yc = y + row_h / 2
        _arrow(ax, (0.250, yc), (0.312, yc), PALETTE.red, lw=1.45)

    # Protected assets (3 clean blocks on the right)
    _node(
        ax, 0.742, 0.60, 0.234, 0.265,
        "Modal T4 (max_containers=1)",
        "$30 credit không bị đốt sạch\nRAM < 280 MB / 12 GB (0 OOM)\n/demo-cache sống 100% khi bị phá\nTự ngủ sau 180 s rảnh",
        PALETTE.teal, "#081C17", title_fs=8.4, body_fs=7.1,
    )
    _node(
        ax, 0.742, 0.31, 0.234, 0.255,
        "Media & ML Pipeline Sạch",
        "Chặn SSRF vào mạng nội bộ Modal\nKhông tiến trình zombie ffmpeg\nZero-Retention (không lưu đĩa/log)\nTrọng số safetensors & SHA cố định",
        PALETTE.blue, "#081620", title_fs=8.4, body_fs=7.1,
    )
    _node(
        ax, 0.742, 0.04, 0.234, 0.235,
        "Trình duyệt & Trẻ em An toàn",
        "Hard Block tự phục hồi khi xóa DOM\nCORS đúng Extension ID đã ghim\nKhông XSS tại blocked.html\nKhông quét mạng LAN từ Popup",
        PALETTE.yellow, "#191508", title_fs=8.4, body_fs=7.1,
    )

    # Clean non-crossing arrows from Center (x=0.678) to Right (x=0.742)
    _arrow(ax, (0.678, row_ys[0] + row_h / 2), (0.742, 0.79), PALETTE.yellow, lw=1.45)
    _arrow(ax, (0.678, row_ys[1] + row_h / 2), (0.742, 0.67), PALETTE.orange, lw=1.45)
    _arrow(ax, (0.678, row_ys[2] + row_h / 2), (0.742, 0.48), PALETTE.purple, lw=1.45)
    _arrow(ax, (0.678, row_ys[3] + row_h / 2), (0.742, 0.37), PALETTE.blue, lw=1.45)
    _arrow(ax, (0.678, row_ys[4] + row_h / 2), (0.742, 0.14), PALETTE.teal, lw=1.45)

    _callout(
        fig,
        "Nguyên tắc cốt lõi: Client là vùng không tin cậy (CORS chỉ chặn trang web trên trình duyệt, không chặn curl). Mọi giới hạn credit, RAM (< 280 MB), Quorum và SSRF bắt buộc khóa chặt tại Server.",
        edge=PALETTE.red,
        face="#190C0E",
    )
    return _save_figure(fig, "fig09_security_threat_model_and_defenses.png")


def main() -> None:
    """Render all 9 backend architecture diagrams."""
    configure_matplotlib()
    outputs = [
        draw_fig01_backend_4layer_architecture(),
        draw_fig02_sync_vs_async_dual_stream(),
        draw_fig03_redis_state_and_cache_hardening(),
        draw_fig04_cpu_decode_and_dynamic_batching(),
        draw_fig05_tiered_policy_and_fail_closed(),
        draw_fig06_stress_test_latency_throughput(),
        draw_fig07_deployment_modal_vs_selfhost(),
        draw_fig08_transcript_pipeline_and_word_beep(),
        draw_fig09_security_threat_model_and_defenses(),
    ]
    for path in outputs:
        print(f"Saved: {path}")


if __name__ == "__main__":
    main()
