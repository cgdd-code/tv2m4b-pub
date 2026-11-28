"""Screenshots für README (und Doku) erzeugen – reproduzierbar mit Beispieldaten (seit 0.3.1).

Aufruf (aus dem Projektordner, öffnet kurz Fenster auf dem Bildschirm)::

    .venv/bin/python scripts/make_screenshots.py            # hell → docs/screenshots/
    .venv/bin/python scripts/make_screenshots.py --dark     # zusätzlich *-dunkel.png

Es entstehen drei Bilder:

* ``suche.png`` – Suche mit Treffern (Hörfassungen hervorgehoben, eine Sendung angehakt),
* ``warteliste.png`` – Warteliste mit einer Serie in Arbeit und Zähler in der Seitenleiste,
* ``cover-editor.png`` – Cover-Editor mit Vorschlägen und Live-Vorschau.

Alle Inhalte sind **erfunden** (Titel, Beschreibungen) bzw. hier **gezeichnet** (Bilder) –
keine Bilder oder Texte aus Mediatheken, damit die Screenshots frei verwendbar sind.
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
SIZE = (1250, 800)  # Fenstergröße der Hauptfenster-Bilder (Punkt)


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


def demo_image(seed: int, w: int = 960, h: int = 540) -> bytes:
    """Gezeichnetes Landschaftsbild (Himmel, Berge, Wasser) als JPEG – je ``seed`` andere Farben."""
    from PIL import Image, ImageDraw, ImageFilter

    palettes = [((24, 44, 84), (240, 160, 110), (40, 70, 90)), ((10, 60, 90), (150, 210, 230), (20, 90, 110)),
                ((60, 30, 70), (250, 190, 120), (70, 50, 80)), ((20, 50, 40), (190, 220, 170), (40, 80, 60)),
                ((30, 30, 50), (120, 140, 200), (50, 60, 90))]
    top, bottom, ground = palettes[seed % len(palettes)]
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):  # Himmel als Verlauf
        t = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(top[k] + (bottom[k] - top[k]) * t) for k in range(3)))
    d.ellipse([w * 0.62, h * 0.18, w * 0.74, h * 0.18 + w * 0.12], fill=(255, 236, 200))
    for layer, shade in enumerate((0.55, 0.8, 1.0)):  # drei Bergketten
        pts = [(0, h)]
        for x in range(0, w + 40, 40):
            yy = h * (0.55 + 0.12 * layer) - 60 * math.sin(x / (90 + 30 * layer) + seed + layer) \
                - 30 * math.sin(x / 37 + seed * 2)
            pts.append((x, yy))
        pts.append((w, h))
        d.polygon(pts, fill=tuple(int(c * shade) for c in ground))
    img = img.filter(ImageFilter.GaussianBlur(0.6))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue()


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
    content = cover.CoverContent(
        title="Expedition Nordmeer – Staffel 1", topic="Expedition Nordmeer", subtitle="Staffel 1 · 3 Folgen",
        footer="ZDF", badge="F1–F3", is_ad=True, sources=[demo_image(i) for i in range(3)],
        collage=[demo_image(i + 3) for i in range(4)])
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

def main() -> int:
    dark = "--dark" in sys.argv
    if not shutil.which("afconvert"):
        print("afconvert fehlt (nur unter macOS verfügbar)")
        return 1
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])
    from tv2m4b.config import Settings
    from tv2m4b.gui import main_window
    from tv2m4b.gui.theme import apply_theme
    from tv2m4b.models import EpisodeState, GroupState

    OUT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="tv2m4b-screens-"))

    def shoot(widget, name: str, suffix: str) -> None:
        import time

        end = time.monotonic() + 1.5  # Vorschauen werden im Hintergrund gezeichnet
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.02)
        path = OUT / f"{name}{suffix}.png"
        widget.grab().save(str(path))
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
