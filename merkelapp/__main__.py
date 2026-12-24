"""merkelapp [--host 0.0.0.0] [--port 8765] [--open] [--token TOKEN]
merkelapp print | preview | templates | status | connect | mcp      see cli.py

Without a command it starts the server. On this computer only (default) no token is needed; on the network (--host 0.0.0.0, e.g. on a
Raspberry Pi) a token is required: it is generated once, stored in the data folder and printed as a link.
--open shows the app in its own browser window (Chrome/Chromium app mode, else the default browser).
"""
from __future__ import annotations

import argparse
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser


ANY = ("0.0.0.0", "::")                 # listen on all addresses
WS_MAX = 64 * 1024 * 1024               # bytes in one WebSocket message: a print job holds the row and its pictures


def _token(given: str | None) -> str:
    """The access token: the one given, else the stored one, else a new one (readable by this user only)."""
    from .store import private_data_dir
    if given:
        return given
    p = private_data_dir() / "token"
    if p.exists() and (tok := p.read_text().strip()):       # an empty file must not turn the check off
        return tok
    tok = secrets.token_urlsafe(18)
    p.touch(mode=0o600)
    p.chmod(0o600)
    p.write_text(tok)
    return tok


def open_window(url: str) -> None:
    """The app in a window of its own (Chrome, Chromium or Edge), else in the default browser."""
    for exe in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
        path = shutil.which(exe)
        if path:
            subprocess.Popen([path, f"--app={url}", "--window-size=1280,820"], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            return
    webbrowser.open(url)


def _port_in_use(host: str, port: int) -> bool:
    """Does something answer on the port already? Then it is taken to be Merkelapp (second start from the menu)."""
    try:
        socket.create_connection(("127.0.0.1" if host in ANY else host, port), timeout=0.3).close()
        return True
    except OSError:
        return False


def _app_url(host: str, port: int) -> str:
    """The address on this computer. A server bound to one network address does not answer on 127.0.0.1."""
    host = "127.0.0.1" if host in ANY or host == "localhost" else host
    return f"http://[{host}]:{port}/" if ":" in host else f"http://{host}:{port}/"


def main(argv=None) -> int:
    """Command line entry point. Returns the exit code."""
    from . import cli
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in cli.COMMANDS:
        return cli.main(argv)
    ap = argparse.ArgumentParser(prog="merkelapp", description="Label maker for Brother P-touch (web interface)",
                                 epilog="Labels from the command line: merkelapp print --help (also: preview, templates, status, connect, mcp)")
    ap.add_argument("--host", default=os.environ.get("MERKELAPP_HOST", "127.0.0.1"),
                    help="0.0.0.0 = reachable on the network (token required)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("MERKELAPP_PORT", "8765")))
    ap.add_argument("--open", action="store_true", help="open the app window")
    ap.add_argument("--token", help="access token for network use (default: generated and stored)")
    args = ap.parse_args(argv)

    local = args.host in ("127.0.0.1", "localhost", "::1")
    url = _app_url(args.host, args.port)
    if _port_in_use(args.host, args.port):
        print(f"Merkelapp kjører allerede: {url}")       # second start: just open the window
        if args.open:
            open_window(url)
        return 0

    import uvicorn
    from .server import create_app
    token = None if local else _token(args.token)
    app = create_app(token=token)
    if token:
        net = _app_url(_lan_ip() if args.host in ANY else args.host, args.port)
        print(f"Merkelapp på nettet: {net}?token={token}")
        if args.host not in ANY:                            # reached by its network address: needs the token here too
            url = f"{net}?token={token}"
    if local or args.host in ANY:
        print(f"Merkelapp: {url}")
    if args.open:
        threading.Thread(target=lambda: (time.sleep(0.8), open_window(url)), daemon=True).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning", ws_max_size=WS_MAX)
    return 0


def _lan_ip() -> str:
    """This computer's address on the network (no packet is sent: connect() on UDP only picks the interface)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
    except OSError:
        return socket.gethostname()


if __name__ == "__main__":
    sys.exit(main())
