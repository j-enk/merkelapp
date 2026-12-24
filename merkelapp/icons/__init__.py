"""Icon collections (vector, 24×24): Material Design Icons (the ones Home Assistant uses, `mdi:`), Lucide and Tabler.

Packed by tools/build_icons.py. An icon is a list of SVG nodes [[tag, {attr: value}], ...]; stroke sets are drawn
with a line (stroke), the others filled.
"""
from __future__ import annotations

import gzip
import json
import re
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
SETS = ["mdi", "tabler", "lucide", "tabler-filled"]
TAGS = {"path", "circle", "rect", "line", "ellipse", "polyline", "polygon"}

# Norwegian search words -> English names/tags (the collections are tagged in English)
NO = {
    "strøm": "power flash lightning-bolt electric", "lyn": "flash lightning-bolt bolt zap", "elektrisk": "flash electric", "stikkontakt": "power-socket socket outlet", "kontakt": "power-socket plug",
    "plugg": "plug", "lys": "lightbulb light lamp", "lyspære": "lightbulb", "lampe": "lamp lightbulb", "bryter": "switch toggle",
    "nett": "network web lan ethernet", "nettverk": "network lan ethernet", "kabel": "cable cord", "ruter": "router",
    "trådløs": "wifi wireless", "server": "server", "datamaskin": "computer desktop", "pc": "desktop-tower computer",
    "skjerm": "monitor screen", "telefon": "phone cellphone", "mobil": "cellphone smartphone", "lader": "charger battery-charging",
    "batteri": "battery", "sikring": "fuse", "hjem": "home house", "hus": "home house", "dør": "door", "vindu": "window",
    "garasje": "garage", "port": "gate garage", "nøkkel": "key", "lås": "lock", "kamera": "camera cctv",
    "alarm": "alarm bell siren", "brann": "fire smoke", "røyk": "smoke", "vann": "water", "kran": "faucet",
    "varme": "heat fire thermometer radiator", "termometer": "thermometer", "temperatur": "thermometer temperature",
    "vifte": "fan", "luft": "air fan", "sol": "sun solar", "snø": "snow", "regn": "rain", "vær": "weather",
    "kjøkken": "kitchen stove fridge", "kjøleskap": "fridge", "fryser": "freezer fridge", "ovn": "stove oven",
    "komfyr": "stove", "vaskemaskin": "washing-machine", "tørketrommel": "tumble-dryer", "oppvaskmaskin": "dishwasher",
    "bad": "bathroom shower bathtub", "dusj": "shower", "toalett": "toilet", "seng": "bed", "soverom": "bed",
    "stue": "sofa", "sofa": "sofa", "tv": "television tv", "musikk": "music", "høyttaler": "speaker", "bil": "car",
    "sykkel": "bicycle bike", "verktøy": "tools tool wrench", "hammer": "hammer", "skrutrekker": "screwdriver",
    "boks": "box package archive", "eske": "box package", "kasse": "box package crate", "hylle": "shelf bookshelf",
    "mappe": "folder", "fil": "file", "dokument": "file-document document", "bok": "book", "papir": "paper file",
    "post": "mail email", "epost": "email", "brev": "mail", "kalender": "calendar", "klokke": "clock",
    "tid": "clock time", "advarsel": "alert warning", "fare": "alert hazard danger", "info": "information info",
    "hjelp": "help", "stopp": "stop", "pil": "arrow", "opp": "up", "ned": "down", "venstre": "left", "høyre": "right",
    "pluss": "plus", "minus": "minus", "hake": "check", "kryss": "close cross", "stjerne": "star", "hjerte": "heart",
    "person": "account person user", "bruker": "account user", "barn": "baby child", "hund": "dog", "katt": "cat",
    "plante": "flower plant sprout", "blomst": "flower", "tre": "tree", "mat": "food", "kaffe": "coffee",
    "glass": "glass", "flaske": "bottle", "medisin": "pill medical", "førstehjelp": "medical-bag first-aid",
    "søppel": "trash delete", "resirkuler": "recycle", "skrive": "printer pencil", "skriver": "printer",
    "lagring": "harddisk database storage", "disk": "harddisk", "minne": "memory", "usb": "usb", "hdmi": "hdmi",
    "bluetooth": "bluetooth", "antenne": "antenna", "sensor": "motion-sensor sensor", "bevegelse": "motion",
    "solcelle": "solar-panel", "elbil": "ev-station car-electric", "lading": "ev-station battery-charging",
    "skrue": "screw", "treskrue": "screw-flat-top", "bolt": "screw-lag bolt", "mutter": "nut", "spiker": "nail",
    "gjengetapp": "screw-lag", "gjenge": "screw", "bor": "drill", "drill": "drill", "sag": "saw", "tang": "pliers",
    "måler": "meter gauge", "gass": "gas", "olje": "oil", "jord": "earth ground", "rør": "pipe",
}

