# Part of Merkelapp, GPL-3.0-or-later. Taken from Etikettor (https://github.com/dajuly20/etikettor,
# Copyright Julian Wiche and contributors, GPL-3) and trimmed for Merkelapp: reading and writing P-touch Editor files (.lbx).
# SPDX-License-Identifier: GPL-3.0-or-later
"""Lesen und Schreiben von P-touch-Editor-`.lbx`-Dateien (eigener Code, Interoperabilität).

Format erschlossen ausschließlich aus selbst erstellten Etikettendateien, siehe README („The .lbx format“).

    load(path) -> Label
    save(label, path)
    new_label(tape_mm) -> Label

Besonderheiten:
  * `text:stringItem@charLen` zählt UTF-16-Codeeinheiten (Emoji außerhalb der BMP = 2). Im Modell zählt
    `Run.length` Python-Zeichen; die Umrechnung passiert hier.
  * Längen werden beim Lesen auf 4 Nachkommastellen gerundet (P-touch schreibt Float-Rauschen wie
    `76.60000000000001pt`), damit load -> save -> load stabil ist.
  * Bilder liegen als 32-bit-BMP (BI_RGB, unten-nach-oben, 4. Byte = Alpha) im ZIP; im Modell als PNG (RGBA).

Rahmen, Formen, Barcodes, Datum – verified against P-touch Editor 6.13 output (2026-12):
  Rahmen  draw:frame + draw:frameStyle category="SIMPLE" style="0" stretchCenter="true"
  Form    draw:rect  + draw:rectStyle shape="RECTANGLE"|"ELLIPSE" roundnessX/Y="0.1pt"
          (eine Ellipse ist KEIN draw:ellipse, sondern draw:rect mit shape="ELLIPSE")
  Barcode barcode:barcode + barcode:barcodeStyle protocol="QRCODE"|"CODE128" lengths="48" barWidth
          humanReadableAlignment="LEFT" checkDigit (Code 128 "true", QR "false"), bei QR zusätzlich
          barcode:qrcodeStyle model="2" eccLevel="7%"|"15%"|"25%"|"30%" (= L/M/Q/H) cellSize="1.6pt"; Daten in pt:data.
          P-touch schreibt bei QR humanReadable="true", zeigt aber keinen Klartext.
  Datum   text:datetime: pt:objectStyle, text:ptFontInfo, text:dateTimeStyle mode="DATE" format="25" atPrint="true"
          fixedFrame …, text:dateAndTime date="JJJJ-MM-TT" hour minute
  Linie bei Rahmen/Form/Barcode: pt:pen style="INSIDEFRAME" widthX/widthY; pt:expanded@lock Rahmen/Form/Datum "2",
  Barcode "0".
  Attribute, die Etikettor nicht auswertet, werden gelesen (Objekt.lbx_extra) und beim Speichern unverändert
  zurückgeschrieben.
UNGEPRÜFT (nicht in den Beispieldateien):
  abgerundetes Rechteck rectStyle shape="ROUNDRECTANGLE" (Name und roundnessX/Y geraten),
  abgerundeter Rahmen frameStyle category="ROUND" (Etikettor-eigen; P-touch hat andere Rahmenstile),
  Füllung pt:brush style="SOLID", Datumsformate außer format="25", Uhrzeit (mode="TIME").
  Unbekannte Varianten (andere Rahmenstile, Formen, Symbologien) bleiben roh in raw_objects.
Abwärtskompatibel: Etikettor ≤ 0.4 schrieb Ellipsen als draw:ellipse + draw:ellipseStyle; das wird weiter gelesen.
Ältere Etikettor-Dateien speicherten Datum/Uhrzeit als normalen text:text; sie laden als normaler Text.
"""
from __future__ import annotations

import dataclasses
import io
import os
import struct
import zipfile
from datetime import datetime, timezone
from typing import Optional
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as _xml_escape

from PIL import Image

from .. import __version__
from ._i18n import _
from .model import (
    AUTO_LENGTH_PLACEHOLDER,
    MARGIN_ALONG,
    TAPES,
    tape_from_width,
    tape_names,
    BarcodeObject,
    Box,
    ClipartObject,
    Font,
    FrameObject,
    ImageObject,
    Label,
    LineObject,
    Run,
    ShapeObject,
    TextObject,
)

GENERATOR = f"Etikettor {__version__}"
DOC_VERSION = "1.11"

_NS_BASE = "http://schemas.brother.info/ptouch/2007/lbx/"
# Reihenfolge wie in den Beispieldateien (Präfix -> Namespace)
NAMESPACES = {
    "pt": _NS_BASE + "main",
    "style": _NS_BASE + "style",
    "text": _NS_BASE + "text",
    "draw": _NS_BASE + "draw",
    "image": _NS_BASE + "image",
    "barcode": _NS_BASE + "barcode",
    "database": _NS_BASE + "database",
    "table": _NS_BASE + "table",
    "cable": _NS_BASE + "cable",
}
PROP_NAMESPACES = {
    "meta": _NS_BASE + "meta",
    "dc": "http://purl.org/dc/elements/1.1/",
    "dcterms": "http://purl.org/dc/terms/",
}
for _p, _u in {**NAMESPACES, **PROP_NAMESPACES}.items():
    ET.register_namespace(_p, _u)


def _q(prefix: str, local: str) -> str:
    ns = NAMESPACES.get(prefix) or PROP_NAMESPACES[prefix]
    return f"{{{ns}}}{local}"


FORMAT_TO_MM = {t["format"]: mm for mm, t in TAPES.items()}


# --------------------------------------------------------------------------- Hilfsfunktionen

