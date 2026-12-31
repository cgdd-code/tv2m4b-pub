"""Bildschirmfotos für die beiden Anleitungen der Projektseite erzeugen (seit 27.12.2026).

Aufruf (aus dem Projektordner, öffnet kurz Fenster auf dem Bildschirm)::

    .venv/bin/python scripts/make_guide_screenshots.py          # alles
    .venv/bin/python scripts/make_guide_screenshots.py --only a   # nur eine Anleitung (a oder b; auch „a-suche“)

Ergebnis: ``docs/assets/guide/<name>.webp`` und ``<name>-dunkel.webp`` (WebP statt PNG: rund ein
Fünftel der Größe) sowie die Vorschaubilder für geteilte Links (``docs/assets/og-de.jpg``, ``og-en.jpg``).

* ``a-…``: vierteilige Dokumentation aus der Mediathek (Suche → Serie → … → WebDAV/Audiobookshelf)
* ``b-…``: eigene Videodatei (Import → … → WebDAV/Audiobookshelf)

Wie bei ``make_screenshots.py`` ist es die echte Oberfläche mit **erfundenen** Titeln und Bildern aus
Perlin-Rauschen. Es gibt keine Netzwerkzugriffe: Server-Adressen sind Beispiele (``example.org``), und was
ein Server melden würde, ist unten fest eingetragen. Echte Einstellungen, Schlüsselbund, Warteliste und
Archiv bleiben unberührt (temporärer Ordner, Schlüsselbund in den Einstellungen abgeschaltet).
"""

from __future__ import annotations

import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import wave
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import make_screenshots as base_shots  # noqa: E402  (Perlin-Rauschen, Platzhalter-Leiste)

OUT = ROOT / "docs" / "assets" / "guide"
WIDTH = 1600  # Bildbreite in Pixeln
SERIES = "Expedition Nordmeer"
PARTS = ("Im Reich des Eises", "Die Küste der Wale", "Licht über dem Fjord", "Heimkehr im Sturm")
FILM = "Am Leuchtturm (2021)"
#: erste Sätze „aus den Untertiteln“ → Kapitelnamen
SENTENCES = ("Der Wind dreht nach Norden.", "Niemand hat hier je überwintert.", "Am Morgen liegt Nebel über der Bucht.",
             "Die Netze bleiben heute leer.", "Hinter der Insel wird es still.", "Das Boot muss vor der Flut zurück.",
             "Im Hafen brennt noch Licht.", "Dann beginnt es zu schneien.")


def episodes():
    """Suchtreffer: vier Teile als Hörfassung, dazu die normalen Fassungen und Beifang."""
    from tv2m4b.models import Episode

    def ep(i, title, minutes, ad, topic=SERIES, channel="ZDF", day=0):
        return Episode(
            id=f"guide{i}", channel=channel, topic=topic, title=title + (" (Hörfassung)" if ad else ""),
            duration=minutes * 60, timestamp=int(datetime(2026, 11, 3 + day, 20, 15).timestamp()),
            size=minutes * 60 * 260_000, url_subtitle="https://example.org/untertitel.xml",
            url_website="https://example.org/sendung",
            description="Erfundene Beispielsendung. Ein Forschungsschiff folgt der Küste des Nordmeers. In der Hörfassung "
                        "beschreibt eine Stimme zusätzlich, was im Bild zu sehen ist.")
    out = [ep(n, f"Folge {n}: {t}", 43 + n % 2, True, day=(n - 1) * 7) for n, t in enumerate(PARTS, 1)]
    out += [ep(n + 10, f"Folge {n}: {t}", 43 + n % 2, False, day=(n - 1) * 7) for n, t in enumerate(PARTS, 1)]
    out.append(ep(20, "Wie der Film entstand – Expedition Nordmeer", 12, False, topic="Making-of", day=22))
    return out


