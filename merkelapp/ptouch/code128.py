# Part of Merkelapp, GPL-3.0-or-later. Taken from Etikettor (https://github.com/dajuly20/etikettor,
# Copyright Julian Wiche and contributors, GPL-3) and trimmed for Merkelapp: Code 128 encoding.
"""Code 128 (sets B and C) as module widths."""
from __future__ import annotations

# Balken/Lücken-Breiten (Module) der Werte 0..105 (103/104/105 = Start A/B/C), 106 = Stopp (7 Elemente).
# Jedes Zeichen: 3 Balken + 3 Lücken = 11 Module, beginnt mit Balken.
CODE128_PATTERNS = (
    "212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 "
    "221312 231212 112232 122132 122231 113222 123122 123221 223211 221132 "
    "221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 "
    "212123 212321 232121 111323 131123 131321 112313 132113 132311 211313 "
    "231113 231311 112133 112331 132131 113123 113321 133121 313121 211331 "
    "231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 "
    "314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 "
    "112412 122114 122411 142112 142211 241211 221114 413111 241112 134111 "
    "111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 "
    "214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 "
    "114131 311141 411131 211412 211214 211232 2331112"
).split()
C128_START_B, C128_START_C, C128_CODE_B, C128_CODE_C, C128_STOP = 104, 105, 100, 99, 106


def _digit_run(data: str, i: int) -> int:
    n = 0
    while i + n < len(data) and data[i + n].isdigit() and data[i + n].isascii():
        n += 1
    return n


def code128_values(data: str) -> list[int]:
    """Symbolwerte inkl. Start, Prüfzeichen und Stopp. Zeichensatz B für ASCII 32..127, C für Ziffernpaare
    (Ziffernfolgen ab 4 am Anfang/Ende bzw. ab 6 in der Mitte). Andere Zeichen -> ValueError."""
    for ch in data:
        if not 32 <= ord(ch) <= 127:
            raise ValueError(_("Code 128: character {char!r} cannot be encoded (ASCII 32..127 only)").format(char=ch))
    if not data:
        raise ValueError(_("Code 128: empty data"))
    vals: list[int] = []
    i = 0
    run = _digit_run(data, 0)
    cset = "C" if (run >= 4 or (run == len(data) and run % 2 == 0)) else "B"
    vals.append(C128_START_C if cset == "C" else C128_START_B)
    while i < len(data):
        if cset == "C":
            run = _digit_run(data, i)
            if run >= 2:
                vals.append(int(data[i:i + 2]))
                i += 2
                continue
            vals.append(C128_CODE_B)
            cset = "B"
            continue
        run = _digit_run(data, i)
        at_end = i + run == len(data)
        if run >= 6 or (at_end and run >= 4):
            if run % 2:                    # ungerade: eine Ziffer noch in B
                vals.append(ord(data[i]) - 32)
                i += 1
            vals.append(C128_CODE_C)
            cset = "C"
            continue
        vals.append(ord(data[i]) - 32)
        i += 1
    check = vals[0] + sum(v * k for k, v in enumerate(vals[1:], start=1))
    vals.append(check % 103)
    vals.append(C128_STOP)
    return vals


def code128_modules(data: str, quiet: int = 10) -> list[int]:
    """0/1-Liste der Module (1 = Balken) inkl. Ruhezone `quiet` Module links und rechts."""
    mods = [0] * quiet
    for v in code128_values(data):
        bar = 1
        for wch in CODE128_PATTERNS[v]:
            mods += [bar] * int(wch)
            bar ^= 1
    mods += [0] * quiet
    return mods