def _parse_len(value: Optional[str], default: float = 0.0) -> float:
    """'76.60000000000001pt' -> 76.6 (gerundet auf 4 Stellen)."""
    if value is None or value == "":
        return default
    v = value.strip()
    for unit in ("pt",):
        if v.endswith(unit):
            v = v[: -len(unit)]
    try:
        return round(float(v), 4)
    except ValueError:
        return default


def fmt_len(value: float) -> str:
    """76.6 -> '76.6pt', 68.0 -> '68pt' (ohne Float-Rauschen)."""
    s = f"{round(float(value), 4):.4f}".rstrip("0").rstrip(".")
    if s in ("-0", ""):
        s = "0"
    return s + "pt"


def _bool(value: Optional[str], default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in ("true", "1", "yes")


def _b(value: bool) -> str:
    return "true" if value else "false"


def _utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def _utf16_to_chars(text: str, units: list[int]) -> list[int]:
    """UTF-16-Längen (charLen) in Python-Zeichenlängen umrechnen."""
    out: list[int] = []
    pos = 0
    for u in units:
        count = 0
        acc = 0
        while pos < len(text) and acc < u:
            acc += 2 if ord(text[pos]) > 0xFFFF else 1
            pos += 1
            count += 1
        out.append(count)
    if pos < len(text) and out:      # Rest (inkonsistente Datei) dem letzten Abschnitt zuschlagen
        out[-1] += len(text) - pos
    return out


def _attr(tag: str, attrs: list[tuple[str, str]], children: str | None = None) -> str:
    a = "".join(f' {k}="{_xml_escape(str(v), {chr(34): "&quot;", chr(10): "&#10;", chr(13): "&#13;", chr(9): "&#9;"})}"'
                for k, v in attrs)
    if children is None:
        return f"<{tag}{a}/>"
    return f"<{tag}{a}>{children}</{tag}>"


def _num(v: float) -> str:
    """Zahl ohne Einheit wie in textStyle@charSpace ("0", "1.5")."""
    return f"{v:.4f}".rstrip("0").rstrip(".") or "0"


def _text_escape(s: str) -> str:
    return _xml_escape(s).replace("\r", "&#13;")


# --------------------------------------------------------------------------- Laden

MAX_UNPACKED = 64 * 1024 * 1024         # bytes, all files in the .lbx
MAX_IMAGE_PIXELS = 25_000_000


def load(path: str | os.PathLike) -> Label:
    with zipfile.ZipFile(path) as zf:
        if sum(i.file_size for i in zf.infolist()) > MAX_UNPACKED:      # zip bomb
            raise ValueError("filen er for stor")
        names = set(zf.namelist())
        root = ET.fromstring(zf.read("label.xml"))
        prop = ET.fromstring(zf.read("prop.xml")) if "prop.xml" in names else None

        label = Label()
        sheet = root.find(f"{_q('pt', 'body')}/{_q('style', 'sheet')}")
        if sheet is None:
            sheet = root.find(f".//{_q('style', 'sheet')}")
        paper = sheet.find(_q("style", "paper")) if sheet is not None else None
        if paper is not None:
            fmt = paper.get("format", "")
            width = _parse_len(paper.get("width"), 33.6)
            label.tape_mm = FORMAT_TO_MM.get(fmt) or tape_from_width(width)
            label.length = None if _bool(paper.get("autoLength")) else _parse_len(paper.get("height"))
            label.margin_along = _parse_len(paper.get("marginTop"), MARGIN_ALONG)
            label.printer_name = paper.get("printerName", label.printer_name)

        objects = sheet.find(_q("pt", "objects")) if sheet is not None else None
        if objects is not None:
            ptouch = not root.get("generator", "").startswith("Etikettor")
            for el in objects:
                obj = _load_object(el, zf, names, ptouch)
                if obj is not None:
                    label.objects.append(obj)
                else:
                    label.raw_objects.append(_raw_xml(el))

    if prop is not None:
        t = prop.find(_q("dc", "title"))
        label.title = (t.text or "") if t is not None else ""
        r = prop.find(_q("meta", "revision"))
        try:
            label.revision = int((r.text or "0").strip()) if r is not None else 0
        except ValueError:
            label.revision = 0
    return label


def _raw_xml(el: ET.Element) -> str:
    s = ET.tostring(el, encoding="unicode")
    # Namespace-Deklarationen, die das Wurzelelement ohnehin hat, entfernen -> Fragment mit Präfixen
    for p, u in NAMESPACES.items():
        s = s.replace(f' xmlns:{p}="{u}"', "")
    # ET schreibt "<a />"; P-touch "<a/>". " />" kommt sonst nicht vor (">" wird von ET escaped).
    return s.replace(" />", "/>")


# pt:expanded@lock: Standardwert je Objektart (Beispiele: Text/Barcode 0, Bild/Symbol/Rahmen/Form/Datum 2; verified
# against P-touch Editor 6.13 output (2026-12)). UNGEPRÜFT: Bit 0 (Wert 1) = Objekt gesperrt (Box.locked).
# Box.lock_raw hält die übrigen Bits, wenn sie vom Standard abweichen.
_LOCK_DEFAULT = {"image": 2, "clipart": 2, "frame": 2, "shape": 2, "datetime": 2}


def _lock_fields(raw: Optional[str], kind: str) -> tuple[bool, Optional[int]]:
    try:
        v = int(raw) if raw is not None else _LOCK_DEFAULT.get(kind, 0)
    except ValueError:
        v = _LOCK_DEFAULT.get(kind, 0)
    base = v & ~1
    return bool(v & 1), (None if base == _LOCK_DEFAULT.get(kind, 0) else base)


def _lock_value(box: Box, kind: str) -> str:
    base = box.lock_raw if box.lock_raw is not None else _LOCK_DEFAULT.get(kind, 0)
    return str((base & ~1) | (1 if box.locked else 0))


def _load_box(el: ET.Element, kind: str = "text") -> Box:
    st = el.find(_q("pt", "objectStyle"))
    if st is None:
        return Box(0, 0, 0, 0)
    exp = st.find(_q("pt", "expanded"))
    try:
        angle = int(float(st.get("angle", "0")))
    except ValueError:
        angle = 0
    locked, lock_raw = _lock_fields(exp.get("lock") if exp is not None else None, kind)
    return Box(
        x=_parse_len(st.get("x")),
        y=_parse_len(st.get("y")),
        width=_parse_len(st.get("width")),
        height=_parse_len(st.get("height")),
        angle=angle,
        name=exp.get("objectName", "") if exp is not None else "",
        locked=locked,
        lock_raw=lock_raw,
    )


def _load_font(fi: Optional[ET.Element]) -> Font:
    f = Font()
    if fi is None:
        return f
    lf = fi.find(_q("text", "logFont"))
    fx = fi.find(_q("text", "fontExt"))
    if lf is not None:
        f.name = lf.get("name", f.name)
        try:
            f.bold = int(lf.get("weight", "400")) >= 600
        except ValueError:
            f.bold = False
        f.italic = _bool(lf.get("italic"))
    if fx is not None:
        f.size = _parse_len(fx.get("size"), f.size)
        f.underline = _bool(fx.get("underline"))
        f.strikeout = _bool(fx.get("strikeout"))
    return f


def _attrs(el: Optional[ET.Element]) -> dict[str, str]:
    """Attribute ohne Namespace in Dateireihenfolge (für Objekt.lbx_extra)."""
    return {k: v for k, v in el.attrib.items() if not k.startswith("{")} if el is not None else {}


def _load_object(el: ET.Element, zf: zipfile.ZipFile, names: set[str], ptouch: bool = False):
    """ptouch = Datei stammt nicht von Etikettor (pt:document@generator), siehe _load_barcode."""
    if el.tag == _q("text", "text"):
        return _load_text(el)
    if el.tag == _q("text", "datetime"):
        return _load_datetime(el)
    if el.tag == _q("image", "image"):
        return _load_image(el, zf, names)
    if el.tag == _q("image", "clipart"):
        box = _load_box(el, "clipart")
        cs = el.find(_q("image", "clipartStyle"))
        cat = cs.find(_q("image", "category")) if cs is not None else None
        return ClipartObject(
            box=box,
            original_name=cs.get("originalName", "") if cs is not None else "",
            category=cat.get("categoryName", "") if cat is not None else "",
        )
    if el.tag == _q("draw", "poly"):
        box = _load_box(el)
        st = el.find(_q("pt", "objectStyle"))
        pen = st.find(_q("pt", "pen")) if st is not None else None
        pts_el = el.find(f".//{_q('draw', 'polyLinePoints')}")
        points = ""
        if pts_el is not None:
            points = pts_el.get("points") or (pts_el.text or "")
        return LineObject(box=box, points=points,
                          width=_parse_len(pen.get("widthX"), 0.5) if pen is not None else 0.5)
    if el.tag in (_q("draw", "frame"), _q("draw", "rect"), _q("draw", "ellipse")):
        return _load_draw(el)
    if el.tag == _q("barcode", "barcode"):
        return _load_barcode(el, ptouch)
    return None


def _pen_brush(el: ET.Element) -> tuple[float, bool]:
    """(Linienstärke pt, gefüllt) aus pt:objectStyle/pt:pen und pt:brush."""
    st = el.find(_q("pt", "objectStyle"))
    pen = st.find(_q("pt", "pen")) if st is not None else None
    brush = st.find(_q("pt", "brush")) if st is not None else None
    lw = _parse_len(pen.get("widthX"), 1.0) if pen is not None else 1.0
    filled = brush is not None and brush.get("style", "NULL") not in ("NULL", "")
    return lw, filled


# draw:frameStyle category/style: SIMPLE + style "0" = einfacher Rahmen (verified against P-touch Editor 6.13
# output (2026-12)). "ROUND" ist Etikettors eigener, UNGEPRÜFTER Wert für den abgerundeten Rahmen.
_FRAME_CATEGORY = {"SIMPLE": "plain", "ROUND": "rounded"}
# draw:rectStyle shape: RECTANGLE und ELLIPSE verified against P-touch Editor 6.13 output (2026-12);
# ROUNDRECTANGLE UNGEPRÜFT (kein Beispiel).
_RECT_SHAPE = {"RECTANGLE": "rect", "ROUNDRECTANGLE": "roundrect", "ELLIPSE": "ellipse"}


def _load_draw(el: ET.Element):
    lw, filled = _pen_brush(el)
    if el.tag == _q("draw", "frame"):
        fs = el.find(_q("draw", "frameStyle"))
        cat = fs.get("category") if fs is not None else None
        if cat not in _FRAME_CATEGORY or (cat == "SIMPLE" and fs.get("style", "0") != "0"):
            return None                    # anderer (z. B. Zier-)Rahmen -> roh behalten
        return FrameObject(box=_load_box(el, "frame"), line_width=lw, style=_FRAME_CATEGORY[cat],
                           lbx_extra={"frameStyle": _attrs(fs)})
    if el.tag == _q("draw", "rect"):
        rs = el.find(_q("draw", "rectStyle"))
        if rs is None or rs.get("shape") not in _RECT_SHAPE:
            return None
        return ShapeObject(box=_load_box(el, "shape"), shape=_RECT_SHAPE[rs.get("shape")], line_width=lw,
                           filled=filled, lbx_extra={"rectStyle": _attrs(rs)})
    # Etikettor <= 0.4: draw:ellipse + draw:ellipseStyle (geraten, von P-touch nicht erkannt) -> weiter lesen
    if el.find(_q("draw", "ellipseStyle")) is None:
        return None
    return ShapeObject(box=_load_box(el, "shape"), shape="ellipse", line_width=lw, filled=filled)


# verified against P-touch Editor 6.13 output (2026-12)
_BARCODE_PROTOCOL = {"QRCODE": "qr", "CODE128": "code128"}
# barcode:qrcodeStyle@eccLevel in Prozent (L/M/Q/H = 7/15/25/30 %, P-touch-Standard 15 %);
# verified against P-touch Editor 6.13 output (2026-12)
_QR_ECC = {"L": "7%", "M": "15%", "Q": "25%", "H": "30%"}
_QR_ECC_IN = {v: k for k, v in _QR_ECC.items()}


def _load_qr_ecc(el: ET.Element) -> str:
    qs = el.find(_q("barcode", "qrcodeStyle"))
    v = (qs.get("eccLevel") or "").replace(" ", "").upper() if qs is not None else ""
    return v if v in _QR_ECC else _QR_ECC_IN.get(v, "M")       # "15%" oder direkt "M"; unbekannt -> M


def _load_barcode(el: ET.Element, ptouch: bool = False):
    bs = el.find(_q("barcode", "barcodeStyle"))
    data = el.find(_q("pt", "data"))
    if bs is None or data is None or bs.get("protocol") not in _BARCODE_PROTOCOL:
        return None                        # andere Symbologie / unbekannter Aufbau -> roh behalten
    symbology = _BARCODE_PROTOCOL[bs.get("protocol")]
    show_text = _bool(bs.get("humanReadable"), True)
    if symbology == "qr" and ptouch:
        show_text = False                  # P-touch schreibt humanReadable="true", zeigt bei QR aber keinen Klartext
    ecc = _load_qr_ecc(el)
    extra = {"barcodeStyle": _attrs(bs)}
    qs = el.find(_q("barcode", "qrcodeStyle"))
    if qs is not None:
        extra["qrcodeStyle"] = _attrs(qs)
        extra["loaded_ecc"] = ecc
    return BarcodeObject(box=_load_box(el, "barcode"), symbology=symbology, data=data.text or "",
                         show_text=show_text, error_correction=ecc, lbx_extra=extra)


# text:dateTimeStyle (mode, format) -> strftime. format="25" ist P-touchs Standard „* 28.03.2024“ (Stern =
# kurzes Datum nach Regionseinstellung, deutsch TT.MM.JJJJ); verified against P-touch Editor 6.13 output (2026-12).
# Weitere Nummern sind UNGEPRÜFT: sie werden mit dem Ersatzformat angezeigt und unverändert zurückgeschrieben.
_DT_FORMATS = {("DATE", "25"): "%d.%m.%Y"}
_DT_CODES = {v: k for k, v in _DT_FORMATS.items()}
_DT_FALLBACK = {"DATE": "%d.%m.%Y", "TIME": "%H:%M"}


def _load_datetime(el: ET.Element) -> Optional[TextObject]:
    ds = el.find(_q("text", "dateTimeStyle"))
    if ds is None:
        return None
    da = el.find(_q("text", "dateAndTime"))
    mode = ds.get("mode", "DATE")
    fmt = _DT_FORMATS.get((mode, ds.get("format", ""))) or _DT_FALLBACK.get(mode, "%d.%m.%Y")
    obj = TextObject(box=_load_box(el, "datetime"), text="", font=_load_font(el.find(_q("text", "ptFontInfo"))),
                     control="FREE" if _bool(ds.get("fixedFrame"), True) else "AUTOLEN", datetime_format=fmt,
                     lbx_extra={"dateTimeStyle": _attrs(ds), "dateAndTime": _attrs(da), "loaded_format": fmt})
    obj.h_align = ds.get("horizontalAlignment", obj.h_align)
    obj.v_align = ds.get("verticalAlignment", obj.v_align)
    obj.char_space = _parse_len(ds.get("charSpace"), 0.0)
    obj.text = obj.display_text()
    return obj


def _load_text(el: ET.Element) -> TextObject:
    box = _load_box(el)
    font = _load_font(el.find(_q("text", "ptFontInfo")))
    data = el.find(_q("pt", "data"))
    text = (data.text or "") if data is not None else ""
    items = el.findall(_q("text", "stringItem"))
    units = []
    fonts = []
    for it in items:
        try:
            units.append(int(it.get("charLen", "0")))
        except ValueError:
            units.append(0)
        fonts.append(_load_font(it.find(_q("text", "ptFontInfo"))))
    runs = [Run(n, f) for n, f in zip(_utf16_to_chars(text, units), fonts) if n > 0]
    # Ein einziger Abschnitt in der Standardschrift = "keine eigene Formatierung"
    if len(runs) == 1 and runs[0].length == len(text) and runs[0].font == font:
        runs = []
    obj = TextObject(box=box, text=text, font=font, runs=runs)
    ta = el.find(_q("text", "textAlign"))
    if ta is not None:
        obj.h_align = ta.get("horizontalAlignment", obj.h_align)
        obj.v_align = ta.get("verticalAlignment", obj.v_align)
    tc = el.find(_q("text", "textControl"))
    if tc is not None:
        obj.control = tc.get("control", obj.control)   # auch LONGTEXTFIXED kommt vor
        obj.shrink = _bool(tc.get("shrink"), True)
    ts = el.find(_q("text", "textStyle"))
    if ts is not None:
        obj.char_space = _parse_len(ts.get("charSpace"), 0.0)
        obj.line_space = _parse_len(ts.get("lineSpace"), 0.0)
    return obj


def _load_image(el: ET.Element, zf: zipfile.ZipFile, names: set[str]) -> ImageObject:
    box = _load_box(el, "image")
    st = el.find(_q("image", "imageStyle"))
    fname = st.get("fileName", "") if st is not None else ""
    original = st.get("originalName", "") if st is not None else ""
    mono = st.find(_q("image", "mono")) if st is not None else None
    try:
        threshold = int(mono.get("threshold", "128")) if mono is not None else 128
    except ValueError:
        threshold = 128
    eff = st.find(_q("image", "effect")) if st is not None else None

    def _pct(attr: str) -> int:
        try:
            return max(0, min(100, int(float(eff.get(attr, "50"))))) if eff is not None else 50
        except ValueError:
            return 50
    brightness, contrast = _pct("brightness"), _pct("contrast")
    png = b""
    if fname in names:
        img = bmp_to_image(zf.read(fname))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        png = buf.getvalue()
    return ImageObject(box=box, png=png, original_name=original, threshold=threshold,
                       brightness=brightness, contrast=contrast)


def bmp_to_image(data: bytes) -> Image.Image:
    """BMP -> PIL-Bild. 32-bit BI_RGB wird mit Alpha gelesen (Pillow ignoriert das 4. Byte sonst)."""
    if data[:2] == b"BM" and len(data) >= 54:
        off = struct.unpack_from("<I", data, 10)[0]
        hsize, w, h, _planes, bpp, comp = struct.unpack_from("<IiiHHI", data, 14)
        if hsize >= 40 and bpp == 32 and comp == 0 and w > 0 and h != 0:
            ah = abs(h)
            raw = data[off: off + w * ah * 4]
            if len(raw) == w * ah * 4:
                img = Image.frombuffer("RGBA", (w, ah), raw, "raw", "BGRA", w * 4, -1 if h > 0 else 1)
                return img.copy()
    img = Image.open(io.BytesIO(data))
    if img.width * img.height > MAX_IMAGE_PIXELS:
        raise ValueError("bildet er for stort")
    img.load()
    return img.convert("RGBA")


def image_to_bmp(img: Image.Image, dpi: float = 96.0) -> bytes:
    """PIL-Bild -> 32-bit-BMP (BI_RGB, 40-Byte-Header, unten-nach-oben) wie P-touch Editor."""
    img = img.convert("RGBA")
    w, h = img.size
    pixels = img.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes("raw", "BGRA")
    ppm = int(round(dpi / 0.0254))
    off = 14 + 40
    header = struct.pack("<2sIHHI", b"BM", off + len(pixels), 0, 0, off)
    info = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 32, 0, len(pixels), ppm, ppm, 0, 0)
    return header + info + pixels


