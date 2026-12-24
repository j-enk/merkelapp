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
    GET/POST /api/keys, PATCH/DELETE /api/keys/<id>, PUT /api/keys/rules     keys for programs (keys.py)

For programs, with a key (labels.py; used by cli.py):
    GET  /api/status                   the printer, asked now
    GET  /api/templates/fields         templates and the fields to fill in, without documents
    POST /api/labels  {labels: [{text, qr, barcode, icon} | {values}], template | history, tape}  -> {id, findings, …}
    GET  /api/labels/<id>              the document; GET /api/labels/<id>/png the picture
    POST /api/labels/<id>/print  {copies, again, force}  -> {message}
    GET  /cli                          the command line program, one file (no key needed)
    /mcp                               the same for Claude (mcp_server.py), when the MCP SDK is installed

WebSocket /ws (both ways):
    server -> {"type": "status", "status": {...}}            on connect and whenever it changes
    client -> {"type": "status"}                             ask now
    client -> {"type": "print", "job", "tape", "segments": [svg], "cuts", "copies", "chain", "mirror", "doc"}
    server -> {"type": "print_progress" | "print_done" | "print_error", "job", "message"}

Threads: the endpoints are plain `def`, so FastAPI runs them in its thread pool. Reading files, fc-match and rendering
would otherwise hold up the event loop, and with it every other browser and the live channel.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, barcodes, checks, keys, labels, mcp_server, rasterize, store
from .access import AccessMiddleware
from .printer import PrinterService
from .tapes import all_tapes

log = logging.getLogger("merkelapp")
WEB = Path(__file__).resolve().parent / "web"


