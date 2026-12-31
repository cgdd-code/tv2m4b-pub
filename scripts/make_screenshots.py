"""Screenshots für README (und Doku) erzeugen – reproduzierbar mit Beispieldaten (seit 0.3.1).

Aufruf (aus dem Projektordner, öffnet kurz Fenster auf dem Bildschirm)::

    .venv/bin/python scripts/make_screenshots.py            # hell → docs/screenshots/
    .venv/bin/python scripts/make_screenshots.py --dark     # zusätzlich *-dunkel.png
    .venv/bin/python scripts/make_screenshots.py --dark --landing   # zusätzlich docs/assets/screens/

Es entstehen drei Bilder:

* ``suche.png`` – Suche mit Treffern (Hörfassungen hervorgehoben, eine Sendung angehakt),
* ``warteliste.png`` – Warteliste mit einer Serie in Arbeit und Zähler in der Seitenleiste,
* ``cover-editor.png`` – Cover-Editor mit Vorschlägen und Live-Vorschau.

Alle Inhalte sind **erfunden** (Titel, Beschreibungen) bzw. hier **erzeugt**: Jedes Bild
(Cover-Quellen, Collage) ist Perlin-Rauschen – keine Bilder oder Texte aus Mediatheken, damit
die Screenshots frei verwendbar sind. Unter jedem Screenshot hängt eine Leiste, die genau das
sagt („Platzhalter …“), auch wenn das Bild ohne Bildunterschrift weitergegeben wird.

``--landing`` legt dieselben Bilder zusätzlich verkleinert (``LANDING_WIDTH``, WebP) unter
``docs/assets/screens/`` ab – für die Projektseite ``docs/index.html`` – und dazu
``cover.jpg``, das fertige Demo-Cover für den Kopf der Seite.
Das Programm arbeitet dabei in einem temporären Ordner; echte Einstellungen, Warteliste
und Archiv bleiben unberührt.
"""

from __future__ import annotations

import io
import math
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "screenshots"
LANDING_OUT = ROOT / "docs" / "assets" / "screens"  # Kopien für die Projektseite (--landing)
LANDING_WIDTH = 1600  # Breite der Projektseiten-Bilder in Pixeln (Seitengewicht)
SIZE = (1250, 800)  # Fenstergröße der Hauptfenster-Bilder (Punkt)

# Text des Kennzeichnungsbands in jedem Screenshot (die App-Oberfläche ist deutsch,
# daher auch das Band; die Projektseite übersetzt es in der Bildunterschrift).
PLACEHOLDER_NOTE = "Platzhalter: Bilder aus Perlin-Rauschen, Titel erfunden – keine Mediathek-Inhalte"


# ---------------------------------------------------------------------------
# Beispieldaten
# ---------------------------------------------------------------------------

def demo_episodes():
    """Erfundene Suchtreffer – gemischt mit Hörfassungen."""
    from tv2m4b.models import Episode

    base = 1_763_000_000
    rows = [
        ("ZDF", "Expedition Nordmeer", "Folge 1: Im Reich des Eises (Hörfassung)", 2640, True),
        ("ZDF", "Expedition Nordmeer", "Folge 2: Die Küste der Wale (Hörfassung)", 2650, True),
        ("ZDF", "Expedition Nordmeer", "Folge 3: Licht über dem Fjord (Hörfassung)", 2610, True),
        ("ARD", "Der Fall Brenner", "Schatten über Lindau (Audiodeskription)", 5340, True),
        ("ARTE", "Geschichte erleben", "Die Kanalbauer – Wasser für die Stadt (Hörfassung)", 3180, True),
        ("ZDF", "Expedition Nordmeer", "Folge 1: Im Reich des Eises", 2640, False),
        ("3sat", "Wissenschaft heute", "Wie Wolken entstehen", 1780, False),
        ("ARD", "Der Fall Brenner", "Schatten über Lindau", 5340, False),
        ("SWR", "Landpartie", "Mit dem Rad durch das Donautal", 2700, False),
        ("BR", "Kulturzeit extra", "Orgelbauer in dritter Generation", 1500, False),
    ]
    eps = []
    for i, (ch, topic, title, dur, ad) in enumerate(rows):
        eps.append(Episode(
            id=f"demo{i}", channel=ch, topic=topic, title=title, duration=dur,
            timestamp=base - i * 86400 * 3, size=int(dur * 260_000),
            description=("Erfundene Beispielsendung für die Screenshots. In der Hörfassung beschreibt eine "
                         "Sprecherin zusätzlich, was im Bild zu sehen ist – ideal zum Zuhören unterwegs."
                         if ad else "Erfundene Beispielsendung für die Screenshots."),
            url_subtitle="https://example.org/untertitel.xml" if i % 2 == 0 else "",
            url_website="https://example.org/sendung",
        ))
    return eps


