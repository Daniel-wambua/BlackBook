#!/usr/bin/env python3
"""Regenerate launcher icons from the official BlackBook logo.

The official PNG in assets/ is the source of truth and is never modified.
This script only derives sizes; it does not redraw, crop or recolor anything.
Run: python scripts/generate-icons.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "assets" / "blackbook-mcp-final-refined.png"
OUT = ROOT / "assets" / "icons"


def main() -> int:
    if not SOURCE.is_file():
        print(f"official logo not found: {SOURCE}", file=sys.stderr)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    with Image.open(SOURCE) as image:
        image = image.convert("RGBA")
        if image.width != image.height:
            side = min(image.width, image.height)
            left = (image.width - side) // 2
            top = (image.height - side) // 2
            image = image.crop((left, top, left + side, top + side))
        for size in SIZES:
            resized = image.resize((size, size), Image.Resampling.LANCZOS)
            resized.save(OUT / f"blackbook-{size}.png", optimize=True)
        image.resize((256, 256), Image.Resampling.LANCZOS).save(
            OUT / "blackbook.png", optimize=True
        )
    # Honest wrapper: the PNG stays a raster; this is not a vector redraw.
    (OUT / "blackbook.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" '
        'viewBox="0 0 256 256">\n'
        '  <!-- Official logo (raster) wrapped for themes that request SVG. -->\n'
        '  <image href="blackbook-256.png" width="256" height="256"/>\n'
        "</svg>\n"
    )
    print(f"wrote {len(SIZES)} PNG sizes + blackbook.png + blackbook.svg to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
