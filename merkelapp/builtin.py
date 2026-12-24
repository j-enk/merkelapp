"""Built-in templates: a few Norwegian ones, as documents (format: see convert.py).

Widths of texts are not known here: the browser sets them when it lays the label out."""
from __future__ import annotations

from functools import lru_cache

from . import icons
from .tapes import tape_info


def _text(text, x, tape, size=None, bold=False, autosize=True, align="left"):
    """A text element at x mm; the height of the tape is filled unless a size is given with autosize off."""
    t = tape_info(tape)
    return {"id": f"t{x}", "type": "text", "x": x, "y": t["margin"], "w": 10, "h": t["printable"], "text": text,
            "font": "Liberation Sans", "size": size or 12, "bold": bold, "italic": False, "underline": False,
            "align": align, "autoSize": autosize, "autoWidth": True}


def _qr(data, x, tape):
    """A QR code as high as the tape allows."""
    t = tape_info(tape)
    return {"id": f"q{x}", "type": "qr", "x": x, "y": t["margin"], "w": t["printable"], "h": t["printable"],
            "data": data}


def _icon(ref, tape):
    """An icon at the start of the label, as high as the tape allows."""
    t = tape_info(tape)
    i = icons.get(ref)
    return {"id": "i2", "type": "icon", "x": 2, "y": t["margin"], "w": t["printable"], "h": t["printable"], "weight": 2,
            "ref": ref, "nodes": i["nodes"], "stroke": i["stroke"]}


def _two_lines(first, second, x, tape):
    """A text with a bold first line."""
    return {**_text(f"{first}\n{second}", x, tape), "runs": [{"text": first, "bold": True}, {"text": f"\n{second}"}]}


def _doc(tape, *items, length=None):
    """A document with one label."""
    return {"tape": tape, "segments": [{"length": length, "items": list(items)}], "cuts": []}


# {…} is a field: the app, the command line and Claude ask for its value
OWN = [
    ("skrue-12", "Skrue", 12, lambda: _doc(12, _icon("mdi:screw-flat-top", 12), _two_lines("{mål}", "{type}", 13, 12))),
    ("gjengetapp-12", "Gjengetapp", 12, lambda: _doc(12, _icon("mdi:screw-lag", 12), _two_lines("{gjenge}", "Bor {bor} mm", 13, 12))),
    ("verktoy-12", "Verktøy", 12, lambda: _doc(12, _icon("mdi:tools", 12), _text("{navn}", 13, 12, bold=True))),
    ("kabel-12", "Kabelmerke", 12, lambda: _doc(12, _text("Ruter", 2, 12, bold=True))),
    ("hylle-qr-24", "Hylle med QR-kode", 24,
     lambda: _doc(24, _qr("https://", 2, 24), _text("Hylle A\nVerktøy", 20, 24, bold=True))),
    ("navn-18", "Navnelapp", 18, lambda: _doc(18, _text("Navn Navnesen", 3, 18, align="center"))),
    ("boks-24", "Oppbevaringsboks", 24, lambda: _doc(24, _text("Jul\nPynt og lys", 3, 24, bold=True))),
]


@lru_cache(maxsize=1)
def builtin_templates() -> list[dict]:
    """[{id, title, tape, builtin, doc}]. The list is shared: do not change it."""
    out = [{"id": f"b-{tid}", "title": title, "tape": tape, "builtin": True, "doc": make()}
           for tid, title, tape, make in OWN]
    return out
