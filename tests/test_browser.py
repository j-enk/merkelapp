"""The web app in a real (headless) Chrome against a server with a fake printer."""
import json
import os
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import Server, chrome  # noqa: E402

HAVE_CHROME = os.path.exists("/usr/bin/google-chrome") or shutil.which("chromium")


@unittest.skipUnless(HAVE_CHROME, "no Chrome")
class BrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw, cls.browser = chrome()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, srv, tape_hint=None):
        page = self.browser.new_page(viewport={"width": 1360, "height": 860})
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(srv.url)
        page.wait_for_selector(".paper")
        page.wait_for_function("document.querySelector('.printer.ok') !== null")
        return page

    def doc(self, page):
        return json.loads(page.evaluate("localStorage.getItem('merkelapp.draft')"))

    def texts(self, page):
        return [[i.get("text") or i.get("data") or i.get("char") for i in s["items"]] for s in self.doc(page)["segments"]]

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def test_type_add_codes_row_and_print(self):
        with Server(tape=24, colour="yellow") as srv:
            p = self.open(srv)
            self.assertIn("gul", p.inner_text(".printer"))
            p.keyboard.type("Strøm")
            p.keyboard.press("Enter")
            p.keyboard.type("kontor")
            p.click("text=QR-kode")
            p.fill(".inspector input.grow", "https://example.org")
            p.click(".add-seg")
            p.keyboard.type("Nettverk")
            p.click("text=Strekkode")
            p.wait_for_selector(".checksum.ok")
            self.assertEqual(self.texts(p), [["Strøm\nkontor", "https://example.org"], ["Nettverk", "12345678"]])
            self.assertEqual(self.doc(p)["tape"], 24)
            self.assertIn("2 biter", p.inner_text("button.primary"))
            p.click(".cut")                                             # keep both labels together
            self.assertNotIn("biter", p.inner_text("button.primary"))
            p.click("button.primary")
            p.wait_for_selector(".toast.ok")
            job = srv.state["jobs"][0]
            self.assertEqual(len(job["images"]), 1)
            self.assertEqual(job["images"][0].height, 170)
            p.wait_for_selector(".library .entry")
            self.assertIn("Strøm kontor", p.inner_text(".library"))

    def test_text_edit_undo_and_delete(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.keyboard.type("Hei")
            p.keyboard.press("Escape")
            p.click(".hit.text")                                        # select, then Delete removes it
            p.keyboard.press("Delete")
            self.assertEqual(self.texts(p), [[]])
            p.keyboard.press("Control+z")
            self.assertEqual(self.texts(p), [["Hei"]])

    def test_tape_follows_printer_and_wrong_tape_blocks(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.keyboard.type("A")
            p.select_option(".tape-select select", "24")
            p.wait_for_selector(".notice")
            self.assertTrue(p.is_disabled("button.primary"))
            p.click(".notice button")
            p.wait_for_function("!document.querySelector('.notice')")
            self.assertEqual(self.doc(p)["tape"], 12)
            self.assertFalse(p.is_disabled("button.primary"))

    def test_template_and_image(self):
        with Server(tape=24) as srv:
            p = self.open(srv)
            p.click("text=Maler")
            p.click(".library .entry >> text=Hylle med QR-kode")
            self.assertIn("https://", self.texts(p)[0])
            from PIL import Image
            img = Path(srv.tmp.name) / "logo.png"
            Image.new("RGB", (60, 30), "black").save(img)
            with p.expect_file_chooser() as fc:
                p.click("text=Bilde")
            fc.value.set_files(str(img))
            p.wait_for_function("JSON.parse(localStorage.getItem('merkelapp.draft')).segments.flatMap(s => s.items).some(i => i.type === 'image' && i.src)")
            seg = [s for s in self.doc(p)["segments"] if any(i["type"] == "image" for i in s["items"])][0]
            im = [i for i in seg["items"] if i["type"] == "image"][0]
            self.assertAlmostEqual(im["w"] / im["h"], 2.0, places=1)


if __name__ == "__main__":
    unittest.main()