# --- Perlin-Rauschen -------------------------------------------------------
# Klassisches 2D-Perlin-Rauschen (Ken Perlin, „improved noise“) ohne Zusatzbibliothek.
# Es wird klein gerechnet und mit Pillow hochskaliert: Das Rauschen ist ohnehin weich,
# und reines Python wäre in voller Größe zu langsam.

_GRADS = ((1.0, 1.0), (1.0, -1.0), (-1.0, 1.0), (-1.0, -1.0), (1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0))


def _fade(t: float) -> float:
    """Glättung nach Perlin: 6t⁵ − 15t⁴ + 10t³."""
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def make_noise(seed: int):
    """Liefert eine Funktion ``noise(x, y)`` im Bereich etwa −1…1, festgelegt durch ``seed``."""
    import random

    rng = random.Random(seed)
    perm = list(range(256))
    rng.shuffle(perm)
    perm += perm  # doppelt, damit perm[ix + 1 + …] nie überläuft

    def noise(x: float, y: float) -> float:
        x0, y0 = math.floor(x), math.floor(y)
        xf, yf = x - x0, y - y0
        xi, yi = x0 & 255, y0 & 255
        u, v = _fade(xf), _fade(yf)

        def dot(ix: int, iy: int, dx: float, dy: float) -> float:
            g = _GRADS[perm[perm[ix] + iy] & 7]
            return g[0] * dx + g[1] * dy

        a = dot(xi, yi, xf, yf) + u * (dot(xi + 1, yi, xf - 1.0, yf) - dot(xi, yi, xf, yf))
        b = dot(xi, yi + 1, xf, yf - 1.0) + u * (dot(xi + 1, yi + 1, xf - 1.0, yf - 1.0)
                                                  - dot(xi, yi + 1, xf, yf - 1.0))
        return a + v * (b - a)

    return noise


def _fbm(noise, x: float, y: float, octaves: int = 5) -> float:
    """Mehrere Oktaven übereinander („fraktales“ Rauschen), auf etwa −1…1 normiert."""
    value, amp, freq, total = 0.0, 0.55, 1.0, 0.0
    for _ in range(octaves):
        value += amp * noise(x * freq, y * freq)
        total += amp
        amp *= 0.5
        freq *= 2.05
    return value / total


# Je Seed eine Farbreihe (dunkel → mittel → hell): ruhige Töne, damit Cover-Text lesbar bleibt.
_PERLIN_PALETTES = (
    ((24, 34, 52), (70, 104, 128), (214, 196, 160)),
    ((30, 46, 40), (78, 120, 96), (226, 214, 176)),
    ((44, 30, 52), (122, 84, 118), (236, 196, 150)),
    ((22, 40, 62), (60, 120, 150), (190, 222, 226)),
    ((48, 36, 26), (150, 108, 62), (238, 218, 178)),
)


