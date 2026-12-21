"""Fetch the icon collections and pack them for Merkelapp: merkelapp/icons/<set>.json.gz + licences.

    python tools/build_icons.py            # downloads from unpkg (npm packages)

Each packed set: {"name", "title", "licence", "version", "stroke": bool, "icons": {name: [nodes, tags]}}
nodes = [[tag, {attr: value}], ...] on a 24×24 grid (the packages' own format).
"""
import gzip
import json
import re
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "merkelapp" / "icons"
CDN = "https://unpkg.com/"
MDI, LUCIDE, TABLER = "7.4.47", "1.94.0", "3.60.0"
ATTRS = {"d", "cx", "cy", "r", "rx", "ry", "x", "y", "width", "height", "x1", "y1", "x2", "y2", "points"}


def get(path):
    with urllib.request.urlopen(CDN + path, timeout=60) as r:
        return r.read().decode()


def clean(nodes):
    return [[t, {k: v for k, v in a.items() if k in ATTRS}] for t, a in nodes]


def save(name, title, licence_text, version, stroke, icons):
    data = {"name": name, "title": title, "version": version, "stroke": stroke, "icons": icons}
    with gzip.open(OUT / f"{name}.json.gz", "wt", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    (OUT / f"LICENSE-{name}.txt").write_text(licence_text)
    print(name, len(icons))


def mdi():
    js = get(f"@mdi/js@{MDI}/mdi.js")
    camel = dict(re.findall(r'export var mdi(\w+) = "([^"]+)"', js))
    paths = {}
    meta = json.loads(get(f"@mdi/svg@{MDI}/meta.json"))
    icons = {}
    for e in meta:
        d = camel.get("".join(p[:1].upper() + p[1:] for p in e["name"].split("-")))
        if e.get("deprecated") or not d:
            continue
        paths[e["name"]] = d
        tags = [t.lower() for t in e.get("tags", [])] + [a.lower() for a in e.get("aliases", [])]
        icons[e["name"]] = [[["path", {"d": paths[e["name"]]}]], tags]
    save("mdi", "Material Design (Home Assistant)", get(f"@mdi/js@{MDI}/LICENSE"), MDI, False, icons)


def lucide():
    nodes = json.loads(get(f"lucide-static@{LUCIDE}/icon-nodes.json"))
    tags = json.loads(get(f"lucide-static@{LUCIDE}/tags.json"))
    icons = {n: [clean(v), tags.get(n, [])] for n, v in nodes.items()}
    save("lucide", "Lucide", get(f"lucide-static@{LUCIDE}/LICENSE"), LUCIDE, True, icons)


def tabler():
    meta = json.loads(get(f"@tabler/icons@{TABLER}/icons.json"))
    outline = json.loads(get(f"@tabler/icons@{TABLER}/tabler-nodes-outline.json"))
    filled = json.loads(get(f"@tabler/icons@{TABLER}/tabler-nodes-filled.json"))
    lic = get(f"@tabler/icons@{TABLER}/LICENSE")
    icons = {}
    for n, v in outline.items():
        m = meta.get(n, {})
        icons[n] = [clean(v), [str(t).lower() for t in m.get("tags", [])] + [m.get("category", "").lower()]]
    save("tabler", "Tabler", lic, TABLER, True, icons)
    icons = {}
    for n, v in filled.items():
        m = meta.get(n, {})
        icons[n] = [clean(v), [str(t).lower() for t in m.get("tags", [])] + [m.get("category", "").lower()]]
    save("tabler-filled", "Tabler fylt", lic, TABLER, False, icons)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    mdi()
    lucide()
    tabler()
