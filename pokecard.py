"""
pokecard.py - Print a Pokedex card on the Epson TM-T20III.

Usage:
    python pokecard.py                 # random Pokemon from Gen 1-6 (#1-#721)
    python pokecard.py pikachu         # a given Pokemon from any generation
    python pokecard.py 25 --pixel      # use a pixel sprite (Gen 4/5 style)
    python pokecard.py --gen 1         # random from one generation only (1-9)
    python pokecard.py --preview       # make the card but do not print

Data comes from PokeAPI (https://pokeapi.co). Responses are cached in
a "pokecache" folder next to this script, as the PokeAPI fair use policy asks.

Requires:  pip install python-escpos[win32] pillow
"""

import argparse
import io
import json
import random
import re
import sys
import textwrap
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

# ---- Printer settings -------------------------------------------------------
PRINTER_NAME = "EPSON TM-T20III Receipt"
PROFILE = "TM-T20II"
WIDTH = 576  # print width in dots

# ---- Data settings ----------------------------------------------------------
API = "https://pokeapi.co/api/v2"
CACHE_DIR = Path(__file__).with_name("pokecache")
GENERATIONS = {
    1: (1, 151), 2: (152, 251), 3: (252, 386), 4: (387, 493), 5: (494, 649),
    6: (650, 721), 7: (722, 809), 8: (810, 905), 9: (906, 1025),
}
RANDOM_GENS = (1, 6)  # random cards come from these generations
ROMAN = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII", 9: "IX"}
ROMAN_LOOKUP = {v.lower(): k for k, v in ROMAN.items()}
# Preferred Pokedex text: classic games first, then newer games for later Pokemon.
# If none of these has text, any English entry is used.
VERSIONS = [
    "platinum", "heartgold", "soulsilver", "diamond", "pearl",
    "emerald", "firered", "leafgreen", "ruby", "sapphire",
    "crystal", "gold", "silver", "yellow", "red", "blue",
    "black-2", "white-2", "black", "white",
    "omega-ruby", "alpha-sapphire", "x", "y",
    "ultra-sun", "ultra-moon", "sun", "moon",
    "sword", "shield", "legends-arceus", "scarlet", "violet",
]
STAT_LABELS = [
    ("hp", "HP"), ("attack", "ATK"), ("defense", "DEF"),
    ("special-attack", "SP.A"), ("special-defense", "SP.D"), ("speed", "SPD"),
]
SHINY_CHANCE = 64  # 1 in 64 cards is shiny (much better odds than the games)


