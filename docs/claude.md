# Maler, kommandolinje og Claude

*[English](claude.en.md)*

Etiketter kan lages på tre måter til, i tillegg til å tegne dem i appen: fyll ut en mal, kjør en kommando, eller be
Claude om det. Alle tre bruker malene dine, så etikettene får samme utseende.

## Maler med felt

Skriv `{navn på feltet}` på en etikett, i tekst, QR-kode eller strekkode, og velg «Lagre som mal …» i menyen. Når du
velger malen senere, spør appen om feltene og viser etiketten mens du skriver.

Tre slike følger med: **Skrue** (`{mål}`, `{type}`), **Gjengetapp** (`{gjenge}`, `{bor}`) og **Verktøy** (`{navn}`). Vil
du endre utseendet: velg malen, trykk «Rediger malen», gjør endringene og lagre den som din egen. Skal du lage mange,
trykk «Rediger malen» og deretter «Flere etiketter …».

## Nøkkel

Kommandolinjen på en annen maskin, og Claude, trenger en nøkkel. Lag den i appen: menyen → «Claude og kommandolinje …».

- Nøkkelen vises bare når den lages. Du kan slette den når som helst uten at noen mobiler logges ut.
- «Kan skrive ut» er av til du slår det på. Uten det kan nøkkelen bare lage og vise etiketter.
- Nøkkelen åpner ikke resten av appen. Med nøkkel til MCP kan Claude i tillegg søke i titlene i historikken.

## Kommandolinje

På maskinen Merkelapp kjører på, virker `merkelapp print` uten nøkkel (på Pi-en: `~/dev/merkelapp/.venv/bin/merkelapp`).

På en annen PC trenger du bare Python og én liten fil, som serveren deler ut selv. Mac og Linux:

```sh
mkdir -p ~/.local/bin && curl -fo ~/.local/bin/merkelapp http://skrivere.local:8765/cli && chmod +x ~/.local/bin/merkelapp
merkelapp connect http://skrivere.local:8765        # spør om nøkkelen
```

Finner ikke PC-en kommandoen `merkelapp`, er ikke `~/.local/bin` i `PATH`: skriv `~/.local/bin/merkelapp` i stedet. Har PC-en
hele Merkelapp installert fra før, hopp over den første linjen, for den kan overskrive den.

Windows (med Python fra python.org). Skriv `py merkelapp.py` der det står `merkelapp` under:

```sh
curl.exe -fo merkelapp.py http://skrivere.local:8765/cli
py merkelapp.py connect http://skrivere.local:8765
```

Så:

```sh
merkelapp print "Hylle A1" --qr https://example.org/a1
merkelapp print "Salt" "Pepper" "Kanel"                          # tre etiketter
merkelapp print --mal skrue --sett mål=4×30 --sett type=Treskrue
merkelapp print --mal verktøy --sett navn=Tenger --ikon tang --antall 2
merkelapp preview "Hylle A1" -o hylle.png                        # bare et bilde
merkelapp templates                                              # malene og feltene i dem
merkelapp status
```

`--dry-run` lager og kontrollerer etiketten uten å skrive ut. Etiketten lages for tapen som står i skriveren hvis du
ikke oppgir `--tape`. Avslutningskoder for skript: 0 ferdig, 1 ikke kontakt eller en feil, 2 feil bruk, 3 serveren sa nei.

## Claude (MCP)

Serveren trenger en tilleggspakke. På Pi-en:

```sh
cd ~/dev/merkelapp && .venv/bin/pip install -e ".[mcp]"
sudo systemctl restart merkelapp
```

**Claude Code** på en PC i hjemmenettet: kopier kommandoen appen viser når du lager nøkkelen. Den ser slik ut:

```sh
claude mcp add --transport http merkelapp http://skrivere.local:8765/mcp --header "Authorization: Bearer mk_…"
```

**Claude Desktop** starter lokale programmer. Hent `merkelapp` til PC-en og kjør `merkelapp connect` som over. Legg så
dette i `claude_desktop_config.json` (Settings → Developer → Edit Config) og start Claude på nytt:

```json
{ "mcpServers": { "merkelapp": { "command": "python3", "args": ["/Users/<navn>/.local/bin/merkelapp", "mcp"] } } }
```

Bruk hele stien til filen. På Windows er `command` `py`, og stien for eksempel `C:\\Users\\<navn>\\merkelapp.py`.

**claude.ai og Claude på mobilen** virker ikke. De kobler til fra internett, og Merkelapp er bare på hjemmenettet.

### Slik brukes det

> Lag merke til 4x30 treskruer

Claude finner malen «Skrue», fyller inn `4×30` og `Treskrue`, viser etiketten og gir deg en lenke. Lenken åpner
etiketten i Merkelapp, der du kan endre den og skrive ut. Har nøkkelen lov til å skrive ut, kan du også svare «skriv ut».

> Lag lapper til gjengetappene mine, M3 til M8

Claude lager én per størrelse med malen «Gjengetapp». Borstørrelsene kommer fra det Claude selv vet: sjekk dem.

For at resultatet skal bli likt hver gang, får Claude bare fylle ut feltene i en mal, ikke endre utseendet. Passer ingen
mal, blir det en enkel etikett med tekst, ikon eller kode. I samme vindu som nøklene skriver du **faste regler**, for
eksempel «skriv alltid × og ikke x». Claude får dem hver gang.

### Hva som er sperret, og hva som ikke er det

- Bare en etikett som er laget og vist kan skrives ut, akkurat slik den var på bildet. Samme etikett skrives ikke ut to
  ganger uten at det blir bedt om, og høyst 100 etiketter i én utskrift.
- Serveren kontrollerer om nøkkelen kan skrive ut. At Claude spør deg først, er derimot bare noe Claude har fått beskjed
  om. Vil du være helt sikker, la «Kan skrive ut» være av og skriv ut fra lenken.
- Tekst og bilde av etikettene, malene med navn og felt, reglene og titlene fra historikken når Claude søker, sendes til
  Claude som en del av samtalen. Ikke bruk Claude til etiketter med passord.