# --------------------------------------------------------------------------- Speichern

def new_label(tape_mm: int = 12) -> Label:
    if tape_mm not in TAPES:
        raise ValueError(_("Tape {mm} mm not supported (only {tapes})").format(mm=tape_mm, tapes=tape_names()))
    return Label(tape_mm=tape_mm)


_PEN = [("style", "NULL"), ("widthX", "0.5pt"), ("widthY", "0.5pt"), ("color", "#000000"), ("printColorNumber", "1")]
_BRUSH = [("style", "NULL"), ("color", "#000000"), ("printColorNumber", "1"), ("id", "0")]


def _object_style(box: Box, name: str, object_id: str, lock: str, pen=None, brush=None) -> str:
    attrs = [
        ("x", fmt_len(box.x)), ("y", fmt_len(box.y)),
        ("width", fmt_len(box.width)), ("height", fmt_len(box.height)),
        ("backColor", "#FFFFFF"), ("backPrintColorNumber", "0"), ("ropMode", "COPYPEN"),
        ("angle", str(int(box.angle))), ("anchor", "TOPLEFT"), ("flip", "NONE"),
    ]
    expanded = [
        ("objectName", name), ("objectID", object_id), ("ID", "0"), ("lock", lock),
        ("templateMergeTarget", "LABELLIST"), ("templateMergeType", "NONE"), ("templateMergeID", "0"),
        ("allowOutOfBoundsTransfer", "false"), ("linkStatus", "NONE"), ("linkID", "0"),
    ]
    inner = _attr("pt:pen", pen or _PEN) + _attr("pt:brush", brush or _BRUSH) + _attr("pt:expanded", expanded)
    return _attr("pt:objectStyle", attrs, inner)


