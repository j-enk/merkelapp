# Part of Merkelapp, GPL-3.0-or-later. Taken from Etikettor (https://github.com/dajuly20/etikettor,
# Copyright Julian Wiche and contributors, GPL-3) and trimmed for Merkelapp: document model and tape table (TAPES), used for .lbx import and print jobs.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Gemeinsames Datenmodell für den Label-Editor (eigener Code).

Alle Längen in Punkt (pt, 1/72 Zoll), wie in .lbx. Koordinaten wie in label.xml:
x entlang des Bandes (Leserichtung), y quer zum Band, Ursprung oben links am Label inkl. Rand.

Wer liest/schreibt/rendert/zeigt:
  lbx.py     load(path) -> Label, save(label, path)
  render.py  render(label, dpi=180) -> PIL.Image ("1"), print_label(...)
  editor.py  PyQt5-Oberfläche, arbeitet nur auf diesen Klassen
  inserts.py Fabriken für neue Objekte (Rahmen, Form, Datum, Barcode)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional, Union

PT_PER_MM = 72 / 25.4

# Band: format-ID (style:paper@format), Bandbreite (paper@width), Rand quer (marginLeft/Right),
# Seitenbreite der PPD (printer-driver-ptouch, tz-N) in pt, Anzeige-Name.
#
# Key = tape width in mm as the printer reports it in its status (byte 10): 3.5 mm tape is reported as 4.
# Printable area = Brother print-head dots at 180 dpi (PT-P700/P750W raster reference: 24, 32, 50, 70, 112, 128
# dots), 1 dot = 0.4 pt; margin_across = (width - dots * 0.4) / 2. That formula reproduces the values for 12 and
# 24 mm that were verified against P-touch Editor output. page_pt is the PPD page width (tz-4 … tz-24).
# dots/head_offset: printable pins and first pin on the 128-pin head (Brother raster reference), used by usbprint.
# UNVERIFIED: the format IDs for 3.5, 6, 9 and 18 mm (only 259 = 12 mm and 261 = 24 mm are seen in real files);
# lbx.load therefore falls back to the paper width when it meets an unknown format ID.
TAPES = {
    4: {"format": "256", "width": 10.0, "margin_across": 0.2, "page_pt": 10, "name": "3.5", "dots": 24, "head_offset": 52},
    6: {"format": "257", "width": 16.8, "margin_across": 2.0, "page_pt": 17, "name": "6", "dots": 32, "head_offset": 48},
    9: {"format": "258", "width": 25.6, "margin_across": 2.8, "page_pt": 26, "name": "9", "dots": 50, "head_offset": 39},
    12: {"format": "259", "width": 33.6, "margin_across": 2.8, "page_pt": 34, "name": "12", "dots": 70, "head_offset": 29},
    18: {"format": "260", "width": 51.2, "margin_across": 3.2, "page_pt": 51, "name": "18", "dots": 112, "head_offset": 8},
    24: {"format": "261", "width": 68.0, "margin_across": 8.4, "page_pt": 68, "name": "24", "dots": 128, "head_offset": 0},
}
TAPE_WIDTHS = tuple(sorted(TAPES))          # (4, 6, 9, 12, 18, 24)


def tape_name(tape_mm: int) -> str:
    """Width for display: "3.5" for the 3.5 mm tape (key 4), otherwise the number ("12")."""
    t = TAPES.get(tape_mm)
    return t["name"] if t else str(tape_mm)


def tape_names() -> str:
    """All widths for help texts, e.g. "3.5, 6, 9, 12, 18, 24"."""
    return ", ".join(tape_name(m) for m in TAPE_WIDTHS)


def parse_tape(value) -> int:
    """Tape width from user input ("3.5", "3,5", "4", "12", "12mm", 12) -> TAPES key. ValueError if unknown."""
    s = str(value).strip().lower().removesuffix("mm").strip().replace(",", ".")
    try:
        f = float(s)
    except ValueError:
        raise ValueError(f"invalid tape width {value!r} (use {tape_names()})") from None
    mm = 4 if f == 3.5 else int(f) if f.is_integer() else None
    if mm not in TAPES:
        raise ValueError(f"tape {value} mm not supported (use {tape_names()})")
    return mm


def tape_from_width(width_pt: float) -> int:
    """TAPES key whose paper width is closest to width_pt (for .lbx files with an unknown format ID)."""
    return min(TAPES, key=lambda k: abs(TAPES[k]["width"] - width_pt))


