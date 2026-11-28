"""Cover-Gestaltung: Stile, Rendering, Zufallsvorschläge und Speicherung in der M4B-Datei.

Begriffe
--------
``CoverContent``  *Was* auf dem Cover steht und welche Bilder zur Verfügung
                  stehen (Titel, Untertitel, Fußzeile, Plakette, Ausgangsbilder).
``CoverStyle``    *Wie* es aussieht (Schrift, Farben, Band, Position, Collage,
                  ein-/ausgeblendete Elemente, Kürzungsregeln).
``render()``      erzeugt aus beidem ein quadratisches Bild (Standard 1000×1000).

Aufbau eines Covers
-------------------
* **Hintergrund**: ein Ausgangsbild verzerrungsfrei quadratisch (unscharf
  aufgefüllt, siehe ``imaging.square``) – oder eine Collage 2×2 / 3×3 aus den
  Bildern mehrerer Folgen bzw. Kapitel.
* **Titelblock** (oben, Mitte oder unten): Titel groß, darunter der Untertitel
  (z. B. „Staffel 2026 · 5 Folgen“), optional auf einem halbtransparenten Band.
* **Gegenüberliegender Rand**: links die Fußzeile (Sender/Thema), rechts die
  Plaketten (Folgenbereich „E1–E5“, „Hörfassung“).

Speicherung
-----------
In der **M4B-Datei** (iTunes-Freiform-Felder, von Playern ignoriert, wenige KB):

``----:com.tv2m4b:cover_content``   JSON: Texte des Covers
``----:com.tv2m4b:cover_style``     JSON: aktuell verwendeter Stil
``----:com.tv2m4b:cover_styles``    JSON: die 10 Vorschläge
``----:com.tv2m4b:cover_cache_id``  Kennung des lokalen Cover-Speichers

Im **lokalen Cover-Speicher** (``cover_cache``, ``<arbeit>/cover/<kennung>/``):
Ausgangsbilder, Collagebilder, Videobilder und Vorschaubilder. Fehlt er (anderer
Mac, aufgeräumt), nutzt der Editor die Bilder aus der Datei als Ersatz.
Dateien früherer Versionen mit eingebetteten Bildfeldern bleiben lesbar.
Das sichtbare Cover bleibt immer das **erste** ``covr``-Bild.

Schriften
---------
Freie Schriften (SIL Open Font License, siehe ``resources/fonts/`` und ``LIZENZEN.md``),
Liste in ``FONTS``. Zierschriften (``decorative``) kommen in den Zufallsvorschlägen
seltener vor, weil sie auf kleinen Player-Covers schwerer lesbar sind.
"""

from __future__ import annotations

import io
import json
import logging
import random
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

from . import imaging
from .app_paths import resource_path

log = logging.getLogger(__name__)

SIZE = 1000

# ---------------------------------------------------------------------------
# Schriften
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FontSpec:
    label: str  # „Name – kurze Beschreibung“ (Schriftauswahl im Editor)
    title_file: str  # Schrift für den Titel
    small_file: str  # Schrift für Untertitel, Fußzeile, Plaketten
    decorative: bool = False  # Zierschrift → in Zufallsvorschlägen seltener

    @property
    def name(self) -> str:
        return self.label.split(" – ")[0]

    @property
    def description(self) -> str:
        return self.label.partition(" – ")[2]


#: Alle Schriften enthalten ä ö ü Ä Ö Ü ß „ “ – (geprüft beim Einbau, siehe test_cover.py).
#: Smooch Sans, Grenze Gotisch und Edu Hand sind feste Schnitte aus den variablen Google-Fonts
#: (fontTools-Instancer, Strichstärke 800/700/700), damit der Titel kräftig genug ist. Coral Pixels
#: ist eine Farbschrift (COLR) und wurde einfarbig gemacht – sonst fehlen Teile der Buchstaben, weil
#: das Rendering den Text selbst einfärbt. Aufbereitung: scripts/prepare_fonts.py.
FONTS: dict[str, FontSpec] = {
    "lato": FontSpec("Lato – klar & modern", "Lato-Black.ttf", "Lato-Regular.ttf"),
    "bebas": FontSpec("Bebas Neue – Plakat, schmal", "BebasNeue-Regular.ttf", "Lato-Regular.ttf"),
    "abril": FontSpec("Abril Fatface – elegante Serife", "AbrilFatface-Regular.ttf", "Lato-Regular.ttf"),
    "courier": FontSpec("Courier Prime – Schreibmaschine", "CourierPrime-Bold.ttf", "CourierPrime-Bold.ttf"),
    "kalam": FontSpec("Kalam – handschriftlich", "Kalam-Bold.ttf", "Kalam-Bold.ttf"),
    "bluu": FontSpec("Bluu Next – kantige Serife", "BluuNext-Bold.ttf", "Lato-Regular.ttf"),
    "young": FontSpec("Young Serif – runde Serife", "YoungSerif-Regular.ttf", "YoungSerif-Regular.ttf"),
    "dela": FontSpec("Dela Gothic One – kräftig & breit", "DelaGothicOne-Regular.ttf", "Lato-Regular.ttf"),
    "fraktur": FontSpec("UnifrakturCook – Fraktur", "UnifrakturCook-Bold.ttf", "Lato-Regular.ttf", True),
    "patrick": FontSpec("Patrick Hand – lesbare Handschrift", "PatrickHand-Regular.ttf", "PatrickHand-Regular.ttf"),
    # seit 0.2.11
    "sekuya": FontSpec("Sekuya – futuristisch, kantig", "Sekuya-Regular.ttf", "Lato-Regular.ttf"),
    "exile": FontSpec("Exile – Endzeit, verwittert", "Exile-Regular.ttf", "Lato-Regular.ttf"),
    "montserrat_alt": FontSpec("Montserrat Alternates – geometrisch, verspielt",
                               "MontserratAlternates-ExtraBold.ttf", "Lato-Regular.ttf"),
    "russo": FontSpec("Russo One – sportlich, technisch", "RussoOne-Regular.ttf", "Lato-Regular.ttf"),
    "smooch": FontSpec("Smooch Sans – sehr schmal, modern", "SmoochSans-ExtraBold.ttf", "Lato-Regular.ttf"),
    "delius": FontSpec("Delius – weich, freundlich", "Delius-Regular.ttf", "Delius-Regular.ttf"),
    "metal": FontSpec("Metal Mania – Heavy Metal", "MetalMania-Regular.ttf", "Lato-Regular.ttf", True),
    "blackops": FontSpec("Black Ops One – Militär, Schablone", "BlackOpsOne-Regular.ttf", "Lato-Regular.ttf"),
    "rammetto": FontSpec("Rammetto One – fett, rund, Comic", "RammettoOne-Regular.ttf", "Lato-Regular.ttf"),
    "grenze": FontSpec("Grenze Gotisch – moderne Gotik", "GrenzeGotisch-Bold.ttf", "Lato-Regular.ttf", True),
    "protest": FontSpec("Protest Guerrilla – Protestplakat, Pinsel", "ProtestGuerrilla-Regular.ttf",
                        "Lato-Regular.ttf"),
    "monoton": FontSpec("Monoton – Retro-Neon, Linien", "Monoton-Regular.ttf", "Lato-Regular.ttf", True),
    "edu_hand": FontSpec("Edu AU VIC WA NT Hand – Schulschrift", "EduAUVICWANTHand-Bold.ttf",
                         "EduAUVICWANTHand-Bold.ttf", True),
    "bruno": FontSpec("Bruno Ace SC – Science-Fiction, Kapitälchen", "BrunoAceSC-Regular.ttf", "Lato-Regular.ttf"),
    "coral": FontSpec("Coral Pixels – Pixel, Retro-Spiel", "CoralPixels-Mono.ttf", "Lato-Regular.ttf", True),
    "caesar": FontSpec("Caesar Dressing – antik, römisch", "CaesarDressing-Regular.ttf", "Lato-Regular.ttf", True),
}

#: Entfallene Schriften → Ersatz beim Laden älterer Stile (Terminal Grotesque entfiel mit 0.2.11)
FONT_REPLACEMENTS = {"terminal": "monoton"}

#: Ersatzzeichen, falls eine Schrift ein Satzzeichen nicht enthält
GLYPH_FALLBACKS = {
    "–": "-", "—": "-", "…": "...", "„": '"', "“": '"', "”": '"', "‚": "'", "‘": "'", "’": "'",
    "·": "-", "»": '"', "«": '"', "×": "x",
}
_glyph_cache: dict[tuple[str, str], bool] = {}

_font_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def font(file: str, size: int):
    """Mitgelieferte Schrift laden (mit Zwischenspeicher und Ersatz bei Fehlen)."""
    key = (file, size)
    if key not in _font_cache:
        path = resource_path(f"fonts/{file}")
        try:
            _font_cache[key] = ImageFont.truetype(str(path), size=size)
        except OSError:
            log.warning("Schrift %s fehlt – verwende Ersatzschrift", path)
            _font_cache[key] = imaging.load_font(size, bold=True)
    return _font_cache[key]


def _glyph_bitmap(f, ch: str) -> bytes:
    im = Image.new("L", (90, 90), 0)
    ImageDraw.Draw(im).text((10, 5), ch, font=f, fill=255)
    return im.tobytes()


def has_glyph(file: str, ch: str) -> bool:
    """Enthält die Schrift ein Zeichen? Vergleich mit dem Ersatzzeichen („Tofu“) der Schrift."""
    key = (file, ch)
    if key not in _glyph_cache:
        if ch.isspace():
            _glyph_cache[key] = True
        else:
            f = font(file, 48)
            _glyph_cache[key] = _glyph_bitmap(f, ch) != _glyph_bitmap(f, "\U0010FFFD")
    return _glyph_cache[key]


def safe_text(text: str, file: str) -> str:
    """Satzzeichen, die der Schrift fehlen, durch einfache Ersatzzeichen ersetzen."""
    return "".join(GLYPH_FALLBACKS[c] if c in GLYPH_FALLBACKS and not has_glyph(file, c) else c for c in text)


# ---------------------------------------------------------------------------
# Datenklassen
# ---------------------------------------------------------------------------

