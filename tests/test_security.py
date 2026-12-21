"""Attacks that must fail: other web sites, DNS rebinding, files through SVG, oversized input, markup in documents."""
import base64
import io
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("MERKELAPP_DATA", tempfile.mkdtemp(prefix="merkelapp-unit-"))

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from helpers import Server, chrome, fake_printer  # noqa: E402
from merkelapp import access, rasterize, store  # noqa: E402
from merkelapp.convert import lbx_to_doc  # noqa: E402
from merkelapp.server import create_app  # noqa: E402
from test_browser import HAVE_CHROME  # noqa: E402

HOST = "127.0.0.1:8765"


def svg(body="", length=20):
    return f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {length} 12">{body}</svg>'


def png_url(size=(4, 4)):
    buf = io.BytesIO()
    Image.new("1", size, 0).save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


class AccessTest(unittest.TestCase):
    def client(self, token=None, ip="127.0.0.1", host=HOST, **headers):
        app = create_app(printer=fake_printer()[0], token=token, start_polling=False)
        return TestClient(app, client=(ip, 5000), headers={"Host": host, **headers}, follow_redirects=False)

    def ws_ok(self, c):
        try:
            with c.websocket_connect("/ws") as ws:
                return ws.receive_json()["type"] == "status"
        except WebSocketDisconnect:
            return False

    def test_other_web_sites_are_refused(self):
        for token in (None, "secret"):
            for origin in ("http://evil.test", "null", "http://127.0.0.1:9999", "http://127.0.0.1:8765.evil.test"):
                c = self.client(token, Origin=origin)
                self.assertFalse(self.ws_ok(c), origin)
                self.assertEqual(c.get("/api/history").status_code, 403, origin)
        c = self.client(Origin="http://" + HOST)
        self.assertTrue(self.ws_ok(c))
        self.assertEqual(c.get("/api/history").status_code, 200)

    def test_foreign_host_name_is_not_local(self):
        for host in ("evil.test:8765", "localhost.evil.test", ""):
            c = self.client(host=host)
            self.assertEqual(c.get("/api/history").status_code, 403, host)
            self.assertFalse(self.ws_ok(c), host)
            self.assertEqual(self.client("secret", host=host).get("/api/history").status_code, 401, host)
        for host in ("localhost:8765", "[::1]:8765", "127.0.0.1"):
            self.assertEqual(self.client(host=host).get("/api/history").status_code, 200, host)

    def test_proxy_on_this_computer_needs_the_token(self):
        for h in ({"X-Forwarded-For": "127.0.0.1"}, {"Forwarded": "for=1.2.3.4"}):
            self.assertEqual(self.client("secret", **h).get("/api/history").status_code, 401)

    def test_token_and_cookie_on_the_network(self):
        c = self.client("secret", ip="192.168.1.20", host="merkelapp.lan:8765")
        self.assertFalse(self.ws_ok(c))
        self.assertEqual(c.get("/?token=nei").status_code, 401)
        self.assertEqual(c.get("/?token=ø").status_code, 401)
        self.assertEqual(c.get("/?token=secret").status_code, 307)
        self.assertEqual(c.get("/api/history").status_code, 200)
        self.assertTrue(self.ws_ok(c))
        c.headers["Origin"] = "http://evil.test"
        self.assertFalse(self.ws_ok(c))

    def test_headers_and_no_api_docs(self):
        c = self.client()
        r = c.get("/")
        self.assertIn("frame-ancestors 'none'", r.headers["content-security-policy"])
        self.assertIn("script-src 'self';", r.headers["content-security-policy"])
        self.assertEqual(c.get("/static/js/app.js").headers["cache-control"], "no-cache")
        self.assertEqual([c.get(p).status_code for p in ("/docs", "/openapi.json")], [404, 404])

    def test_body_limit(self):
        app = access.AccessMiddleware(create_app(printer=fake_printer()[0], start_polling=False), max_body=1000)
        c = TestClient(app, headers={"Host": HOST})
        self.assertEqual(c.post("/api/render", content=b"x" * 2000).status_code, 413)
        self.assertEqual(c.post("/api/render", content=(b"x" * 400 for _ in range(5))).status_code, 413)   # chunked
        self.assertEqual(c.post("/api/render", json={"tape": 12, "svg": svg()}).status_code, 200)

    def test_bad_input_is_422(self):
        c = self.client()
        self.assertEqual(c.post("/api/check", json={"segments": []}).status_code, 422)
        self.assertEqual(c.post("/api/render", json={"tape": 99, "svg": svg()}).status_code, 422)
        self.assertEqual(c.post("/api/templates", json={"title": "x", "doc": {"segments": []}}).status_code, 422)


