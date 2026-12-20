"""The printer as a service: status polled in the background, print jobs one at a time.

Listeners (WebSocket connections) get every status change and the progress of print jobs. Polling pauses while a
job is printing (the USB device is in use).
"""
from __future__ import annotations

import asyncio
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

POLL_SECONDS = float(os.environ.get("MERKELAPP_POLL", "3"))


def status_dict(st) -> dict:
    from etikettor import printerstatus as ps
    if isinstance(st, ps.PrinterStatus):
        ok = st.tape_mm is not None and not st.errors
        return {"connected": True, "ok": ok, "model": st.model, "tape": st.tape_mm,
                "tape_colour": st.tape_colour, "text_colour": st.text_colour, "media": st.media_type,
                "errors": list(st.errors), "summary": st.summary()}
    if isinstance(st, ps.PermissionDenied):
        return {"connected": False, "ok": False, "summary": "Ingen tilgang til skriveren (USB-rettigheter)"}
    if isinstance(st, Exception):
        return {"connected": False, "ok": False, "summary": "Ingen skriver tilkoblet"}
    return {"connected": False, "ok": False, "summary": "Ser etter skriveren …"}


@dataclass
class PrinterService:
    query: Optional[Callable] = None            # () -> PrinterStatus (raises when no printer); tests inject one
    print_fn: Optional[Callable] = None         # (tape, images, copies, chain, mirror, progress) -> str
    status: dict = field(default_factory=lambda: status_dict(None))
    printing: bool = False
    _listeners: list = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _stop: threading.Event = field(default_factory=threading.Event)
    _thread: Optional[threading.Thread] = None
    _loop: Optional[asyncio.AbstractEventLoop] = None

    # ---- listeners
    def subscribe(self, fn: Callable[[dict], None]) -> Callable[[], None]:
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn) if fn in self._listeners else None

    def _emit(self, msg: dict) -> None:
        for fn in list(self._listeners):
            try:
                fn(msg)
            except Exception:
                pass

    # ---- status
    def _query(self):
        if self.query:
            return self.query()
        from etikettor import printerstatus as ps
        return ps.query_status(queue=os.environ.get("MERKELAPP_CUPS_QUEUE"), timeout=1.5)

    def poll(self) -> dict:
        if self.printing:
            return self.status
        from etikettor import printerstatus as ps
        try:
            st = self._query()
        except ps.PrinterBusy:
            return self.status
        except Exception as e:
            st = e
        new = status_dict(st)
        if new != self.status:
            self.status = new
            self._emit({"type": "status", "status": new})
        return new

    def start(self) -> None:
        if self._thread:
            return

        def run():
            while not self._stop.is_set():
                self.poll()
                self._stop.wait(POLL_SECONDS)
        self._thread = threading.Thread(target=run, name="printer-poll", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    # ---- printing
    def print_images(self, tape: int, images: list, copies: int = 1, chain: bool = False, mirror: bool = False,
                     job: str = "") -> str:
        """Blocking. Raises on errors (message for the user)."""
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("Skriveren holder på med en annen jobb.")
        self.printing = True
        say = lambda m: self._emit({"type": "print_progress", "job": job, "message": m})  # noqa: E731
        try:
            say("Sender til skriveren …")
            if self.print_fn:
                return self.print_fn(tape, images, copies, chain, mirror, say)
            from etikettor import usbprint
            from etikettor.model import Label
            labels = [Label(tape_mm=tape) for _ in images]
            usbprint.print_labels(labels, copies=copies, auto_cut=True, chain=chain, mirror=mirror,
                                  queue=os.environ.get("MERKELAPP_CUPS_QUEUE"), progress=say, images=images)
            n = len(images) * copies
            return f"{n} {'bit' if n == 1 else 'biter'} skrevet ut."
        finally:
            self.printing = False
            self._lock.release()
            time.sleep(0.2)
            threading.Thread(target=self.poll, daemon=True).start()