POSITIONS = {"top": "oben", "center": "Mitte", "bottom": "unten"}
LAYOUTS = {"single": "Einzelbild", "collage4": "Collage 2×2", "collage9": "Collage 3×3",
           "rows3": "Collage 3 Zeilen", "cols3": "Collage 3 Spalten",
           # seit 0.2.11: zwei Bilder, „übereinander“ = waagerechte Trennlinie; Anteil des ersten Bildes zuerst
           "stack50": "2 Bilder übereinander 50:50", "stack75": "2 Bilder übereinander 75:25",
           "stack25": "2 Bilder übereinander 25:75", "side50": "2 Bilder nebeneinander 50:50",
           "side75": "2 Bilder nebeneinander 75:25", "side25": "2 Bilder nebeneinander 25:75"}

#: Raster je Collage-Art: (Zeilen, Spalten, Richtung des Ausschnittsreglers)
#: Quadrate und hohe Spalten beschneiden 16:9-Bilder links/rechts → waagerecht ("h");
#: breite Zeilen (3:1) beschneiden oben/unten → senkrecht ("v"). Die Richtung wird nur noch für
#: die Übernahme alter, einachsiger Stile gebraucht – heute hat jedes Feld beide Regler.
GRIDS: dict[str, tuple[int, int, str]] = {
    "collage4": (2, 2, "h"), "collage9": (3, 3, "h"), "rows3": (3, 1, "v"), "cols3": (1, 3, "h"),
    "stack50": (2, 1, "v"), "stack75": (2, 1, "v"), "stack25": (2, 1, "v"),
    "side50": (1, 2, "h"), "side75": (1, 2, "h"), "side25": (1, 2, "h"),
}

#: Ungleiche Aufteilung: (Gewichte der Zeilen, Gewichte der Spalten); fehlt ein Eintrag, sind alle gleich.
GRID_WEIGHTS: dict[str, tuple[tuple[int, ...], tuple[int, ...]]] = {
    "stack75": ((3, 1), (1,)), "stack25": ((1, 3), (1,)),
    "side75": ((1,), (3, 1)), "side25": ((1,), (1, 3)),
}


