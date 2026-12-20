"""Etikettor/P-touch labels (.lbx, etikettor's Label model) -> Merkelapp documents.

Document format (all lengths in mm, font sizes in pt):

    doc     = {"tape": 12, "segments": [segment, …], "cuts": [true, …]}      cuts[i]: cut between i and i+1
    segment = {"length": null | mm, "items": [item, …]}                     null = as long as the content
    item    = {"id", "type", "x", "y", "w", "h", …}
      text    text, font, size, bold, italic, underline, align (left|center|right), autoSize, autoWidth
      symbol  char
      qr      data
      barcode data, showText
      image   src (data URL), threshold (0-255), dither (bool)
      frame   stroke (mm), radius (mm)
"""
from __future__ import annotations

import base64
import uuid

from etikettor.model import (BarcodeObject, FrameObject, ImageObject, Label, ShapeObject, TextObject)

MM = 25.4 / 72


def new_id() -> str:
    return uuid.uuid4().hex[:10]


def _box(o) -> dict:
    b = o.box
    return {"id": new_id(), "x": round(b.x * MM, 3), "y": round(b.y * MM, 3),
            "w": round(b.width * MM, 3), "h": round(b.height * MM, 3)}


def label_to_segment(lab: Label) -> dict:
    from etikettor.symbols import is_symbol
    items = []
    for o in lab.objects:
        it = _box(o)
        if isinstance(o, TextObject):
            if is_symbol(o):
                it.update(type="symbol", char=o.text)
            else:
                f = o.runs[0].font if o.runs else o.font
                it.update(type="text", text=o.display_text(), font=_family(f.name), size=f.size, bold=f.bold,
                          italic=f.italic, underline=f.underline,
                          align={"LEFT": "left", "RIGHT": "right"}.get(o.h_align, "center"),
                          autoSize=False, autoWidth=o.control == "AUTOLEN")
        elif isinstance(o, BarcodeObject):
            if o.symbology == "qr":
                it.update(type="qr", data=o.data)
            else:
                it.update(type="barcode", data=o.data, showText=o.show_text)
        elif isinstance(o, ImageObject):
            it.update(type="image", src="data:image/png;base64," + base64.b64encode(o.png).decode(),
                      threshold=128, dither=False)
        elif isinstance(o, FrameObject):
            it.update(type="frame", stroke=round(o.line_width * MM, 3), radius=1.5 if o.style == "rounded" else 0)
        elif isinstance(o, ShapeObject) and o.shape in ("rect", "roundrect"):
            it.update(type="frame", stroke=round(o.line_width * MM, 3), radius=1.5 if o.shape == "roundrect" else 0)
        else:
            continue                    # lines, ellipses, Brother clipart: not supported (yet)
        items.append(it)
    return {"length": round(lab.length * MM, 3) if lab.length is not None else None, "items": items}


def _family(name: str) -> str:
    from etikettor.render import fc_match
    m = fc_match(name)
    return m[1] if m else "Liberation Sans"


def label_to_doc(lab: Label) -> dict:
    return {"tape": lab.tape_mm, "segments": [label_to_segment(lab)], "cuts": []}


def lbx_to_doc(path_or_file) -> dict:
    from etikettor import lbx
    return label_to_doc(lbx.load(path_or_file))
