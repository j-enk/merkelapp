"""Which characters a font file really has (cmap), without extra libraries.

Emoji symbols are drawn with the bundled black/white Noto Emoji. A character it lacks falls back to a colour emoji
font, which turns grey and mostly disappears on the black/white print - so such symbols are not offered.
"""
from __future__ import annotations

import struct
from functools import lru_cache
from pathlib import Path

IGNORABLE = {0xFE0E, 0xFE0F, 0x200D} | set(range(0x1F3FB, 0x1F400))   # variation selectors, joiner, skin tones


def cmap_codepoints(path: str) -> set[int]:
    """All characters in the font's cmap table (formats 4 and 12, which cover every font made this century)."""
    data = Path(path).read_bytes()
    n = struct.unpack(">H", data[4:6])[0]
    tables = {data[12 + 16 * i:16 + 16 * i]: struct.unpack(">II", data[20 + 16 * i:28 + 16 * i]) for i in range(n)}
    off, _len = tables[b"cmap"]
    count = struct.unpack(">H", data[off + 2:off + 4])[0]
    out: set[int] = set()
    for i in range(count):
        _pid, _eid, sub = struct.unpack(">HHI", data[off + 4 + 8 * i:off + 12 + 8 * i])
        p = off + sub
        fmt = struct.unpack(">H", data[p:p + 2])[0]
        if fmt == 12:
            groups = struct.unpack(">I", data[p + 12:p + 16])[0]
            for g in range(groups):
                start, end, _gid = struct.unpack(">III", data[p + 16 + 12 * g:p + 28 + 12 * g])
                out.update(range(start, end + 1))
        elif fmt == 4:
            segs = struct.unpack(">H", data[p + 6:p + 8])[0] // 2
            ends = struct.unpack(f">{segs}H", data[p + 14:p + 14 + 2 * segs])
            starts = struct.unpack(f">{segs}H", data[p + 16 + 2 * segs:p + 16 + 4 * segs])
            for s, e in zip(starts, ends):
                if s != 0xFFFF:
                    out.update(range(s, e + 1))
    return out


@lru_cache(maxsize=None)
def emoji_codepoints() -> frozenset[int]:
    """The characters of the bundled Noto Emoji."""
    from .rasterize import extra_fonts
    files = [f for f in extra_fonts() if "NotoEmoji" in f]
    return frozenset(cmap_codepoints(files[0])) if files else frozenset()


def printable_symbol(char: str) -> bool:
    """Can this symbol be printed in black and white?"""
    cps = emoji_codepoints()
    return bool(cps) and all(ord(c) in cps for c in char if ord(c) not in IGNORABLE)
