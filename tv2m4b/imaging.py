"""Bildverarbeitung: quadratische 1000×1000-Bilder ohne Verzerrung, Cover mit Text.

Quadratisch ohne Verzerrung („Auffüllen mit unscharfem Hintergrund“):
    Das Originalbild wird vollständig und mit korrektem Seitenverhältnis in das
    Quadrat eingepasst (hoch- oder herunterskaliert). Die freien Flächen werden
    mit einer stark weichgezeichneten, leicht abgedunkelten Vergrößerung
    desselben Bildes gefüllt – so entstehen keine harten schwarzen Balken.

Cover:
    Auf das quadratische Bild kommen Titel (oben) und Thema (unten) in möglichst
    großer, automatisch umbrochener Schrift. Die Schriftfarbe richtet sich nach
    der Helligkeit des Bereichs hinter dem Text: hell → schwarz, dunkel → weiß.
    Eine dünne Kontur in der Gegenfarbe sorgt für Lesbarkeit auf unruhigem Grund.
"""

from __future__ import annotations

import io
import logging
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, ImageStat

log = logging.getLogger(__name__)

SIZE = 1000
MARGIN = 50

# Schriften, die auf jedem aktuellen macOS vorhanden sind (in dieser Reihenfolge probiert).
_FONT_CANDIDATES_BOLD = [
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
    ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", 0),
    ("/System/Library/Fonts/Helvetica.ttc", 1),
    ("/Library/Fonts/Arial Unicode.ttf", 0),
]
_FONT_CANDIDATES_REGULAR = [
    ("/System/Library/Fonts/Supplemental/Arial.ttf", 0),
    ("/System/Library/Fonts/Helvetica.ttc", 0),
] + _FONT_CANDIDATES_BOLD


def _font_spec(bold: bool) -> tuple[str, int] | None:
    from .app_paths import resource_path

    bundled = resource_path("fonts/cover-bold.ttf" if bold else "fonts/cover-regular.ttf")
    if bundled.exists():
        return str(bundled), 0
    for path, index in _FONT_CANDIDATES_BOLD if bold else _FONT_CANDIDATES_REGULAR:
        if Path(path).exists():
            return path, index
    return None


def load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    spec = _font_spec(bold)
    if spec:
        try:
            return ImageFont.truetype(spec[0], size=size, index=spec[1])
        except OSError as e:
            log.warning("Schrift %s nicht ladbar: %s", spec[0], e)
    return ImageFont.load_default(size=size)


# ---------------------------------------------------------------------------
# Grundfunktionen
# ---------------------------------------------------------------------------


def open_image(data: bytes | Path) -> Image.Image:
    """Bild öffnen, EXIF-Drehung anwenden und nach RGB konvertieren."""
    img = Image.open(io.BytesIO(data) if isinstance(data, (bytes, bytearray)) else data)
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (0, 0, 0))
        bg.paste(img, mask=img.split()[-1])
        return bg
    return img.convert("RGB")


def square(img: Image.Image, size: int = SIZE) -> Image.Image:
    """Bild verzerrungsfrei in ein Quadrat einpassen (Hintergrund: weichgezeichnetes Bild)."""
    w, h = img.size
    # Hintergrund: Bild so vergrößern, dass es das Quadrat füllt, dann weichzeichnen.
    scale_bg = max(size / w, size / h)
    bg = img.resize((max(1, round(w * scale_bg)), max(1, round(h * scale_bg))), Image.Resampling.BILINEAR)
    left = (bg.width - size) // 2
    top = (bg.height - size) // 2
    bg = bg.crop((left, top, left + size, top + size))
    bg = bg.filter(ImageFilter.GaussianBlur(radius=size / 25))
    bg = ImageEnhance.Brightness(bg).enhance(0.7)
    # Vordergrund: komplett sichtbar, Seitenverhältnis bleibt erhalten.
    scale_fg = min(size / w, size / h)
    fg = img.resize((max(1, round(w * scale_fg)), max(1, round(h * scale_fg))), Image.Resampling.LANCZOS)
    bg.paste(fg, ((size - fg.width) // 2, (size - fg.height) // 2))
    return bg


def to_jpeg(img: Image.Image, quality: int = 85) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality, optimize=True, progressive=False)
    return buf.getvalue()


def luminance(img: Image.Image, box: tuple[int, int, int, int] | None = None) -> float:
    """Mittlere Helligkeit (0–255) eines Bildes oder Bildausschnitts."""
    region = img.crop(box) if box else img
    return ImageStat.Stat(region.convert("L")).mean[0]


def is_mostly_black(img: Image.Image) -> bool:
    """Schwarzbild/Abblende? (für die Wahl brauchbarer Screenshots)"""
    stat = ImageStat.Stat(img.convert("L"))
    return stat.mean[0] < 18 or stat.stddev[0] < 6


# ---------------------------------------------------------------------------
# Text-Layout
# ---------------------------------------------------------------------------


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str] | None:
    """Text wortweise umbrechen. ``None``, wenn ein einzelnes Wort zu breit ist."""
    lines: list[str] = []
    for paragraph in text.split("\n"):
        words = paragraph.split()
        line = ""
        for w in words:
            test = f"{line} {w}".strip()
            if draw.textlength(test, font=font) <= max_width:
                line = test
            else:
                if not line:
                    return None
                lines.append(line)
                line = w
                if draw.textlength(w, font=font) > max_width:
                    return None
        if line:
            lines.append(line)
    return lines


