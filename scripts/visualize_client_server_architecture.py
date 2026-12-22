"""Render 3 3Blue1Brown-styled diagrams for Client-Server Boundary (Option 2)."""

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
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "concepts" / "client" / "assets"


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
    ls: str = "--",
    lw: float = 1.3,
) -> None:
    ax.add_patch(
        patches.FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.004,rounding_size=0.012",
            facecolor=face,
            edgecolor=edge,
            linewidth=lw,
            linestyle=ls,
            zorder=1,
        )
    )
    ax.text(
        x + w / 2,
        y + h - 0.032,
        title,
        ha="center",
        va="center",
        fontsize=9.4,
        fontweight="bold",
        color=edge,
        zorder=3,
    )
    if subtitle:
        ax.text(
            x + w / 2,
            y + h - 0.064,
            subtitle,
            ha="center",
            va="center",
            fontsize=7.4,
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
    body_fs: float = 7.3,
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
            linespacing=1.34,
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
        fontsize=8.5,
        color=PALETTE.text,
    )


def draw_fig01_client_server_boundary_server_fetch() -> Path:
    """Compare 4 Client-Server boundary architectures and highlight Option 2."""
    fig = plt.figure(figsize=(15.4, 8.4), dpi=300)
    fig.text(
        0.5,
        0.968,
        "Đối chiếu 4 Mô hình Ranh giới Client–Server & Chốt Hướng 2",
        ha="center",
        va="top",
        fontsize=15.0,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.922,
        "So sánh trên 3 điểm cắt: Bộ lọc URL · Luồng Media nhìn trước (Look-ahead) · Quyền giữ trạng thái",
        ha="center",
        va="top",
        fontsize=9.8,
        color=PALETTE.blue,
    )

    ax = fig.add_axes([0.02, 0.10, 0.96, 0.80])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    cols = [
        (
            0.012,
            "1. Client-Capture thường",
            "Chụp thẻ <video> đang phát",
            PALETTE.red,
            "#150B0B",
            "--",
            "Loại",
            "Thẻ <video> chỉ vẽ\nkhung hình hiện tại\n(không nhìn trước 5–10 s)",
            "Không lấy được audio\ntương lai qua Web Audio\n(captureStream / muted)",
            "Client gửi ảnh + audio\nDễ giả mạo frame\nđầu độc Global Cache",
        ),
        (
            0.258,
            "2. Intercept MSE (Thuần Client)",
            "Hook SourceBuffer Main World",
            PALETTE.orange,
            "#150F08",
            "--",
            "Quá rủi ro",
            "Tự ghép Init + Media\nsegment (phức tạp)\nDễ vỡ khi YT đổi chuẩn",
            "Ranh giới Main World\nvs Isolated World\nTốn RAM sao chép byte",
            "Client giải mã + upload\nPhức tạp khi người dùng\ntua (SourceBuffer.remove)",
        ),
        (
            0.504,
            "3. Lai (Client hình + Server tiếng)",
            "Tách đôi 2 nguồn media",
            PALETTE.yellow,
            "#151207",
            "--",
            "Không tối ưu",
            "<video> ẩn không đọc\nchung MSE của YouTube\nDính Tainted Canvas",
            "Seek 16 lần/cửa sổ\nmất 0.8–2.5 s (vỡ 500 ms)\nCần kéo riêng 144p/240p",
            "Lệch pha hình–tiếng\n(drift_ms giữa 2 đồng hồ)\nCòn rủi ro giả mạo frame",
        ),
        (
            0.750,
            "4. Hướng 2 — ĐÃ CHỐT",
            "Thin Extension + Server-Fetch",
            PALETTE.teal,
            "#071915",
            "-",
            "ĐÃ CHỐT",
            "Extension siêu mỏng:\nchỉ gửi video_id + t\nKhông cần <video> ẩn",
            "media_fetcher.py đệm\n20–30 s (240p nén + PCM)\nTriệt tiêu lệch pha A/V",
            "Server tự tải đúng video\n-> Chặn giả mạo frame\nCache: av_v3:{src}:{vid}",
        ),
    ]

    for x, title, sub, edge, face, ls, badge, r1, r2, r3 in cols:
        lw = 2.0 if badge == "ĐÃ CHỐT" else 1.25
        _zone(ax, x, 0.08, 0.236, 0.86, title, sub, edge, face, ls=ls, lw=lw)

        # Status badge
        badge_bg = "#0E332B" if badge == "ĐÃ CHỐT" else "#201618"
        ax.add_patch(
            patches.FancyBboxPatch(
                (x + 0.058, 0.785), 0.12, 0.052,
                boxstyle="round,pad=0.002,rounding_size=0.012",
                facecolor=badge_bg, edgecolor=edge, linewidth=1.0, zorder=5,
            )
        )
        ax.text(x + 0.118, 0.811, badge, ha="center", va="center", fontsize=7.8, fontweight="bold", color=edge, zorder=6)

        _node(ax, x + 0.016, 0.56, 0.204, 0.185, "Hình ảnh (Look-ahead)", r1, edge, face="#0D1117", title_fs=8.0, body_fs=7.1)
        _node(ax, x + 0.016, 0.34, 0.204, 0.185, "Âm thanh & Trình duyệt", r2, edge, face="#0D1117", title_fs=8.0, body_fs=7.1)
        _node(ax, x + 0.016, 0.12, 0.204, 0.185, "Bảo mật & Đồng bộ", r3, edge, face="#0D1117", title_fs=8.0, body_fs=7.1)

    _callout(
        fig,
        "Lý do chốt Hướng 2: 3 điểm cắt gọn — (1) URL 2 lớp tại Client, (2) Server tự kéo đệm 240p + PCM 16 kHz, (3) Redis giữ trạng thái phiên & Cache av_v3:{source}:{video_id}:w2:{idx}.",
        edge=PALETTE.teal,
        face="#081A16",
    )
    return _save_figure(fig, "fig01_client_server_boundary_server_fetch.png")


