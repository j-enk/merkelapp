"""QR codes and Code 128 as module data for the browser (it draws them as SVG rectangles).

One implementation for screen and print: the browser puts these modules into the label SVG, the server renders
that SVG. QR uses the qrcode library, Code 128 the encoder in ptouch/code128.py.
"""
from __future__ import annotations

from functools import lru_cache


class BarcodeError(ValueError):
    pass


@lru_cache(maxsize=256)
def qr(data: str, ecc: str = "M") -> dict:
    import qrcode
    from qrcode.constants import ERROR_CORRECT_H, ERROR_CORRECT_L, ERROR_CORRECT_M, ERROR_CORRECT_Q
    if not data:
        raise BarcodeError("Tom QR-kode")
    level = {"L": ERROR_CORRECT_L, "M": ERROR_CORRECT_M, "Q": ERROR_CORRECT_Q, "H": ERROR_CORRECT_H}.get(ecc, ERROR_CORRECT_M)
    q = qrcode.QRCode(error_correction=level, border=0, box_size=1)
    q.add_data(data)
    q.make(fit=True)
    m = q.get_matrix()
    return {"kind": "qr", "size": len(m), "rows": ["".join("1" if c else "0" for c in row) for row in m]}


@lru_cache(maxsize=256)
def code128(data: str) -> dict:
    from .ptouch.code128 import code128_modules
    if not data:
        raise BarcodeError("Tom strekkode")
    try:
        mods = code128_modules(data)
    except ValueError as e:
        raise BarcodeError(f"Code 128 kan ikke kode «{data}»: {e}") from e
    return {"kind": "code128", "modules": "".join("1" if b else "0" for b in mods)}
