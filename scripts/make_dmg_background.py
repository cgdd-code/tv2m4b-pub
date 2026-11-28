"""Hintergrundbild für das DMG-Fenster erzeugen (seit 0.3.5).

Aufruf: ``.venv/bin/python scripts/make_dmg_background.py <ziel.tiff>``

Das Bild zeigt
  * oben eine kurze Anleitung („tv2m4b auf Programme ziehen“),
  * einen Pfeil zwischen den Positionen von ``tv2m4b.app`` und der Verknüpfung ``Programme``,
  * unten einen Hinweiskasten zur fehlenden Notarisierung (erstes Öffnen).

Die Symbole selbst zeichnet der Finder an den Positionen aus ``packaging/dmg_settings.py``;
beide Dateien nutzen deshalb dieselben Koordinaten aus ``LAYOUT`` (in Punkt, Ursprung oben
links, gemessen an der Symbolmitte).

Erzeugt werden zwei PNGs (1× und 2× für Retina-Bildschirme), die ``tiffutil`` zu einer
TIFF-Datei mit beiden Auflösungen zusammenfasst – der Finder wählt dann die passende.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "resources" / "fonts"

#: Inhaltsbereich des Fensters in Punkt (alles Wichtige liegt darin).
WIDTH, HEIGHT = 660, 500

#: Höhe der Titelleiste: Der Finder speichert die Fenstergröße **mit** Titelleiste
#: (gemessen: 660×500 ergab einen kleineren Inhaltsbereich). dmg_settings.py addiert sie.
TITLEBAR = 28

#: Reserve unten im Bild (Hintergrundfarbe), falls die Titelleiste je nach macOS-Version
#: etwas niedriger ist – dann bleibt kein weißer Streifen unter dem Bild.
RESERVE = 40

#: Symbolmitten in Punkt; dmg_settings.py liest diese Werte über ``layout()``.
LAYOUT = {
    "tv2m4b.app": (165, 165),
    "Programme": (495, 165),
    "Dokumentation": (165, 305),
    "Quellcode": (495, 305),
}

#: Symbolgröße im Finder (Punkt)
ICON_SIZE = 96

TITLE = "tv2m4b installieren"
SUBTITLE = "Ziehe tv2m4b auf den Ordner „Programme“."
HINT_TITLE = "Hinweis: tv2m4b ist nicht bei Apple notarisiert."
HINT_TEXT = ("Beim ersten Öffnen meldet macOS, die App könne nicht überprüft werden. "
             "Klicke auf „Fertig“, dann in Systemeinstellungen → Datenschutz & Sicherheit "
             "auf „Dennoch öffnen“. Ausführlich im Benutzerhandbuch (Ordner Dokumentation).")

# Farben: helles, ruhiges Grau; Hinweiskasten in zartem Bernstein (wie die Plaketten der App)
BG = (245, 246, 248)
TEXT = (29, 29, 31)
TEXT_DIM = (90, 94, 102)
ARROW = (138, 148, 166)
HINT_BG = (255, 244, 214)
HINT_BORDER = (232, 196, 110)


def layout() -> dict[str, tuple[int, int]]:
    """Symbolpositionen für dmg_settings.py (eine Quelle für Bild und Fenster)."""
    return dict(LAYOUT)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, width: float) -> list[str]:
    """Text wortweise auf die gegebene Breite (Pixel) umbrechen."""
    lines: list[str] = []
    line = ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def render(scale: int) -> Image.Image:
    """Hintergrund in der Auflösung ``scale`` (1 oder 2) zeichnen."""
    s = scale
    img = Image.new("RGB", (WIDTH * s, (HEIGHT + RESERVE) * s), BG)
    d = ImageDraw.Draw(img)
    bold = ImageFont.truetype(str(FONTS / "Lato-Black.ttf"), 22 * s)
    regular = ImageFont.truetype(str(FONTS / "Lato-Regular.ttf"), 14 * s)
    small_bold = ImageFont.truetype(str(FONTS / "Lato-Black.ttf"), 13 * s)
    small = ImageFont.truetype(str(FONTS / "Lato-Regular.ttf"), 12 * s)

    # Überschrift und Anleitung, waagerecht zentriert
    d.text((WIDTH * s / 2, 30 * s), TITLE, font=bold, fill=TEXT, anchor="mm")
    d.text((WIDTH * s / 2, 58 * s), SUBTITLE, font=regular, fill=TEXT_DIM, anchor="mm")

    # Pfeil zwischen App und Programme – mit Abstand zu den Symbolen (halbe Symbolbreite + Rand)
    (ax, ay), (bx, _by) = LAYOUT["tv2m4b.app"], LAYOUT["Programme"]
    x0 = (ax + ICON_SIZE / 2 + 28) * s
    x1 = (bx - ICON_SIZE / 2 - 28) * s
    y = ay * s
    d.line([(x0, y), (x1 - 14 * s, y)], fill=ARROW, width=6 * s)
    d.polygon([(x1, y), (x1 - 22 * s, y - 15 * s), (x1 - 22 * s, y + 15 * s)], fill=ARROW)

    # Hinweiskasten zur Notarisierung am unteren Rand
    box = (24 * s, 384 * s, (WIDTH - 24) * s, (HEIGHT - 16) * s)
    d.rounded_rectangle(box, radius=10 * s, fill=HINT_BG, outline=HINT_BORDER, width=max(1, s))
    tx = box[0] + 16 * s
    ty = box[1] + 14 * s
    d.text((tx, ty), HINT_TITLE, font=small_bold, fill=TEXT)
    ty += 21 * s
    for line in _wrap(d, HINT_TEXT, small, box[2] - box[0] - 32 * s):
        d.text((tx, ty), line, font=small, fill=TEXT)
        ty += 17 * s
    return img


def main(target: Path) -> None:
    """Beide Auflösungen zeichnen und zu einer TIFF-Datei zusammenfassen."""
    target.parent.mkdir(parents=True, exist_ok=True)
    one = target.with_name(target.stem + ".png")
    two = target.with_name(target.stem + "@2x.png")
    render(1).save(one, dpi=(72, 72))
    render(2).save(two, dpi=(144, 144))
    # tiffutil (Teil von macOS) legt beide Bilder als Auflösungsstufen in eine Datei
    subprocess.run(["/usr/bin/tiffutil", "-cathidpicheck", str(one), str(two), "-out", str(target)],
                   check=True, capture_output=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Aufruf: make_dmg_background.py <ziel.tiff>")
    main(Path(sys.argv[1]))
