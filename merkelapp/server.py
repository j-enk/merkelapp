"""HTTP + WebSocket server: the web app, a small REST API and the live printer channel.

REST (JSON unless noted):
    GET  /api/info                     tapes, version, whether codes can be verified
    GET  /api/fonts                    installed font families
    GET  /api/font?family=&bold=&italic=   the font file (the browser uses the server's fonts: same look as print)
    GET  /api/barcode?kind=qr|code128&data=  modules to draw
    GET  /api/fonts/google?q=&category=   Google Fonts catalogue; POST {family} downloads, DELETE ?family= removes
    GET  /api/symbols?q=               emoji / symbols
    GET  /api/icons?q=&set=            vector icons (Material Design / Home Assistant, Lucide, Tabler)
    GET  /api/icons/sets               the icon collections
    POST /api/render  {svg, tape}      -> PNG exactly as printed (black/white, 180 dpi)
    POST /api/check   {tape, segments: [{svg, items}]}  -> print check per segment
    POST /api/import  (file .lbx)      -> document
    GET/DELETE /api/history[/<id>], GET /api/history/<id>/png
    GET/POST/DELETE /api/templates[/<id>]

WebSocket /ws (both ways):
    server -> {"type": "status", "status": {...}}            on connect and whenever it changes
    client -> {"type": "status"}                             ask now
    client -> {"type": "print", "job", "tape", "segments": [svg], "cuts", "copies", "chain", "mirror", "doc"}
    server -> {"type": "print_progress" | "print_done" | "print_error", "job", "message"}
"""
from __future__ import annotations

import asyncio
import hmac
import ipaddress
import json
import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, barcodes, checks, rasterize, store
from .printer import PrinterService
from .tapes import all_tapes

WEB = Path(__file__).resolve().parent / "web"


def _is_local(host: Optional[str]) -> bool:
    try:
        return host is not None and ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host in ("localhost", "testclient")