# shown before anything is typed: common home / workshop / UI icons
POPULAR = [
    "mdi:home", "mdi:lightbulb", "mdi:power-plug", "mdi:power-socket-eu", "mdi:flash", "mdi:wifi", "mdi:router-wireless",
    "mdi:ethernet", "mdi:server", "mdi:desktop-tower", "mdi:television", "mdi:speaker", "mdi:thermometer", "mdi:water",
    "mdi:fire", "mdi:fan", "mdi:radiator", "mdi:door", "mdi:garage", "mdi:lock", "mdi:key", "mdi:cctv", "mdi:bell",
    "mdi:alert", "mdi:information", "mdi:battery", "mdi:solar-panel", "mdi:ev-station", "mdi:washing-machine",
    "mdi:fridge", "mdi:stove", "mdi:dishwasher", "mdi:shower", "mdi:bed", "mdi:sofa", "mdi:car", "mdi:bicycle",
    "mdi:tools", "mdi:hammer-wrench", "mdi:package-variant-closed", "mdi:archive", "mdi:folder", "mdi:printer",
    "mdi:recycle", "mdi:trash-can", "mdi:leaf", "mdi:flower", "mdi:food", "mdi:coffee", "mdi:medical-bag",
    "lucide:house", "lucide:plug", "lucide:zap", "lucide:wifi", "lucide:cable", "lucide:hard-drive", "lucide:cpu",
    "lucide:box", "lucide:tag", "lucide:wrench", "lucide:triangle-exclamation-point", "lucide:circle-check", "lucide:heart", "lucide:star",
    "tabler:bulb", "tabler:plug", "tabler:bolt", "tabler:network", "tabler:device-desktop", "tabler:box", "tabler:tool",
    "tabler:alert-triangle", "tabler:arrow-right", "tabler:arrow-up", "tabler:recycle", "tabler:leaf",
]


@lru_cache(maxsize=None)
def load(name: str) -> dict:
    """A collection: {"title", "version", "stroke", "icons": {name: [nodes, tags]}}."""
    if name not in SETS:
        raise KeyError(name)
    with gzip.open(HERE / f"{name}.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def sets() -> list[dict]:
    """The collections, without their icons."""
    return [{"name": s, "title": load(s)["title"], "count": len(load(s)["icons"]), "stroke": load(s)["stroke"],
             "version": load(s)["version"]} for s in SETS]


def get(ref: str) -> dict:
    """'mdi:home' -> {ref, set, name, nodes, stroke}"""
    s, _, name = ref.partition(":")
    d = load(s)
    nodes, _tags = d["icons"][name]
    return {"ref": ref, "set": s, "name": name, "nodes": nodes, "stroke": d["stroke"]}


def _alternatives(word: str) -> list[str]:
    """The search word plus English words for it, when it is (the beginning of) a Norwegian one."""
    alts = [word]
    for no, en in NO.items():
        if no.startswith(word) if len(word) >= 3 else no == word:
            alts += en.split()
    return alts


def _score(name: str, tags: list[str], alts: list[str]) -> int:
    """How well an icon matches one search word: 0 = not at all, 100 = its exact name."""
    parts = name.split("-")
    best = 0
    for a in alts:
        if name == a:
            best = max(best, 100)
        elif name.startswith(a):
            best = max(best, 60)
        elif a in parts:
            best = max(best, 45)
        elif a in name:
            best = max(best, 25)
        elif any(t == a for t in tags):
            best = max(best, 20)
        elif any(a in t for t in tags):
            best = max(best, 6)
    return best


def search(q: str = "", only: str | None = None, limit: int = 240) -> list[dict]:
    """Icons that match every word of q, best first. An exact name (mdi:home) gives that icon alone, an empty search
    the common ones. only: name of one collection."""
    ref = q.strip().lower()
    if re.fullmatch(r"[a-z-]+:[a-z0-9-]+", ref) and ref.split(":")[0] in SETS \
            and ref.split(":")[1] in load(ref.split(":")[0])["icons"]:
        return [get(ref)]                        # an exact name such as lucide:lock
    words = [w for w in re.split(r"[\s,]+", re.sub(r"^[a-z-]+:", "", q.lower())) if w]
    chosen = [only] if only in SETS else SETS
    if not words:
        out = [get(r) for r in POPULAR if r.split(":")[0] in chosen and r.split(":")[1] in load(r.split(":")[0])["icons"]]
        if only and len(out) < limit:           # a single collection: fill up with its first icons
            seen = {o["name"] for o in out}
            out += [get(f"{only}:{n}") for n in list(load(only)["icons"])[:limit] if n not in seen]
        return out[:limit]
    groups = [_alternatives(w) for w in words]
    hits = []
    for s in chosen:
        for name, (_nodes, tags) in load(s)["icons"].items():
            total = 0
            for alts in groups:
                sc = _score(name, tags, alts)
                if not sc:
                    break
                total += sc
            else:
                hits.append((-total, SETS.index(s), len(name), s, name))
    hits.sort()
    return [get(f"{h[3]}:{h[4]}") for h in hits[:limit]]
