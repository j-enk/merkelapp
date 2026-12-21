"""The web app in a real (headless) Chrome against a server with a fake printer."""
import json
import os
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import Server, chrome, fake_google_fonts  # noqa: E402

HAVE_CHROME = os.path.exists("/usr/bin/google-chrome") or shutil.which("chromium")


def wait_until(page, expr, arg=None, timeout=10000):
    """page.wait_for_function() polls with eval() inside the page, which the app's CSP forbids: poll from here."""
    for _ in range(timeout // 50):
        if page.evaluate(expr, arg):
            return
        page.wait_for_timeout(50)
    raise AssertionError("timeout: " + expr)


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
        page.on("console", lambda m: self.errors.append(m.text) if "Content Security Policy" in m.text else None)
        page.wait_for_function = lambda expr, **kw: wait_until(page, expr, **kw)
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
            self.assertIn("2 etiketter", p.inner_text("button.primary"))
            p.click(".cut")                                             # keep both labels together
            self.assertNotIn("etiketter", p.inner_text("button.primary"))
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
            p.click(".hit.hit-text")                                        # select, then Delete removes it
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

    def item(self, page, i=0):
        return self.doc(page)["segments"][0]["items"][i]

    def test_format_selection_and_whole_text(self):
        with Server(tape=24) as srv:
            p = self.open(srv)
            p.keyboard.type("Hei verden")
            p.keyboard.press("Control+Shift+ArrowLeft")                # select "verden"
            p.keyboard.press("Control+b")
            it = self.item(p)
            self.assertEqual(it["text"], "Hei verden")
            self.assertEqual(it["runs"], [{"text": "Hei "}, {"text": "verden", "bold": True}])
            p.keyboard.press("End")
            p.keyboard.type("!")                                        # typed text continues the style before it
            self.assertEqual(self.item(p)["runs"][-1], {"text": "verden!", "bold": True})
            p.keyboard.press("Home")
            p.keyboard.press("Shift+ArrowRight")
            p.keyboard.press("Shift+ArrowRight")
            p.keyboard.press("Shift+ArrowRight")                        # "Hei"
            p.click(".inline", button="right", position={"x": 5, "y": 10})
            # a right click may move the caret; select again and use the menu
            p.keyboard.press("Escape")
            p.click(".hit.hit-text", button="right")
            p.wait_for_selector(".ctx")
            self.assertIn("Hele teksten", p.inner_text(".ctx"))
            p.click(".ctx .font-btn")
            p.click(".font-opts >> text=Liberation Serif")
            p.click(".ctx .tog.italic")
            p.click(".ctx [title='Nederst']")
            it = self.item(p)
            self.assertEqual((it["font"], it["italic"], it["valign"]), ("Liberation Serif", True, "bottom"))
            self.assertEqual(it["runs"], [{"text": "Hei "}, {"text": "verden!", "bold": True}])
            p.keyboard.press("Escape")
            p.wait_for_function("!document.querySelector('.ctx')")
            svg = p.evaluate("import('/static/js/doc.js').then(D => D.segmentSvg(JSON.parse(localStorage.getItem('merkelapp.draft')).segments[0], 24, {print: true}))")
            self.assertIn('font-weight="700">verden!</tspan>', svg)
            self.assertIn('font-family="Liberation Serif"', svg)

    def test_menu_on_selection_while_editing(self):
        with Server(tape=24) as srv:
            p = self.open(srv)
            p.keyboard.type("Kabel A")
            p.keyboard.press("Shift+ArrowLeft")                         # select "A"
            box = p.locator(".inline").bounding_box()
            p.mouse.click(box["x"] + box["width"] - 4, box["y"] + box["height"] / 2, button="right")
            p.wait_for_selector(".ctx")
            self.assertIn("Markert tekst · 1 tegn", p.inner_text(".ctx"))
            p.click(".ctx .tog.underline")
            p.click(".ctx-size button[title='Større']")
            self.assertEqual(p.locator(".ctx .chip.on").count(), 0)     # Auto went off with a size on part of the text
            it = self.item(p)
            self.assertEqual(it["runs"][0], {"text": "Kabel "})
            self.assertTrue(it["runs"][1]["underline"])
            self.assertEqual(it["runs"][1]["size"], it["size"] + 1)
            self.assertFalse(it["autoSize"])
            self.assertTrue(p.is_visible(".inline"))                    # still editing
            p.keyboard.press("Control+z")
            p.keyboard.press("Control+z")
            self.assertNotIn("runs", self.item(p))

    def test_icon_from_collection(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.click(".toolbar >> text=Ikon")
            p.fill(".modal .search input", "stikkontakt")
            p.wait_for_selector(".symbols button[title='mdi:power-socket']")
            p.click(".symbols button[title='mdi:power-socket']")
            it = [i for i in self.doc(p)["segments"][0]["items"] if i["type"] == "icon"][0]
            self.assertEqual(it["ref"], "mdi:power-socket")
            self.assertAlmostEqual(it["w"], it["h"])
            p.click(".inspector >> text=Bytt …")
            p.click(".icon-tabs >> text=Lucide")
            p.fill(".modal .search input", "wifi")
            p.click(".symbols button[title='lucide:wifi']")
            it = [i for i in self.doc(p)["segments"][0]["items"] if i["type"] == "icon"][0]
            self.assertEqual((it["ref"], it["stroke"]), ("lucide:wifi", True))
            p.click(".inspector >> text=Tykk")
            self.assertEqual([i for i in self.doc(p)["segments"][0]["items"] if i["type"] == "icon"][0]["weight"], 2.75)

    def test_start_over_and_undo(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.keyboard.type("Første")
            p.click(".add-seg")
            p.keyboard.type("Andre")
            p.click("text=Start på nytt")
            self.assertEqual(self.texts(p), [[None]])                   # one empty text
            p.keyboard.type("Ny")                                       # ready to type straight away
            self.assertEqual(self.texts(p), [["Ny"]])
            p.keyboard.press("Escape")
            p.keyboard.press("Control+z")
            p.keyboard.press("Control+z")
            self.assertEqual(self.texts(p), [["Første"], ["Andre"]])

    def test_paste_svg_code_and_icon_name(self):
        lock = ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" '
                'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" '
                'class="lucide lucide-lock-icon lucide-lock"><rect width="18" height="11" x="3" y="11" rx="2" ry="2"/>'
                '<path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>')
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.context.grant_permissions(["clipboard-read", "clipboard-write"])
            p.keyboard.type("Skap")
            p.evaluate("t => navigator.clipboard.writeText(t)", lock)
            p.keyboard.press("Control+v")                               # while typing in the text
            p.wait_for_function("JSON.parse(localStorage.getItem('merkelapp.draft')).segments[0].items.some(i => i.type === 'icon')")
            items = self.doc(p)["segments"][0]["items"]
            self.assertEqual(items[0]["text"], "Skap")
            icon = items[1]
            self.assertEqual((icon["type"], icon["stroke"], icon["ref"]), ("icon", True, "lucide:lock"))
            self.assertEqual([n[0] for n in icon["nodes"]], ["rect", "path"])
            p.keyboard.press("Escape")
            p.click(".hit.hit-icon")
            box = p.locator(".hit.hit-icon").bounding_box()            # the selection frame fits the icon
            self.assertAlmostEqual(box["width"], box["height"], delta=2)
            hs = p.locator(".handle").all()
            xs = [h.bounding_box()["x"] for h in hs]
            self.assertAlmostEqual(box["width"], max(xs) - min(xs), delta=3)
            p.wait_for_selector(".checksum.ok")                         # nothing outside the tape
            p.keyboard.press("Escape")
            p.evaluate("t => navigator.clipboard.writeText(t)", "mdi:home")
            p.keyboard.press("Control+v")
            p.wait_for_function("JSON.parse(localStorage.getItem('merkelapp.draft')).segments[0].items.some(i => i.ref === 'mdi:home')")

    def test_exact_row_and_preview_before_print(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.keyboard.type("A")
            p.click(".add-seg")
            p.keyboard.type("B")
            p.click(".add-seg")
            p.keyboard.type("C")
            p.click(".cut >> nth=1")                                    # B and C hang together
            p.click("text=Som utskrift")
            p.wait_for_function("document.querySelectorAll('.row img.thumb-img').length === 3")
            p.click("text=Som utskrift")
            p.check("text=Forhåndsvis")
            p.click("button.primary")
            p.wait_for_selector(".modal.preview")
            p.wait_for_function("document.querySelectorAll('.preview-strip img').length === 3")
            self.assertEqual(p.locator(".preview-piece").count(), 2)
            self.assertEqual(p.locator(".preview-cut").count(), 1)
            self.assertEqual(srv.state["jobs"], [])                     # nothing printed yet
            p.click(".modal.preview button.primary")
            p.wait_for_selector(".toast.ok")
            self.assertEqual(len(srv.state["jobs"][0]["images"]), 2)
            self.assertFalse(p.is_visible(".modal.preview"))

    def test_google_font(self):
        undo = fake_google_fonts()
        try:
            with Server(tape=12) as srv:
                p = self.open(srv)
                p.keyboard.type("Hei")
                p.keyboard.press("Escape")
                p.click(".hit.hit-text")
                p.click(".inspector .font-btn")
                p.click(".font-more")
                p.wait_for_selector(".font-row >> text=Testfont")
                p.click(".font-row:has-text('Testfont') >> text=Legg til")
                p.wait_for_function("JSON.parse(localStorage.getItem('merkelapp.draft')).segments[0].items[0].font === 'Testfont'")
                self.assertFalse(p.is_visible(".font-list"))
                self.assertIn("Testfont", p.evaluate("fetch('/api/fonts').then(r => r.json())"))
                r = p.evaluate("fetch('/api/font?family=Testfont').then(r => r.status)")
                self.assertEqual(r, 200)
                from merkelapp import rasterize
                self.assertTrue(any("Testfont" in f for f in rasterize.extra_fonts()))   # print sees it at once
        finally:
            undo()


if __name__ == "__main__":
    unittest.main()
