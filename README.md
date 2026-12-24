# Merkelapp

*[English](README.en.md)*

**Merkelapp er en etikettmaker for Brother P-touch-skrivere som du bruker i nettleseren.** Du skriver rett på
etiketten, legger til QR-koder, strekkoder, ikoner og bilder, og trykker «Skriv ut». Merkelapp snakker direkte med
skriveren over USB, så du trenger verken P-touch Editor, drivere eller CUPS. Den kjører på din egen PC eller på en
Raspberry Pi, slik at alle i huset kan skrive ut etiketter fra mobilen.

Laget for PT-P700/P750W-klassen og alle TZe-bredder fra 3,5 til 24 mm.

![Hovedvisningen: rad med tre etiketter, og en etikett med tekst og QR-kode på gul tape](docs/images/hovedvisning.png)

På mobil er alt samlet for tommelen. Historikk og maler ligger bak klokka øverst:

![Mobilvisningen: etikett med QR-kode, formatering av tekst, og ikonvelgeren](docs/images/mobil.png)

<details>
<summary>Flere skjermbilder</summary>

**Flere etiketter** fra en liste, Excel, CSV eller en nummerserie:

![Dialogen «Flere etiketter» med en tabell og seks ferdig utfylte etiketter](docs/images/flere-etiketter.png)

**Forhåndsvisning**, nøyaktig slik det skrives ut:

![Forhåndsvisning av tre etiketter med klippemerker](docs/images/forhandsvisning.png)

</details>

## Funksjoner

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
- **Flere etiketter på én gang:** lim inn en liste eller celler fra Excel, åpne en CSV-fil, eller lag en nummerserie
  (1–24, A1–D6). Skriv felt som `{navn}` og `{hylle}` på etiketten, så fylles de ut fra kolonnene, også i QR-koder og
  strekkoder. `{nr}` teller etikettene.
- **Fonter:** alle fonter som er installert på maskinen serveren kjører på, pluss fonter fra Google Fonts. Fonter
  fra Google legger du til med «Flere fonter …» (ved fontvalget eller i høyreklikkmenyen). De lagres i
  `~/.local/share/merkelapp/fonts`, og både skjermen og utskriften bruker dem med en gang.
- **Maler med felt:** velg «Skrue», fyll inn mål og type, og etiketten er ferdig. Du lager dine egne ved å skrive felt
  som `{navn}` på en etikett og lagre den som mal.
- **Kommandolinje og Claude:** `merkelapp print --mal skrue --sett mål=4×30 --sett type=Treskrue` fra hvilken som helst PC
  i huset, eller be Claude om det (MCP). Se **[docs/claude.md](docs/claude.md)**.
- **Historikk og maler:** alt du skriver ut lagres og kan åpnes og skrives ut igjen. Gamle P-touch-filer (`.lbx`) kan
  importeres.

Utskriftsmotoren (`merkelapp/ptouch/`) er hentet fra [Etikettor](https://github.com/dajuly20/etikettor) av Julian
Wiche, GPL-3: tapetabellen, statusspørringen og USB-raster, fontoppslag, Code 128 og lesing av `.lbx`. Den er
utvidet med alle tapebredder og direkte USB-utskrift, og kjører uten Qt.

## Starte

```sh
merkelapp --open          # starter serveren og åpner appen i eget vindu (eller bare åpner vinduet hvis den kjører)
```

Den finnes også i appmenyen som «Merkelapp». Adressen er http://127.0.0.1:8765/.

## Installere (utvikling)

```sh
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/python -m pytest tests                    # krever Chrome for nettlesertestene
```

USB-tilgang: `sudo cp packaging/60-merkelapp-ptouch.rules /etc/udev/rules.d/ && sudo udevadm control --reload && sudo udevadm trigger`.

## Raspberry Pi (skriveren på nettet)

Serveren trenger ikke skrivebord. Med skriveren koblet til en Raspberry Pi kan alle i hjemmenettet bruke Merkelapp
fra nettleseren, også på mobilen. Trinn for trinn:
**[docs/raspberry-pi.md](docs/raspberry-pi.md)**, med en valgfri ekstradel om å dele en vanlig skriver via CUPS.

Kort fortalt: `--host 0.0.0.0` gjør serveren tilgjengelig på nettet. Da krever den en tilgangsnøkkel, og ved oppstart
skriver den ut en lenke `http://<pi>:8765/?token=…`. Åpne lenken én gang på hver enhet. USB-tilgang uten innlogget
bruker gir `packaging/60-merkelapp-ptouch.rules` (gruppen `plugdev`).

## Oppbygning

| Fil | Hva |
|---|---|
| `merkelapp/server.py` | FastAPI: nettsiden, REST-API og WebSocket `/ws` |
| `merkelapp/access.py` | tilgang: nøkkel på nettet, avviser andre nettsteder, sikkerhetshoder, størrelsesgrense |
| `merkelapp/printer.py` | skrivertjeneste: statusspørring i bakgrunnen, én utskrift om gangen |
| `merkelapp/rasterize.py` | SVG → 180 dpi svart/hvitt (resvg), skjøting av etiketter som ikke klippes |
| `merkelapp/checks.py` | utskriftskontroll |
| `merkelapp/barcodes.py` | QR- og Code 128-moduler (samme koder på skjerm og papir) |
| `merkelapp/engine.py`, `engine.js` | lager etiketter uten nettleser: kjører `doc.js` og `bulk.js` på serveren (QuickJS, HarfBuzz) |
| `merkelapp/labels.py` | lag, vis og skriv ut for programmer; bare det som er laget og vist kan skrives ut |
| `merkelapp/keys.py` | nøkler for programmer, og reglene Claude får |
| `merkelapp/cli.py` | kommandolinjen, også bro til MCP for Claude Desktop |
| `merkelapp/mcp_server.py` | MCP på `/mcp` (tilleggspakken `merkelapp[mcp]`) |
| `merkelapp/store.py` | historikk og maler (`~/.local/share/merkelapp`) |
| `merkelapp/ptouch/` | skrivermotoren: tapetabell, status og raster over USB, fonter, Code 128, `.lbx` (fra Etikettor) |
| `merkelapp/convert.py` | `.lbx` → Merkelapp-dokument (dokumentformatet er beskrevet her) |
| `merkelapp/gfonts.py` | Google Fonts: katalog, nedlasting, fontfiler for skjerm og utskrift |
| `merkelapp/icons/` | ikonsamlingene (pakket av `tools/build_icons.py`, med lisensene) og søket |
| `merkelapp/web/` | nettappen: Preact + htm uten byggesteg; `js/doc.js` er modellen, layout og SVG, `js/bulk.js` lager mange etiketter fra en liste |

## Lisens

GPL-3.0-or-later, se [LICENSE](LICENSE). Skrivermotoren kommer fra Etikettor (GPL-3). Ikonene har egne lisenser
(Pictogrammers Free License for Material Design Icons, ISC for Lucide, MIT for Tabler, se
`merkelapp/icons/LICENSE-*`). Noto Emoji har SIL Open Font License (`merkelapp/fonts/OFL.txt`).
