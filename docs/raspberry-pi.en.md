# Merkelapp on a Raspberry Pi

*[Norsk](raspberry-pi.md)*

This guide sets up a Raspberry Pi next to the label printer. Merkelapp is then used from a browser on any PC, phone
or tablet on the home network, and no other machine needs to install anything.

```
 PC / phone ── browser ─────►  Pi :8765  Merkelapp ── USB ──► Brother P-touch
```

At the very end there is an optional extra about sharing a
[Samsung CLP-325W](#extra-a-samsung-clp-325w-on-the-same-pi-optional) from the same Pi.

## What you need

- A Raspberry Pi 3, 4, 5 or Zero 2 W. It must be a model that can run a **64-bit** OS.
- A memory card of 8 GB or more, and a good power supply.
- A Brother P-touch of the PT-P700/P750W class, connected by USB.
- A PC with [Raspberry Pi Imager](https://www.raspberrypi.com/software/).

## 1. Install the operating system

1. Open Raspberry Pi Imager and choose **Raspberry Pi OS Lite (64-bit)**. Lite is enough; no desktop is needed.
2. Click the gear / "Edit settings":
   - **Hostname:** `skrivere` (Norwegian for "printers"). The Pi is then reachable as `skrivere.local`. Any other name
     works too, but replace it in the rest of the guide.
   - **Username and password.**
   - **WiFi** (or use a network cable).
   - **Services:** enable **SSH**.
3. Write the card, put it in the Pi and power it on. Wait a couple of minutes.

Log in from the PC:

```sh
ssh <username>@skrivere.local
```

## 2. Install the packages and Merkelapp

```sh
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y git python3-venv libusb-1.0-0 fontconfig fonts-liberation2 fonts-dejavu

mkdir -p ~/dev && cd ~/dev
git clone https://github.com/j-enk/merkelapp.git
cd merkelapp
python3 -m venv .venv
.venv/bin/pip install -e .
```

The last step downloads a few prebuilt packages (`resvg-py`, `zxing-cpp`, `Pillow` and more). On a Pi 3 it can take a few
minutes.

> If `pip` starts compiling and fails: check that the OS is 64-bit (`uname -m` should say `aarch64`). There are no
> prebuilt packages for 32-bit Raspberry Pi OS.

## 3. Give access to the printer (USB)

```sh
sudo cp packaging/60-merkelapp-ptouch.rules /etc/udev/rules.d/
sudo udevadm control --reload && sudo udevadm trigger
sudo usermod -aG plugdev $USER
```

The rule gives the group `plugdev` access to Brother P-touch printers. Without it only `root` can print, because the
Pi has no logged-in desktop user. Log out and in again (or reboot the Pi), and check that the printer is there:

```sh
lsusb | grep -i brother          # e.g. "04f9:2062 Brother Industries, Ltd PT-P750W"
```

## 4. Try starting it

```sh
.venv/bin/merkelapp --host 0.0.0.0
```

It prints a link like `http://192.168.1.50:8765/?token=…`. Replace the IP address with `skrivere.local`, and open
`http://skrivere.local:8765/?token=…` in the browser on your PC or phone.
Merkelapp should show the printer and the tape at the top. Stop it with Ctrl+C.

**The access token:** the first time you open the link on a device, the browser remembers the token. After that
`http://skrivere.local:8765/` is enough. The token is remembered for the address you used: if you rename the Pi, open
the link again with the new name. The token is stored in `~/.local/share/merkelapp/token`. Delete the file
and restart to make a new one.

**Keep it on the home network:** do not forward port 8765 in the router. The traffic is plain HTTP, so the token is
not encrypted. If you use the `ufw` firewall, open it for the home network only (adjust the address):
`sudo ufw allow from 192.168.1.0/24 to any port 8765 proto tcp`. If you put a proxy in front, it must pass on `Host`
or `X-Forwarded-For`, otherwise everyone looks like a local user and gets in without the token.

## 5. Start automatically

```sh
sudo tee /etc/systemd/system/merkelapp.service >/dev/null <<EOF
[Unit]
Description=Merkelapp label printer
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
journalctl -u merkelapp -n 20        # the link with the token is here
```

## 6. Short address: `skrivere.local/merkelapp` (optional)

A small web server (Caddy) on the Pi sends the short address on to Merkelapp:

```sh
sudo apt install -y caddy
sudo tee /etc/caddy/Caddyfile >/dev/null <<'EOF'
:80 {
    redir /merkelapp* http://{host}:8765/
}
EOF
sudo systemctl reload caddy
```

`http://skrivere.local/merkelapp` then opens Merkelapp, and the address bar shows `skrivere.local:8765` afterwards. The
command replaces the whole `Caddyfile`; if you already use Caddy for something else, add the lines by hand. If you use
`ufw`, open port 80 for the home network too.

## 7. Shortcut on the phone

Open `http://skrivere.local:8765/` in Chrome (Android) or Safari (iPhone) and choose "Add to Home Screen".

## 8. Command line and Claude (optional)

Print from the command line on another PC, or ask Claude to make the labels: see [claude.en.md](claude.en.md).

## Updating

```sh
cd ~/dev/merkelapp && git pull && .venv/bin/pip install -e .
sudo systemctl restart merkelapp
```

### Automatically every night (suggestion, optional)

The Pi can fetch the latest from `main` by itself, between 04:00 and 04:30. If there is something new, it is installed
and Merkelapp restarts. If it does not answer afterwards, the Pi goes back to the previous version and does not try the
same one again. If the Pi was off at night, it updates when it starts. Nothing has to be opened in the router.

Merkelapp must be set up to start automatically (step 5). Paste all of this:

```sh
sudo apt install -y curl
sudo tee /usr/local/bin/merkelapp-update >/dev/null <<'EOF'
#!/bin/bash
# Fetches the latest from main. If Merkelapp does not start afterwards, it goes back to the previous version.
me=$1
dir=$(getent passwd "$me" | cut -d: -f6)/dev/merkelapp
cd "$dir" || exit 1
as_me() { runuser -u "$me" -- env HOME="${dir%/dev/merkelapp}" "$@"; }
install() { as_me .venv/bin/pip install -q --disable-pip-version-check -e .; }      # get what Merkelapp needs
start() {      # restart and wait until Merkelapp answers
    systemctl restart merkelapp &&
        curl -fsS -o /dev/null --retry 20 --retry-delay 3 --retry-connrefused http://127.0.0.1:8765/api/info
}

old=$(as_me git rev-parse HEAD)
as_me git fetch -q origin main || exit 1
new=$(as_me git rev-parse FETCH_HEAD)
[ "$old" = "$new" ] && exit 0
[ "$new" = "$(cat .git/did-not-work 2>/dev/null)" ] && exit 0      # did not work last time
as_me git merge -q --ff-only "$new" || exit 1                       # stops if you have changed files yourself
if ! install; then
    echo "Could not install ${new:0:7}. Trying again next night."
    as_me git reset -q --keep "$old"
    exit 1
fi
if start; then
    echo "Merkelapp updated to ${new:0:7}"
else
    echo "${new:0:7} did not work. Going back to ${old:0:7}"
    echo "$new" > .git/did-not-work
    as_me git reset -q --keep "$old"
    install
    start
    exit 1
fi
EOF
sudo chmod 755 /usr/local/bin/merkelapp-update

sudo tee /etc/systemd/system/merkelapp-update.service >/dev/null <<EOF
[Unit]
Description=Update Merkelapp
After=network-online.target merkelapp.service
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/merkelapp-update $USER
EOF

sudo tee /etc/systemd/system/merkelapp-update.timer >/dev/null <<'EOF'
[Unit]
Description=Update Merkelapp every night

[Timer]
OnCalendar=*-*-* 04:00
RandomizedDelaySec=30min
Persistent=true

[Install]
WantedBy=timers.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now merkelapp-update.timer
```

Try it right away, and see how it went:

```sh
sudo systemctl start merkelapp-update
journalctl -u merkelapp-update -n 20        # no message from the script = nothing new
```

Turn it off with `sudo systemctl disable --now merkelapp-update.timer`.

- **Everything merged into `main` reaches the Pi the next night.** Use two-factor sign-in on the GitHub account, and
  merge only what you want in use.
- It checks that Merkelapp starts, not that the print comes out right.
- The Pi itself (`apt`) and the USB rule from step 3 are not updated.

## Fonts

- **Google Fonts:** fonts added with «Flere fonter fra Google …» are downloaded on the Pi and work right away.
- **Your own font files (.ttf/.otf):** copy them to `~/.local/share/fonts/` on the Pi, run `fc-cache -f` and reload
  the page.

The fonts used are the fonts **on the Pi**, not on the PC you use the browser from.

## When something does not work

| Problem | What to do |
|---|---|
| `skrivere.local` is not found | Use the IP address (`hostname -I` on the Pi). Older Windows sometimes lacks mDNS. |
| "No printer found" | `lsusb` – is it listed? Are you in `plugdev` (`groups`)? Is the udev rule copied? Turn the printer off and on. |
| "No access to USB" | The udev rule is missing, or you have not logged in again after `usermod`. |
| The page does not respond | `systemctl status merkelapp` and `journalctl -u merkelapp -n 50`. |
| The printer is busy | CUPS or `ipp-usb` has taken it: the P-touch must **not** be added to CUPS. |

---

## Extra: a Samsung CLP-325W on the same Pi (optional)

Skip this part if you only want Merkelapp.

The Pi can also share a Samsung CLP-325W (colour laser) with everyone in the house. The printer can stand in another
room: the Pi sends the print jobs over WiFi. CUPS, the printing system of Linux, drives it and presents it as an
ordinary network printer (AirPrint/IPP). Phones and PCs need no Samsung driver.

```
 PC / phone ── "Print" ──►  Pi :631  CUPS ── WiFi ──► Samsung CLP-325W
```

> Do **not** add the Brother P-touch to CUPS. Merkelapp drives it itself, and two programs cannot use it at once.

### 1. Prepare the printer

1. Connect the printer to the same network as the Pi, not the guest network. It is old and probably needs 2.4 GHz and
   WPA2.
2. Find its IP address in the router and give the printer a **fixed address** there. If the address changes, printing
   stops working.
3. Check from the Pi that it answers. Replace `192.168.1.60` with the printer's address, here and in step 3:

```sh
timeout 3 bash -c '</dev/tcp/192.168.1.60/9100' && echo OK
```

### 2. Install CUPS and the driver

```sh
sudo apt install -y cups cups-filters avahi-daemon printer-driver-foo2zjs
sudo cupsctl --no-remote-admin --no-remote-any --share-printers
sudo lpinfo -m | grep -i clp-325          # shows the name of the driver
```

The printer is shared on the home network only, and the admin pages are deliberately not open on the network. If you
followed an older version of this guide, run the `cupsctl` line again to close them.

### 3. Add the printer

```sh
sudo lpadmin -p Samsung -E -v socket://192.168.1.60:9100 \
    -m "foo2zjs:0/ppd/foo2zjs/Samsung-CLP-325.ppd" -o printer-is-shared=true
echo "Hello from the Pi" | lp -d Samsung
```

If `lpinfo` showed another driver name, use that one after `-m`.

### 4. Use the printer

- **iPhone, iPad, Mac and Linux:** "Samsung" appears by itself.
- **Android:** the built-in "Default Print Service" finds it.
- **Windows 10/11:** Settings → Printers → Add device. If it is not listed, add it manually with the address
  `http://skrivere.local:631/printers/Samsung`.

If you set up the short address in step 6 above, `http://skrivere.local/` can show the list of shared printers. Add the
last `redir` line to `/etc/caddy/Caddyfile` and run `sudo systemctl reload caddy`:

```
:80 {
    redir /merkelapp* http://{host}:8765/
    redir / http://{host}:631/printers/
}
```

### When something does not work

| Problem | What to do |
|---|---|
| No `OK` in step 1 | Is the printer on, on the same network, and is the IP address right? |
| The job is stuck | `lpstat -t` and `journalctl -u cups -n 50`. |
| Garbage or nothing is printed | Check that the driver is CLP-325 (`lpstat -l -p Samsung`). |
| Poor colours | The open driver is weaker on colour than on text. `sudo getweb 325` downloads a colour profile from the web, which you then select in the printer settings in CUPS. |
| You want the CUPS web page | `sudo usermod -aG lpadmin $USER` on the Pi. Then run `ssh -L 6310:localhost:631 <username>@skrivere.local` on the PC and open `http://localhost:6310/`. |

### Other printers

The recipe is the same with another driver. Look up the model at [OpenPrinting](https://www.openprinting.org/printers).
Common driver packages are `printer-driver-gutenprint` (Canon, Epson and many others), `hplip` (HP),
`printer-driver-brlaser` (Brother laser) and `printer-driver-splix` (Samsung and Xerox). If the printer is connected
to the Pi with USB, `sudo lpinfo -v` shows the address for `-v`.

---

## Not tested yet

- A complete installation on an actual Pi. This guide is put together from how Merkelapp runs on an ordinary Linux
  PC.
- The nightly update on an actual Pi. The script was tried on a Linux machine with a stand-in for `systemctl`.
- Printing to an actual CLP-325W. The driver name comes from Ubuntu's package for 64-bit ARM.

Checked: `resvg-py`, `zxing-cpp`, `quickjs-ng` and `uharfbuzz` have prebuilt packages for 64-bit Pi (`aarch64`) on PyPI.
