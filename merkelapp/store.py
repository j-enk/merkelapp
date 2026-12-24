"""History and templates on disk: one JSON document (the editable label row) plus a PNG picture each.

    ~/.local/share/merkelapp/history/<id>.json   {"id", "time", "title", "tape", "copies", "doc"}
    ~/.local/share/merkelapp/history/<id>.png    what was printed (joined row)
    ~/.local/share/merkelapp/templates/<id>.json {"id", "title", "tape", "doc", "builtin": false}

Printing the same document again moves its entry to the top instead of adding a duplicate.

Files are written beside the old one and then renamed over it, so a power cut (a Raspberry Pi that is unplugged) leaves
either the old or the new file, never half of one. A file that cannot be read is skipped.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import os
import re
import time
from pathlib import Path
from typing import Optional

MAX_HISTORY = 500


def data_dir() -> Path:
    """$MERKELAPP_DATA, else merkelapp/ in the user's XDG data folder. Not created here."""
    base = os.environ.get("MERKELAPP_DATA") or os.path.join(
        os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"), "merkelapp")
    return Path(base)


def private_data_dir() -> Path:
    """The data folder, readable by this user only (history can hold WiFi passwords, and the token lives here)."""
    d = data_dir()
    d.mkdir(parents=True, exist_ok=True)
    try:
        d.chmod(0o700)
    except OSError:                 # e.g. a mounted folder owned by someone else
        pass
    return d


def _write_json(path: Path, data: dict) -> None:
    """Replace `path` in one step."""
    tmp = path.with_name(path.name + ".tmp")            # not *.json: a left-over is never read as an entry
    tmp.touch(mode=0o600)
    tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    os.replace(tmp, path)


def _read_json(path: Path) -> Optional[dict]:
    """The content of an entry with a document, or None when the file is damaged or gone."""
    try:
        e = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    ok = isinstance(e, dict) and "id" in e and isinstance(e.get("doc"), dict) and e["doc"].get("segments") is not None
    return e if ok else None


def _dir(name: str) -> Path:
    """A folder inside the data folder, created when needed."""
    d = private_data_dir() / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_id(s: str) -> str:
    """The id itself, or KeyError when it could be a path (ids come from the network)."""
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,80}", s or ""):
        raise KeyError(s)
    return s


def doc_title(doc: dict) -> str:
    """Title in the history: all text on the row, else the content of its codes."""
    parts = []
    for seg in doc.get("segments", []):
        for it in seg.get("items", []):
            v = (it.get("text") or it.get("data") or it.get("char") or "").strip()
            if v and it.get("type") in ("text", "symbol"):
                parts.append(" ".join(v.split()))
    if not parts:
        for seg in doc.get("segments", []):
            parts += [it.get("data", "") for it in seg.get("items", []) if it.get("data")]
    return " · ".join(parts)[:120] or "(etikett)"


def _digest(doc: dict) -> str:
    """Same value = same document (used to find a label that is printed again)."""
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()[:16]


# ---------------------------------------------------------------- history

def record(doc: dict, png: bytes, copies: int = 1) -> dict:
    """Add a printed document to the history and drop the oldest entries above MAX_HISTORY. Returns the entry
    without the document."""
    d = _dir("history")
    digest = _digest(doc)
    now = time.time()
    for e in history(limit=50):
        if e.get("digest") == digest:
            e.update(time=now, copies=copies)
            _write_json(d / f"{e['id']}.json", {**e, "doc": doc})
            return e
    hid = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{int(now * 1e6) % 1000000:06d}"
    meta = {"id": hid, "time": now, "title": doc_title(doc), "tape": doc.get("tape"), "copies": copies,
            "digest": digest, "segments": len(doc.get("segments", []))}
    (d / f"{hid}.png").write_bytes(png)
    _write_json(d / f"{hid}.json", {**meta, "doc": doc})
    for old in history()[MAX_HISTORY:]:
        delete_history(old["id"])
    return meta


