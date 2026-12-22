# Part of Merkelapp, GPL-3.0-or-later. Taken from Etikettor (https://github.com/dajuly20/etikettor,
# Copyright Julian Wiche and contributors, GPL-3) and trimmed for Merkelapp: Brother raster print job over USB.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Print straight to a P-touch printer over USB (libusb), without CUPS and printer-driver-ptouch.

The label comes as the ready 180 dpi print image (Merkelapp: rasterize.py) and sent as Brother raster
data, like ptouch-print and pLabels do. Compared with the CUPS path this removes the PDF/Ghostscript/rastertoptch
detour and its quirks (e.g. rastertoptch did not centre 24 mm pages): the printable band
of the image goes 1:1 onto the print-head pins Brother specifies for the tape (model.TAPES dots/head_offset).

Command sequence (same as rastertoptch sends for the PT-P700 class, see tests):

    invalidate       350 × 00
    initialize       ESC @
    raster mode      ESC i a 01
    various mode     ESC i M n      0x40 auto cut, 0x80 mirror
    cut every        ESC i A 01     (auto cut with several copies: cut after every label)
    expanded mode    ESC i K n      0x08 cut at end (= no chain printing)
    margin           ESC i d 00 00  (the label image already contains its margins)
    compression      M 02           (PackBits)
    per page:  print info  ESC i z 84 00 <width mm> 00 <lines LE32> <page 0|1> 00
               raster      G <len LE16> <PackBits 16 bytes>  or  Z (empty line), last column first
               end         FF (0x0C) between copies, 0x1A after the last

