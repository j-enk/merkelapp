"""Server faults found in code review. All but the box far outside the label failed before the fix."""
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("MERKELAPP_DATA", tempfile.mkdtemp(prefix="merkelapp-review-"))

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from helpers import fake_printer  # noqa: E402
from merkelapp import checks, gfonts, store  # noqa: E402
from merkelapp.printer import norsk  # noqa: E402
from merkelapp.server import create_app  # noqa: E402
from test_backend import LOCAL, label_svg  # noqa: E402

DOC = {"tape": 12, "segments": [{"length": None, "items": [{"type": "text", "text": "A"}]}], "cuts": []}


class ReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="merkelapp-review-")
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"MERKELAPP_DATA": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.printer, self.state = fake_printer(tape=12)
        self.client = TestClient(create_app(printer=self.printer, start_polling=False), headers=LOCAL)

    def test_a_printed_label_is_not_reported_as_failed(self):
        """A full disk when the history is written must not make the user print again."""
        with mock.patch.object(store, "record", side_effect=OSError("disk full")), \
                self.client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "print", "job": "j", "tape": 12, "segments": [label_svg(20, 12, "")], "doc": DOC})
            msg = ws.receive_json()
            while msg["type"] not in ("print_done", "print_error"):
                msg = ws.receive_json()
        self.assertEqual(msg["type"], "print_done")
        self.assertIn("historikk", msg["message"].lower())

    def test_odd_websocket_messages_are_ignored(self):
        with self.client.websocket_connect("/ws") as ws:
            ws.receive_json()
            for m in ([1, 2], "hei", None):
                ws.send_json(m)
            ws.send_json({"type": "status"})
            self.assertEqual(ws.receive_json()["type"], "status")

    def test_status_poll_and_print_never_use_the_printer_together(self):
        busy, clash = threading.Lock(), []

        def use(seconds):
            if not busy.acquire(blocking=False):
                clash.append(1)
                return
            time.sleep(seconds)
            busy.release()
        query = self.printer.query
        self.printer.query = lambda: (use(0.3), query())[1]
        self.printer.print_fn = lambda *a: (use(0.1), "ok")[1]
        t = threading.Thread(target=self.printer.poll)
        t.start()
        time.sleep(0.05)
        self.assertEqual(self.printer.print_images(12, [None]), "ok")
        t.join()
        self.assertEqual(clash, [])

    def test_templates_with_norwegian_names_do_not_overwrite_each_other(self):
        a, b = store.save_template("Bær", DOC), store.save_template("Bør", DOC)
        again = store.save_template("Bær", {**DOC, "tape": 24})             # same name: replaced
        builtin = store.save_template("b kabel 12", DOC)
        own = [t for t in store.templates() if not t["builtin"]]
        self.assertEqual(sorted(t["title"] for t in own), ["Bær", "Bør", "b kabel 12"])
        self.assertEqual((again["id"], store.template(a["id"])["tape"]), (a["id"], 24))
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(store.template(builtin["id"])["title"], "b kabel 12")

    def test_one_damaged_file_does_not_take_down_the_library(self):
        store.save_template("God", DOC)
        store.record(DOC, b"png")
        (self.data / "templates" / "x.json").write_text('{"id": "x", "title": "x"}')
        (self.data / "history" / "x.json").write_text("[]")
        r = self.client.get("/api/templates")
        self.assertEqual(r.status_code, 200)
        self.assertIn("God", [t["title"] for t in r.json()])
        self.assertEqual(len(self.client.get("/api/history").json()), 1)

    def test_a_crash_while_saving_keeps_the_old_file(self):
        t = store.save_template("Mal", DOC)
        real = Path.write_text

        def cut_off(self, data, *a, **k):                       # the power goes when half is written
            real(self, data[:10], *a, **k)
            raise OSError("power")
        with mock.patch.object(Path, "write_text", cut_off), self.assertRaises(OSError):
            store.save_template("Mal", {**DOC, "tape": 24})
        self.assertEqual(store.template(t["id"])["tape"], 12)

    def test_imported_picture_and_barcode_keep_their_shape(self):
        from merkelapp.convert import label_to_doc
        from merkelapp.ptouch.model import BarcodeObject, Box, ImageObject, Label, TextObject
        buf = io.BytesIO()
        Image.new("RGBA", (40, 10), "black").save(buf, "PNG")
        text = TextObject(box=Box(0, 2, 40, 20), text="Hei")
        text.v_align = "TOP"
        items = label_to_doc(Label(tape_mm=12, objects=[
            ImageObject(box=Box(0, 2, 80, 20), png=buf.getvalue()),
            BarcodeObject(box=Box(90, 2, 60, 20), symbology="code128", data="123"), text]))["segments"][0]["items"]
        self.assertAlmostEqual(items[0]["ratio"], 4, places=2)
        self.assertEqual(items[0]["orig"], items[0]["src"])
        self.assertEqual(items[1]["module"], 2)
        self.assertEqual(items[2]["valign"], "top")

    def test_code_box_far_outside_the_label(self):
        out = checks.check_segment(label_svg(20, 12, ""), 12, [
            {"id": "q", "kind": "qr", "x": 100, "y": 2, "w": 8, "h": 8, "data": "a", "modules": 21},
            {"id": "i", "kind": "image", "x": 100, "y": 2, "w": 8, "h": 8}])
        self.assertIn("error", [f["level"] for f in out])

    def test_unexpected_answer_from_google_fonts(self):
        with mock.patch.object(gfonts, "_get", return_value=b"<html>changed</html>"):
            self.assertEqual(self.client.get("/api/fonts/google").status_code, 502)

    def test_printer_messages_are_norwegian(self):
        for msg in ("No Brother P-touch printer found on USB (/dev/usb/lp*).", "No permission to open usb:001/004.",
                    "usb:001/004 is in use by another program.", "The printer at usb:001/004 did not answer in time.",
                    "The printer at usb:001/004 does not accept data (timeout).",
                    "A print job is active (Kontor-12); the printer is not asked while printing."):
            self.assertNotRegex(norsk(msg), r"(?i)printer|\bthe\b|\bis\b")

    def test_a_long_label_gets_time_to_finish(self):
        """After the first 'completed' the next label may take longer than 15 s: do not report success early."""
        from merkelapp.ptouch import printerstatus as ps, usbprint
        from merkelapp.ptouch.model import Label
        clock = [0.0]
        done = ps.parse_status(ps.build_status(status_type=1))

        class Printer:
            replies = [50.0, 100.0]                              # two labels of 1000 mm at 20 mm/s

            def __enter__(self): return self
            def __exit__(self, *a): pass
            def write(self, data, timeout=0): pass
            def query(self): return ps.parse_status(ps.build_status())

            def read_status(self, timeout):
                if self.replies and self.replies[0] <= clock[0] + timeout:
                    clock[0] = self.replies.pop(0)
                    return done
                clock[0] += timeout
                return None
        img = Image.new("1", (7087, 85), 1)
        with mock.patch.object(ps, "UsbPrinter", Printer), mock.patch.object(ps, "ensure_idle"), \
                mock.patch.object(usbprint.time, "monotonic", lambda: clock[0]):
            usbprint.print_labels([Label(tape_mm=12)] * 2, images=[img, img])
        self.assertEqual(Printer.replies, [])

    def test_server_start_details(self):
        from merkelapp import __main__ as m
        self.assertFalse(m._port_in_use("::1", 1))
        with mock.patch("uvicorn.run") as run, mock.patch.object(m, "_port_in_use", return_value=False), mock.patch("builtins.print"):
            m.main([])
        self.assertGreaterEqual(run.call_args.kwargs.get("ws_max_size", 16 << 20), 32 << 20)   # a row with photos


if __name__ == "__main__":
    unittest.main()