# ---- Fetching ---------------------------------------------------------------
def fetch(url: str, binary: bool = False):
    """Download a URL, with a simple file cache."""
    CACHE_DIR.mkdir(exist_ok=True)
    key = re.sub(r"[^A-Za-z0-9]+", "_", url.split("://", 1)[1])[:150]
    cached = CACHE_DIR / (key + (".bin" if binary else ".json"))
    if cached.exists():
        data = cached.read_bytes()
    else:
        req = urllib.request.Request(url, headers={"User-Agent": "pokecard-thermal/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read()
        cached.write_bytes(data)
    return data if binary else json.loads(data)


def find_generation(species: dict) -> int:
    """'generation-iv' -> 4"""
    roman = species["generation"]["name"].split("-")[-1]
    return ROMAN_LOOKUP.get(roman, 0)


def clean_text(text: str) -> str:
    """Pokedex text has line breaks, form feeds and soft hyphens from the games."""
    text = text.replace("­\n", "").replace("­", "")
    text = re.sub(r"[\n\f\r]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text.replace("POKéMON", "Pokémon").replace("POKé", "Poké")


def get_pokemon(query: str | int, pixel: bool, shiny: bool) -> dict:
    """Get everything the card needs, from the API (or the cache)."""
    q = str(query).lower().strip().replace(" ", "-").replace(".", "").replace("'", "")
    try:
        poke = fetch(f"{API}/pokemon/{q}")
        species = fetch(poke["species"]["url"])
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        # Some Pokemon only exist as forms (e.g. "deoxys" -> "deoxys-normal").
        species = fetch(f"{API}/pokemon-species/{q}")
        default = next(v for v in species["varieties"] if v["is_default"])
        poke = fetch(default["pokemon"]["url"])
    dex_id = species["id"]
    gen = find_generation(species)

    name = next((n["name"] for n in species["names"] if n["language"]["name"] == "en"),
                poke["name"].title())
    name = name.replace("♀", " F").replace("♂", " M")  # most fonts lack these symbols

    genus = next((g["genus"] for g in species["genera"] if g["language"]["name"] == "en"), "")

    entries = {e["version"]["name"]: e["flavor_text"]
               for e in species["flavor_text_entries"] if e["language"]["name"] == "en"}
    version = next((v for v in VERSIONS if v in entries), next(iter(entries), None))
    flavor = clean_text(entries[version]) if version else "No Pokédex data."

    sprites = poke["sprites"]
    key = "front_shiny" if shiny else "front_default"
    if pixel:
        versions = sprites.get("versions") or {}
        candidates = [
            (versions.get("generation-iv") or {}).get("platinum", {}).get(key),
            (versions.get("generation-v") or {}).get("black-white", {}).get(key),
            sprites.get(key),
            sprites.get("front_default"),
        ]
        url = next(u for u in candidates if u)
    else:
        art = sprites["other"]["official-artwork"]
        url = art.get(key) or art.get("front_default") or sprites.get("front_default")
    sprite = Image.open(io.BytesIO(fetch(url, binary=True)))

    return {
        "id": dex_id,
        "gen": gen,
        "name": name,
        "genus": genus,
        "types": [t["type"]["name"].upper() for t in sorted(poke["types"], key=lambda t: t["slot"])],
        "height_m": poke["height"] / 10,
        "weight_kg": poke["weight"] / 10,
        "stats": {s["stat"]["name"]: s["base_stat"] for s in poke["stats"]},
        "flavor": flavor,
        "version": (version or "").replace("-", " ").title(),
        "sprite": sprite,
        "pixel": pixel,
        "shiny": shiny,
    }


# ---- Drawing ----------------------------------------------------------------
def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    names = (["arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf"] if bold
             else ["arial.ttf", "segoeui.ttf", "DejaVuSans.ttf"])
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def atkinson_dither(img: Image.Image) -> Image.Image:
    """Atkinson dithering: clean patterns that suit thermal printers."""
    w, h = img.size
    px = list(img.tobytes()) + [0] * (w * 2)
    out = bytearray(w * h)
    for y in range(h):
        row = y * w
        for x in range(w):
            i = row + x
            old = px[i]
            new = 255 if old >= 128 else 0
            out[i] = new
            err = (old - new) // 8
            if err:
                if x + 1 < w:
                    px[i + 1] += err
                    px[i + w + 1] += err
                if x + 2 < w:
                    px[i + 2] += err
                if x > 0:
                    px[i + w - 1] += err
                px[i + w] += err
                px[i + 2 * w] += err
    return Image.frombytes("L", (w, h), bytes(out))


def prepare_sprite(sprite: Image.Image, box_w: int, box_h: int, pixel: bool) -> Image.Image:
    """Put the sprite on white, fit it in the box and dither it."""
    sprite = sprite.convert("RGBA")
    bbox = sprite.getbbox()  # trim empty space round the sprite
    if bbox:
        sprite = sprite.crop(bbox)
    bg = Image.new("RGBA", sprite.size, (255, 255, 255, 255))
    grey = Image.alpha_composite(bg, sprite).convert("L")
    grey = ImageOps.autocontrast(grey, cutoff=1)

    if pixel:
        # Dither at native size, then scale up by a whole number for crisp pixels.
        scale = max(1, min(box_w // grey.width, box_h // grey.height))
        small = atkinson_dither(grey)
        return small.resize((small.width * scale, small.height * scale), Image.NEAREST)

    scale = min(box_w / grey.width, box_h / grey.height)
    size = (max(1, int(grey.width * scale)), max(1, int(grey.height * scale)))
    return atkinson_dither(grey.resize(size, Image.LANCZOS))


def draw_card(p: dict) -> Image.Image:
    f_name = load_font(46, bold=True)
    f_big = load_font(28, bold=True)
    f_med = load_font(24, bold=True)
    f_text = load_font(24)
    f_small = load_font(20)

    m = 14                      # margin inside the border
    inner = WIDTH - 2 * m
    card = Image.new("L", (WIDTH, 1600), 255)
    d = ImageDraw.Draw(card)
    y = m + 8

    # Header: number + HP, then the name.
    d.text((m + 10, y), f"No. {p['id']:03d}", font=f_med, fill=0)
    hp = f"HP {p['stats'].get('hp', 0)}"
    d.text((WIDTH - m - 10 - d.textlength(hp, font=f_big), y - 2), hp, font=f_big, fill=0)
    y += 34
    name = p["name"].upper()
    size = 46
    while d.textlength(name, font=f_name) > inner - 20 and size > 26:
        size -= 2
        f_name = load_font(size, bold=True)
    d.text((m + 10, y), name, font=f_name, fill=0)
    y += size + 6
    genus = p["genus"] + ("   * SHINY *" if p["shiny"] else "")
    d.text((m + 10, y), genus, font=f_text, fill=0)
    y += 36

    # Sprite box.
    box_h = 360
    d.rectangle([m + 6, y, WIDTH - m - 6, y + box_h], outline=0, width=3)
    sprite = prepare_sprite(p["sprite"], inner - 40, box_h - 30, p["pixel"])
    sx = (WIDTH - sprite.width) // 2
    sy = y + (box_h - sprite.height) // 2
    card.paste(sprite, (sx, sy))
    y += box_h + 14

    # Type badges: first type filled, second outlined.
    x = m + 10
    for i, t in enumerate(p["types"]):
        tw = d.textlength(t, font=f_med)
        rect = [x, y, x + tw + 28, y + 38]
        if i == 0:
            d.rounded_rectangle(rect, radius=19, fill=0)
            d.text((x + 14, y + 6), t, font=f_med, fill=255)
        else:
            d.rounded_rectangle(rect, radius=19, outline=0, width=3)
            d.text((x + 14, y + 6), t, font=f_med, fill=0)
        x = rect[2] + 10
    hw = f"{p['height_m']:.1f} m  |  {p['weight_kg']:.1f} kg"
    d.text((WIDTH - m - 10 - d.textlength(hw, font=f_text), y + 7), hw, font=f_text, fill=0)
    y += 54

    # Base stats with bars.
    bar_x = m + 150
    bar_w = WIDTH - m - 10 - bar_x
    for key, label in STAT_LABELS:
        val = p["stats"].get(key, 0)
        d.text((m + 10, y), label, font=f_med, fill=0)
        d.text((m + 80, y), str(val), font=f_text, fill=0)
        d.rectangle([bar_x, y + 6, bar_x + bar_w, y + 22], outline=0, width=2)
        fill_w = round(bar_w * min(val, 200) / 200)  # 200 fills the bar
        if fill_w > 4:
            d.rectangle([bar_x + 2, y + 8, bar_x + fill_w - 2, y + 20], fill=0)
        y += 32
    total = sum(p["stats"].values())
    d.text((m + 10, y), f"TOTAL {total}", font=f_med, fill=0)
    y += 42

    # Pokedex entry.
    d.line([m + 6, y, WIDTH - m - 6, y], fill=0, width=2)
    y += 12
    words = p["flavor"].split()
    line = ""
    for word in words:
        test = f"{line} {word}".strip()
        if d.textlength(test, font=f_text) > inner - 24:
            d.text((m + 12, y), line, font=f_text, fill=0)
            y += 30
            line = word
        else:
            line = test
    if line:
        d.text((m + 12, y), line, font=f_text, fill=0)
        y += 30
    y += 8

    # Footer.
    d.line([m + 6, y, WIDTH - m - 6, y], fill=0, width=2)
    y += 8
    footer = f"Gen {ROMAN.get(p['gen'], '?')}" + (f"  -  Pokédex text: {p['version']}" if p["version"] else "")
    d.text((m + 12, y), footer, font=f_small, fill=0)
    y += 30

    # Border round the card, then crop and convert to pure black and white.
    d.rounded_rectangle([2, 2, WIDTH - 3, y + 6], radius=18, outline=0, width=4)
    card = card.crop((0, 0, WIDTH, y + 10))
    return card.point(lambda v: 255 if v >= 128 else 0, mode="1")


# ---- Printing ---------------------------------------------------------------
def print_card(img: Image.Image) -> None:
    from escpos.printer import Win32Raw

    p = Win32Raw(PRINTER_NAME, profile=PROFILE)
    p.open()
    try:
        p.image(img)
        p.text("\n\n")  # space so the cutter tab misses the card
        p.cut()
    finally:
        p.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Print a Pokedex card.")
    parser.add_argument("pokemon", nargs="?",
                        help="name or number, any generation (omit for random Gen 1-6)")
    parser.add_argument("--gen", type=int, choices=sorted(GENERATIONS),
                        help="random from one generation (1-9)")
    parser.add_argument("--pixel", action="store_true", help="use a pixel sprite")
    parser.add_argument("--shiny", action="store_true", help="force the shiny sprite")
    parser.add_argument("--preview", action="store_true", help="save and show the card, do not print")
    args = parser.parse_args()

    if args.pokemon:
        query = args.pokemon
    else:
        lo, hi = GENERATIONS[args.gen] if args.gen else (
            GENERATIONS[RANDOM_GENS[0]][0], GENERATIONS[RANDOM_GENS[1]][1])
        query = random.randint(lo, hi)
    shiny = args.shiny or random.randint(1, SHINY_CHANCE) == 1

    try:
        data = get_pokemon(query, pixel=args.pixel, shiny=shiny)
    except urllib.error.HTTPError as e:
        print(f"Could not find '{query}' (HTTP {e.code}).")
        return 1

    card = draw_card(data)
    out = Path(__file__).with_name("pokecard_preview.png")
    card.save(out)
    print(f"#{data['id']:03d} {data['name']}{' (shiny!)' if data['shiny'] else ''}"
          f" - {card.height / 203 * 25.4:.0f} mm of paper")

    if args.preview:
        card.show()
        return 0

    print_card(card)
    print("Printed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())