"""Render the EconBench mark (same geometry as static/favicon.svg) as app icons."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

BACKGROUND = (20, 43, 44, 255)  # #142b2c
FOREGROUND = (228, 240, 208, 255)  # #e4f0d0
# The favicon's "E" path on its 64-unit grid.
LETTER = [(18, 16), (47, 16), (47, 23), (26, 23), (26, 29), (44, 29), (44, 36), (26, 36), (26, 43), (47, 43), (47, 50), (18, 50)]


def render(size: int = 1024) -> Image.Image:
    scale = size / 64
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, size - 1, size - 1), radius=round(14 * scale), fill=BACKGROUND)
    draw.polygon([(x * scale, y * scale) for x, y in LETTER], fill=FOREGROUND)
    return image


def write_icons(directory: Path) -> dict[str, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    image = render()
    paths = {"png": directory / "econbench.png", "ico": directory / "econbench.ico", "icns": directory / "econbench.icns"}
    image.save(paths["png"])
    image.save(paths["ico"], sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    image.save(paths["icns"])
    return paths


if __name__ == "__main__":
    import sys

    for path in write_icons(Path(sys.argv[1] if len(sys.argv) > 1 else "build/icons")).values():
        print(path)
