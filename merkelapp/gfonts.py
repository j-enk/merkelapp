"""Google Fonts: browse the catalogue and download a family for the labels (no API key needed).

Downloaded fonts live in <data>/fonts/<family>/ (regular, bold, italic, bold italic where the family has them).
The browser gets them through /api/font and resvg through rasterize.extra_fonts(), so screen and print match.
They are not installed system-wide.
"""
from __future__ import annotations

import json
import re
import shutil
import time
import urllib.parse
import urllib.request
from pathlib import Path

from .store import private_data_dir

CATALOG_URL = "https://fonts.google.com/metadata/fonts"
CSS_URL = "https://fonts.googleapis.com/css2?family="
UA = {"User-Agent": "Merkelapp/1 (label maker)"}      # a plain user agent gets TrueType files
STYLES = {"400": (False, False), "400i": (False, True), "700": (True, False), "700i": (True, True)}


class FontError(Exception):
    """No contact with Google Fonts, or the family is not there. The message is for the user."""


def font_dir() -> Path:
    """Where the downloaded families are kept, one folder each."""
    d = private_data_dir() / "fonts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _get(url: str, timeout: float = 30) -> bytes:
    """Fetch a URL (tests replace this function)."""
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except OSError as e:
        raise FontError(f"Fikk ikke kontakt med Google Fonts ({e}).") from e


def catalog(max_age_days: float = 7) -> list[dict]:
    """[{family, category, popularity, styles}] sorted by popularity, families with Latin letters only."""
    cache = font_dir() / "catalog.json"
    if not cache.exists() or time.time() - cache.stat().st_mtime > max_age_days * 86400:
        try:
            raw = _get(CATALOG_URL).decode()
            data = json.loads(raw[raw.index("{"):])
            out = [{"family": f["family"], "category": f.get("category", ""), "popularity": f.get("popularity", 9999),
                    "styles": sorted(s for s in f.get("fonts", {}) if s in STYLES)}
                   for f in data["familyMetadataList"] if "latin" in f.get("subsets", [])]
            out = [f for f in out if f["styles"]]
            out.sort(key=lambda f: f["popularity"])
            cache.write_text(json.dumps(out))
        except (FontError, ValueError, KeyError, TypeError) as e:       # no contact, or the answer looks different now
            if not cache.exists():
                raise e if isinstance(e, FontError) else FontError("Google Fonts svarte med noe uventet.") from e
    return json.loads(cache.read_text())


def _slug(family: str) -> str:
    """Folder name of a family."""
    return re.sub(r"[^A-Za-z0-9]+", "-", family).strip("-")


def installed() -> dict[str, dict]:
    """family -> {"files": {style: path}, "category": ...}"""
    out = {}
    for meta in font_dir().glob("*/font.json"):
        try:
            m = json.loads(meta.read_text())
            m["files"] = {s: str(meta.parent / f) for s, f in m["files"].items() if (meta.parent / f).exists()}
            if m["files"]:
                out[m["family"]] = m
        except (OSError, ValueError, KeyError):
            continue
    return out


def install(family: str) -> dict:
    """Download a family from the catalogue (only names listed there). It appears in one step: the files are collected
    in a .tmp folder that is renamed at the end."""
    entry = next((f for f in catalog() if f["family"] == family), None)
    if not entry:
        raise FontError(f"Fant ikke «{family}» hos Google Fonts.")
    styles = entry["styles"]
    spec = ";".join(f"{1 if s.endswith('i') else 0},{s[:3]}" for s in sorted(styles, key=lambda s: (s.endswith("i"), s)))
    css = _get(CSS_URL + urllib.parse.quote_plus(family) + ":ital,wght@" + spec).decode()
    target = font_dir() / _slug(family)
    tmp = target.with_name(target.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    files = {}
    for block in re.findall(r"@font-face\s*{([^}]*)}", css):
        style = re.search(r"font-style:\s*(\w+)", block).group(1)
        weight = re.search(r"font-weight:\s*(\d+)", block).group(1)
        url = re.search(r"url\((https://[^)]+\.ttf)\)", block)
        key = weight + ("i" if style == "italic" else "")
        if not url or key not in STYLES:
            continue
        name = f"{_slug(family)}-{key}.ttf"
        (tmp / name).write_bytes(_get(url.group(1)))
        files[key] = name
    if not files:
        shutil.rmtree(tmp, ignore_errors=True)
        raise FontError(f"Google Fonts ga ingen fontfiler for «{family}».")
    (tmp / "font.json").write_text(json.dumps({"family": family, "category": entry["category"], "files": files}))
    shutil.rmtree(target, ignore_errors=True)
    tmp.rename(target)
    return installed()[family]


def remove(family: str) -> None:
    """Delete a downloaded family. Nothing happens when it is not there."""
    m = installed().get(family)
    if m:
        shutil.rmtree(Path(next(iter(m["files"].values()))).parent, ignore_errors=True)


def font_file(family: str, bold: bool, italic: bool) -> str | None:
    """The file for a style, or the closest one the family has. None when the family is not downloaded."""
    m = installed().get(family)
    if not m:
        return None
    files = m["files"]
    want = ("700" if bold else "400") + ("i" if italic else "")
    for key in (want, ("700" if bold else "400"), "400" + ("i" if italic else ""), "400", *files):
        if key in files:
            return files[key]
    return None


def all_files() -> list[str]:
    """Every downloaded font file (for resvg)."""
    return [p for m in installed().values() for p in m["files"].values()]
