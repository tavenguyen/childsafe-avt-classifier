"""Render the complete End-to-End System Architecture diagram (fig23) in 3Blue1Brown style."""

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
    fig.savefig(out_path, dpi=300, bbox_inches="tight", pad_inches=0.24, facecolor=PALETTE.bg)
    plt.close(fig)
    return out_path


def _zone(ax: plt.Axes, x: float, y: float, w: float, h: float, title: str, subtitle: str, edge: str, face: str) -> None:
    ax.add_patch(
        patches.FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.005,rounding_size=0.014",
            facecolor=face,
            edgecolor=edge,
            linewidth=1.35,
            linestyle="--",
            zorder=1,
        )
    )
    ax.text(x + w / 2, y + h - 0.025, title, ha="center", va="center", fontsize=10.2, fontweight="bold", color=edge, zorder=3)
    ax.text(x + w / 2, y + h - 0.052, subtitle, ha="center", va="center", fontsize=8.0, color=PALETTE.muted, zorder=3)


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
    title_fs: float = 8.8,
    body_fs: float = 7.7,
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
        ax.text(x + w / 2, y + h * 0.68, title, ha="center", va="center", fontsize=title_fs, fontweight="bold", color=edge, zorder=5)
        ax.text(x + w / 2, y + h * 0.30, body, ha="center", va="center", fontsize=body_fs, color=PALETTE.text, linespacing=1.32, zorder=5)
    else:
        ax.text(x + w / 2, y + h / 2, title, ha="center", va="center", fontsize=title_fs, fontweight="bold", color=edge, zorder=5)


def _arrow(ax: plt.Axes, p0: tuple[float, float], p1: tuple[float, float], color: str, lw: float = 1.35, style: str = "-") -> None:
    ax.add_patch(
        patches.FancyArrowPatch(
            p0,
            p1,
            arrowstyle="-|>,head_length=5,head_width=2.8",
            color=color,
            linewidth=lw,
            linestyle=style,
            zorder=6,
        )
    )


