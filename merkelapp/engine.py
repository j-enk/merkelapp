"""Labels without a browser: runs the web app's own layout code (web/js/doc.js and bulk.js) in a small JavaScript engine.

The command line, the API and the MCP server make labels here. There is one layout engine, so a label comes out the same
as when it is made in the app. What doc.js needs from a browser is provided here: text widths (HarfBuzz, which browsers
use too) and the modules of the codes (barcodes.py, the same ones the app gets from /api/barcode).

Every call gets a fresh engine: it takes some milliseconds to start, holds no state, and may be used from any thread.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import barcodes, gfonts, rasterize
from .tapes import all_tapes

HERE = Path(__file__).resolve().parent
MEMORY = 256 * 1024 * 1024

# the parts of a browser that doc.js touches
BROWSER = """
var setTimeout = () => 0;
var FontFace = class { load() { return Promise.resolve(this); } };
var document = {
  fonts: { add() {} },
  createElement: () => ({ getContext: () => ({
    font: '',
    measureText(text) {
      const [, italic, weight, family] = /^(italic )?(\\d+) 100px "(.*)"$/.exec(this.font);
      return { width: pyWidth(text, family, weight === '700', !!italic) };
    } }) }),
};
var fetch = url => { const r = JSON.parse(pyCode(url)); return Promise.resolve({ ok: r.ok, json: () => Promise.resolve(r.body) }); };
"""


# ---------------------------------------------------------------- what the browser would have done

def font_path(family: str, bold: bool, italic: bool) -> str | None:
    """The file the app would get from /api/font."""
    from .ptouch.fonts import fc_match
    if f := gfonts.font_file(family, bold, italic):
        return f
    if family == "Noto Emoji":
        return next((f for f in rasterize.bundled_fonts() if "NotoEmoji" in f), None)
    m = fc_match(family, bold, italic)
    return m[0] if m else None


@lru_cache(maxsize=32)
def _font(path: str):
    """(HarfBuzz font, units per em)"""
    import uharfbuzz as hb
    face = hb.Face(hb.Blob.from_file_path(path))
    return hb.Font(face), face.upem


def _shape(font, text: str) -> list[tuple[int, int]]:
    """(glyph number, advance) of the shaped text. Glyph 0 = the font lacks the character."""
    import uharfbuzz as hb
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(font, buf)
    return [(i.codepoint, p.x_advance) for i, p in zip(buf.glyph_infos, buf.glyph_positions)]


def text_width(text: str, family: str, bold: bool = False, italic: bool = False) -> float:
    """Width at 100 px, like measureText in the browser. Browsers shape word by word: there is no kerning across a space."""
    path = font_path(family, bold, italic)
    if path is None:
        return len(text) * 55.0
    total = 0.0
    for part in re.findall(r" |[^ ]+", text):
        font, upem = _font(path)
        glyphs = _shape(font, part)
        if any(g == 0 for g, _ in glyphs) and (other := font_path("DejaVu Sans", bold, italic)):
            font, upem = _font(other)                   # about what the fallback font of the browser takes
            glyphs = _shape(font, part)
        total += sum(a for _, a in glyphs) / upem * 100
    return total


def _code(url: str) -> str:
    """The answer of GET /api/barcode."""
    q = parse_qs(urlsplit(url).query, keep_blank_values=True)
    try:
        body = (barcodes.qr if q["kind"][0] == "qr" else barcodes.code128)(q["data"][0])
        return json.dumps({"ok": True, "body": body})
    except ValueError as e:
        return json.dumps({"ok": False, "body": {"detail": str(e)}})


# ---------------------------------------------------------------- the engine

def _module(name: str, path: Path) -> str:
    """An ES module as `const <name> = {...}`: the engine is used without a module loader."""
    src = path.read_text("utf-8")
    names = re.findall(r"^export (?:async )?(?:const|let|function) (\w+)", src, re.M)
    src = re.sub(r"^import .*$", "", re.sub(r"^export ", "", src, flags=re.M), flags=re.M)
    getters = ", ".join(f"get {n}() {{ return {n}; }}" for n in names)       # getters: TAPES is set later
    return f"const {name} = (() => {{\n{src}\nreturn {{ {getters} }};\n}})();\n"


@lru_cache(maxsize=1)
def _source() -> str:
    js = HERE / "web" / "js"
    return BROWSER + _module("D", js / "doc.js") + _module("B", js / "bulk.js") + (HERE / "engine.js").read_text("utf-8")


def _start():
    """A new engine with the app's code loaded."""
    import quickjs
    ctx = quickjs.Context()
    ctx.set_memory_limit(MEMORY)
    ctx.add_callable("pyWidth", text_width)
    ctx.add_callable("pyCode", _code)
    ctx.eval(_source())
    return ctx


def make(tape: int, labels: list[dict], base: dict | None = None, base_tape: int | None = None) -> dict:
    """Make labels.

    labels: one dict per label. Without `base`: {"text", "qr", "barcode", "icon": {ref, nodes, stroke}}, all optional.
    base: a label (segment) to copy, made for base_tape. When it has fields such as {navn}, "values" fills them in
    (names in lower case), else "text" replaces its first text. "icon" replaces its icon.

    Returns {"doc", "labels": [{"svg", "items", "length"}], "codeError", "tooLong"}; svg and items are what
    rasterize.pieces and checks.check_segment take."""
    ctx = _start()
    ctx.get("begin")(json.dumps({"tapes": all_tapes(), "tape": tape, "labels": labels, "base": base,
                                 "baseTape": base_tape or tape}))
    while ctx.execute_pending_job():                    # the codes arrive
        pass
    return json.loads(ctx.get("draw")())


def fields(segments: list[dict]) -> list[list[str]]:
    """The names of the fields in each label, in reading order and lower case."""
    return json.loads(_start().get("fields")(json.dumps(segments)))
