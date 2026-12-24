# Merkelapp på Raspberry Pi

*[English](raspberry-pi.en.md)*

Med denne veiledningen får du en Raspberry Pi som står ved siden av etikettskriveren. Merkelapp brukes fra nettleseren
på PC, mobil eller nettbrett i hjemmenettet, og ingen andre maskiner trenger å installere noe.

```
 PC / mobil ── nettleser ──►  Pi :8765  Merkelapp ── USB ──► Brother P-touch
```

Helt til slutt er det en valgfri ekstradel om å dele en
[Samsung CLP-325W](#ekstra-samsung-clp-325w-på-samme-pi-valgfritt) fra samme Pi.

## Hva du trenger

- Raspberry Pi 3, 4, 5 eller Zero 2 W. Det må være en modell som kan kjøre **64-bits** OS.
- Et minnekort på 8 GB eller mer, og en god strømforsyning.
- Brother P-touch i PT-P700/P750W-klassen, koblet til med USB.
- En PC med [Raspberry Pi Imager](https://www.raspberrypi.com/software/).

## 1. Legg inn operativsystemet

1. Åpne Raspberry Pi Imager og velg **Raspberry Pi OS Lite (64-bit)**. Lite er nok, for skrivebordet trengs ikke.
2. Trykk tannhjulet / «Rediger innstillinger»:
   - **Vertsnavn:** `skrivere`. Da når du Pi-en på `skrivere.local`. Et annet navn går også fint, men bytt det ut i
     resten av veiledningen.
   - **Brukernavn og passord.**
   - **WiFi** (eller bruk nettverkskabel).
   - **Tjenester:** slå på **SSH**.
3. Skriv kortet, sett det i Pi-en og start den. Vent et par minutter.

Logg inn fra PC-en:

```sh
ssh <brukernavn>@skrivere.local
```

## 2. Installer programmer og Merkelapp

```sh
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y git python3-venv libusb-1.0-0 fontconfig fonts-liberation2 fonts-dejavu

mkdir -p ~/dev && cd ~/dev
git clone https://github.com/j-enk/merkelapp.git
cd merkelapp
python3 -m venv .venv
.venv/bin/pip install -e .
```

Det siste steget laster ned noen ferdigbygde pakker (`resvg-py`, `zxing-cpp`, `Pillow` og flere). På en Pi 3 kan det ta noen
minutter.

> Hvis `pip` begynner å kompilere og feiler: sjekk at OS-et er 64-bits (`uname -m` skal gi `aarch64`). Det finnes
> ikke ferdigbygde pakker for 32-bits Raspberry Pi OS.

## 3. Gi tilgang til skriveren (USB)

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

## 4. Prøv å starte

```sh
.venv/bin/merkelapp --host 0.0.0.0
```

Den skriver ut en lenke som `http://192.168.1.50:8765/?token=…`. Bytt ut IP-adressen med `skrivere.local`, og åpne
`http://skrivere.local:8765/?token=…` i nettleseren på PC-en eller mobilen.
Merkelapp skal vise skriveren og tapen øverst. Avslutt med Ctrl+C.

**Tilgangsnøkkelen:** første gang du åpner lenken på en enhet, husker nettleseren nøkkelen. Etter det holder det
med `http://skrivere.local:8765/`. Nøkkelen huskes for adressen du brukte: bytter du navn på Pi-en, må lenken åpnes på
nytt med det nye navnet. Nøkkelen ligger i `~/.local/share/merkelapp/token`. Slett fila og start på nytt
hvis du vil lage en ny.

**Hold den på hjemmenettet:** ikke videresend port 8765 i ruteren. Trafikken er vanlig HTTP, så nøkkelen er ikke
kryptert. Bruker du brannmuren `ufw`, åpne bare for hjemmenettet (tilpass adressen):
`sudo ufw allow from 192.168.1.0/24 to any port 8765 proto tcp`. Setter du en proxy foran, må den sende videre
`Host` eller `X-Forwarded-For`, ellers ser alle ut som lokale brukere og slipper inn uten nøkkel.

## 5. Start automatisk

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

## 6. Kort adresse: `skrivere.local/merkelapp` (valgfritt)

En liten webserver (Caddy) på Pi-en sender den korte adressen videre til Merkelapp:

```sh
sudo apt install -y caddy
sudo tee /etc/caddy/Caddyfile >/dev/null <<'EOF'
:80 {
    redir /merkelapp* http://{host}:8765/
}
EOF
sudo systemctl reload caddy
```

Da åpner `http://skrivere.local/merkelapp` Merkelapp, og adressefeltet viser etterpå `skrivere.local:8765`. Kommandoen
erstatter hele `Caddyfile`, så har du brukt Caddy til noe annet, legg linjene til for hånd. Bruker du `ufw`, åpne også
port 80 for hjemmenettet.

## 7. Snarvei på mobilen

Åpne `http://skrivere.local:8765/` i Chrome (Android) eller Safari (iPhone) og velg «Legg til på startskjermen».

## 8. Kommandolinje og Claude (valgfritt)

Skriv ut fra kommandolinjen på en annen PC, eller be Claude lage etikettene: se [claude.md](claude.md).

## Oppdatere

```sh
cd ~/dev/merkelapp && git pull && .venv/bin/pip install -e .
sudo systemctl restart merkelapp
```

### Automatisk hver natt (forslag, valgfritt)

Pi-en kan hente det nyeste fra `main` selv, mellom klokka 04:00 og 04:30. Er det noe nytt, installeres det, og Merkelapp
starter på nytt. Svarer den ikke etterpå, går Pi-en tilbake til forrige versjon og prøver ikke den samme igjen. Var
Pi-en avslått om natten, oppdaterer den når den starter. Ingenting må åpnes i ruteren.

Merkelapp må være satt opp til å starte automatisk (punkt 5). Lim inn alt:

```sh
sudo apt install -y curl
sudo tee /usr/local/bin/merkelapp-oppdater >/dev/null <<'EOF'
#!/bin/bash
# Henter det nyeste fra main. Starter ikke Merkelapp etterpå, går den tilbake til forrige versjon.
me=$1
dir=$(getent passwd "$me" | cut -d: -f6)/dev/merkelapp
cd "$dir" || exit 1
as_me() { runuser -u "$me" -- env HOME="${dir%/dev/merkelapp}" "$@"; }
install() { as_me .venv/bin/pip install -q --disable-pip-version-check -e .; }      # hent det Merkelapp trenger
start() {      # start på nytt og vent til Merkelapp svarer
    systemctl restart merkelapp &&
        curl -fsS -o /dev/null --retry 20 --retry-delay 3 --retry-connrefused http://127.0.0.1:8765/api/info
}

old=$(as_me git rev-parse HEAD)
as_me git fetch -q origin main || exit 1
new=$(as_me git rev-parse FETCH_HEAD)
[ "$old" = "$new" ] && exit 0
[ "$new" = "$(cat .git/virket-ikke 2>/dev/null)" ] && exit 0      # virket ikke sist
as_me git merge -q --ff-only "$new" || exit 1                       # stopper hvis du har endret filer selv
if ! install; then
    echo "Fikk ikke installert ${new:0:7}. Prøver igjen neste natt."
    as_me git reset -q --keep "$old"
    exit 1
fi
if start; then
    echo "Merkelapp er oppdatert til ${new:0:7}"
else
    echo "${new:0:7} virket ikke. Går tilbake til ${old:0:7}"
    echo "$new" > .git/virket-ikke
    as_me git reset -q --keep "$old"
    install
    start
    exit 1
fi
EOF
sudo chmod 755 /usr/local/bin/merkelapp-oppdater

sudo tee /etc/systemd/system/merkelapp-oppdater.service >/dev/null <<EOF
[Unit]
Description=Oppdater Merkelapp
After=network-online.target merkelapp.service
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/merkelapp-oppdater $USER
EOF

sudo tee /etc/systemd/system/merkelapp-oppdater.timer >/dev/null <<'EOF'
[Unit]
Description=Oppdater Merkelapp hver natt

[Timer]
OnCalendar=*-*-* 04:00
RandomizedDelaySec=30min
Persistent=true

[Install]
WantedBy=timers.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now merkelapp-oppdater.timer
```

Prøv den med en gang, og se hvordan det gikk:

```sh
sudo systemctl start merkelapp-oppdater
journalctl -u merkelapp-oppdater -n 20      # ingen melding fra skriptet = ingenting nytt
```

Slå det av med `sudo systemctl disable --now merkelapp-oppdater.timer`.

- **Alt som flettes inn i `main`, kommer på Pi-en neste natt.** Bruk tofaktor på GitHub-kontoen, og flett bare inn det
  du vil ha i bruk.
- Den sjekker at Merkelapp starter, ikke at utskriften blir riktig.
- Selve Pi-en (`apt`) og USB-regelen i punkt 3 oppdateres ikke.

## Fonter

- **Google Fonts:** fonter du legger til med «Flere fonter fra Google …», lastes ned på Pi-en og virker med en gang.
- **Egne fontfiler (.ttf/.otf):** kopier dem til `~/.local/share/fonts/` på Pi-en, kjør `fc-cache -f` og last siden
  på nytt.

Fontene som brukes, er fontene **på Pi-en**, ikke på PC-en du bruker nettleseren fra.

## Når noe ikke virker

| Problem | Hva du gjør |
|---|---|
| `skrivere.local` finnes ikke | Bruk IP-adressen (`hostname -I` på Pi-en). Eldre Windows mangler noen ganger mDNS. |
| «Fant ingen skriver» | `lsusb` – vises den? Er du med i `plugdev` (`groups`)? Er udev-regelen kopiert? Slå skriveren av og på. |
| «Ingen tilgang til USB» | Udev-regelen mangler, eller du har ikke logget inn på nytt etter `usermod`. |
| Siden svarer ikke | `systemctl status merkelapp` og `journalctl -u merkelapp -n 50`. |
| Skriveren er opptatt | CUPS eller `ipp-usb` har tatt den: P-touch skal **ikke** legges inn i CUPS. |

---

## Ekstra: Samsung CLP-325W på samme Pi (valgfritt)

Hopp over denne delen hvis du bare skal bruke Merkelapp.

Pi-en kan samtidig dele en Samsung CLP-325W (fargelaser) med alle i huset. Skriveren kan stå i et annet rom: Pi-en
sender utskriftene over WiFi. CUPS, utskriftssystemet i Linux, tar seg av den og viser den som en vanlig
nettverksskriver (AirPrint/IPP). Mobiler og PC-er trenger ingen Samsung-driver.

```
 PC / mobil ── «Skriv ut» ──►  Pi :631  CUPS ── WiFi ──► Samsung CLP-325W
```

> **Ikke** legg Brother P-touch inn i CUPS. Merkelapp styrer den selv, og to programmer kan ikke bruke den samtidig.

### 1. Gjør klar skriveren

1. Koble skriveren til samme nett som Pi-en, ikke gjestenettet. Den er gammel og trenger trolig 2,4 GHz og WPA2.
2. Finn IP-adressen i ruteren, og gi skriveren **fast adresse** der. Endrer adressen seg, slutter utskriften å virke.
3. Sjekk fra Pi-en at den svarer. Bytt ut `192.168.1.60` med skriverens adresse, her og i steg 3:

```sh
timeout 3 bash -c '</dev/tcp/192.168.1.60/9100' && echo OK
```

### 2. Installer CUPS og driveren

```sh
sudo apt install -y cups cups-filters avahi-daemon printer-driver-foo2zjs
sudo cupsctl --no-remote-admin --no-remote-any --share-printers
sudo lpinfo -m | grep -i clp-325          # viser navnet på driveren
```

Skriveren deles bare på hjemmenettet, og administrasjonssidene er med vilje ikke åpne på nettet. Fulgte du en eldre
utgave av denne veiledningen, kjør `cupsctl`-linjen på nytt, så lukkes de.

### 3. Legg til skriveren

```sh
sudo lpadmin -p Samsung -E -v socket://192.168.1.60:9100 \
    -m "foo2zjs:0/ppd/foo2zjs/Samsung-CLP-325.ppd" -o printer-is-shared=true
echo "Hei fra Pi-en" | lp -d Samsung
```

Viste `lpinfo` et annet drivernavn, bruk det etter `-m`.

### 4. Bruk skriveren

- **iPhone, iPad, Mac og Linux:** «Samsung» dukker opp av seg selv.
- **Android:** innebygd «Standard utskriftstjeneste» finner den.
- **Windows 10/11:** Innstillinger → Skrivere → Legg til enhet. Finnes den ikke der, legg den til manuelt med
  adressen `http://skrivere.local:631/printers/Samsung`.

Har du satt opp den korte adressen i steg 6 over, kan `http://skrivere.local/` vise listen over de delte skriverne. Legg
til den nederste `redir`-linjen i `/etc/caddy/Caddyfile`, og kjør `sudo systemctl reload caddy`:

```
:80 {
    redir /merkelapp* http://{host}:8765/
    redir / http://{host}:631/printers/
}
```

### Når noe ikke virker

| Problem | Hva du gjør |
|---|---|
| Du får ikke `OK` i steg 1 | Er skriveren på, på samme nett, og er IP-adressen riktig? |
| Jobben blir stående | `lpstat -t` og `journalctl -u cups -n 50`. |
| Rare tegn eller ingenting skrives ut | Sjekk at driveren er CLP-325 (`lpstat -l -p Samsung`). |
| Dårlige farger | Den åpne driveren er svakere på farger enn på tekst. `sudo getweb 325` laster ned en fargeprofil fra nettet, som så velges i skriverinnstillingene i CUPS. |
| Du vil bruke nettsiden til CUPS | `sudo usermod -aG lpadmin $USER` på Pi-en. Kjør så `ssh -L 6310:localhost:631 <brukernavn>@skrivere.local` på PC-en, og åpne `http://localhost:6310/`. |

### Andre skrivere

Oppskriften er den samme, bare med en annen driver. Søk opp modellen hos
[OpenPrinting](https://www.openprinting.org/printers). Vanlige driverpakker er `printer-driver-gutenprint` (Canon, Epson
og mange andre), `hplip` (HP), `printer-driver-brlaser` (Brother laser) og `printer-driver-splix` (Samsung og Xerox).
Er skriveren koblet til Pi-en med USB, finner du adressen til `-v` med `sudo lpinfo -v`.

---

## Ikke testet ennå

- Fullstendig installasjon på en faktisk Pi. Denne veiledningen er satt sammen fra hvordan Merkelapp kjører på en
  vanlig Linux-PC.
- Nattlig oppdatering på en faktisk Pi. Skriptet er prøvd på en Linux-maskin med etterlignet `systemctl`.
- Utskrift til en faktisk CLP-325W. Drivernavnet er hentet fra Ubuntus pakke for 64-bits ARM.

Sjekket: `resvg-py`, `zxing-cpp`, `quickjs-ng` og `uharfbuzz` har ferdige pakker for 64-bits Pi (`aarch64`) på PyPI.
