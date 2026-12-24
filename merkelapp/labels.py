"""Labels for programs: make, look at, print. Used by the API (server.py), and through it by the command line and Claude.

Making and printing are two steps. make() keeps the finished labels as a draft with a random id, and only a draft can be
printed: what comes out is exactly what the picture showed. A draft is printed once unless it is asked for again, because
a program that got no answer tends to try once more. Drafts are kept in memory: they are gone when the server restarts.
"""
from __future__ import annotations

import logging
import secrets
import threading
from collections import OrderedDict
from typing import Optional

from PIL import Image

from . import checks, engine, icons, rasterize, store
from .printer import PrinterService
from .tapes import tape_info

log = logging.getLogger("merkelapp")
MAX_LABELS = 100            # in one draft
MAX_PRINT = 100             # labels in one print job from a program: a misunderstanding must not empty the cassette
MAX_TEXT = 500
MAX_DRAFTS = 20
KINDS = ("text", "qr", "barcode", "icon", "values")


class LabelError(ValueError):
    """Something the user (or Claude) can correct. The message is in Norwegian."""


# ---------------------------------------------------------------- templates

def template_list() -> list[dict]:
    """The templates and their fields, without documents."""
    all_ = [t for t in store.templates() if t["doc"]["segments"]]
    names = engine.fields([t["doc"]["segments"][0] for t in all_])
    return [{"id": t["id"], "title": t["title"], "tape": t["tape"], "builtin": t["builtin"], "fields": f}
            for t, f in zip(all_, names)]


def find_template(name: str) -> dict:
    """By id, title, or the start of a title when only one fits. LabelError when there is none."""
    key, all_ = name.strip().lower(), store.templates()
    for test in (lambda t: t["id"].lower() == key, lambda t: t["title"].lower() == key):
        if hit := next((t for t in all_ if test(t)), None):
            return hit
    hits = [t for t in all_ if key and t["title"].lower().startswith(key)]
    if len(hits) == 1:
        return hits[0]
    raise LabelError(f"Fant ikke malen «{name}». Malene er: {', '.join(t['title'] for t in all_)}.")


def _icon(ref: str) -> dict:
    """An icon by name (mdi:lock), or the best match for a word."""
    hits = icons.search(ref, limit=1) if ref.strip() else []
    if not hits:
        raise LabelError(f"Fant ikke noe ikon for «{ref}».")
    return {k: hits[0][k] for k in ("ref", "nodes", "stroke")}


# ---------------------------------------------------------------- making

def _clean(label, fields: Optional[list[str]]) -> dict:
    """One label of the request, checked. fields: those of the template, None = no template."""
    if not isinstance(label, dict):
        raise LabelError("Hver etikett må være et objekt med for eksempel «text».")
    if unknown := set(label) - set(KINDS):
        raise LabelError(f"Ukjent innhold på etiketten: {', '.join(sorted(unknown))}. Bruk {', '.join(KINDS)}.")
    out = {}
    for k in ("text", "qr", "barcode", "icon"):
        v = label.get(k)
        if v in (None, ""):
            continue
        if not isinstance(v, (str, int, float)) or len(str(v)) > MAX_TEXT:
            raise LabelError(f"«{k}» må være tekst på høyst {MAX_TEXT} tegn.")
        out[k] = str(v).replace("\r\n", "\n")
    values = label.get("values") or {}
    if not isinstance(values, dict) or any(not isinstance(v, (str, int, float)) or len(str(v)) > MAX_TEXT for v in values.values()):
        raise LabelError("«values» må være feltnavn og tekst.")
    values = {str(k).strip().strip("{}").lower(): str(v) for k, v in values.items()}
    if fields is None:
        if values:
            raise LabelError("«values» brukes sammen med en mal.")
        if not out:
            raise LabelError("Etiketten er tom. Oppgi tekst, QR-kode, strekkode, ikon eller en mal.")
    else:
        if bad := [k for k in ("qr", "barcode") if k in out]:
            raise LabelError(f"«{bad[0]}» kan ikke legges til på en mal. Bruk en mal som har den.")
        if fields and "text" in out:
            raise LabelError(f"Malen har felt. Fyll ut {', '.join(fields)} i stedet for «text».")
        if wrong := [k for k in values if k not in fields]:
            raise LabelError(f"Malen har ikke feltet «{wrong[0]}». Den har {', '.join(fields) or 'ingen felt'}.")
        if missing := [f for f in fields if f not in values and f != "nr"]:
            raise LabelError(f"Fyll ut {', '.join(missing)} også.")
        out["values"] = values
    if "icon" in out:
        out["icon"] = _icon(out["icon"])
    return out


