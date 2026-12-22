# Part of Merkelapp, GPL-3.0-or-later. Taken from Etikettor (https://github.com/dajuly20/etikettor,
# Copyright Julian Wiche and contributors, GPL-3) and trimmed for Merkelapp: status query over USB (tape width, colours, errors).
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read the loaded tape from a Brother P-touch printer (PT-P700 class, USB printer class device), no Qt.

Implemented from the status layout Brother publishes in the "Raster Command Reference" for P-touch printers
(e.g. the PT-P700/P750W reference). No Brother code is used.

Query sequence (sent to the USB printer device, e.g. ``/dev/usb/lp0``):

    invalidate        100 × 0x00
    initialize        ESC @           1B 40
    status request    ESC i S         1B 69 53

The printer answers with a 32-byte status block, parsed by :func:`parse_status` (byte offsets there).
Nothing is ever printed: the sequence contains no raster data and no print command.

Safety: before the device is opened, CUPS is asked for jobs on the queue (``lpstat -o <queue>``); while a job is
waiting or printing the query is refused (:class:`PrinterBusy`), so it never interferes with a print.

Device discovery: ``ETIKETTOR_PRINTER_DEV`` or an explicit path wins; otherwise every
``/sys/class/usbmisc/lp*`` whose IEEE-1284 device ID (sysfs attribute ``device/ieee1284_id``, fallback: ioctl
``LPIOC_GET_DEVICE_ID`` on the device) names a Brother ``PT-`` model is used as ``/dev/usb/lp*``.

Command line (prints the parsed status, sends only the status request)::

    python3 -m merkelapp.ptouch.printerstatus [--dev /dev/usb/lp0] [--queue PT-P700] [--timeout 3]
