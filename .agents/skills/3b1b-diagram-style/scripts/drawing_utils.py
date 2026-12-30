"""Reusable Matplotlib drawing helpers for 3Blue1Brown-style diagrams."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Literal

import matplotlib as mpl
import matplotlib.colors as mcolors
import numpy as np
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import FancyArrowPatch, Rectangle
from matplotlib.text import Text
from numpy.typing import ArrayLike, NDArray

AxesMode = Literal["illustration", "qualitative", "quantitative", "geometry"]


def draw_vector(
    ax: Axes,
    start: Sequence[float] | NDArray[np.floating],
    vec: Sequence[float] | NDArray[np.floating],
    *,
    color: str,
    alpha: float = 1.0,
    lw: float = 2.4,
    ls: str = "-",
    label: str | None = None,
    label_offset: tuple[float, float] = (0.0, 0.0),
    label_fontsize: float = 15.0,
    zorder: int = 4,
) -> FancyArrowPatch:
    """Draw a 2D vector arrow from ``start`` by displacement ``vec``."""
    s = np.asarray(start, dtype=float)
    v = np.asarray(vec, dtype=float)
    end = s + v

    arrow = FancyArrowPatch(
        posA=(float(s[0]), float(s[1])),
        posB=(float(end[0]), float(end[1])),
        arrowstyle="-|>,head_length=8,head_width=4.5",
        mutation_scale=1.0,
        linewidth=lw,
        linestyle=ls,
        color=color,
        alpha=alpha,
        shrinkA=0.0,
        shrinkB=0.0,
        zorder=zorder,
    )
    ax.add_patch(arrow)

    if label is not None:
        lx = float(end[0]) + label_offset[0]
        ly = float(end[1]) + label_offset[1]
        ax.text(
            lx,
            ly,
            label,
            color=color,
            alpha=alpha,
            fontsize=label_fontsize,
            ha="center",
            va="center",
            zorder=zorder + 1,
        )

    return arrow


def draw_grid_lines(
    ax: Axes,
    transform: ArrayLike | None = None,
    *,
    xlim: tuple[float, float] = (-4.0, 4.0),
    ylim: tuple[float, float] = (-3.0, 3.0),
    step: float = 1.0,
    color: str = "#58C4DD",
    alpha: float = 0.18,
    lw: float = 0.8,
    ls: str = "-",
    zorder: int = 1,
) -> list[Line2D]:
    """Draw a Cartesian grid, optionally linearly transformed by a 2x2 matrix."""
    mat = (
        np.eye(2, dtype=float)
        if transform is None
        else np.asarray(transform, dtype=float)
    )
    if mat.shape != (2, 2):
        raise ValueError(f"transform must have shape (2, 2), got {mat.shape}")

    x_vals = np.arange(xlim[0], xlim[1] + step * 1e-6, step)
    y_vals = np.arange(ylim[0], ylim[1] + step * 1e-6, step)
    artists: list[Line2D] = []

    for x in x_vals:
        pts = np.array([[x, x], [ylim[0], ylim[1]]], dtype=float)
        tpts = mat @ pts
        line_alpha = min(1.0, alpha * 1.8) if np.isclose(x, 0.0) else alpha
        line_lw = lw * 1.4 if np.isclose(x, 0.0) else lw
        (line,) = ax.plot(
            tpts[0],
            tpts[1],
            color=color,
            alpha=line_alpha,
            linewidth=line_lw,
            linestyle=ls,
            zorder=zorder,
        )
        artists.append(line)

    for y in y_vals:
        pts = np.array([[xlim[0], xlim[1]], [y, y]], dtype=float)
        tpts = mat @ pts
        line_alpha = min(1.0, alpha * 1.8) if np.isclose(y, 0.0) else alpha
        line_lw = lw * 1.4 if np.isclose(y, 0.0) else lw
        (line,) = ax.plot(
            tpts[0],
            tpts[1],
            color=color,
            alpha=line_alpha,
            linewidth=line_lw,
            linestyle=ls,
            zorder=zorder,
        )
        artists.append(line)

    return artists


def draw_vector_column(
    ax: Axes,
    values: ArrayLike,
    *,
    origin: tuple[float, float],
    cell_w: float = 0.42,
    cell_h: float = 0.34,
    cmap: str = "viridis",
    colors: Sequence[str | tuple[float, ...]] | None = None,
    truncated: bool = True,
    real_dim: int | None = None,
    dim_label: str | None = None,
    label: str | None = None,
    label_fontsize: float = 13.0,
    edge_color: str = "#EAECEF",
    edge_alpha: float = 0.35,
) -> tuple[float, float, float, float]:
    """Draw a vertical column vector of colored cells.

    Returns the bounding box ``(x0, y0, x1, y1)`` in data coordinates covering
    the drawn cells (excluding external labels).
    """
    vals = np.asarray(values, dtype=float).ravel()
    n = vals.size
    if n == 0:
        raise ValueError("values must contain at least one element")

    if colors is not None:
        cell_colors = list(colors)
        if len(cell_colors) != n:
            raise ValueError("colors must match length of values")
    else:
        vmin = float(np.min(vals))
        vmax = float(np.max(vals))
        if np.isclose(vmin, vmax):
            normed = np.full_like(vals, 0.5)
        else:
            normed = (vals - vmin) / (vmax - vmin)
        cmap_obj = mpl.colormaps[cmap]
        cell_colors = [cmap_obj(float(v)) for v in normed]

    x0, y_top = origin
    edge_rgba = mcolors.to_rgba(edge_color, alpha=edge_alpha)

    if truncated and n > 6:
        top_indices = list(range(3))
        bot_indices = list(range(n - 3, n))
        gap_h = cell_h * 1.15
    else:
        top_indices = list(range(n))
        bot_indices = []
        gap_h = 0.0

    y = y_top
    for idx in top_indices:
        y -= cell_h
        rect = Rectangle(
            (x0, y),
            cell_w,
            cell_h,
            facecolor=cell_colors[idx],
            edgecolor=edge_rgba,
            linewidth=0.9,
            zorder=4,
        )
        ax.add_patch(rect)

    if bot_indices:
        dots_y = y - gap_h * 0.5
        for offset in (-0.22, 0.0, 0.22):
            ax.plot(
                x0 + cell_w * 0.5,
                dots_y + offset * gap_h * 0.85,
                marker="o",
                markersize=2.8,
                color=edge_color,
                alpha=0.85,
                linestyle="none",
                zorder=5,
            )
        y -= gap_h
        for idx in bot_indices:
            y -= cell_h
            rect = Rectangle(
                (x0, y),
                cell_w,
                cell_h,
                facecolor=cell_colors[idx],
                edgecolor=edge_rgba,
                linewidth=0.9,
                zorder=4,
            )
            ax.add_patch(rect)

    y_bot = y
    x1 = x0 + cell_w

    if label is not None:
        ax.text(
            x0 + cell_w * 0.5,
            y_top + cell_h * 0.55,
            label,
            color="#EAECEF",
            fontsize=label_fontsize,
            ha="center",
            va="bottom",
            zorder=6,
        )

    bottom_dim_text = (
        dim_label
        if dim_label is not None
        else (rf"$D = {real_dim}$" if real_dim is not None else None)
    )
    if bottom_dim_text is not None:
        ax.text(
            x0 + cell_w * 0.5,
            y_bot - cell_h * 0.5,
            bottom_dim_text,
            color="#888888",
            fontsize=max(10.0, label_fontsize - 2.0),
            ha="center",
            va="top",
            zorder=6,
        )

    return (x0, y_bot, x1, y_top)


def configure_minimal_axes(
    ax: Axes,
    mode: AxesMode = "illustration",
    *,
    xlim: tuple[float, float] | None = None,
    ylim: tuple[float, float] | None = None,
    x_label: str | None = None,
    y_label: str | None = None,
    end_ticks: tuple[tuple[float, float], tuple[float, float]] | None = None,
) -> Axes:
    """Apply minimal 3Blue1Brown axis formatting for the given visual mode."""
    if xlim is not None:
        ax.set_xlim(*xlim)
    if ylim is not None:
        ax.set_ylim(*ylim)

    if mode == "illustration":
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_visible(False)
    elif mode == "qualitative":
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        for spine in ("left", "bottom"):
            ax.spines[spine].set_color("#888888")
            ax.spines[spine].set_linewidth(1.0)
        if end_ticks is not None:
            x_ticks, y_ticks = end_ticks
            ax.set_xticks(list(x_ticks))
            ax.set_yticks(list(y_ticks))
        else:
            ax.set_xticks([])
            ax.set_yticks([])
        ax.tick_params(length=0, colors="#888888", labelsize=11, pad=5)
    elif mode == "quantitative":
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        for spine in ("left", "bottom"):
            ax.spines[spine].set_color("#888888")
            ax.spines[spine].set_linewidth(1.0)
        ax.tick_params(
            direction="out", length=3.5, colors="#888888", labelsize=11, pad=4
        )
    elif mode == "geometry":
        ax.set_aspect("equal", adjustable="box")
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_visible(False)
    else:
        raise ValueError(f"Unsupported axes mode: {mode!r}")

    if x_label is not None:
        ax.set_xlabel(x_label, fontsize=13, color="#EAECEF", labelpad=6)
    if y_label is not None:
        ax.set_ylabel(y_label, fontsize=13, color="#EAECEF", labelpad=6)

    return ax


def export_figure(
    fig: Figure,
    path: str | Path,
    *,
    dpi: int = 240,
    fmt: str | None = None,
) -> Path:
    """Save figure preserving its canvas dimensions and background color."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    save_kwargs: dict[str, object] = {
        "dpi": dpi,
        "facecolor": fig.get_facecolor(),
        "edgecolor": "none",
        "transparent": False,
    }
    if fmt is not None:
        save_kwargs["format"] = fmt
    fig.savefig(out_path, **save_kwargs)
    return out_path