def _font_info(f: Font, org_size: Optional[float] = None) -> str:
    """org_size: fontExt@orgSize; Text hat immer 28.8pt, das Datumsobjekt die Schriftgröße selbst."""
    lf = [("name", f.name), ("width", "0"), ("italic", _b(f.italic)), ("weight", "700" if f.bold else "400"),
          ("charSet", "0"), ("pitchAndFamily", "34")]
    fx = [("effect", "NOEFFECT"), ("underline", "1" if f.underline else "0"),
          ("strikeout", "1" if f.strikeout else "0"), ("size", fmt_len(f.size)),
          ("orgSize", fmt_len(org_size) if org_size is not None else "28.8pt"),
          ("textColor", "#000000"), ("textPrintColorNumber", "1")]
    return _attr("text:ptFontInfo", [], _attr("text:logFont", lf) + _attr("text:fontExt", fx))


def _merge(defaults: list[tuple[str, str]], raw: Optional[dict], set_: dict[str, str]) -> list[tuple[str, str]]:
    """Attributliste: Standardwerte (Reihenfolge wie P-touch), darüber gelesene Rohwerte, darüber Modellwerte."""
    out = dict(defaults)
    out.update(raw or {})
    out.update(set_)
    return list(out.items())


def _datetime_xml(o: TextObject, name: str, oid: str) -> Optional[str]:
    """P-touch-Datumsobjekt text:datetime; None, wenn das strftime-Format keine P-touch-Nummer hat."""
    raw_ds = o.lbx_extra.get("dateTimeStyle") or {}
    if raw_ds and o.datetime_format == o.lbx_extra.get("loaded_format"):
        mode, code = raw_ds.get("mode", "DATE"), raw_ds.get("format", "25")     # unverändert: Nummer behalten
    elif o.datetime_format in _DT_CODES:
        mode, code = _DT_CODES[o.datetime_format]
    else:
        return None
    font = o.runs[0].font if o.runs else o.font
    now = datetime.now()
    ds = _merge([("mode", "DATE"), ("format", "25"), ("horizontalAlignment", "CENTER"),
                 ("verticalAlignment", "CENTER"), ("fixedFrame", "true"), ("aspectNormal", "true"),
                 ("charSpace", "0"), ("orgSize", fmt_len(font.size)), ("atPrint", "true"), ("vertical", "false"),
                 ("addtion", "true"), ("units", "DAYS"), ("addPeriod", "0"), ("halfWidthDigits", "false")],
                raw_ds, {"mode": mode, "format": code, "horizontalAlignment": o.h_align,
                         "verticalAlignment": o.v_align, "fixedFrame": _b(o.control != "AUTOLEN"),
                         "charSpace": _num(o.char_space)})
    da = _merge([("date", now.strftime("%Y-%m-%d")), ("hour", str(now.hour)), ("minute", str(now.minute)),
                 ("additionSourceType", "0"), ("additionMergeFieldName", "")],
                o.lbx_extra.get("dateAndTime"), {})
    return _attr("text:datetime", [], _object_style(o.box, name, oid, _lock_value(o.box, "datetime"))
                 + _font_info(font, font.size) + _attr("text:dateTimeStyle", ds) + _attr("text:dateAndTime", da))


