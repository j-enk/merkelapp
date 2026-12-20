"""Built-in templates: a few Norwegian ones plus etikettor's built-in templates (converted)."""
from __future__ import annotations

from functools import lru_cache

from .tapes import tape_info


def _text(text, x, tape, size=None, bold=False, autosize=True, align="left"):
    t = tape_info(tape)
    return {"id": f"t{x}", "type": "text", "x": x, "y": t["margin"], "w": 10, "h": t["printable"], "text": text,
            "font": "Liberation Sans", "size": size or 12, "bold": bold, "italic": False, "underline": False,
            "align": align, "autoSize": autosize, "autoWidth": True}


def _qr(data, x, tape):
    t = tape_info(tape)
    return {"id": f"q{x}", "type": "qr", "x": x, "y": t["margin"], "w": t["printable"], "h": t["printable"],
            "data": data}


def _doc(tape, *items, length=None):
    return {"tape": tape, "segments": [{"length": length, "items": list(items)}], "cuts": []}


OWN = [
    ("kabel-12", "Kabelmerke", 12, lambda: _doc(12, _text("Ruter", 2, 12, bold=True))),
    ("hylle-qr-24", "Hylle med QR-kode", 24,
     lambda: _doc(24, _qr("https://", 2, 24), _text("Hylle A\nVerktøy", 20, 24, bold=True))),
    ("navn-18", "Navnelapp", 18, lambda: _doc(18, _text("Navn Navnesen", 3, 18, align="center"))),
    ("boks-24", "Oppbevaringsboks", 24, lambda: _doc(24, _text("Jul\nPynt og lys", 3, 24, bold=True))),
]


@lru_cache(maxsize=1)
def builtin_templates() -> list[dict]:
    out = [{"id": f"b-{tid}", "title": title, "tape": tape, "builtin": True, "doc": make()}
           for tid, title, tape, make in OWN]
    try:
        from etikettor.templates_core import builtin_templates as et_templates
        from .convert import label_to_doc
        for t in et_templates():
            try:
                doc = label_to_doc(t.make_label())
            except Exception:
                continue
            out.append({"id": "e-" + t.path.stem, "title": t.title, "tape": t.tape_mm, "builtin": True,
                        "doc": doc})
    except Exception:
        pass
    return out
