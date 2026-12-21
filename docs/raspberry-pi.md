# Merkelapp på Raspberry Pi

*[English](raspberry-pi.en.md)*

Med denne veiledningen får du en Raspberry Pi som står ved siden av etikettskriveren. Merkelapp brukes fra nettleseren
på PC, mobil eller nettbrett i hjemmenettet, og ingen andre maskiner trenger å installere noe.

Pi-en kan i tillegg være **utskriftsserver for gamle skrivere**. En USB-skriver som mangler nettverk, eller som ikke
lenger har drivere for nyere Windows/macOS, kobles til Pi-en og deles via CUPS. Den dukker da opp som en vanlig
nettverksskriver (AirPrint/IPP) på alle maskinene. Dette er del 2. Del 1 virker fint uten.

```
 PC / mobil ── nettleser ──►  Pi :8765  Merkelapp ── USB ──► Brother P-touch
 PC / mobil ── «Skriv ut» ─►  Pi :631   CUPS      ── USB ──► gammel laser/blekk
```

## Hva du trenger

- Raspberry Pi 3, 4, 5 eller Zero 2 W. Det må være en modell som kan kjøre **64-bits** OS.
- Et minnekort på 8 GB eller mer, og en god strømforsyning.
- Brother P-touch i PT-P700/P750W-klassen, koblet til med USB.
- En PC med [Raspberry Pi Imager](https://www.raspberrypi.com/software/).

---

## Del 1 – Merkelapp

### 1. Legg inn operativsystemet

1. Åpne Raspberry Pi Imager og velg **Raspberry Pi OS Lite (64-bit)**. Lite er nok, for skrivebordet trengs ikke.
2. Trykk tannhjulet / «Rediger innstillinger»:
   - **Vertsnavn:** `merkelapp`. Da når du Pi-en på `merkelapp.local`.
   - **Brukernavn og passord.**
   - **WiFi** (eller bruk nettverkskabel).
   - **Tjenester:** slå på **SSH**.
3. Skriv kortet, sett det i Pi-en og start den. Vent et par minutter.

Logg inn fra PC-en:

```sh
ssh <brukernavn>@merkelapp.local
```

### 2. Installer programmer og Merkelapp

```sh
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y git python3-venv libusb-1.0-0 fontconfig fonts-liberation2 fonts-dejavu

mkdir -p ~/dev && cd ~/dev
git clone https://github.com/j-enk/merkelapp.git
cd merkelapp
python3 -m venv .venv
.venv/bin/pip install -e .
```

Det siste steget laster ned noen ferdigbygde pakker (`resvg-py`, `zxing-cpp`, `Pillow`). På en Pi 3 kan det ta noen
minutter.

> Hvis `pip` begynner å kompilere og feiler: sjekk at OS-et er 64-bits (`uname -m` skal gi `aarch64`). Det finnes
> ikke ferdigbygde pakker for 32-bits Raspberry Pi OS.

### 3. Gi tilgang til skriveren (USB)

```sh
sudo cp packaging/60-merkelapp-ptouch.rules /etc/udev/rules.d/
sudo udevadm control --reload && sudo udevadm trigger
sudo usermod -aG plugdev $USER
```

Regelen gir gruppen `plugdev` tilgang til Brother P-touch-skrivere. Uten regelen kan bare `root` skrive ut, fordi
Pi-en ikke har noen innlogget skrivebordsbruker. Logg ut og inn igjen (eller start Pi-en på nytt), og sjekk at
skriveren er der:

```sh
lsusb | grep -i brother          # f.eks. «04f9:2062 Brother Industries, Ltd PT-P750W»
```

### 4. Prøv å starte

```sh
.venv/bin/merkelapp --host 0.0.0.0
```

Den skriver ut en lenke som `http://merkelapp.local:8765/?token=…`. Åpne lenken i nettleseren på PC-en eller mobilen.
Merkelapp skal vise skriveren og tapen øverst. Avslutt med Ctrl+C.

**Tilgangsnøkkelen:** første gang du åpner lenken på en enhet, husker nettleseren nøkkelen. Etter det holder det
med `http://merkelapp.local:8765/`. Nøkkelen ligger i `~/.local/share/merkelapp/token`. Slett fila og start på nytt
hvis du vil lage en ny.

**Hold den på hjemmenettet:** ikke videresend port 8765 i ruteren. Trafikken er vanlig HTTP, så nøkkelen er ikke
kryptert. Bruker du brannmuren `ufw`, åpne bare for hjemmenettet (tilpass adressen):
`sudo ufw allow from 192.168.1.0/24 to any port 8765 proto tcp`. Setter du en proxy foran, må den sende videre
`Host` eller `X-Forwarded-For`, ellers ser alle ut som lokale brukere og slipper inn uten nøkkel.

### 5. Start automatisk

```sh
sudo tee /etc/systemd/system/merkelapp.service >/dev/null <<EOF
[Unit]
Description=Merkelapp etikettskriver
After=network-online.target
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$HOME/dev/merkelapp
ExecStart=$HOME/dev/merkelapp/.venv/bin/merkelapp --host 0.0.0.0
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now merkelapp
journalctl -u merkelapp -n 20        # her står lenken med nøkkelen
```

### 6. Snarvei på mobilen

Åpne `http://merkelapp.local:8765/` i Chrome (Android) eller Safari (iPhone) og velg «Legg til på startskjermen».

### Oppdatere

```sh
cd ~/dev/merkelapp && git pull && .venv/bin/pip install -e .
sudo systemctl restart merkelapp
```

### Fonter

- **Google Fonts:** fonter du legger til med «Flere fonter fra Google …», lastes ned på Pi-en og virker med en gang.
- **Egne fontfiler (.ttf/.otf):** kopier dem til `~/.local/share/fonts/` på Pi-en, kjør `fc-cache -f` og last siden
  på nytt.

Fontene som brukes, er fontene **på Pi-en**, ikke på PC-en du bruker nettleseren fra.

### Når noe ikke virker

| Problem | Hva du gjør |
|---|---|
| `merkelapp.local` finnes ikke | Bruk IP-adressen (`hostname -I` på Pi-en). Eldre Windows mangler noen ganger mDNS. |
| «Fant ingen skriver» | `lsusb` – vises den? Er du med i `plugdev` (`groups`)? Er udev-regelen kopiert? Slå skriveren av og på. |
| «Ingen tilgang til USB» | Udev-regelen mangler, eller du har ikke logget inn på nytt etter `usermod`. |
| Siden svarer ikke | `systemctl status merkelapp` og `journalctl -u merkelapp -n 50`. |
| Skriveren er opptatt | CUPS eller `ipp-usb` har tatt den (se del 2): P-touch skal **ikke** legges inn i CUPS. |

---

## Del 2 – Pi-en som skriverserver for gamle skrivere (valgfritt)

CUPS er utskriftssystemet i Linux. Det har drivere for svært mange eldre skrivere, også modeller som Windows og macOS
har sluttet å støtte. CUPS deler skriveren som en IPP-/AirPrint-skriver, så PC-er, Mac-er, iPhone og Android finner
den selv. Klientene trenger ingen driver, fordi Pi-en gjør jobben.

Merkelapp og CUPS lever side om side på samme Pi: Merkelapp snakker direkte med P-touch over USB, CUPS tar de andre
skriverne.

### 1. Installer CUPS og driverne

```sh
sudo apt install -y cups cups-filters avahi-daemon \
    printer-driver-gutenprint \
    printer-driver-hpcups hplip \
    printer-driver-brlaser \
    printer-driver-foo2zjs \
    printer-driver-splix \
    printer-driver-escpr
sudo usermod -aG lpadmin $USER
sudo cupsctl --no-remote-admin --no-remote-any --share-printers
sudo systemctl restart cups
```

Skriverne deles bare på hjemmenettet. Administrasjonssidene er med vilje ikke åpne på nettet: du når dem via SSH i
neste steg. Fulgte du en eldre utgave av denne veiledningen, kjør `cupsctl`-linjen på nytt, så lukkes de.

| Pakke | Dekker |
|---|---|
| `printer-driver-gutenprint` | hundrevis av eldre blekk- og laserskrivere (Canon, Epson, HP, Lexmark …) |
| `hplip`, `printer-driver-hpcups` | HP (LaserJet, DeskJet, OfficeJet) |
| `printer-driver-brlaser` | Brother laser (HL-, DCP-, MFC-serien) |
| `printer-driver-foo2zjs` | «GDI»-skrivere som HP LaserJet 1000/1020, Minolta, Samsung CLP |
| `printer-driver-splix` | Samsung og Xerox laser |
| `printer-driver-escpr` | Epson blekk |

Er du usikker på hvilken driver skriveren trenger, søk på modellen hos [OpenPrinting](https://www.openprinting.org/printers).

### 2. Legg til skriveren

1. Koble skriveren til Pi-en med USB og slå den på.
2. Kjør `ssh -L 6310:localhost:631 <brukernavn>@merkelapp.local` på PC-en, la vinduet stå åpent, og åpne
   `http://localhost:6310/` i nettleseren.
3. **Administration → Add Printer** og logg inn med brukernavnet og passordet på Pi-en.
4. Velg skriveren og kryss av for **Share This Printer**.
5. Velg merke og modell. Finnes ikke modellen, velg en nær modell fra samme serie, eller «Generic PCL 6» / «Generic
   PostScript» for laserskrivere som støtter det.
6. Skriv ut en testside: **Maintenance → Print Test Page**.

> **Ikke** legg til Brother P-touch i CUPS. Merkelapp styrer den selv, og to programmer kan ikke bruke den samtidig.

### 3. Bruke skriveren fra andre maskiner

- **iPhone/iPad og Mac:** skriveren dukker opp av seg selv (AirPrint).
- **Android:** innebygd «Standard utskriftstjeneste» (Mopria) finner den.
- **Windows 10/11:** Innstillinger → Skrivere → Legg til enhet. Velges den ikke av seg selv, legg til manuelt med
  adressen `http://merkelapp.local:631/printers/<navn>`.
- **Linux:** dukker opp av seg selv (IPP Everywhere).

### Når noe ikke virker

| Problem | Hva du gjør |
|---|---|
| Skriveren vises ikke i «Add Printer» | `lsusb`. Noen skrivere må være på før Pi-en starter. |
| Jobben blir stående | `http://localhost:6310/jobs` (via SSH som i steg 2), eller `journalctl -u cups -n 50`. |
| Rare tegn eller ingenting skrives ut | Feil driver: prøv en annen modell i samme serie. |
| Pi-en blir treg | En Pi Zero 2 W klarer det fint, men store PDF-er med bilder tar tid. Pi 4/5 er raskere. |

---

## Ikke testet ennå

- Fullstendig installasjon på en faktisk Pi. Denne veiledningen er satt sammen fra hvordan Merkelapp kjører på en
  vanlig Linux-PC.

Sjekket: `resvg-py` og `zxing-cpp` har ferdige pakker for 64-bits Pi (`aarch64`) på PyPI.