def _text_xml(o: TextObject, name: str, oid: str) -> str:
    if o.datetime_format:
        xml = _datetime_xml(o, name, oid)
        if xml is not None:
            return xml
        # Format ohne P-touch-Gegenstück: als normaler Text mit dem aktuellen Datum
        o = dataclasses.replace(o, text=o.display_text(), font=o.runs[0].font if o.runs else o.font, runs=[],
                                datetime_format=None)
    parts = [
        _object_style(o.box, name, oid, _lock_value(o.box, "text")),
        _font_info(o.font),
        _attr("text:textControl", [("control", o.control), ("clipFrame", "false"), ("aspectNormal", "true"),
                                   ("shrink", _b(o.shrink)),
                                   ("autoLF", "true" if o.control == "LONGTEXTFIXED" else "false"),
                                   ("avoidImage", "false")]),
        _attr("text:textAlign", [("horizontalAlignment", o.h_align), ("verticalAlignment", o.v_align),
                                 ("inLineAlignment", "BASELINE")]),
        _attr("text:textStyle", [("vertical", "false"), ("nullBlock", "false"), ("charSpace", _num(o.char_space)),
                                 ("lineSpace", _num(o.line_space)), ("orgPoint", fmt_len(o.font.size)),
                                 ("combinedChars", "false")]),
        _attr("text:transferSettings", [("editOnPrintFormat", ""), ("editOnPrintOrder", "0")]),
        f"<pt:data>{_text_escape(o.text)}</pt:data>",
    ]
    pos = 0
    for run in o.runs_or_default():
        chunk = o.text[pos: pos + run.length]
        pos += run.length
        n = _utf16_len(chunk)
        if n <= 0:
            continue
        parts.append(_attr("text:stringItem", [("charLen", str(n))], _font_info(run.font)))
    if pos < len(o.text):          # Runs kürzer als Text: Rest in Standardschrift
        parts.append(_attr("text:stringItem", [("charLen", str(_utf16_len(o.text[pos:])))], _font_info(o.font)))
    return _attr("text:text", [], "".join(parts))