def fit_text(text: str, box_w: int, box_h: int, bold: bool, max_size: int = 160, min_size: int = 18):
    """Größte Schriftgröße suchen, bei der der umbrochene Text in die Box passt.

    :return: (Font, Zeilen, Zeilenhöhe)
    """
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    lo, hi = min_size, max_size
    best = None
    while lo <= hi:
        mid = (lo + hi) // 2
        font = load_font(mid, bold)
        lines = _wrap(probe, text, font, box_w)
        line_h = int(mid * 1.15)
        if lines is not None and line_h * len(lines) <= box_h:
            best = (font, lines, line_h)
            lo = mid + 1
        else:
            hi = mid - 1
    if best is None:
        # Notfall: kleinste Größe, lange Wörter hart umbrechen, überzählige Zeilen kürzen.
        font = load_font(min_size, bold)
        line_h = int(min_size * 1.15)
        chars = max(4, int(box_w / (min_size * 0.55)))
        lines = []
        for para in text.split("\n"):
            lines += [para[i : i + chars] for i in range(0, len(para), chars)] or [""]
        max_lines = max(1, box_h // line_h)
        if len(lines) > max_lines:
            lines = lines[:max_lines]
            lines[-1] = lines[-1][: max(1, len(lines[-1]) - 1)] + "…"
        best = (font, lines, line_h)
    return best


def _draw_block(img: Image.Image, text: str, box: tuple[int, int, int, int], bold: bool, max_size: int, valign: str) -> None:
    """Textblock in Box zeichnen – Farbe abhängig von der Helligkeit des Hintergrunds."""
    if not text.strip():
        return
    x0, y0, x1, y1 = box
    font, lines, line_h = fit_text(text, x1 - x0, y1 - y0, bold, max_size=max_size)
    block_h = line_h * len(lines)
    y = y0 if valign == "top" else (y1 - block_h if valign == "bottom" else y0 + (y1 - y0 - block_h) // 2)
    text_box = (x0, max(0, y), x1, min(img.height, y + block_h))
    bright = luminance(img, text_box) > 128
    fill, stroke = ((0, 0, 0), (255, 255, 255)) if bright else ((255, 255, 255), (0, 0, 0))
    size = getattr(font, "size", 20)
    draw = ImageDraw.Draw(img)
    for ln in lines:
        w = draw.textlength(ln, font=font)
        draw.text(
            (x0 + (x1 - x0 - w) / 2, y), ln, font=font, fill=fill,
            stroke_width=max(1, size // 28), stroke_fill=stroke,
        )
        y += line_h


def make_cover(base: Image.Image, titles: list[str], topic: str) -> Image.Image:
    """Cover im Standardstil (Kompatibilitäts-Hülle um ``cover.render``)."""
    from . import cover

    content = cover.CoverContent(title="\n".join(t for t in titles if t.strip()), topic=topic, footer=topic,
                                 sources=[to_jpeg(base, quality=92)])
    return cover.render(content, cover.CoverStyle(strip_topic=False))


def pixel_area(data: bytes) -> int:
    """Pixelfläche eines Bildes (0, wenn nicht lesbar)."""
    try:
        with Image.open(io.BytesIO(data)) as im:
            return im.width * im.height
    except Exception:
        return 0