def printable_height(tape_mm: int) -> float:
    """Printable area across the tape in pt."""
    t = TAPES[tape_mm]
    return t["width"] - 2 * t["margin_across"]


def default_font_size(tape_mm: int) -> float:
    """Default font size for a new single-line text: about 11 pt on 12 mm and 20 pt on 24 mm tape (as before),
    proportional to the printable height for the other widths, at least 4 pt."""
    return max(4.0, round(printable_height(tape_mm) * 11 / 28 * 2) / 2) if tape_mm != 24 else 20.0
MARGIN_ALONG = 5.6          # marginTop/Bottom: Vor-/Nachlauf längs
AUTO_LENGTH_PLACEHOLDER = 2834.4   # paper@height bei autoLength="true" (1 m)


@dataclass
class Font:
    name: str = "Helsinki"      # Brother-Name; render.py bildet auf Linux-Schrift ab
    size: float = 11.0          # pt (fontExt@size)
    bold: bool = False          # logFont@weight 700 / 400
    italic: bool = False
    underline: bool = False
    strikeout: bool = False


@dataclass
class Run:
    """Ein formatierter Abschnitt des Textes (text:stringItem@charLen + eigene ptFontInfo)."""
    length: int
    font: Font


@dataclass
class Box:
    x: float
    y: float
    width: float
    height: float
    angle: int = 0              # 0, 90, 180 oder 270 (in den Beispielen nur 0/270)
    name: str = ""              # pt:expanded@objectName, z. B. "Text1"
    # Sperre: Objekt lässt sich im Editor nicht verschieben/in der Größe ändern.
    # pt:expanded@lock ist eine Zahl (Beispiele: Text 0, Bild/Symbol 2). UNGEPRÜFT: wir nehmen Bit 0 (Wert 1)
    # als „gesperrt“. lock_raw = gelesener Rohwert (None = neu), damit die übrigen Bits erhalten bleiben.
    locked: bool = False
    lock_raw: Optional[int] = None


@dataclass
class TextObject:
    box: Box
    text: str                   # pt:data, Zeilenumbruch "\n"
    font: Font = field(default_factory=Font)          # Standardschrift (ptFontInfo direkt unter text:text)
    runs: list[Run] = field(default_factory=list)     # leer = ganzer Text in `font`
    h_align: Literal["LEFT", "CENTER", "RIGHT", "JUSTIFY"] = "CENTER"
    v_align: Literal["TOP", "CENTER", "BOTTOM"] = "CENTER"
    control: Literal["FREE", "AUTOLEN"] = "FREE"      # textControl@control
    shrink: bool = True                               # textControl@shrink: Text verkleinern, damit er passt
    # text:textStyle@charSpace / @lineSpace (Einheit UNGEPRÜFT, Beispiele haben nur 0). Wird gelesen und
    # geschrieben; das Druckbild berücksichtigt nur line_space (als zusätzlichen Zeilenabstand in pt).
    char_space: float = 0.0
    line_space: float = 0.0
    kind: Literal["text"] = "text"
    # Datum/Uhrzeit: strftime-Format (z. B. "%d.%m.%Y"). Gesetzt = `text` wird beim Zeichnen/Drucken durch das
    # aktuelle Datum ersetzt (display_text). In .lbx als P-touch-Datumsobjekt `text:datetime`
    # (text:dateTimeStyle@format = P-touch-Formatnummer, siehe lbx._DT_FORMATS).
    datetime_format: Optional[str] = None
    # Roh übernommene .lbx-Attribute (z. B. dateTimeStyle), damit unbekannte Werte beim Speichern erhalten bleiben
    lbx_extra: dict = field(default_factory=dict, compare=False, repr=False)

    def runs_or_default(self) -> list[Run]:
        return self.runs or [Run(len(self.text), self.font)]

    def display_text(self, now: Optional[datetime] = None) -> str:
        """Text wie gedruckt: bei datetime_format das formatierte (aktuelle) Datum, sonst `text`."""
        if not self.datetime_format:
            return self.text
        try:
            return (now or datetime.now()).strftime(self.datetime_format)
        except (ValueError, TypeError):
            return self.datetime_format


@dataclass
class ImageObject:
    box: Box
    png: bytes                  # Bilddaten (beim Laden aus Object<n>.bmp konvertiert), Graustufen/RGBA ok
    original_name: str = ""
    threshold: int = 128        # image:mono@threshold
    brightness: int = 50        # image:effect@brightness, 0–100, 50 = unverändert
    contrast: int = 50          # image:effect@contrast, 0–100, 50 = unverändert
    kind: Literal["image"] = "image"


