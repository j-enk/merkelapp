# Part of Merkelapp, GPL-3.0-or-later. Taken from Etikettor (https://github.com/dajuly20/etikettor,
# Copyright Julian Wiche and contributors, GPL-3) and trimmed for Merkelapp: the symbol catalogue and its search.
"""Symbol and emoji catalogue with search (English names; Unicode names are searched too)."""
from __future__ import annotations

import re
import unicodedata

from ._i18n import N_, _
from .model import is_symbol_object

# --------------------------------------------------------------------------- Katalog
# Kategorie- und Symbolnamen sind englische Quelltexte (N_), übersetzt wird erst bei Anzeige/Suche mit _().

CATEGORIES: list[tuple[str, list[tuple[str, str]]]] = [
    (N_("Arrows"), [
        ("←", N_("Arrow left")), ("→", N_("Arrow right")), ("↑", N_("Arrow up")), ("↓", N_("Arrow down")),
        ("↔", N_("Arrow left-right")), ("↕", N_("Arrow up-down")), ("⇔", N_("Double arrow left-right")),
        ("⬅", N_("Arrow left bold")), ("➡", N_("Arrow right bold")), ("⬆", N_("Arrow up bold")), ("⬇", N_("Arrow down bold")),
        ("↖", N_("Arrow up-left")), ("↗", N_("Arrow up-right")), ("↘", N_("Arrow down-right")), ("↙", N_("Arrow down-left")),
        ("↩", N_("Arrow back")), ("↪", N_("Arrow forward")), ("⤴", N_("Arrow curving up")), ("⤵", N_("Arrow curving down")),
        ("▶", N_("Triangle right")), ("◀", N_("Triangle left")), ("▲", N_("Triangle up")), ("▼", N_("Triangle down")),
        ("⏩", N_("Double arrow right (fast-forward)")), ("⏪", N_("Double arrow left (rewind)")),
        ("⏫", N_("Double arrow up")), ("⏬", N_("Double arrow down")),
        ("🔀", N_("Crossing / shuffle")), ("🔁", N_("Repeat / cycle")), ("🔃", N_("Rotate clockwise")),
        ("🔄", N_("Rotate counterclockwise / refresh")),
        ("👉", N_("Hand pointing right")), ("👈", N_("Hand pointing left")), ("👆", N_("Hand pointing up")), ("👇", N_("Hand pointing down")),
    ]),
    (N_("Shapes"), [
        ("⭐", N_("Star")), ("🌟", N_("Glowing star")), ("♥", N_("Heart")), ("❤", N_("Heart large")), ("♦", N_("Diamonds (card suit)")), ("♠", N_("Spades")),
        ("♣", N_("Clubs (card suit)")), ("⭕", N_("Thick ring")),
        ("🔘", N_("Round button")), ("⬛", N_("Large square filled")),
        ("⬜", N_("Large square")), ("◼", N_("Medium square filled")), ("◻", N_("Medium square")), ("🔲", N_("Black square frame")), ("🔳", N_("White square frame")),
        ("🔺", N_("Triangle up hatched")), ("🔻", N_("Triangle down hatched")), ("🔶", N_("Large diamond")),
        ("🔷", N_("Large diamond patterned")), ("🔴", N_("Circle hatched")), ("💠", N_("Flower in diamond")),
        ("➕", N_("Plus sign")), ("➖", N_("Minus sign")), ("✖", N_("Multiply / cross")), ("➗", N_("Divide")),
        ("✔", N_("Check mark")), ("✅", N_("Check mark bold")), ("❌", N_("Cross mark bold")), ("❎", N_("Cross in box")),
        ("✳", N_("Eight-spoked star")), ("✴", N_("Pointed star")), ("❇", N_("Sparkle")), ("✨", N_("Sparkles")),
    ]),
    (N_("Warning signs"), [
        ("⚠", N_("Warning / caution")), ("⚡", N_("High voltage / lightning")), ("🔥", N_("Fire / hot")), ("☢", N_("Radioactive")),
        ("☣", N_("Biohazard")), ("☠", N_("Toxic / skull and crossbones")), ("💀", N_("Skull")), ("⛔", N_("No entry")),
        ("🚫", N_("Prohibited")), ("🚭", N_("No smoking")), ("🚯", N_("No littering")),
        ("🚱", N_("Non-potable water")), ("🚳", N_("No bicycles")), ("🚷", N_("No pedestrians")),
        ("📵", N_("No mobile phones")), ("🔞", N_("Adults only (18+)")), ("🔇", N_("Sound off / quiet")), ("❗", N_("Exclamation mark")),
        ("❕", N_("Exclamation mark outline")), ("❓", N_("Question mark")),
        ("❔", N_("Question mark outline")), ("⁉", N_("Exclamation question mark")), ("ℹ", N_("Information sign")), ("🆘", N_("SOS / emergency call")),
        ("🚨", N_("Rotating light / alarm")), ("🚧", N_("Construction / barrier")), ("🚸", N_("Children crossing")), ("♿", N_("Wheelchair")),
        ("🅿", N_("Parking")), ("🚻", N_("Restroom women and men")), ("🚹", N_("Men")), ("🚺", N_("Women")), ("🚼", N_("Baby / changing room")),
        ("🚾", N_("Toilet (WC)")), ("🚰", N_("Drinking water")), ("🚮", N_("Put litter here")), ("♻", N_("Recycling")), ("🔒", N_("Locked")),
    ]),
    (N_("Technology & computers"), [
        ("💻", N_("Laptop / notebook")), ("🖥", N_("Computer / monitor")), ("⌨", N_("Keyboard")), ("🖱", N_("Mouse")),
        ("🖨", N_("Printer (device)")), ("🕹", N_("Joystick")), ("🖲", N_("Trackball")), ("💾", N_("Floppy disk / save")),
        ("💽", N_("Hard disk / minidisc")), ("💿", N_("CD")), ("📀", N_("DVD")), ("📱", N_("Mobile phone / smartphone")),
        ("📲", N_("Mobile phone call")), ("☎", N_("Telephone")), ("📞", N_("Telephone receiver")), ("📟", N_("Pager")), ("📠", N_("Fax machine")),
        ("📺", N_("Television / TV")), ("📻", N_("Radio")), ("📷", N_("Camera")), ("📹", N_("Video camera")), ("🎥", N_("Movie camera")),
        ("📼", N_("Videocassette")), ("🎮", N_("Game console / controller")), ("🎧", N_("Headphones")), ("🎤", N_("Microphone")),
        ("🔊", N_("Speaker loud")), ("🔈", N_("Speaker")), ("⌚", N_("Wristwatch")), ("⏰", N_("Alarm clock")),
        ("🔦", N_("Flashlight / torch")), ("🐧", N_("Penguin / Linux")),
    ]),
    (N_("Network & power"), [
        ("🔌", N_("Plug / power")), ("⚡", N_("Power / lightning")), ("🔋", N_("Battery / UPS")), ("💡", N_("Light bulb / light")),
        ("📶", N_("Signal / Wi-Fi / reception")), ("📡", N_("Satellite dish / antenna")), ("🌐", N_("Internet / globe")),
        ("🔗", N_("Connection / link")), ("☁", N_("Cloud (network)")), ("🏠", N_("Home / home network")), ("🏢", N_("Office / company")),
        ("🔒", N_("Locked / secure")), ("🔓", N_("Unlocked / insecure")), ("🔐", N_("Lock with key")),
        ("🔑", N_("Key / password")), ("📧", N_("E-mail")), ("✉", N_("Letter / message")), ("📨", N_("Incoming message")),
        ("📤", N_("Outbox / upload")), ("📥", N_("Inbox / download")), ("🔄", N_("Synchronise")), ("🆔", N_("ID button")),
        ("🆗", N_("OK button")), ("🆕", N_("NEW button")), ("🆙", N_("UP! button")), ("🔛", N_("ON arrow")), ("📳", N_("Vibration mode")), ("📴", N_("Mobile phone off")),
        ("🔆", N_("Bright")), ("🔅", N_("Dim")),
    ]),
    (N_("Household & kitchen"), [
        ("🍴", N_("Fork and knife")), ("🍽", N_("Plate with cutlery")), ("🥄", N_("Spoon")), ("🔪", N_("Knife")), ("🍳", N_("Frying pan / cooking")),
        ("🍞", N_("Bread")), ("🍚", N_("Rice")), ("🍝", N_("Pasta")), ("🍕", N_("Pizza")), ("🧀", N_("Cheese")), ("🍰", N_("Cake")),
        ("🍪", N_("Cookie")), ("🍫", N_("Chocolate")), ("🍯", N_("Honey")), ("🧂", N_("Salt")), ("🍎", N_("Apple")), ("🍋", N_("Lemon")),
        ("🍅", N_("Tomato")), ("🥕", N_("Carrot")), ("❄", N_("Frozen / snowflake")), ("♨", N_("Hot / steam")),
        ("🌡", N_("Thermometer")), ("🛁", N_("Bathtub")), ("🚿", N_("Shower")), ("🚽", N_("Toilet")), ("🚪", N_("Door")),
        ("🛏", N_("Bed")), ("🛋", N_("Sofa")), ("🧺", N_("Laundry basket")), ("🗑", N_("Waste bin")), ("🧴", N_("Bottle / lotion")),
        ("🧸", N_("Teddy bear / toy")), ("🪴", N_("Potted plant")), ("✂", N_("Scissors")), ("🎁", N_("Gift")),
    ]),
    (N_("Drinks"), [
        ("☕", N_("Coffee / hot tea")), ("🍵", N_("Teacup")), ("🫖", N_("Teapot")), ("🍶", N_("Sake / carafe")),
        ("🍷", N_("Wine glass")), ("🥂", N_("Champagne glasses / cheers")), ("🍸", N_("Cocktail glass")), ("🍹", N_("Tropical cocktail")),
        ("🍺", N_("Beer")), ("🍻", N_("Clinking beer mugs")), ("🥃", N_("Whisky glass / tumbler")), ("🥛", N_("Glass of milk / shot glass")),
        ("🥤", N_("Cup with straw")), ("🧋", N_("Bubble tea")), ("🧉", N_("Mate")), ("🍾", N_("Bottle of bubbly")),
        ("🍼", N_("Baby bottle")), ("🚰", N_("Tap / drinking water")),
    ]),
    (N_("Tools & instruments"), [
        ("🔧", N_("Wrench / spanner")), ("🔨", N_("Hammer")), ("🛠", N_("Hammer and wrench")), ("⚒", N_("Hammer and pick")),
        ("🪛", N_("Screwdriver")), ("🪚", N_("Saw")), ("🔩", N_("Nut and bolt")), ("⚙", N_("Gear / settings")),
        ("🧰", N_("Toolbox")), ("🧲", N_("Magnet")), ("🪜", N_("Ladder")), ("⛏", N_("Pickaxe")), ("📏", N_("Ruler")),
        ("📐", N_("Set square")), ("🔍", N_("Magnifying glass")), ("🔬", N_("Microscope")), ("🔭", N_("Telescope")), ("🧪", N_("Test tube")),
        ("🔦", N_("Flashlight / torch")), ("⚓", N_("Anchor")), ("🔗", N_("Chain")), ("✂", N_("Scissors")), ("🔪", N_("Knife / cutter")),
    ]),
    (N_("Office"), [
        ("✏", N_("Pencil")), ("✒", N_("Fountain pen")), ("🖊", N_("Ballpoint pen")), ("📝", N_("Memo")), ("📎", N_("Paperclip")),
        ("📌", N_("Pushpin")), ("📍", N_("Round pushpin / location")), ("📁", N_("File folder")), ("📂", N_("Open file folder")), ("🗃", N_("Card file box")),
        ("🗄", N_("File cabinet")), ("📄", N_("Page (document)")), ("📃", N_("Page with curl / scroll")), ("📋", N_("Clipboard")), ("📅", N_("Calendar")),
        ("📆", N_("Tear-off calendar")), ("📈", N_("Chart increasing")), ("📉", N_("Chart decreasing")), ("📊", N_("Bar chart")),
        ("📒", N_("Ledger / notebook")), ("📓", N_("Exercise book")), ("📖", N_("Open book")), ("📚", N_("Books")), ("📦", N_("Package / box")),
        ("📫", N_("Mailbox")), ("📮", N_("Postbox")), ("💼", N_("Briefcase")), ("🔖", N_("Bookmark")), ("🏷", N_("Label tag")),
        ("✉", N_("Letter")), ("📞", N_("Telephone")),
    ]),
    (N_("Miscellaneous"), [
        ("🎵", N_("Musical note")), ("🎶", N_("Musical notes")), ("♪", N_("Eighth note")), ("♫", N_("Beamed notes")), ("☀", N_("Sun")),
        ("☁", N_("Cloud")), ("☔", N_("Umbrella")), ("⛄", N_("Snowman")), ("🌙", N_("Moon")), ("🎄", N_("Christmas tree")),
        ("🎂", N_("Birthday cake")), ("🔔", N_("Bell")), ("🔕", N_("Bell off")), ("⚽", N_("Football / soccer ball")), ("🏆", N_("Trophy")),
        ("🚗", N_("Car")), ("🚲", N_("Bicycle")), ("✈", N_("Aeroplane")), ("🚀", N_("Rocket")), ("🐾", N_("Paw prints / pet")),
        ("🌱", N_("Plant / seedling")), ("🌳", N_("Tree")), ("🌸", N_("Blossom")), ("👍", N_("Thumbs up")), ("👎", N_("Thumbs down")),
        ("😀", N_("Grinning face")), ("⌛", N_("Hourglass")), ("💤", N_("Sleeping (zzz)")), ("👓", N_("Glasses")), ("🕶", N_("Sunglasses")),
        ("👕", N_("T-shirt / clothing")), ("🧦", N_("Socks")), ("🎒", N_("Backpack")), ("🛒", N_("Shopping cart")),
    ]),
]


