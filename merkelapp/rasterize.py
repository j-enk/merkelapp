"""SVG -> black/white print image at 180 dpi, with resvg (pure library, no Qt, no Cairo).

The SVG of a label uses millimetres as user units: viewBox="0 0 <length> <tape width>". The image covers the whole
tape width (like etikettor's render), so the raster driver takes the printable band from the right rows.
"""
from __future__ import annotations

import io
import re
from functools import lru_cache
from pathlib import Path
from typing import Sequence

from PIL import Image

from .tapes import mm_to_px, tape_info

THRESHOLD = 128


class RenderError(ValueError):
    pass


@lru_cache(maxsize=1)
def bundled_fonts() -> tuple[str, ...]:
    """Fonts shipped with etikettor (monochrome Noto Emoji for symbols)."""
    import etikettor
    d = Path(etikettor.__file__).resolve().parent / "fonts"
    return tuple(str(p) for p in d.glob("*.ttf"))


def extra_fonts() -> list[str]:
    """Bundled fonts plus the fonts downloaded from Google Fonts (read each time: fonts can be added while running)."""
    from .gfonts import all_files
    return list(bundled_fonts()) + all_files()


def svg_families(svg: str) -> set[str]:
    return {f.strip().strip("'\"") for f in re.findall(r'font-family="([^"]+)"', svg)}


def system_font_files(svg: str) -> tuple[list[str], list[str]]:
    """Font files fontconfig has for the families in the SVG (all four styles), and the families it does not have.

    The files are passed to resvg, so print uses the same file as fc-match (and /api/font for the screen). A family
    that is missing (e.g. turned off in a font manager like FontBase) falls back to another font: the check says so."""
    from etikettor.render import fc_match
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
    m = re.search(r'viewBox\s*=\s*"\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)', svg)
    if not m:
        raise RenderError("SVG without viewBox")
    return float(m.group(1))


def render_svg(svg: str, tape: int, mode: str = "1") -> Image.Image:
    """The label as print image: height = whole tape at 180 dpi, width from the viewBox length (mm)."""
    import resvg_py
    info = tape_info(tape)
    length = svg_length(svg)
    w, h = mm_to_px(length), info["height_px"]
    try:
        png = resvg_py.svg_to_bytes(svg_string=svg, width=w, height=h, background="#ffffff",
                                    font_files=extra_fonts() + system_font_files(svg)[0], shape_rendering="crisp_edges")
    except ValueError as e:
        raise RenderError(f"SVG could not be rendered: {e}") from e
    img = Image.open(io.BytesIO(bytes(png)))
    bg = Image.new("RGBA", img.size, "white")
    gray = Image.alpha_composite(bg, img.convert("RGBA")).convert("L")
    if mode == "L":
        return gray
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
    buf = io.BytesIO()
    img.convert("L").save(buf, "PNG", optimize=True)
    return buf.getvalue()