Pins: byte 0 bit 7 of a raster line is pin 0. Image row r of the printable band (r = 0 at the top of the label)
goes to pin head_offset + dots - 1 - r - the same orientation the CUPS driver produces.
"""
from __future__ import annotations

import time
from typing import Callable, Optional, Sequence

from PIL import Image, ImageOps

from .model import TAPES, Label, tape_name

HEAD_BYTES = 16                    # 128 pins
INVALIDATE = b"\x00" * 350


class UsbPrintError(Exception):
    """Printing over USB failed or was refused (wrong tape, printer error)."""


def _packbits(data: bytes) -> bytes:
    """TIFF PackBits encoding of one raster line."""
    out, i, n = bytearray(), 0, len(data)
    while i < n:
        j = i
        while j + 1 < n and data[j + 1] == data[i] and j - i < 127:
            j += 1
        if j > i:                                   # run of 2..128 equal bytes
            out += bytes([257 - (j - i + 1), data[i]])
            i = j + 1
            continue
        j = i                                       # literal run up to the next repeat
        while j + 1 < n and data[j + 1] != data[j] and j - i < 127:
            j += 1
        if j + 1 < n and data[j + 1] == data[j]:
            j -= 1
        j = max(j, i)
        out += bytes([j - i]) + data[i:j + 1]
        i = j + 1
    return bytes(out)


def raster_lines(label: Label, image: Optional[Image.Image] = None) -> list[bytes]:
    """The label as raster lines of 16 bytes (one per column, last column first)."""
    tape = TAPES[label.tape_mm]
    if image is None:
        raise ValueError("Merkelapp always passes the ready print image")
    top = round(label.margin_across / 72 * 180)
    dots, offset = tape["dots"], tape["head_offset"]
    # the printable band, mirrored about the other diagonal: a row per column of the label, last column first, and
    # image row r at dots - 1 - r. Placed at the pin offset, the rows are the raster lines (1 = black).
    band = Image.new("L", (image.width, dots), 0)
    band.paste(ImageOps.invert(image.convert("L")), (0, -top))
    head = Image.new("1", (HEAD_BYTES * 8, image.width), 0)
    head.paste(band.transpose(Image.Transpose.TRANSVERSE).convert("1", dither=Image.Dither.NONE), (offset, 0))
    data = head.tobytes()
    return [data[i:i + HEAD_BYTES] for i in range(0, len(data), HEAD_BYTES)]


def job_bytes(label: Label, copies: int = 1, auto_cut: bool = True, chain: bool = False, mirror: bool = False,
              media_type: int = 0, image: Optional[Image.Image] = None) -> bytes:
    """Complete print job for the printer (no I/O)."""
    return job_bytes_pages([label], copies, auto_cut, chain, mirror, media_type,
                           images=[image] if image is not None else None)


def job_bytes_pages(labels: Sequence[Label], copies: int = 1, auto_cut: bool = True, chain: bool = False,
                    mirror: bool = False, media_type: int = 0,
                    images: Optional[Sequence[Optional[Image.Image]]] = None) -> bytes:
    """One print job with several different labels (pages), all on the same tape. With auto cut the printer cuts
    after every page; `copies` repeats the whole sequence."""
    if not labels:
        raise ValueError("nothing to print")
    if len({lab.tape_mm for lab in labels}) > 1:
        raise UsbPrintError("All labels of one print job must be for the same tape width.")
    copies = max(1, int(copies))
    tape_mm = labels[0].tape_mm
    mode = (0x40 if auto_cut else 0) | (0x80 if mirror else 0)
    head = bytearray(INVALIDATE + b"\x1b@" + b"\x1bia\x01" + b"\x1biM" + bytes([mode]))
    if auto_cut:
        head += b"\x1biA\x01"
    head += b"\x1biK" + bytes([0x00 if chain else 0x08]) + b"\x1bid\x00\x00" + b"M\x02"
    bodies = []
    for i, lab in enumerate(labels):
        lines = raster_lines(lab, images[i] if images else None)
        body = bytearray()
        for line in lines:
            body += b"Z" if not any(line) else b"G" + len(p := _packbits(line)).to_bytes(2, "little") + p
        bodies.append((len(lines), bytes(body)))
    out = bytearray(head)
    seq = bodies * copies
    for i, (n_lines, body) in enumerate(seq):
        out += (b"\x1biz" + bytes([0x84, media_type & 0xFF, tape_mm, 0]) + n_lines.to_bytes(4, "little")
                + bytes([0 if i == 0 else 1, 0]))
        out += body
        out += b"\x1a" if i == len(seq) - 1 else b"\x0c"
    return bytes(out)


def _mm(image: Optional[Image.Image]) -> float:
    """Length of a print image on the tape."""
    return image.width / 180 * 25.4 if image is not None else 0.0


def write_seconds(images: Sequence[Optional[Image.Image]], copies: int) -> float:
    """How long sending may take. The printer takes the data as it prints (20-30 mm/s) and stops to cut, so a long row
    needs far more than the 30 s that are enough for a single label."""
    return 30 + sum(map(_mm, images)) * copies / 10 + 3 * len(images) * copies


def print_label(label: Label, copies: int = 1, auto_cut: bool = True, chain: bool = False, mirror: bool = False,
                queue: Optional[str] = None, timeout: float = 60.0,
                progress: Optional[Callable[[str], None]] = None) -> str:
    """Print one label over USB, see print_labels()."""
    return print_labels([label], copies, auto_cut, chain, mirror, queue, timeout, progress)


def print_labels(labels: Sequence[Label], copies: int = 1, auto_cut: bool = True, chain: bool = False,
                 mirror: bool = False, queue: Optional[str] = None, timeout: float = 60.0,
                 progress: Optional[Callable[[str], None]] = None,
                 images: Optional[Sequence[Optional[Image.Image]]] = None) -> str:
    """Print labels over USB as one job (cut after each one with auto_cut). Checks the loaded tape first (must
    match the labels) and waits until the printer reports 'printing completed'. Returns a short summary; raises
    UsbPrintError or printerstatus.PrinterStatusError. `images`: ready print images (full tape height at
    180 dpi) instead of rendering the labels (then only their tape_mm matters)."""
    from . import printerstatus as ps
    say = progress or (lambda _m: None)
    if not labels:
        raise UsbPrintError("Nothing to print.")
    tape_mm = labels[0].tape_mm
    ps.ensure_idle(queue)                       # never interfere with a CUPS job on the same printer
    with ps.UsbPrinter() as p:
        st = p.query()
        if st.errors:
            raise UsbPrintError(st.summary())
        if st.tape_mm is None:
            raise UsbPrintError(st.summary())
        if st.tape_mm != tape_mm:
            raise UsbPrintError(f"The printer has {tape_name(st.tape_mm)} mm tape, but the label is for "
                                f"{tape_name(tape_mm)} mm tape.")
        say(f"Printing on {st.model} ({tape_name(st.tape_mm)} mm) …")
        total = len(labels) * max(1, int(copies))
        p.write(job_bytes_pages(labels, copies, auto_cut, chain, mirror, st.media_type_code, images=images),
                timeout=write_seconds(images or [], max(1, int(copies))))
        # what is still in the printer's memory after the last byte is sent takes its time too
        longest = max(map(_mm, images or [None])) / 10
        done, deadline = 0, time.monotonic() + timeout + 5 * total + longest
        while time.monotonic() < deadline:
            r = p.read_status(timeout=deadline - time.monotonic())
            if r is None:
                break
            if r.status_type == "error" or r.errors:
                raise UsbPrintError(r.summary())
            if r.status_type == "printing_completed":
                done += 1
                if done >= total:
                    break
                deadline = min(deadline, time.monotonic() + 15 + longest)   # some models report once per job
        if not done:
            raise UsbPrintError("The printer did not report 'printing completed' in time.")
        return f"Printed {total} label(s) on {st.model} ({tape_name(st.tape_mm)} mm) over USB."