def all_symbols() -> list[tuple[str, str, str]]:
    """[(Zeichen, Name, Kategorie)] ohne doppelte Zeichen (erstes Vorkommen gewinnt); Namen unübersetzt (Quelltext)."""
    seen, out = set(), []
    for cat, items in CATEGORIES:
        for ch, name in items:
            if ch not in seen:
                seen.add(ch)
                out.append((ch, name, cat))
    return out


# --------------------------------------------------------------------------- Zeichen-Helfer

_MODIFIERS = re.compile(r"[︎️\U0001f3fb-\U0001f3ff\U000e0020-\U000e007f⃣]")


def is_single_grapheme(s: str) -> bool:
    """Grob: genau ein sichtbares Zeichen (inkl. Emoji-Sequenzen mit ZWJ, Variantenwähler, Hautton, Flagge)."""
    if not s or any(c.isspace() for c in s):
        return False
    core = _MODIFIERS.sub("", s)
    parts = core.split("‍")
    if any(len(p) == 0 for p in parts):
        return False
    for p in parts:
        if len(p) == 1:
            continue
        if len(p) == 2 and all(0x1F1E6 <= ord(c) <= 0x1F1FF for c in p):   # Flagge
            continue
        return False
    return True


def is_symbol(obj) -> bool:
    return (is_symbol_object(obj) and not obj.datetime_format
            and is_single_grapheme(obj.text))


def _norm(s: str) -> str:
    s = s.casefold()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    return s


def search(query: str) -> list[tuple[str, str]]:
    """Symbole, deren Name/Kategorie alle Suchwörter enthält; auch das Zeichen selbst oder „U+1F4BB“.
    Gesucht wird im englischen Quellnamen und im übersetzten Namen; geliefert wird der Quellname (Anzeige: _())."""
    q = (query or "").strip()
    if not q:
        return [(c, n) for c, n, _ in all_symbols()]
    out = []
    m = re.fullmatch(r"(?:u\+?)?([0-9a-f]{4,6})", q, re.I)
    words = _norm(q).split()
    for ch, name, cat in all_symbols():
        hay = _norm(" ".join((name, _(name), cat, _(cat), unicodedata.name(_MODIFIERS.sub("", ch)[:1], ""))))
        if ch == q or _MODIFIERS.sub("", ch) == _MODIFIERS.sub("", q):
            out.insert(0, (ch, name))
        elif m and ord(_MODIFIERS.sub("", ch)[0]) == int(m.group(1), 16):
            out.append((ch, name))
        elif words and all(w in hay for w in words):
            out.append((ch, name))
    return out


