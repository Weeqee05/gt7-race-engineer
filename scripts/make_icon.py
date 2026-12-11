"""Regenerate the original app icon (Pillow is a design-time tool only)."""

from pathlib import Path

from PIL import Image, ImageDraw

assets = Path(__file__).resolve().parents[1] / "gt7" / "assets"
image = Image.new("RGBA", (512, 512))
p = ImageDraw.Draw(image)
p.rounded_rectangle((8, 8, 504, 504), radius=103, fill="#ff784c")
p.polygon([(70, 334), (145, 179), (196, 179), (121, 334)], fill="#372724")
p.polygon(
    [
        (150, 334),
        (248, 135),
        (406, 135),
        (435, 178),
        (399, 250),
        (335, 267),
        (392, 366),
        (314, 366),
        (246, 244),
        (341, 219),
        (356, 187),
        (282, 187),
        (211, 334),
    ],
    fill="#141b20",
)
p.polygon([(68, 374), (239, 374), (231, 391), (59, 391)], fill="#a3452c")
image.save(assets / "icon.png")
image.save(assets / "icon.ico", sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