@dataclass
class ClipartObject:
    """Symbol aus einer Brother-Schrift. Wird nicht gezeichnet (Schrift gehört Brother) → Platzhalter."""
    box: Box
    original_name: str          # z. B. "FONT,PTC Dingbats3,57856,1"
    category: str = ""
    kind: Literal["clipart"] = "clipart"


@dataclass
class LineObject:
    box: Box
    points: str = ""            # draw:polyLinePoints, roh übernommen
    width: float = 0.5
    kind: Literal["line"] = "line"


@dataclass
class FrameObject:
    """Rahmen (P-touch-Knopf „Rahmen“): Linie um eine Box, meist um den ganzen Druckbereich."""
    box: Box
    line_width: float = 1.0     # pt
    style: Literal["plain", "rounded"] = "plain"
    kind: Literal["frame"] = "frame"
    # Roh übernommene .lbx-Stilattribute (lbx.py), damit unbekannte Werte beim Speichern erhalten bleiben
    lbx_extra: dict = field(default_factory=dict, compare=False, repr=False)


@dataclass
class ShapeObject:
    """Form (P-touch-Knopf „Form“): Rechteck, abgerundetes Rechteck oder Ellipse."""
    box: Box
    shape: Literal["rect", "roundrect", "ellipse"] = "rect"
    line_width: float = 1.0     # pt
    filled: bool = False
    kind: Literal["shape"] = "shape"
    # Roh übernommene .lbx-Stilattribute (lbx.py), damit unbekannte Werte beim Speichern erhalten bleiben
    lbx_extra: dict = field(default_factory=dict, compare=False, repr=False)


@dataclass
class BarcodeObject:
    """Barcode (P-touch-Knopf „Barcode“): QR-Code oder Code 128."""
    box: Box
    symbology: Literal["qr", "code128"] = "qr"
    data: str = ""
    show_text: bool = True      # Klartext unter dem Strichcode
    error_correction: Literal["L", "M", "Q", "H"] = "M"   # QR-Fehlerkorrektur (bei Code 128 ohne Bedeutung)
    kind: Literal["barcode"] = "barcode"
    # Roh übernommene .lbx-Stilattribute (lbx.py), damit unbekannte Werte beim Speichern erhalten bleiben
    lbx_extra: dict = field(default_factory=dict, compare=False, repr=False)


LabelObject = Union[TextObject, ImageObject, ClipartObject, LineObject, FrameObject, ShapeObject, BarcodeObject]


@dataclass
class Label:
    tape_mm: int = 12                       # TAPES-Schlüssel (4 = 3,5 mm … 24), aus paper@format/width
    length: Optional[float] = None          # pt; None = automatisch (autoLength)
    margin_along: float = MARGIN_ALONG
    objects: list[LabelObject] = field(default_factory=list)
    title: str = ""
    printer_name: str = "Brother PT-P700"
    # Unbekannte Objekte (cable:*, barcode:*, …) als rohes XML, damit Speichern sie nicht verliert
    raw_objects: list[str] = field(default_factory=list)
    revision: int = 0

    @property
    def tape_width(self) -> float:
        return TAPES[self.tape_mm]["width"]

    @property
    def margin_across(self) -> float:
        return TAPES[self.tape_mm]["margin_across"]

    def content_length(self) -> float:
        """Rechtes Ende des am weitesten reichenden Objekts + Nachlauf (für autoLength)."""
        end = max((o.box.x + o.box.width for o in self.objects), default=self.margin_along)
        return end + self.margin_along

    def effective_length(self) -> float:
        return self.length if self.length is not None else self.content_length()


# ------------------------------------------------------------------ Bandwechsel
_EDGE_EPS = 0.01        # pt: Toleranz beim Vergleich von Kanten (Rundung auf 3 Nachkommastellen)


def is_symbol_object(o) -> bool:
    """Symbol-Objekt des Editors: ein TextObject, dessen Name mit „Symbol“ beginnt (siehe symbols.make_symbol).
    Einzige Stelle für diese Regel (Bandwechsel, Reiterwahl panels.kind_of, symbols.is_symbol)."""
    return isinstance(o, TextObject) and (o.box.name or "").startswith("Symbol")


def _keeps_aspect(o) -> bool:
    """Objekte, deren Seitenverhältnis erhalten bleiben muss: Bilder, Brother-Symbole, QR-Codes und Symbole
    (TextObject mit Namen „Symbol…“, siehe symbols.make_symbol)."""
    if isinstance(o, (ImageObject, ClipartObject)):
        return True
    if isinstance(o, BarcodeObject):
        return o.symbology == "qr"
    return is_symbol_object(o)


