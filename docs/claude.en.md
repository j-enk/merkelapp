# Templates, command line and Claude

*[Norsk](claude.md)*

Besides drawing labels in the app there are three more ways to make them: fill in a template, run a command, or ask
Claude. All three use your templates, so the labels look the same. (The app and the commands answer in Norwegian.)

## Templates with fields

Write `{name of the field}` on a label, in a text, QR code or barcode, and choose «Lagre som mal …» (save as template) in
the menu. When you pick the template later, the app asks for the fields and shows the label while you type.

Three are included: **Skrue** (screw: `{mål}` size, `{type}`), **Gjengetapp** (thread tap: `{gjenge}` thread, `{bor}` drill)
and **Verktøy** (tool: `{navn}` name). To change the look: pick the template, press «Rediger malen», make your changes and
save it as your own. For many labels, press «Rediger malen» and then «Flere etiketter …».

## Key

The command line on another computer, and Claude, need a key. Make it in the app: menu → «Claude og kommandolinje …».

- The key is shown only when it is made. You can delete it at any time without signing out any phone.
- «Kan skrive ut» (may print) is off until you turn it on. Without it the key can only make and show labels.
- The key does not open the rest of the app. Through MCP, Claude can also search the titles in the history.

## Command line

On the computer that runs Merkelapp, `merkelapp print` works without a key (on the Pi: `~/dev/merkelapp/.venv/bin/merkelapp`).

Another PC only needs Python and one small file, which the server gives out itself. Mac and Linux:

```sh
mkdir -p ~/.local/bin && curl -fo ~/.local/bin/merkelapp http://skrivere.local:8765/cli && chmod +x ~/.local/bin/merkelapp
merkelapp connect http://skrivere.local:8765        # asks for the key
```

If the PC does not find the command `merkelapp`, `~/.local/bin` is not in `PATH`: write `~/.local/bin/merkelapp` instead. If
the PC has all of Merkelapp installed already, skip the first line, because it could overwrite it.

Windows (with Python from python.org). Write `py merkelapp.py` where it says `merkelapp` below:

```sh
curl.exe -fo merkelapp.py http://skrivere.local:8765/cli
py merkelapp.py connect http://skrivere.local:8765
```

Then:

```sh
merkelapp print "Shelf A1" --qr https://example.org/a1
merkelapp print "Salt" "Pepper" "Cinnamon"                       # three labels
merkelapp print --template skrue --set mål=4×30 --set type=Woodscrew
merkelapp print --template verktøy --set navn=Pliers --icon pliers --copies 2
merkelapp preview "Shelf A1" -o shelf.png                        # a picture only
merkelapp templates                                              # the templates and their fields
merkelapp status
```

`--dry-run` makes and checks the label without printing. Without `--tape` the label is made for the tape in the printer.
Exit codes for scripts: 0 done, 1 no contact or an error, 2 wrong use, 3 the server refused.

## Claude (MCP)

The server needs an extra package. On the Pi:

```sh
cd ~/dev/merkelapp && .venv/bin/pip install -e ".[mcp]"
sudo systemctl restart merkelapp
```

**Claude Code** on a PC on the home network: copy the command the app shows when you make the key. It looks like this:

```sh
claude mcp add --transport http merkelapp http://skrivere.local:8765/mcp --header "Authorization: Bearer mk_…"
```

**Claude Desktop** starts local programs. Fetch `merkelapp` to the PC and run `merkelapp connect` as above. Then put this
in `claude_desktop_config.json` (Settings → Developer → Edit Config) and restart Claude:

```json
{ "mcpServers": { "merkelapp": { "command": "python3", "args": ["/Users/<name>/.local/bin/merkelapp", "mcp"] } } }
```

Use the full path of the file. On Windows `command` is `py`, and the path for example `C:\\Users\\<name>\\merkelapp.py`.

**claude.ai and Claude on the phone** do not work. They connect from the internet, and Merkelapp is on the home network only.

### In use

> Make a label for 4x30 wood screws

Claude finds the template «Skrue», fills in the size and type, shows the label and gives you a link. The link opens the
label in Merkelapp, where you can change and print it. If the key may print, you can also answer "print it".

> Make labels for my thread taps, M3 to M8

Claude makes one per size with the template «Gjengetapp». The drill sizes are what Claude knows by itself: check them.

To get the same result every time, Claude may only fill in the fields of a template, not change its look. If no template
fits, the result is a plain label with text, an icon or a code. In the same window as the keys you write **fixed rules**,
such as "always write ×, not x". Claude gets them every time.

### What is blocked, and what is not

- Only a label that was made and shown can be printed, exactly as in the picture. The same label is not printed twice
  unless that is asked for, and at most 100 labels in one print.
- The server checks whether the key may print. That Claude asks you first is only something Claude is told to do. To be
  certain, leave «Kan skrive ut» off and print from the link.
- The text and picture of the labels, the templates' names and fields, the rules, and titles from the history when Claude
  searches it, are sent to Claude as part of the chat. Do not use Claude for labels with passwords.
