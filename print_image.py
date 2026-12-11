"""
print_image.py - Print an image on the Epson TM-T20III receipt printer.

Usage:
    python print_image.py                      # opens a file picker
    python print_image.py photo.jpg            # print a given file
    python print_image.py photo.jpg --width 60 --contrast 1.5 --rotate
    python print_image.py photo.jpg --no-print # preview only

The script:
  1. Opens the image (file picker if no path is given).
  2. Fixes phone photo orientation and removes transparency.
  3. Optionally rotates landscape images to use the full paper length.
  4. Resizes to fit the 576-dot print width (or a % of it).
  5. Adjusts brightness / contrast / sharpness.
  6. Converts to black and white (Atkinson / Floyd-Steinberg dither, or hard threshold).
  7. Shows a preview and asks before it prints.

Requires:  pip install python-escpos[win32] pillow
"""

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageEnhance, ImageOps

# ---- Printer settings -------------------------------------------------------
PRINTER_NAME = "EPSON TM-T20III Receipt"  # name in Windows "Printers & scanners"
PROFILE = "TM-T20II"                      # closest profile in the pip release
MAX_WIDTH = 576                           # print width in dots on 80 mm paper (203 dpi)
MAX_HEIGHT = 4000                         # safety limit (~50 cm of paper)


def atkinson_dither(img: Image.Image) -> Image.Image:
    """Atkinson dithering (old Mac style). Spreads only 6/8 of the error,
    so it keeps more contrast and gives cleaner patterns than Floyd-Steinberg."""
    w, h = img.size
    # Two extra rows so the error can spread below the last row without checks.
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
    return Image.frombytes("L", (w, h), bytes(out)).convert("1")


def pick_file() -> Path | None:
    """Open a Windows file picker and return the chosen path."""
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    path = filedialog.askopenfilename(
        title="Choose an image to print",
        filetypes=[
            ("Images", "*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff"),
            ("All files", "*.*"),
        ],
    )
    root.destroy()
    return Path(path) if path else None