def draw_fig02_extension_url_filter_and_thin_client() -> Path:
    """Visualize Chrome MV3 2-layer URL filter and Thin Client YouTubeAdapter."""
    fig = plt.figure(figsize=(15.4, 8.2), dpi=300)
    fig.text(
        0.5,
        0.968,
        "Kiến trúc Web Extension (Chrome MV3): Lọc URL 2 lớp & Thin Client",
        ha="center",
        va="top",
        fontsize=14.8,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.922,
        "Bỏ lọc từ khóa Metadata trên YouTube · Chỉ gửi hostname lên /url/check · Tách Cold-Start <= 8 s và Steady-State <= 3 s",
        ha="center",
        va="top",
        fontsize=9.8,
        color=PALETTE.blue,
    )

    ax = fig.add_axes([0.02, 0.10, 0.96, 0.80])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    _zone(ax, 0.01, 0.10, 0.16, 0.84, "Điều hướng Web", "Người dùng mở tab", PALETTE.blue, "#071018")
    _zone(ax, 0.195, 0.10, 0.255, 0.84, "Bộ lọc URL 2 lớp (MV3)", "Siêu nhẹ, không quét từ khóa", PALETTE.yellow, "#141207")
    _zone(ax, 0.475, 0.10, 0.265, 0.84, "YouTubeAdapter (Mỏng)", "BaseVideoAdapter + YouTube", PALETTE.teal, "#071612")
    _zone(ax, 0.765, 0.10, 0.225, 0.84, "Điều khiển Trình phát", "Action Queue & Safe Curtain", PALETTE.red, "#170A0A")

    _node(ax, 0.024, 0.48, 0.132, 0.22, "URL bất kỳ", "http(s)://...\nyoutube.com/watch\nyoutube.com/shorts", PALETTE.blue)
    _node(ax, 0.024, 0.18, 0.132, 0.19, "Trang cảnh báo", "chrome.tabs.update\nChặn ngay tức thì", PALETTE.red, "#200B0C")

    # Layer 1 & 2 URL filter
    _node(
        ax, 0.212, 0.62, 0.221, 0.21,
        "Lớp 1: Blocklist tĩnh (< 1 ms)",
        "declarativeNetRequest (MV3)\nStevenBlack/hosts (Adult/Gambling/Malware)\nNén eTLD+1: ||domain.com^\nGiữ <= 30.000 rules (không OISD full)",
        PALETTE.yellow,
    )
    _node(
        ax, 0.212, 0.34, 0.221, 0.22,
        "Lớp 2: Service Worker (Trang lạ)",
        "chrome.webNavigation.onCommitted\nCache chrome.storage.session (10 m)\nCHỈ gửi hostname (bỏ path/query)\nPOST /api/v1/url/check (giấu API Key)",
        PALETTE.orange,
    )
    _node(
        ax, 0.212, 0.14, 0.221, 0.14,
        "Giới hạn đã ghi nhận",
        "Safe Browsing bắt phishing/malware\nWeb 18+ mới mở ghi vào Limitations",
        PALETTE.muted, title_fs=7.8, body_fs=6.8,
    )

    # Thin YouTubeAdapter
    _node(
        ax, 0.492, 0.63, 0.231, 0.20,
        "Gọi sớm prepare (t = 0 s)",
        "Bắt /watch?v= và /shorts/<id>\nGửi POST /api/v1/video/prepare\nngay lúc onCommitted (giảm chờ)",
        PALETTE.teal,
    )
    _node(
        ax, 0.492, 0.39, 0.231, 0.19,
        "Tín hiệu Look-ahead siêu nhẹ",
        "Chỉ gửi: source, video_id, session_id,\ntimestamp_sec, playback_rate,\nis_ad (.ad-showing), audio_lang",
        PALETTE.blue,
    )
    _node(
        ax, 0.492, 0.14, 0.231, 0.19,
        "Debounce Seek (350 ms)",
        "Tua liên tục -> chỉ gửi mốc cuối\nGọi POST /api/v1/session/reset\nKhông dùng <video> ẩn / <canvas>",
        PALETTE.purple,
    )

    # Player control
    _node(
        ax, 0.782, 0.60, 0.191, 0.23,
        "Safe Curtain (Fail-Closed)",
        "Cold-Start (t=0s): chờ <= 8 s\nSteady-State: lỗi >= 3 s -> Pause,\nbackdrop-filter: blur, Mute\nTự mở khi API 200 OK",
        PALETTE.orange, "#1E1409",
    )
    _node(
        ax, 0.782, 0.34, 0.191, 0.20,
        "ALLOW / SOFT_INTERVENTION",
        "ALLOW: phát bình thường\nToxic Speech: chèn Beep &\nche phụ đề theo [start, end]",
        PALETTE.teal,
    )
    _node(
        ax, 0.782, 0.14, 0.191, 0.15,
        "HARD_BLOCK",
        "Khóa cứng trình phát\n(bao gồm age_restricted 18+)",
        PALETTE.red, "#200B0C",
    )

    # Arrows
    _arrow(ax, (0.156, 0.62), (0.212, 0.72), PALETTE.yellow, lw=1.45)
    _arrow(ax, (0.322, 0.62), (0.322, 0.56), PALETTE.orange, lw=1.3)
    ax.text(0.358, 0.59, "Trang lạ", fontsize=6.9, color=PALETTE.orange)

    # Block paths to warning page
    ax.plot([0.212, 0.178, 0.178, 0.09], [0.68, 0.68, 0.42, 0.42], color=PALETTE.red, linewidth=1.2, zorder=5)
    _arrow(ax, (0.09, 0.42), (0.09, 0.37), PALETTE.red, lw=1.2)
    _arrow(ax, (0.212, 0.38), (0.156, 0.29), PALETTE.red, lw=1.2)
    ax.text(
        0.184, 0.365, "BLOCK",
        fontsize=6.5, fontweight="bold", color=PALETTE.red, ha="center", va="center",
        bbox={"boxstyle": "round,pad=0.14", "facecolor": "#000000", "edgecolor": PALETTE.red, "lw": 0.6},
        zorder=8,
    )

    # Whitelist YouTube -> YouTubeAdapter
    _arrow(ax, (0.433, 0.73), (0.492, 0.73), PALETTE.teal, lw=1.5)
    ax.text(0.462, 0.76, "YT", fontsize=7.2, fontweight="bold", color=PALETTE.teal, ha="center")

    _arrow(ax, (0.607, 0.63), (0.607, 0.58), PALETTE.blue, lw=1.3)
    _arrow(ax, (0.607, 0.39), (0.607, 0.33), PALETTE.purple, lw=1.3)

    # Backend JSON returns to player control
    _arrow(ax, (0.723, 0.73), (0.782, 0.73), PALETTE.orange, lw=1.4)
    _arrow(ax, (0.723, 0.48), (0.782, 0.44), PALETTE.teal, lw=1.4)
    _arrow(ax, (0.723, 0.23), (0.782, 0.22), PALETTE.red, lw=1.4)

    _callout(
        fig,
        "Extension siêu mỏng chỉ giữ quyền chặn sớm URL (< 1 ms), gửi tín hiệu điều khiển nhẹ (không path/query, không frame), và vận hành Safe Curtain khi mất kết nối.",
        edge=PALETTE.yellow,
        face="#1B1808",
    )
    return _save_figure(fig, "fig02_extension_url_filter_and_thin_client.png")