def _image_xml(o: ImageObject, name: str, oid: str, file_name: str, px_size: tuple[int, int]) -> str:
    b = o.box
    inner = (
        _attr("image:transparent", [("flag", "false"), ("color", "#FFFFFF")])
        + _attr("image:trimming", [("flag", "false"), ("shape", "RECTANGLE"), ("trimOrgX", "0pt"), ("trimOrgY", "0pt"),
                                   # P-touch: trimOrgWidth/Height = Pixelmaß × 0.1 pt
                                   ("trimOrgWidth", fmt_len(px_size[0] / 10)),
                                   ("trimOrgHeight", fmt_len(px_size[1] / 10))])
        + _attr("image:orgPos", [("x", fmt_len(b.x)), ("y", fmt_len(b.y)),
                                 ("width", fmt_len(b.width)), ("height", fmt_len(b.height))])
        + _attr("image:effect", [("effect", "NONE"), ("brightness", str(int(o.brightness))),
                                  ("contrast", str(int(o.contrast))), ("photoIndex", "4")])
        + _attr("image:mono", [("operationKind", "BINARY"), ("reverse", "0"), ("ditherKind", "MESH"),
                               ("threshold", str(int(o.threshold))), ("gamma", "100"), ("ditherEdge", "0"),
                               ("rgbconvProportionRed", "30"), ("rgbconvProportionGreen", "59"),
                               ("rgbconvProportionBlue", "11"), ("rgbconvProportionReversed", "0")])
    )
    style = _attr("image:imageStyle", [("originalName", o.original_name), ("alignInText", "NONE"),
                                       ("firstMerge", "true"), ("IpName", ""), ("fileName", file_name)], inner)
    return _attr("image:image", [], _object_style(b, name, oid, _lock_value(b, "image")) + style)


def _clipart_xml(o: ClipartObject, name: str, oid: str) -> str:
    style = _attr("image:clipartStyle", [("originalName", o.original_name), ("alignInText", "NONE")],
                  _attr("image:category", [("categoryId", "0"), ("categoryName", o.category)]))
    return _attr("image:clipart", [], _object_style(o.box, name, oid, _lock_value(o.box, "clipart")) + style)