def create_app(printer: Optional[PrinterService] = None, token: Optional[str] = None,
               start_polling: bool = True) -> FastAPI:
    """The web application.

    printer: the printer service (tests pass one with a fake printer). token: needed from other computers, None = no
    network access. start_polling: ask the printer for its status in the background."""
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(app):
        if start_polling:
            app.state.printer.start()
        if mcp:
            async with mcp.session_manager.run():
                yield
        else:
            yield
        app.state.printer.stop()

    app = FastAPI(title="Merkelapp", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.printer = printer or PrinterService()
    app.state.drafts = labels.Drafts()
    mcp = None
    if mcp_server.available():
        mcp, routes = mcp_server.build(app)
        app.router.routes.extend(routes)

    # ---- access (local address or token, no other web sites), security headers, size limit
    app.add_middleware(AccessMiddleware, token=token)

    # ---- pages
    @app.get("/")
    async def index():
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    app.mount("/static", StaticFiles(directory=WEB), name="static")

    # ---- info, fonts, codes, symbols
    @app.get("/api/info")
    def info():
        return {"version": __version__, "tapes": all_tapes(), "verify_codes": checks.decoder_available(),
                "status": app.state.printer.status}

    @app.get("/api/fonts")
    def fonts():
        from .ptouch.fonts import fc_match, system_font_families
        from . import gfonts
        system_font_families.cache_clear()          # fonts can be turned on and off while the server runs
        fc_match.cache_clear()
        fams = list(system_font_families())
        first = "Liberation Sans"
        google = sorted(gfonts.installed(), key=str.lower)
        return [first] + google + [f for f in fams if f != first and f not in google]

    @app.get("/api/fonts/google")
    def google_fonts(q: str = "", category: str = "", limit: int = 120):
        from . import gfonts
        try:
            cat = gfonts.catalog()
        except gfonts.FontError as e:
            raise HTTPException(502, str(e))
        have = gfonts.installed()
        words = q.lower().split()
        out = [dict(f, installed=f["family"] in have) for f in cat
               if all(w in f["family"].lower() for w in words) and (not category or f["category"] == category)]
        return {"total": len(out), "fonts": out[:max(1, min(limit, 500))],
                "categories": sorted({f["category"] for f in cat if f["category"]})}

    @app.post("/api/fonts/google")
    def google_font_install(body: dict):
        from . import gfonts
        try:
            return gfonts.install(str(body.get("family", "")))
        except gfonts.FontError as e:
            raise HTTPException(502, str(e))

    @app.delete("/api/fonts/google")
    def google_font_remove(family: str):
        from . import gfonts
        gfonts.remove(family)
        return {"ok": True}

    @app.get("/api/font")
    def font(family: str, bold: bool = False, italic: bool = False):
        from .ptouch.fonts import fc_match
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
    def barcode(kind: str, data: str):
        try:
            return barcodes.qr(data) if kind == "qr" else barcodes.code128(data)
        except barcodes.BarcodeError as e:
            raise HTTPException(422, str(e))

    @app.get("/api/symbols")
    def symbols(q: str = ""):
        from .ptouch import symbols as sym
        from .fontcover import printable_symbol
        # only symbols the black/white emoji font has (others fall back to grey colour emoji and vanish in print)
        return [{"char": c, "name": n} for c, n in sym.search(q) if printable_symbol(c)][:240]

    @app.get("/api/icons/sets")
    def icon_sets():
        from . import icons
        return icons.sets()

    @app.get("/api/icons")
    def icon_search(q: str = "", set: str = "", limit: int = 240):
        from . import icons
        return icons.search(q, set or None, max(1, min(limit, 600)))

    # ---- render, check
    @app.post("/api/render")
    def render(body: dict):
        try:
            img = rasterize.render_svg(body["svg"], int(body["tape"]))
        except (KeyError, TypeError, ValueError) as e:         # RenderError is a ValueError
            raise HTTPException(422, str(e))
        return Response(rasterize.png_bytes(img), media_type="image/png")

    @app.post("/api/check")
    def check(body: dict):
        try:
            tape = int(body["tape"])
            return {"segments": [checks.check_segment(s["svg"], tape, s.get("items", [])) for s in body.get("segments", [])]}
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise HTTPException(422, str(e))

    @app.post("/api/import")
    async def import_lbx(file: UploadFile):
        import io
        from .convert import lbx_to_doc
        data = await file.read()
        try:
            return await asyncio.to_thread(lbx_to_doc, io.BytesIO(data))
        except Exception as e:
            raise HTTPException(422, f"Kunne ikke lese {file.filename}: {e}")

    # ---- history
    @app.get("/api/history")
    def history(search: str = "", limit: int = 200):
        return store.history(search, max(1, min(limit, store.MAX_HISTORY)))

    @app.get("/api/history/{hid}")
    def history_entry(hid: str):
        try:
            return store.history_entry(hid)
        except KeyError:
            raise HTTPException(404)

    @app.get("/api/history/{hid}/png")
    def history_png(hid: str):
        try:
            return FileResponse(store.history_png(hid), headers={"Cache-Control": "max-age=86400"})
        except KeyError:
            raise HTTPException(404)

    @app.delete("/api/history/{hid}")
    def history_delete(hid: str):
        try:
            store.delete_history(hid)
        except KeyError:
            raise HTTPException(404)
        return {"ok": True}

    # ---- templates
    @app.get("/api/templates")
    def templates():
        return store.templates()

    @app.post("/api/templates")
    def template_save(body: dict):
        if not body.get("title") or not body.get("doc"):
            raise HTTPException(422, "title and doc needed")
        doc = body["doc"]                           # the library draws the first label of every template
        if not isinstance(body["title"], str) or not isinstance(doc, dict) or not doc.get("segments") \
                or not all(isinstance(s, dict) and isinstance(s.get("items"), list) for s in doc["segments"]):
            raise HTTPException(422, "not a label document")
        return store.save_template(body["title"], body["doc"])

    @app.delete("/api/templates/{tid}")
    def template_delete(tid: str):
        try:
            store.delete_template(tid)
        except KeyError:
            raise HTTPException(404)
        return {"ok": True}

    # ---- labels for programs
    @app.get("/cli")
    def cli_program():
        return FileResponse(WEB.parent / "cli.py", media_type="text/x-python", filename="merkelapp.py", headers={"Cache-Control": "no-cache"})

    @app.get("/api/status")
    def status():
        return app.state.printer.poll()

    @app.get("/api/templates/fields")
    def template_fields():
        return labels.template_list()

    @app.post("/api/labels")
    def labels_make(body: dict):
        try:
            return app.state.drafts.make(body, app.state.printer.status)
        except ValueError as e:                     # LabelError, RenderError
            raise HTTPException(422, str(e))

    def draft(did: str) -> dict:
        try:
            return app.state.drafts.get(did)
        except KeyError:
            raise HTTPException(404, "Fant ikke etiketten. Den kan være for gammel: lag den på nytt.")

    @app.get("/api/labels/{did}")
    def labels_doc(did: str):
        return draft(did)["doc"]

    @app.get("/api/labels/{did}/png")
    def labels_png(did: str):
        return Response(rasterize.png_bytes(labels.sheet(draft(did)["images"])), media_type="image/png")

    @app.post("/api/labels/{did}/print")
    def labels_print(did: str, body: dict, request: Request):
        key = getattr(request.state, "key", None)            # None = from this computer or a signed-in browser
        if key and not key["print"]:
            raise HTTPException(403, "Nøkkelen har ikke lov til å skrive ut.")
        try:
            msg = app.state.drafts.print(did, app.state.printer, int(body.get("copies", 1)), bool(body.get("again")), bool(body.get("force")))
        except (ValueError, TypeError, RuntimeError) as e:
            raise HTTPException(409, str(e))
        return {"message": msg}

    # ---- keys (the app only: a key does not open these)
    @app.get("/api/keys")
    def keys_list():
        return {**keys.listing(), "mcp": mcp is not None}

    @app.post("/api/keys")
    def keys_create(body: dict):
        try:
            return keys.create(str(body.get("name", "")), bool(body.get("print")))
        except ValueError as e:
            raise HTTPException(422, str(e))

    @app.put("/api/keys/rules")
    def keys_rules(body: dict):
        keys.set_rules(str(body.get("rules", "")))
        return {"ok": True}

    @app.patch("/api/keys/{kid}")
    def keys_print(kid: str, body: dict):
        try:
            return keys.set_print(kid, bool(body.get("print")))
        except KeyError:
            raise HTTPException(404)

    @app.delete("/api/keys/{kid}")
    def keys_delete(kid: str):
        keys.delete(kid)
        return {"ok": True}

    # ---- live channel
    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        await sock.accept()                         # access was checked by AccessMiddleware
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()
        pr: PrinterService = app.state.printer
        unsubscribe = pr.subscribe(lambda m: loop.call_soon_threadsafe(queue.put_nowait, m))
        await sock.send_json({"type": "status", "status": pr.status, "printing": pr.printing})
        jobs: set[asyncio.Task] = set()             # asyncio keeps only weak references: hold on to running prints

        async def sender():                         # the only place that writes to the socket after the first message
            while True:
                await sock.send_json(await queue.get())

        send_task = asyncio.create_task(sender())
        try:
            while True:
                msg = await sock.receive_json()
                if not isinstance(msg, dict):
                    continue
                kind = msg.get("type")
                if kind == "status":
                    st = await asyncio.to_thread(pr.poll)
                    await queue.put({"type": "status", "status": st, "printing": pr.printing})
                elif kind == "print":
                    task = asyncio.create_task(_print(pr, msg, queue))
                    jobs.add(task)
                    task.add_done_callback(jobs.discard)
        except (WebSocketDisconnect, RuntimeError, json.JSONDecodeError):
            pass
        finally:
            unsubscribe()
            send_task.cancel()

    return app


async def _print(pr: PrinterService, msg: dict, queue: asyncio.Queue) -> None:
    """One print job from the live channel. The answer goes to `queue`."""
    job = str(msg.get("job", ""))
    try:
        copies = max(1, min(200, int(msg.get("copies", 1))))
        result = await asyncio.to_thread(labels.run_print, pr, int(msg["tape"]), msg["segments"], msg.get("cuts", []), copies,
                                         bool(msg.get("chain")), bool(msg.get("mirror")), job, msg.get("doc"))
        await queue.put({"type": "print_done", "job": job, "message": result})
    except Exception as e:
        await queue.put({"type": "print_error", "job": job, "message": str(e) or type(e).__name__})