def _collect_visible_texts(fig: Figure) -> list[Text]:
    """Collect unique visible non-empty Text artists belonging to ``fig``."""
    seen: set[int] = set()
    texts: list[Text] = []

    def _add(artist: Text) -> None:
        if id(artist) in seen:
            return
        if not artist.get_visible():
            return
        alpha = artist.get_alpha()
        if alpha is not None and alpha <= 0.0:
            return
        if not artist.get_text().strip():
            return
        seen.add(id(artist))
        texts.append(artist)

    for txt in fig.texts:
        _add(txt)

    for ax in fig.axes:
        if not ax.get_visible():
            continue
        for txt in ax.texts:
            _add(txt)
        for title_attr in ("title", "_left_title", "_right_title"):
            title_obj = getattr(ax, title_attr, None)
            if isinstance(title_obj, Text):
                _add(title_obj)
        if ax.xaxis.get_visible():
            _add(ax.xaxis.label)
            x0, x1 = sorted(ax.get_xlim())
            tol = (x1 - x0) * 1e-6 if x1 > x0 else 1e-6
            for pos, lbl in zip(ax.get_xticks(), ax.get_xticklabels(), strict=False):
                if x0 - tol <= pos <= x1 + tol:
                    _add(lbl)
        if ax.yaxis.get_visible():
            _add(ax.yaxis.label)
            y0, y1 = sorted(ax.get_ylim())
            tol = (y1 - y0) * 1e-6 if y1 > y0 else 1e-6
            for pos, lbl in zip(ax.get_yticks(), ax.get_yticklabels(), strict=False):
                if y0 - tol <= pos <= y1 + tol:
                    _add(lbl)

    return texts


