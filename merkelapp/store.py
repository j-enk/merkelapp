"""History and templates on disk: one JSON document (the editable label row) plus a PNG picture each.

    ~/.local/share/merkelapp/history/<id>.json   {"id", "time", "title", "tape", "copies", "doc"}
    ~/.local/share/merkelapp/history/<id>.png    what was printed (joined row)
    ~/.local/share/merkelapp/templates/<id>.json {"id", "title", "tape", "doc", "builtin": false}

Printing the same document again moves its entry to the top instead of adding a duplicate.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Optional

MAX_HISTORY = 500


def data_dir() -> Path:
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


def _dir(name: str) -> Path:
    d = private_data_dir() / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_id(s: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,80}", s or ""):
        raise KeyError(s)
    return s


def doc_title(doc: dict) -> str:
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
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()[:16]


# ---------------------------------------------------------------- history

def record(doc: dict, png: bytes, copies: int = 1) -> dict:
    d = _dir("history")
    digest = _digest(doc)
    now = time.time()
    for e in history(limit=50):
        if e.get("digest") == digest:
            e.update(time=now, copies=copies)
            (d / f"{e['id']}.json").write_text(json.dumps({**e, "doc": doc}, ensure_ascii=False), "utf-8")
            return e
    hid = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{int(now * 1e6) % 1000000:06d}"
    meta = {"id": hid, "time": now, "title": doc_title(doc), "tape": doc.get("tape"), "copies": copies,
            "digest": digest, "segments": len(doc.get("segments", []))}
    (d / f"{hid}.png").write_bytes(png)
    (d / f"{hid}.json").write_text(json.dumps({**meta, "doc": doc}, ensure_ascii=False), "utf-8")
    for old in history()[MAX_HISTORY:]:
        delete_history(old["id"])
    return meta


def history(search: str = "", limit: Optional[int] = None) -> list[dict]:
    d = _dir("history")
    words = search.lower().split()
    out = []
    for p in d.glob("*.json"):
        try:
            e = json.loads(p.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        e.pop("doc", None)
        if words and not all(w in e.get("title", "").lower() for w in words):
            continue
        out.append(e)
    out.sort(key=lambda e: e.get("time", 0), reverse=True)
    return out[:limit] if limit else out


def history_entry(hid: str) -> dict:
    p = _dir("history") / f"{_safe_id(hid)}.json"
    if not p.exists():
        raise KeyError(hid)
    return json.loads(p.read_text("utf-8"))


def history_png(hid: str) -> Path:
    p = _dir("history") / f"{_safe_id(hid)}.png"
    if not p.exists():
        raise KeyError(hid)
    return p


def delete_history(hid: str) -> None:
    for suf in (".json", ".png"):
        try:
            (_dir("history") / f"{_safe_id(hid)}{suf}").unlink()
        except FileNotFoundError:
            pass


# ---------------------------------------------------------------- templates

def save_template(title: str, doc: dict, png: Optional[bytes] = None) -> dict:
    d = _dir("templates")
    tid = re.sub(r"[^A-Za-z0-9_\-]+", "-", title.strip().lower()).strip("-")[:60] or "mal"
    meta = {"id": tid, "title": title.strip() or "Mal", "tape": doc.get("tape"), "builtin": False, "time": time.time()}
    (d / f"{tid}.json").write_text(json.dumps({**meta, "doc": doc}, ensure_ascii=False), "utf-8")
    if png:
        (d / f"{tid}.png").write_bytes(png)
    return meta


def templates() -> list[dict]:
    from .builtin import builtin_templates
    out = []
    for p in sorted(_dir("templates").glob("*.json")):
        try:
            e = json.loads(p.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        e.pop("doc", None)
        out.append(e)
    return out + [{k: v for k, v in t.items() if k != "doc"} for t in builtin_templates()]


def template(tid: str) -> dict:
    from .builtin import builtin_templates
    for t in builtin_templates():
        if t["id"] == tid:
            return t
    p = _dir("templates") / f"{_safe_id(tid)}.json"
    if not p.exists():
        raise KeyError(tid)
    return json.loads(p.read_text("utf-8"))


def template_png(tid: str) -> Optional[Path]:
    p = _dir("templates") / f"{_safe_id(tid)}.png"
    return p if p.exists() else None


def delete_template(tid: str) -> None:
    for suf in (".json", ".png"):
        try:
            (_dir("templates") / f"{_safe_id(tid)}{suf}").unlink()
        except FileNotFoundError:
            pass