def _line_xml(o: LineObject, name: str, oid: str) -> str:
    # Kein draw:poly in den Beispielen: Aufbau nach README (polyStyle shape=LINE, arrowBegin/End,
    # polyLinePoints), Details geraten.
    pen = [("style", "SOLID"), ("widthX", fmt_len(o.width)), ("widthY", fmt_len(o.width)),
           ("color", "#000000"), ("printColorNumber", "1")]
    style = _attr("draw:polyStyle", [("shape", "LINE"), ("arrowBegin", "SIMPLE"), ("arrowEnd", "SIMPLE")],
                  _attr("draw:polyLinePoints", [("points", o.points)]))
    return _attr("draw:poly", [], _object_style(o.box, name, oid, _lock_value(o.box, "line"), pen=pen) + style)


def _frame_pen(width: float) -> list[tuple[str, str]]:
    # Rahmen/Form/Barcode: style="INSIDEFRAME" (verified against P-touch Editor 6.13 output (2026-12))
    return [("style", "INSIDEFRAME"), ("widthX", fmt_len(width)), ("widthY", fmt_len(width)),
            ("color", "#000000"), ("printColorNumber", "1")]


def _frame_xml(o: FrameObject, name: str, oid: str) -> str:
    # verified against P-touch Editor 6.13 output (2026-12) für "plain"; "rounded" (category ROUND) UNGEPRÜFT
    cat = {v: k for k, v in _FRAME_CATEGORY.items()}.get(o.style, "SIMPLE")
    raw = o.lbx_extra.get("frameStyle") if (o.lbx_extra.get("frameStyle") or {}).get("category") == cat else None
    style = _attr("draw:frameStyle", _merge([("category", cat), ("style", "0"), ("stretchCenter", "true")], raw,
                                            {"category": cat}))
    return _attr("draw:frame", [], _object_style(o.box, name, oid, _lock_value(o.box, "frame"),
                                                 pen=_frame_pen(o.line_width)) + style)


def _shape_xml(o: ShapeObject, name: str, oid: str) -> str:
    # draw:rect + rectStyle shape RECTANGLE/ELLIPSE, roundness 0.1pt: verified against P-touch Editor 6.13
    # output (2026-12). ROUNDRECTANGLE und Füllung (brush style="SOLID") UNGEPRÜFT.
    brush = [("style", "SOLID" if o.filled else "NULL"), ("color", "#000000"), ("printColorNumber", "1"),
             ("id", "0")]
    ostyle = _object_style(o.box, name, oid, _lock_value(o.box, "shape"), pen=_frame_pen(o.line_width),
                           brush=brush)
    shape = {v: k for k, v in _RECT_SHAPE.items()}.get(o.shape, "RECTANGLE")
    r = fmt_len(min(o.box.width, o.box.height) * 0.25) if o.shape == "roundrect" else "0.1pt"
    raw = o.lbx_extra.get("rectStyle") if (o.lbx_extra.get("rectStyle") or {}).get("shape") == shape else None
    return _attr("draw:rect", [], ostyle + _attr("draw:rectStyle", _merge(
        [("shape", shape), ("roundnessX", r), ("roundnessY", r)], raw, {"shape": shape})))


def _barcode_xml(o: BarcodeObject, name: str, oid: str) -> str:
    # verified against P-touch Editor 6.13 output (2026-12): Attributreihenfolge und Standardwerte wie P-touch
    proto = {v: k for k, v in _BARCODE_PROTOCOL.items()}.get(o.symbology, "QRCODE")
    qr = o.symbology == "qr"
    raw = o.lbx_extra.get("barcodeStyle") or {}
    if raw.get("protocol") != proto:      # Symbologie im Editor geändert: alte Rohwerte passen nicht mehr
        raw = {}
    style = _attr("barcode:barcodeStyle", _merge([
        ("protocol", proto), ("lengths", "48"), ("zeroFill", "false"), ("barWidth", "1.2pt" if qr else "0.8pt"),
        ("barRatio", "1:3"), ("humanReadable", "true"), ("humanReadableAlignment", "LEFT"),
        ("checkDigit", "false" if qr else "true"), ("autoLengths", "true"), ("margin", "true"),
        ("sameLengthBar", "false"), ("bearerBar", "false")], raw, {"humanReadable": _b(o.show_text)}))
    if qr:
        raw_q = o.lbx_extra.get("qrcodeStyle") if raw else None
        ecc = _QR_ECC.get(o.error_correction, "15%")
        if raw_q and o.error_correction == o.lbx_extra.get("loaded_ecc") and raw_q.get("eccLevel"):
            ecc = raw_q["eccLevel"]       # unverändert (auch unbekannte Werte) zurückschreiben
        style += _attr("barcode:qrcodeStyle", _merge(
            [("model", "2"), ("eccLevel", ecc), ("cellSize", "1.6pt"), ("mbcs", "auto"), ("joint", "1"),
             ("version", "auto")], raw_q, {"eccLevel": ecc}))
    return _attr("barcode:barcode", [], _object_style(o.box, name, oid, _lock_value(o.box, "barcode"),
                                                      pen=_frame_pen(0.5)) + style
                 + f"<pt:data>{_text_escape(o.data)}</pt:data>")


_NAME_PREFIX = {"text": "Text", "image": "Image", "clipart": "Symbol", "line": "Line",
                "frame": "Rahmen", "shape": "Form", "barcode": "Barcode"}


