#!/usr/bin/env python3
"""The command line: labels without the app, from any computer on the home network.

    merkelapp connect http://skrivere.local:8765          stores the address and a key (made in the app)
    merkelapp print "Hylle A1" --qr https://example.org/a1
    merkelapp print --mal skrue --sett mål=4×30 --sett type=Treskrue
    merkelapp preview "Hylle A1" -o hylle.png
    merkelapp templates | status
    merkelapp mcp                                         for programs that only start local MCP servers (Claude Desktop)

A thin client: the server lays out, checks and prints (labels.py). This file also works alone: the server gives it out at
/cli, so another computer only needs Python (3.9 or newer). Therefore it uses the standard library only.

Exit codes: 0 done, 1 no contact or an error, 2 wrong use, 3 the server refused (label not possible, or not printed).
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import socket
import sys
import urllib.error
import urllib.request
from pathlib import Path

LOCAL = "http://127.0.0.1:8765"
TIMEOUT = 180                   # a long print job answers when it is done
OK, FAILED, REFUSED = 0, 1, 3


class Problem(Exception):
    """Ends the command with a message and an exit code."""

    def __init__(self, message: str, code: int = FAILED):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------- address and key

def config_file() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / "merkelapp" / "client.json"


def _stored() -> dict:
    try:
        d = json.loads(config_file().read_text("utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


class Server:
    """The server to talk to: --server and MERKELAPP_KEY, else what `connect` stored, else this computer."""

    def __init__(self, url: str | None):
        d = _stored()
        given = url or os.environ.get("MERKELAPP_URL")
        self.url = (given or d.get("url") or LOCAL).rstrip("/")
        if not self.url.startswith(("http://", "https://")):
            self.url = "http://" + self.url
        # a stored key is only sent to the server it was made for
        self.key = os.environ.get("MERKELAPP_KEY") or (d.get("key") if self.url == d.get("url") else None)

    def send(self, path: str, body=None, headers: dict | None = None) -> tuple[bytes, str]:
        """GET, or POST when there is a body. (content, content type)"""
        h = {"Accept": "application/json", **(headers or {})}
        if self.key:
            h["Authorization"] = "Bearer " + self.key
        data = None
        if body is not None:
            data, h["Content-Type"] = json.dumps(body).encode(), "application/json"
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url + path, data, h), timeout=TIMEOUT) as r:
                return r.read(), r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")
            try:
                text = json.loads(text)["detail"]
            except (ValueError, KeyError, TypeError):
                pass
            if e.code == 401:
                text = f"Trenger en nøkkel for {self.url}. Lag en i appen (menyen → Claude og kommandolinje) og kjør: merkelapp connect {self.url}"
            raise Problem(str(text) or f"Feil {e.code}", REFUSED if e.code in (403, 404, 409, 422) else FAILED) from e
        except (TimeoutError, socket.timeout) as e:         # two different ones before Python 3.10
            raise Problem("Serveren svarte ikke i tide. Se på skriveren før du prøver igjen.") from e
        except (OSError, ValueError) as e:
            raise Problem(f"Får ikke kontakt med {self.url} ({getattr(e, 'reason', e)}).") from e

    def json(self, path: str, body=None):
        return json.loads(self.send(path, body)[0])


# ---------------------------------------------------------------- commands

def connect(args) -> int:
    """Store the address and the key, after trying them."""
    url = Server(args.address).url
    key = os.environ.get("MERKELAPP_KEY") or getpass.getpass("Nøkkel (fra appen): ").strip()
    if not key.isascii() or not key.isprintable():
        raise Problem("Nøkkelen har tegn den ikke skal ha. Kopier den på nytt.")
    s = Server(url)
    s.key = key
    status = s.json("/api/status")
    f = config_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.touch(mode=0o600)
    f.chmod(0o600)
    f.write_text(json.dumps({"url": url, "key": key}), "utf-8")
    print(f"Koblet til {url}. {status['summary']}")
    return OK


def _body(args) -> dict:
    """The request for POST /api/labels from the options."""
    text = [t.replace("\\n", "\n") for t in args.text]
    extra = {k: v for k in ("qr", "barcode", "icon") if (v := getattr(args, k))}
    if args.template:
        values = {}
        for pair in args.set or []:
            name, eq, value = pair.partition("=")
            if not eq:
                raise Problem(f"Skriv --sett felt=verdi, ikke «{pair}».", 2)
            values[name] = value.replace("\\n", "\n")
        labels = [{**extra, "text": t} for t in text] or [{**extra, "values": values}]
        if text and values:
            raise Problem("Bruk enten tekst eller --sett, ikke begge.", 2)
    else:
        if args.set:
            raise Problem("--sett hører sammen med --mal.", 2)
        labels = [{**extra, "text": t} for t in text] or [extra]
    body = {"labels": labels, "tape": args.tape}
    if args.template:
        body["template"] = args.template
    return body


def _make(s: Server, args) -> dict:
    made = s.json("/api/labels", _body(args))
    for f in made["findings"]:
        print(f"{'Feil' if f['level'] == 'error' else 'Obs'}: {f['message']}", file=sys.stderr)
    n = made["labels"]
    print(f"{n} {'etikett' if n == 1 else 'etiketter'} · {made['tape_name']} mm tape · {made['length_mm']:.0f} mm lang · {made['text']}")
    return made


def print_(args) -> int:
    s = Server(args.server)
    made = _make(s, args)
    if args.dry_run:
        print("Ikke skrevet ut (--dry-run).")
        return OK
    print(s.json(f"/api/labels/{made['id']}/print", {"copies": args.copies, "force": args.force})["message"])
    return OK


def preview(args) -> int:
    s = Server(args.server)
    made = _make(s, args)
    Path(args.output).write_bytes(s.send(f"/api/labels/{made['id']}/png")[0])
    print(f"Lagret {args.output}")
    return OK


def templates(args) -> int:
    for t in Server(args.server).json("/api/templates/fields"):
        print(f"{t['title']}  ({t['tape']} mm)" + (f"  felt: {', '.join(t['fields'])}" if t["fields"] else ""))
    return OK


def status(args) -> int:
    st = Server(args.server).json("/api/status")
    print(st["summary"])
    return OK if st["ok"] else REFUSED


def mcp(args) -> int:
    """Pass MCP messages between stdin/stdout (one JSON per line) and /mcp on the server."""
    s, version = Server(args.server), None
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if not isinstance(msg, dict):
            continue
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        headers = {"Accept": "application/json, text/event-stream"}
        v = (params.get("_meta") or {}).get("io.modelcontextprotocol/protocolVersion") or version
        if v:
            headers["MCP-Protocol-Version"] = v
        if msg.get("method"):                       # newer versions of the protocol repeat these in the headers
            headers["Mcp-Method"] = msg["method"]
            name = params.get("name") or params.get("uri")
            if name:
                headers["Mcp-Name"] = str(name)
        try:
            answer = s.send("/mcp", msg, headers)[0].strip()
        except Problem as e:
            print(e, file=sys.stderr)
            if "id" not in msg:
                continue
            answer = json.dumps({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32000, "message": str(e)}}).encode()
        if not answer:
            continue
        reply = json.loads(answer)
        if msg.get("method") == "initialize":
            version = (reply.get("result") or {}).get("protocolVersion")
        print(json.dumps(reply, ensure_ascii=False), flush=True)
    return OK


# ---------------------------------------------------------------- options

def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="merkelapp", description="Lag og skriv ut etiketter fra kommandolinjen")
    sub = ap.add_subparsers(dest="command", required=True)

    def command(name, fn, text):
        p = sub.add_parser(name, help=text, description=text)
        p.set_defaults(fn=fn)
        if name != "connect":
            p.add_argument("--server", metavar="ADRESSE", help="serveren (ellers den fra «connect», eller denne maskinen)")
        return p

    c = command("connect", connect, "Husk adressen til serveren og en nøkkel fra appen")
    c.add_argument("address", metavar="ADRESSE", help="for eksempel http://skrivere.local:8765")
    for name, fn, text in (("print", print_, "Skriv ut én eller flere etiketter"), ("preview", preview, "Lagre et bilde av etiketten")):
        p = command(name, fn, text)
        p.add_argument("text", metavar="TEKST", nargs="*", help=r"én etikett per tekst; \n gir ny linje")
        p.add_argument("--qr", metavar="INNHOLD", help="QR-kode foran teksten")
        p.add_argument("--barcode", "--strekkode", metavar="INNHOLD", help="strekkode etter teksten")
        p.add_argument("--icon", "--ikon", metavar="NAVN", help="ikon, for eksempel mdi:lock eller lås")
        p.add_argument("--template", "--mal", metavar="MAL", help="bruk en mal (se «merkelapp templates»)")
        p.add_argument("--set", "--sett", metavar="FELT=VERDI", action="append", help="fyll ut et felt i malen")
        p.add_argument("--tape", metavar="MM", type=int, help="tapebredde (ellers den som står i skriveren)")
        if name == "print":
            p.add_argument("--copies", "--antall", metavar="N", type=int, default=1, help="antall av hver")
            p.add_argument("--dry-run", "-n", action="store_true", help="lag og kontroller, men ikke skriv ut")
            p.add_argument("--force", action="store_true", help="skriv ut selv om kontrollen fant en feil")
        else:
            p.add_argument("--output", "-o", metavar="FIL", default="etikett.png", help="bildefilen (etikett.png)")
    command("templates", templates, "Vis malene og feltene i dem")
    command("status", status, "Vis skriveren og tapen")
    command("mcp", mcp, "MCP over stdin/stdout, for Claude Desktop")
    return ap


COMMANDS = ("connect", "print", "preview", "templates", "status", "mcp")


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.fn(args)
    except Problem as e:
        print(e, file=sys.stderr)
        return e.code
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
