# Merkelapp

Lag og skriv ut etiketter på Brother P-touch (PT-P700/P750W-klassen, alle TZe-bredder 3,5–24 mm) fra nettleseren.

- **Etiketten er et SVG-dokument.** Nettleseren viser og redigerer det, og serveren skriver ut det samme SVG-et.
  Serveren renderer med [resvg](https://github.com/linebender/resvg) til et svart/hvitt-bilde i 180 dpi og sender det
  rett over USB. Den bruker verken Qt, Cairo eller CUPS.
- **Live-kanal (WebSocket, begge veier):** skriverstatus med tapebredde og tape- og tekstfarge sendes fortløpende, og
  utskriftsjobber går motsatt vei med framdrift og resultat.
- **Utskriftskontroll:** etiketten renderes nøyaktig slik den skrives ut, og hver QR-kode og strekkode leses tilbake
  fra bildet (zxing-cpp). Kontrollen ser også på modulstørrelse i punkter, luft rundt koder, liten tekst og innhold
  utenfor utskriftsområdet.
- **Redigering:** skriv rett på etiketten, flytt elementer og dra i håndtakene. Du kan legge til tekst, QR-kode,
  strekkode (Code 128), bilde (terskel eller raster), ikon og ramme. Ctrl+Z angrer.
- **Formatering som i PowerPoint:** marker noen bokstaver og trykk Ctrl+B/I/U, eller høyreklikk på markeringen eller
  på elementet. Menyen har font, størrelse, fet/kursiv/understreket, vannrett og loddrett justering, dupliser og fjern.
  Uten markering gjelder valget hele teksten.
- **Ikoner:** Material Design Icons (de samme som Home Assistant bruker, `mdi:…`), Tabler og Lucide, til sammen
  rundt 16 000 vektorikoner. Ikonene følger med, så det trengs ikke nett. Søket forstår norske ord som «stikkontakt»,
  «lys» og «ruter». Emoji finnes fortsatt i egen fane.
- **Flere etiketter i rekke:** ✂ mellom to etiketter betyr at det klippes der, 🔗 betyr at de henger sammen. Hele
  raden går til skriveren som én jobb.
- **Fonter:** alle fonter som er installert på maskinen serveren kjører på, pluss fonter fra Google Fonts. Fonter
  fra Google legger du til med «Flere fonter …» (ved fontvalget eller i høyreklikkmenyen). De lagres i
  `~/.local/share/merkelapp/fonts`, og både skjermen og utskriften bruker dem med en gang.
- **Historikk og maler:** alt du skriver ut lagres og kan åpnes og skrives ut igjen. Gamle P-touch-filer (`.lbx`) kan
  importeres.

Utskriftsmotoren (USB-raster, statusspørring og tapetabell) kommer fra
[etikettor-forken](https://github.com/dajuly20/etikettor) (grenen `alle-tapebredder`). Den brukes uten Qt.

## Starte

```sh
merkelapp --open          # starter serveren og åpner appen i eget vindu (eller bare åpner vinduet hvis den kjører)
```

Den finnes også i appmenyen som «Merkelapp». Adressen er http://127.0.0.1:8765/.

## Installere (utvikling)

```sh
python3 -m venv .venv
.venv/bin/pip install --no-deps -e ../etikettor      # motoren, uten PyQt5
.venv/bin/pip install -e .
.venv/bin/python -m pytest tests                    # krever Chrome for nettlesertestene
```

USB-tilgang krever udev-regelen fra etikettor (`/etc/udev/rules.d/20-usb-ptouch-permissions.rules`).

## Raspberry Pi (skriveren på nettet)

Serveren trenger ikke skrivebord. Koble skriveren til Pi-en med USB:

```sh
sudo apt install python3-venv libusb-1.0-0 fonts-liberation2 fontconfig
git clone … etikettor && git clone … merkelapp && cd merkelapp
python3 -m venv .venv && .venv/bin/pip install --no-deps -e ../etikettor && .venv/bin/pip install -e .
sudo cp ../etikettor/packaging/20-usb-ptouch-permissions.rules /etc/udev/rules.d/   # eller tilsvarende regel
.venv/bin/python -m merkelapp --host 0.0.0.0
```

Når serveren lytter på nettverket, krever den en tilgangsnøkkel. Ved oppstart skriver den ut en lenke som
`http://<pi>:8765/?token=…`. Åpne lenken én gang på hver enhet (PC eller mobil), så husker nettleseren nøkkelen.
Maskinen serveren kjører på, trenger ingen nøkkel.

For at serveren skal starte av seg selv, bruk `packaging/merkelapp.service` (se kommentaren i fila).

Ikke testet ennå: at hjulpakkene `resvg-py` og `zxing-cpp` finnes for Pi-ens arkitektur (aarch64). De bør finnes
for 64-bits Raspberry Pi OS.

## Oppbygning

| Fil | Hva |
|---|---|
| `merkelapp/server.py` | FastAPI: nettsiden, REST-API og WebSocket `/ws` |
| `merkelapp/printer.py` | skrivertjeneste: statusspørring i bakgrunnen, én utskrift om gangen |
| `merkelapp/rasterize.py` | SVG → 180 dpi svart/hvitt (resvg), skjøting av etiketter som ikke klippes |
| `merkelapp/checks.py` | utskriftskontroll |
| `merkelapp/barcodes.py` | QR- og Code 128-moduler (samme koder på skjerm og papir) |
| `merkelapp/store.py` | historikk og maler (`~/.local/share/merkelapp`) |
| `merkelapp/convert.py` | `.lbx` / etikettor → Merkelapp-dokument (dokumentformatet er beskrevet her) |
| `merkelapp/gfonts.py` | Google Fonts: katalog, nedlasting, fontfiler for skjerm og utskrift |
| `merkelapp/icons/` | ikonsamlingene (pakket av `tools/build_icons.py`, med lisensene) og søket |
| `merkelapp/web/` | nettappen: Preact + htm uten byggesteg; `js/doc.js` er modellen, layout og SVG |