def silence(path: Path, seconds: int) -> None:
    """Stille als (dünn belegte) WAV-Datei – nur Kopf schreiben, Rest ist ein Loch im Dateisystem."""
    size = seconds * 48000 * 4
    with open(path, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", 36 + size) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 2, 48000, 192000, 4, 16)
                + b"data" + struct.pack("<I", size))
        f.truncate(44 + size)
    with wave.open(str(path)) as w:
        assert w.getnframes() == seconds * 48000


def build_book(folder: Path, group, content, chapters, seconds: int, cache_root: Path) -> Path:
    """Fertiges Demo-Hörbuch mit den Bausteinen des Programms: Kapitel, Bilder, Bildtexte, Tags, Cover-Paket."""
    from mutagen.mp4 import MP4

    from tv2m4b import chapter_captions as cc
    from tv2m4b import cover, imaging, naming, tagging
    from tv2m4b.mp4chapters import Chapter, write_chapters

    wav, raw = folder / "still.wav", folder / "roh.m4b"
    silence(wav, seconds)
    subprocess.run(["afconvert", str(wav), "-o", str(raw), "-f", "m4bf", "-d", "aacp", "-b", "48000", "-s", "0"], check=True)
    wav.unlink()
    book_title = cc.book_caption_title(content.title, content.topic)
    marks, caps, pad = [], [], 0
    for i, (start, title, episode) in enumerate(chapters):
        img = imaging.square(imaging.open_image(base_shots.demo_image(i % 9)))
        pad = pad or cover.padding_top(img)
        top, bottom = cc.top_default(i + 1, book_title, True), cc.bottom_default(i, title, episode, True)
        marks.append(Chapter(start, title, cover.render_strips(imaging.to_jpeg(img), top, bottom, pad=pad or None)))
        caps.append(cc.ChapterCaption(top, bottom, episode))
    archive = folder / "archiv"
    archive.mkdir(exist_ok=True)
    ep = group.jobs[0].episode
    book = naming.output_path(archive, ep.topic, group.title if group.is_series else ep.title)
    write_chapters(raw, book, marks, image_size=(1000, 1000))
    raw.unlink()
    jpeg = imaging.to_jpeg(cover.render(content, cover.CoverStyle()))
    tagging.write_tags(book, group, [jpeg], "Erfundenes Transkript für die Bildschirmfotos.")
    m = MP4(book)
    pkg = cover.build_package(content, cover.CoverStyle(), seed=7)
    cover.save_images(cache_root, pkg, book)
    cover.write_package(m.tags, pkg)
    cc.write(m.tags, cc.CaptionRecord(pad, caps))
    m.save()
    # Stille ist kleiner als echter Ton: mit einem leeren „free“-Block auf die übliche Größe bringen (24 MB je Stunde)
    missing = int(seconds / 3600 * 24e6) - book.stat().st_size
    if missing > 8:
        with open(book, "ab") as f:
            f.write(struct.pack(">I", missing) + b"free")
            f.truncate(f.tell() + missing - 8)
    return book


def og_images() -> None:
    """Vorschaubilder (1200 × 630) für geteilte Links: Demo-Cover und Kernaussage, je Sprache."""
    from PIL import Image, ImageDraw

    from tv2m4b import cover, imaging

    art = cover.render(base_shots.demo_cover_content(), cover.CoverStyle(), size=470).convert("RGB")
    for lang, lines, sub in (("de", ("Aus Video wird", "Hörbuch."), "Mediathek und eigene Videos\nals M4B – mit Kapiteln und Cover"),
                             ("en", ("Video in,", "audiobook out."), "TV programmes and your own videos\nas M4B – with chapters and a cover")):
        img = Image.new("RGB", (1200, 630), (243, 240, 228))
        img.paste(art, (650, 80))
        d = ImageDraw.Draw(img)
        d.text((70, 110), "tv2m4b", font=imaging.load_font(38), fill=(30, 77, 120))
        d.multiline_text((70, 190), "\n".join(lines), font=imaging.load_font(70), fill=(28, 26, 22), spacing=10)
        d.multiline_text((70, 390), sub, font=imaging.load_font(30, bold=False), fill=(81, 75, 65), spacing=12)
        d.text((70, 510), "macOS · Open Source", font=imaging.load_font(26, bold=False), fill=(81, 75, 65))
        img.save(ROOT / "docs" / "assets" / f"og-{lang}.jpg", "JPEG", quality=86)