def _grows_along(o) -> bool:
    """Wird das Objekt beim Bandwechsel auch entlang des Bandes (Breite) mitskaliert?
    Ja bei festem Seitenverhältnis und bei Text mit automatischer Länge (Breite folgt der Schriftgröße)."""
    return _keeps_aspect(o) or (isinstance(o, TextObject) and o.control == "AUTOLEN")


def _scaled_size(size: float, k: float) -> float:
    """Schriftgröße skaliert, auf 0,5 pt gerundet, mindestens 1 pt."""
    return max(1.0, round(size * k * 2) / 2)


def change_tape(label: Label, tape_mm: int) -> None:
    """Bandbreite wechseln (z. B. 12 <-> 24 mm) und das Layout anpassen (ändert `label` an Ort und Stelle).

    Quer zum Band (y/Höhe) wird jedes Objekt im Verhältnis der Druckbereichshöhen skaliert und in den neuen
    Druckbereich gelegt; Schriftgrößen skalieren mit demselben Faktor (auf 0,5 pt gerundet). Entlang des Bandes
    (x) bleibt alles, wo es ist, außer wo nötig: Objekte mit festem Seitenverhältnis (Bild, QR-Code, Symbol) und
    Text mit automatischer Länge werden auch breiter/schmaler; was rechts davon liegt, rückt entsprechend mit,
    was darüber hinwegreicht (z. B. ein Rahmen), wird mit verbreitert, eine feste Etikettlänge ebenso.
    """
    if tape_mm not in TAPES:
        raise ValueError(f"tape {tape_mm} mm not supported (only {tape_names()})")
    if tape_mm == label.tape_mm:
        return
    old_m, old_p = label.margin_across, label.tape_width - 2 * label.margin_across
    label.tape_mm = tape_mm
    new_m, new_p = label.margin_across, label.tape_width - 2 * label.margin_across
    k = new_p / old_p

    font_cache: dict[int, Font] = {}

    def scaled(f: Font) -> Font:
        # Läufe teilen sich oft dasselbe Font-Objekt mit obj.font: genau einmal skalieren, Teilung erhalten
        if id(f) not in font_cache:
            font_cache[id(f)] = Font(name=f.name, size=_scaled_size(f.size, k), bold=f.bold, italic=f.italic,
                                     underline=f.underline, strikeout=f.strikeout)
        return font_cache[id(f)]

    # 1) quer zum Band: Lage und Höhe, Schrift; Breitenänderung merken (Originalkoordinaten)
    orig = [(o.box.x, o.box.width) for o in label.objects]
    growth: list[tuple[int, float, float]] = []          # (Index, alte rechte Kante, Breitenänderung)
    for i, o in enumerate(label.objects):
        b = o.box
        h = min(b.height * k, new_p)
        top = new_m + (b.y - old_m) * k
        top = min(max(top, new_m), new_m + new_p - h)
        b.y, b.height = round(top, 3), round(h, 3)
        if isinstance(o, TextObject):
            o.font = scaled(o.font)
            o.runs = [Run(r.length, scaled(r.font)) for r in o.runs]
            if o.line_space:
                o.line_space = round(o.line_space * k, 3)
        if _grows_along(o):
            new_w = max(1.0, round(b.width * k, 3))
            if abs(new_w - b.width) > 1e-9:
                growth.append((i, b.x + b.width, new_w - b.width))
            b.width = new_w

    # 2) entlang des Bandes: Nachfolgende verschieben, Überspannende verbreitern
    if growth:
        for i, o in enumerate(label.objects):
            x0, w0 = orig[i]
            shift = sum(dw for j, edge, dw in growth if j != i and x0 >= edge - _EDGE_EPS)
            widen = sum(dw for j, edge, dw in growth if j != i and x0 < edge - _EDGE_EPS < x0 + w0 - _EDGE_EPS)
            o.box.x = round(x0 + shift, 3)
            if widen:
                o.box.width = round(max(1.0, o.box.width + widen), 3)
        if label.length is not None:
            label.length = round(max(label.length + sum(dw for _i, _e, dw in growth), 2 * label.margin_along + 1),
                                 3)


def tape_arg(value: str) -> int:
    """argparse `type=` for --tape: accepts 3.5 (or 4), 6, 9, 12, 18, 24."""
    import argparse
    try:
        return parse_tape(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None
