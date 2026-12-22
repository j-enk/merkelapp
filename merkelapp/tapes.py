"""Tape widths in millimetres (from the ptouch table, which matches Brother's print-head data)."""
from __future__ import annotations

from .ptouch.model import TAPES, tape_name

DPI = 180
MM_PER_PT = 25.4 / 72


def tape_info(key: int) -> dict:
    """Geometry of one tape for the browser and the rasteriser. All lengths in mm."""
    t = TAPES[key]
    width = t["width"] * MM_PER_PT
    margin = t["margin_across"] * MM_PER_PT
    return {
        "key": key,
        "name": tape_name(key),
        "width": round(width, 4),             # whole tape (= SVG height)
        "margin": round(margin, 4),           # unprintable strip at top and bottom
        "printable": round(width - 2 * margin, 4),
        "height_px": round(t["width"] / 72 * DPI),
        "dots": t["dots"],
    }


def all_tapes() -> list[dict]:
    """Every tape width, narrowest first."""
    return [tape_info(k) for k in sorted(TAPES)]


def mm_to_px(mm: float) -> int:
    """mm -> whole print dots, at least one."""
    return max(1, round(mm / 25.4 * DPI))
