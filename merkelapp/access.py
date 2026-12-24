"""Who may talk to the server (HTTP and WebSocket), plus the browser security headers and a body size limit.

  - This computer needs no token, but only when the page was opened by a local address (127.0.0.1, localhost, ::1).
    A foreign host name that points to 127.0.0.1 (DNS rebinding), or a proxy/tunnel on this computer, is not "local".
  - Everything else needs the token (?token=… once, then a cookie). Without a token there is no network access.
  - Programs send a key instead ("Authorization: Bearer …", see keys.py). It opens KEY_PATHS only, wherever it is sent
    from. /mcp takes nothing but a key.
  - The command line program itself (/cli) may be fetched by anyone: it is public source code without secrets.
  - A request sent by another web site (Origin differs from Host) is always refused. Browsers do not apply the
    same-origin rule to WebSockets, so this check is what keeps other sites away from the printer.
"""
from __future__ import annotations

import hmac
import ipaddress
import re
from typing import Optional
from urllib.parse import urlsplit

from starlette.requests import HTTPConnection
from starlette.responses import RedirectResponse, Response

from . import keys

COOKIE = "merkelapp_token"
MAX_BODY = 32 * 1024 * 1024
KEY_PATHS = re.compile(r"/mcp|/api/(status|labels(/.*)?|templates/fields)")      # what a key opens. Not the history
FORWARDED = ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-real-ip")


class BodyTooLarge(Exception):
    """Raised inside the app while it reads a request body above the limit."""


def _loopback(host: Optional[str]) -> bool:
    """Is this an address of the computer itself? ("testclient" is Starlette's test client.)"""
    try:
        return host is not None and ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host in ("localhost", "testclient")


def _host_name(host: str) -> Optional[str]:
    """Host header without the port; None when it is malformed."""
    try:
        return urlsplit("//" + host).hostname
    except ValueError:
        return None


def is_local(conn: HTTPConnection) -> bool:
    """Sent from this computer, to a local address, and not passed on by a proxy or tunnel."""
    return (_loopback(conn.client.host if conn.client else None) and _loopback(_host_name(conn.headers.get("host", "")))
            and not any(h in conn.headers for h in FORWARDED))


def same_origin(conn: HTTPConnection) -> bool:
    """No Origin header (typed address, curl) or the app's own address."""
    origin = conn.headers.get("origin")
    if origin is None:
        return True
    try:
        return urlsplit(origin).netloc.lower() == conn.headers.get("host", "").lower() != ""
    except ValueError:
        return False


def _equal(a: str, b: str) -> bool:
    """Compare without telling by the time it takes how much was right."""
    return hmac.compare_digest(a.encode("utf-8", "replace"), b.encode("utf-8", "replace"))


def security_headers(host: str) -> dict[str, str]:
    """Headers for every answer. The content security policy is the second wall after the escaping in doc.js: script
    that gets into a label is not run."""
    # 'self' does not cover WebSockets in older Safari: name the address too
    ws = f" ws://{host} wss://{host}" if re.fullmatch(r"[A-Za-z0-9.\-]+(:\d+)?|\[[0-9A-Fa-f:.]+\](:\d+)?", host) else ""
    return {
        "Content-Security-Policy":
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            f"font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob:; connect-src 'self'{ws}; "
            "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",               # the first link holds the token
        "Cross-Origin-Resource-Policy": "same-origin",
    }


class AccessMiddleware:
    """ASGI middleware around the whole app. Rules: see the top of this file."""

    def __init__(self, app, token: Optional[str] = None, max_body: int = MAX_BODY):
        self.app, self.token, self.max_body = app, token, max_body

    def _refusal(self, conn: HTTPConnection) -> Optional[Response]:
        """The answer that ends the request here (refused, or the redirect that sets the cookie); None = let it in."""
        if not same_origin(conn):
            return Response("Merkelapp: forespørsler fra andre nettsteder er ikke tillatt.", status_code=403)
        path, auth = conn.scope["path"], conn.headers.get("authorization")
        if path == "/cli" and conn.scope["type"] == "http":
            return None
        if auth is not None or path == "/mcp":
            kind, _, given = (auth or "").partition(" ")
            key = keys.find(given.strip()) if kind.lower() == "bearer" and given.strip() else None
            if key is None:
                return Response("Merkelapp: nøkkelen mangler eller er slettet.", status_code=401, headers={"WWW-Authenticate": "Bearer"})
            if conn.scope["type"] != "http" or not KEY_PATHS.fullmatch(path):
                return Response("Merkelapp: nøkkelen gjelder ikke for denne adressen.", status_code=403)
            conn.state.key = key                        # for the endpoints: may it print?
            return None
        if is_local(conn):
            return None
        if not self.token:
            return Response("Merkelapp: åpne http://127.0.0.1 på denne maskinen.", status_code=403)
        given = conn.query_params.get("token")
        if conn.scope["type"] == "http" and given and _equal(given, self.token):
            resp = RedirectResponse(str(conn.url.remove_query_params("token")))
            resp.set_cookie(COOKIE, self.token, httponly=True, samesite="strict", max_age=3600 * 24 * 365,
                            secure=conn.url.scheme == "https")
            return resp
        if _equal(conn.cookies.get(COOKIE, ""), self.token):
            return None
        return Response("Merkelapp: åpne lenken med ?token=… (vises når serveren starter).", status_code=401)

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        conn = HTTPConnection(scope)
        refusal = self._refusal(conn)
        if scope["type"] == "websocket":
            if refusal is not None:
                return await send({"type": "websocket.close", "code": 4401})
            return await self.app(scope, receive, send)

        path, extra = scope["path"], security_headers(conn.headers.get("host", ""))
        if path.startswith("/static/") and "vendor" not in path:
            extra["Cache-Control"] = "no-cache"         # always ask whether the app's own files changed
        started = False

        async def send_with_headers(msg):
            nonlocal started
            if msg["type"] == "http.response.start":
                started = True
                names = {k.lower().encode() for k in extra}
                msg = {**msg, "headers": [h for h in msg.get("headers", []) if h[0].lower() not in names]
                       + [(k.lower().encode(), v.encode("latin-1")) for k, v in extra.items()]}
            await send(msg)

        too_large = Response("Merkelapp: for mye data.", status_code=413)
        if refusal is None and conn.headers.get("content-length", "0").isdigit() \
                and int(conn.headers.get("content-length", "0")) > self.max_body:
            refusal = too_large
        if refusal is not None:
            return await refusal(scope, receive, send_with_headers)

        size, exceeded = 0, False

        async def limited_receive():                    # chunked uploads have no Content-Length
            nonlocal size, exceeded
            msg = await receive()
            size += len(msg.get("body", b""))
            if size > self.max_body:
                exceeded = True
                raise BodyTooLarge()
            return msg

        async def send_unless_exceeded(msg):            # the framework turns the exception into its own 400
            if not exceeded:
                await send_with_headers(msg)
        try:
            await self.app(scope, limited_receive, send_unless_exceeded)
        except BodyTooLarge:
            pass
        if exceeded and not started:
            await too_large(scope, receive, send_with_headers)