class SvgTest(unittest.TestCase):
    def test_files_and_addresses_are_refused(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "secret.png"
            Image.new("RGB", (40, 40), "black").save(p)
            nested = "data:image/svg+xml;base64," + base64.b64encode(svg(f'<image href="{p}"/>').encode()).decode()
            for href in (str(p), f"file://{p}", " " + str(p), "http://x.test/a.png", nested, "&#47;" + str(p)[1:], ""):
                for attr in ("href", "xlink:href"):
                    with self.assertRaises(rasterize.RenderError, msg=href):
                        rasterize.render_svg(svg(f'<image {attr}="{href}" width="9" height="9"/>'), 12)
            with self.assertRaises(rasterize.RenderError):
                rasterize.render_svg(f'<!DOCTYPE svg [<!ENTITY a "{p}">]>' + svg('<image href="&a;"/>'), 12)

    def test_embedded_picture_still_prints(self):
        img = rasterize.render_svg(svg(f'<image href="{png_url()}" width="9" height="9"/>'), 12)
        self.assertEqual(img.getpixel((20, 20)), 0)

    def test_sizes(self):
        with self.assertRaises(rasterize.RenderError):
            rasterize.render_svg(svg(length=200000), 12)
        with self.assertRaises(rasterize.RenderError):
            rasterize.pieces([svg(length=1900)] * 6, [], 12)
        with self.assertRaises(rasterize.RenderError):
            rasterize.render_svg(svg(f'<image href="{png_url((6000, 6000))}"/>'), 12)

    def test_zip_bomb(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("label.xml", "<a>" + " " * 70_000_000 + "</a>")
        with self.assertRaisesRegex(ValueError, "for stor"):
            lbx_to_doc(buf)


class DataFolderTest(unittest.TestCase):
    def test_only_the_user_can_read_it(self):
        store.history()
        self.assertEqual(store.data_dir().stat().st_mode & 0o777, 0o700)


@unittest.skipUnless(HAVE_CHROME, "no Chrome")
class HostileDocumentTest(unittest.TestCase):
    def test_document_cannot_add_markup(self):
        pw, browser = chrome()
        try:
            with Server() as srv:
                bad = 'x" onerror="window.PWNED=1'
                font = "Arial'><img src=x onerror=window.PWNED=1><i a='"
                items = [{"id": "a", "type": "image", "x": 1, "y": 1, "w": 5, "h": 5, "src": bad},
                         {"id": "b", "type": "text", "x": 8, "y": 1, "w": 20, "h": 8, "text": "Hei", "font": font, "size": 12}]
                store.record({"tape": 12, "cuts": [], "segments": [{"length": None, "items": items}]}, b"png")
                for csp in (True, False):               # the escaping must hold without the CSP too
                    ctx = browser.new_context(bypass_csp=not csp)
                    p = ctx.new_page()
                    p.set_default_timeout(8000)
                    p.goto(srv.url)
                    p.click(".library .entry")
                    p.dblclick(".overlay .hit-text")
                    p.wait_for_selector("[contenteditable]")
                    p.wait_for_timeout(300)
                    self.assertIn("Arial'>", p.evaluate("document.querySelector('[contenteditable] span').style.fontFamily"))
                    self.assertEqual(p.evaluate("[window.PWNED, document.querySelectorAll('[onerror]').length]"), [None, 0])
                    ctx.close()
        finally:
            browser.close()
            pw.stop()


if __name__ == "__main__":
    unittest.main()
