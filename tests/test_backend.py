"""Server side: SVG -> print image, codes, print check, history, templates, API, WebSocket print job."""
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ["MERKELAPP_DATA"] = tempfile.mkdtemp(prefix="merkelapp-unit-")

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from helpers import fake_printer  # noqa: E402
from merkelapp import barcodes, checks, rasterize, store  # noqa: E402
from merkelapp.server import create_app  # noqa: E402
from merkelapp.tapes import tape_info  # noqa: E402

LOCAL = {"Host": "127.0.0.1:8765"}


def label_svg(length, tape, body):
    w = tape_info(tape)["width"]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{length / 25.4 * 180:.1f}" height="{w / 25.4 * 180:.1f}" '
            f'viewBox="0 0 {length} {w}"><rect width="{length}" height="{w}" fill="#fff"/>{body}</svg>')


def qr_body(data, x, y, size):
    q = barcodes.qr(data)
    s = size / q["size"]
    rects = "".join(f'<rect x="{x + c * s}" y="{y + r * s}" width="{s}" height="{s}"/>'
                    for r, row in enumerate(q["rows"]) for c, v in enumerate(row) if v == "1")
    return f'<g fill="#000" shape-rendering="crispEdges">{rects}</g>'


class RasterTest(unittest.TestCase):
    def test_image_covers_the_whole_tape(self):
        for tape in (4, 6, 9, 12, 18, 24):
            info = tape_info(tape)
            img = rasterize.render_svg(label_svg(30, tape, ""), tape)
            self.assertEqual(img.size, (round(30 / 25.4 * 180), info["height_px"]))
            self.assertEqual(img.mode, "1")

    def test_text_and_shapes_become_black_dots(self):
        img = rasterize.render_svg(label_svg(30, 12, '<rect x="2" y="2" width="10" height="5" fill="#000"/>'
                                                     '<text x="15" y="8" font-size="5" font-family="Liberation Sans">Hi</text>'), 12)
        self.assertEqual(img.getpixel((50, 30)), 0)        # inside the rectangle
        self.assertEqual(img.getpixel((5, 80)), 255)
        self.assertLess(img.crop((105, 20, 160, 60)).convert("L").getextrema()[0], 128)   # some text ink

    def test_pieces_join_where_not_cut(self):
        a, b, c = (label_svg(20, 12, ""), label_svg(30, 12, ""), label_svg(10, 12, ""))
        p = rasterize.pieces([a, b, c], [False, True], 12)
        self.assertEqual([i.width for i in p], [round(20 / 25.4 * 180) + round(30 / 25.4 * 180), round(10 / 25.4 * 180)])

    def test_status_reply_round_trip(self):
        from merkelapp.ptouch.printerstatus import build_status, parse_status
        st = parse_status(build_status(width=18, error2=0x10))
        self.assertEqual(st.media_width_mm, 18)
        self.assertIn("cover_open", st.errors)

    def test_print_job_bytes_from_images(self):
        from merkelapp.ptouch import usbprint
        from merkelapp.ptouch.model import Label
        imgs = rasterize.pieces([label_svg(20, 24, '<rect x="1" y="3" width="5" height="18"/>')] * 2, [True], 24)
        data = usbprint.job_bytes_pages([Label(tape_mm=24)] * 2, images=imgs)
        self.assertEqual(data.count(b"\x1biz"), 2)
        self.assertTrue(data.endswith(b"\x1a"))


    def test_long_jobs_get_time_to_print(self):
        from merkelapp.ptouch.usbprint import write_seconds
        label = Image.new("1", (354, 85), 1)                             # 50 mm
        self.assertLess(write_seconds([label], 1), 60)
        self.assertGreater(write_seconds([label] * 100, 1), 5000 / 20)   # 5 m at 20 mm/s