def demo_image(seed: int, w: int = 960, h: int = 540) -> bytes:
    """Platzhalterbild aus Perlin-Rauschen als JPEG – je ``seed`` andere Farben und Formen."""
    from PIL import Image

    noise = make_noise(1000 + seed * 97)
    dark, mid, light = _PERLIN_PALETTES[seed % len(_PERLIN_PALETTES)]
    sw, sh = 240, max(1, round(240 * h / w))  # klein rechnen, dann hochskalieren
    small = Image.new("RGB", (sw, sh))
    px = small.load()
    for y in range(sh):
        for x in range(sw):
            t = 0.5 + 0.62 * _fbm(noise, x / sw * 3.4 + seed, y / sh * 3.4 * sh / sw * 1.8)
            t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
            lo, hi, k = (dark, mid, t * 2) if t < 0.5 else (mid, light, t * 2 - 1)
            px[x, y] = tuple(int(lo[i] + (hi[i] - lo[i]) * k) for i in range(3))
    img = small.resize((w, h), Image.Resampling.BICUBIC)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def demo_cover_content():
    """Cover-Inhalt des Demo-Hörbuchs: erfundener Titel, Bilder aus Perlin-Rauschen."""
    from tv2m4b import cover

    return cover.CoverContent(
        title="Expedition Nordmeer – Staffel 1", topic="Expedition Nordmeer", subtitle="Staffel 1 · 3 Folgen",
        footer="Platzhalter", badge="F1–F3", is_ad=True, sources=[demo_image(i) for i in range(3)],
        collage=[demo_image(i + 3) for i in range(4)])


def save_landing_cover() -> None:
    """Fertiges Cover (Standardstil) als JPEG für den Kopf der Projektseite."""
    from tv2m4b import cover

    img = cover.render(demo_cover_content(), cover.CoverStyle(), size=720)
    path = LANDING_OUT / "cover.jpg"
    img.convert("RGB").save(path, "JPEG", quality=86)
    print("→", path.relative_to(ROOT))


def demo_book(folder: Path, cache_root: Path) -> Path:
    """Kurzes M4B (2 s Stille, afconvert) mit Cover-Paket; Bilder im lokalen Cover-Speicher."""
    from mutagen.mp4 import MP4

    from tv2m4b import cover

    wav = folder / "still.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\0" * 44100 * 4 * 2)
    book = folder / "Expedition Nordmeer_Staffel 1_tv2m4b.m4b"
    subprocess.run(["afconvert", str(wav), "-o", str(book), "-f", "m4bf", "-d", "aac", "-b", "64000"],
                   check=True)
    content = demo_cover_content()
    m = MP4(book)
    if m.tags is None:
        m.add_tags()
    m.tags["©nam"] = [content.title]
    pkg = cover.build_package(content, cover.CoverStyle(), seed=7)
    cover.save_images(cache_root, pkg, book)  # Bilder wie im Programm lokal ablegen
    cover.write_package(m.tags, pkg)
    m.save()
    return book


# ---------------------------------------------------------------------------
# Aufnahme
# ---------------------------------------------------------------------------

def stamp_placeholder_note(pixmap):
    """Neues Bild: Screenshot plus Leiste „Platzhalter …“ darunter.

    Die Leiste wird angehängt statt über die Oberfläche gelegt, damit sie keine Knöpfe verdeckt.
    """
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QPainter, QPixmap

    dpr = pixmap.devicePixelRatio() or 1.0
    w, h = pixmap.width() / dpr, pixmap.height() / dpr  # logische Größe (Punkt)
    strip = 34.0  # Höhe der Leiste (Punkt)
    out = QPixmap(round(pixmap.width()), round((h + strip) * dpr))
    out.setDevicePixelRatio(dpr)
    out.fill(QColor(24, 24, 24))  # dunkle Leiste, in Hell und Dunkel gut sichtbar
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.drawPixmap(0, 0, pixmap)
    font = QFont()
    font.setPointSizeF(13)
    font.setBold(True)
    p.setFont(font)
    p.setPen(QColor(242, 194, 48))  # Gelb wie die Hörfassungs-Plakette
    p.drawText(QRectF(0, h, w, strip), Qt.AlignmentFlag.AlignCenter, PLACEHOLDER_NOTE)
    p.end()
    return out