def draw_fig03_server_media_prefetch_and_lifecycle() -> Path:
    """Visualize media_fetcher.py persistent yt-dlp, 20-30s RAM prefetch, and ffmpeg lifecycle."""
    fig = plt.figure(figsize=(15.4, 8.2), dpi=300)
    fig.text(
        0.5,
        0.968,
        "Cơ chế media_fetcher.py trên Server: Kéo đệm 20–30 s & Vòng đời Tiến trình",
        ha="center",
        va="top",
        fontsize=14.8,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.922,
        "Single-Flight giảm 15x số kết nối YouTube · Giữ byte nén 240p (~3 MB) + PCM 16 kHz (~960 KB) · Tránh phình 36 MB RGB thô",
        ha="center",
        va="top",
        fontsize=9.8,
        color=PALETTE.blue,
    )

    ax = fig.add_axes([0.02, 0.10, 0.96, 0.80])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    _zone(ax, 0.01, 0.10, 0.20, 0.84, "1. Kiểm tra & Khởi động", "POST /v1/video/prepare", PALETTE.yellow, "#141207")
    _zone(ax, 0.235, 0.10, 0.24, 0.84, "2. yt_dlp Persistent", "1 instance sẵn trong RAM", PALETTE.orange, "#160E07")
    _zone(ax, 0.50, 0.10, 0.255, 0.84, "3. Đệm RAM 20–30 s", "Single-Flight theo segment", PALETTE.teal, "#071612")
    _zone(ax, 0.78, 0.10, 0.21, 0.84, "4. Cắt lát & Suy luận", "< 1 ms cho mỗi cửa sổ", PALETTE.blue, "#071018")

    # Stage 1
    _node(
        ax, 0.024, 0.62, 0.172, 0.20,
        "Kiểm tra SSRF & Giới hạn",
        "Regex: ^[A-Za-z0-9_-]{11}$\nTự ghép URL YouTube\nTối đa 1 prefetch / session",
        PALETTE.yellow,
    )
    _node(
        ax, 0.024, 0.34, 0.172, 0.21,
        "Requests đón đầu trùng",
        "W0, W1, W2, W3, W4\n+ /infer/transcript\ncùng trỏ về 1 segment",
        PALETTE.blue,
    )
    _node(
        ax, 0.024, 0.14, 0.172, 0.15,
        "Sự kiện Seek / Đổi video",
        "Debounce 350 ms\n-> Hủy ffmpeg cũ ngay",
        PALETTE.red, "#200B0C",
    )

    # Stage 2
    _node(
        ax, 0.252, 0.60, 0.206, 0.22,
        "Phân giải URL (1 lần/video)",
        "yt_dlp.YoutubeDL trong RAM\n(bỏ 0.5–0.8 s khởi động CLI)\nLưu media_url:{src}:{vid}\nvào Redis (TTL ngắn)",
        PALETTE.orange,
    )
    _node(
        ax, 0.252, 0.35, 0.206, 0.19,
        "Chọn luồng chuẩn (Vá H1, C6)",
        "Video-only: 240p (426x240)\nAudio-only: track gốc\n(ưu tiên không 'dubbed')",
        PALETTE.teal,
    )
    _node(
        ax, 0.252, 0.14, 0.206, 0.16,
        "Bắt ngoại lệ (Vá H6)",
        "age_restricted -> HARD_BLOCK\nLỗi 403/429 -> refresh URL\nhoặc audio_valid = False",
        PALETTE.red, "#200B0C",
    )

    # Stage 3
    _node(
        ax, 0.517, 0.64, 0.221, 0.18,
        "Single-Flight Future",
        "Khóa: (video_id, segment_idx)\nMọi request W0..W4 & Transcript\nchờ chung 1 lượt kéo duy nhất",
        PALETTE.yellow,
    )
    _node(
        ax, 0.517, 0.39, 0.221, 0.20,
        "Video nén 240p (~2–4 MB)",
        "Giữ byte nén trong RAM (TTL 60 s)\nKHÔNG giữ 36 MB RGB thô\nGiải mã RGB cuốn chiếu từng 2 s",
        PALETTE.orange,
    )
    _node(
        ax, 0.517, 0.14, 0.221, 0.19,
        "Audio PCM 16 kHz (~960 KB)",
        "Giải mã 1-pass sang numpy RAM\nDùng chung cho cả AST\nvà Faster-Whisper",
        PALETTE.teal,
    )

    # Stage 4
    _node(
        ax, 0.795, 0.60, 0.18, 0.22,
        "Lát 2.0 s -> AV GPU",
        "16 khung hình 224x224\nShared Decode 16 -> 4\n+ Audio 2 s -> AST\nCache av_v3:{src}:{vid}:w2",
        PALETTE.blue,
    )
    _node(
        ax, 0.795, 0.33, 0.18, 0.21,
        "Lát 8.0 s -> Transcript",
        "Chồng lấn 2.0 s (trượt 6 s)\nVAD -> Faster-Whisper\n-> RoBERTa + Lexicon",
        PALETTE.purple,
    )
    _node(
        ax, 0.795, 0.14, 0.18, 0.14,
        "Fallback an toàn",
        "Nếu lỗi/thiếu tiếng:\naudio_valid = False (đệm 0)",
        PALETTE.muted, title_fs=7.8, body_fs=6.9,
    )

    # Arrows
    _arrow(ax, (0.196, 0.72), (0.252, 0.72), PALETTE.yellow, lw=1.45)
    _arrow(ax, (0.355, 0.60), (0.355, 0.54), PALETTE.orange, lw=1.35)
    _arrow(ax, (0.355, 0.35), (0.355, 0.30), PALETTE.red, lw=1.2)

    _arrow(ax, (0.196, 0.44), (0.517, 0.71), PALETTE.blue, lw=1.25, style="--", rad=-0.08)
    _arrow(ax, (0.458, 0.71), (0.517, 0.73), PALETTE.teal, lw=1.4)
    _arrow(ax, (0.627, 0.64), (0.627, 0.59), PALETTE.orange, lw=1.35)
    _arrow(ax, (0.627, 0.39), (0.627, 0.33), PALETTE.teal, lw=1.35)

    # Seek kill arrow routed cleanly along bottom corridor below boxes (never crosses box text)
    ax.plot([0.11, 0.11, 0.488, 0.488], [0.14, 0.068, 0.068, 0.46], color=PALETTE.red, linewidth=1.25, linestyle=":", zorder=5)
    _arrow(ax, (0.488, 0.46), (0.517, 0.46), PALETTE.red, lw=1.25, style=":")
    ax.text(
        0.30, 0.068,
        "Seek mới -> kill() tiến trình ffmpeg cũ của phiên (tránh tiến trình mồ côi)",
        ha="center", va="center", fontsize=7.4, color=PALETTE.red,
        bbox={"boxstyle": "round,pad=0.18", "facecolor": "#000000", "edgecolor": "none"},
        zorder=8,
    )

    # Slice arrows
    _arrow(ax, (0.738, 0.50), (0.795, 0.70), PALETTE.blue, lw=1.4)
    _arrow(ax, (0.738, 0.25), (0.795, 0.64), PALETTE.blue, lw=1.2, style="--")
    _arrow(ax, (0.738, 0.23), (0.795, 0.42), PALETTE.purple, lw=1.4)
    _arrow(ax, (0.738, 0.20), (0.795, 0.20), PALETTE.muted, lw=1.1, style="--")

    _callout(
        fig,
        "Hiệu quả gọn nhẹ: 1 lượt tải 30 s nuôi chung ~15 cửa sổ AV và ~4 đoạn Transcript; dùng 240p (426x240) giữ chi tiết rõ hơn 144p mà RAM đệm vẫn dưới 5 MB/phiên.",
        edge=PALETTE.teal,
        face="#081A16",
    )
    return _save_figure(fig, "fig03_server_media_prefetch_and_lifecycle.png")