class Drafts:
    """The labels that were made, newest last. May be used from any thread."""

    def __init__(self):
        self._all: OrderedDict[str, dict] = OrderedDict()
        self._lock = threading.Lock()

    def make(self, body: dict, status: dict) -> dict:
        """Make labels and check them.

        body: {"labels": [...], "template" | "history", "tape"}; see _clean() for a label. template: id or title.
        history: id of something printed before, whose first label is copied with another "text". tape: mm, else the
        cassette in the printer, else what the template was made for, else 12. status: of the printer.

        Returns the summary (see summary())."""
        if not isinstance(body, dict):
            raise LabelError("Forespørselen må være et objekt.")
        if unknown := set(body) - {"labels", "template", "history", "tape"}:
            raise LabelError(f"Ukjent felt: {', '.join(sorted(unknown))}.")
        labels = body.get("labels")
        if not isinstance(labels, list) or not labels:
            raise LabelError("Oppgi minst én etikett i «labels».")
        if len(labels) > MAX_LABELS:
            raise LabelError(f"Høyst {MAX_LABELS} etiketter om gangen.")
        base = base_tape = fields = None
        source = None
        if body.get("template"):
            source = find_template(str(body["template"]))
        elif body.get("history"):
            try:
                source = store.history_entry(str(body["history"]))
            except KeyError:
                raise LabelError("Fant ikke etiketten i historikken.") from None
        if source:
            base, base_tape = source["doc"]["segments"][0], source["doc"]["tape"]
            fields = engine.fields([base])[0]
        try:
            tape = int(body.get("tape") or status.get("tape") or base_tape or 12)
            tape_info(tape)
        except (KeyError, TypeError, ValueError):
            raise LabelError("Ukjent tapebredde.") from None
        clean = [_clean(x, fields) for x in labels]
        if source and any("icon" in x for x in clean) and not any(i["type"] == "icon" for i in base["items"]):
            raise LabelError("Malen har ikke noe ikon å bytte ut.")
        result = engine.make(tape, clean, base, base_tape)
        if result["codeError"]:
            raise LabelError(result["codeError"])
        svgs = [x["svg"] for x in result["labels"]]
        pieces = rasterize.pieces(svgs, result["doc"]["cuts"], tape)
        findings = [{**f, "label": i + 1} for i, x in enumerate(result["labels"])
                    for f in checks.check_segment(x["svg"], tape, x["items"]) if f["level"] != "ok"]
        if result["tooLong"]:
            findings.append({"level": "warn", "label": 0, "id": None,
                             "message": f"{result['tooLong']} av etikettene har mer innhold enn den faste lengden i malen."})
        draft = {"id": secrets.token_urlsafe(9), "tape": tape, "doc": result["doc"], "svgs": svgs, "images": pieces,
                 "length": sum(x["length"] for x in result["labels"]), "findings": findings, "printed": 0,
                 "lock": threading.Lock()}
        with self._lock:
            self._all[draft["id"]] = draft
            while len(self._all) > MAX_DRAFTS:
                self._all.popitem(last=False)
        return summary(draft)

    def get(self, did: str) -> dict:
        """KeyError when it does not exist (any more)."""
        with self._lock:
            return self._all[did]

    def print(self, did: str, printer: PrinterService, copies: int = 1, again: bool = False, force: bool = False) -> str:
        """Print a draft and wait until it is done. Returns a message; LabelError or RuntimeError when nothing was printed.

        again: also when it was printed before. force: also when the check found an error, such as an unreadable code."""
        try:
            d = self.get(did)
        except KeyError:
            raise LabelError("Fant ikke etiketten. Lag den på nytt.") from None
        n = len(d["images"]) * copies
        if copies < 1 or n > MAX_PRINT:
            raise LabelError(f"Høyst {MAX_PRINT} etiketter i én utskrift ({n} nå).")
        errors = [f["message"] for f in d["findings"] if f["level"] == "error"]
        if errors and not force:
            raise LabelError("Ikke skrevet ut: " + " ".join(errors))
        if not d["lock"].acquire(blocking=False):
            raise LabelError("Etiketten skrives ut nå.")
        try:
            if d["printed"] and not again:
                raise LabelError("Etiketten er allerede sendt til skriveren. Bekreft at den skal skrives ut en gang til.")
            st = printer.poll()                          # the cassette may have been changed since the last question
            if not st.get("connected") or not st.get("ok"):
                raise LabelError(f"Ikke skrevet ut: {st.get('summary', 'ingen skriver')}.")
            if st["tape"] != d["tape"]:
                raise LabelError(f"Ikke skrevet ut: skriveren har {st['tape']} mm tape, etiketten er laget for {d['tape']} mm.")
            d["printed"] += 1           # before it is sent: after an error on the way a label may still have come out
            return run_print(printer, d["tape"], d["svgs"], d["doc"]["cuts"], copies, doc=d["doc"])
        finally:
            d["lock"].release()


