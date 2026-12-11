"""
qrprint.py - Print QR codes on the Epson TM-T20III.

Usage:
    python qrprint.py "https://example.com"
    python qrprint.py "https://example.com" --title "Scan me" --size 50
    python qrprint.py --wifi "MyNetwork" --password "hunter22" --title "Guest Wi-Fi"
    python qrprint.py                          # asks you what to encode
    python qrprint.py "hello" --preview        # make it but do not print

Requires:  pip install python-escpos[win32] pillow
           (the qrcode package comes with python-escpos)
"""

import argparse
import sys
from pathlib import Path

import qrcode
from PIL import Image, ImageDraw, ImageFont

# ---- Printer settings -------------------------------------------------------
PRINTER_NAME = "EPSON TM-T20III Receipt"
PROFILE = "TM-T20II"
WIDTH = 576  # print width in dots

EC_LEVELS = {
    "L": qrcode.constants.ERROR_CORRECT_L,  # ~7% damage OK, smallest code
    "M": qrcode.constants.ERROR_CORRECT_M,  # ~15% (default)
    "Q": qrcode.constants.ERROR_CORRECT_Q,  # ~25%
    "H": qrcode.constants.ERROR_CORRECT_H,  # ~30%, biggest code
}


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    names = (["arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf"] if bold
             else ["arial.ttf", "segoeui.ttf", "DejaVuSans.ttf"])
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def wifi_payload(ssid: str, password: str, security: str, hidden: bool) -> str:
    """Build the standard Wi-Fi QR string that phones understand."""
    def esc(s: str) -> str:
        for ch in '\\;,:"':
            s = s.replace(ch, "\\" + ch)
        return s

    sec = "nopass" if security == "none" else security
    payload = f"WIFI:T:{sec};S:{esc(ssid)};"
    if sec != "nopass":
        payload += f"P:{esc(password)};"
    if hidden:
        payload += "H:true;"
    return payload + ";"


def wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> list[str]:
    """Wrap text to a pixel width. Long words (like URLs) are split by character."""
    lines = []
    for para in text.splitlines() or [""]:
        line = ""
        for word in para.split(" "):
            test = f"{line} {word}" if line else word
            if draw.textlength(test, font=font) <= max_w:
                line = test
                continue
            if line:
                lines.append(line)
            while draw.textlength(word, font=font) > max_w:  # split very long words
                cut = len(word)
                while cut > 1 and draw.textlength(word[:cut], font=font) > max_w:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        lines.append(line)
    return lines


def make_qr_image(data: str, size_percent: int, ec: str) -> Image.Image:
    """Make a QR code where every module is a whole number of dots (sharp edges)."""
    qr = qrcode.QRCode(error_correction=EC_LEVELS[ec], box_size=1, border=0)
    qr.add_data(data)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    modules = len(matrix)

    target = WIDTH * size_percent // 100
    box = max(2, target // modules)  # at least 2 dots per module so it scans well
    if box * modules > WIDTH - 32:
        box = max(1, (WIDTH - 32) // modules)

    img = Image.new("L", (modules * box, modules * box), 255)
    d = ImageDraw.Draw(img)
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                d.rectangle([x * box, y * box, (x + 1) * box - 1, (y + 1) * box - 1], fill=0)
    return img


def build_ticket(data: str, title: str | None, caption: str | None,
                 size_percent: int, ec: str) -> Image.Image:
    qr_img = make_qr_image(data, size_percent, ec)
    f_title = load_font(40, bold=True)
    f_cap = load_font(24)
    margin = 20
    text_w = WIDTH - 2 * margin

    canvas = Image.new("L", (WIDTH, 3000), 255)
    d = ImageDraw.Draw(canvas)
    y = 10

    if title:
        for line in wrap(d, title, f_title, text_w):
            w = d.textlength(line, font=f_title)
            d.text(((WIDTH - w) / 2, y), line, font=f_title, fill=0)
            y += 48
        y += 16  # quiet space above the code

    canvas.paste(qr_img, ((WIDTH - qr_img.width) // 2, y))
    y += qr_img.height + 20

    if caption:
        for line in wrap(d, caption, f_cap, text_w):
            w = d.textlength(line, font=f_cap)
            d.text(((WIDTH - w) / 2, y), line, font=f_cap, fill=0)
            y += 30

    canvas = canvas.crop((0, 0, WIDTH, y + 10))
    return canvas.point(lambda v: 255 if v >= 128 else 0, mode="1")


def print_ticket(img: Image.Image, copies: int) -> None:
    from escpos.printer import Win32Raw

    p = Win32Raw(PRINTER_NAME, profile=PROFILE)
    p.open()
    try:
        for _ in range(copies):
            p.image(img)
            p.text("\n\n")  # space so the cutter tab misses the print
            p.cut()
    finally:
        p.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Print a QR code.")
    parser.add_argument("data", nargs="?", help="text or URL to encode (omit to be asked)")
    parser.add_argument("--title", help="large text above the code")
    parser.add_argument("--caption", help="small text below the code (default: no text)")
    parser.add_argument("--show-content", action="store_true",
                        help="print the encoded text (or Wi-Fi name and password) below the code")
    parser.add_argument("--size", type=int, default=70, metavar="PCT",
                        help="code width as %% of the paper width, 20-100 (default 70)")
    parser.add_argument("--ec", choices=list(EC_LEVELS), default="M",
                        help="error correction L/M/Q/H (default M)")
    parser.add_argument("--copies", type=int, default=1, help="number of copies (default 1)")
    parser.add_argument("--preview", action="store_true", help="save and show, do not print")

    wifi = parser.add_argument_group("Wi-Fi QR code (phones join the network when they scan it)")
    wifi.add_argument("--wifi", metavar="SSID", help="network name")
    wifi.add_argument("--password", default="", help="network password")
    wifi.add_argument("--security", choices=["WPA", "WEP", "none"], default="WPA",
                      help="WPA (also for WPA2/WPA3, default), WEP or none")
    wifi.add_argument("--hidden", action="store_true", help="the network is hidden")
    wifi.add_argument("--hide-password", action="store_true",
                      help="with --show-content: print the network name only")
    args = parser.parse_args()

    if not 20 <= args.size <= 100:
        print("--size must be between 20 and 100.")
        return 1

    if args.wifi:
        if args.security != "none" and not args.password:
            print("Give --password, or use --security none for an open network.")
            return 1
        data = wifi_payload(args.wifi, args.password, args.security, args.hidden)
        content_caption = f"Network: {args.wifi}"
        if args.password and not args.hide_password:
            content_caption += f"\nPassword: {args.password}"
    else:
        data = args.data or input("Text or URL to encode: ").strip()
        if not data:
            print("Nothing to encode.")
            return 1
        content_caption = data

    caption = args.caption or (content_caption if args.show_content else None)

    try:
        img = build_ticket(data, args.title, caption, args.size, args.ec)
    except qrcode.exceptions.DataOverflowError:
        print("Too much data for one QR code. Use less text or a lower --ec level.")
        return 1

    out = Path(__file__).with_name("qr_preview.png")
    img.save(out)
    print(f"QR ready - {img.height / 203 * 25.4:.0f} mm of paper. Preview: {out}")

    if args.preview:
        img.show()
        return 0

    print_ticket(img, args.copies)
    print("Printed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
