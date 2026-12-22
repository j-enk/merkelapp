"""The printer as a service: status polled in the background, print jobs one at a time.

Listeners (WebSocket connections) get every status change and the progress of print jobs.

Only one thread may talk to the USB device. Two locks see to that:
    _lock    one print job at a time; a second job is refused at once ("holder på med en annen jobb")
    _device  held by whoever uses the device. A status query gives up when it is taken; a print job waits for a query
             that is under way (at most a few seconds)
"""
from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

POLL_SECONDS = float(os.environ.get("MERKELAPP_POLL", "3"))


# the engine speaks English; the app speaks Norwegian
ERRORS_NO = {
    "no_media": "ingen tape", "end_of_media": "tapen er brukt opp", "cutter_jam": "kniven sitter fast",
    "weak_batteries": "svake batterier", "printer_in_use": "skriveren er opptatt", "turned_off": "skriveren er slått av",
    "high_voltage_adapter": "feil strømadapter", "fan_error": "viftefeil", "wrong_media": "feil tape (bytt kassett)",
    "expansion_buffer_full": "minnet er fullt", "communication_error": "kommunikasjonsfeil",
    "communication_buffer_full": "mottaksbufferen er full", "cover_open": "lokket er åpent", "overheating": "overopphetet",
    "black_mark_missing": "fant ikke svart merke", "system_error": "systemfeil",
}


def summary_no(st) -> str:
    """One line about the printer: model, tape and errors."""
    if st.tape_mm is not None:
        text = f"{st.model}: {'3,5' if st.tape_mm == 4 else st.tape_mm} mm tape"
    else:
        text = f"{st.model}: ingen tape"
    errs = [ERRORS_NO.get(k, k) for k in st.errors if k != "no_media" or st.tape_mm is not None]
    if errs:
        text += " – " + ", ".join(errs)
    return text


def norsk(msg: str) -> str:
    """Translate the messages the printing engine (ptouch/) can raise or report. Unknown ones are returned as they are."""
    rules = [
        (r"^No Brother P-touch printer found on USB.*$", "Fant ingen P-touch-skriver på USB. Er den slått på?"),
        (r"^No permission to open (.+)\.$", "Ingen tilgang til skriveren (USB-rettigheter)."),
        (r"^(.+) is in use by another program\.$", "Skriveren brukes av et annet program."),
        (r"^A print job is active \((.+)\);.*$", r"En annen utskrift er i gang (\1). Prøv igjen når den er ferdig."),
        (r"^CUPS does not answer;.*$", "Utskriftssystemet (CUPS) svarer ikke."),
        (r"^The printer at (.+) does not accept data \(timeout\)\.$", "Skriveren tar ikke imot data. Slå den av og på, og prøv igjen."),
        (r"^The printer at (.+) did not answer in time\.$", "Skriveren svarte ikke. Slå den av og på, og prøv igjen."),
        (r"^Printer device (.+) does not exist\.$", "Skriveren er ikke tilkoblet."),
        (r"^Printing on (.+) \((.+) mm\) …$", r"Skriver ut på \1 (\2 mm) …"),
        (r"^The printer has (.+) mm tape, but the label is for (.+) mm tape\.$", r"Skriveren har \1 mm tape, men etiketten er laget for \2 mm."),
        (r"^The printer did not report 'printing completed' in time\.$", "Skriveren meldte ikke fra om at utskriften var ferdig. Sjekk etiketten."),
        (r"^Nothing to print\.$", "Ingenting å skrive ut."),
        (r"^Cannot open (.+): (.+)$", r"Får ikke åpnet skriveren (\2)."),
        (r"^Error talking to (.+): (.+)$", r"Feil i kontakten med skriveren (\2)."),
        (r"^(.+): (.+) mm tape loaded(.*)$", r"\1: \2 mm tape\3"),
        (r"^(.+): no tape loaded(.*)$", r"\1: ingen tape\2"),
    ]
    for a, b in rules:
        if re.match(a, msg):
            msg = re.sub(a, b, msg)
            break
    if " – printer reports: " in msg:
        head, _, errs = msg.partition(" – printer reports: ")
        texts = {t: k for k, t in _ERROR_TEXTS().items()}
        msg = head + " – " + ", ".join(ERRORS_NO.get(texts.get(e.strip(), ""), e.strip()) for e in errs.split(","))
    return msg


def _ERROR_TEXTS() -> dict:
    """Error key -> English text, from the printer's two error bytes."""
    from .ptouch import printerstatus as ps
    return {k: t for _b, (k, t) in list(ps.ERROR1_BITS.items()) + list(ps.ERROR2_BITS.items())}