"""
from __future__ import annotations

import argparse
import errno
import fcntl
import os
import select
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from ._i18n import N_, _

STATUS_SIZE = 32
INVALIDATE = b"\x00" * 100
INITIALIZE = b"\x1b@"
STATUS_REQUEST = b"\x1biS"
QUERY = INVALIDATE + INITIALIZE + STATUS_REQUEST
DEFAULT_TIMEOUT = 3.0
ENV_DEVICE = "ETIKETTOR_PRINTER_DEV"
SYSFS_USBMISC = "/sys/class/usbmisc"
DEV_USB = "/dev/usb"

# Byte 4: model code (only models from the public references; others are shown as hex)
MODELS = {0x64: "PT-H500", 0x65: "PT-E500", 0x67: "PT-P700", 0x68: "PT-P750W",
          0x69: "PT-P900W", 0x70: "PT-P950NW"}

# Byte 8: error information 1, byte 9: error information 2 (bit -> key, English text)
ERROR1_BITS = {0x01: ("no_media", N_("no tape")),
               0x02: ("end_of_media", N_("end of tape")),
               0x04: ("cutter_jam", N_("cutter jam")),
               0x08: ("weak_batteries", N_("weak batteries")),
               0x10: ("printer_in_use", N_("printer in use")),
               0x20: ("turned_off", N_("printer turned off")),
               0x40: ("high_voltage_adapter", N_("high-voltage adapter")),
               0x80: ("fan_error", N_("fan motor error"))}
ERROR2_BITS = {0x01: ("wrong_media", N_("wrong tape (replace media)")),
               0x02: ("expansion_buffer_full", N_("expansion buffer full")),
               0x04: ("communication_error", N_("communication error")),
               0x08: ("communication_buffer_full", N_("communication buffer full")),
               0x10: ("cover_open", N_("cover open")),
               0x20: ("overheating", N_("overheating")),
               0x40: ("black_mark_missing", N_("black marking not detected")),
               0x80: ("system_error", N_("system error"))}

# Byte 11: media type
MEDIA_TYPES = {0x00: "none", 0x01: "laminated", 0x03: "non_laminated", 0x11: "heat_shrink",
               0x17: "heat_shrink_3_1", 0xFF: "incompatible"}
MEDIA_TYPE_NAMES = {"none": N_("no tape"), "laminated": N_("laminated tape"),
                    "non_laminated": N_("non-laminated tape"), "heat_shrink": N_("heat-shrink tube"),
                    "heat_shrink_3_1": N_("heat-shrink tube 3:1"), "incompatible": N_("incompatible tape"),
                    "unknown": N_("unknown tape type")}

# Byte 18: status type, byte 19: phase type
STATUS_TYPES = {0x00: "reply", 0x01: "printing_completed", 0x02: "error", 0x04: "turned_off",
                0x05: "notification", 0x06: "phase_change"}
PHASES = {0x00: "editing", 0x01: "printing"}
# Byte 22: notification number
NOTIFICATIONS = {0x00: None, 0x01: "cover_open", 0x02: "cover_closed"}

# Byte 24: tape colour, byte 25: text colour (subset; unknown codes are kept as numbers)
TAPE_COLOURS = {0x01: "white", 0x02: "other", 0x03: "clear", 0x04: "red", 0x05: "blue", 0x06: "yellow",
                0x07: "green", 0x08: "black", 0x09: "clear (white text)", 0x20: "matte white",
                0x21: "matte clear", 0x22: "matte silver", 0x23: "satin gold", 0x24: "satin silver",
                0x40: "fluorescent orange", 0x41: "fluorescent yellow", 0x70: "white (heat-shrink tube)",
                0xF0: "cleaning", 0xF1: "stencil", 0xFF: "incompatible"}
TEXT_COLOURS = {0x01: "white", 0x02: "other", 0x04: "red", 0x05: "blue", 0x08: "black", 0x0A: "gold",
                0xF0: "cleaning", 0xF1: "stencil", 0xFF: "incompatible"}


# ---------------------------------------------------------------------------------------------- errors

class PrinterStatusError(Exception):
    """Base class; str(e) is a translated, user-readable message."""


class DeviceNotFound(PrinterStatusError):
    """No P-touch printer is connected (or pyusb is missing)."""
    pass


class PermissionDenied(PrinterStatusError):
    """The device exists but may not be opened (user not in group ``lp``)."""

    hint = N_("To let Etikettor ask the printer, add your user to the group \"lp\" "
              "(sudo usermod -aG lp $USER) and log out and in again.")


FLATPAK_DEVICE_HINT = N_("In the Flatpak version, asking the printer needs access to USB devices: "
                         "flatpak override --user --device=all io.github.dajuly20.Etikettor")


class PrinterBusy(PrinterStatusError):
    """A CUPS job is active on the queue, or the device is opened by another program."""


class StatusTimeout(PrinterStatusError):
    """The printer took no data or did not answer in time."""
    pass


class BadStatus(PrinterStatusError, ValueError):
    """The reply is not a valid 32-byte P-touch status block."""


# ---------------------------------------------------------------------------------------------- parser

@dataclass
class PrinterStatus:
    """One 32-byte status block, see parse_status(). The properties give the codes as words."""
    model_code: int
    error1: int
    error2: int
    media_width_mm: int
    media_type_code: int
    mode: int
    status_type_code: int
    phase_type_code: int
    phase_number: int
    notification_code: int
    tape_colour_code: int
    text_colour_code: int
    raw: bytes = field(repr=False, default=b"")
    device: Optional[str] = None

    @property
    def model(self) -> str:
        return MODELS.get(self.model_code, f"P-touch 0x{self.model_code:02X}")

    @property
    def errors(self) -> list[str]:
        """Keys of all set error bits, e.g. ["no_media", "cover_open"]."""
        out = [key for bit, (key, _t) in ERROR1_BITS.items() if self.error1 & bit]
        out += [key for bit, (key, _t) in ERROR2_BITS.items() if self.error2 & bit]
        return out

    @property
    def error_texts(self) -> list[str]:
        out = [_(t) for bit, (_k, t) in ERROR1_BITS.items() if self.error1 & bit]
        out += [_(t) for bit, (_k, t) in ERROR2_BITS.items() if self.error2 & bit]
        return out

    @property
    def media_type(self) -> str:
        return MEDIA_TYPES.get(self.media_type_code, "unknown")

    @property
    def status_type(self) -> str:
        return STATUS_TYPES.get(self.status_type_code, f"0x{self.status_type_code:02X}")

    @property
    def phase(self) -> str:
        return PHASES.get(self.phase_type_code, f"0x{self.phase_type_code:02X}")

    @property
    def notification(self) -> Optional[str]:
        return NOTIFICATIONS.get(self.notification_code, f"0x{self.notification_code:02X}")

    @property
    def tape_colour(self) -> Optional[str]:
        if not self.tape_colour_code:
            return None
        return TAPE_COLOURS.get(self.tape_colour_code, f"0x{self.tape_colour_code:02X}")

    @property
    def text_colour(self) -> Optional[str]:
        if not self.text_colour_code:
            return None
        return TEXT_COLOURS.get(self.text_colour_code, f"0x{self.text_colour_code:02X}")

    @property
    def has_media(self) -> bool:
        return (self.media_width_mm > 0 and self.media_type not in ("none", "incompatible")
                and not self.error1 & 0x01)

    @property
    def ok(self) -> bool:
        """No error bit set and a usable tape loaded."""
        return not self.error1 and not self.error2 and self.has_media

    @property
    def tape_mm(self) -> Optional[int]:
        """Loaded tape width in mm, or None if no usable tape is reported."""
        return self.media_width_mm if self.has_media else None

    def summary(self) -> str:
        """One translated line for the status bar, e.g. "PT-P700: 12 mm tape loaded"."""
        if self.has_media:
            text = _("{model}: {mm} mm tape loaded").format(model=self.model, mm="3.5" if self.media_width_mm == 4 else self.media_width_mm)
            if self.media_type not in ("laminated", "non_laminated"):
                text += " ({})".format(_(MEDIA_TYPE_NAMES[self.media_type]))
        else:
            text = _("{model}: no tape loaded").format(model=self.model)
        errs = [t for k, t in zip(self.errors, self.error_texts) if k != "no_media" or self.has_media]
        if errs:
            text += " – " + _("printer reports: {errors}").format(errors=", ".join(errs))
        return text


def parse_status(data: bytes) -> PrinterStatus:
    """Parse the 32-byte status reply of a P-touch printer.

    Only the fields Etikettor uses are evaluated: a fixed header (0x80, length 0x20, 'B'), the model code (byte 4),
    two error bytes (8 and 9, bit flags such as no media, cutter jam, cover open, overheating, wrong media), the tape
    width in mm (byte 10, 0 = none), the media type (byte 11), status type and phase (bytes 18-19), the notification
    (byte 22) and the tape/text colour codes (bytes 24-25). The meaning of these bytes is a technical fact of the
    printer's protocol; it is documented publicly by Brother and also implemented by the free drivers
    printer-driver-ptouch and ptouch-print. The value tables live in the constants above this function.
    """
    data = bytes(data)
    if len(data) < STATUS_SIZE:
        raise BadStatus(_("Incomplete status reply ({n} of 32 bytes).").format(n=len(data)))
    data = data[:STATUS_SIZE]
    if data[0] != 0x80 or data[1] != 0x20 or data[2] != 0x42:
        raise BadStatus(_("Not a P-touch status reply (starts with {head}).").format(head=data[:3].hex(" ")))
    return PrinterStatus(
        model_code=data[4], error1=data[8], error2=data[9], media_width_mm=data[10], media_type_code=data[11],
        mode=data[15], status_type_code=data[18], phase_type_code=data[19],
        phase_number=(data[20] << 8) | data[21], notification_code=data[22],
        tape_colour_code=data[24], text_colour_code=data[25], raw=data)


def build_status(model: int = 0x67, width: int = 12, media: int = 0x01, error1: int = 0, error2: int = 0,
                 status_type: int = 0, phase: int = 0, tape_colour: int = 0x01, text_colour: int = 0x08) -> bytes:
    """Synthetic status block (for tests and demos), same layout as :func:`parse_status`."""
    b = bytearray(STATUS_SIZE)
    b[0:6] = bytes([0x80, 0x20, 0x42, 0x30, model, 0x30])
    b[8], b[9], b[10], b[11] = error1, error2, width, media
    b[18], b[19] = status_type, phase
    b[24], b[25] = tape_colour, text_colour
    return bytes(b)


# ---------------------------------------------------------------------------------------------- discovery

def parse_device_id(text: str) -> dict[str, str]:
    """IEEE-1284 device ID "MFG:Brother;CMD:PT-CBP;MDL:PT-P700;CLS:PRINTER;" -> {"MFG": "Brother", …}."""
    out: dict[str, str] = {}
    for part in text.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip().upper()] = v.strip()
    return out


def is_ptouch(device_id: str) -> bool:
    """Is this the device ID of a Brother P-touch printer?"""
    d = parse_device_id(device_id)
    mfg = d.get("MFG") or d.get("MANUFACTURER") or ""
    mdl = d.get("MDL") or d.get("MODEL") or ""
    return "brother" in mfg.lower() and (mdl.upper().startswith("PT-") or "P-TOUCH" in mdl.upper())


def _ioc_read(type_: str, nr: int, size: int) -> int:
    # Linux _IOC(_IOC_READ, type, nr, size): dir << 30 | size << 16 | type << 8 | nr
    return (2 << 30) | (size << 16) | (ord(type_) << 8) | nr


def read_device_id_ioctl(path: str) -> str:
    """IEEE-1284 ID via ioctl LPIOC_GET_DEVICE_ID (first two bytes: big-endian length incl. themselves)."""
    size = 1024
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        buf = bytearray(size)
        fcntl.ioctl(fd, _ioc_read("P", 1, size), buf, True)
    finally:
        os.close(fd)
    n = max(0, min(size, (buf[0] << 8 | buf[1]))) - 2
    return bytes(buf[2:2 + n]).decode("latin-1", "replace") if n > 0 else ""


def device_id(name: str, sysfs_root: str = SYSFS_USBMISC, dev_root: str = DEV_USB,
              use_ioctl: bool = True) -> str:
    p = Path(sysfs_root) / name / "device" / "ieee1284_id"
    try:
        return p.read_text(encoding="latin-1").strip()
    except OSError:
        pass
    if use_ioctl:
        try:
            return read_device_id_ioctl(os.path.join(dev_root, name))
        except OSError:
            pass
    return ""


def find_devices(sysfs_root: str = SYSFS_USBMISC, dev_root: str = DEV_USB,
                 use_ioctl: bool = True) -> list[tuple[str, str]]:
    """[(device path, IEEE-1284 ID)] of all USB printer devices that are Brother P-touch printers."""
    root = Path(sysfs_root)
    if not root.is_dir():
        return []
    out = []
    for entry in sorted(root.glob("lp*")):
        did = device_id(entry.name, sysfs_root, dev_root, use_ioctl)
        if did and is_ptouch(did):
            out.append((os.path.join(dev_root, entry.name), did))
    return out


def _device_setting() -> Optional[str]:
    return None                 # Merkelapp: no settings file; $ENV_DEVICE or auto-detect


def resolve_device(path: Optional[str] = None, sysfs_root: str = SYSFS_USBMISC, dev_root: str = DEV_USB,
                   use_ioctl: bool = True) -> str:
    """Explicit path > ETIKETTOR_PRINTER_DEV > setting printer/device (Preferences) > first discovered P-touch
    device; else DeviceNotFound."""
    path = path or os.environ.get(ENV_DEVICE) or _device_setting()
    if path:
        if not os.path.exists(path):
            raise DeviceNotFound(_("Printer device {path} does not exist.").format(path=path))
        return path
    found = find_devices(sysfs_root, dev_root, use_ioctl)
    if not found:
        raise DeviceNotFound(_("No Brother P-touch printer found on USB (/dev/usb/lp*)."))
    return found[0][0]


# ---------------------------------------------------------------------------------------------- CUPS guard

def active_jobs(queue: Optional[str] = None, run: Callable = subprocess.run) -> list[str]:
    """Lines of ``lpstat -o [queue]`` (waiting or printing jobs). Without CUPS: []. If the queue is
    unknown to CUPS, all jobs are checked (conservative)."""
    def lpstat(args):
        return run(["lpstat", "-o", *args], capture_output=True, text=True, timeout=5)
    try:
        r = lpstat([queue] if queue else [])
        if queue and r.returncode != 0:
            r = lpstat([])
    except FileNotFoundError:
        return []                               # no CUPS client tools: nothing can be printing via CUPS
    except subprocess.TimeoutExpired:
        raise PrinterBusy(_("CUPS does not answer; not asking the printer."))
    return [ln for ln in (r.stdout or "").splitlines() if ln.strip()]


def ensure_idle(queue: Optional[str] = None, run: Callable = subprocess.run) -> None:
    """Raise PrinterBusy while CUPS has a job for the printer."""
    jobs = active_jobs(queue, run)
    if jobs:
        raise PrinterBusy(_("A print job is active ({job}); the printer is not asked while printing.")
                          .format(job=jobs[0].split()[0]))


# ---------------------------------------------------------------------------------------------- query

def _open(path: str) -> int:
    """Open the device without blocking; errors become the exceptions above."""
    try:
        return os.open(path, os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY)
    except OSError as e:
        if e.errno in (errno.EACCES, errno.EPERM):
            raise PermissionDenied(_("No permission to open {path}.").format(path=path)) from e
        if e.errno == errno.EBUSY:
            raise PrinterBusy(_("{path} is in use by another program.").format(path=path)) from e
        if e.errno in (errno.ENOENT, errno.ENODEV, errno.ENXIO):
            raise DeviceNotFound(_("Printer device {path} does not exist.").format(path=path)) from e
        raise PrinterStatusError(_("Cannot open {path}: {error}").format(path=path, error=e.strerror)) from e


def _write_all(fd: int, data: bytes, deadline: float, path: str) -> None:
    """Write everything before the deadline (time.monotonic()), else StatusTimeout."""
    view = memoryview(data)
    while view:
        left = deadline - time.monotonic()
        if left <= 0:
            raise StatusTimeout(_("The printer at {path} does not accept data (timeout).").format(path=path))
        _r, w, _x = select.select([], [fd], [], left)
        if not w:
            continue
        try:
            n = os.write(fd, view)
        except BlockingIOError:
            continue
        view = view[n:]


def _read_status(fd: int, deadline: float, path: str) -> bytes:
    """Read one status block before the deadline, else StatusTimeout."""
    buf = b""
    while len(buf) < STATUS_SIZE:
        left = deadline - time.monotonic()
        if left <= 0:
            raise StatusTimeout(_("The printer at {path} did not answer in time.").format(path=path))
        r, _w, _x = select.select([fd], [], [], min(left, 0.1))
        if not r:
            continue
        try:
            chunk = os.read(fd, STATUS_SIZE - len(buf))
        except BlockingIOError:
            continue
        if chunk:
            buf += chunk
        else:
            time.sleep(0.02)                    # usblp may return 0 bytes before the reply is there
    return buf


BROTHER_VENDOR_ID = 0x04F9


class UsbPrinter:
    """Open USB session with a P-touch printer over libusb (pyusb); use as a context manager.

    Finds the first Brother device with a USB printer-class interface, detaches a kernel driver that holds it
    (re-attached on close) and claims the interface. Needs read/write access to /dev/bus/usb/BBB/DDD (udev rule
    with TAG+="uaccess" or the lp group). Used for the tape check (query_status_libusb) and for printing straight
    to the printer without CUPS (usbprint.py), like ptouch-print and pLabels."""

    def __init__(self):
        self.dev = self.ep_out = self.ep_in = None
        self.where = "usb"
        self._num = 0
        self._detached = self._claimed = False
        self._buf = b""

    def __enter__(self) -> "UsbPrinter":
        try:
            import usb.core
            import usb.util
        except ImportError as e:
            raise DeviceNotFound(_("No Brother P-touch printer found on USB (/dev/usb/lp*).")) from e
        self._usb = usb
        try:
            devices = list(usb.core.find(find_all=True, idVendor=BROTHER_VENDOR_ID))
        except usb.core.NoBackendError as e:
            raise DeviceNotFound(_("No Brother P-touch printer found on USB (/dev/usb/lp*).")) from e
        intf = None
        for d in devices:
            try:
                cfg = d.get_active_configuration()
            except usb.core.USBError:
                continue
            intf = next((i for i in cfg if i.bInterfaceClass == 7), None)      # USB printer class
            if intf is not None:
                self.dev = d
                break
        if self.dev is None:
            raise DeviceNotFound(_("No Brother P-touch printer found on USB (/dev/usb/lp*)."))
        dev = self.dev
        self.where = f"usb:{dev.bus:03d}/{dev.address:03d}"
        direction = usb.util.endpoint_direction
        self.ep_out = usb.util.find_descriptor(
            intf, custom_match=lambda e: direction(e.bEndpointAddress) == usb.util.ENDPOINT_OUT)
        self.ep_in = usb.util.find_descriptor(
            intf, custom_match=lambda e: direction(e.bEndpointAddress) == usb.util.ENDPOINT_IN)
        if self.ep_out is None or self.ep_in is None:
            raise PrinterStatusError(_("Cannot open {path}: {error}").format(path=self.where, error="no endpoints"))
        self._num = intf.bInterfaceNumber
        try:
            if dev.is_kernel_driver_active(self._num):
                dev.detach_kernel_driver(self._num)
                self._detached = True
            usb.util.claim_interface(dev, self._num)
            self._claimed = True
        except usb.core.USBError as e:
            self.__exit__(None, None, None)
            if e.errno in (errno.EACCES, errno.EPERM):
                raise PermissionDenied(_("No permission to open {path}.").format(path=self.where)) from e
            if e.errno == errno.EBUSY:
                raise PrinterBusy(_("{path} is in use by another program.").format(path=self.where)) from e
            raise PrinterStatusError(_("Cannot open {path}: {error}").format(path=self.where, error=e)) from e
        return self

    def __exit__(self, *exc) -> None:
        usb = getattr(self, "_usb", None)
        if usb is None or self.dev is None:
            return
        if self._claimed:
            try:
                usb.util.release_interface(self.dev, self._num)
            except usb.core.USBError:
                pass
        if self._detached:
            try:
                self.dev.attach_kernel_driver(self._num)
            except usb.core.USBError:
                pass
        usb.util.dispose_resources(self.dev)
        self._claimed = self._detached = False

    def write(self, data: bytes, timeout: float = DEFAULT_TIMEOUT) -> None:
        """Send bytes to the printer. It takes them as fast as it prints, so `timeout` must cover the printing too."""
        usb = self._usb
        deadline = time.monotonic() + timeout
        view = memoryview(data)
        try:
            while view:                       # in chunks: a long label is several 100 kB of raster data
                n = self.ep_out.write(bytes(view[:16384]), timeout=max(1, int((deadline - time.monotonic()) * 1000)))
                view = view[n:]
        except usb.core.USBTimeoutError as e:
            raise StatusTimeout(_("The printer at {path} does not accept data (timeout).").format(
                path=self.where)) from e
        except usb.core.USBError as e:
            raise PrinterStatusError(_("Error talking to {path}: {error}").format(path=self.where, error=e)) from e

    def read_status(self, timeout: float = DEFAULT_TIMEOUT) -> Optional["PrinterStatus"]:
        """Next 32-byte status block (header 0x80 0x20 'B'), or None after `timeout` seconds."""
        usb = self._usb
        deadline = time.monotonic() + timeout
        while True:
            start = self._buf.find(b"\x80\x20\x42")
            if start >= 0 and len(self._buf) - start >= STATUS_SIZE:
                block = self._buf[start:start + STATUS_SIZE]
                self._buf = self._buf[start + STATUS_SIZE:]
                st = parse_status(block)
                st.device = self.where
                return st
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            try:
                self._buf += bytes(self.ep_in.read(64, timeout=max(1, min(int(left * 1000), 200))))
            except usb.core.USBTimeoutError:
                continue
            except usb.core.USBError as e:
                raise PrinterStatusError(_("Error talking to {path}: {error}").format(
                    path=self.where, error=e)) from e

    def query(self, timeout: float = DEFAULT_TIMEOUT) -> "PrinterStatus":
        """Ask for the status. Prints nothing, but resets a job that was not finished."""
        self.write(QUERY, timeout)
        st = self.read_status(timeout)
        if st is None:
            raise StatusTimeout(_("The printer at {path} did not answer in time.").format(path=self.where))
        return st


def query_status_libusb(timeout: float = DEFAULT_TIMEOUT) -> PrinterStatus:
    """Same query as query_status, but straight over USB with libusb (see UsbPrinter).

    Used when there is no /dev/usb/lp* node: the usblp kernel driver is not bound to the printer (common when
    CUPS prints through its libusb backend). Nothing is printed: only invalidate, ESC @ and ESC i S are sent."""
    with UsbPrinter() as p:
        return p.query(timeout)


def query_status(dev: Optional[str] = None, queue: Optional[str] = None, timeout: float = DEFAULT_TIMEOUT,
                 run: Callable = subprocess.run, sysfs_root: str = SYSFS_USBMISC,
                 dev_root: str = DEV_USB) -> PrinterStatus:
    """Ask the printer for its status. Refuses while a CUPS job is active (PrinterBusy).

    Raises DeviceNotFound, PermissionDenied, PrinterBusy, StatusTimeout or BadStatus (all PrinterStatusError).
    """
    ensure_idle(queue, run)
    try:
        path = resolve_device(dev, sysfs_root, dev_root)
        fd = _open(path)
    except DeviceNotFound as e:
        explicit = dev or os.environ.get(ENV_DEVICE) or _device_setting()
        if not explicit and sysfs_root == SYSFS_USBMISC and not os.path.exists('/.flatpak-info'):
            # no /dev/usb/lp*: ask the printer directly over libusb (usblp not bound, e.g. CUPS libusb backend)
            try:
                return query_status_libusb(timeout)
            except DeviceNotFound:
                pass
        if os.path.exists('/.flatpak-info'):                # /dev/usb is only visible with --device=all
            raise DeviceNotFound("{} {}".format(e, _(FLATPAK_DEVICE_HINT))) from e
        raise
    try:
        deadline = time.monotonic() + timeout
        _write_all(fd, QUERY, deadline, path)
        reply = _read_status(fd, deadline, path)
    except OSError as e:
        if e.errno == errno.EBUSY:
            raise PrinterBusy(_("{path} is in use by another program.").format(path=path)) from e
        raise PrinterStatusError(_("Error talking to {path}: {error}").format(path=path, error=e.strerror)) from e
    finally:
        os.close(fd)
    st = parse_status(reply)
    st.device = path
    return st


# ---------------------------------------------------------------------------------------------- CLI

def describe(st: PrinterStatus) -> str:
    lines = [st.summary(),
             f"  device:        {st.device or '-'}",
             f"  model:         {st.model} (0x{st.model_code:02X})",
             f"  media width:   {st.media_width_mm} mm",
             f"  media type:    {st.media_type} (0x{st.media_type_code:02X})",
             f"  tape colour:   {st.tape_colour or '-'} (0x{st.tape_colour_code:02X})",
             f"  text colour:   {st.text_colour or '-'} (0x{st.text_colour_code:02X})",
             f"  errors:        {', '.join(st.errors) or 'none'} (0x{st.error1:02X} 0x{st.error2:02X})",
             f"  status type:   {st.status_type}",
             f"  phase:         {st.phase} (number {st.phase_number})",
             f"  notification:  {st.notification or '-'}",
             f"  raw:           {st.raw.hex(' ')}"]
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    installed = bool(sys.argv) and os.path.basename(sys.argv[0]) == "merkelapp-printerstatus"
    ap = argparse.ArgumentParser(prog="merkelapp-printerstatus" if installed else "python3 -m merkelapp.ptouch.printerstatus",
                                 description="Ask a Brother P-touch printer (USB) which tape is loaded. "
                                             "Sends only a status request, never prints.")
    ap.add_argument("--dev", help=f"printer device (default: ${ENV_DEVICE} or auto-detect /dev/usb/lp*)")
    ap.add_argument("--queue", help="CUPS queue to check for active jobs (default: all jobs)")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="seconds to wait for the reply")
    ap.add_argument("--list", action="store_true", help="only list detected P-touch devices")
    args = ap.parse_args(argv)
    if args.list:
        found = find_devices()
        for path, did in found:
            print(f"{path}\t{did}")
        if not found:
            print(_("No Brother P-touch printer found on USB (/dev/usb/lp*)."), file=sys.stderr)
        return 0 if found else 1
    try:
        st = query_status(args.dev, args.queue, args.timeout)
    except PermissionDenied as e:
        print(f"{e}\n{_(PermissionDenied.hint)}", file=sys.stderr)
        return 2
    except PrinterStatusError as e:
        print(str(e), file=sys.stderr)
        return 1
    print(describe(st))
    return 0


if __name__ == "__main__":
    sys.exit(main())