def create_app(printer: Optional[PrinterService] = None, token: Optional[str] = None,
               start_polling: bool = True) -> FastAPI:
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(app):
        if start_polling:
            app.state.printer.start()
        yield
        app.state.printer.stop()

    app = FastAPI(title="Merkelapp", version=__version__, lifespan=lifespan)
    app.state.printer = printer or PrinterService()
    app.state.token = token

    # ---- the web app's own files: always ask whether they changed (an update shows after a reload)
    @app.middleware("http")
    async def fresh_static(request: Request, call_next):
        resp = await call_next(request)
        if request.url.path.startswith("/static/") and "vendor" not in request.url.path:
            resp.headers["Cache-Control"] = "no-cache"
        return resp

    # ---- access: on the network a token is needed (?token=… once, then a cookie)
    @app.middleware("http")
    async def guard(request: Request, call_next):
        tok = app.state.token
        if not tok or _is_local(request.client.host if request.client else None):
            return await call_next(request)
        given = request.query_params.get("token")
        if given and hmac.compare_digest(given, tok):
            resp = RedirectResponse(str(request.url.remove_query_params("token")))
            resp.set_cookie("merkelapp_token", tok, httponly=True, samesite="strict", max_age=3600 * 24 * 365)
            return resp
        if hmac.compare_digest(request.cookies.get("merkelapp_token", ""), tok):
            return await call_next(request)
        return Response("Merkelapp: åpne lenken med ?token=… (vises når serveren starter).", status_code=401)

    # ---- pages
    @app.get("/")
    async def index():
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    app.mount("/static", StaticFiles(directory=WEB), name="static")

    # ---- info, fonts, codes, symbols
    @app.get("/api/info")
    async def info():
        return {"version": __version__, "tapes": all_tapes(), "verify_codes": checks.decoder_available(),
                "status": app.state.printer.status}

    @app.get("/api/fonts")
    async def fonts():
        from etikettor.render import system_font_families
        from . import gfonts
        system_font_families.cache_clear()          # fonts can be turned on and off while the server runs
        fams = list(system_font_families())
        first = "Liberation Sans"
        google = sorted(gfonts.installed(), key=str.lower)
        return [first] + google + [f for f in fams if f != first and f not in google]

    @app.get("/api/fonts/google")
    async def google_fonts(q: str = "", category: str = "", limit: int = 120):
        from . import gfonts
        try:
            cat = await asyncio.to_thread(gfonts.catalog)
        except gfonts.FontError as e:
            raise HTTPException(502, str(e))
        have = gfonts.installed()
        words = q.lower().split()
        out = [dict(f, installed=f["family"] in have) for f in cat
               if all(w in f["family"].lower() for w in words) and (not category or f["category"] == category)]
        return {"total": len(out), "fonts": out[:max(1, min(limit, 500))],
                "categories": sorted({f["category"] for f in cat if f["category"]})}

    @app.post("/api/fonts/google")
    async def google_font_install(body: dict):
        from . import gfonts
        try:
            return await asyncio.to_thread(gfonts.install, str(body.get("family", "")))
        except gfonts.FontError as e:
            raise HTTPException(502, str(e))

    @app.delete("/api/fonts/google")
    async def google_font_remove(family: str):
        from . import gfonts
        await asyncio.to_thread(gfonts.remove, family)
        return {"ok": True}

    @app.get("/api/font")
    async def font(family: str, bold: bool = False, italic: bool = False):
        from etikettor.render import fc_match
        from . import gfonts
        g = gfonts.font_file(family, bold, italic)
        if g:
            return FileResponse(g, headers={"Cache-Control": "max-age=86400", "X-Font-Family": family})
        if family in ("Noto Emoji",):
            files = [f for f in rasterize.extra_fonts() if "NotoEmoji" in f]
            if files:
                return FileResponse(files[0], headers={"Cache-Control": "max-age=86400"})
        m = fc_match(family, bold, italic)
        if not m or not os.path.exists(m[0]):
            raise HTTPException(404, "font not found")
        # system fonts can be turned off while running: revalidate, so the screen does not keep a font print lacks
        return FileResponse(m[0], headers={"Cache-Control": "no-cache", "X-Font-Family": m[1]})

    @app.get("/api/barcode")
    async def barcode(kind: str, data: str):
        try:
            return barcodes.qr(data) if kind == "qr" else barcodes.code128(data)
        except barcodes.BarcodeError as e:
            raise HTTPException(422, str(e))

    @app.get("/api/symbols")
    async def symbols(q: str = ""):
        from etikettor import symbols as sym
        from .fontcover import printable_symbol
        # only symbols the black/white emoji font has (others fall back to grey colour emoji and vanish in print)
        return [{"char": c, "name": n} for c, n in sym.search(q) if printable_symbol(c)][:240]

    @app.get("/api/icons/sets")
    async def icon_sets():
        from . import icons
        return await asyncio.to_thread(icons.sets)

    @app.get("/api/icons")
    async def icon_search(q: str = "", set: str = "", limit: int = 240):
        from . import icons
        return await asyncio.to_thread(icons.search, q, set or None, max(1, min(limit, 600)))

    # ---- render, check
    @app.post("/api/render")
    async def render(body: dict):
        try:
            img = await asyncio.to_thread(rasterize.render_svg, body["svg"], int(body["tape"]))
        except (KeyError, rasterize.RenderError) as e:
            raise HTTPException(422, str(e))
        return Response(rasterize.png_bytes(img), media_type="image/png")

    @app.post("/api/check")
    async def check(body: dict):
        tape = int(body["tape"])

        def run():
            return [checks.check_segment(s["svg"], tape, s.get("items", [])) for s in body.get("segments", [])]
        try:
            return {"segments": await asyncio.to_thread(run)}
        except rasterize.RenderError as e:
            raise HTTPException(422, str(e))

    @app.post("/api/import")
    async def import_lbx(file: UploadFile):
        import io
        from .convert import lbx_to_doc
        data = await file.read()
        try:
            return lbx_to_doc(io.BytesIO(data))
        except Exception as e:
            raise HTTPException(422, f"Kunne ikke lese {file.filename}: {e}")

    # ---- history
    @app.get("/api/history")
    async def history(search: str = "", limit: int = 200):
        return store.history(search, limit)

    @app.get("/api/history/{hid}")
    async def history_entry(hid: str):
        try:
            return store.history_entry(hid)
        except KeyError:
            raise HTTPException(404)

    @app.get("/api/history/{hid}/png")
    async def history_png(hid: str):
        try:
            return FileResponse(store.history_png(hid), headers={"Cache-Control": "max-age=86400"})
        except KeyError:
            raise HTTPException(404)

    @app.delete("/api/history/{hid}")
    async def history_delete(hid: str):
        try:
            store.delete_history(hid)
        except KeyError:
            raise HTTPException(404)
        return {"ok": True}

    # ---- templates
    @app.get("/api/templates")
    async def templates():
        out = []
        for t in store.templates():
            full = store.template(t["id"])
            out.append({**t, "doc": full["doc"]})
        return out

    @app.post("/api/templates")
    async def template_save(body: dict):
        if not body.get("title") or not body.get("doc"):
            raise HTTPException(422, "title and doc needed")
        return store.save_template(body["title"], body["doc"])

    @app.delete("/api/templates/{tid}")
    async def template_delete(tid: str):
        try:
            store.delete_template(tid)
        except KeyError:
            raise HTTPException(404)
        return {"ok": True}

    # ---- live channel
    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        tok = app.state.token
        host = sock.client.host if sock.client else None
        if tok and not _is_local(host) and not hmac.compare_digest(sock.cookies.get("merkelapp_token", ""), tok):
            await sock.close(code=4401)
            return
        await sock.accept()
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()
        pr: PrinterService = app.state.printer
        unsubscribe = pr.subscribe(lambda m: loop.call_soon_threadsafe(queue.put_nowait, m))
        await sock.send_json({"type": "status", "status": pr.status, "printing": pr.printing})

        async def sender():
            while True:
                await sock.send_json(await queue.get())

        send_task = asyncio.create_task(sender())
        try:
            while True:
                msg = await sock.receive_json()
                kind = msg.get("type")
                if kind == "status":
                    st = await asyncio.to_thread(pr.poll)
                    await queue.put({"type": "status", "status": st, "printing": pr.printing})
                elif kind == "print":
                    asyncio.create_task(_print(pr, msg, queue))
        except (WebSocketDisconnect, RuntimeError, json.JSONDecodeError):
            pass
        finally:
            unsubscribe()
            send_task.cancel()

    return app


async def _print(pr: PrinterService, msg: dict, queue: asyncio.Queue) -> None:
    job = str(msg.get("job", ""))
    try:
        tape = int(msg["tape"])
        st = pr.status
        if st.get("connected") and st.get("tape") and st["tape"] != tape:
            raise RuntimeError(f"Skriveren har {st['tape']} mm tape, etiketten er laget for {tape} mm.")
        copies = max(1, min(200, int(msg.get("copies", 1))))
        pieces = await asyncio.to_thread(rasterize.pieces, msg["segments"], msg.get("cuts", []), tape)
        result = await asyncio.to_thread(pr.print_images, tape, pieces, copies, bool(msg.get("chain")),
                                         bool(msg.get("mirror")), job)
        if msg.get("doc"):
            png = rasterize.png_bytes(rasterize.join(pieces))
            await asyncio.to_thread(store.record, msg["doc"], png, copies)
        await queue.put({"type": "print_done", "job": job, "message": result})
    except Exception as e:
        await queue.put({"type": "print_error", "job": job, "message": str(e) or type(e).__name__})


