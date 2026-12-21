# Merkelapp on a Raspberry Pi

*[Norsk](raspberry-pi.md)*

This guide sets up a Raspberry Pi next to the label printer. Merkelapp is then used from a browser on any PC, phone
or tablet on the home network, and no other machine needs to install anything.

The Pi can also be a **print server for old printers**. A USB printer without networking, or one that newer
Windows/macOS no longer has drivers for, is connected to the Pi and shared through CUPS. It then shows up as an
ordinary network printer (AirPrint/IPP) on every machine. That is part 2. Part 1 works fine without it.

```
 PC / phone ── browser ─────►  Pi :8765  Merkelapp ── USB ──► Brother P-touch
 PC / phone ── "Print" ─────►  Pi :631   CUPS      ── USB ──► old laser/inkjet
```

## What you need

- A Raspberry Pi 3, 4, 5 or Zero 2 W. It must be a model that can run a **64-bit** OS.
- A memory card of 8 GB or more, and a good power supply.
- A Brother P-touch of the PT-P700/P750W class, connected by USB.
- A PC with [Raspberry Pi Imager](https://www.raspberrypi.com/software/).

---

## Part 1 – Merkelapp

### 1. Install the operating system

1. Open Raspberry Pi Imager and choose **Raspberry Pi OS Lite (64-bit)**. Lite is enough; no desktop is needed.
2. Click the gear / "Edit settings":
   - **Hostname:** `merkelapp`. The Pi is then reachable as `merkelapp.local`.
   - **Username and password.**
   - **WiFi** (or use a network cable).
   - **Services:** enable **SSH**.
3. Write the card, put it in the Pi and power it on. Wait a couple of minutes.

Log in from the PC:

```sh
ssh <username>@merkelapp.local
```

### 2. Install the packages and Merkelapp

```sh
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y git python3-venv libusb-1.0-0 fontconfig fonts-liberation2 fonts-dejavu

mkdir -p ~/dev && cd ~/dev
git clone https://github.com/j-enk/merkelapp.git
cd merkelapp
python3 -m venv .venv
.venv/bin/pip install -e .
```

The last step downloads a few prebuilt packages (`resvg-py`, `zxing-cpp`, `Pillow`). On a Pi 3 it can take a few
minutes.

> If `pip` starts compiling and fails: check that the OS is 64-bit (`uname -m` should say `aarch64`). There are no
> prebuilt packages for 32-bit Raspberry Pi OS.

### 3. Give access to the printer (USB)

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

### 4. Try starting it

```sh
.venv/bin/merkelapp --host 0.0.0.0
```

It prints a link like `http://merkelapp.local:8765/?token=…`. Open the link in the browser on your PC or phone.
Merkelapp should show the printer and the tape at the top. Stop it with Ctrl+C.

**The access token:** the first time you open the link on a device, the browser remembers the token. After that
`http://merkelapp.local:8765/` is enough. The token is stored in `~/.local/share/merkelapp/token`. Delete the file
and restart to make a new one.

**Keep it on the home network:** do not forward port 8765 in the router. The traffic is plain HTTP, so the token is
not encrypted. If you use the `ufw` firewall, open it for the home network only (adjust the address):
`sudo ufw allow from 192.168.1.0/24 to any port 8765 proto tcp`. If you put a proxy in front, it must pass on `Host`
or `X-Forwarded-For`, otherwise everyone looks like a local user and gets in without the token.

### 5. Start automatically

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

### 6. Shortcut on the phone

Open `http://merkelapp.local:8765/` in Chrome (Android) or Safari (iPhone) and choose "Add to Home Screen".

### Updating

```sh
cd ~/dev/merkelapp && git pull && .venv/bin/pip install -e .
sudo systemctl restart merkelapp
```

### Fonts

- **Google Fonts:** fonts added with «Flere fonter fra Google …» are downloaded on the Pi and work right away.
- **Your own font files (.ttf/.otf):** copy them to `~/.local/share/fonts/` on the Pi, run `fc-cache -f` and reload
  the page.

The fonts used are the fonts **on the Pi**, not on the PC you use the browser from.

### When something does not work

| Problem | What to do |
|---|---|
| `merkelapp.local` is not found | Use the IP address (`hostname -I` on the Pi). Older Windows sometimes lacks mDNS. |
| "No printer found" | `lsusb` – is it listed? Are you in `plugdev` (`groups`)? Is the udev rule copied? Turn the printer off and on. |
| "No access to USB" | The udev rule is missing, or you have not logged in again after `usermod`. |
| The page does not respond | `systemctl status merkelapp` and `journalctl -u merkelapp -n 50`. |
| The printer is busy | CUPS or `ipp-usb` has taken it (see part 2): the P-touch must **not** be added to CUPS. |

---

## Part 2 – The Pi as a print server for old printers (optional)

CUPS is the printing system of Linux. It has drivers for a great many older printers, including models Windows and
macOS no longer support. CUPS shares the printer as an IPP/AirPrint printer, so PCs, Macs, iPhones and Android
phones find it on their own. The clients need no driver, because the Pi does the work.

Merkelapp and CUPS live side by side on the same Pi: Merkelapp talks to the P-touch directly over USB, CUPS handles
the other printers.

### 1. Install CUPS and the drivers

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

The printers are shared on the home network only. The admin pages are deliberately not open on the network: you reach
them through SSH in the next step. If you followed an older version of this guide, run the `cupsctl` line again to
close them.

| Package | Covers |
|---|---|
| `printer-driver-gutenprint` | hundreds of older inkjet and laser printers (Canon, Epson, HP, Lexmark …) |
| `hplip`, `printer-driver-hpcups` | HP (LaserJet, DeskJet, OfficeJet) |
| `printer-driver-brlaser` | Brother laser (HL, DCP, MFC series) |
| `printer-driver-foo2zjs` | "GDI" printers such as HP LaserJet 1000/1020, Minolta, Samsung CLP |
| `printer-driver-splix` | Samsung and Xerox laser |
| `printer-driver-escpr` | Epson inkjet |

If you are unsure which driver your printer needs, look up the model at
[OpenPrinting](https://www.openprinting.org/printers).

### 2. Add the printer

1. Connect the printer to the Pi with USB and turn it on.
2. Run `ssh -L 6310:localhost:631 <username>@merkelapp.local` on the PC, leave that window open, and open
   `http://localhost:6310/` in the browser.
3. **Administration → Add Printer**, and log in with the Pi's username and password.
4. Choose the printer and tick **Share This Printer**.
5. Choose make and model. If the model is missing, pick a close model from the same series, or "Generic PCL 6" /
   "Generic PostScript" for laser printers that support it.
6. Print a test page: **Maintenance → Print Test Page**.

> Do **not** add the Brother P-touch to CUPS. Merkelapp drives it itself, and two programs cannot use it at once.

### 3. Using the printer from other machines

- **iPhone/iPad and Mac:** the printer appears by itself (AirPrint).
- **Android:** the built-in "Default Print Service" (Mopria) finds it.
- **Windows 10/11:** Settings → Printers → Add device. If it is not picked up by itself, add it manually with the
  address `http://merkelapp.local:631/printers/<name>`.
- **Linux:** appears by itself (IPP Everywhere).

### When something does not work

| Problem | What to do |
|---|---|
| The printer is not listed in "Add Printer" | `lsusb`. Some printers must be on before the Pi starts. |
| The job is stuck | `http://localhost:6310/jobs` (through SSH as in step 2), or `journalctl -u cups -n 50`. |
| Garbage or nothing is printed | Wrong driver: try another model in the same series. |
| The Pi gets slow | A Pi Zero 2 W copes fine, but large PDFs with images take time. A Pi 4/5 is faster. |

---

## Not tested yet

- A complete installation on an actual Pi. This guide is put together from how Merkelapp runs on an ordinary Linux
  PC.

Checked: `resvg-py` and `zxing-cpp` have prebuilt packages for 64-bit Pi (`aarch64`) on PyPI.
