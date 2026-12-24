"""QR codes and Code 128 as module data for the browser (it draws them as SVG rectangles).

One implementation for screen and print: the browser puts these modules into the label SVG, the server renders
that SVG. QR uses the qrcode library, Code 128 the encoder in ptouch/code128.py.
"""
from __future__ import annotations

from functools import lru_cache


class BarcodeError(ValueError):
    """The text cannot be made into a code. The message is for the user."""


@lru_cache(maxsize=256)
def qr(data: str, ecc: str = "M") -> dict:
    """The smallest QR code that holds `data`: {"size": n, "rows": n strings of "0"/"1"}, without quiet zone.
    ecc: error correction L, M, Q or H."""
    import qrcode
    from qrcode.constants import ERROR_CORRECT_H, ERROR_CORRECT_L, ERROR_CORRECT_M, ERROR_CORRECT_Q
    if not data:
        raise BarcodeError("Tom QR-kode")
    level = {"L": ERROR_CORRECT_L, "M": ERROR_CORRECT_M, "Q": ERROR_CORRECT_Q, "H": ERROR_CORRECT_H}.get(ecc, ERROR_CORRECT_M)
    q = qrcode.QRCode(error_correction=level, border=0, box_size=1)
    q.add_data(data)
    try:
        q.make(fit=True)
    except ValueError as e:                     # DataOverflowError
        raise BarcodeError("For mye tekst for en QR-kode") from e
    m = q.get_matrix()
    return {"kind": "qr", "size": len(m), "rows": ["".join("1" if c else "0" for c in row) for row in m]}


@lru_cache(maxsize=256)
def code128(data: str) -> dict:
    """{"modules": "0"/"1" string}, 1 = bar, with 10 modules of quiet zone at both ends. ASCII only."""
    from .ptouch.code128 import code128_modules
    if not data:
        raise BarcodeError("Tom strekkode")
    try:
        mods = code128_modules(data)
    except ValueError as e:
        raise BarcodeError("Strekkoden kan bare ha tall, engelske bokstaver og vanlige tegn, ikke æ, ø og å. Bruk en QR-kode i stedet.") from e
    return {"kind": "code128", "modules": "".join("1" if b else "0" for b in mods)}
