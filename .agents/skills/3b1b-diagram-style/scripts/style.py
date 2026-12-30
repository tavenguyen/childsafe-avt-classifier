"""Shared Manim/3Blue1Brown visual constants and Matplotlib style preset."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import matplotlib as mpl

# Manim-inspired dark palette (16x9 presentation / figure standard)
BG_BLACK: str = "#000000"
SURFACE: str = "#0E1117"
BLUE_C: str = "#58C4DD"
TEAL_C: str = "#5CD0B3"
GREEN_C: str = "#83C167"
RED_C: str = "#FC6255"
YELLOW_C: str = "#FFFF00"
GOLD: str = "#F4D03F"
PURPLE_C: str = "#9A72AC"
TEXT: str = "#EAECEF"
MUTED: str = "#888888"
GRID_LIGHT: str = "#FFFFFF"

# Visual hierarchy opacity levels
ALPHA: dict[str, float] = {
    "PRIMARY": 1.0,
    "SECONDARY": 0.75,
    "REFERENCE": 0.40,
    "BACKGROUND": 0.18,
}

# Standard typography sizes for a 16x9 inch canvas
FONT_SIZES: dict[str, float] = {
    "title": 28.0,
    "equation": 26.0,
    "group": 20.0,
    "label": 15.0,
    "note": 13.0,
    "tick": 11.0,
}

# Base Matplotlib rcParams dictionary
STYLE: dict[str, Any] = {
    "figure.facecolor": BG_BLACK,
    "axes.facecolor": BG_BLACK,
    "savefig.facecolor": BG_BLACK,
    "text.color": TEXT,
    "axes.labelcolor": TEXT,
    "axes.edgecolor": MUTED,
    "xtick.color": MUTED,
    "ytick.color": MUTED,
    "mathtext.fontset": "cm",
    "text.usetex": False,
    "font.family": "sans-serif",
    "font.sans-serif": ["Inter", "Segoe UI", "Noto Sans", "DejaVu Sans"],
    "axes.unicode_minus": True,
}


@contextmanager
def style_context() -> Iterator[None]:
    """Apply the 3Blue1Brown Matplotlib style within a context manager."""
    with mpl.rc_context(STYLE):
        yield