def main() -> int:
    dark = "--dark" in sys.argv
    landing = "--landing" in sys.argv
    if not shutil.which("afconvert"):
        print("afconvert fehlt (nur unter macOS verfügbar)")
        return 1
    from PIL import Image
    from PySide6.QtCore import QBuffer, Qt
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])
    from tv2m4b.config import Settings
    from tv2m4b.gui import main_window
    from tv2m4b.gui.theme import apply_theme
    from tv2m4b.models import EpisodeState, GroupState
    from tv2m4b.providers import SeriesLink

    OUT.mkdir(parents=True, exist_ok=True)
    if landing:
        LANDING_OUT.mkdir(parents=True, exist_ok=True)
        save_landing_cover()
    tmp = Path(tempfile.mkdtemp(prefix="tv2m4b-screens-"))

    def shoot(widget, name: str, suffix: str) -> None:
        import time

        end = time.monotonic() + 1.5  # Vorschauen werden im Hintergrund gezeichnet
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.02)
        pixmap = stamp_placeholder_note(widget.grab())
        path = OUT / f"{name}{suffix}.png"
        pixmap.save(str(path))
        print("→", path.relative_to(ROOT))
        if landing:  # verkleinerte Kopie für die Projektseite
            small = pixmap.scaledToWidth(LANDING_WIDTH, Qt.TransformationMode.SmoothTransformation)
            path = LANDING_OUT / f"{name}{suffix}.webp"  # WebP: gut ein Fünftel der PNG-Größe
            buf = QBuffer()
            buf.open(QBuffer.OpenModeFlag.WriteOnly)
            small.save(buf, "PNG")
            Image.open(io.BytesIO(bytes(buf.data()))).convert("RGB").save(path, "WEBP", quality=84, method=6)
            print("→", path.relative_to(ROOT))

    schemes = [("", Qt.ColorScheme.Light)] + ([("-dunkel", Qt.ColorScheme.Dark)] if dark else [])
    for suffix, scheme in schemes:
        app.styleHints().setColorScheme(scheme)
        apply_theme(app)
        app.setStyleSheet(app.styleSheet())  # nach dem Umschalten neu anwenden
        base = tmp / (suffix or "hell")
        base.mkdir()
        main_window.MainWindow._check_tools = lambda self: None
        win = main_window.MainWindow(Settings(base=base))
        win.resize(*SIZE)
        win.show()

        # 1) Suche
        eps = demo_episodes()
        win.search_tab.query.setText("Hörfassung")
        win.search_tab._all = eps
        win.search_tab._apply_view()
        win.search_tab._set_series([SeriesLink("ZDF", "Expedition Nordmeer", "", [1, 2, 3])])
        win.search_tab.model.set_checked([eps[0], eps[1]], True)
        win.search_tab.table.selectRow(0)
        win.tabs.setCurrentWidget(win.search_tab)
        shoot(win, "suche", suffix)

        # 2) Warteliste: Serie in Arbeit, Einzelhörbuch fertig
        win.store.add_group("Expedition Nordmeer – Staffel 1", eps[:3])
        win.store.add_group("Der Fall Brenner – Schatten über Lindau", [eps[3]])
        win.store.add_group("Geschichte erleben – Die Kanalbauer", [eps[4]])
        g1, g2, g3 = win.store.groups
        g1.jobs[0].state = EpisodeState.READY
        g1.jobs[1].state = EpisodeState.PROCESSING
        g2.state = GroupState.DONE
        g2.output_file = str(base / "Der Fall Brenner_Schatten über Lindau_tv2m4b.m4b")
        for j in g2.jobs:
            j.state = EpisodeState.READY
        win.queue_tab.refresh()
        win.queue_tab.set_progress(g1.jobs[1].job_id, "Ton extrahieren", 0.42)
        win.queue_tab.set_running(True)
        win.tabs.setCurrentWidget(win.queue_tab)
        win.statusBar().showMessage("Abarbeitung läuft …")
        shoot(win, "warteliste", suffix)
        win.queue_tab.set_running(False)

        # 3) Cover-Editor
        from tv2m4b.gui.cover_editor import CoverEditorDialog

        book = demo_book(base, base / "cache")
        dlg = CoverEditorDialog(book, cache_root=base / "cache")
        dlg.resize(1400, 820)
        dlg.show()
        if dlg.variants.count():
            dlg._pick_variant(dlg.variants.item(0))  # Standardstil: ruhig und gut lesbar
        shoot(dlg, "cover-editor", suffix)
        dlg.close()
        win.close()
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