def summary(d: dict) -> dict:
    """What a program gets to know about a draft."""
    return {"id": d["id"], "tape": d["tape"], "tape_name": tape_info(d["tape"])["name"], "labels": len(d["images"]),
            "length_mm": round(d["length"], 1), "text": store.doc_title(d["doc"]),
            "findings": [{k: f[k] for k in ("level", "label", "message")} for f in d["findings"]]}


def sheet(images: list[Image.Image], scale: int = 3, limit: int = 1500) -> Image.Image:
    """All labels below each other on grey, enlarged so that they can be judged on a screen."""
    gap = 6
    w, h = max(i.width for i in images) + 2 * gap, sum(i.height + gap for i in images) + gap
    out = Image.new("L", (w, h), 190)
    y = gap
    for i in images:
        out.paste(i.convert("L"), (gap, y))
        y += i.height + gap
    while scale > 1 and max(w, h) * scale > limit:
        scale -= 1
    if max(w, h) > 4 * limit:                            # a very long label
        out.thumbnail((4 * limit, 4 * limit))
        return out
    return out.resize((w * scale, h * scale), Image.NEAREST)


# ---------------------------------------------------------------- printing (also for the web app)

def run_print(printer: PrinterService, tape: int, svgs: list[str], cuts: list, copies: int = 1, chain: bool = False,
              mirror: bool = False, job: str = "", doc: Optional[dict] = None) -> str:
    """Render, print, and write the history. Returns a message for the user, raises with one when nothing was printed.

    When the label is out of the printer the job is done: trouble with the history afterwards is mentioned in the
    message, but is not an error (the user would print the label once more)."""
    st = printer.status
    if st.get("connected") and st.get("tape") and st["tape"] != tape:
        raise RuntimeError(f"Skriveren har {st['tape']} mm tape, etiketten er laget for {tape} mm.")
    pieces = rasterize.pieces(svgs, cuts, tape)
    result = printer.print_images(tape, pieces, copies, chain, mirror, job)
    if doc:
        try:
            store.record(doc, rasterize.png_bytes(rasterize.join(pieces)), copies)
        except Exception:
            log.exception("history")
            result += " Den ble ikke lagret i historikken."
    return result