class CheckTest(unittest.TestCase):
    def test_readable_qr_is_ok(self):
        svg = label_svg(30, 24, qr_body("https://example.org", 4, 3, 18))
        out = checks.check_segment(svg, 24, [{"id": "q", "kind": "qr", "x": 4, "y": 3, "w": 18, "h": 18,
                                              "data": "https://example.org", "modules": barcodes.qr("https://example.org")["size"]}])
        self.assertEqual([f["level"] for f in out], ["ok"], out)

    def test_too_small_qr_is_reported(self):
        data = "https://example.org/a/very/long/link/that/needs/many/modules/1234567890"
        n = barcodes.qr(data)["size"]
        svg = label_svg(20, 6, qr_body(data, 2, 0.7, 4.5))
        out = checks.check_segment(svg, 6, [{"id": "q", "kind": "qr", "x": 2, "y": 0.7, "w": 4.5, "h": 4.5,
                                             "data": data, "modules": n}])
        levels = {f["level"] for f in out}
        self.assertTrue(levels & {"warn", "error"}, out)
        self.assertNotIn("ok", levels)

    def test_outside_and_small_text(self):
        out = checks.check_segment(label_svg(30, 12, ""), 12, [
            {"id": "t", "kind": "text", "x": 2, "y": 0, "w": 10, "h": 12, "size": 3}])
        self.assertEqual(sorted(f["level"] for f in out), ["warn", "warn"])

    def test_symbol_missing_in_black_white_font(self):
        bad = checks.check_segment(label_svg(20, 12, ""), 12, [{"id": "s", "kind": "symbol", "x": 2, "y": 1, "w": 8, "h": 8, "char": "☠"}])
        self.assertEqual([f["level"] for f in bad], ["error"])
        good = checks.check_segment(label_svg(20, 12, ""), 12, [{"id": "s", "kind": "symbol", "x": 2, "y": 1, "w": 8, "h": 8, "char": "⭐"}])
        self.assertEqual(good, [])

    def test_missing_font_is_reported(self):
        body = '<text x="1" y="9" font-size="5" font-family="{}">Hei</text>'
        bad = checks.check_segment(label_svg(30, 12, body.format("Ingen Slik Font")), 12, [])
        self.assertEqual([f["level"] for f in bad], ["warn"])
        self.assertIn("Ingen Slik Font", bad[0]["message"])
        self.assertEqual(checks.check_segment(label_svg(30, 12, body.format("DejaVu Serif")), 12, []), [])

    def test_code128(self):
        self.assertTrue(set(barcodes.code128("ABC-123")["modules"]) <= {"0", "1"})
        with self.assertRaises(barcodes.BarcodeError):
            barcodes.code128("")


class IconTest(unittest.TestCase):
    def test_collections_and_norwegian_search(self):
        from merkelapp import icons
        names = {x["name"]: x["count"] for x in icons.sets()}
        self.assertGreater(names["mdi"], 7000)
        self.assertGreater(names["tabler"], 5000)
        self.assertGreater(names["lucide"], 2000)
        self.assertIn("mdi:power-socket", [i["ref"] for i in icons.search("stikkontakt")[:5]])
        self.assertEqual(icons.search("mdi:home")[0]["ref"], "mdi:home")
        self.assertTrue(icons.search("", "lucide")[0]["stroke"])

    def test_icon_prints_as_vector(self):
        from merkelapp import icons
        home = icons.get("mdi:home")
        body = "".join(f'<path d="{a["d"]}"/>' for _t, a in home["nodes"])
        svg = label_svg(20, 12, f'<svg x="2" y="1.5" width="9" height="9" viewBox="0 0 24 24"><g fill="#000">{body}</g></svg>')
        img = rasterize.render_svg(svg, 12)
        self.assertLess(img.crop((14, 10, 78, 74)).convert("L").getextrema()[0], 128)