def _label_xml(label: Label) -> tuple[str, dict[str, bytes]]:
    tape = TAPES[label.tape_mm]
    width = tape["width"]
    m_across = tape["margin_across"]
    m_along = label.margin_along
    auto = label.length is None
    height = AUTO_LENGTH_PLACEHOLDER if auto else label.length
    eff = label.effective_length()

    paper = _attr("style:paper", [
        ("media", "0"), ("width", fmt_len(width)), ("height", fmt_len(height)),
        ("marginLeft", fmt_len(m_across)), ("marginTop", fmt_len(m_along)),
        ("marginRight", fmt_len(m_across)), ("marginBottom", fmt_len(m_along)),
        ("orientation", "landscape"), ("autoLength", _b(auto)), ("monochromeDisplay", "true"),
        ("printColorDisplay", "false"), ("printColorsID", "0"), ("paperColor", "#FEFEFF"),
        ("paperInk", "#000000"), ("split", "1"), ("format", tape["format"]), ("backgroundTheme", "0"),
        ("printerID", "26416"), ("printerName", label.printer_name),
    ])
    cut = _attr("style:cutLine", [("regularCut", "0pt"), ("freeCut", "")])
    bg = _attr("style:backGround", [
        ("x", fmt_len(m_along)), ("y", fmt_len(m_across)),
        ("width", fmt_len(max(eff - 2 * m_along, 0))), ("height", fmt_len(width - 2 * m_across)),
        ("brushStyle", "NULL"), ("brushId", "0"), ("userPattern", "NONE"), ("userPatternId", "0"),
        ("color", "#000000"), ("printColorNumber", "1"), ("backColor", "#FFFFFF"), ("backPrintColorNumber", "0"),
    ])

    files: dict[str, bytes] = {}
    used_names = {o.box.name for o in label.objects if o.box.name}
    objs = []
    img_no = 0
    for i, o in enumerate(label.objects, start=1):
        name = o.box.name
        if not name:
            n = i
            while f"{_NAME_PREFIX[o.kind]}{n}" in used_names:
                n += 1
            name = f"{_NAME_PREFIX[o.kind]}{n}"
            used_names.add(name)
        oid = f"7e{i:03x}"
        if isinstance(o, TextObject):
            objs.append(_text_xml(o, name, oid))
        elif isinstance(o, ImageObject):
            fname = f"Object{img_no}.bmp"
            img_no += 1
            if o.png:
                img = Image.open(io.BytesIO(o.png))
                img.load()
            else:
                img = Image.new("RGBA", (1, 1), (255, 255, 255, 255))
            files[fname] = image_to_bmp(img)
            objs.append(_image_xml(o, name, oid, fname, img.size))
        elif isinstance(o, ClipartObject):
            objs.append(_clipart_xml(o, name, oid))
        elif isinstance(o, LineObject):
            objs.append(_line_xml(o, name, oid))
        elif isinstance(o, FrameObject):
            objs.append(_frame_xml(o, name, oid))
        elif isinstance(o, ShapeObject):
            objs.append(_shape_xml(o, name, oid))
        elif isinstance(o, BarcodeObject):
            objs.append(_barcode_xml(o, name, oid))
        else:
            raise TypeError(_("Unknown object type: {name}").format(name=type(o).__name__))
    objs.extend(label.raw_objects)

    ns_decl = "".join(f' xmlns:{p}="{u}"' for p, u in NAMESPACES.items())
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<pt:document{ns_decl} version="{DOC_VERSION}" generator="{GENERATOR}">'
        '<pt:body currentSheet="Blatt 1" direction="LTR"><style:sheet name="Blatt 1">'
        f'{paper}{cut}{bg}<pt:objects>{"".join(objs)}</pt:objects>'
        '</style:sheet></pt:body></pt:document>'
    )
    return xml, files


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _prop_xml(label: Label, revision: int, keep: dict[str, str]) -> str:
    now = _now()

    def el(tag: str, value: str = "") -> str:
        return f"<{tag}>{_text_escape(value)}</{tag}>"

    ns_decl = "".join(f' xmlns:{p}="{u}"' for p, u in PROP_NAMESPACES.items())
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f"<meta:properties{ns_decl}>"
        + el("meta:appName", GENERATOR)
        + el("dc:title", label.title)
        + el("dc:subject") + el("dc:creator") + el("meta:keyword") + el("dc:description") + el("meta:template")
        + el("dcterms:created", keep.get("created") or now)
        + el("dcterms:modified", now)
        + el("meta:lastPrinted", keep.get("lastPrinted", ""))
        + el("meta:modifiedBy")
        + el("meta:revision", str(revision))
        + el("meta:editTime", keep.get("editTime", "0"))
        + el("meta:numPages", "1") + el("meta:numWords", "0") + el("meta:numChars", "0")
        + el("meta:security", "0") + el("meta:transferScript")
        + "</meta:properties>"
    )


def _existing_props(path: str | os.PathLike) -> dict[str, str]:
    """Felder aus prop.xml einer schon vorhandenen Zieldatei (created, lastPrinted, editTime) übernehmen."""
    out: dict[str, str] = {}
    try:
        with zipfile.ZipFile(path) as zf:
            prop = ET.fromstring(zf.read("prop.xml"))
    except (OSError, KeyError, zipfile.BadZipFile, ET.ParseError):
        return out
    for key, tag in (("created", _q("dcterms", "created")), ("lastPrinted", _q("meta", "lastPrinted")),
                     ("editTime", _q("meta", "editTime"))):
        e = prop.find(tag)
        if e is not None and e.text:
            out[key] = e.text.strip()
    return out


def save(label: Label, path: str | os.PathLike) -> None:
    """Label als .lbx schreiben. Setzt label.revision auf die geschriebene Revision (alt + 1)."""
    keep = _existing_props(path) if os.path.exists(path) else {}
    label_xml, files = _label_xml(label)
    revision = label.revision + 1
    prop_xml = _prop_xml(label, revision, keep)

    tmp = f"{os.fspath(path)}.tmp"
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("label.xml", label_xml.encode("utf-8"))
        for name in sorted(files):
            zf.writestr(name, files[name])
        zf.writestr("prop.xml", prop_xml.encode("utf-8"))
    os.replace(tmp, path)
    label.revision = revision
