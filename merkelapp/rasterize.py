"""SVG -> black/white print image at 180 dpi, with resvg (pure library, no Qt, no Cairo).

The SVG of a label uses millimetres as user units: viewBox="0 0 <length> <tape width>". The image covers the whole
tape width, so the raster driver takes the printable band from the right rows.
"""
from __future__ import annotations

import base64
import binascii
import io
import re
from functools import lru_cache
from pathlib import Path
from typing import Sequence
from xml.etree import ElementTree as ET

from PIL import Image

from .tapes import mm_to_px, tape_info

THRESHOLD = 128
MAX_LENGTH = 2000.0             # mm, one label (the app allows 1000 as fixed length)
MAX_ROW = 10000.0               # mm, all labels of a print job
MAX_SEGMENTS = 500
MAX_IMAGE_PIXELS = 25_000_000   # a picture inside a label


class RenderError(ValueError):
    """The SVG is refused or cannot be drawn."""


@lru_cache(maxsize=1)
def bundled_fonts() -> tuple[str, ...]:
    """Fonts shipped with Merkelapp (monochrome Noto Emoji for symbols)."""
    d = Path(__file__).resolve().parent / "fonts"
    return tuple(str(p) for p in d.glob("*.ttf"))


def extra_fonts() -> list[str]:
    """Bundled fonts plus the fonts downloaded from Google Fonts (read each time: fonts can be added while running)."""
    from .gfonts import all_files
    return list(bundled_fonts()) + all_files()


def svg_families(svg: str) -> set[str]:
    """The font families named in the SVG."""
    return {f.strip().strip("'\"") for f in re.findall(r'font-family="([^"]+)"', svg)}


def system_font_files(svg: str) -> tuple[list[str], list[str]]:
    """Font files fontconfig has for the families in the SVG (all four styles), and the families it does not have.

    The files are passed to resvg, so print uses the same file as fc-match (and /api/font for the screen). A family
    that is missing (e.g. turned off in a font manager like FontBase) falls back to another font: the check says so."""
    from .ptouch.fonts import fc_match
    from . import gfonts
    files, missing = [], []
    bundled = {Path(f).stem.lower() for f in bundled_fonts()}
    for fam in sorted(svg_families(svg)):
        if gfonts.font_file(fam, False, False) or any(b.startswith(fam.replace(" ", "").lower()) for b in bundled):
            continue
        found = False
        for bold in (False, True):
            for italic in (False, True):
                m = fc_match(fam, bold, italic)
                if m and m[1].lower() == fam.lower():
                    found = True
                    if m[0] not in files:
                        files.append(m[0])
        if not found:
            missing.append(fam)
    return files, missing


def svg_length(svg: str) -> float:
    """Length of the label in mm, from the viewBox. RenderError above MAX_LENGTH: the image would fill the memory."""
    m = re.search(r'viewBox\s*=\s*"\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)', svg)
    if not m:
        raise RenderError("SVG without viewBox")
    length = float(m.group(1))
    if length > MAX_LENGTH:
        raise RenderError(f"Etiketten er for lang ({length:.0f} mm, høyst {MAX_LENGTH:.0f} mm).")
    return length


def check_svg(svg: str) -> None:
    """Refuse SVG that points outside itself: resvg would read picture files from this computer's disk.

    Allowed links are #ids in the same SVG and pictures embedded as base64 (PNG, JPEG, GIF, WebP). A DOCTYPE is
    refused because entities could hide a link from this check."""
    if "<!DOCTYPE" in svg.upper():
        raise RenderError("SVG with DOCTYPE is not allowed")
    try:
        root = ET.fromstring(svg)
    except (ET.ParseError, ValueError) as e:
        raise RenderError(f"SVG could not be read: {e}") from e
    for el in root.iter():
        for name, value in el.attrib.items():
            if name.rsplit("}", 1)[-1].lower() == "href" and not value.startswith("#"):
                _check_embedded_image(value)


def _check_embedded_image(href: str) -> None:
    """RenderError unless href is a picture in base64 with a sane number of pixels."""
    m = re.match(r"data:image/(png|jpeg|gif|webp);base64,", href)
    if not m:
        raise RenderError("Bilder må ligge inne i etiketten (PNG, JPEG, GIF eller WebP).")
    try:
        with Image.open(io.BytesIO(base64.b64decode(href[m.end():])),
                        formats=("PNG", "JPEG", "GIF", "WEBP")) as img:         # reads the header only
            w, h = img.size
    except (binascii.Error, OSError, ValueError, Image.DecompressionBombError) as e:
        raise RenderError("Bildet kan ikke leses.") from e
    if w * h > MAX_IMAGE_PIXELS:
        raise RenderError("Bildet er for stort.")


def render_svg(svg: str, tape: int) -> Image.Image:
    """The label as print image: height = whole tape at 180 dpi, width from the viewBox length (mm)."""
    import resvg_py
    info = tape_info(tape)
    length = svg_length(svg)
    check_svg(svg)
    w, h = mm_to_px(length), info["height_px"]
    try:
        png = resvg_py.svg_to_bytes(svg_string=svg, width=w, height=h, background="#ffffff",
                                    font_files=extra_fonts() + system_font_files(svg)[0], shape_rendering="crisp_edges")
    except ValueError as e:
        raise RenderError(f"SVG could not be rendered: {e}") from e
    img = Image.open(io.BytesIO(bytes(png)))
    bg = Image.new("RGBA", img.size, "white")
    gray = Image.alpha_composite(bg, img.convert("RGBA")).convert("L")
    return gray.point(lambda v: 255 if v >= THRESHOLD else 0).convert("1")


def join(images: Sequence[Image.Image]) -> Image.Image:
    """Images one after the other along the tape (labels that are not cut apart)."""
    if len(images) == 1:
        return images[0]
    w = sum(i.width for i in images)
    out = Image.new("1", (w, images[0].height), 1)
    x = 0
    for i in images:
        out.paste(i, (x, 0))
        x += i.width
    return out


def pieces(svgs: Sequence[str], cuts: Sequence[bool], tape: int) -> list[Image.Image]:
    """Printed pieces of a row: segments between two cuts joined. cuts[i] = cut between segment i and i+1."""
    if not svgs:
        raise RenderError("Nothing to print")
    if len(svgs) > MAX_SEGMENTS or sum(svg_length(s) for s in svgs) > MAX_ROW:
        raise RenderError(f"For mye i én jobb (høyst {MAX_SEGMENTS} etiketter og {MAX_ROW / 1000:.0f} meter).")
    imgs = [render_svg(s, tape) for s in svgs]
    out, group = [], [imgs[0]]
    for i in range(1, len(imgs)):
        if i - 1 < len(cuts) and not cuts[i - 1]:
            group.append(imgs[i])
        else:
            out.append(join(group))
            group = [imgs[i]]
    out.append(join(group))
    return out


def png_bytes(img: Image.Image) -> bytes:
    """The print image as PNG file."""
    buf = io.BytesIO()
    img.convert("L").save(buf, "PNG", optimize=True)
    return buf.getvalue()
