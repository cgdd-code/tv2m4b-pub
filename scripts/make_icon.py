"""Erzeugt resources/tv2m4b.icns (App-Symbol) mit Pillow – kein Grafikprogramm nötig."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
# Hintergrund: abgerundetes Quadrat mit vertikalem Verlauf
grad = Image.new("RGBA", (S, S))
gd = ImageDraw.Draw(grad)
for y in range(S):
    t = y / S
    gd.line([(0, y), (S, y)], fill=(int(30 + 40 * t), int(60 + 20 * t), int(140 - 60 * t), 255))
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle([60, 60, S - 60, S - 60], radius=190, fill=255)
img.paste(grad, (0, 0), mask)
# Fernseher
d.rounded_rectangle([210, 230, 814, 620], radius=50, outline=(255, 255, 255, 255), width=34)
d.line([(420, 230), (340, 150)], fill="white", width=26)
d.line([(604, 230), (684, 150)], fill="white", width=26)
# Kopfhörer-Bügel im Bildschirm
d.arc([370, 300, 654, 600], start=180, end=360, fill=(255, 210, 90, 255), width=36)
d.rounded_rectangle([352, 440, 420, 580], radius=24, fill=(255, 210, 90, 255))
d.rounded_rectangle([604, 440, 672, 580], radius=24, fill=(255, 210, 90, 255))
# Schriftzug
try:
    font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 170)
except OSError:
    font = ImageFont.load_default(170)
text = "m4b"
w = d.textlength(text, font=font)
d.text(((S - w) / 2, 680), text, font=font, fill="white")
out = ROOT / "resources" / "tv2m4b.icns"
img.save(out, sizes=[(16, 16), (32, 32), (64, 64), (128, 128), (256, 256), (512, 512), (1024, 1024)])
img.save(ROOT / "resources" / "tv2m4b.png")
print("geschrieben:", out)