def status_dict(st) -> dict:
    """Status for the browser, from a PrinterStatus, the exception of a failed query, or None (not asked yet).

    connected: the printer answered; ok: it can print now; summary: one line for the user. With a printer also model,
    tape (mm, None = no cassette), tape_colour, text_colour, media and errors (keys of ERRORS_NO)."""
    from .ptouch import printerstatus as ps
    if isinstance(st, ps.PrinterStatus):
        ok = st.tape_mm is not None and not st.errors
        return {"connected": True, "ok": ok, "model": st.model, "tape": st.tape_mm,
                "tape_colour": st.tape_colour, "text_colour": st.text_colour, "media": st.media_type,
                "errors": list(st.errors), "summary": summary_no(st)}
    if isinstance(st, ps.PermissionDenied):
        return {"connected": False, "ok": False, "summary": "Ingen tilgang til skriveren (USB-rettigheter)"}
    if isinstance(st, Exception):
        return {"connected": False, "ok": False, "summary": "Ingen skriver tilkoblet"}
    return {"connected": False, "ok": False, "summary": "Ser etter skriveren …"}


@dataclass
class PrinterService:
    """The one printer of this server. All methods may be called from any thread."""
    query: Optional[Callable] = None            # () -> PrinterStatus (raises when no printer); tests inject one
    print_fn: Optional[Callable] = None         # (tape, images, copies, chain, mirror, progress) -> str
    status: dict = field(default_factory=lambda: status_dict(None))
    printing: bool = False
    _listeners: list = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _device: threading.Lock = field(default_factory=threading.Lock)
    _stop: threading.Event = field(default_factory=threading.Event)
    _thread: Optional[threading.Thread] = None

    # ---- listeners
    def subscribe(self, fn: Callable[[dict], None]) -> Callable[[], None]:
        """Call fn with every message (from the thread that caused it). Returns the function that unsubscribes."""
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn) if fn in self._listeners else None

    def _emit(self, msg: dict) -> None:
        """Send a message to all listeners. One that fails (a closed connection) must not stop the others."""
        for fn in list(self._listeners):
            try:
                fn(msg)
            except Exception:
                pass

    # ---- status
    def _query(self):
        """The status from the printer itself, or from the function the tests give."""
        if self.query:
            return self.query()
        from .ptouch import printerstatus as ps
        return ps.query_status(queue=os.environ.get("MERKELAPP_CUPS_QUEUE"), timeout=1.5)

    def poll(self) -> dict:
        """Ask the printer now and tell the listeners if anything changed. While the device is in use the last known
        status is returned."""
        from .ptouch import printerstatus as ps
        if not self._device.acquire(blocking=False):
            return self.status
        try:
            st = self._query()
        except ps.PrinterBusy:
            return self.status
        except Exception as e:
            st = e
        finally:
            self._device.release()
        new = status_dict(st)
        if new != self.status:
            self.status = new
            self._emit({"type": "status", "status": new})
        return new

    def start(self) -> None:
        """Poll every POLL_SECONDS until stop()."""
        if self._thread:
            return

        def run():
            while not self._stop.is_set():
                self.poll()
                self._stop.wait(POLL_SECONDS)
        self._thread = threading.Thread(target=run, name="printer-poll", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """End the polling thread. A running print job is not stopped."""
        self._stop.set()

    # ---- printing
    def print_images(self, tape: int, images: list, copies: int = 1, chain: bool = False, mirror: bool = False,
                     job: str = "") -> str:
        """Print and wait until the printer is done. Returns a message for the user, or raises RuntimeError with one.

        images: the pieces, each cut off after printing. chain: do not feed and cut after the last one. mirror: for
        clear tape read from behind. job: id that goes with the progress messages."""
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("Skriveren holder på med en annen jobb.")
        if not self._device.acquire(timeout=15):
            self._lock.release()
            raise RuntimeError("Skriveren svarer ikke. Slå den av og på, og prøv igjen.")
        self.printing = True
        say = lambda m: self._emit({"type": "print_progress", "job": job, "message": norsk(m)})  # noqa: E731
        try:
            say("Sender til skriveren …")
            if self.print_fn:
                return self.print_fn(tape, images, copies, chain, mirror, say)
            from .ptouch import usbprint
            from .ptouch.model import Label
            labels = [Label(tape_mm=tape) for _ in images]
            try:
                usbprint.print_labels(labels, copies=copies, auto_cut=True, chain=chain, mirror=mirror,
                                      queue=os.environ.get("MERKELAPP_CUPS_QUEUE"), progress=say, images=images)
            except Exception as e:
                raise RuntimeError(norsk(str(e))) from e
            n = len(images) * copies
            return f"{n} {'etikett' if n == 1 else 'etiketter'} skrevet ut."
        finally:
            self.printing = False
            self._device.release()
            self._lock.release()
            time.sleep(0.2)
            threading.Thread(target=self.poll, daemon=True).start()