class StoreTest(unittest.TestCase):
    def test_history_dedupes_and_searches(self):
        doc = {"tape": 12, "segments": [{"length": None, "items": [{"type": "text", "text": "Kabel A"}]}], "cuts": []}
        a = store.record(doc, b"png", 1)
        b = store.record(doc, b"png", 2)
        self.assertEqual(a["id"], b["id"])
        self.assertEqual(store.history("kabel")[0]["title"], "Kabel A")
        self.assertEqual(store.history("nothing"), [])
        self.assertEqual(store.history_entry(a["id"])["doc"], doc)
        store.delete_history(a["id"])
        with self.assertRaises(KeyError):
            store.history_entry(a["id"])
        with self.assertRaises(KeyError):
            store.history_entry("../etc/passwd")

    def test_templates(self):
        ids = {t["id"] for t in store.templates()}
        self.assertIn("b-kabel-12", ids)
        t = store.save_template("Min mal", {"tape": 9, "segments": [], "cuts": []})
        self.assertEqual(store.template(t["id"])["title"], "Min mal")
        store.delete_template(t["id"])


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.printer, self.state = fake_printer(tape=12)
        self.client = TestClient(create_app(printer=self.printer, start_polling=False), headers=LOCAL)

    def test_info_fonts_barcode_render(self):
        c = self.client
        self.assertEqual([t["key"] for t in c.get("/api/info").json()["tapes"]], [4, 6, 9, 12, 18, 24])
        self.assertIn("Liberation Sans", c.get("/api/fonts").json())
        r = c.get("/api/font", params={"family": "Liberation Sans"})
        self.assertEqual(r.status_code, 200)
        self.assertGreater(len(r.content), 10000)
        self.assertEqual(c.get("/api/barcode", params={"kind": "qr", "data": "hei"}).json()["kind"], "qr")
        self.assertEqual(c.get("/api/barcode", params={"kind": "code128", "data": ""}).status_code, 422)
        png = c.post("/api/render", json={"tape": 12, "svg": label_svg(20, 12, "")})
        self.assertEqual(Image.open(io.BytesIO(png.content)).size, (142, 84))
        self.assertTrue(c.get("/api/symbols", params={"q": "plug"}).json())
        self.assertEqual(c.get("/api/icons", params={"q": "wifi", "set": "mdi"}).json()[0]["ref"], "mdi:wifi")
        self.assertEqual(len(c.get("/api/icons/sets").json()), 4)
        self.assertEqual(c.get("/").status_code, 200)
        self.assertEqual(c.get("/static/js/app.js").status_code, 200)

    def test_import_lbx(self):
        from merkelapp.ptouch import lbx
        from merkelapp.ptouch.model import BarcodeObject, Box, Label, TextObject
        lab = Label(tape_mm=12, objects=[TextObject(box=Box(30, 2, 40, 20), text="Hei"),
                                         BarcodeObject(box=Box(2, 2, 25, 25), data="https://x.no")])
        path = Path(tempfile.mkdtemp()) / "a.lbx"
        lbx.save(lab, str(path))
        r = self.client.post("/api/import", files={"file": ("a.lbx", path.read_bytes())})
        doc = r.json()
        self.assertEqual(doc["tape"], 12)
        self.assertEqual(sorted(i["type"] for i in doc["segments"][0]["items"]), ["qr", "text"])

    def test_websocket_status_and_print(self):
        self.printer.poll()
        with self.client.websocket_connect("/ws") as ws:
            first = ws.receive_json()
            self.assertEqual(first["type"], "status")
            self.assertEqual(first["status"]["tape"], 12)
            doc = {"tape": 12, "segments": [{"length": None, "items": [{"type": "text", "text": "A"}]}], "cuts": []}
            ws.send_json({"type": "print", "job": "j1", "tape": 12, "segments": [label_svg(20, 12, ""), label_svg(25, 12, "")],
                          "cuts": [True], "copies": 2, "doc": doc})
            msgs = []
            while not msgs or msgs[-1]["type"] not in ("print_done", "print_error"):
                msgs.append(ws.receive_json())
            self.assertEqual(msgs[-1]["type"], "print_done", msgs)
        job = self.state["jobs"][0]
        self.assertEqual((job["tape"], len(job["images"]), job["copies"]), (12, 2, 2))
        self.assertEqual(store.history("A")[0]["segments"], 1)

    def test_wrong_tape_is_refused(self):
        self.printer.poll()
        with self.client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "print", "job": "j", "tape": 24, "segments": [label_svg(20, 24, "")], "cuts": []})
            msg = ws.receive_json()
            while msg["type"] == "status":
                msg = ws.receive_json()
            self.assertEqual(msg["type"], "print_error")
            self.assertIn("12 mm", msg["message"])
        self.assertEqual(self.state["jobs"], [])

    def test_token_on_the_network(self):
        app = create_app(printer=self.printer, token="secret", start_polling=False)
        c = TestClient(app, client=("192.168.1.20", 5000))
        self.assertEqual(c.get("/api/info").status_code, 401)
        r = c.get("/?token=secret", follow_redirects=False)
        self.assertEqual(r.status_code, 307)
        self.assertEqual(c.get("/api/info").status_code, 200)            # cookie set
        local = TestClient(app, headers=LOCAL)                                             # this computer: no token
        self.assertEqual(local.get("/api/info").status_code, 200)


if __name__ == "__main__":
    unittest.main()