def _short_label(text: str, limit: int = 36) -> str:
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 3] + "..."


def check_text_overlaps(fig: Figure, *, pad_px: float = 2.0) -> list[str]:
    """Detect overlapping or out-of-bounds visible text elements in ``fig``."""
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    fig_bbox = fig.bbox

    items: list[tuple[Text, tuple[float, float, float, float]]] = []
    errors: list[str] = []

    for txt in _collect_visible_texts(fig):
        bbox = txt.get_window_extent(renderer=renderer)
        if bbox.width <= 0.0 or bbox.height <= 0.0:
            continue
        bounds = (float(bbox.x0), float(bbox.y0), float(bbox.x1), float(bbox.y1))
        if (
            bounds[0] < fig_bbox.x0 + pad_px
            or bounds[1] < fig_bbox.y0 + pad_px
            or bounds[2] > fig_bbox.x1 - pad_px
            or bounds[3] > fig_bbox.y1 - pad_px
        ):
            errors.append(
                f"OUT_OF_BOUNDS: {_short_label(txt.get_text())!r} bbox={bounds} "
                f"fig=({fig_bbox.x0:.1f}, {fig_bbox.y0:.1f}, "
                f"{fig_bbox.x1:.1f}, {fig_bbox.y1:.1f})"
            )
        items.append((txt, bounds))

    half_pad = pad_px * 0.5
    for i in range(len(items)):
        t_a, a = items[i]
        for j in range(i + 1, len(items)):
            t_b, b = items[j]
            ix = min(a[2] + half_pad, b[2] + half_pad) - max(
                a[0] - half_pad, b[0] - half_pad
            )
            iy = min(a[3] + half_pad, b[3] + half_pad) - max(
                a[1] - half_pad, b[1] - half_pad
            )
            if ix > 0.0 and iy > 0.0:
                errors.append(
                    f"OVERLAP: {_short_label(t_a.get_text())!r} <-> "
                    f"{_short_label(t_b.get_text())!r} ({ix:.1f}x{iy:.1f} px)"
                )

    return errors
