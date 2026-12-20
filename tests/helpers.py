"""Test server with a fake printer (nothing reaches the real one) and a temporary data folder."""
from __future__ import annotations

import os
import socket
import tempfile
import threading
import time

os.environ.setdefault("MERKELAPP_POLL", "0.3")
from merkelapp.printer import PrinterService  # noqa: E402


class FakeStatus:
    def __init__(self, tape=12, tape_colour="white", text_colour="black", errors=()):
        self.tape, self.tape_colour, self.text_colour, self.errors = tape, tape_colour, text_colour, list(errors)


def fake_printer(tape=12, colour="white", ink="black"):
    from etikettor.printerstatus import build_status, parse_status
    from etikettor.printerstatus import TAPE_COLOURS, TEXT_COLOURS
    tc = {v: k for k, v in TAPE_COLOURS.items()}[colour]
    ic = {v: k for k, v in TEXT_COLOURS.items()}[ink]
    state = {"tape": tape, "jobs": []}

    def query():
        return parse_status(build_status(width=state["tape"] if state["tape"] != 4 else 4,
                                         tape_colour=tc, text_colour=ic))

    def print_fn(tape, images, copies, chain, mirror, say):
        state["jobs"].append({"tape": tape, "images": images, "copies": copies, "chain": chain, "mirror": mirror})
        say("Skriver ut …")
        return f"{len(images) * copies} biter skrevet ut."

    return PrinterService(query=query, print_fn=print_fn), state


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, tape=12, colour="white", ink="black"):
        import uvicorn
        from merkelapp.server import create_app
        self.tmp = tempfile.TemporaryDirectory(prefix="merkelapp-test-")
        os.environ["MERKELAPP_DATA"] = self.tmp.name
        os.environ["MERKELAPP_POLL"] = "0.3"
        self.printer, self.state = fake_printer(tape, colour, ink)
        self.app = create_app(printer=self.printer)
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}/"
        self.server = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self):
        self.thread.start()
        for _ in range(100):
            if self.server.started:
                break
            time.sleep(0.05)
        return self

    def __exit__(self, *a):
        self.server.should_exit = True
        self.thread.join(5)
        self.printer.stop()
        self.tmp.cleanup()


def chrome():
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    browser = pw.chromium.launch(executable_path="/usr/bin/google-chrome", headless=True)
    return pw, browser