def prepare_image(
    path: Path,
    width_percent: int = 100,
    rotate: bool = False,
    brightness: float = 1.0,
    contrast: float = 1.0,
    sharpness: float = 1.0,
    dither: str = "atkinson",
    threshold: int = 128,
    invert: bool = False,
) -> Image.Image:
    """Load an image and convert it to a 1-bit image that fits the paper."""
    img = Image.open(path)

    # Use the first frame of animated GIFs, and fix phone photo rotation.
    img.seek(0)
    img = ImageOps.exif_transpose(img)

    # Put transparent areas on a white background (otherwise they print black).
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        img = img.convert("RGBA")
        background = Image.new("RGBA", img.size, (255, 255, 255, 255))
        img = Image.alpha_composite(background, img)

    img = img.convert("L")  # greyscale

    # Turn landscape images sideways so they print bigger along the paper.
    if rotate and img.width > img.height:
        img = img.rotate(90, expand=True)

    # Resize to the target width, keep the aspect ratio.
    target_width = max(1, round(MAX_WIDTH * width_percent / 100))
    scale = target_width / img.width
    target_height = max(1, round(img.height * scale))
    if target_height > MAX_HEIGHT:
        scale = MAX_HEIGHT / img.height
        target_width = max(1, round(img.width * scale))
        target_height = MAX_HEIGHT
    img = img.resize((target_width, target_height), Image.LANCZOS)

    # Tone adjustments (1.0 = no change).
    if brightness != 1.0:
        img = ImageEnhance.Brightness(img).enhance(brightness)
    if contrast != 1.0:
        img = ImageEnhance.Contrast(img).enhance(contrast)
    if sharpness != 1.0:
        img = ImageEnhance.Sharpness(img).enhance(sharpness)
    if invert:
        img = ImageOps.invert(img)

    # Convert to pure black and white.
    if dither == "atkinson":
        img = atkinson_dither(img)  # cleaner patterns, more contrast
    elif dither == "floyd":
        img = img.convert("1", dither=Image.Dither.FLOYDSTEINBERG)  # smoother greys
    else:
        img = img.point(lambda v: 255 if v >= threshold else 0, mode="1")  # best for logos/text

    # Centre the image on a full-width white canvas.
    if img.width < MAX_WIDTH:
        canvas = Image.new("1", (MAX_WIDTH, img.height), 1)
        canvas.paste(img, ((MAX_WIDTH - img.width) // 2, 0))
        img = canvas

    return img


def print_image(img: Image.Image, copies: int = 1, cut: bool = True) -> None:
    """Send the prepared image to the printer."""
    from escpos.printer import Win32Raw

    p = Win32Raw(PRINTER_NAME, profile=PROFILE)
    p.open()
    try:
        for _ in range(copies):
            p.image(img)
            if cut:
                p.cut()
            else:
                p.text("\n\n\n")
    finally:
        p.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Print an image on the TM-T20III.")
    parser.add_argument("image", nargs="?", type=Path, help="image file (omit to open a file picker)")
    parser.add_argument("--width", type=int, default=100, metavar="PCT",
                        help="width as %% of the paper width, 10-100 (default 100)")
    parser.add_argument("--rotate", action="store_true",
                        help="rotate landscape images 90 degrees to print larger")
    parser.add_argument("--brightness", type=float, default=1.0, help="e.g. 1.2 = lighter (default 1.0)")
    parser.add_argument("--contrast", type=float, default=1.0, help="e.g. 1.5 = more contrast (default 1.0)")
    parser.add_argument("--sharpness", type=float, default=1.0, help="e.g. 2.0 = sharper (default 1.0)")
    parser.add_argument("--dither", choices=["atkinson", "floyd", "none"], default="atkinson",
                        help="atkinson (default, clean), floyd (smoother greys), "
                             "none (hard black/white for logos and text)")
    parser.add_argument("--no-dither", action="store_true", help="same as --dither none")
    parser.add_argument("--threshold", type=int, default=128,
                        help="0-255 cut-off when --no-dither is used (default 128)")
    parser.add_argument("--invert", action="store_true", help="swap black and white")
    parser.add_argument("--copies", type=int, default=1, help="number of copies (default 1)")
    parser.add_argument("--no-cut", action="store_true", help="feed paper but do not cut")
    parser.add_argument("--no-print", action="store_true", help="save the preview only, do not print")
    parser.add_argument("--yes", "-y", action="store_true", help="print without asking")
    args = parser.parse_args()

    path = args.image or pick_file()
    if not path:
        print("No image chosen.")
        return 1
    if not path.is_file():
        print(f"File not found: {path}")
        return 1
    if not 10 <= args.width <= 100:
        print("--width must be between 10 and 100.")
        return 1

    img = prepare_image(
        path,
        width_percent=args.width,
        rotate=args.rotate,
        brightness=args.brightness,
        contrast=args.contrast,
        sharpness=args.sharpness,
        dither="none" if args.no_dither else args.dither,
        threshold=args.threshold,
        invert=args.invert,
    )

    preview_path = path.with_name(f"{path.stem}_print_preview.png")
    img.save(preview_path)
    length_mm = img.height / 203 * 25.4
    print(f"Prepared: {img.width} x {img.height} dots (about {length_mm:.0f} mm of paper)")
    print(f"Preview saved: {preview_path}")

    if args.no_print:
        img.show()
        return 0

    if not args.yes:
        img.show()  # opens the preview in the Windows Photos app
        answer = input("Print this? [y/N] ").strip().lower()
        if answer != "y":
            print("Cancelled.")
            return 0

    print_image(img, copies=args.copies, cut=not args.no_cut)
    print("Sent to printer.")
    return 0


if __name__ == "__main__":
    sys.exit(main())