def draw_fig04_extension_ui_shadowdom_and_beep_pipeline() -> Path:
    """Visualize Shadow DOM Overlay inside #movie_player and 3-channel Beep pipeline."""
    fig = plt.figure(figsize=(15.4, 8.4), dpi=300)
    fig.text(
        0.5,
        0.968,
        "Kiến trúc UI/UX Extension (Shadow DOM) & Cơ chế Chèn Tiếng Beep",
        ha="center",
        va="top",
        fontsize=14.8,
        fontweight="bold",
        color=PALETTE.text,
    )
    fig.text(
        0.5,
        0.922,
        "Gắn Shadow DOM bên trong #movie_player để giữ màn che khi Fullscreen · Đồng bộ rAF 16.6 ms cho Mute + Oscillator 1000 Hz + Ẩn phụ đề",
        ha="center",
        va="top",
        fontsize=9.6,
        color=PALETTE.blue,
    )

    # Left half: DOM hierarchy & 4 UI surfaces
    ax_l = fig.add_axes([0.02, 0.11, 0.46, 0.78])
    ax_l.set_xlim(0, 1)
    ax_l.set_ylim(0, 1)
    ax_l.axis("off")

    _zone(
        ax_l, 0.01, 0.03, 0.98, 0.94,
        "A. Cấu trúc DOM & 4 Bề mặt UI (Chống thoát Fullscreen U1–U2)",
        "Gắn trong #movie_player để Chrome đưa cùng lên Top Layer khi nhấn F",
        PALETTE.blue, "#071018",
    )
    _node(
        ax_l, 0.06, 0.73, 0.88, 0.14,
        "YouTube Player (#movie_player / #shorts-player)",
        "<video class='html5-main-video'>  +  .ytp-caption-window-container (phụ đề)",
        PALETTE.muted, "#0D1117",
    )
    _node(
        ax_l, 0.10, 0.46, 0.80, 0.20,
        "Shadow DOM Host (mode: 'open', cô lập CSS 100%)",
        "1. Safe Curtain: backdrop-filter: blur(22px) (Cold <= 8 s | Steady <= 3 s)\n2. Hard Block: Che kín khung hình + nút Về Trang chủ\n3. Demo HUD (mặc định TẮT): 4 nhãn realtime + độ trễ ms",
        PALETTE.teal, "#081714",
    )
    _node(
        ax_l, 0.10, 0.25, 0.80, 0.15,
        "Enforcement Guard (Vá U2 & SPA yt-navigate-finish)",
        "Chặn Space/K/M/Mũi tên & play/volumechange khi đang khóa\nReset ngay Beep + Action Queue khi đổi video không tải lại trang",
        PALETTE.red, "#1A0D0E",
    )
    _node(
        ax_l, 0.06, 0.06, 0.42, 0.14,
        "Popup (popup.html)",
        "Bật/Tắt · URL Backend · /readyz\nBật Demo HUD · Kiểu Beep/Mute",
        PALETTE.yellow,
    )
    _node(
        ax_l, 0.52, 0.06, 0.42, 0.14,
        "Trang chặn (blocked.html)",
        "Lớp 1/Lớp 2 chặn toàn trang\nDùng textContent chống XSS",
        PALETTE.orange,
    )
    _arrow(ax_l, (0.50, 0.73), (0.50, 0.66), PALETTE.teal, lw=1.4)
    _arrow(ax_l, (0.50, 0.46), (0.50, 0.40), PALETTE.red, lw=1.35)

    # Right half: Beep timeline & 3 synchronized channels
    ax_r = fig.add_axes([0.52, 0.14, 0.46, 0.73])
    ax_r.set_facecolor(PALETTE.panel)
    ax_r.tick_params(colors=PALETTE.muted, labelsize=8.0)
    for spine in ("top", "right"):
        ax_r.spines[spine].set_visible(False)
    for spine in ("bottom", "left"):
        ax_r.spines[spine].set_color(PALETTE.grid)
    ax_r.grid(True, color=PALETTE.grid, linestyle="--", linewidth=0.5, alpha=0.45)

    ax_r.set_xlim(14.8, 16.4)
    ax_r.set_ylim(-0.15, 3.35)
    ax_r.set_yticks([0.45, 1.45, 2.50])
    ax_r.set_yticklabels(["Kênh C:\nPhụ đề", "Kênh B:\nWeb Audio\n(1000 Hz)", "Kênh A:\nVideo Mute"], color=PALETTE.text, fontsize=8.4)
    ax_r.set_xlabel("Thời gian phát video (giây) — canh giờ bằng requestAnimationFrame (~16.6 ms)", fontsize=8.4, color=PALETTE.text)
    ax_r.set_title("B. Đồng bộ 3 kênh Soft Intervention (Nới biên ±0.15 s & Fade 15 ms)", fontsize=9.8, fontweight="bold", color=PALETTE.yellow, pad=10)

    # Span highlight [15.17, 16.03] from word [15.32, 15.88] +/- 0.15s
    s_raw, e_raw = 15.32, 15.88
    s_pad, e_pad = 15.17, 16.03
    ax_r.axvspan(s_pad, e_pad, color=PALETTE.purple, alpha=0.14)
    ax_r.axvline(s_pad, color=PALETTE.yellow, linestyle="--", linewidth=1.2)
    ax_r.axvline(e_pad, color=PALETTE.yellow, linestyle="--", linewidth=1.2)
    ax_r.text((s_pad + e_pad) / 2, 3.12, f"Khoảng Beep gộp $[{s_pad:.2f},\\ {e_pad:.2f}]\\text{{ s}}$ (từ gốc $[{s_raw:.2f},\\ {e_raw:.2f}]$)", ha="center", va="center", fontsize=7.6, fontweight="bold", color=PALETTE.yellow)

    # Channel A: video.muted step
    t_line = np.array([14.8, s_pad, s_pad, e_pad, e_pad, 16.4])
    mute_val = np.array([2.15, 2.15, 2.85, 2.85, 2.15, 2.15])
    ax_r.plot(t_line, mute_val, color=PALETTE.red, linewidth=2.2)
    ax_r.text(14.98, 2.28, "muted = false", fontsize=7.2, color=PALETTE.teal, ha="center")
    ax_r.text((s_pad + e_pad) / 2, 2.66, "video.muted = true (lưu userWasMuted)", fontsize=7.4, fontweight="bold", color=PALETTE.red, ha="center")

    # Channel B: Sine wave with 15 ms fade-in/fade-out
    t_wave = np.linspace(14.8, 16.4, 900)
    env = np.zeros_like(t_wave)
    fade = 0.045  # visually clear fade ramp representing 15 ms envelope
    inside = (t_wave >= s_pad) & (t_wave <= e_pad)
    env[inside] = 1.0
    fade_in = (t_wave >= s_pad) & (t_wave < s_pad + fade)
    fade_out = (t_wave > e_pad - fade) & (t_wave <= e_pad)
    env[fade_in] = (t_wave[fade_in] - s_pad) / fade
    env[fade_out] = (e_pad - t_wave[fade_out]) / fade
    wave = 1.45 + 0.34 * env * np.sin(2 * np.pi * 24.0 * (t_wave - s_pad))
    ax_r.plot(t_wave, wave, color=PALETTE.teal, linewidth=1.6)
    ax_r.annotate("Fade-in 15 ms\n(chống tiếng nổ)", xy=(s_pad + 0.02, 1.62), xytext=(14.86, 1.88), arrowprops={"arrowstyle": "->", "color": PALETTE.teal, "lw": 1.0}, fontsize=6.9, color=PALETTE.teal)
    ax_r.text(15.60, 1.00, "Fallback: Silent Mute nếu AudioContext suspended", fontsize=7.0, color=PALETTE.orange, ha="center")

    # Channel C: Captions hidden bar
    ax_r.barh(0.45, s_pad - 14.8, left=14.8, height=0.38, color=PALETTE.blue, alpha=0.7)
    ax_r.text(14.98, 0.45, "Hiện CC", ha="center", va="center", fontsize=7.1, fontweight="bold", color="#000000")
    ax_r.barh(0.45, e_pad - s_pad, left=s_pad, height=0.38, color=PALETTE.purple, edgecolor=PALETTE.text, linewidth=0.7, alpha=0.9)
    ax_r.text((s_pad + e_pad) / 2, 0.45, "Ẩn .ytp-caption-window-container", ha="center", va="center", fontsize=7.1, fontweight="bold", color=PALETTE.text)
    ax_r.barh(0.45, 16.4 - e_pad, left=e_pad, height=0.38, color=PALETTE.blue, alpha=0.7)
    ax_r.text(16.21, 0.45, "Hiện CC", ha="center", va="center", fontsize=7.1, fontweight="bold", color="#000000")

    _callout(
        fig,
        "Điểm then chốt: Shadow DOM đặt trong #movie_player giữ an toàn cả khi Fullscreen; rAF 16.6 ms + OscillatorNode fade 15 ms + stopImmediate() bảo đảm Beep êm và tắt ngay khi Pause/Seek.",
        edge=PALETTE.teal,
        face="#081A16",
    )
    return _save_figure(fig, "fig04_extension_ui_shadowdom_and_beep_pipeline.png")


def main() -> None:
    """Render all 4 client-server boundary and UI/UX diagrams."""
    configure_matplotlib()
    outputs = [
        draw_fig01_client_server_boundary_server_fetch(),
        draw_fig02_extension_url_filter_and_thin_client(),
        draw_fig03_server_media_prefetch_and_lifecycle(),
        draw_fig04_extension_ui_shadowdom_and_beep_pipeline(),
    ]
    for path in outputs:
        print(f"Saved: {path}")


if __name__ == "__main__":
    main()
