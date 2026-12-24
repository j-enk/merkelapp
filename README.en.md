# Merkelapp

*[Norsk](README.md)*

**Merkelapp is a label maker for Brother P-touch printers that runs in your browser.** You type straight onto the
label, add QR codes, barcodes, icons and images, and press print. Merkelapp talks to the printer directly over USB,
so you need no P-touch Editor, no driver and no CUPS. It runs on your own PC or on a Raspberry Pi, so everyone in the
house can print labels from their phone.

Made for the PT-P700/P750W class and all TZe widths from 3.5 to 24 mm. ("Merkelapp" is Norwegian for "label" or
"tag".)

> The user interface is in Norwegian (bokmål) for now.

![Main view: a row of three labels, and a label with text and a QR code on yellow tape](docs/images/hovedvisning.png)

On a phone everything is arranged for the thumb. History and templates are behind the clock at the top:

![The phone view: a label with a QR code, text formatting, and the icon picker](docs/images/mobil.png)

<details>
<summary>More screenshots</summary>

**Many labels** from a list, Excel, CSV or a number series:

![The dialog for many labels with a table and six filled-in labels](docs/images/flere-etiketter.png)

**Print preview**, exactly as it is printed:

![Preview of three labels with cut marks](docs/images/forhandsvisning.png)

</details>

## Features

- **The label is an SVG document.** The browser shows and edits it, and the server prints the very same SVG. The
  server renders it with [resvg](https://github.com/linebender/resvg) into a black/white 180 dpi image and sends it
  straight over USB. It uses no Qt, Cairo or CUPS.
- **Live channel (WebSocket, both ways):** printer status with tape width and tape and text colour is sent
  continuously, and print jobs go the other way with progress and result.
- **Print check:** the label is rendered exactly as it will be printed, and every QR code and barcode is read back
  from that image (zxing-cpp). The check also looks at module size in dots, space around codes, small text, missing
  fonts and anything outside the printable area.
- **Editing:** type directly on the label, move elements and drag the handles. You can add text, QR code, barcode
  (Code 128), image (threshold or dithered), icon and frame. Ctrl+Z undoes.
- **Formatting like in PowerPoint:** select some letters and press Ctrl+B/I/U, or right-click the selection or the
  element. The menu has font, size, bold/italic/underline, horizontal and vertical alignment, duplicate and delete.
  Without a selection it applies to the whole text.
- **Icons:** Material Design Icons (the ones Home Assistant uses, `mdi:…`), Tabler and Lucide, around 16,000 vector
  icons in total. They are bundled, so no internet is needed. Emoji have their own tab.
- **Several labels in a row:** ✂ between two labels means a cut there, 🔗 means they stay joined. The whole row goes
  to the printer as one job.
- **Many labels at once:** paste a list or cells from Excel, open a CSV file, or make a number series (1–24, A1–D6).
  Write fields such as `{navn}` and `{hylle}` on the label and they are filled in from the columns, in QR codes and
  barcodes too. `{nr}` counts the labels.
- **Fonts:** every font installed on the machine the server runs on, plus fonts from Google Fonts. Add Google fonts
  with «Flere fonter …» (in the font list or the right-click menu). They are stored in
  `~/.local/share/merkelapp/fonts`, and both screen and print use them right away.
- **Templates with fields:** pick «Skrue» (screw), fill in size and type, and the label is done. Make your own by writing
  fields such as `{name}` on a label and saving it as a template.
- **Command line and Claude:** `merkelapp print --template skrue --set mål=4×30 --set type=Woodscrew` from any PC in the
  house, or ask Claude to do it (MCP). See **[docs/claude.en.md](docs/claude.en.md)**.
- **History and templates:** everything you print is saved and can be opened and printed again. Old P-touch Editor
  files (`.lbx`) can be imported.

The print engine (`merkelapp/ptouch/`) comes from [Etikettor](https://github.com/dajuly20/etikettor) by Julian Wiche,
GPL-3: the tape table, the status query and USB raster printing, font lookup, Code 128 and reading `.lbx`. It has
been extended with all tape widths and direct USB printing, and runs without Qt.

## Start

```sh
merkelapp --open          # starts the server and opens the app in its own window (or just the window if running)
```

It is also in the app menu as «Merkelapp». The address is http://127.0.0.1:8765/.

## Install (development)

```sh
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/python -m pytest tests                    # the browser tests need Chrome
```

USB access: `sudo cp packaging/60-merkelapp-ptouch.rules /etc/udev/rules.d/ && sudo udevadm control --reload && sudo udevadm trigger`.

## Raspberry Pi (printer on the network)

The server needs no desktop. With the printer connected to a Raspberry Pi, everyone on the home network can use
Merkelapp from a browser, phones included. Step by step:
**[docs/raspberry-pi.en.md](docs/raspberry-pi.en.md)**, with an optional extra about sharing an ordinary printer through
CUPS.

In short: `--host 0.0.0.0` makes the server reachable on the network. It then requires an access token and prints a
link `http://<pi>:8765/?token=…` at startup. Open the link once on each device. `packaging/60-merkelapp-ptouch.rules`
gives USB access without a logged-in user (group `plugdev`).

## Structure

| File | What |
|---|---|
| `merkelapp/server.py` | FastAPI: the web page, REST API and WebSocket `/ws` |
| `merkelapp/access.py` | access: token on the network, refuses other web sites, security headers, size limit |
| `merkelapp/printer.py` | printer service: status polling in the background, one print at a time |
| `merkelapp/rasterize.py` | SVG → 180 dpi black/white (resvg), joining labels that are not cut |
| `merkelapp/checks.py` | print check |
| `merkelapp/barcodes.py` | QR and Code 128 modules (same codes on screen and paper) |
| `merkelapp/engine.py`, `engine.js` | makes labels without a browser: runs `doc.js` and `bulk.js` on the server (QuickJS, HarfBuzz) |
| `merkelapp/labels.py` | make, show and print for programs; only what was made and shown can be printed |
| `merkelapp/keys.py` | keys for programs, and the rules Claude gets |
| `merkelapp/cli.py` | the command line, also a bridge to MCP for Claude Desktop |
| `merkelapp/mcp_server.py` | MCP at `/mcp` (the extra `merkelapp[mcp]`) |
| `merkelapp/store.py` | history and templates (`~/.local/share/merkelapp`) |
| `merkelapp/ptouch/` | the printer engine: tape table, status and raster over USB, fonts, Code 128, `.lbx` (from Etikettor) |
| `merkelapp/convert.py` | `.lbx` → Merkelapp document (the document format is described here) |
| `merkelapp/gfonts.py` | Google Fonts: catalogue, download, font files for screen and print |
| `merkelapp/icons/` | the icon collections (packed by `tools/build_icons.py`, with their licences) and the search |
| `merkelapp/web/` | the web app: Preact + htm without a build step; `js/doc.js` is the model, layout and SVG, `js/bulk.js` makes many labels from a list |

## Licence

GPL-3.0-or-later, see [LICENSE](LICENSE). The printer engine comes from Etikettor (GPL-3). The icons have their own
licences (Pictogrammers Free License for Material Design Icons, ISC for Lucide, MIT for Tabler, see
`merkelapp/icons/LICENSE-*`). Noto Emoji is under the SIL Open Font License (`merkelapp/fonts/OFL.txt`).
