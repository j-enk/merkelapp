"""Print check: will the label come out well?

The label SVG is rendered exactly as it will be printed (180 dpi, black/white), then:
  - every QR code and barcode is cut out of that image and decoded (zxing-cpp); it must give back its data
  - module size in print dots (QR < 2 dots per module or Code 128 < 2 dots per bar: hard to scan)
  - free space around a code (quiet zone)
  - text too small for the 180 dpi head
  - anything outside the printable band (it would be cut off)

The browser sends the SVG plus a short description of its elements (kind, box in mm, data, modules, font size).
Result: one entry per finding, level "ok" | "warn" | "error", with a Norwegian message and the element id.
"""
from __future__ import annotations

from typing import Optional, Sequence

from PIL import Image, ImageOps

from .rasterize import render_svg, system_font_files
from .tapes import DPI, tape_info

MIN_TEXT_PT = 5.0           # cap height below ~3 dots: letters run together


def _px(mm: float) -> float:
    """mm -> print dots."""
    return mm / 25.4 * DPI


def _crop(img: Image.Image, box: Sequence[float]) -> Optional[Image.Image]:
    """The part of box (x0, y0, x1, y1) that is inside the image, None when nothing is. The boxes come from the browser:
    never allocate what they ask for."""
    x0, y0, x1, y1 = max(0, round(box[0])), max(0, round(box[1])), min(img.width, round(box[2])), min(img.height, round(box[3]))
    return img.crop((x0, y0, x1, y1)).convert("L") if x1 > x0 and y1 > y0 else None


def _decode(img: Image.Image) -> list[str]:
    """The content of all codes in the image (empty without zxing-cpp)."""
    try:
        import zxingcpp
    except ImportError:
        return []
    padded = ImageOps.expand(img.convert("L"), border=24, fill=255)
    texts = [r.text for r in zxingcpp.read_barcodes(padded)]
    if not texts:                    # tiny codes: scale up (nearest) and try again
        big = padded.resize((padded.width * 3, padded.height * 3), Image.NEAREST)
        texts = [r.text for r in zxingcpp.read_barcodes(big)]
    return texts


def _ink_in(img: Image.Image, box: Sequence[float]) -> bool:
    """Is anything black inside the box?"""
    crop = _crop(img, box)
    return crop is not None and crop.getextrema()[0] < 128


def decoder_available() -> bool:
    """Is zxing-cpp installed? Without it codes are not read back, only measured."""
    try:
        import zxingcpp  # noqa: F401
        return True
    except ImportError:
        return False


def _nb(v: float) -> str:
    """Number with a decimal comma."""
    return f"{v:.1f}".replace(".", ",")


def check_segment(svg: str, tape: int, items: list[dict]) -> list[dict]:
    """Check one label. items: see checkItems() in web/js/doc.js. Findings: see the top of this file."""
    info = tape_info(tape)
    img = render_svg(svg, tape)
    out: list[dict] = []
    top, bottom = info["margin"], info["width"] - info["margin"]

    def add(level, item, msg):
        out.append({"level": level, "id": item.get("id"), "message": msg})

    for fam in system_font_files(svg)[1]:
        add("warn", {}, f"Fonten «{fam}» finnes ikke på maskinen som skriver ut, så utskriften bruker en annen font. "
                        "Er den slått av i et fontprogram (f.eks. FontBase)? Velg den på nytt eller velg en annen.")
    for it in items:
        x, y, w, h = (float(it.get(k, 0)) for k in ("x", "y", "w", "h"))
        if y < top - 0.05 or y + h > bottom + 0.05:
            add("warn", it, "Delvis utenfor utskriftsområdet – det som stikker ut blir ikke skrevet ut.")
        kind = it.get("kind")
        if kind in ("qr", "barcode"):
            data = it.get("data", "")
            modules = max(1, int(it.get("modules") or 1))
            dots = _px(w) / modules
            box = (round(_px(x)), round(_px(y)), round(_px(x + w)), round(_px(y + h)))
            crop = _crop(img, box)
            texts = _decode(crop) if crop else []
            name = "QR-koden" if kind == "qr" else "Strekkoden"
            if data in texts:
                add("ok", it, f"{name} kan leses ({_nb(dots)} punkter per modul).")
            elif texts:
                add("error", it, f"{name} leses som «{texts[0]}», ikke «{data}».")
            elif decoder_available():
                add("error", it, f"{name} kunne ikke leses i utskriftsbildet. Gjør den større eller kortere.")
            if dots < 2 - 1e-6:
                add("warn", it, f"{name} har bare {_nb(dots)} punkter per modul – vanskelig å skanne. "
                                "Bruk større tape, kortere data eller gjør koden større.")
            quiet = _px(2.0 if kind == "qr" else 2.5)        # ~ 2 mm free space at the sides
            around = [(box[0] - quiet, box[1], box[0] - 1, box[3]), (box[2] + 1, box[1], box[2] + quiet, box[3])]
            if any(_ink_in(img, b) for b in around):
                add("warn", it, f"{name} står tett inntil noe annet. La det være litt luft rundt den.")
        elif kind == "text":
            size = float(it.get("size") or 0)
            if 0 < size < MIN_TEXT_PT:
                add("warn", it, f"Teksten er veldig liten ({_nb(size)} pt) og kan bli utydelig.")
        elif kind == "symbol":
            from .fontcover import printable_symbol
            if it.get("char") and not printable_symbol(it["char"]):
                add("error", it, f"Symbolet {it['char']} finnes ikke i svart-hvitt-fonten og blir nesten borte på "
                                 "tapen. Bytt det ut med et ikon.")
        elif kind == "image":
            crop = _crop(img, (_px(x), _px(y), _px(x + w), _px(y + h)))
            if crop is None:
                continue
            hist = crop.histogram()
            black = sum(hist[:128]) / max(1, crop.width * crop.height)
            if black < 0.01:
                add("warn", it, "Bildet blir nesten helt hvitt. Dra glidebryteren mot «Mørkere».")
            elif black > 0.9:
                add("warn", it, "Bildet blir nesten helt svart. Dra glidebryteren mot «Lysere».")
    return out
