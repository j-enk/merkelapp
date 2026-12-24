"""Labels without the app: the engine against the browser, the API with keys, the command line, MCP, and the app's dialogs."""
import asyncio
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("MERKELAPP_DATA", tempfile.mkdtemp(prefix="merkelapp-unit-"))

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from helpers import Server, chrome, fake_printer  # noqa: E402
from merkelapp import engine, keys, labels, store  # noqa: E402
from merkelapp.server import create_app  # noqa: E402
from test_browser import HAVE_CHROME  # noqa: E402

HAVE_MCP = importlib.util.find_spec("mcp") is not None
ROOT = Path(__file__).resolve().parent.parent
SCREW = {"template": "skrue", "labels": [{"values": {"mål": "4×30", "type": "Treskrue"}}]}


class Fresh(unittest.TestCase):
    """A server object with an empty data folder."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        old = os.environ["MERKELAPP_DATA"]
        os.environ["MERKELAPP_DATA"] = self.tmp.name
        self.addCleanup(os.environ.__setitem__, "MERKELAPP_DATA", old)
        self.printer, self.state = fake_printer(12)
        self.app = create_app(printer=self.printer, token="secret", start_polling=False)

    def client(self, key=None, ip="192.168.1.20", host="pi.lan:8765"):
        h = {"Host": host, **({"Authorization": f"Bearer {key}"} if key else {})}
        return TestClient(self.app, client=(ip, 5000), headers=h, follow_redirects=False)


class MakeTest(Fresh):
    def make(self, loaded=12, **body):
        return self.app.state.drafts.make(body, {"tape": loaded})

    def test_template_fields_are_filled(self):
        r = self.make(**SCREW)
        self.assertEqual((r["labels"], r["tape"], r["text"], r["findings"]), (1, 12, "4×30 Treskrue", []))
        doc = self.app.state.drafts.get(r["id"])["doc"]
        runs = next(i for i in doc["segments"][0]["items"] if i["type"] == "text")["runs"]
        self.assertTrue(runs[0]["bold"] and "4×30" in runs[0]["text"])              # looks like the field did
        self.assertFalse(runs[-1].get("bold"))

    def test_tape_follows_the_printer_and_can_be_chosen(self):
        self.assertEqual(self.make(24, **SCREW)["tape"], 24)
        self.assertEqual(self.make(24, **SCREW, tape=9)["tape"], 9)
        self.assertEqual(self.make(None, labels=[{"text": "x"}])["tape"], 12)

    def test_what_is_not_possible_is_explained(self):
        for body, part in [
            ({"template": "skrue", "labels": [{"values": {"mål": "4×30"}}]}, "type"),
            ({"template": "skrue", "labels": [{"values": {"mål": "x", "type": "y", "farge": "z"}}]}, "farge"),
            ({"template": "skrue", "labels": [{"text": "x"}]}, "mål, type"),
            ({"template": "finnes ikke", "labels": [{}]}, "Skrue"),
            ({"labels": [{}]}, "tom"), ({"labels": []}, "minst én"), ({"labels": [{"text": "x"}] * 101}, "100"),
            ({"labels": [{"text": "x", "farge": "rød"}]}, "farge"), ({"labels": [{"barcode": "blåbær"}]}, "æ, ø og å"),
            ({"labels": [{"icon": "qqqqq"}]}, "ikon"), ({"labels": [{"text": "x"}], "tape": 13}, "tape"),
            ({"labels": [{"text": "x"}], "history": "../../etc/passwd"}, "historikken"),
            ({"template": "kabel-", "labels": ["x"]}, "Fant ikke"), ({"labels": ["x"]}, "objekt"),
            ({"labels": [{"text": "x" * 501}]}, "500"), ({"labels": [{"text": "W" * 500}]}, "for lang"),
        ]:
            with self.assertRaises(ValueError) as e:
                self.make(**body)
            self.assertIn(part, str(e.exception))

    def test_from_the_history_with_another_text(self):
        first = self.make(labels=[{"text": "4×30", "icon": "mdi:nail"}])
        self.app.state.drafts.print(first["id"], self.printer)
        hid = store.history()[0]["id"]
        again = self.make(history=hid, labels=[{"text": "5×60"}])
        items = self.app.state.drafts.get(again["id"])["doc"]["segments"][0]["items"]
        self.assertEqual([i.get("text") or i.get("ref") for i in items], ["mdi:nail", "5×60"])
        self.assertEqual(self.make(history=hid, labels=[{}])["text"], "4×30")

    def test_label_text_is_not_markup(self):
        r = self.make(labels=[{"text": '</text><image href="file:///etc/passwd"/>', "qr": '"><script>'}])
        self.assertNotIn("<image", self.app.state.drafts.get(r["id"])["svgs"][0])

    def test_an_icon_replaces_the_one_in_the_template(self):
        r = self.make(template="verktøy", labels=[{"values": {"navn": "Tenger"}, "icon": "tang"}])
        self.assertEqual(self.app.state.drafts.get(r["id"])["doc"]["segments"][0]["items"][0]["ref"], "mdi:pliers")
        with self.assertRaises(labels.LabelError):
            self.make(template="kabelmerke", labels=[{"icon": "tang"}])

    def test_only_what_was_shown_is_printed_and_only_once(self):
        d = self.app.state.drafts
        r = self.make(**SCREW)
        shown = d.get(r["id"])["images"][0].tobytes()
        d.print(r["id"], self.printer)
        self.assertEqual(self.state["jobs"][0]["images"][0].tobytes(), shown)
        with self.assertRaisesRegex(ValueError, "allerede"):
            d.print(r["id"], self.printer)
        d.print(r["id"], self.printer, again=True)
        for bad in (dict(copies=0), dict(copies=101)):
            with self.assertRaises(ValueError):
                d.print(r["id"], self.printer, again=True, **bad)
        with self.assertRaises(ValueError):
            d.print("finnes-ikke", self.printer)
        self.assertEqual(len(self.state["jobs"]), 2)

    def test_the_cassette_is_checked_again_when_printing(self):
        r = self.make(**SCREW)
        self.state["tape"] = 24
        with self.assertRaisesRegex(ValueError, "24 mm"):
            self.app.state.drafts.print(r["id"], self.printer)
        self.assertEqual(self.state["jobs"], [])
        self.state["tape"] = 12                                    # nothing was printed, so the first try does not count
        self.app.state.drafts.print(r["id"], self.printer)

    def test_a_label_that_failed_on_the_way_is_not_sent_again_by_itself(self):
        r = self.make(**SCREW)

        def fail(*a):
            raise RuntimeError("Skriveren meldte ikke fra om at utskriften var ferdig. Sjekk etiketten.")
        good, self.printer.print_fn = self.printer.print_fn, fail
        with self.assertRaisesRegex(RuntimeError, "Sjekk etiketten"):
            self.app.state.drafts.print(r["id"], self.printer)
        self.printer.print_fn = good
        with self.assertRaisesRegex(ValueError, "allerede"):
            self.app.state.drafts.print(r["id"], self.printer)

    def test_old_drafts_are_forgotten(self):
        first = self.make(labels=[{"text": "0"}])["id"]
        for i in range(labels.MAX_DRAFTS):
            self.make(labels=[{"text": str(i)}])
        with self.assertRaises(KeyError):
            self.app.state.drafts.get(first)


class KeyTest(Fresh):
    def test_a_key_opens_labels_and_nothing_else(self):
        k = keys.create("PC", False)
        c = self.client(k["key"])
        self.assertEqual(c.get("/api/status").status_code, 200)
        self.assertEqual(c.get("/api/templates/fields").json()[0]["fields"], ["mål", "type"])
        r = c.post("/api/labels", json=SCREW)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(Image.open(io.BytesIO(c.get(f"/api/labels/{r.json()['id']}/png").content)).format, "PNG")
        for method, path in [("GET", "/"), ("GET", "/api/history"), ("GET", "/api/keys"), ("POST", "/api/keys"),
                             ("GET", "/api/templates"), ("POST", "/api/templates"), ("PATCH", f"/api/keys/{k['id']}"),
                             ("GET", "/api/labels/../keys"), ("GET", "/api/labelsx")]:
            self.assertIn(c.request(method, path, json={"print": True}).status_code, (403, 404), path)
        local = self.client(k["key"], ip="127.0.0.1", host="127.0.0.1:8765")       # nor more on this computer
        self.assertEqual(local.get("/api/keys").status_code, 403)

    def test_printing_needs_permission_and_can_be_withdrawn(self):
        k = keys.create("PC", False)
        c = self.client(k["key"])
        did = c.post("/api/labels", json=SCREW).json()["id"]
        self.assertEqual(c.post(f"/api/labels/{did}/print", json={}).status_code, 403)
        self.assertEqual(self.state["jobs"], [])
        keys.set_print(k["id"], True)
        self.assertEqual(c.post(f"/api/labels/{did}/print", json={}).status_code, 200)
        self.assertEqual(c.post(f"/api/labels/{did}/print", json={}).status_code, 409)
        self.assertEqual(len(self.state["jobs"]), 1)
        keys.delete(k["id"])
        self.assertEqual(c.get("/api/status").status_code, 401)

    def test_wrong_keys(self):
        keys.create("PC", True)
        for h in ("Bearer nei", "Bearer ", "Bearer", "Basic c2VjcmV0", "", "Bearer secret", "Bearer ø"):
            c = self.client()
            r = c.get("/api/status", headers={"Authorization": h.encode("utf-8")})
            self.assertEqual(r.status_code, 401, h)
        self.assertEqual(self.client().get("/api/status").status_code, 401)

    def test_the_file_holds_no_key_and_is_private(self):
        k = keys.create("PC", True)
        f = Path(self.tmp.name) / "keys.json"
        self.assertNotIn(k["key"], f.read_text())
        self.assertEqual(f.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("hash", json.dumps(keys.listing()))

    def test_mcp_needs_a_key_on_this_computer_too(self):
        c = self.client(ip="127.0.0.1", host="127.0.0.1:8765")
        self.assertEqual(c.post("/mcp", json={}).status_code, 401)

    def test_the_program_can_be_fetched_without_a_key(self):
        r = self.client().get("/cli")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.text.startswith("#!/usr/bin/env python3"))
        self.assertEqual(self.client().get("/cli/../api/keys").status_code, 401)

    def test_other_web_sites_are_refused_with_a_key_too(self):
        k = keys.create("PC", True)
        r = self.client(k["key"]).get("/api/status", headers={"Origin": "http://evil.test"})
        self.assertEqual(r.status_code, 403)


class WithoutMcpTest(Fresh):
    def test_the_server_works_without_the_sdk(self):
        from unittest import mock
        from merkelapp import mcp_server
        with mock.patch.object(mcp_server, "available", return_value=False):
            self.app = create_app(printer=self.printer, token="secret", start_polling=False)
        k = keys.create("PC", True)
        self.assertEqual(self.client(k["key"]).post("/mcp", json={}).status_code, 404)
        self.assertFalse(self.client(ip="127.0.0.1", host="127.0.0.1:8765").get("/api/keys").json()["mcp"])


class CliTest(unittest.TestCase):
    def test_from_connect_to_print(self):
        with Server(tape=12) as s, tempfile.TemporaryDirectory() as home:
            k = keys.create("PC", True)
            env = {**os.environ, "XDG_CONFIG_HOME": home, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8", "MERKELAPP_DATA": home}

            def run(*args, **extra):
                r = subprocess.run([sys.executable, "-m", "merkelapp", *args], capture_output=True, text=True, encoding="utf-8",
                                   env={**env, **extra}, cwd=home, timeout=60)
                return r.returncode, r.stdout + r.stderr
            code, out = run("connect", s.url, MERKELAPP_KEY="feil")
            self.assertEqual(code, 1, out)
            self.assertFalse((Path(home) / "merkelapp" / "client.json").exists())
            code, out = run("connect", s.url, MERKELAPP_KEY=k["key"])
            self.assertEqual(code, 0, out)
            self.assertEqual((Path(home) / "merkelapp" / "client.json").stat().st_mode & 0o777, 0o600)
            self.assertIn("Skrue  (12 mm)  felt: mål, type", run("templates")[1])
            self.assertEqual(run("status")[0], 0)

            fill = ("--mal", "skrue", "--sett", "mål=4×30", "--sett", "type=Treskrue")
            code, out = run("print", *fill, "--dry-run")
            self.assertEqual((code, s.state["jobs"]), (0, []), out)
            code, out = run("print", *fill, "--antall", "2")
            self.assertEqual((code, len(s.state["jobs"]), s.state["jobs"][0]["copies"]), (0, 1, 2), out)
            code, out = run("print", "Hylle A1", r"Hylle\nA2", "--qr", "https://example.org/a")
            self.assertEqual((code, len(s.state["jobs"][1]["images"])), (0, 2), out)
            code, out = run("preview", "Hylle A1", "-o", "ut.png")
            self.assertEqual((code, Image.open(Path(home) / "ut.png").format), (0, "PNG"), out)

            self.assertEqual(run("print", "--mal", "skrue", "--sett", "mål=4×30")[0], 3)       # a field is missing
            self.assertEqual(run("print", "x", "--tape", "24")[0], 3)                          # another cassette
            self.assertEqual(run("print", "x", "--sett", "a=b")[0], 2)
            self.assertEqual(run("status", "--server", "http://127.0.0.1:1")[0], 1)
            keys.set_print(k["id"], False)
            self.assertEqual(run("print", "x")[0], 3)
            self.assertEqual(len(s.state["jobs"]), 2)

    def test_the_program_from_the_server_works_alone(self):
        """Fetched from /cli and run without this project or its packages."""
        import urllib.request
        with Server(tape=12) as s, tempfile.TemporaryDirectory() as home:
            f = Path(home) / "merkelapp"
            f.write_bytes(urllib.request.urlopen(s.url + "cli").read())
            f.chmod(0o755)
            env = {"PATH": os.environ["PATH"], "HOME": home, "LANG": "C.UTF-8", "MERKELAPP_URL": s.url}
            r = subprocess.run([str(f), "print", "Hylle Å1"], capture_output=True, text=True, env=env, cwd=home, timeout=60)
            self.assertEqual((r.returncode, len(s.state["jobs"])), (0, 1), r.stderr)
            r = subprocess.run([sys.executable, "-I", "-S", str(f), "status"], capture_output=True, text=True, env=env, timeout=60)     # -S: no packages
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_stored_key_stays_with_its_server(self):
        from merkelapp import cli
        with tempfile.TemporaryDirectory() as home:
            old = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = home
            try:
                cli.config_file().parent.mkdir()
                cli.config_file().write_text(json.dumps({"url": "http://pi:8765", "key": "mk_x"}))
                self.assertEqual(cli.Server(None).key, "mk_x")
                self.assertIsNone(cli.Server("http://annen:8765").key)
            finally:
                os.environ.pop("XDG_CONFIG_HOME") if old is None else os.environ.__setitem__("XDG_CONFIG_HOME", old)


@unittest.skipUnless(HAVE_MCP, "the MCP SDK is not installed")
class McpTest(unittest.TestCase):
    async def talk(self, client, s, may_print):
        """What Claude would do, over any transport."""
        tools = {t.name for t in (await client.list_tools()).tools}
        self.assertEqual(tools, {"printer_status", "list_templates", "search_icons", "search_history", "make_labels", "print_labels"})
        listed = json.loads((await client.call_tool("list_templates", {})).content[0].text)
        self.assertIn("×", listed["rules"])
        self.assertEqual(listed["templates"][0]["fields"], ["mål", "type"])
        bad = await client.call_tool("make_labels", {"labels": [{"values": {"mål": "x"}}], "template": "skrue"})
        self.assertTrue(bad.is_error)
        self.assertIn("type", bad.content[0].text)
        r = await client.call_tool("make_labels", {"labels": SCREW["labels"], "template": "Skrue"})
        self.assertFalse(r.is_error, r)
        info = json.loads(r.content[0].text)
        self.assertEqual((r.content[1].type, r.content[1].mime_type), ("image", "image/png"))
        self.assertEqual(info["link"], f"{s.url}?etikett={info['id']}")
        before = len(s.state["jobs"])
        p = await client.call_tool("print_labels", {"id": info["id"]})
        self.assertEqual((bool(p.is_error), len(s.state["jobs"]) - before), (not may_print, int(may_print)), p)
        self.assertTrue((await client.call_tool("print_labels", {"id": info["id"]})).is_error)      # not twice
        self.assertEqual(len(s.state["jobs"]) - before, int(may_print))

    def test_over_http_and_through_the_command_line(self):
        from mcp import Client, StdioServerParameters
        from mcp.client.stdio import stdio_client
        from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

        async def main(s):
            no, yes = keys.create("a", False)["key"], keys.create("b", True)["key"]
            for key, may in ((no, False), (yes, True)):
                async with create_mcp_http_client(headers={"Authorization": f"Bearer {key}"}) as http:
                    async with Client(streamable_http_client(s.url + "mcp", http_client=http)) as c:
                        await self.talk(c, s, may)
            env = {**os.environ, "PYTHONPATH": str(ROOT), "MERKELAPP_KEY": yes, "MERKELAPP_URL": s.url}
            for mode in ("auto", "legacy"):                         # newer and older versions of the protocol
                params = StdioServerParameters(command=sys.executable, args=["-m", "merkelapp", "mcp"], env=env)
                async with Client(stdio_client(params), mode=mode) as c:
                    await self.talk(c, s, True)
        with Server(tape=12) as s:
            asyncio.run(asyncio.wait_for(main(s), 60))


@unittest.skipUnless(HAVE_CHROME, "Chrome is not installed")
class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw, cls.browser = chrome()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, s, path="", **ctx):
        p = self.browser.new_context(**ctx).new_page()
        p.errors = []
        p.on("pageerror", lambda e: p.errors.append(str(e)))
        p.goto(s.url + path)
        p.wait_for_selector(".printer.ok")
        return p

    def doc(self, p):
        return json.loads(p.evaluate("localStorage.getItem('merkelapp.draft')"))

    def test_the_engine_draws_what_the_app_draws(self):
        """Every label made on the server is laid out again in Chrome: nothing may move."""
        with Server(tape=12) as s:
            p = self.open(s)
            bodies = [SCREW, {"template": "gjengetapp", "labels": [{"values": {"gjenge": "M6", "bor": "5,0"}}], "tape": 24}]
            bodies += [{"labels": [{"text": t, "qr": "https://example.org/a", "icon": "verktøy"}, {"text": t, "barcode": "AB-123"}], "tape": tape}
                       for tape in (9, 12, 24) for t in ("Hylle A1", "AVATAR To. fi\nWiFi Tynn Øl", "Kjøkken – «grovt salt» 2×")]
            bodies += [{"template": t, "labels": [{}]} for t in ("Kabelmerke", "Navnelapp", "Oppbevaringsboks")]
            for body in bodies:
                draft = s.app.state.drafts.get(s.app.state.drafts.make(body, {"tape": 12})["id"])
                widths = p.evaluate("""async doc => {
                  const D = await import('/static/js/doc.js');
                  const fonts = doc.segments.flatMap(s => s.items).filter(i => i.font);
                  for (const i of fonts) for (const b of [false, true]) await D.ensureFont(i.font, b, !!i.italic);
                  D.layout(doc.segments[0], doc.tape);
                  for (let i = 0; i < 100 && D.codesOf(doc.segments).some(c => c.pending); i++) await new Promise(r => setTimeout(r, 30));
                  return doc.segments.map(s => { D.layout(s, doc.tape); return D.segmentSvg(s, doc.tape, {print: true}); });
                }""", draft["doc"])
                num = lambda svg: [float(x) for x in __import__("re").findall(r"-?\d+\.?\d*", svg)]  # noqa: E731
                for mine, theirs in zip(draft["svgs"], widths):
                    a, b = num(mine), num(theirs)
                    self.assertEqual(len(a), len(b), body)
                    self.assertLess(max(abs(x - y) for x, y in zip(a, b)), 0.08, body)       # mm; a print dot is 0.14

    def test_a_template_with_fields_asks_for_them(self):
        with Server(tape=12) as s:
            for ctx in ({}, dict(viewport={"width": 390, "height": 780}, has_touch=True, is_mobile=True)):
                p = self.open(s, **ctx)
                if ctx:
                    p.get_by_title("Historikk og maler").click()
                p.locator(".library >> text=Maler").click()
                p.locator(".entry", has_text="Skrue").click()
                p.wait_for_selector(".modal.fill")
                self.assertEqual(p.evaluate("document.activeElement.name"), "mål")
                self.assertTrue(p.get_by_text("Lag etikett", exact=True).is_disabled())
                p.keyboard.type("4×30")
                p.keyboard.press("Enter")
                p.keyboard.type("Treskrue")
                self.assertIn("Treskrue", p.locator(".fill-show").inner_text())
                if ctx:
                    box = p.locator(".fill .btn.primary").bounding_box()
                    self.assertLessEqual(box["y"] + box["height"], 780)
                p.keyboard.press("Enter")
                p.wait_for_selector(".modal.fill", state="detached")
                text = next(i for i in self.doc(p)["segments"][0]["items"] if i["type"] == "text")
                self.assertEqual(text["text"], "4×30\nTreskrue")
                self.assertEqual(p.errors, [])
                p.context.close()

    def test_the_template_itself_can_be_edited(self):
        with Server(tape=12) as s:
            p = self.open(s)
            p.click("text=Maler")
            p.locator(".entry", has_text="Gjengetapp").click()
            p.click("text=Rediger malen")
            self.assertIn("{gjenge}", next(i for i in self.doc(p)["segments"][0]["items"] if i["type"] == "text")["text"])
            p.context.close()

    def test_the_link_from_claude_opens_the_labels(self):
        with Server(tape=12) as s:
            p = self.open(s)
            p.keyboard.type("Min gamle")
            did = s.app.state.drafts.make(SCREW, {"tape": 12})["id"]
            p.goto(f"{s.url}?etikett={did}")
            p.wait_for_selector("text=Her er etikettene")
            self.assertEqual(p.url, s.url)
            self.assertIn("4×30", json.dumps(self.doc(p), ensure_ascii=False))
            p.get_by_title("Angre (Ctrl+Z)").click()
            self.assertIn("Min gamle", json.dumps(self.doc(p)))
            p.goto(f"{s.url}?etikett=borte")
            p.wait_for_selector("text=Fant ikke etiketten")
            self.assertEqual(p.errors, [])
            p.context.close()

    def test_keys_and_rules_in_the_app(self):
        with Server(tape=12) as s:
            p = self.open(s)
            p.get_by_title("Meny", exact=True).click()
            p.click("text=Claude og kommandolinje")
            p.fill("[name=key-name]", "Kontor-PC")
            p.click("text=Lag nøkkel")
            key = p.locator(".key-new input").first.input_value()
            self.assertFalse(keys.find(key)["print"])
            p.locator(".key-row input[type=checkbox]").click()
            p.wait_for_function("() => document.querySelector('.key-row input').checked")
            self.assertTrue(keys.find(key)["print"])
            p.fill(".rules textarea", "Alltid store bokstaver")
            p.click("text=Lagre reglene")
            p.wait_for_selector("text=Reglene er lagret")
            self.assertEqual(keys.rules(), "Alltid store bokstaver")
            p.once("dialog", lambda d: d.accept())
            p.get_by_title("Slett nøkkelen Kontor-PC").click()
            p.wait_for_selector(".key-row", state="detached")
            self.assertIsNone(keys.find(key))
            self.assertEqual(p.errors, [])
            p.context.close()


class EngineTest(unittest.TestCase):
    def test_widths_match_a_browser(self):
        """Measured in Chrome: kerning inside words, none across a space."""
        for text, family, bold, want in (("Verktøy", "Liberation Sans", False, 338.96), ("Hylle A1", "Liberation Sans", False, 372.36),
                                         ("AVATAR To. fi 123", "Liberation Sans", True, 840.77), ("Ruter  x ", "Liberation Mono", False, 540.09)):
            self.assertAlmostEqual(engine.text_width(text, family, bold), want, delta=0.3)


if __name__ == "__main__":
    unittest.main()
