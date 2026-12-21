# Part of Merkelapp, GPL-3.0-or-later. Taken from Etikettor (https://github.com/dajuly20/etikettor,
# Copyright Julian Wiche and contributors, GPL-3) and trimmed for Merkelapp: font lookup (fc_match) and the font list.
"""Fonts via fontconfig: any installed font can be printed, since text is drawn into the label image here."""
from __future__ import annotations

import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Optional

FONT_ALIASES = {"helsinki": "Liberation Sans", "": "Liberation Sans"}


def _fc_escape(name: str) -> str:
    return "".join("\\" + c if c in "\\-:," else c for c in name)


@lru_cache(maxsize=512)
def fc_match(name: str, bold: bool = False, italic: bool = False) -> Optional[tuple[str, str, str]]:
    """Any installed font via fontconfig (like the rest of the desktop, incl. ~/.local/share/fonts):
    (file, family, style) or None when fontconfig is not available. Text is always drawn here into the label
    image, so every font fontconfig knows can be printed - the printer and its driver never see fonts."""
    fam = FONT_ALIASES.get((name or "").strip().lower(), (name or "").strip())
    pattern = f"{_fc_escape(fam)}:weight={'bold' if bold else 'regular'}:slant={'italic' if italic else 'roman'}"
    try:
        r = subprocess.run(["fc-match", "-f", "%{file}\t%{family}\t%{style}", pattern],
                           capture_output=True, text=True, timeout=5)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    parts = r.stdout.split("\t")
    if r.returncode or len(parts) < 3 or not Path(parts[0]).exists():
        return None
    found = parts[0], parts[1].split(",")[0], parts[2].split(",")[0]
    if fam and fam.lower() != "liberation sans" and found[1] == _fc_default_family() \
            and found[1].lower() != fam.lower():
        # unknown font: fontconfig's generic fallback -> keep Etikettor's default (Liberation Sans) as before
        return fc_match("Liberation Sans", bold, italic)
    return found


@lru_cache(maxsize=1)
def _fc_default_family() -> str:
    """Family fontconfig falls back to for a name it does not know."""
    try:
        r = subprocess.run(["fc-match", "-f", "%{family}", "etikettor-no-such-font"], capture_output=True,
                           text=True, timeout=5)
        return r.stdout.split(",")[0]
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return ""



@lru_cache(maxsize=1)
def system_font_families() -> tuple[str, ...]:
    """Installed font families for the font list (fc-list), without the many script-specific Noto variants."""
    try:
        r = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True, timeout=10)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return ()
    import re
    skip = re.compile(r"^Noto (Sans|Serif|Kufi|Naskh|Nastaliq|Rashi|Looped|Music|Traditional|Znamenny)\b(?! *(Mono|Display)?$)"
                      r"|Emoji|^Droid Sans Fallback$|^Standard Symbols")
    fams = {ln.split(",")[0].strip() for ln in r.stdout.splitlines() if ln.strip()}
    return tuple(sorted((f for f in fams if not skip.search(f)), key=str.lower))