def draw_fig23_complete_system_architecture() -> Path:
    """Render the complete 4-zone end-to-end architecture diagram of ChildSafe AVT Classifier."""
    fig, ax = plt.subplots(figsize=(18.0, 10.2), dpi=300)
    ax.set_xlim(0.0, 1.0)
    ax.set_ylim(0.0, 1.0)
    ax.axis("off")

    fig.text(
        0.5,
        0.968,
        "Kiến trúc Hoàn chỉnh: ChildSafe Audio-Visual-Transcript (Online Causal)",
        ha="center",
        va="top",
        fontsize=17.5,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.925,
        "Từ Web Extension (3 tầng lọc + Look-ahead)  $\\rightarrow$  3 Backbones đóng băng + FIFO Buffer  $\\rightarrow$  4 tầng Trainable Causal Core + Nhánh Transcript song song",
        ha="center",
        va="top",
        fontsize=10.6,
        color=PALETTE.blue,
    )

    # =========================================================================
    # ZONE 1: CLIENT (WEB EXTENSION)
    # =========================================================================
    _zone(ax, 0.02, 0.13, 0.18, 0.76, "1. CLIENT (EXTENSION)", "Trình duyệt & Tầng lọc 1–3", PALETTE.blue, "#060D14")

    _node(ax, 0.035, 0.72, 0.15, 0.095, "Tầng 1: Domain Blocklist", "Chặn tên miền người lớn /\nmã độc ngay tầng mạng", PALETTE.muted, PALETTE.panel)
    _node(ax, 0.035, 0.59, 0.15, 0.095, "Tầng 2: Metadata Filter", "Heuristic tiêu đề, mô tả,\ntừ khóa trên trang web", PALETTE.muted, PALETTE.panel)
    _node(ax, 0.035, 0.44, 0.15, 0.115, "Tầng 3: Look-ahead DASH", "Cắt cửa sổ $W \\in [2, 6]\\text{s}$\nđón đầu $5\\text{–}10\\text{s}$ trước Playhead", PALETTE.blue, "#0B222B")
    _node(ax, 0.035, 0.30, 0.15, 0.105, "Safe Start & Mini-Batch", "Giây $0$: gửi $B=1$ ($1\\text{–}2\\text{s}$)\nĐang phát: gom $B=2\\text{–}3$ ô", PALETTE.yellow, "#1C1A0B")
    _node(ax, 0.035, 0.155, 0.15, 0.11, "Hàng đợi Thực thi", "Gắn mốc thời gian:\nHard Block | Blur/Beep", PALETTE.red, "#240D0E")

    _arrow(ax, (0.11, 0.715), (0.11, 0.690), PALETTE.muted)
    _arrow(ax, (0.11, 0.585), (0.11, 0.560), PALETTE.muted)
    _arrow(ax, (0.11, 0.435), (0.11, 0.410), PALETTE.blue)

    # =========================================================================
    # ZONE 2: FROZEN BACKBONES & FIFO SLIDING BUFFER
    # =========================================================================
    _zone(ax, 0.22, 0.32, 0.225, 0.57, "2. FROZEN BACKBONES", "FP16 Inference / Offline Cache", PALETTE.muted, "#090B10")

    _node(ax, 0.235, 0.735, 0.195, 0.082, "Shared Video Decoding", "Giải mã $1$ lần: $16 \\times 3 \\times 224 \\times 224$\nTái sử dụng $N_{\\mathrm{CLIP}}$ (ước của $16$)", PALETTE.blue, PALETTE.panel)
    _node(ax, 0.235, 0.605, 0.092, 0.092, "VideoMAE", "Động (16 fr)\n$1\\times 768$", PALETTE.blue, "#0B222B", title_fs=8.4, body_fs=7.5)
    _node(ax, 0.338, 0.605, 0.092, 0.092, "CLIP/SigLIP", "Tĩnh ($N_{\\mathrm{CLIP}}$)\n$1\\times 768$", PALETTE.yellow, "#1C1A0B", title_fs=8.4, body_fs=7.5)

    _node(ax, 0.235, 0.470, 0.195, 0.092, "Audio Log-Mel + AST", "$16\\text{ kHz}$ $\\rightarrow$ Log-Mel 2D $\\rightarrow$ $1\\times 768$\n(+ Cờ khuyết & Modality Dropout)", PALETTE.teal, "#0B241E")
    _node(ax, 0.235, 0.340, 0.195, 0.092, "FIFO Sliding Buffer ($L$)", "Giữ $L$ vector mới $[t-L+1 \\dots t]$\nReset Queue khi user Seek/Tua", PALETTE.orange, "#1E1409")

    _arrow(ax, (0.188, 0.360), (0.232, 0.770), PALETTE.blue)
    _arrow(ax, (0.188, 0.350), (0.232, 0.515), PALETTE.teal)
    _arrow(ax, (0.281, 0.730), (0.281, 0.702), PALETTE.blue)
    _arrow(ax, (0.384, 0.730), (0.384, 0.702), PALETTE.yellow)
    # Route Visual arrows cleanly outside left/right margins of Audio box to FIFO Buffer
    ax.add_patch(
        patches.FancyArrowPatch(
            (0.235, 0.625),
            (0.235, 0.405),
            connectionstyle="arc3,rad=0.28",
            arrowstyle="-|>,head_length=4.5,head_width=2.6",
            color=PALETTE.blue,
            linewidth=1.25,
            zorder=6,
        )
    )
    ax.add_patch(
        patches.FancyArrowPatch(
            (0.430, 0.625),
            (0.430, 0.405),
            connectionstyle="arc3,rad=-0.28",
            arrowstyle="-|>,head_length=4.5,head_width=2.6",
            color=PALETTE.yellow,
            linewidth=1.25,
            zorder=6,
        )
    )
    _arrow(ax, (0.332, 0.466), (0.332, 0.436), PALETTE.teal)

    # =========================================================================
    # ZONE 3: TRAINABLE ONLINE CAUSAL AUDIO-VISUAL CORE (4 LAYERS)
    # =========================================================================
    _zone(ax, 0.465, 0.32, 0.33, 0.57, "3. TRAINABLE AUDIO-VISUAL CORE (4 TẦNG)", "Khóa nhân quả (Online Causal) toàn tuyến", PALETTE.yellow, "#081216")

    # Layer 1: Visual Concat + Causal Conv1D + PE
    _node(
        ax,
        0.48,
        0.705,
        0.30,
        0.11,
        "Tầng 1: Visual Concat & Causal Projection",
        "LN + Nối $768\\oplus 768 \\rightarrow L\\times 1536$  |  Audio $L\\times 768$\nCausal $\\mathrm{Conv1D}$ ($k=3$, đệm trái) + PE $\\rightarrow$ $L\\times 256$",
        PALETTE.blue,
        "#0B222B",
    )
    # Layer 2: Causal Cross-Modal Attention
    _node(
        ax,
        0.48,
        0.575,
        0.30,
        0.105,
        "Tầng 2: Causal Cross-Modal Attention",
        "2 luồng đối xứng $A \\rightarrow V$ & $V \\rightarrow A$ (Mask $-\\infty$ tương lai)\nCộng dư + LayerNorm + FFN $\\rightarrow$ Nối $L\\times 512$",
        PALETTE.yellow,
        "#1C1A0B",
    )
    # Layer 3: Causal Temporal Layer
    _node(
        ax,
        0.48,
        0.455,
        0.30,
        0.095,
        "Tầng 3: Causal Temporal Modeling",
        "1D Causal Conv / Causal Transformer ($L\\times 512$)\nXâu chuỗi diễn biến quá khứ $\\rightarrow$ hiện tại",
        PALETTE.teal,
        "#0B241E",
    )
    # Layer 4: Multi-label Classification Head
    _node(
        ax,
        0.48,
        0.34,
        0.30,
        0.09,
        "Tầng 4: Multi-label Head ($L \\times 3$)",
        "Linear ($512\\rightarrow 3$) + Sigmoid độc lập:\nViolence  |  Disturbing/Horror  |  NSFW/Sexual",
        PALETTE.red,
        "#240D0E",
    )

    _arrow(ax, (0.433, 0.39), (0.476, 0.755), PALETTE.orange)
    _arrow(ax, (0.63, 0.70), (0.63, 0.684), PALETTE.blue)
    _arrow(ax, (0.63, 0.57), (0.63, 0.554), PALETTE.yellow)
    _arrow(ax, (0.63, 0.45), (0.63, 0.434), PALETTE.teal)

    # =========================================================================
    # ZONE 3B (LOWER-MIDDLE): OFFLINE TRAIN vs ONLINE INFERENCE + TRANSCRIPT
    # =========================================================================
    # Parallel Transcript Zone (Bottom Left-Middle)
    _zone(ax, 0.22, 0.13, 0.575, 0.17, "4. NHÁNH TRANSCRIPT SONG SONG (External — Toxic Speech)", "Chỉ xử lý lời thoại, độc lập hoàn toàn với khối Audio-Visual", PALETTE.orange, "#120D07")

    _node(ax, 0.235, 0.145, 0.125, 0.082, "VAD + Faster-Whisper", "Nhận dạng + word\ntimestamps (DTW)", PALETTE.orange, PALETTE.panel, title_fs=8.2, body_fs=7.3)
    _node(ax, 0.375, 0.145, 0.13, 0.082, "Language Router", "`en`: RoBERTa-toxicity\n`vi`: ViSoBERT + Head", PALETTE.orange, PALETTE.panel, title_fs=8.2, body_fs=7.3)
    _node(ax, 0.52, 0.145, 0.125, 0.082, "Lexicon + Padding", "Khoanh từ vi phạm\n(Fallback: mute đoạn)", PALETTE.orange, PALETTE.panel, title_fs=8.2, body_fs=7.3)
    _node(ax, 0.66, 0.145, 0.12, 0.082, "Nhãn Toxic Speech", "Xác suất $p_{\\mathrm{toxic}}$\n+ mốc $[t_s, t_e]$", PALETTE.orange, "#241608", title_fs=8.2, body_fs=7.3)

    _arrow(ax, (0.188, 0.33), (0.232, 0.195), PALETTE.orange)
    _arrow(ax, (0.363, 0.192), (0.372, 0.192), PALETTE.orange)
    _arrow(ax, (0.508, 0.192), (0.517, 0.192), PALETTE.orange)
    _arrow(ax, (0.648, 0.192), (0.657, 0.192), PALETTE.orange)

    # =========================================================================
    # ZONE 5 (RIGHT): DECISION POLICY & TRAIN/INFERENCE BRANCHES
    # =========================================================================
    _zone(ax, 0.815, 0.13, 0.165, 0.76, "5. ĐẦU RA & HÀNH ĐỘNG", "Rẽ nhánh Train / Online", PALETTE.teal, "#071211")

    # Offline Train Branch
    _node(
        ax,
        0.83,
        0.65,
        0.135,
        0.165,
        "Huấn luyện (Offline)",
        "• Top-$K$ MIL Pooling\n• Masked BCE ($1/0/\\mathrm{null}$)\n• Đánh giá: Macro PR-AUC\n  & Macro F2 ($\\beta=2$)",
        PALETTE.blue,
        "#0B1924",
        title_fs=8.7,
        body_fs=7.4,
    )

    # Online Inference Filter: Calibration + Hysteresis
    _node(
        ax,
        0.83,
        0.47,
        0.135,
        0.14,
        "Hậu xử lý Online",
        "Bỏ Top-$K$, lấy $p_t$\nCalibration + Hysteresis:\n$\\geq 0.85$: chặn ngay\n$0.55\\text{–}0.85$: $2$ ô liên tiếp",
        PALETTE.teal,
        "#0B241E",
        title_fs=8.6,
        body_fs=7.4,
    )

    # Hard Block
    _node(
        ax,
        0.83,
        0.315,
        0.135,
        0.115,
        "HARD BLOCK",
        "Nếu $1/3$ nhãn nặng vượt\nngưỡng $\\Rightarrow$ Khóa toàn video\ntrước khi Playhead tới",
        PALETTE.red,
        "#2B1111",
        title_fs=8.8,
        body_fs=7.4,
    )

    # Soft Intervention
    _node(
        ax,
        0.83,
        0.155,
        0.135,
        0.125,
        "SOFT INTERVENTION",
        "Chỉ vi phạm Toxic Speech:\nMute/Beep + che phụ đề\nđúng khoảng $[t_s, t_e]$",
        PALETTE.orange,
        "#241608",
        title_fs=8.4,
        body_fs=7.4,
    )

    _arrow(ax, (0.783, 0.395), (0.826, 0.72), PALETTE.blue, style="--")
    _arrow(ax, (0.783, 0.380), (0.826, 0.54), PALETTE.teal)
    _arrow(ax, (0.897, 0.465), (0.897, 0.435), PALETTE.red)
    _arrow(ax, (0.783, 0.192), (0.826, 0.215), PALETTE.orange)

    # Feedback return arrow from Zone 5 decisions to Extension Execution Queue (clean horizontal channel)
    ax.plot([0.897, 0.897, 0.11], [0.150, 0.105, 0.105], color=PALETTE.red, linewidth=1.6, zorder=7)
    _arrow(ax, (0.11, 0.105), (0.11, 0.150), PALETTE.red, lw=1.6)
    ax.text(0.50, 0.084, "JSON trả về hàng đợi thực thi trên Extension (độ trễ end-to-end $T_{\\mathrm{total}} <$ khoảng nhìn trước $5\\text{–}10\\text{s}$)", ha="center", va="center", fontsize=8.4, fontweight="bold", color=PALETTE.red)

    # Bottom Summary Bar
    ax.add_patch(patches.FancyBboxPatch((0.02, 0.02), 0.96, 0.05, boxstyle="round,pad=0.004,rounding_size=0.008", facecolor=PALETTE.panel, edgecolor=PALETTE.grid, linewidth=1.1))
    ax.text(
        0.50,
        0.045,
        "Tóm tắt luồng Tensor:   Visual $L\\times 1536$ & Audio $L\\times 768$ $\\rightarrow$ Causal Conv1D ($L\\times 256$) $\\rightarrow$ $A\\leftrightarrow V$ Causal Attn ($L\\times 512$) $\\rightarrow$ Causal Temp + Sigmoid ($L\\times 3$)   (+ Transcript $\\rightarrow p_{\\mathrm{toxic}}$)",
        ha="center",
        va="center",
        fontsize=8.6,
        color=PALETTE.text,
    )

    return _save_figure(fig, "fig23_complete_system_architecture.png")


def main() -> None:
    """Generate the complete end-to-end architecture diagram."""
    configure_matplotlib()
    p23 = draw_fig23_complete_system_architecture()
    print(f"Generated: {p23}")


if __name__ == "__main__":
    main()
