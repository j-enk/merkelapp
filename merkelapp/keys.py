"""Keys for programs (the command line on another computer, Claude via MCP), and the rules the user wrote for Claude.

    ~/.local/share/merkelapp/keys.json   {"rules": str, "keys": [{"id", "name", "print", "created", "hash"}]}

A key is not the token of the web app: it opens only the paths in access.KEY_PATHS, says whether it may print, and can be
deleted without signing out any browser. Only its hash is stored, so it is shown once.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import time
from typing import Optional

from . import store

RULES = ("Mål skrives med ×, for eksempel 4×30.\n"
         "Det viktigste (mål eller navn) står på første linje, forklaringen på andre.\n"
         "Bruk en mal når en passer.")
MAX_KEYS = 50
_lock = threading.Lock()


def _hash(key: str) -> str:
    # the keys are long and random: a slow password hash would add nothing
    return hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()


def _load() -> dict:
    try:
        d = json.loads((store.data_dir() / "keys.json").read_text("utf-8"))
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    return {"rules": d.get("rules", RULES), "keys": d.get("keys", [])}


def _save(d: dict) -> None:
    store._write_json(store.private_data_dir() / "keys.json", d)


def _public(k: dict) -> dict:
    return {n: v for n, v in k.items() if n != "hash"}


def listing() -> dict:
    """{"rules", "keys"} for the app, without the hashes."""
    d = _load()
    return {**d, "keys": [_public(k) for k in d["keys"]]}


def rules() -> str:
    """The user's own rules for labels, for Claude to follow."""
    return _load()["rules"]


def set_rules(text: str) -> None:
    with _lock:
        _save({**_load(), "rules": text.strip()[:4000]})


def create(name: str, may_print: bool) -> dict:
    """A new key. The only time "key" is part of the answer."""
    key = "mk_" + secrets.token_urlsafe(24)
    entry = {"id": secrets.token_hex(4), "name": name.strip()[:60] or "Nøkkel", "print": bool(may_print), "created": time.time()}
    with _lock:
        d = _load()
        if len(d["keys"]) >= MAX_KEYS:
            raise ValueError("Det er for mange nøkler. Slett noen først.")
        d["keys"].append({**entry, "hash": _hash(key)})
        _save(d)
    return {**entry, "key": key}


def set_print(kid: str, may_print: bool) -> dict:
    """Allow or forbid printing. KeyError when there is no such key."""
    with _lock:
        d = _load()
        for k in d["keys"]:
            if k["id"] == kid:
                k["print"] = bool(may_print)
                _save(d)
                return _public(k)
    raise KeyError(kid)


def delete(kid: str) -> None:
    with _lock:
        d = _load()
        d["keys"] = [k for k in d["keys"] if k["id"] != kid]
        _save(d)


def find(key: str) -> Optional[dict]:
    """The entry of a key, or None. Read from disk every time: a deleted key stops working at once."""
    h, found = _hash(key), None
    for k in _load()["keys"]:
        if hmac.compare_digest(str(k.get("hash", "")), h):
            found = _public(k)
    return found