_meta_cache: dict[str, tuple[tuple[int, int], Optional[dict]]] = {}      # path -> ((mtime, size), entry without doc)


def _meta(path: Path) -> Optional[dict]:
    """An entry without its document. Cached: the search asks for all entries at every key press, and a document with
    pictures is large."""
    try:
        st = path.stat()
    except OSError:
        return None
    stamp, key = (st.st_mtime_ns, st.st_size), str(path)
    hit = _meta_cache.get(key)
    if hit is None or hit[0] != stamp:
        e = _read_json(path)
        hit = _meta_cache[key] = (stamp, e and {k: v for k, v in e.items() if k != "doc"})
    return hit[1] and dict(hit[1])


def history(search: str = "", limit: Optional[int] = None) -> list[dict]:
    """Entries without their documents, newest first. Every word of `search` must be in the title."""
    d = _dir("history")
    words = search.lower().split()
    out = []
    for p in d.glob("*.json"):
        e = _meta(p)
        if e is None:
            continue
        if words and not all(w in e.get("title", "").lower() for w in words):
            continue
        out.append(e)
    out.sort(key=lambda e: e.get("time", 0), reverse=True)
    return out[:limit] if limit else out


def history_entry(hid: str) -> dict:
    """One entry with its document. KeyError when there is none."""
    p = _dir("history") / f"{_safe_id(hid)}.json"
    if not p.exists():
        raise KeyError(hid)
    return json.loads(p.read_text("utf-8"))


def history_png(hid: str) -> Path:
    """Path of the picture of an entry. KeyError when there is none."""
    p = _dir("history") / f"{_safe_id(hid)}.png"
    if not p.exists():
        raise KeyError(hid)
    return p


def delete_history(hid: str) -> None:
    """Delete an entry and its picture. Nothing happens when it is gone already."""
    _meta_cache.pop(str(_dir("history") / f"{_safe_id(hid)}.json"), None)
    for suf in (".json", ".png"):
        try:
            (_dir("history") / f"{_safe_id(hid)}{suf}").unlink()
        except FileNotFoundError:
            pass


# ---------------------------------------------------------------- templates

def _template_id(title: str) -> str:
    """File name for a template. The same title gives the same id (saving again replaces the template); different
    titles never share one, although "Bær" and "Bør" both become "b-r"."""
    from .builtin import builtin_templates
    base = re.sub(r"[^a-z0-9_\-]+", "-", title.lower()).strip("-")[:60] or "mal"
    taken = {t["id"] for t in builtin_templates()}
    for n in itertools.count(1):
        tid = base if n == 1 else f"{base}-{n}"
        path = _dir("templates") / f"{tid}.json"
        if tid not in taken and (not path.exists() or (_read_json(path) or {}).get("title", title) == title):
            return tid


def save_template(title: str, doc: dict) -> dict:
    """Save a label as template; one with the same title is replaced. Returns the entry without the document."""
    title = title.strip() or "Mal"
    meta = {"id": _template_id(title), "title": title, "tape": doc.get("tape"), "builtin": False, "time": time.time()}
    _write_json(_dir("templates") / f"{meta['id']}.json", {**meta, "doc": doc})
    return meta


def templates() -> list[dict]:
    """The user's own templates, then the built-in ones, with their documents."""
    from .builtin import builtin_templates
    own = [_read_json(p) for p in sorted(_dir("templates").glob("*.json"))]
    return [e for e in own if e] + builtin_templates()


def template(tid: str) -> dict:
    """One template with its document. KeyError when there is none."""
    from .builtin import builtin_templates
    for t in builtin_templates():
        if t["id"] == tid:
            return t
    p = _dir("templates") / f"{_safe_id(tid)}.json"
    if not p.exists():
        raise KeyError(tid)
    return json.loads(p.read_text("utf-8"))


def delete_template(tid: str) -> None:
    """Delete one of the user's templates. The built-in ones are not files and stay."""
    (_dir("templates") / f"{_safe_id(tid)}.json").unlink(missing_ok=True)