def main() -> int:
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    if not shutil.which("afconvert"):
        print("afconvert fehlt (nur unter macOS verfügbar)")
        return 1
    from PIL import Image
    from PySide6.QtCore import QBuffer, Qt
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])
    from tv2m4b import cover, local_import
    from tv2m4b.providers import SeriesLink
    from tv2m4b.config import Settings
    from tv2m4b.ffmpeg_tools import Track
    from tv2m4b.gui import import_dialog, main_window
    from tv2m4b.gui.cover_editor import CoverEditorDialog
    from tv2m4b.gui.metadata_dialog import MetadataDialog
    from tv2m4b.gui.series_dialog import SeriesDialog
    from tv2m4b.gui.theme import apply_theme
    from tv2m4b.gui.widgets import install_german_translation
    from tv2m4b.models import EpisodeState, GroupState
    from tv2m4b.webdav import RemoteFile

    install_german_translation(app)
    OUT.mkdir(parents=True, exist_ok=True)
    og_images()
    tmp = Path(tempfile.mkdtemp(prefix="tv2m4b-guide-"))
    main_window.MainWindow._check_tools = lambda self: None

    def pump(seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.02)

    def shoot(widget, name: str) -> None:
        if not name.startswith(only):
            return
        pump(1.2)  # Vorschauen werden im Hintergrund gezeichnet
        pixmap = base_shots.stamp_placeholder_note(widget.grab())
        if pixmap.width() > WIDTH:
            pixmap = pixmap.scaledToWidth(WIDTH, Qt.TransformationMode.SmoothTransformation)
        buf = QBuffer()
        buf.open(QBuffer.OpenModeFlag.WriteOnly)
        pixmap.save(buf, "PNG")
        path = OUT / f"{name}{suffix}.webp"
        Image.open(io.BytesIO(bytes(buf.data()))).convert("RGB").save(path, "WEBP", quality=84, method=6)
        print("→", path.relative_to(ROOT), f"{pixmap.width()}×{pixmap.height()}", f"{path.stat().st_size // 1024} KB")

    def window(folder: Path):
        s = Settings(base=folder, webdav_url="https://cloud.example.org/dav", webdav_user="anna", webdav_target="tv2m4b",
                     webdav_use_keyring=False, webdav_password_ini="beispiel", abs_url="https://abs.example.org",
                     abs_user="anna", abs_use_keyring=False, abs_api_key_ini="beispiel", abs_api_key_id="k",
                     abs_library_id="lib", abs_library_name="tv2m4b", abs_folder_id="f",
                     abs_folder_path="/audiobooks/tv2m4b")
        win = main_window.MainWindow(s)
        win.resize(*base_shots.SIZE)
        for box in (win.webdav_tab.dav_keyring, win.abs_tab.keyring):
            box.setChecked(True)  # Vorgabe der App zeigen (die Demo selbst fasst den Schlüsselbund nicht an)
        win.show()
        return win

    def finish(win, book: Path, prefix: str) -> None:
        """Gemeinsamer Schluss beider Anleitungen: Archiv, Kapitel, Cover, WebDAV, Audiobookshelf."""
        from tv2m4b.gui.theme import status_html

        win.queue_tab.set_running(False)
        win.queue_tab.refresh()
        win.archive_tab.refresh()
        win.archive_tab.set_released([book.name], ["webdav", "abs"], True)
        win.archive_tab.path_label.setText("Ordner: ~/Documents/tv2m4b/archiv")
        win.archive_tab.table.selectRow(0)
        win.tabs.setCurrentWidget(win.archive_tab)
        shoot(win, f"{prefix}-archiv")

        meta = MetadataDialog(book, win)
        meta.tabs.setCurrentIndex(3)
        meta.chapters.setCurrentCell(1, 2)
        meta.show()
        shoot(meta, f"{prefix}-kapitel")
        meta.close()

        dlg = CoverEditorDialog(book, cache_root=win.settings.work_path / "cover")
        dlg.resize(1400, 820)
        dlg.show()
        if dlg.variants.count():
            dlg._pick_variant(dlg.variants.item(0))
        shoot(dlg, f"{prefix}-cover")
        dlg.close()

        win.statusBar().clearMessage()
        dav = win.webdav_tab
        dav._remote = {}
        dav.refresh()
        dav.upload_btn.setEnabled(False)
        dav.compare_btn.setEnabled(False)
        dav.cancel_btn.setEnabled(True)
        dav.progress.setVisible(True)
        dav.progress.setValue(64)
        dav.progress.setFormat(f"{book.name} – %p %")
        win.tabs.setCurrentWidget(dav)
        shoot(win, f"{prefix}-webdav")
        dav._finish_upload()
        dav._remote = {book.name: RemoteFile(book.stat().st_size, time.time() + 60)}

        tab = win.abs_tab
        tab._items = []
        from tv2m4b.gui.abs_tab import set_info
        set_info(tab.server_label, status_html("ok", "") + "Audiobookshelf 2.39.0 erreichbar")
        set_info(tab.cert_label, status_html("ok", "gültig (von einer anerkannten Stelle bestätigt)"))
        tab.refresh()
        tab.progress.setVisible(True)
        tab.progress.setValue(38)
        tab.progress.setFormat(f"{book.name} – %p %")
        tab.cancel_btn.setEnabled(True)
        tab.transfer_btn.setEnabled(False)
        tab.compare_btn.setEnabled(False)
        win.tabs.setCurrentWidget(tab)
        shoot(win, f"{prefix}-audiobookshelf")

    def set_state(group, states) -> None:
        for job, state in zip(group.jobs, states):
            job.state = state

    def guide_a() -> None:
        # ---- A: vierteilige Dokumentation aus der Mediathek ------------------
        folder = tmp / f"a{suffix}"
        folder.mkdir()
        win = window(folder)
        eps = episodes()
        tab = win.search_tab
        tab.query.setText(SERIES)
        tab.channels.set_selected(["ZDF"])
        tab._all = eps
        tab._apply_view()
        tab._set_series([SeriesLink("ZDF", SERIES, "", [1])])
        tab.model.set_checked(eps[:4], True)
        tab.table.selectRow(0)
        win.tabs.setCurrentWidget(tab)
        shoot(win, "a-suche")

        for e in eps[:4]:
            win.store.add_group(e.title, [e])
        win.queue_tab.refresh()
        dlg = SeriesDialog(win.store, None, win)
        dlg.resize(980, 520)
        dlg.show()
        shoot(dlg, "a-serie")
        win.store.apply_series(dlg.accepted_proposals())
        dlg.close()

        group = win.store.groups[0]
        set_state(group, (EpisodeState.READY, EpisodeState.READY, EpisodeState.PROCESSING, EpisodeState.DOWNLOADING))
        win.queue_tab.refresh()
        win.queue_tab.set_progress(group.jobs[2].job_id, "Ton extrahieren", 0.42)
        win.queue_tab.set_progress(group.jobs[3].job_id, "Video laden", 0.71)
        win.queue_tab.set_running(True)
        win.tabs.setCurrentWidget(win.queue_tab)
        win.statusBar().showMessage("Abarbeitung läuft …")
        shoot(win, "a-warteliste")

        content = cover.CoverContent(title=group.title, topic=SERIES, subtitle="4 Folgen", footer="ZDF", badge="F1–F4",
                                     is_ad=True, sources=[base_shots.demo_image(i) for i in range(3)],
                                     collage=[base_shots.demo_image(i + 3) for i in range(4)])
        chapters, start = [], 0
        for n, (title, e) in enumerate(zip(PARTS, eps), 1):
            label = f"E{n} – {title}"
            chapters.append((start, label, label))
            chapters += [(start + k * 600, SENTENCES[(n * 3 + k) % len(SENTENCES)], label) for k in range(1, 5)]
            start += e.duration
        set_state(group, (EpisodeState.READY,) * 4)
        group.state = GroupState.DONE
        book = build_book(folder, group, content, chapters, start, win.settings.work_path / "cover")
        finish(win, book, "a")
        win.close()

    def guide_b() -> None:
        # ---- B: eigene Videodatei --------------------------------------------
        folder = tmp / f"b{suffix}"
        (folder / "Filme").mkdir(parents=True)
        video = folder / "Filme" / f"{FILM}.mkv"
        video.touch()
        video.with_suffix(".de.srt").touch()  # Untertitel daneben → Kapitelnamen

        def collect(paths, report=None, cancel=None):
            """Erkennung echt, nur die ffprobe-Prüfung ist nachgestellt (leere Datei)."""
            out = local_import.identify([Path(p) for p in paths])
            for c in out:
                c.id, c.duration = "local-demo", 94 * 60.0
                c.audio_tracks = [Track(0, "aac", "ger"), Track(1, "aac", "ger", "Audiodeskription"), Track(2, "aac", "eng")]
                c.audio_track = 1
                c.subtitle_file = local_import.find_subtitle(c.path, "ger")
            return out

        real, import_dialog.local_import.collect = import_dialog.local_import.collect, collect
        win = window(folder)
        dlg = import_dialog.ImportDialog([video], set(), set(), win)
        dlg.show()
        pump(0.6)
        shoot(dlg, "b-import")
        (title, eps), = dlg.result_books()
        import_dialog.local_import.collect = real
        dlg.close()
        eps[0].description = "Erfundener Film. Ein Leuchtturmwärter bleibt den Winter über allein auf der Insel."
        win.store.add_group(title, eps)
        group = win.store.groups[0]
        set_state(group, (EpisodeState.PROCESSING,))
        win.queue_tab.refresh()
        win.queue_tab.set_progress(group.jobs[0].job_id, "Ton extrahieren", 0.57)
        win.queue_tab.set_running(True)
        win.tabs.setCurrentWidget(win.queue_tab)
        win.statusBar().showMessage("Abarbeitung läuft …")
        shoot(win, "b-warteliste")
        set_state(group, (EpisodeState.READY,))
        group.state = GroupState.DONE
        content = cover.CoverContent(title=FILM, topic="", subtitle="", footer="Eigene Videos", badge="", is_ad=True,
                                     sources=[base_shots.demo_image(i + 1) for i in range(3)],
                                     collage=[base_shots.demo_image(i + 4) for i in range(4)])
        chapters = [(k * 600, FILM if k == 0 else SENTENCES[k % len(SENTENCES)], None) for k in range(9)]
        book = build_book(folder, group, content, chapters, 94 * 60, win.settings.work_path / "cover")
        finish(win, book, "b")
        win.close()

    for suffix, scheme in (("", Qt.ColorScheme.Light), ("-dunkel", Qt.ColorScheme.Dark)):
        app.styleHints().setColorScheme(scheme)
        apply_theme(app)
        app.setStyleSheet(app.styleSheet())
        if not only or only[0] == "a":
            guide_a()
        if not only or only[0] == "b":
            guide_b()
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    os.environ.pop("QT_QPA_PLATFORM", None)
    sys.exit(main())
