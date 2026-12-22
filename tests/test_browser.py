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

    def open_phone(self, srv, width=390, height=760):
        ctx = self.browser.new_context(viewport={"width": width, "height": height}, is_mobile=True, has_touch=True)
        self.addCleanup(ctx.close)
        self.errors = []
        p = ctx.new_page()
        p.on("pageerror", lambda e: self.errors.append(str(e)))
        p.goto(srv.url)
        p.wait_for_selector(".printer.ok")
        return p

    def outside(self, page):
        """Buttons and fields of the page that stick out of the screen (the row of labels may scroll)."""
        return page.evaluate("""() => [...document.querySelectorAll('.app button, .app input, .app select')].filter(e => {
            const r = e.getBoundingClientRect();
            return r.width && !e.closest('.row-scroll') && (r.left < 0 || r.top < 0 || r.right > innerWidth + 1 || r.bottom > innerHeight + 1);
          }).map(e => e.title || e.textContent || e.className)
          .concat(document.documentElement.scrollWidth > innerWidth ? ['the page is wider than the screen'] : [])""")

    def test_phone_everything_fits_and_the_label_stays_put(self):
        for size in ((390, 760), (360, 600), (800, 360)):
            with self.subTest(size=size), Server(tape=24, colour="yellow") as srv:
                p = self.open_phone(srv, *size)
                p.keyboard.type("Hylle")
                p.keyboard.press("Escape")
                heights = {p.evaluate("document.querySelector('.stage').clientHeight")}
                self.assertEqual(self.outside(p), [])
                for kind in ("QR-kode", "Ramme", "Tekst"):
                    p.tap(f".toolbar >> text={kind}")
                    if kind == "Tekst":
                        p.keyboard.type("A1")
                        p.keyboard.press("Escape")
                        p.locator(".hit-text").first.dispatch_event("pointerdown")
                    p.wait_for_selector(".inspector .danger")
                    self.assertEqual(self.outside(p), [], kind)
                    heights.add(p.evaluate("document.querySelector('.stage').clientHeight"))
                self.assertLessEqual(max(heights) - min(heights), 1)
                p.close()

    def test_phone_print_options_history_and_menus(self):
        with Server(tape=24) as srv:
            p = self.open_phone(srv)
            p.keyboard.type("Hylle")
            p.tap("[title='Valg for utskriften']")
            p.tap("[title=Flere]")
            self.assertIn("2 etiketter", p.inner_text(".bottom .primary"))
            r = p.locator(".bottom .primary").bounding_box()
            p.touchscreen.tap(r["x"] + r["width"] / 2, r["y"] + 10)        # only closes the menu
            p.wait_for_selector(".print-options", state="detached")
            p.wait_for_timeout(300)
            self.assertEqual(p.locator(".toast").count(), 0)
            p.tap(".bottom .primary")
            p.wait_for_selector(".toast.ok")
            p.tap("[title=Meny]")
            p.tap(".menu >> text=Start på nytt")
            self.assertFalse(p.is_visible(".library"))
            p.tap("[title='Historikk og maler']")
            p.tap(".library .entry .meta")
            p.wait_for_selector(".library", state="hidden")
            p.wait_for_selector(".hit-text")
            self.assertEqual(self.texts(p), [["Hylle"]])
            p.tap("[title='Valg for etiketten']")
            p.tap(".menu >> text=Dupliser")
            self.assertEqual(self.texts(p), [["Hylle"], ["Hylle"]])

    def test_phone_keyboard_composes_words(self):
        with Server(tape=24) as srv:
            p = self.open_phone(srv)
            ime = p.context.new_cdp_session(p)

            def compose(word):
                for i in range(1, len(word) + 1):
                    ime.send("Input.imeSetComposition", {"text": word[:i], "selectionStart": i, "selectionEnd": i})

            p.tap(".paper")                                      # an empty label: one tap is enough
            p.wait_for_selector(".inline:focus")
            p.set_viewport_size({"width": 390, "height": 430})   # the keyboard is up
            p.wait_for_selector(".bottom", state="hidden")
            self.assertEqual(self.outside(p), [])
            compose("Boks")
            p.wait_for_function("localStorage.getItem('merkelapp.draft').includes('Boks')")     # before the word is done
            ime.send("Input.insertText", {"text": "Boks"})
            p.keyboard.press("Enter")
            compose("Hylle")
            ime.send("Input.insertText", {"text": "Hylle"})
            p.keyboard.type(" A1")
            p.keyboard.press("Backspace")
            self.assertEqual(self.texts(p), [["Boks\nHylle A"]])
            compose("99")                                        # finished by a tap somewhere else
            p.touchscreen.tap(30, 240)
            p.wait_for_selector(".inline", state="detached")
            self.assertEqual(self.texts(p), [["Boks\nHylle A99"]])
            p.set_viewport_size({"width": 390, "height": 760})
            p.wait_for_selector(".bottom .primary:enabled")

    def test_phone_editing_takes_the_focus_during_the_tap(self):
        # iPhones open the keyboard only then
        with Server(tape=24) as srv:
            p = self.open_phone(srv)
            p.keyboard.type("Hylle")
            p.touchscreen.tap(20, 400)
            p.evaluate("addEventListener('click', () => { window.F = document.activeElement.className; })")
            for button in (".toolbar >> text=Tekst", ".add-seg"):
                p.tap(button)
                self.assertEqual(p.evaluate("F"), "kb-hold", button)
                p.wait_for_selector(".inline:focus")

    def test_phone_handles_can_be_hit_with_a_finger(self):
        with Server(tape=24) as srv:
            p = self.open_phone(srv)
            p.tap(".toolbar >> text=QR-kode")
            p.wait_for_selector(".handle.h-br")
            before = self.doc(p)["segments"][0]["items"][0]["w"]
            r = p.locator(".handle.h-br").bounding_box()
            x, y = r["x"] + r["width"] / 2 + 12, r["y"] + r["height"] / 2 + 12      # beside the visible handle
            p.mouse.move(x, y)
            p.mouse.down()
            p.mouse.move(x - 40, y - 40, steps=4)
            p.mouse.up()
            self.assertLess(self.doc(p)["segments"][0]["items"][0]["w"], before - 1)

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

    # ---- many labels from a list, a table or a series

    def test_list_becomes_labels_and_prints(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.keyboard.type("Krydder")
            p.click("text=Flere etiketter …")
            self.assertTrue(p.is_disabled(".bulk button.primary"))
            p.fill(".bulk textarea", "Salt, grovt\n\nPepper\n  Kanel ")
            self.assertIn("Lag 3 etiketter", p.inner_text(".bulk button.primary"))
            p.click(".bulk button.primary")
            self.assertEqual(self.texts(p), [["Salt, grovt"], ["Pepper"], ["Kanel"]])
            self.assertEqual(self.doc(p)["cuts"], [True, True])
            length = sum(p.evaluate("import('/static/js/doc.js').then(D => JSON.parse(localStorage.getItem('merkelapp.draft')).segments.map(D.segLength))"))
            self.assertEqual(p.inner_text(".tape-use b"), f"{round(length / 10)} cm" if length >= 95 else f"{length / 10:.1f} cm".replace(".", ","))
            p.click("button.primary")
            p.wait_for_selector(".toast.ok >> text=skrevet ut")
            self.assertEqual(len(srv.state["jobs"][0]["images"]), 3)
            p.keyboard.press("Control+z")
            self.assertEqual(self.texts(p), [["Krydder"]])

    def test_csv_fills_fields_in_text_and_qr(self):
        with Server(tape=24) as srv:
            p = self.open(srv)
            p.keyboard.type("{Navn}")
            p.keyboard.press("Enter")
            p.keyboard.type("Hylle {hylle} nr {nr}")
            p.click("text=QR-kode")
            p.fill(".inspector input.grow", "https://x.no/{hylle}")
            p.click(".add-seg")
            p.keyboard.type("Sist")
            p.click(".thumb >> nth=0")
            p.click("text=Flere etiketter …")
            path = Path(srv.tmp.name) / "liste.csv"
            path.write_bytes('hylle;navn\r\nA1;"Bolter; små"\r\nB2;Skruer på lager med langt navn\r\n'.encode("cp1252"))   # as Excel saves it
            p.set_input_files(".bulk input[type=file]", str(path))
            p.wait_for_selector(".bulk button.primary:enabled >> text=Lag 2 etiketter")
            self.assertEqual(p.locator(".bulk-msg").count(), 0)
            p.click(".bulk button.primary")
            self.assertEqual(self.texts(p), [["Bolter; små\nHylle A1 nr 1", "https://x.no/A1"],
                                             ["Skruer på lager med langt navn\nHylle B2 nr 2", "https://x.no/B2"], ["Sist"]])
            self.assertEqual(self.doc(p)["cuts"], [True, True])
            p.wait_for_selector(".checksum.ok")                         # the codes can be read
            for s in self.doc(p)["segments"][:2]:                       # the QR code moved along with the text
                t, q = s["items"]
                self.assertGreater(q["x"], t["x"] + t["w"])

    def test_series_and_limits(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.click("text=Flere etiketter …")
            p.click(".bulk >> text=Nummerserie")
            p.fill("[name=before]", "Kabel ")
            p.fill("[name=from]", "08")
            p.fill("[name=to]", "11")
            p.keyboard.press("Control+Enter")                           # makes the labels, does not print
            self.assertEqual(self.texts(p), [["Kabel 08"], ["Kabel 09"], ["Kabel 10"], ["Kabel 11"]])
            self.assertEqual(srv.state["jobs"], [])
            p.click("text=Flere etiketter …")
            p.fill(".bulk textarea", "\n".join(f"L{i}" for i in range(101)))
            self.assertIn("Høyst 100", p.inner_text(".bulk-msg.error"))
            self.assertTrue(p.is_disabled(".bulk button.primary"))
            p.keyboard.press("Escape")
            self.assertEqual(p.locator(".bulk").count(), 0)

    def test_bulk_functions(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            js = lambda body, arg=None: p.evaluate("a => import('/static/js/bulk.js').then(B => { %s })" % body, arg)  # noqa: E731
            ser = "try { return B.series(...a).map(r => r[0]); } catch (e) { return e.message; }"
            self.assertEqual(js(ser, ["A1", "B3"]), ["A1", "A2", "A3", "B1", "B2", "B3"])
            self.assertEqual(js(ser, ["3", "1"]), ["3", "2", "1"])
            self.assertEqual(js(ser, ["a", "c", "", "-x"]), ["a-x", "b-x", "c-x"])
            for bad in (["1", "101"], ["A", "3"], ["", "5"], ["A1", "Z9"], ["1", "999999999"]):
                self.assertIsInstance(js(ser, bad), str, bad)
            table = "return B.parseTable(a, B.detectDelimiter(a))"
            self.assertEqual(js(table, 'A\t"to\nlinjer"\tsa ""hei""\r\nB\t\tC\r\n'), [["A", "to\nlinjer", 'sa ""hei""'], ["B", "", "C"]])
            self.assertEqual(js(table, "Salt; grovt\nPepper"), [["Salt; grovt"], ["Pepper"]])
            self.assertEqual(js("return B.parseTable(a, ',')", '"1,5 ""tommer""",x'), [['1,5 "tommer"', "x"]])
            fill = """return import('/static/js/doc.js').then(D => { const s = D.newSegment(12); s.items[0].text = a.text;
                      s.items[0].runs = a.runs; const r = B.makeLabels(s, 12, a.rows, a.header);
                      return { texts: r.segments.map(x => x.items[0].text), runs: r.segments[0].items[0].runs || null, missing: r.missing }; })"""
            r = js(fill, {"text": "{navn}: {antall}", "runs": [{"text": "{navn}", "bold": True}, {"text": ": {antall}"}],
                          "rows": [["Mutter", "4"], ["{antall}", ""]], "header": None})
            self.assertEqual(r["texts"], ["Mutter: 4", "{antall}: "])   # values are not filled in again
            self.assertEqual(r["runs"], [{"text": "Mutter", "bold": True}, {"text": ": 4"}])
            r = js(fill, {"text": "{navn} {pris}", "runs": None, "rows": [["x"]], "header": ["Navn"]})
            self.assertEqual((r["texts"], r["missing"]), (["x {pris}"], ["pris"]))
            r = js(fill, {"text": "Fast", "runs": None, "rows": [["Jul", "Pynt"]], "header": None})
            self.assertEqual(r["texts"], ["Jul\nPynt"])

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

    # ---- found in code review: each of these failed before the fix

    def photo(self, w=600, h=200):
        import io
        from PIL import Image
        img = Image.new("RGB", (w, h), "white")
        img.paste("black", (0, 0, w // 2, h))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return {"name": "bilde.png", "mimeType": "image/png", "buffer": buf.getvalue()}

    def test_reprint_waits_for_the_codes(self):
        """A QR code that this page has not fetched yet must not be printed as a placeholder box."""
        with Server(tape=24) as srv:
            p = self.open(srv)
            p.click("text=QR-kode")
            p.fill(".inspector input.grow", "https://example.org/gammel")
            p.wait_for_selector(".checksum.ok")
            p.click("button.primary")
            p.wait_for_selector(".library .entry")
            p.click(".restart")
            p.reload()
            p.wait_for_selector(".printer.ok")
            p.hover(".library .entry")
            p.click(".library .entry button[title='Skriv ut igjen']")
            p.wait_for_selector(".toast.ok >> text=skrevet ut")
            a, b = [j["images"][0] for j in srv.state["jobs"]]
            self.assertEqual(a.tobytes(), b.tobytes())

    def test_print_button_recovers_when_the_connection_drops(self):
        import threading
        with Server(tape=12) as srv:
            go = threading.Event()
            srv.printer.print_fn = lambda *a: (go.wait(20), "ferdig")[1]
            p = self.browser.new_page(viewport={"width": 1360, "height": 860})
            self.errors = []
            p.add_init_script("const W = WebSocket; window.socks = []; window.WebSocket = class extends W { constructor(...a) { super(...a); socks.push(this); } }")
            p.goto(srv.url)
            p.wait_for_selector(".printer.ok")
            p.keyboard.type("Hei")
            p.click("button.primary")
            p.wait_for_selector("button.primary:disabled")
            p.evaluate("socks[0].close()")
            p.wait_for_selector(".toast.error >> text=Mistet kontakten", timeout=5000)
            p.wait_for_selector("button.primary:enabled", timeout=5000)
            go.set()

    def test_preview_prints_once_and_cancel_does_not_print(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.keyboard.type("Hei")
            p.click("text=Forhåndsvis")
            for key, jobs in (("cancel", 0), ("Enter", 1), ("Control+Enter", 2)):
                p.click("footer button.primary")
                p.wait_for_selector(".modal.preview")
                if key == "cancel":
                    p.focus(".preview-actions .btn >> text=Avbryt")
                    p.keyboard.press("Enter")
                else:
                    p.keyboard.press(key)
                p.wait_for_selector(".modal.preview", state="detached")
                p.wait_for_timeout(700)
                self.assertEqual(len(srv.state["jobs"]), jobs, key)
                self.assertEqual(p.locator(".toast.error").count(), 0, key)

    def test_keys_do_not_reach_the_label_behind_a_dialog(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.keyboard.type("Hei")
            p.keyboard.press("Escape")
            p.click(".hit.hit-text")
            p.click(".menu-wrap button")
            p.click(".menu >> text=Forhåndsvisning")
            p.keyboard.press("Delete")
            self.assertEqual(self.texts(p), [["Hei"]])
            p.keyboard.press("Escape")
            p.wait_for_selector(".modal", state="detached", timeout=3000)

    def test_picture_can_be_undone(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.keyboard.type("Hei")
            p.set_input_files("input[accept='image/*']", files=[self.photo()])
            p.wait_for_function("(JSON.parse(localStorage.getItem('merkelapp.draft')).segments[0].items[1] || {}).src > ''")
            p.click("button[title^=Angre]")
            p.wait_for_timeout(400)
            self.assertEqual([i["type"] for i in self.doc(p)["segments"][0]["items"]], ["text"])
            p.click("button[title^='Gjør om']")
            p.wait_for_timeout(400)
            self.assertEqual([i["type"] for i in self.doc(p)["segments"][0]["items"]], ["text", "image"])

    def test_undo_goes_past_a_tape_change(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.keyboard.type("Hei")
            p.keyboard.press("Escape")
            p.click("text=QR-kode")
            srv.state["tape"] = 24
            p.wait_for_function("JSON.parse(localStorage.getItem('merkelapp.draft')).tape === 24")
            p.click("button[title^=Angre]")
            p.wait_for_timeout(300)
            d = self.doc(p)
            self.assertEqual((d["tape"], [i["type"] for i in d["segments"][0]["items"]]), (24, ["text"]))

    def test_pictures_in_all_labels_follow_the_tape(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.set_input_files("input[accept='image/*']", files=[self.photo()])
            p.wait_for_function("(JSON.parse(localStorage.getItem('merkelapp.draft')).segments[0].items[0] || {}).src > ''")
            p.click(".add-seg")
            srv.state["tape"] = 24
            size = """import('/static/js/doc.js').then(async D => { const it = JSON.parse(localStorage.getItem('merkelapp.draft')).segments[0].items[0];
                      const i = new Image(); i.src = it.src; await i.decode(); return [i.height, Math.round(it.h / D.DOT)]; })"""
            p.wait_for_function("JSON.parse(localStorage.getItem('merkelapp.draft')).tape === 24")
            p.wait_for_timeout(700)
            got, want = p.evaluate(size)
            self.assertEqual(got, want)

    def test_pictures_with_the_same_id_settle(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.set_input_files("input[accept='image/*']", files=[self.photo()])
            p.wait_for_function("(JSON.parse(localStorage.getItem('merkelapp.draft')).segments[0].items[0] || {}).src > ''")
            p.evaluate("""() => { const d = JSON.parse(localStorage.getItem('merkelapp.draft')), s = JSON.parse(JSON.stringify(d.segments[0]));
                          s.items[0].h /= 2; s.items[0].w /= 2; d.segments.push(s); d.cuts.push(true);
                          localStorage.setItem('merkelapp.draft', JSON.stringify(d)); }""")
            p.reload()
            p.wait_for_selector(".thumb >> nth=1")
            p.wait_for_timeout(900)
            a = [s["items"][0]["_key"] for s in self.doc(p)["segments"]]
            p.wait_for_timeout(500)
            self.assertEqual(a, [s["items"][0]["_key"] for s in self.doc(p)["segments"]])
            self.assertEqual([k.split("|")[1] for k in a], [f"{s['items'][0]['h']:.2f}" for s in self.doc(p)["segments"]])

    def test_a_picture_can_be_stretched(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.set_input_files("input[accept='image/*']", files=[self.photo()])
            p.wait_for_function("(JSON.parse(localStorage.getItem('merkelapp.draft')).segments[0].items[0] || {}).src > ''")
            before = self.doc(p)["segments"][0]["items"][0]["w"]
            h = p.locator(".handle.h-r").bounding_box()
            p.mouse.move(h["x"] + 3, h["y"] + 3)
            p.mouse.down()
            p.mouse.move(h["x"] - 100, h["y"] + 3, steps=4)
            p.mouse.up()
            p.wait_for_timeout(600)
            self.assertLess(self.doc(p)["segments"][0]["items"][0]["w"], before - 2)

    def test_large_and_broken_pictures(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.set_input_files("input[accept='image/*']", files=[self.photo(6000, 4000)])
            p.wait_for_function("(JSON.parse(localStorage.getItem('merkelapp.draft')).segments[0].items[0] || {}).src > ''")
            w = p.evaluate("""(async () => { const i = new Image(); i.src = JSON.parse(localStorage.getItem('merkelapp.draft')).segments[0].items[0].orig;
                              await i.decode(); return i.width; })()""")
            self.assertLessEqual(w, 2000)
            p.set_input_files("input[accept='image/*']", files=[{"name": "x.heic", "mimeType": "image/heic", "buffer": b"nope"}])
            p.wait_for_selector(".toast.error >> text=x.heic", timeout=3000)

    def test_two_ptouch_files_at_once(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.set_input_files("input[accept='.lbx']", files=[{"name": n + ".lbx", "mimeType": "application/zip", "buffer": lbx_bytes(n)} for n in ("En", "To")])
            p.wait_for_selector(".toast >> text=Importert: To.lbx")
            self.assertEqual(self.texts(p), [["En"], ["To"]])

    def test_removing_an_earlier_label_keeps_the_current(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            for i, t in enumerate(("A", "B", "C", "D")):
                if i:
                    p.click(".add-seg")
                p.keyboard.type(t)
            p.click(".thumb >> nth=2")
            p.click(".thumb >> nth=0", button="right")
            p.click(".menu >> text=Fjern etiketten")
            self.assertIn("C", p.inner_text(".thumb.cur"))

    def test_label_length_stays_sane(self):
        with Server(tape=12) as srv:
            p = self.open(srv)
            p.keyboard.type("Hei")
            p.keyboard.press("Escape")
            p.click(".stage", position={"x": 5, "y": 5})
            for typed, want in (("-5", 5), ("99999", 1000)):
                p.fill(".inspector input[type=number]", typed)
                p.keyboard.press("Tab")
                self.assertEqual(self.doc(p)["segments"][0]["length"], want)


def lbx_bytes(text):
    import tempfile
    from merkelapp.ptouch import lbx
    from merkelapp.ptouch.model import Box, Label, TextObject
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "a.lbx"
        lbx.save(Label(tape_mm=12, objects=[TextObject(box=Box(6, 4, 40, 20), text=text)]), path)
        return path.read_bytes()


if __name__ == "__main__":
    unittest.main()