def grid_weights(layout: str) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Gewichte der Zeilen und Spalten einer Collage-Art (gleich große Felder: lauter Einsen)."""
    rows, cols, _ = GRIDS[layout]
    return GRID_WEIGHTS.get(layout, ((1,) * rows, (1,) * cols))


def split_sizes(total: int, weights: tuple[int, ...], gap: int) -> list[int]:
    """``total`` Pixel abzüglich der Fugen nach ``weights`` aufteilen (Rundungsrest ins letzte Feld)."""
    usable = total - gap * (len(weights) - 1)
    sizes = [usable * w // sum(weights) for w in weights]
    sizes[-1] = usable - sum(sizes[:-1])
    return sizes
ZOOM_MAX = 2.5
SINGLE_ZOOM_MAX = 4.0
ALIGNS = {"left": "links", "center": "zentriert", "right": "rechts"}
BAND_MODES = {"full": "volle Breite", "text": "nur hinter dem Text"}
ELEMENTS = {"title": "Titel", "subtitle": "Untertitel", "footer": "Fußzeile", "badges": "Plaketten"}
FREE_TEXT_FONTS = {"small": "wie Untertitel", "title": "wie Titel"}
FREE_TEXT_DEFAULT = (0.5, 0.6)  # Ausgangsposition des Freitexts


def _clamp(value, lo: float, hi: float, default: float) -> float:
    try:
        return min(hi, max(lo, float(value)))
    except (TypeError, ValueError):
        return default


def _clamp_list(values, n: int, lo: float, hi: float, default: float) -> list[float]:
    out = [_clamp(v, lo, hi, default) for v in (values or [])]
    return (out + [default] * n)[:n]


@dataclass
class CoverStyle:
    """Gestaltung eines Covers (alle Werte JSON-tauglich)."""

    font: str = "lato"
    text_color: str = "#FFFFFF"
    stroke_color: str = "#000000"
    stroke_width: int = 2  # Pixel bei 1000 px Kantenlänge
    band: bool = True
    band_color: str = "#000000"
    band_opacity: int = 55  # Prozent
    accent_color: str = "#F2C230"  # Plaketten
    position: str = "top"
    layout: str = "single"
    image_index: int = 0
    show_title: bool = True
    show_subtitle: bool = True
    show_footer: bool = True
    show_badge: bool = True
    show_ad_badge: bool = True
    max_title_lines: int = 3
    strip_brackets: bool = True  # Klammerzusätze und Folgennummern entfernen
    strip_topic: bool = True  # „Tatort: “ vor dem Titel entfernen
    custom_title: str = ""
    # Größen in Prozent (50–200) relativ zur Standardgröße
    badge_scale: int = 100
    subtitle_scale: int = 100
    footer_scale: int = 100
    # Bildauswahl: „s:2“ = Ausgangsbild 3, „c:5“ = Kapitelbild 6, „f:0“ = Videobild 1; leer = automatisch
    image_ref: str = ""
    collage_refs: list[str] = field(default_factory=list)  # veraltet (bis Version mit Raster) – wird übernommen
    # Collage-Raster je Art (collage4, collage9, rows3, cols3): genau so viele Felder wie das Raster
    # hat, "" = leeres Feld (Grundfarbe); leere Liste = automatisch. Getrennt gespeichert, damit das
    # Umschalten zwischen den Arten nichts verliert.
    collage4_refs: list[str] = field(default_factory=list)
    collage9_refs: list[str] = field(default_factory=list)
    rows3_refs: list[str] = field(default_factory=list)
    cols3_refs: list[str] = field(default_factory=list)
    # Bildausschnitt je Feld in beiden Richtungen (0 … 1, Mitte 0.5): fx links↔rechts, fy oben↔unten
    collage4_fx: list[float] = field(default_factory=list)
    collage9_fx: list[float] = field(default_factory=list)
    rows3_fx: list[float] = field(default_factory=list)
    cols3_fx: list[float] = field(default_factory=list)
    collage4_fy: list[float] = field(default_factory=list)
    collage9_fy: list[float] = field(default_factory=list)
    rows3_fy: list[float] = field(default_factory=list)
    cols3_fy: list[float] = field(default_factory=list)
    # veraltet (nur eine Richtung) – wird beim Laden in fx bzw. fy übernommen
    collage4_focus: list[float] = field(default_factory=list)
    collage9_focus: list[float] = field(default_factory=list)
    rows3_focus: list[float] = field(default_factory=list)
    cols3_focus: list[float] = field(default_factory=list)
    # Vergrößerung je Feld (1.0 … 2.5)
    collage4_zoom: list[float] = field(default_factory=list)
    collage9_zoom: list[float] = field(default_factory=list)
    rows3_zoom: list[float] = field(default_factory=list)
    cols3_zoom: list[float] = field(default_factory=list)
    # Zwei-Bild-Collagen (seit 0.2.11) – gleiche Bedeutung wie oben
    stack50_refs: list = field(default_factory=list)
    stack50_fx: list = field(default_factory=list)
    stack50_fy: list = field(default_factory=list)
    stack50_zoom: list = field(default_factory=list)
    stack75_refs: list = field(default_factory=list)
    stack75_fx: list = field(default_factory=list)
    stack75_fy: list = field(default_factory=list)
    stack75_zoom: list = field(default_factory=list)
    stack25_refs: list = field(default_factory=list)
    stack25_fx: list = field(default_factory=list)
    stack25_fy: list = field(default_factory=list)
    stack25_zoom: list = field(default_factory=list)
    side50_refs: list = field(default_factory=list)
    side50_fx: list = field(default_factory=list)
    side50_fy: list = field(default_factory=list)
    side50_zoom: list = field(default_factory=list)
    side75_refs: list = field(default_factory=list)
    side75_fx: list = field(default_factory=list)
    side75_fy: list = field(default_factory=list)
    side75_zoom: list = field(default_factory=list)
    side25_refs: list = field(default_factory=list)
    side25_fx: list = field(default_factory=list)
    side25_fy: list = field(default_factory=list)
    side25_zoom: list = field(default_factory=list)
    collage_bg: str = "#000000"  # Grundfarbe für leere Felder und Fugen
    # Einzelbild: Vergrößerung 1 = ganzes Bild (unscharf aufgefüllt) … ca. 1,78 = füllt (16:9) … 4
    single_fx: float = 0.5
    single_fy: float = 0.5
    single_zoom: float = 1.0
    # Frei gestalten: Elemente per Regler/Ziehen positionieren (Mittelpunkt, 0 … 1 der Kantenlänge)
    free_layout: bool = False
    title_x: float = 0.5
    title_y: float = 0.2
    subtitle_x: float = 0.5
    subtitle_y: float = 0.4
    footer_x: float = 0.15
    footer_y: float = 0.95
    badges_x: float = 0.85
    badges_y: float = 0.95
    title_align: str = "center"  # left | center | right (im freien Modus)
    title_width: int = 100  # Breite des Titelblocks in % der nutzbaren Breite (40–100, freier Modus)
    band_mode: str = "full"  # full = volle Breite | text = nur hinter dem Text
    # Freitext (nur im freien Modus, anfangs aus)
    free_text_enabled: bool = False
    free_text: str = ""
    free_text_x: float = 0.5
    free_text_y: float = 0.6
    free_text_scale: int = 100  # % der Grundgröße (50–300)
    free_text_font: str = "small"  # small = wie Untertitel | title = wie Titel

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_dict(cls, d: dict) -> "CoverStyle":
        known = {f.name for f in fields(cls)}
        s = cls(**{k: v for k, v in (d or {}).items() if k in known})
        s.font = FONT_REPLACEMENTS.get(s.font, s.font)
        if s.font not in FONTS:
            s.font = "lato"
        if s.position not in POSITIONS:
            s.position = "top"
        if s.layout not in LAYOUTS:
            s.layout = "single"
        s.max_title_lines = max(1, min(4, int(s.max_title_lines)))
        s.band_opacity = max(0, min(100, int(s.band_opacity)))
        s.stroke_width = max(0, min(12, int(s.stroke_width)))
        for name in ("badge_scale", "subtitle_scale", "footer_scale"):
            setattr(s, name, max(50, min(200, int(getattr(s, name)))))
        s.collage_refs = [str(r) for r in (s.collage_refs or []) if isinstance(r, str)][:9]
        for layout, (rows, cols, axis) in GRIDS.items():
            n = rows * cols
            refs = [str(r) if isinstance(r, str) else "" for r in (getattr(s, f"{layout}_refs") or [])]
            setattr(s, f"{layout}_refs", (refs + [""] * n)[:n] if refs else [])
            # alter einachsiger Ausschnitt → passende Richtung
            if hasattr(s, f"{layout}_focus"):  # gibt es nur bei den älteren Collage-Arten
                old = getattr(s, f"{layout}_focus") or []
                if old and not getattr(s, f"{layout}_fx") and not getattr(s, f"{layout}_fy"):
                    setattr(s, f"{layout}_fx" if axis == "h" else f"{layout}_fy", list(old))
                setattr(s, f"{layout}_focus", [])
            for kind, lo, hi, default in (("fx", 0.0, 1.0, 0.5), ("fy", 0.0, 1.0, 0.5), ("zoom", 1.0, ZOOM_MAX, 1.0)):
                setattr(s, f"{layout}_{kind}", _clamp_list(getattr(s, f"{layout}_{kind}"), n, lo, hi, default))
        s.single_fx = _clamp(s.single_fx, 0.0, 1.0, 0.5)
        s.single_fy = _clamp(s.single_fy, 0.0, 1.0, 0.5)
        s.single_zoom = _clamp(s.single_zoom, 1.0, SINGLE_ZOOM_MAX, 1.0)
        for name in ELEMENTS:
            for axis_name in ("x", "y"):
                setattr(s, f"{name}_{axis_name}", _clamp(getattr(s, f"{name}_{axis_name}"), 0.0, 1.0, 0.5))
        s.free_layout = bool(s.free_layout)
        if s.title_align not in ALIGNS:
            s.title_align = "center"
        if s.band_mode not in BAND_MODES:
            s.band_mode = "full"
        s.title_width = max(40, min(100, int(s.title_width)))
        s.free_text_x = _clamp(s.free_text_x, 0.0, 1.0, FREE_TEXT_DEFAULT[0])
        s.free_text_y = _clamp(s.free_text_y, 0.0, 1.0, FREE_TEXT_DEFAULT[1])
        s.free_text_scale = int(_clamp(s.free_text_scale, 50, 300, 100))
        if s.free_text_font not in FREE_TEXT_FONTS:
            s.free_text_font = "small"
        s.free_text = str(s.free_text or "")
        s.free_text_enabled = bool(s.free_text_enabled)
        # Übernahme aus der Vorversion: Liste gewählter Collagebilder → Raster der aktuellen Größe
        if s.collage_refs and not s.collage4_refs and not s.collage9_refs:
            n = 4 if s.layout == "collage4" or len(s.collage_refs) <= 4 else 9
            setattr(s, f"collage{n}_refs", (s.collage_refs + [""] * n)[:n])
        s.collage_refs = []
        return s

    def grid_for(self, layout: str) -> tuple[list[str], list[float], list[float], list[float]]:
        """Raster (Verweise, fx, fy, Vergrößerungen) einer Collage-Art; leere Verweise = automatisch."""
        rows, cols, _ = GRIDS[layout]
        n = rows * cols
        refs = getattr(self, f"{layout}_refs")
        fx = (list(getattr(self, f"{layout}_fx")) + [0.5] * n)[:n]
        fy = (list(getattr(self, f"{layout}_fy")) + [0.5] * n)[:n]
        zoom = (list(getattr(self, f"{layout}_zoom")) + [1.0] * n)[:n]
        return refs, fx, fy, zoom

    def grid(self, n: int) -> tuple[list[str], list[float]]:
        """Kurzform für die quadratischen Raster (4 = 2×2, 9 = 3×3): (Verweise, waagerechte Ausschnitte)."""
        refs, fx, _, _ = self.grid_for("collage4" if n == 4 else "collage9")
        return refs, fx

    @classmethod
    def from_json(cls, text: str) -> "CoverStyle":
        try:
            return cls.from_dict(json.loads(text)) if text else cls()
        except (ValueError, TypeError):
            return cls()


@dataclass
class CoverContent:
    """Inhalte eines Covers. ``sources``/``collage`` sind JPEG-Bytes."""

    title: str
    topic: str = ""
    subtitle: str = ""
    footer: str = ""
    badge: str = ""
    is_ad: bool = False
    sources: list[bytes] = field(default_factory=list)
    collage: list[bytes] = field(default_factory=list)
    # Kapitelbilder (16:9-Kern, nur im Editor geladen – nicht im Paket gespeichert)
    chapters: list[bytes] = field(default_factory=list)
    # Videobilder (alle N Sekunden; nur im lokalen Cover-Speicher)
    frames: list[bytes] = field(default_factory=list)
    frame_labels: list[str] = field(default_factory=list)

    def meta(self) -> dict:
        return {k: getattr(self, k) for k in ("title", "topic", "subtitle", "footer", "badge", "is_ad")}


# ---------------------------------------------------------------------------
# Farben & Kontrast (WCAG)
# ---------------------------------------------------------------------------


def rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except (ValueError, IndexError):
        return 255, 255, 255


def rel_luminance(c: tuple[int, int, int]) -> float:
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (ch(x) for x in c[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    la, lb = sorted((rel_luminance(a), rel_luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _mix(a, b, alpha: float):
    return tuple(int(x * (1 - alpha) + y * alpha) for x, y in zip(a, b))


# ---------------------------------------------------------------------------
# Texte aufbereiten
# ---------------------------------------------------------------------------


def display_title(content: CoverContent, style: CoverStyle) -> str:
    """Titel gemäß Kürzungsregeln des Stils."""
    from .series import strip_numbering

    t = (style.custom_title or content.title or "").strip()
    if style.custom_title:
        return t
    # „Thema – Staffel 2026“: Die Staffel steht schon im Untertitel → nur den Seriennamen zeigen.
    if content.subtitle and re.search(r"\bStaffel\b", content.subtitle):
        t = re.sub(r"\s*[–—-]\s*Staffel\s+\d+\s*$", "", t).strip() or t
    if style.strip_topic and content.topic and t.lower().startswith(content.topic.lower()):
        rest = t[len(content.topic):].lstrip(" :-–|")
        # Nur entfernen, wenn danach ein echter Titel bleibt (nicht „Staffel 2“, „Folge 3“ …).
        if rest and not re.match(r"(Staffel|Folge|Teil|Episode)\b", rest, re.I):
            t = rest
    if style.strip_brackets:
        t = strip_numbering(t) or t
        t = re.sub(r"\s*\([^)]*\)", "", t).strip() or t
    return t


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _open(data: bytes) -> Image.Image:
    return imaging.open_image(data)


def _cover_crop_wide(data: bytes, width: int = 352) -> Image.Image:
    """Vorschaubild im 16:9-Format (für die Bildauswahl im Editor)."""
    return ImageOps.fit(_open(data), (width, width * 9 // 16), Image.Resampling.LANCZOS)


def _cover_crop(img: Image.Image, size: int) -> Image.Image:
    return ImageOps.fit(img, (size, size), Image.Resampling.LANCZOS)


def collage_pool(content: CoverContent) -> list[bytes]:
    """Bilder für die Collage: Folgen-/Kapitelbilder, ergänzt um die Ausgangsbilder (ohne Dubletten)."""
    pool, seen = [], set()
    for b in list(content.collage) + list(content.sources):
        key = (len(b), b[:64])
        if key not in seen:
            seen.add(key)
            pool.append(b)
    return pool


def collage_pool_refs(content: CoverContent) -> list[str]:
    """Verweise auf die Bilder von :func:`collage_pool` – gleiche Reihenfolge, gleiche Dubletten-Regel.

    „k:i“ = Collagebild i (``content.collage``), „s:j“ = Ausgangsbild j. Damit lässt sich die
    automatische Wahl eines Rasters in eine bearbeitbare, manuelle Belegung übernehmen (0.3.2).
    """
    refs, seen = [], set()
    for kind, images in (("k", content.collage), ("s", content.sources)):
        for i, b in enumerate(images):
            key = (len(b), b[:64])
            if key not in seen:
                seen.add(key)
                refs.append(f"{kind}:{i}")
    return refs


def resolve_ref(content: CoverContent, ref: str) -> bytes | None:
    """Bildverweis auflösen; ``None`` wenn nicht vorhanden.

    „s:2“ Ausgangsbild, „c:5“ Kapitelbild, „f:3“ Videobild, „k:1“ Collagebild (automatische Wahl).
    """
    kind, _, idx = (ref or "").partition(":")
    try:
        i = int(idx)
    except ValueError:
        return None
    pool = {"s": content.sources, "c": content.chapters, "f": content.frames, "k": content.collage}.get(kind, [])
    return pool[i] if 0 <= i < len(pool) else None


def single_image(content: CoverContent, style: CoverStyle) -> bytes | None:
    """Bild für das Einzelbild-Cover: gewählter Verweis, sonst Ausgangsbild ``image_index``."""
    if style.image_ref:
        data = resolve_ref(content, style.image_ref)
        if data:
            return data
    if content.sources:
        return content.sources[style.image_index % len(content.sources)]
    return content.chapters[0] if content.chapters else None


def collage_images(content: CoverContent, style: CoverStyle) -> tuple[list[bytes], bool]:
    """Bilder der aktuellen Collage (ohne leere Felder) und ob sie manuell angeordnet sind."""
    layout = style.layout if style.layout in GRIDS else "collage9"
    refs = style.grid_for(layout)[0]
    if refs:
        return [d for d in (resolve_ref(content, r) for r in refs if r) if d], True
    return collage_pool(content), False


def grid_cells(content: CoverContent, style: CoverStyle, layout: str) -> list[tuple[bytes | None, float, float, float]]:
    """Inhalt der Rasterfelder: (Bild oder ``None`` = leer, fx, fy, Vergrößerung).

    Manuell angeordnet → genau die gespeicherten Felder (leer bzw. nicht mehr
    auflösbar = Grundfarbe). Automatisch → Bilder aus dem Pool der Reihe nach.
    """
    rows, cols, _ = GRIDS[layout]
    n = rows * cols
    refs, fx, fy, zoom = style.grid_for(layout)
    if refs:
        return [(resolve_ref(content, r) if r else None, fx[k], fy[k], zoom[k]) for k, r in enumerate(refs)]
    pool = collage_pool(content)
    if not pool:
        return [(None, 0.5, 0.5, 1.0)] * n
    return [(pool[(k + style.image_index) % len(pool)], 0.5, 0.5, 1.0) for k in range(n)]


def _crop_box(iw: int, ih: int, width: int, height: int, zoom: float) -> tuple[float, float]:
    """Größe des Bildausschnitts für ein Feld (größtmöglich im Feld-Seitenverhältnis, geteilt durch zoom)."""
    aspect = width / height
    bw, bh = (ih * aspect, float(ih)) if iw / ih > aspect else (float(iw), iw / aspect)
    z = min(ZOOM_MAX, max(1.0, zoom))
    return bw / z, bh / z


def cell_room(iw: int, ih: int, width: int, height: int, zoom: float) -> tuple[bool, bool]:
    """Lässt sich der Ausschnitt waagerecht bzw. senkrecht verschieben? (für das Ausgrauen der Regler)"""
    bw, bh = _crop_box(iw, ih, width, height, zoom)
    return iw - bw > 1, ih - bh > 1


def crop_cell(img: Image.Image, width: int, height: int, fx: float = 0.5, fy: float = 0.5,
              zoom: float = 1.0) -> Image.Image:
    """Ausschnitt eines Bildes für ein Rasterfeld ``width``×``height``.

    Größter Ausschnitt im Seitenverhältnis des Feldes, um ``zoom`` verkleinert
    (= Vergrößerung) und um ``fx``/``fy`` (0…1) verschoben, soweit Platz ist.
    """
    iw, ih = img.size
    bw, bh = _crop_box(iw, ih, width, height, zoom)
    left = (iw - bw) * min(1.0, max(0.0, fx))
    top = (ih - bh) * min(1.0, max(0.0, fy))
    return img.crop((round(left), round(top), round(left + bw), round(top + bh))).resize(
        (width, height), Image.Resampling.LANCZOS)


def crop_tile(img: Image.Image, size: int, focus: float = 0.5) -> Image.Image:
    """Quadratischer Ausschnitt mit waagerechtem Fokus (Kurzform von ``crop_cell``)."""
    return crop_cell(img, size, size, focus, 0.5, 1.0)


def single_room(iw: int, ih: int, zoom: float) -> tuple[bool, bool]:
    """Einzelbild: ist das (vergrößerte) Bild breiter bzw. höher als das Quadrat?"""
    scale = min(1 / iw, 1 / ih) * zoom
    return iw * scale > 1.001, ih * scale > 1.001


def compose_single(img: Image.Image, size: int, fx: float = 0.5, fy: float = 0.5, zoom: float = 1.0) -> Image.Image:
    """Einzelbild-Cover: Einpassen (zoom 1, Rand unscharf aufgefüllt) → Füllen → weiter zoomen.

    Das Bild wird um ``zoom`` gegenüber „Einpassen“ vergrößert. Ist es in einer
    Richtung größer als das Quadrat, verschieben ``fx``/``fy`` den sichtbaren Teil;
    sonst bleibt es mittig, und der unscharfe Hintergrund füllt den Rest.
    """
    z = min(SINGLE_ZOOM_MAX, max(1.0, zoom))
    if z <= 1.0001:
        return imaging.square(img, size)
    canvas = imaging.square(img, size)  # unscharfer Hintergrund + Grundlage
    w, h = img.size
    scale = min(size / w, size / h) * z
    sw, sh = max(1, round(w * scale)), max(1, round(h * scale))
    big = img.resize((sw, sh), Image.Resampling.LANCZOS)
    x = -round((sw - size) * min(1.0, max(0.0, fx))) if sw > size else (size - sw) // 2
    y = -round((sh - size) * min(1.0, max(0.0, fy))) if sh > size else (size - sh) // 2
    canvas.paste(big, (x, y))
    return canvas


def cell_boxes(layout: str, size: int) -> list[tuple[int, int, int, int]]:
    """Position und Größe (x, y, Breite, Höhe) jedes Rasterfelds bei Kantenlänge ``size``.

    Felder zeilenweise von links oben; ungleiche Anteile (z. B. 75:25) über ``GRID_WEIGHTS``.
    """
    row_w, col_w = grid_weights(layout)
    gap = max(2, size // 250)
    heights, widths = split_sizes(size, row_w, gap), split_sizes(size, col_w, gap)
    ys = [sum(heights[:r]) + gap * r for r in range(len(heights))]
    xs = [sum(widths[:c]) + gap * c for c in range(len(widths))]
    return [(xs[c], ys[r], widths[c], heights[r]) for r in range(len(heights)) for c in range(len(widths))]


def _background(content: CoverContent, style: CoverStyle, size: int) -> Image.Image:
    if style.layout in GRIDS:
        cells = grid_cells(content, style, style.layout)
        if any(img is not None for img, *_ in cells) or style.grid_for(style.layout)[0]:
            canvas = Image.new("RGB", (size, size), rgb(style.collage_bg))  # Fugen + leere Felder
            for (x, y, w, h), (data, fx, fy, zoom) in zip(cell_boxes(style.layout, size), cells):
                if data is not None:
                    canvas.paste(crop_cell(_open(data), w, h, fx, fy, zoom), (x, y))
            return canvas
    data = single_image(content, style)
    if data:
        return compose_single(_open(data), size, style.single_fx, style.single_fy, style.single_zoom)
    # Kein Bild: ruhiger Farbverlauf aus der Bandfarbe
    base = rgb(style.band_color)
    canvas = Image.new("RGB", (size, size))
    d = ImageDraw.Draw(canvas)
    for y in range(size):
        d.line([(0, y), (size, y)], fill=_mix(base, (90, 90, 110), 0.25 + 0.5 * y / size))
    return canvas


#: Ungefähre Höhe (0 … 1) der Titelmitte je Position – für den Hinweis, welches Feld er überdeckt
TITLE_Y = {"top": 0.12, "center": 0.5, "bottom": 0.88}


def title_row(layout: str, position: str) -> int:
    """Zeile des Rasters, auf der der Titel bei dieser Position liegt (berücksichtigt 75:25 usw.)."""
    row_w, _ = grid_weights(layout)
    y, acc = TITLE_Y.get(position, 0.12) * sum(row_w), 0
    for r, w in enumerate(row_w):
        acc += w
        if y < acc:
            return r
    return len(row_w) - 1


def title_covers(layout: str, position: str) -> str:
    """Welche Felder der Titel bei dieser Position überdeckt – als Hinweistext."""
    rows, cols, _ = GRIDS[layout]
    row = title_row(layout, position)
    pos = {"top": "oben", "center": "in der Mitte", "bottom": "unten"}.get(position, position)
    row_w, col_w = grid_weights(layout)
    if rows == 2 and cols == 1:  # zwei Bilder übereinander
        where = "oberen" if row == 0 else "unteren"
        if row_w[0] == row_w[1]:
            return f"Der Titel ({pos}) liegt auf dem {where} Bild."
        size = "großen" if row_w[row] == max(row_w) else "kleinen"
        return f"Der Titel ({pos}) liegt auf dem {size} Bild ({'oben' if row == 0 else 'unten'})."
    if rows == 1 and cols == 2:
        return f"Der Titel ({pos}) liegt quer über beiden Bildern."
    if cols == 1:
        return f"Der Titel ({pos}) liegt auf Zeile {row + 1}."
    if rows == 1:
        return f"Der Titel ({pos}) liegt quer über allen {cols} Spalten."
    first = row * cols + 1
    return f"Der Titel ({pos}) liegt auf den Feldern {first}–{first + cols - 1}."


def _wrap(draw, text: str, f, width: int) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        words, line = para.split(), ""
        for w in words:
            test = f"{line} {w}".strip()
            if draw.textlength(test, font=f) <= width or not line:
                line = test
            else:
                lines.append(line)
                line = w
        if line:
            lines.append(line)
    return lines


def fit_block(text: str, file: str, width: int, height: int, max_lines: int, max_size: int, min_size: int = 16):
    """Größte Schrift, bei der der Text in ≤ max_lines Zeilen und die Box passt.

    Passt der Text selbst in kleinster Schrift nicht, wird er wortweise mit „…“ gekürzt.
    :return: (Font, Zeilen, Zeilenhöhe)
    """
    text = safe_text(text, file)
    draw = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    lo, hi, best = min_size, max_size, None
    while lo <= hi:
        mid = (lo + hi) // 2
        f = font(file, mid)
        lines = _wrap(draw, text, f, width)
        lh = int(mid * 1.12)
        widest = max((draw.textlength(ln, font=f) for ln in lines), default=0)
        if len(lines) <= max_lines and lh * len(lines) <= height and widest <= width:
            best = (f, lines, lh)
            lo = mid + 1
        else:
            hi = mid - 1
    if best:
        return best
    # Kürzen: Wörter entfernen, bis es in kleinster Schrift passt
    f = font(file, min_size)
    words = text.split()
    while words:
        candidate = " ".join(words) + "…"
        lines = _wrap(draw, candidate, f, width)
        if len(lines) <= max_lines and int(min_size * 1.12) * len(lines) <= height:
            return f, lines, int(min_size * 1.12)
        words.pop()
    return f, ["…"], int(min_size * 1.12)


def _union_band(img: Image.Image, rects: list[tuple[tuple[int, int, int, int], int]], color: str,
                opacity: int) -> None:
    """Mehrere Bandflächen als *eine* Fläche zeichnen (Überlappungen dunkeln nicht doppelt ab).

    :param rects: ((x0, y0, x1, y1), Eckenradius)
    """
    if opacity <= 0 or not rects:
        return
    mask = Image.new("L", img.size, 0)
    d = ImageDraw.Draw(mask)
    for box, radius in rects:
        d.rounded_rectangle(box, radius=radius, fill=255)
    overlay = Image.new("RGBA", img.size, (*rgb(color), 0))
    overlay.putalpha(mask.point(lambda v: v * opacity // 100))
    img.paste(Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB"))


def _band(img: Image.Image, box, color, opacity: int, radius: int = 0) -> None:
    _union_band(img, [(tuple(int(v) for v in box), radius)], color, opacity)


@dataclass
class Element:
    """Ein platziertes Textelement (Titel, Untertitel, Fußzeile) bzw. die Plaketten-Gruppe."""

    name: str
    box: tuple[int, int, int, int]  # x0, y0, x1, y1 (eng um den Inhalt)
    font: object = None
    lines: list[str] = field(default_factory=list)
    lh: int = 0
    line_widths: list[float] = field(default_factory=list)
    pills: list[tuple[str, float]] = field(default_factory=list)  # Plaketten: (Text, Breite)


@dataclass
class Layout:
    size: int
    elements: dict[str, Element]
    margin: int
    pad: int


def _measure(draw, lines, f) -> list[float]:
    return [draw.textlength(ln, font=f) for ln in lines]


def compute_layout(content: CoverContent, style: CoverStyle, size: int = SIZE) -> Layout:
    """Positionen aller Elemente berechnen (automatisch oder frei gestaltet).

    Automatisch: Titelblock (Titel + Untertitel) oben/Mitte/unten, gegenüber links
    die Fußzeile, rechts die Plaketten. Frei: Jedes Element wird mit seinem
    Mittelpunkt an (x, y) gesetzt und am Rand gestoppt; Breite des Titels und
    Ausrichtung sind wählbar.
    """
    k = size / SIZE
    spec = FONTS.get(style.font, FONTS["lato"])
    margin = int(56 * k)
    pad = int(26 * k)
    draw = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    usable = size - 2 * margin
    title_w = int(usable * (style.title_width / 100 if style.free_layout else 1.0))
    els: dict[str, Element] = {}

    title = display_title(content, style) if style.show_title else ""
    subtitle = content.subtitle if style.show_subtitle else ""
    gap = int(14 * k)
    # Zwei Bilder 75:25 bzw. 25:75 mit dem Titel auf der Seite des schmalen Streifens: Titel und
    # Untertitel in den Streifen einpassen (er wirkt dann wie ein Textband, das große Bild bleibt frei).
    strip = title_strip(style, size)
    strip_room = (strip[1] - strip[0]) - 2 * int((strip[1] - strip[0]) * 0.07) if strip else 0
    if subtitle:  # zuerst – im Streifen bekommt der Titel den Rest der Höhe
        ss = style.subtitle_scale / 100
        sub_h = int(strip_room * 0.3) if strip else int(size * 0.12 * ss)
        f2, lines2, lh2 = fit_block(subtitle, spec.small_file, title_w, sub_h, 1 if strip else 2,
                                    max_size=int(46 * k * ss), min_size=max(8, int(16 * k * min(1.0, ss))
                                                                            if strip else int(20 * k * min(1.0, ss))))
        widths = _measure(draw, lines2, f2)
        els["subtitle"] = Element("subtitle", (0, 0, int(max(widths, default=0)), lh2 * len(lines2)), f2, lines2, lh2,
                                  widths)
    if title:
        title_h = int(size * 0.42)
        if strip:
            title_h = strip_room - (els["subtitle"].box[3] + gap if "subtitle" in els else 0)
        f, lines, lh = fit_block(title, spec.title_file, title_w, max(int(30 * k), title_h), style.max_title_lines,
                                 max_size=int(150 * k), min_size=max(12, int((20 if strip else 28) * k)))
        widths = _measure(draw, lines, f)
        els["title"] = Element("title", (0, 0, int(max(widths, default=0)), lh * len(lines)), f, lines, lh, widths)

    fs, bs = style.footer_scale / 100, style.badge_scale / 100
    badge_f = font("Lato-Black.ttf", max(8, int(30 * k * bs)))
    badge_pad = int(12 * k * bs)
    texts = ([content.badge] if style.show_badge and content.badge else []) + \
            (["Hörfassung"] if style.show_ad_badge and content.is_ad else [])
    if texts:
        b_asc, b_desc = badge_f.getmetrics()
        pills = [(t, draw.textlength(t, font=badge_f) + 2 * badge_pad) for t in texts]
        gw = int(sum(w for _, w in pills) + int(10 * k) * (len(pills) - 1))
        els["badges"] = Element("badges", (0, 0, gw, b_asc + b_desc + badge_pad), badge_f, pills=pills,
                                lh=badge_pad)
    footer = content.footer if style.show_footer else ""
    small = font(spec.small_file, max(8, int(34 * k * fs)))
    asc, desc = small.getmetrics()
    row_h = asc + desc

    def place(name: str, x0: int, y0: int):
        e = els[name]
        w, h = e.box[2] - e.box[0], e.box[3] - e.box[1]
        e.box = (int(x0), int(y0), int(x0 + w), int(y0 + h))

    if style.free_layout:
        if style.free_text_enabled and style.free_text.strip():
            ts = style.free_text_scale / 100
            ffile = spec.title_file if style.free_text_font == "title" else spec.small_file
            base = 90 if style.free_text_font == "title" else 46
            f4, lines4, lh4 = fit_block(style.free_text.strip(), ffile, usable, int(size * 0.6), 8,
                                        max_size=max(10, int(base * k * ts)), min_size=max(8, int(14 * k)))
            widths = _measure(draw, lines4, f4)
            els["free_text"] = Element("free_text", (0, 0, int(max(widths, default=0)), lh4 * len(lines4)), f4,
                                       lines4, lh4, widths)
        if footer:
            f3, lines3, lh3 = fit_block(footer, spec.small_file, usable, row_h + int(4 * k), 1,
                                        max_size=max(9, int(34 * k * fs)), min_size=max(8, int(18 * k * min(1.0, fs))))
            els["footer"] = Element("footer", (0, 0, int(draw.textlength(lines3[0], font=f3)), lh3), f3, lines3, lh3)
        for name, e in els.items():
            w, h = e.box[2] - e.box[0], e.box[3] - e.box[1]
            cx, cy = getattr(style, f"{name}_x") * size, getattr(style, f"{name}_y") * size
            x0 = min(max(0, cx - w / 2), size - w)
            y0 = min(max(0, cy - h / 2), size - h)
            place(name, x0, y0)
        return Layout(size, els, margin, pad)

    # --- automatisch -------------------------------------------------------
    block = [n for n in ("title", "subtitle") if n in els]
    block_h = sum(els[n].box[3] for n in block) + gap * (len(block) - 1 if block else 0)
    if strip:  # mittig im schmalen Streifen
        y0 = strip[0] + (strip[1] - strip[0] - block_h) // 2
    elif style.position == "top":
        y0 = margin
    elif style.position == "bottom":
        y0 = max(margin, size - margin - block_h)
    else:
        y0 = (size - block_h) // 2
    y = y0
    for n in block:
        e = els[n]
        place(n, (size - e.box[2]) / 2, y)
        y += (e.box[3] - e.box[1]) + gap
    far_top = style.position == "bottom"
    row_total = max(row_h, els["badges"].box[3] if "badges" in els else 0)
    y_row = margin // 2 + int(6 * k) if far_top else size - margin // 2 - row_total - int(10 * k)
    left_limit = size - margin // 2
    if "badges" in els:
        e = els["badges"]
        w = e.box[2]
        place("badges", size - margin // 2 - w, y_row)
        left_limit = els["badges"].box[0] - int(10 * k)
    if footer:
        avail = left_limit - margin // 2 - int(10 * k)
        f3, lines3, lh3 = fit_block(footer, spec.small_file, max(40, avail), row_h + int(4 * k), 1,
                                    max_size=max(9, int(34 * k * fs)), min_size=max(8, int(18 * k * min(1.0, fs))))
        fw = int(draw.textlength(lines3[0], font=f3))
        els["footer"] = Element("footer", (margin // 2, y_row, margin // 2 + fw, y_row + lh3), f3, lines3, lh3)
    return Layout(size, els, margin, pad)


def render(content: CoverContent, style: CoverStyle, size: int = SIZE, layout: Layout | None = None) -> Image.Image:
    """Cover rendern. Alle Maße skalieren mit ``size`` (Bezug: 1000 px)."""
    k = size / SIZE
    img = _background(content, style, size)
    lay = layout or compute_layout(content, style, size)
    els, pad = lay.elements, lay.pad
    text_rgb = rgb(style.text_color)
    stroke_rgb = rgb(style.stroke_color)
    stroke_w = int(round(style.stroke_width * k))

    # Bänder (als eine Fläche): Titel/Untertitel volle Breite oder nur hinter dem Text; Fußzeile klein
    if style.band:
        rects = []
        text_els = [els[n] for n in ("title", "subtitle", "free_text") if n in els]
        if text_els:
            if style.band_mode == "full":
                if style.free_layout:
                    for e in text_els:
                        rects.append(((0, e.box[1] - pad, size, e.box[3] + pad), 0))
                else:  # automatischer Titelblock: ein durchgehendes Band
                    rects.append(((0, min(e.box[1] for e in text_els) - pad, size,
                                   max(e.box[3] for e in text_els) + pad), 0))
            else:
                for e in text_els:
                    rects.append(((e.box[0] - pad, e.box[1] - pad // 2, e.box[2] + pad, e.box[3] + pad // 2),
                                  int(18 * k)))
        if "footer" in els:
            e = els["footer"]
            rects.append(((e.box[0] - int(10 * k), e.box[1] - int(6 * k), e.box[2] + int(12 * k),
                           e.box[3] + int(6 * k)), int(10 * k)))
        _union_band(img, rects, style.band_color, style.band_opacity)

    draw = ImageDraw.Draw(img)
    align = style.title_align if style.free_layout else "center"
    for n in ("title", "subtitle", "free_text"):
        if n not in els:
            continue
        e = els[n]
        y = e.box[1]
        for ln, w in zip(e.lines, e.line_widths):
            x = {"left": e.box[0], "right": e.box[2] - w}.get(align, e.box[0] + (e.box[2] - e.box[0] - w) / 2)
            draw.text((x, y), ln, font=e.font, fill=text_rgb, stroke_width=stroke_w, stroke_fill=stroke_rgb)
            y += e.lh
    if "footer" in els:
        e = els["footer"]
        draw.text((e.box[0], e.box[1]), e.lines[0], font=e.font, fill=text_rgb,
                  stroke_width=max(0, stroke_w // 2), stroke_fill=stroke_rgb)
    if "badges" in els:
        e = els["badges"]
        accent = rgb(style.accent_color)
        fg = (0, 0, 0) if contrast(accent, (0, 0, 0)) >= contrast(accent, (255, 255, 255)) else (255, 255, 255)
        b_pad = e.lh
        asc, desc = e.font.getmetrics()
        h = asc + desc
        x = e.box[2]
        for text, w in e.pills:  # von rechts nach links wie bisher
            box = (x - w, e.box[1], x, e.box[1] + h + b_pad)
            draw.rounded_rectangle(box, radius=(h + b_pad) // 2, fill=accent)
            draw.text((box[0] + b_pad, e.box[1] + b_pad // 2), text, font=e.font, fill=fg)
            x -= w + int(10 * k)
    return img


# ---------------------------------------------------------------------------
# Lesbarkeit & Zufallsvorschläge
# ---------------------------------------------------------------------------

#: kuratierte Farbpaletten: (Schrift, Umrandung, Band, Akzent)
PALETTES = [
    ("#FFFFFF", "#000000", "#000000", "#F2C230"),
    ("#111111", "#FFFFFF", "#FFFFFF", "#D7263D"),
    ("#FFD54F", "#000000", "#1A1A2E", "#FFD54F"),
    ("#FFFFFF", "#5C0011", "#7A0019", "#FFC857"),
    ("#F5F0E6", "#2B1B17", "#3E2723", "#E0A458"),
    ("#E0F7FA", "#001018", "#00222E", "#00E5FF"),
    ("#FFFFFF", "#0A2463", "#0D47A1", "#FFB703"),
    ("#1B4332", "#FFFFFF", "#E9F5EC", "#2D6A4F"),
    ("#FFF3E0", "#3A0CA3", "#3A0CA3", "#F72585"),
    ("#202020", "#F1F1F1", "#F1E9DA", "#2E86AB"),
]


def _title_region(content: CoverContent, style: CoverStyle, size: int) -> tuple[int, int, int, int]:
    """Bereich hinter dem Titel (bzw. Untertitel) – Grundlage der Lesbarkeitsprüfung."""
    els = compute_layout(content, style, size).elements
    e = els.get("title") or els.get("subtitle")
    if e is None:
        return {"top": (0, 0, size, int(size * 0.4)), "center": (0, int(size * 0.3), size, int(size * 0.7)),
                "bottom": (0, int(size * 0.6), size, size)}[style.position]
    x0, y0, x1, y1 = e.box
    return (max(0, x0), max(0, y0), min(size, max(x1, x0 + 2)), min(size, max(y1, y0 + 2)))


def text_background(img: Image.Image, style: CoverStyle, size: int = SIZE,
                    box: tuple[int, int, int, int] | None = None) -> tuple[int, int, int]:
    """Effektive Hintergrundfarbe hinter dem Titel (Bildregion ggf. mit Band gemischt)."""
    if box is None:
        box = {"top": (0, 0, size, int(size * 0.4)), "center": (0, int(size * 0.3), size, int(size * 0.7)),
               "bottom": (0, int(size * 0.6), size, size)}[style.position]
    avg = tuple(int(v) for v in ImageStat.Stat(img.crop(box).convert("RGB")).mean[:3])
    if style.band:
        return _mix(avg, rgb(style.band_color), style.band_opacity / 100)
    return avg


def _busyness(img: Image.Image, box: tuple[int, int, int, int]) -> float:
    """Helligkeitsstreuung im Titelbereich – hoch = unruhiger Hintergrund."""
    return ImageStat.Stat(img.crop(box).convert("L")).stddev[0]


def readable(content: CoverContent, style: CoverStyle) -> bool:
    """Titel lesbar? Kontrast ≥ 4,5:1 und – ohne Band – kein zu unruhiger Hintergrund.

    Geprüft wird der tatsächliche Bereich hinter dem Titel (auch im freien Modus).
    Ein Durchschnittsfarbwert allein reicht nicht: Über einer bunten Collage kann der
    Mittelwert passen, der Text ist trotzdem schlecht lesbar. Ohne Band verlangen wir
    deshalb einen ruhigen Hintergrund oder eine kräftige Umrandung.
    """
    bg_img = _background(content, style, 300)
    box = _title_region(content, style, 300)
    bg = text_background(bg_img, style, 300, box)
    if contrast(rgb(style.text_color), bg) < 4.5:
        return False
    if not style.band or style.band_opacity < 40:
        if _busyness(bg_img, box) > 38 and style.stroke_width < 3:
            return False
    return True


def make_readable(content: CoverContent, style: CoverStyle) -> CoverStyle:
    """Stil so anpassen, dass der Titel lesbar ist (Kontrast ≥ 4,5:1 nach WCAG)."""
    if readable(content, style):
        return style
    if not style.band:
        style.band = True
        style.band_opacity = max(style.band_opacity, 55)
        if readable(content, style):
            return style
    style.band_opacity = max(style.band_opacity, 75)
    if readable(content, style):
        return style
    bg = text_background(_background(content, style, 300), style, 300, _title_region(content, style, 300))
    style.text_color, style.stroke_color = (
        ("#000000", "#FFFFFF") if contrast((0, 0, 0), bg) > contrast((255, 255, 255), bg) else ("#FFFFFF", "#000000"))
    return style


def local_refs(content: CoverContent) -> list[str]:
    """Verweise auf alle einzeln ansprechbaren Bilder: Videobilder, Webseitenbilder, Kapitelbilder."""
    return ([f"f:{i}" for i in range(len(content.frames))] + [f"s:{i}" for i in range(len(content.sources))]
            + [f"c:{i}" for i in range(len(content.chapters))])


#: Zwei-Bild-Collagen mit schmalem Streifen oben bzw. unten: Position des Titels in Zufallsvorschlägen.
#: Der Streifen (1000 × 250) wirkt dann wie ein Textband, das große Bild bleibt frei. Bei den
#: Streifen nebeneinander (250 × 1000) ginge das nicht – dort wäre der Titel zu schmal.
STRIP_TITLE_POSITION = {"stack75": "bottom", "stack25": "top"}


def title_strip(style: CoverStyle, size: int) -> tuple[int, int] | None:
    """Senkrechter Bereich (oben, unten) des schmalen Streifens, wenn der Titel darauf liegt – sonst ``None``.

    Gilt für „2 Bilder übereinander 75:25“ mit Titel unten und „25:75“ mit Titel oben (nicht im
    freien Modus). Titel und Untertitel werden dann in diesen Streifen eingepasst.
    """
    side = STRIP_TITLE_POSITION.get(style.layout)
    if style.free_layout or side is None or style.position != side:
        return None
    _, y, _, h = cell_boxes(style.layout, size)[1 if side == "bottom" else 0]
    return y, y + h


def collage_layouts_for(count: int) -> list[str]:
    """Collage-Arten, die mit ``count`` Bildern sinnvoll sind (ohne zu viele Wiederholungen)."""
    two = ["stack50", "stack75", "stack25", "side50", "side75", "side25"]
    return ((["rows3", "cols3"] + two if count >= 2 else []) + (["collage4"] if count >= 3 else [])
            + (["collage9"] if count >= 6 else []))


def weighted_font_order(rnd: random.Random, exclude: str = "") -> list[str]:
    """Schriften in zufälliger Reihenfolge; Zierschriften landen seltener weit vorn.

    Gewichtetes Mischen (Efraimidis–Spirakis: Schlüssel u^(1/Gewicht), absteigend): Gut
    lesbare Schriften haben Gewicht 3, Zierschriften 1. Weil die Vorschläge die Schriften
    vorn aus der Liste nehmen, erscheinen Zierschriften seltener, aber nicht nie.
    """
    keys = {k: rnd.random() ** (1 / (1 if spec.decorative else 3)) for k, spec in FONTS.items() if k != exclude}
    return sorted(keys, key=keys.get, reverse=True)


def random_styles(content: CoverContent, default: CoverStyle | None = None, n: int = 10, seed: int = 0,
                  collages: int = 5) -> list[CoverStyle]:
    """``n`` deutlich unterschiedliche, lesbare Vorschläge; Nr. 1 ist immer der Standardstil.

    Davon sind (bis zu) ``collages`` Collagen, die gezielt die einzeln gespeicherten
    Bilder (Videobilder, Webseitenbilder, ggf. Kapitelbilder) zufällig auswählen und
    anordnen – mit leicht variierter Vergrößerung. Sie stehen abwechselnd mit den
    Einzelbild-Vorschlägen (Plätze 2, 4, 6, 8, 10). Gibt es zu wenige Bilder, werden
    es entsprechend weniger bzw. es wird der automatische Bildvorrat benutzt.
    """
    rnd = random.Random(seed)
    first = CoverStyle.from_dict(asdict(default or CoverStyle()))
    styles = [first]
    seen = {(first.font, first.position, first.layout)}
    fonts = weighted_font_order(rnd, exclude=first.font)
    fonts.insert(0, first.font)
    palettes = PALETTES[:]
    rnd.shuffle(palettes)
    n_images = max(1, len(content.sources))
    refs = local_refs(content)
    pool_count = max(len(refs), len(collage_pool(content)))
    layouts = collage_layouts_for(pool_count)
    collage_slots = set(range(1, n, 2)[:collages]) if layouts else set()
    layout_cycle = layouts[:]
    rnd.shuffle(layout_cycle)
    attempts = 0
    while len(styles) < n and attempts < 300:
        attempts += 1
        i = len(styles)
        text, stroke, band, accent = palettes[i % len(palettes)]
        make_collage = i in collage_slots
        layout = layout_cycle[(i // 2 + attempts) % len(layout_cycle)] if make_collage else "single"
        s = CoverStyle(
            font=fonts[(i + rnd.randrange(len(fonts))) % len(fonts)] if attempts > 20 else fonts[i % len(fonts)],
            text_color=text, stroke_color=stroke, accent_color=accent, band_color=band,
            band=make_collage or rnd.random() < 0.8,  # Collagen sind unruhig → immer mit Band
            band_opacity=rnd.choice([45, 55, 65, 75, 85]) if make_collage else rnd.choice([35, 45, 55, 65, 75, 85]),
            stroke_width=rnd.choice([0, 1, 2, 3, 4]),
            position=rnd.choice(list(POSITIONS)), layout=layout, image_index=rnd.randrange(n_images),
            max_title_lines=rnd.choice([2, 3, 3, 4]),
            show_subtitle=rnd.random() < 0.85, show_footer=rnd.random() < 0.8,
            show_badge=True, show_ad_badge=True,
            strip_brackets=first.strip_brackets, strip_topic=first.strip_topic,
            band_mode=rnd.choice(["full", "full", "text"]) if not make_collage else "full",
        )
        if make_collage and layout in STRIP_TITLE_POSITION:
            s.position = STRIP_TITLE_POSITION[layout]  # Titel auf den schmalen Streifen
        if make_collage and len(refs) >= 2:
            rows, cols, _ = GRIDS[layout]
            cells = rows * cols
            chosen = rnd.sample(refs, cells) if len(refs) >= cells else [rnd.choice(refs) for _ in range(cells)]
            setattr(s, f"{layout}_refs", chosen)
            setattr(s, f"{layout}_zoom", [rnd.choice([1.0, 1.0, 1.15, 1.3]) for _ in range(cells)])
            s = CoverStyle.from_dict(asdict(s))  # Listen auf Rastergröße bringen
        key = (s.font, s.position, s.layout)
        if key in seen:
            continue
        seen.add(key)
        styles.append(make_readable(content, s))
    return styles


def to_jpeg(img: Image.Image, quality: int = 88) -> bytes:
    return imaging.to_jpeg(img, quality=quality)


def shrink_jpeg(data: bytes, max_px: int, quality: int = 85) -> bytes:
    """Bild auf max. ``max_px`` Kantenlänge verkleinern (für die Speicherung in der Datei)."""
    img = imaging.open_image(data)
    img.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
    return imaging.to_jpeg(img, quality=quality)


# ---------------------------------------------------------------------------
# Serienmotiv & Kapitel-Einblendung
# ---------------------------------------------------------------------------


def average_hash(data: bytes) -> int:
    """64-Bit-Ähnlichkeitswert eines Bildes (zum Erkennen gleicher Motive).

    Fast einfarbige Bilder (Platzhalter, Logos auf Farbfläche) liefern -1 und
    werden ignoriert – sie hätten alle denselben Wert und wären sonst „gleich“.
    """
    full = imaging.open_image(data).convert("L")
    if ImageStat.Stat(full).stddev[0] < 8:
        return -1
    img = full.resize((8, 8), Image.Resampling.BILINEAR)
    px = list(img.getdata()) if not hasattr(img, "get_flattened_data") else list(img.get_flattened_data())
    avg = sum(px) / len(px)
    return sum(1 << i for i, p in enumerate(px) if p >= avg)


def pick_motif(images_per_episode: list[list[bytes]]) -> int | None:
    """Index (in der flachen Liste aller Bilder) des häufigsten Motivs über mehrere Folgen.

    Ein Motiv zählt, wenn es (nahezu gleich, Hamming-Abstand ≤ 6) bei mindestens
    zwei verschiedenen Folgen vorkommt. ``None``, wenn es keins gibt.
    """
    flat: list[tuple[int, int]] = []  # (Folge, Hash)
    for ep_index, imgs in enumerate(images_per_episode):
        for data in imgs:
            try:
                flat.append((ep_index, average_hash(data)))
            except Exception:
                flat.append((ep_index, -1))
    best, best_count = None, 1
    for i, (_, h) in enumerate(flat):
        if h < 0:
            continue
        episodes = {e for e, h2 in flat if h2 >= 0 and bin(h ^ h2).count("1") <= 6}
        if len(episodes) > best_count:
            best, best_count = i, len(episodes)
    return best


def padding_top(img: Image.Image) -> int:
    """Höhe des unscharfen Randstreifens oben (bzw. unten) eines quadratischen Kapitelbilds; 0 = keiner.

    Kapitelbilder sind mit ``imaging.square`` erzeugt: Standbild (16:9 bzw. 4:3)
    mittig, oben und unten unscharf aufgefüllt. Erkennung je Kandidat über die
    Kantenstärke: Ein Randbereich gilt als unscharf, wenn er weniger als 35 % der
    Kantenstärke des Kerns hat. Geprüft werden der obere Streifen und die rechte
    Hälfte des unteren Streifens; es genügt, wenn *einer* unscharf ist – so stören
    weder die Beschriftung oben noch die Folgen-Einblendung unten links.

    Seit 0.2.8 können *beide* Streifen beschriftet sein. Der Text steht mittig in
    höchstens 92 % der Breite; deshalb werden zusätzlich die äußeren 3 % links und
    rechts beider Streifen geprüft (dort ist nie Schrift). Wo bekannt, wird die
    Streifenhöhe ohnehin aus ``chapter_captions`` gelesen statt erkannt.
    """
    w, h = img.size
    edges = img.convert("L").filter(ImageFilter.FIND_EDGES)
    side = max(4, int(w * 0.03))
    for ratio in (16 / 9, 4 / 3):
        ch = int(round(w / ratio))
        pad = (h - ch) // 2
        if pad < h * 0.05:
            continue
        core = ImageStat.Stat(edges.crop((0, pad + 4, w, pad + ch - 4))).mean[0]
        if core <= 0:
            continue
        top = ImageStat.Stat(edges.crop((0, 2, w, max(3, pad - 4)))).mean[0]
        bottom = ImageStat.Stat(edges.crop((w // 2, pad + ch + 4, w, h - 2))).mean[0]
        edges_side = [edges.crop(box) for box in ((2, 2, side, pad - 4), (w - side, 2, w - 2, pad - 4),
                                                  (2, pad + ch + 4, side, h - 2), (w - side, pad + ch + 4, w - 2, h - 2))]
        margins = sum(ImageStat.Stat(e).mean[0] for e in edges_side) / 4
        # Seitenränder allein reichen nicht (ein echtes Foto kann links/rechts ruhig sein):
        # die beschrifteten Streifen müssen insgesamt trotzdem deutlich ruhiger als der Kern sein.
        if min(top, bottom) < core * 0.35 or (margins < core * 0.35 and max(top, bottom) < core * 0.8):
            return pad
    return 0


def chapter_core(data: bytes, pad: int | None = None) -> bytes:
    """Aus einem quadratischen Kapitelbild den scharfen Bildkern (16:9 bzw. 4:3) ausschneiden.

    Für das Cover zählt nur der Kern – ohne unscharfen Rand und ohne Beschriftung
    oben und unten. Das Cover-Layout füllt danach selbst wieder auf. Echte
    quadratische Bilder (ohne Rand) bleiben unverändert.

    :param pad: Streifenhöhe, falls aus ``chapter_captions`` bekannt (sonst Erkennung)
    """
    img = imaging.open_image(data)
    pad = pad if pad and img.width == img.height and pad * 2 < img.height else padding_top(img)
    if not pad:
        return data
    w, h = img.size
    return imaging.to_jpeg(img.crop((0, pad, w, h - pad)), quality=88)


NUMBER_WORDS = ["Eins", "Zwei", "Drei", "Vier", "Fünf", "Sechs", "Sieben", "Acht", "Neun", "Zehn", "Elf", "Zwölf"]


def chapter_word(n: int) -> str:
    """Kapitelnummer als Wort bis Zwölf, danach als Ziffer (spart Platz im schmalen Streifen)."""
    return NUMBER_WORDS[n - 1] if 1 <= n <= len(NUMBER_WORDS) else str(n)


def caption_overlay(jpeg: bytes, text: str) -> bytes:
    """Text in den oberen unscharfen Streifen eines Kapitelbilds setzen (nur dort).

    Schrift so groß wie möglich (max. 2 Zeilen, sonst mit „…“ gekürzt), hell mit
    dunkler Kontur. Ohne ausreichend hohen unscharfen Streifen (< 8 % der Höhe)
    bleibt das Bild unverändert.
    """
    img = imaging.open_image(jpeg)
    w, h = img.size
    pad = padding_top(img)
    if pad < h * 0.08 or not text.strip():
        return jpeg
    _draw_caption(img, pad, text)
    return imaging.to_jpeg(img, quality=88)


def render_strips(jpeg: bytes, top: str, bottom: str, pad: int | None = None, regenerate: bool = True) -> bytes:
    """Kapitelbild oben und unten beschriften (seit 0.2.8: oben „Kapitel X: …“, unten Folgen-/Kapiteltitel).

    Kapitelbilder entstehen mit ``imaging.square``: Standbild mittig, oben und unten
    eine weichgezeichnete, abgedunkelte Vergrößerung *desselben* Bildes. Schrift ist
    fest ins Bild gerechnet. Mit ``regenerate`` (Metadaten-Dialog) werden beide
    Streifen deshalb aus dem scharfen Kern neu erzeugt – alte Beschriftungen und die
    frühere Einblendung „S1·E2“ verschwinden – und dann neu beschriftet. Die Pipeline
    beschriftet frische Bilder direkt (``regenerate=False``).

    Beide Texte werden in ihren Streifen eingepasst (größtmögliche Schrift, max. zwei
    Zeilen, notfalls mit „…“ gekürzt, siehe ``strip_text_fits``). Leerer Text = Streifen
    ohne Schrift. Bilder ohne unscharfen Rand oder nicht quadratisch bleiben unverändert.

    :param pad: Höhe eines Streifens in Pixeln, falls bekannt (aus ``chapter_captions``);
        sonst Erkennung über ``padding_top``.
    """
    img = imaging.open_image(jpeg)
    w, h = img.size
    pad = pad or padding_top(img)
    if w != h or pad < h * 0.08 or pad * 2 >= h:
        return jpeg
    if regenerate:
        fresh = imaging.square(img.crop((0, pad, w, h - pad)), size=w)
        img.paste(fresh.crop((0, 0, w, pad)), (0, 0))
        img.paste(fresh.crop((0, h - pad, w, h)), (0, h - pad))
    if top.strip():
        _draw_caption(img, pad, top)
    if bottom.strip():
        _draw_caption(img, pad, bottom, y0=h - pad)
    return imaging.to_jpeg(img, quality=88)


def _caption_block(text: str, width: int, pad: int):
    """Schrift und Zeilen für einen Streifen der Höhe ``pad`` bei Bildbreite ``width``."""
    k = width / SIZE
    return fit_block(text, "Lato-Black.ttf", int(width * 0.92), int(pad * 0.8), 2, max_size=int(84 * k),
                     min_size=max(10, int(22 * k)))


def strip_text_fits(text: str, width: int, pad: int) -> bool:
    """Passt ``text`` ungekürzt in einen Streifen (sonst setzt ``fit_block`` „…“)? Leerer Text passt."""
    if not text.strip() or pad <= 0:
        return True
    _f, lines, _lh = _caption_block(text, width, pad)
    return " ".join(" ".join(lines).split()) == " ".join(safe_text(text, "Lato-Black.ttf").split())


def _draw_caption(img, pad: int, text: str, y0: int = 0) -> None:
    """Text mittig in einen Streifen der Höhe ``pad`` ab Zeile ``y0`` zeichnen (verändert ``img``)."""
    w = img.width
    f, lines, lh = _caption_block(text, w, pad)
    draw = ImageDraw.Draw(img)
    y = y0 + (pad - lh * len(lines)) // 2
    for ln in lines:
        lw = draw.textlength(ln, font=f)
        draw.text(((w - lw) / 2, y), ln, font=f, fill=(255, 255, 255),
                  stroke_width=max(1, int(getattr(f, "size", 30) / 16)), stroke_fill=(0, 0, 0))
        y += lh


def label_overlay(jpeg: bytes, label: str) -> bytes:
    """Kleine Einblendung (z. B. „S1·E2“) unten links auf ein Kapitelbild setzen."""
    img = imaging.open_image(jpeg)
    k = img.width / SIZE
    f = font("Lato-Black.ttf", int(54 * k))
    draw = ImageDraw.Draw(img)
    w = draw.textlength(label, font=f)
    asc, desc = f.getmetrics()
    pad = int(18 * k)
    x0, y1 = int(36 * k), img.height - int(36 * k)
    box = (x0, y1 - asc - desc - pad, x0 + w + 2 * pad, y1)
    _band(img, box, "#000000", 70, radius=int(16 * k))
    ImageDraw.Draw(img).text((x0 + pad, box[1] + pad // 2), label, font=f, fill=(255, 255, 255))
    return imaging.to_jpeg(img, quality=88)


# ---------------------------------------------------------------------------
# Speicherung in der M4B-Datei
# ---------------------------------------------------------------------------

NS = "----:com.tv2m4b:"


def _ff_text(value: str):
    from mutagen.mp4 import MP4FreeForm

    return [MP4FreeForm(value.encode("utf-8"))]


def _ff_jpegs(images: list[bytes]):
    from mutagen.mp4 import AtomDataType, MP4FreeForm

    return [MP4FreeForm(b, dataformat=AtomDataType.JPEG) for b in images]


@dataclass
class CoverPackage:
    """Alles, was der Cover-Editor zum Neugestalten braucht.

    In der M4B-Datei stehen nur Texte, Stile und ``cache_id``; die Bilder liegen
    im lokalen Cover-Speicher (``cover_cache``).
    """

    content: CoverContent
    style: CoverStyle
    styles: list[CoverStyle]
    variants: list[bytes]  # Vorschaubilder der Vorschläge (lokal bzw. neu gerendert)
    cache_id: str = ""
    images_from: str = ""  # "cache" | "datei" | "ersatz" – Herkunft der Bilder (für Hinweise im Editor)


def build_package(content: CoverContent, default: CoverStyle, seed: int) -> CoverPackage:
    styles = random_styles(content, default, 10, seed)
    variants = [to_jpeg(render(content, s, 300), 80) for s in styles]
    return CoverPackage(content, styles[0], styles, variants)


def write_package(tags, pkg: CoverPackage) -> None:
    """Texte, Stile und Cache-Kennung in mutagen-``MP4Tags`` schreiben (wenige KB, keine Bilder).

    Bilder speichert ``save_images`` lokal. Felder mit eingebetteten Bildern aus
    früheren Versionen bleiben unangetastet.
    """
    from .cover_cache import TAG_KEY

    tags[NS + "cover_content"] = _ff_text(json.dumps(pkg.content.meta(), ensure_ascii=False))
    tags[NS + "cover_style"] = _ff_text(pkg.style.to_json())
    tags[NS + "cover_styles"] = _ff_text(json.dumps([asdict(s) for s in pkg.styles], ensure_ascii=False))
    if pkg.cache_id:
        tags[TAG_KEY] = _ff_text(pkg.cache_id)


def save_images(root: Path, pkg: CoverPackage, archive_file: Path | None = None) -> None:
    """Bilder des Pakets im lokalen Cover-Speicher ablegen (legt bei Bedarf eine Kennung an)."""
    from . import cover_cache

    if not pkg.cache_id:
        pkg.cache_id = cover_cache.new_id()
    c = pkg.content
    cover_cache.write(root, pkg.cache_id, sources=c.sources, collage=c.collage, frames=c.frames,
                      frame_labels=c.frame_labels, variants=pkg.variants, archive_file=archive_file)


def _fallback_images(path: Path, tags) -> tuple[list[bytes], list[bytes]]:
    """Ersatzbilder aus der Datei: Zusatzbilder (covr[1:]) und Kapitelbilder (Kern)."""
    from .mp4chapters import read_chapters

    covers = [bytes(c) for c in tags.get("covr", [])]
    sources = [shrink_jpeg(x, 1600) for x in (covers[1:] or covers)]
    from . import chapter_captions

    record = chapter_captions.read(tags)
    pad = record.pad if record else None  # Streifenhöhe bekannt → keine Erkennung nötig
    chapters = [c.image for c in read_chapters(path).chapters if c.image]
    return sources, [shrink_jpeg(chapter_core(c, pad), 700) for c in chapters[:9]]


def read_package(path: Path, root: Path | None = None) -> CoverPackage | None:
    """Gespeichertes Paket lesen (``None`` bei Dateien ohne Paket, z. B. aus älteren Versionen).

    Bilder kommen – in dieser Reihenfolge – aus dem lokalen Cover-Speicher (``root``),
    aus eingebetteten Feldern früherer Versionen oder als Ersatz aus der Datei selbst.
    """
    from mutagen.mp4 import MP4

    from . import cover_cache

    tags = MP4(path).tags or {}
    raw = tags.get(NS + "cover_content")
    if not raw:
        return None
    meta = json.loads(bytes(raw[0]).decode("utf-8"))
    content = CoverContent(**{k: meta.get(k, "") for k in ("title", "topic", "subtitle", "footer", "badge")},
                           is_ad=bool(meta.get("is_ad")))
    style = CoverStyle.from_json(bytes(tags[NS + "cover_style"][0]).decode()) if NS + "cover_style" in tags else CoverStyle()
    styles = []
    if NS + "cover_styles" in tags:
        styles = [CoverStyle.from_dict(d) for d in json.loads(bytes(tags[NS + "cover_styles"][0]).decode())]
    cache_id = bytes(tags[cover_cache.TAG_KEY][0]).decode() if cover_cache.TAG_KEY in tags else ""
    if not cover_cache.is_safe_id(cache_id):  # fremde/präparierte Datei → neue Kennung beim Speichern
        cache_id = ""
    pkg = CoverPackage(content, style, styles, [], cache_id)
    entry = cover_cache.read(root, cache_id) if root is not None and cache_id else None
    if entry is not None:
        content.sources, content.collage = entry.sources, entry.collage
        content.frames, content.frame_labels = entry.frames, entry.frame_labels
        pkg.variants, pkg.images_from = entry.variants, "cache"
    elif NS + "cover_sources" in tags:  # eingebettete Bilder (Version vor dem lokalen Speicher)
        content.sources = [bytes(x) for x in tags.get(NS + "cover_sources", [])]
        content.collage = [bytes(x) for x in tags.get(NS + "collage_sources", [])]
        pkg.variants = [bytes(x) for x in tags.get(NS + "cover_variants", [])]
        pkg.images_from = "datei"
    else:
        content.sources, content.collage = _fallback_images(path, tags)
        pkg.images_from = "ersatz"
    if len(pkg.variants) != len(pkg.styles):
        pkg.variants = []
    return pkg


def package_from_legacy(path: Path) -> CoverPackage:
    """Paket für Dateien ohne gespeichertes Paket aus vorhandenen Tags/Bildern ableiten."""
    from mutagen.mp4 import MP4

    from .models import _AD_PATTERN

    tags = MP4(path).tags or {}
    title = (tags.get("©nam") or [path.stem])[0]
    from .tagging import topic_from_tags

    # Thema aus ©grp/tvsh – ©alb enthält seit 0.2.4 je nach Einstellung den Titel.
    topic = topic_from_tags(tags)
    channel = (tags.get("©ART") or [""])[0]
    sources, collage = _fallback_images(path, tags)
    content = CoverContent(title=title, topic=topic, footer=topic if topic and topic.lower() not in title.lower()
                           else channel, is_ad=bool(_AD_PATTERN.search(title)), sources=sources, collage=collage)
    pkg = build_package(content, CoverStyle(), seed=hash(title) & 0xFFFF)
    pkg.images_from = "ersatz"
    return pkg


def apply_to_file(path: Path, pkg: CoverPackage, style: CoverStyle) -> None:
    """Neues Cover (Stil ``style``) als erstes ``covr``-Bild schreiben; Texte/Stile mitspeichern."""
    from mutagen.mp4 import MP4, MP4Cover

    m = MP4(path)
    if m.tags is None:
        m.add_tags()
    cover = MP4Cover(to_jpeg(render(pkg.content, style), 90), imageformat=MP4Cover.FORMAT_JPEG)
    old = list(m.tags.get("covr", []))
    m.tags["covr"] = [cover] + old[1:]
    pkg.style = style
    write_package(m.tags, pkg)
    m.save()
