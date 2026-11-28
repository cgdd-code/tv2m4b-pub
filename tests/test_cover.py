"""Cover-System: Rendering, Lesbarkeit, Vorschläge, Serienmotiv, Speicherung, Editor."""

import io
import os
import shutil
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PIL import Image, ImageDraw  # noqa: E402
from PySide6.QtCore import QPointF, Qt  # noqa: E402

from tv2m4b import cover  # noqa: E402


def jpeg(color, size=(1280, 720), pattern=False) -> bytes:
    img = Image.new("RGB", size, color)
    if pattern:  # unruhiges Bild (Schachbrett) für Lesbarkeitsprüfung
        d = ImageDraw.Draw(img)
        for x in range(0, size[0], 40):
            for y in range(0, size[1], 40):
                if (x + y) // 40 % 2:
                    d.rectangle((x, y, x + 39, y + 39), fill="white")
    b = io.BytesIO()
    img.save(b, "JPEG")
    return b.getvalue()


def content(**kw):
    base = dict(title="Terra X Harald Lesch – Staffel 2026", topic="Terra X Harald Lesch",
                subtitle="Staffel 2026 · 5 Folgen", footer="ZDF", badge="E7–E11", is_ad=True,
                sources=[jpeg((30, 90, 140)), jpeg((200, 180, 60))], collage=[jpeg((90, 20, 20))] * 2)
    base.update(kw)
    return cover.CoverContent(**base)


def test_fonts_bundled_and_complete():
    from tv2m4b.app_paths import resource_path

    for spec in cover.FONTS.values():
        for f in (spec.title_file, spec.small_file):
            assert resource_path(f"fonts/{f}").exists(), f
    assert len(cover.FONTS) == 26 and "terminal" not in cover.FONTS
    assert not resource_path("fonts/TerminalGrotesque-Open.otf").exists()
    # zu jeder Schriftdatei liegt der Lizenztext bei (Dateiname bis zum ersten „-“)
    for spec in cover.FONTS.values():
        for f in (spec.title_file, spec.small_file):
            assert resource_path(f"fonts/{f.split('-')[0]}-OFL.txt").exists(), f
    # Umlaute, ß, deutsche Anführungszeichen und Gedankenstrich in allen Titelschriften vorhanden
    for spec in cover.FONTS.values():
        assert all(cover.has_glyph(spec.title_file, ch) for ch in "ÄÖÜäöüß„“–"), spec.label
        assert spec.name and spec.description, spec.label
    # nur einfarbige, feste Schnitte: Farbebenen (COLR, SVG, Bitmaps) würden beim Einfärben fehlen,
    # variable Schriften kämen im dünnen Standardschnitt
    from fontTools.ttLib import TTFont

    for spec in cover.FONTS.values():
        tables = set(TTFont(resource_path(f"fonts/{spec.title_file}")).keys())
        assert not tables & {"COLR", "CPAL", "SVG ", "sbix", "CBDT", "fvar"}, spec.title_file
    # Zierschriften wie mit dem Nutzer vereinbart
    assert {k for k, v in cover.FONTS.items() if v.decorative} == {
        "monoton", "coral", "metal", "caesar", "grenze", "edu_hand", "fraktur"}


@pytest.mark.parametrize("font", list(cover.FONTS))
@pytest.mark.parametrize("position", list(cover.POSITIONS))
@pytest.mark.parametrize("layout", list(cover.LAYOUTS))
def test_render_all_combinations(font, position, layout):
    img = cover.render(content(), cover.CoverStyle(font=font, position=position, layout=layout), 300)
    assert img.size == (300, 300)


def test_display_title_rules():
    c = content()
    s = cover.CoverStyle()
    assert cover.display_title(c, s) == "Terra X Harald Lesch"  # Staffel steht im Untertitel
    single = content(title="Tatort: Die ewige Welle (Hörfassung)", topic="Tatort", subtitle="")
    assert cover.display_title(single, s) == "Die ewige Welle"
    assert cover.display_title(single, cover.CoverStyle(strip_brackets=False, strip_topic=False)) == single.title
    assert cover.display_title(single, cover.CoverStyle(custom_title="Eigen")) == "Eigen"
    # Kürzung auf max. Zeilen
    f, lines, _ = cover.fit_block("Ein sehr langer Titel " * 10, "Lato-Black.ttf", 400, 400, 2, 120)
    assert len(lines) <= 2 and lines[-1].endswith("…")


def test_random_styles_diverse_and_readable():
    c = content(sources=[jpeg((240, 240, 240)), jpeg((10, 10, 10), pattern=True)], collage=[jpeg((50, 50, 50))] * 3)
    default = cover.CoverStyle(font="kalam")
    styles = cover.random_styles(c, default, 10, seed=5)
    assert len(styles) == 10 and styles[0].font == "kalam"  # Nr. 1 = Standardstil
    assert len({(s.font, s.position, s.layout) for s in styles}) == 10
    assert len({s.font for s in styles}) >= 8  # 11 Schriften, 10 Vorschläge
    assert all(cover.readable(c, s) for s in styles[1:])
    # gleicher Seed → gleiche Vorschläge
    assert [s.to_json() for s in cover.random_styles(c, default, 10, seed=5)] == [s.to_json() for s in styles]


def test_busy_background_without_band_is_not_readable():
    c = content(sources=[jpeg((0, 0, 0), pattern=True)])
    s = cover.CoverStyle(band=False, stroke_width=0)
    assert not cover.readable(c, s)
    assert cover.readable(c, cover.make_readable(c, s))


def test_pick_motif():
    a, b, c = jpeg((200, 0, 0), pattern=True), jpeg((0, 0, 200)), jpeg((0, 200, 0), size=(800, 450))
    # b und c sind einfarbig → werden ignoriert, obwohl sie „gleich“ wären
    motif = jpeg((10, 10, 10), size=(1000, 562), pattern=True)  # kommt in 2 Folgen vor
    idx = cover.pick_motif([[b, motif], [c, motif], [a]])
    flat = [b, motif, c, motif, a]
    assert flat[idx] == motif
    assert cover.pick_motif([[b], [c]]) is None


def test_label_overlay():
    out = cover.label_overlay(jpeg((255, 255, 255), size=(1000, 1000)), "S1·E2")
    img = Image.open(io.BytesIO(out))
    assert img.size == (1000, 1000) and img.getpixel((42, 950))[0] < 120  # dunkle Marke unten links


def test_package_roundtrip_and_apply(m4b_file: Path, tmp_path: Path):
    """Texte/Stile in der Datei, Bilder im lokalen Cover-Speicher; ohne Speicher Ersatzbilder aus der Datei."""
    from mutagen.mp4 import MP4, MP4Cover

    from tv2m4b import cover_cache

    root = tmp_path / "cache"
    f = tmp_path / "x.m4b"
    shutil.copy(m4b_file, f)
    size_before = f.stat().st_size
    m = MP4(f)
    if m.tags is None:
        m.add_tags()
    m.tags["covr"] = [MP4Cover(jpeg((1, 1, 1), (100, 100))), MP4Cover(jpeg((2, 2, 2), (100, 100)))]
    c = content(frames=[jpeg((5, 5, 5))] * 3, frame_labels=["1:00", "2:00", "3:00"])
    pkg = cover.build_package(c, cover.CoverStyle(), seed=3)
    pkg.cache_id = cover_cache.new_id()
    cover.write_package(m.tags, pkg)
    m.save()
    cover.save_images(root, pkg, archive_file=f)
    assert f.stat().st_size - size_before < 30_000  # nur Texte/Stile + zwei kleine Cover in der Datei
    tags = MP4(f).tags
    assert not any(k.endswith(("cover_sources", "cover_variants", "collage_sources")) for k in tags.keys())

    back = cover.read_package(f, root)
    assert back.images_from == "cache" and back.cache_id == pkg.cache_id
    assert back.content.badge == "E7–E11" and len(back.styles) == 10 and len(back.variants) == 10
    assert len(back.content.sources) == 2 and len(back.content.frames) == 3 and back.content.frame_labels[0] == "1:00"
    assert cover.resolve_ref(back.content, "f:2") == back.content.frames[2]
    meta = cover_cache.read_meta(root / pkg.cache_id)
    assert meta["archive_file"] == str(f)

    # ohne lokalen Speicher → Ersatzbilder aus der Datei
    other = cover.read_package(f, tmp_path / "leer")
    assert other.images_from == "ersatz" and other.content.sources and not other.content.frames

    second_before = bytes(MP4(f).tags["covr"][1])
    cover.apply_to_file(f, back, cover.CoverStyle(font="bebas"))
    tags = MP4(f).tags
    assert Image.open(io.BytesIO(bytes(tags["covr"][0]))).size == (1000, 1000)
    assert bytes(tags["covr"][1]) == second_before  # weitere Bilder bleiben
    assert cover.read_package(f, root).style.font == "bebas"


def test_cache_orphans(tmp_path: Path, m4b_file: Path):
    from mutagen.mp4 import MP4, MP4FreeForm

    from tv2m4b import cover_cache

    root, archive, other = tmp_path / "cache", tmp_path / "archiv", tmp_path / "anderes"
    archive.mkdir()
    keep = archive / "a.m4b"
    shutil.copy(m4b_file, keep)
    m = MP4(keep)
    m.tags[cover_cache.TAG_KEY] = [MP4FreeForm(b"abcdef0001")]
    m.save()
    cover_cache.write(root, "abcdef0001", sources=[jpeg((1, 2, 3))], archive_file=keep)
    cover_cache.write(root, "abcdef0002", sources=[jpeg((1, 2, 3))], archive_file=archive / "geloescht.m4b")
    cover_cache.write(root, "abcdef0003", sources=[jpeg((1, 2, 3))], archive_file=other / "x.m4b")
    rep = cover_cache.find_orphans(root, [keep], only_archive_dir=archive)
    assert [p.name for p in rep.orphans] == ["abcdef0002"] and rep.kept == 2  # anderer Archivordner geschützt
    rep_all = cover_cache.find_orphans(root, [keep])
    assert sorted(p.name for p in rep_all.orphans) == ["abcdef0002", "abcdef0003"]
    cover_cache.delete(rep.orphans)
    assert not (root / "abcdef0002").exists() and (root / "abcdef0001").exists()


def test_legacy_file_gets_package(m4b_file: Path, tmp_path: Path):
    from mutagen.mp4 import MP4, MP4Cover

    f = tmp_path / "alt.m4b"
    shutil.copy(m4b_file, f)
    m = MP4(f)
    if m.tags is None:
        m.add_tags()
    m.tags["©nam"] = ["Tatort: Alt (Hörfassung)"]
    m.tags["©alb"] = ["Tatort"]
    m.tags["covr"] = [MP4Cover(jpeg((9, 9, 9), (300, 300))), MP4Cover(jpeg((200, 100, 50)))]
    m.save()
    assert cover.read_package(f) is None
    pkg = cover.package_from_legacy(f)
    assert pkg.content.is_ad and len(pkg.styles) == 10 and len(pkg.content.sources) == 1


def test_cover_editor_dialog(m4b_file: Path, tmp_path: Path):
    from mutagen.mp4 import MP4
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from tv2m4b.gui.cover_editor import CoverEditorDialog

    f = tmp_path / "e.m4b"
    shutil.copy(m4b_file, f)
    m = MP4(f)
    if m.tags is None:
        m.add_tags()
    cover.write_package(m.tags, cover.build_package(content(), cover.CoverStyle(), seed=1))
    m.save()
    dlg = CoverEditorDialog(f)
    assert dlg.variants.count() == 10
    dlg._pick_variant(dlg.variants.item(3))
    assert dlg.current_style().to_json() == dlg.pkg.styles[3].to_json()
    dlg.font.setCurrentIndex(dlg.font.findData("courier"))
    # eigener Titel: ohne Haken ausgegraut mit dem automatischen Titel, mit Haken vorbelegt und änderbar
    assert not dlg.custom_title_check.isChecked() and not dlg.custom_title.isEnabled()
    assert dlg.custom_title.text() == dlg.auto_title() != ""
    dlg.custom_title_check.setChecked(True)
    assert dlg.custom_title.isEnabled() and dlg.custom_title.text() == dlg.auto_title()
    assert not dlg.strip_brackets.isEnabled()  # Kürzung gilt nur für den automatischen Titel
    dlg.custom_title.setText("Neu")
    saved = []
    dlg.default_style_saved.connect(saved.append)
    from tv2m4b.gui import cover_editor

    cover_editor.QMessageBox.information = staticmethod(lambda *a, **k: None)
    dlg._save_default()
    assert '"font": "courier"' in saved[0] and '"custom_title": ""' in saved[0]
    dlg._apply()
    assert cover.read_package(f).style.custom_title == "Neu"
    assert "covr" in MP4(f).tags


# -- Erweiterungen: Ersatzzeichen, Größen, Kapitelbilder, Bildauswahl ------------

def test_glyph_fallback(monkeypatch):
    # Keine mitgelieferte Schrift hat noch eine Lücke – eine fehlende Glyphe wird simuliert.
    monkeypatch.setitem(cover._glyph_cache, ("Monoton-Regular.ttf", "–"), False)
    assert cover.safe_text("A – B", "Monoton-Regular.ttf") == "A - B"
    assert cover.safe_text("A – B", "Lato-Black.ttf") == "A – B"
    assert not cover.has_glyph("Lato-Black.ttf", "\U0001F600") and cover.has_glyph("Lato-Black.ttf", "ß")


def test_style_clamps_new_fields():
    s = cover.CoverStyle.from_dict({"badge_scale": 999, "subtitle_scale": 1, "collage9_refs": ["c:1", 5, "s:0"],
                                    "collage9_focus": [2, -1, "x"], "rows3_focus": [0.2],
                                    "single_zoom": 9, "title_width": 10, "title_align": "quer", "band_mode": "?"})
    assert (s.badge_scale, s.subtitle_scale, s.footer_scale) == (200, 50, 100)
    assert s.collage9_refs == ["c:1", "", "s:0", "", "", "", "", "", ""]  # auf 9 Felder aufgefüllt
    # alter einachsiger Ausschnitt → passende Richtung (Quadrat: waagerecht, Zeile: senkrecht)
    assert s.collage9_fx[:3] == [1.0, 0.0, 0.5] and s.collage9_fy == [0.5] * 9 and s.collage9_focus == []
    assert s.rows3_fy[0] == 0.2 and s.rows3_fx == [0.5] * 3
    assert (s.single_zoom, s.title_width, s.title_align, s.band_mode) == (4.0, 40, "center", "full")
    # Übernahme aus der Vorversion (Liste gewählter Collagebilder)
    old = cover.CoverStyle.from_dict({"layout": "collage4", "collage_refs": ["c:1", "c:2"]})
    assert old.collage4_refs == ["c:1", "c:2", "", ""] and old.collage_refs == []



def test_badge_scale_changes_size():
    c = content(sources=[jpeg((10, 10, 10))])
    small = cover.render(c, cover.CoverStyle(accent_color="#2E86AB", badge_scale=50), 500)
    big = cover.render(c, cover.CoverStyle(accent_color="#2E86AB", badge_scale=200), 500)
    def count(im):
        small = im.resize((250, 250), Image.Resampling.NEAREST)
        pixels = small.get_flattened_data() if hasattr(small, "get_flattened_data") else small.getdata()
        return sum(1 for p in pixels if tuple(p) == (0x2E, 0x86, 0xAB))
    assert count(big) > 4 * count(small) > 0


def test_chapter_core_and_refs():
    from tv2m4b import imaging

    frame = Image.open(io.BytesIO(jpeg((180, 40, 40), size=(1280, 720), pattern=True)))
    padded = imaging.to_jpeg(imaging.square(frame))
    labelled = cover.label_overlay(padded, "S1·E2")
    core = Image.open(io.BytesIO(cover.chapter_core(labelled)))
    assert core.size == (1000, 562)
    photo = jpeg((0, 0, 0), size=(1000, 1000), pattern=True)  # echtes quadratisches Bild bleibt
    assert cover.chapter_core(photo) == photo
    c = content(sources=[jpeg((0, 0, 255))], chapters=[cover.chapter_core(labelled)])
    assert cover.single_image(c, cover.CoverStyle(image_ref="c:0")) == c.chapters[0]
    assert cover.single_image(c, cover.CoverStyle(image_ref="c:7")) == c.sources[0]  # ungültig → automatisch
    st = cover.CoverStyle.from_dict({"layout": "collage4", "collage4_refs": ["c:0", "", "s:0", ""]})
    imgs, chosen = cover.collage_images(c, st)
    assert chosen and imgs == [c.chapters[0], c.sources[0]]
    cover.render(c, st, 200)


def test_grid_empty_slots_bg_and_focus():
    red, blue = jpeg((220, 0, 0), size=(1600, 900)), jpeg((0, 0, 220), size=(1600, 900))
    c = content(sources=[red, blue])
    st = cover.CoverStyle.from_dict({"layout": "collage4", "collage4_refs": ["s:0", "", "", "s:1"],
                                     "collage_bg": "#00FF00", "show_title": False, "show_subtitle": False,
                                     "show_footer": False, "show_badge": False, "show_ad_badge": False})
    img = cover.render(c, st, 400)
    px = lambda x, y: img.getpixel((x, y))  # noqa: E731
    assert px(100, 100)[0] > 180 and px(300, 300)[2] > 180  # Bilder oben links / unten rechts
    assert px(300, 100)[1] > 200 and px(100, 300)[1] > 200  # leere Felder in Grundfarbe (grün)
    assert px(200, 50)[1] > 200  # Fuge in Grundfarbe
    # Getrennte Raster: 3×3 bleibt automatisch, 2×2 manuell
    assert st.grid(9)[0] == [] and st.grid(4)[0][0] == "s:0"
    # Ausschnitt: links vs. rechts eines Bildes mit linker roter und rechter blauer Hälfte
    half = Image.new("RGB", (1600, 900), (220, 0, 0))
    half.paste((0, 0, 220), (800, 0, 1600, 900))
    b = io.BytesIO()
    half.save(b, "JPEG")
    tile = Image.open(io.BytesIO(b.getvalue()))
    assert cover.crop_tile(tile, 100, 0.0).getpixel((50, 50))[0] > 180  # links → rot
    assert cover.crop_tile(tile, 100, 1.0).getpixel((50, 50))[2] > 180  # rechts → blau


def test_image_picker_dialog():
    from PySide6.QtWidgets import QApplication, QSlider

    QApplication.instance() or QApplication([])
    from tv2m4b.gui.cover_editor import GRID_CELL, ImagePickerDialog

    labels = ["0:00 · kurz", "1:00 · ein sehr, sehr langer Kapitelname der früher die Kacheln verschob", "2:00", "3:00"]
    c = content(chapters=[jpeg((i * 40, 0, 0)) for i in range(4)], frames=[jpeg((0, 90, 0))],
                frame_labels=["5:21"])
    st = cover.CoverStyle.from_dict({"layout": "collage4", "collage4_refs": ["c:2", "", "", ""]})
    p = ImagePickerDialog(c, "", st, labels)
    p.resize(1320, 860)
    p.show()
    QApplication.processEvents()
    chapters = p.lists[1]
    # feste, gleich große Kacheln – unabhängig von der Länge der Beschriftung
    assert chapters.gridSize() == GRID_CELL and chapters.uniformItemSizes()
    widths = {chapters.visualItemRect(chapters.item(i)).width() for i in range(chapters.count())}
    assert len(widths) == 1
    # Einzelbild per Klick, Markierung ohne Fettschrift
    p._clicked(chapters.item(1))
    assert p.image_ref == "c:1" and not chapters.item(1).font().bold()
    g = p.grid
    assert g.refs == ["c:2", "", "", ""]
    g.fill_next("f:0")                       # Doppelklick → nächstes freies Feld
    g.swap(0, 3)                             # Felder tauschen
    g.set_pos(1, 0.0, None)
    g.set_slot(3, "")                        # Feld leeren
    assert g.refs == ["", "f:0", "", ""] and g.fx["collage4"][1] == 0.0
    g._set_kind("collage9")                  # Umschalten auf 3×3 verliert 2×2 nicht
    from tv2m4b.gui.cover_editor import GridSlot, SlotWidget

    assert len(g.grid_host.findChildren(GridSlot)) == 9  # alte 2×2-Felder sofort entfernt
    g.auto_fill()
    assert g.refs[:4] == ["c:0", "c:1", "c:2", "c:3"] and g.refs[4] == "f:0"
    # 3 Zeilen (seit 0.3.2): Ausschnitt-Rahmen statt Mini-Regler; automatische Wahl sofort bearbeitbar
    g._set_kind("rows3")
    assert len(g.grid_host.findChildren(SlotWidget)) == 3
    assert not g.slots[0].findChildren(QSlider)  # keine Regler mehr unter den Feldern
    assert "Zeile 1" in g.title_hint.text()  # Titel oben (Standardstil)
    auto = g.auto_refs()
    assert not g.is_manual() and g.current_refs() == auto and all(auto)  # automatisch belegt
    # gleiche Bilder wie das automatische Cover (cover.grid_cells)
    cells = cover.grid_cells(g.content, cover.CoverStyle(layout="rows3"), "rows3")
    assert [cover.resolve_ref(g.content, r) for r in auto] == [d for d, *_ in cells]
    g.select(0)
    assert g.crop.isEnabled() and g.zoom_slider.isEnabled() and "automatisch" in g.crop_title.text()
    g.crop.zoom_by(2.0)                      # zoomen übernimmt die automatische Wahl
    assert g.is_manual() and g.refs == auto and g.zooms["rows3"][0] == pytest.approx(2.0)
    g.set_slot(1, "c:0")                     # 16:9-Bild im breiten Streifen
    g.select(1)
    assert g.crop.room() == (False, True)    # bei 100 % nur oben/unten verschiebbar
    g.zoom_slider.setValue(200)              # Feinjustage → jetzt auch links/rechts
    assert g.crop.room() == (True, True) and g.zooms["rows3"][1] == pytest.approx(2.0)
    g._crop_changed(0.1, 0.9, 2.0)           # wie Ziehen im Rahmen
    assert (g.fx["rows3"][1], g.fy["rows3"][1], g.zooms["rows3"][1]) == (0.1, 0.9, 2.0)
    g.reset_cell(1)                          # Ausschnitt zurücksetzen
    assert (g.fx["rows3"][1], g.fy["rows3"][1], g.zooms["rows3"][1]) == (0.5, 0.5, 1.0)
    assert g.crop.values() == (0.5, 0.5, 1.0)
    g.set_zoom(1, 2.0)
    g.pan(1, 0.2, -0.2)                      # Trackpad im Feld: beide Richtungen
    assert g.fx["rows3"][1] == pytest.approx(0.7) and g.fy["rows3"][1] == pytest.approx(0.3)
    g.fill_next("f:0")                       # kein leeres Feld → ersetzt das gewählte
    assert g.refs[1] == "f:0"
    g.set_slot(1, "c:0")
    g.set_zoom(1, 2.0)
    g._set_kind("cols3")
    assert "Spalten" in g.title_hint.text()
    # Einzelbild als fünfte Option: ein großes Feld, Zoom bis 400 %
    g._set_kind("single")
    assert len(g.slots) == 1 and g.zoom_slider.maximum() == 400
    assert g.crop.room() == (False, False)   # 100 % = ganzes Bild, nichts zu verschieben
    g.zoom_slider.setValue(250)
    assert g.crop.room()[0]                  # jetzt breiter als das Quadrat
    r = p.result()
    assert r["collage4_refs"] == ["", "f:0", "", ""] and r["layout"] == "single" and r["image_ref"] == "c:1"
    assert r["rows3_refs"] == [auto[0], "c:0", auto[2]] and r["rows3_zoom"][1] == 2.0 and r["cols3_refs"] == []
    assert r["single_zoom"] == 2.5
    p._reset()
    assert all(p.result()[f"{k}_refs"] == [] for k in ("collage4", "collage9", "rows3", "cols3"))


def test_rows_and_columns_layouts():
    top, bottom = Image.new("RGB", (1600, 900), (220, 0, 0)), None
    top.paste((0, 0, 220), (0, 450, 1600, 900))  # obere Hälfte rot, untere blau
    b = io.BytesIO()
    top.save(b, "JPEG")
    img = b.getvalue()
    c = content(sources=[img])
    plain = dict(show_title=False, show_subtitle=False, show_footer=False, show_badge=False, show_ad_badge=False)
    st = cover.CoverStyle.from_dict({"layout": "rows3", "rows3_refs": ["s:0", "", "s:0"], "rows3_focus": [0, 0.5, 1],
                                     "collage_bg": "#00FF00", **plain})
    out = cover.render(c, st, 300)
    assert out.getpixel((150, 50))[0] > 180   # Zeile 1, Ausschnitt oben → rot
    assert out.getpixel((150, 150))[1] > 200  # Zeile 2 leer → Grundfarbe grün
    assert out.getpixel((150, 250))[2] > 180  # Zeile 3, Ausschnitt unten → blau
    boxes = cover.cell_boxes("rows3", 1000)
    assert len(boxes) == 3 and boxes[0][2] == 1000 and 320 < boxes[0][3] < 340  # breite Streifen
    assert all(b[3] == 1000 for b in cover.cell_boxes("cols3", 1000))            # hohe Spalten
    cover.render(c, cover.CoverStyle(layout="cols3"), 200)                        # automatisch


def test_crop_cell_zoom_and_both_axes():
    base = Image.new("RGB", (1600, 900), (0, 0, 0))
    base.paste((255, 255, 255), (700, 350, 900, 550))  # weißes Quadrat in der Mitte
    full = cover.crop_cell(base, 100, 100, 0.5, 0.5, 1.0)
    zoomed = cover.crop_cell(base, 100, 100, 0.5, 0.5, 2.5)
    bright = lambda im: sum(1 for x in range(100) for y in range(100) if im.getpixel((x, y))[0] > 200)  # noqa: E731
    assert bright(zoomed) > 4 * bright(full) > 0  # Vergrößerung holt das Motiv heran
    assert cover.cell_room(1600, 900, 100, 100, 1.0) == (True, False)   # Quadrat: nur waagerecht
    assert cover.cell_room(1600, 900, 300, 100, 1.0) == (False, True)   # Streifen: nur senkrecht
    assert cover.cell_room(1600, 900, 100, 100, 2.0) == (True, True)    # vergrößert: beide
    quad = Image.new("RGB", (1600, 900), (0, 0, 0))
    quad.paste((255, 0, 0), (0, 0, 800, 450))     # oben links rot
    quad.paste((0, 0, 255), (800, 450, 1600, 900))  # unten rechts blau
    assert cover.crop_cell(quad, 50, 50, 0.0, 0.0, 2.5).getpixel((25, 25))[0] > 180
    assert cover.crop_cell(quad, 50, 50, 1.0, 1.0, 2.5).getpixel((25, 25))[2] > 180


def test_single_image_zoom():
    img = Image.new("RGB", (1600, 900), (0, 0, 220))
    img.paste((220, 0, 0), (0, 0, 800, 900))  # linke Hälfte rot
    fit = cover.compose_single(img, 200, zoom=1.0)
    assert fit.getpixel((100, 5))[1] < 120 and fit.getpixel((100, 100)) != fit.getpixel((100, 5))  # Rand unscharf
    left = cover.compose_single(img, 200, fx=0.0, zoom=2.0)
    right = cover.compose_single(img, 200, fx=1.0, zoom=2.0)
    assert left.getpixel((100, 100))[0] > 180 and right.getpixel((100, 100))[2] > 180
    assert cover.single_room(1600, 900, 1.0) == (False, False)
    assert cover.single_room(1600, 900, 2.0) == (True, True)


def test_free_layout():
    c = content(sources=[jpeg((90, 90, 90))])
    auto = cover.compute_layout(c, cover.CoverStyle(), 1000).elements
    assert set(auto) == {"title", "subtitle", "footer", "badges"}
    free = cover.CoverStyle(free_layout=True, title_x=0.25, title_y=0.6, title_width=50, title_align="left",
                            badges_x=0.0, badges_y=0.0)
    els = cover.compute_layout(c, free, 1000).elements
    t = els["title"].box
    assert abs((t[1] + t[3]) / 2 - 600) < 3                 # Mittelpunkt bei 60 % Höhe
    low = cover.compute_layout(c, cover.CoverStyle(free_layout=True, title_y=1.0), 1000).elements["title"].box
    assert low[3] == 1000                                   # ganz unten: stoppt am Rand
    assert t[2] - t[0] <= (1000 - 112) * 0.5 + 1            # Breite des Titelblocks begrenzt
    assert els["badges"].box[:2] == (0, 0)                  # am Rand gestoppt, bleibt sichtbar
    cover.render(c, free, 400)
    # Band „nur hinter dem Text“ lässt den Rest des Bildes frei
    plain = dict(show_subtitle=False, show_footer=False, show_badge=False, show_ad_badge=False)
    white = content(sources=[jpeg((250, 250, 250), size=(1000, 1000))])
    full = cover.render(white, cover.CoverStyle(band_opacity=100, band_color="#000000", **plain), 400)
    text = cover.render(white, cover.CoverStyle(band_opacity=100, band_color="#000000", band_mode="text", **plain), 400)
    assert full.getpixel((3, 60))[0] < 40 and text.getpixel((3, 60))[0] > 200


def test_editor_free_layout_and_drag(m4b_file: Path, tmp_path: Path):
    from mutagen.mp4 import MP4
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from tv2m4b.gui.cover_editor import CoverEditorDialog

    f = tmp_path / "frei.m4b"
    shutil.copy(m4b_file, f)
    m = MP4(f)
    cover.write_package(m.tags, cover.build_package(content(sources=[jpeg((60, 60, 60))]), cover.CoverStyle(), 1))
    m.save()
    dlg = CoverEditorDialog(f)
    dlg._load_style(cover.CoverStyle())
    auto_box = cover.compute_layout(dlg.current_content(), dlg.current_style(), 1000).elements["title"].box
    dlg.free_layout.setChecked(True)          # übernimmt die automatische Position – nichts springt
    st = dlg.current_style()
    assert st.free_layout and not dlg.position.isEnabled()
    free_box = cover.compute_layout(dlg.current_content(), st, 1000).elements["title"].box
    assert abs((free_box[1] + free_box[3]) - (auto_box[1] + auto_box[3])) <= 25  # gleiche Höhe ± Rundung
    dlg.move_element("title", 0.3, 0.7)       # wie Ziehen in der Vorschau
    st = dlg.current_style()
    assert (st.title_x, st.title_y) == (0.3, 0.7)
    dlg._render_preview()
    assert dlg.preview._hit(QPointF(0.3 * 560, 0.7 * 560)) == "title"
    dlg.layout_box.setCurrentIndex(dlg.layout_box.findData("single"))
    assert dlg.single_box.isVisibleTo(dlg) and not dlg.single_fx.isEnabled()  # 100 %: nichts zu verschieben
    # seit 0.3.2: Ausschnitt-Rahmen statt ↔/↕-Regler; Zoom-Regler bleibt
    assert dlg.single_crop.isVisibleTo(dlg) and not dlg.single_fx.isVisibleTo(dlg)
    dlg.pkg.content.sources = [jpeg((60, 60, 60), size=(1600, 900))]  # 16:9-Bild für den Rahmen
    dlg._single_crop_key = None
    dlg._update_single_room()
    assert dlg.single_crop.image is not None and dlg.single_crop.room() == (False, False)
    dlg.single_crop.zoom_by(2.5)             # im Rahmen zoomen → Regler und Stil folgen
    assert dlg.single_zoom.slider.value() == 250 and dlg.current_style().single_zoom == 2.5
    dlg._single_crop_changed(0.2, 0.5, 2.5)  # wie Ziehen des Rahmens
    assert dlg.current_style().single_fx == 0.2
    dlg.single_zoom.slider.setValue(300)     # Feinjustage am Regler → Rahmen folgt
    assert dlg.single_crop.zoom == 3.0


def test_title_hint_and_random_layouts():
    assert cover.title_covers("rows3", "center") == "Der Titel (in der Mitte) liegt auf Zeile 2."
    assert "Feldern 7–9" in cover.title_covers("collage9", "bottom")
    c = content(sources=[jpeg((10, 10, 10)), jpeg((200, 200, 200))])
    layouts = {s.layout for seed in range(8) for s in cover.random_styles(c, None, 10, seed)}
    assert {"rows3", "cols3"} <= layouts and "collage9" not in layouts  # 3×3 erst ab 6 Bildern


def test_five_collage_proposals_from_local_images():
    frames = [jpeg((i * 25, 100, 200 - i * 20), pattern=bool(i % 2)) for i in range(8)]
    c = content(sources=[jpeg((10, 10, 10)), jpeg((200, 200, 200))], frames=frames)
    styles = cover.random_styles(c, None, 10, seed=4)
    assert len(styles) == 10 and styles[0].layout == "single"           # Nr. 1 = Standardstil
    collages = [s for s in styles if s.layout != "single"]
    assert len(collages) == 5
    assert [i for i, s in enumerate(styles) if s.layout != "single"] == [1, 3, 5, 7, 9]  # abwechselnd
    for s in collages:
        refs = s.grid_for(s.layout)[0]
        assert refs and all(r.split(":")[0] in ("f", "s") for r in refs)  # gezielt lokale Bilder
        assert s.band
    assert any(r.startswith("f:") for s in collages for r in s.grid_for(s.layout)[0])  # Videobilder genutzt
    assert len({s.layout for s in collages}) >= 3                        # verschiedene Collage-Arten
    # zu wenige Bilder → keine Collagen
    lonely = cover.random_styles(content(sources=[jpeg((5, 5, 5))], collage=[]), None, 10, seed=1)
    assert all(s.layout == "single" for s in lonely)


def test_free_text_layout():
    c = content(sources=[jpeg((60, 60, 60))])
    st = cover.CoverStyle(free_layout=True, free_text="Teil 1\nvon 3")
    assert "free_text" not in cover.compute_layout(c, st, 1000).elements          # anfangs aus
    st.free_text_enabled = True
    e = cover.compute_layout(c, st, 1000).elements["free_text"]
    assert e.lines == ["Teil 1", "von 3"]                                          # Zeilenumbruch bleibt
    big = cover.compute_layout(c, cover.CoverStyle(**{**st.__dict__, "free_text_scale": 200}), 1000)
    assert big.elements["free_text"].lh > e.lh                                     # Größenregler wirkt
    auto = cover.CoverStyle(**{**st.__dict__, "free_layout": False})
    assert "free_text" not in cover.compute_layout(c, auto, 1000).elements         # nur im freien Modus
    cover.render(c, st, 300)


def test_editor_free_mode_controls(m4b_file: Path, tmp_path: Path):
    from mutagen.mp4 import MP4
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from tv2m4b.gui.cover_editor import CoverEditorDialog

    f = tmp_path / "fm.m4b"
    shutil.copy(m4b_file, f)
    m = MP4(f)
    cover.write_package(m.tags, cover.build_package(content(sources=[jpeg((60, 60, 60))]), cover.CoverStyle(), 1))
    m.save()
    dlg = CoverEditorDialog(f)
    dlg._load_style(cover.CoverStyle())
    dlg.free_layout.setChecked(True)
    # Freitext anfangs inaktiv
    assert not dlg.free_text_check.isChecked() and not dlg.free_text_edit.isEnabled()
    # Haken ↔ „Elemente“
    dlg.elem_checks["footer"].setChecked(False)
    assert not dlg.show_footer.isChecked() and not dlg.elem_sliders["footer"][0].isEnabled()
    dlg.show_footer.setChecked(True)
    assert dlg.elem_checks["footer"].isChecked() and dlg.elem_sliders["footer"][0].isEnabled()
    dlg.elem_checks["badges"].setChecked(False)
    assert not dlg.show_badge.isChecked() and not dlg.show_ad.isChecked()       # Plaketten: beide
    dlg.show_ad.setChecked(True)
    assert dlg.elem_checks["badges"].isChecked()                                 # eine reicht
    # Zurücksetzen auf die automatische Position
    auto = dlg.auto_positions()["title"]
    dlg.move_element("title", 0.1, 0.9)
    dlg.reset_element("title")
    assert dlg.element_pos("title") == pytest.approx(auto, abs=0.011)
    dlg.move_element("footer", 0.9, 0.1)
    dlg.title_align.setCurrentIndex(dlg.title_align.findData("right"))
    dlg.title_width.slider.setValue(50)
    dlg.reset_all_elements()
    st = dlg.current_style()
    assert st.title_align == "center" and st.title_width == 100
    assert dlg.element_pos("footer") == pytest.approx(dlg.auto_positions()["footer"], abs=0.011)
    # Freitext aktivieren, Text eingeben, Zurücksetzen
    dlg.free_text_check.setChecked(True)
    dlg.free_text_edit.setPlainText("Bonus")
    dlg.move_element("free_text", 0.2, 0.2)
    st = dlg.current_style()
    assert st.free_text_enabled and st.free_text == "Bonus" and (st.free_text_x, st.free_text_y) == (0.2, 0.2)
    dlg.reset_free_text()
    assert dlg.element_pos("free_text") == cover.FREE_TEXT_DEFAULT
    # Pfeiltasten verschieben das gewählte Element (1 %, mit ⇧ 5 %)
    dlg.preview.selected = "title"
    x0, y0 = dlg.element_pos("title")
    dlg.preview.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier))
    dlg.preview.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier))
    assert dlg.element_pos("title") == pytest.approx((x0 + 0.01, y0 + 0.05), abs=0.006)
    dlg._render_preview()                                                       # mit Auswahlrahmen


def test_preview_snaps_to_center(m4b_file: Path, tmp_path: Path):
    from mutagen.mp4 import MP4
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from tv2m4b.gui.cover_editor import PREVIEW, CoverEditorDialog

    f = tmp_path / "snap.m4b"
    shutil.copy(m4b_file, f)
    m = MP4(f)
    cover.write_package(m.tags, cover.build_package(content(sources=[jpeg((60, 60, 60))]), cover.CoverStyle(), 1))
    m.save()
    dlg = CoverEditorDialog(f)
    dlg.free_layout.setChecked(True)
    dlg.preview._drag = ("footer", 0.0, 0.0)
    pos = QPointF(PREVIEW * 0.508, PREVIEW * 0.3)   # knapp neben der senkrechten Mitte
    ev = QMouseEvent(QEvent.Type.MouseMove, pos, pos, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier)
    dlg.preview.mouseMoveEvent(ev)
    assert dlg.element_pos("footer") == (0.5, 0.3) and dlg.guides == (True, False)  # eingerastet + Hilfslinie
    dlg.preview.mouseReleaseEvent(ev)
    assert dlg.guides == (False, False)


def test_editor_settings_column_fits(m4b_file: Path, tmp_path: Path):
    """Regression: Die Einstellungsspalte darf keinen waagerechten Rollbalken bekommen."""
    from mutagen.mp4 import MP4
    from PySide6.QtWidgets import QApplication, QScrollArea

    app = QApplication.instance() or QApplication([])
    from tv2m4b.gui.cover_editor import CoverEditorDialog

    f = tmp_path / "w.m4b"
    shutil.copy(m4b_file, f)
    m = MP4(f)
    cover.write_package(m.tags, cover.build_package(content(sources=[jpeg((60, 60, 60))]), cover.CoverStyle(), 1))
    m.save()
    dlg = CoverEditorDialog(f)
    dlg.show()
    dlg.free_layout.setChecked(True)
    dlg.free_text_check.setChecked(True)
    app.processEvents()
    sa = dlg.findChild(QScrollArea)
    assert sa.widget().minimumSizeHint().width() <= sa.viewport().width()
    dlg.close()


def test_chapter_caption_in_blurred_band():
    from tv2m4b import imaging

    frame = Image.open(io.BytesIO(jpeg((40, 120, 40), size=(1280, 720), pattern=True)))
    padded = imaging.to_jpeg(imaging.square(frame))
    labelled = cover.label_overlay(padded, "S1·E2")
    before = Image.open(io.BytesIO(labelled))
    out = Image.open(io.BytesIO(cover.caption_overlay(labelled, "Kapitel Eins: Pornokönig")))
    pad = cover.padding_top(before)
    assert 200 < pad < 240                                      # 16:9 → oberer Streifen ≈ 22 %
    top_diff = sum(abs(a - b) for a, b in zip(out.crop((0, 0, 1000, pad)).convert("L").tobytes(),
                                              before.crop((0, 0, 1000, pad)).convert("L").tobytes()))
    core_diff = sum(abs(a - b) for a, b in zip(out.crop((0, pad + 5, 1000, 1000 - pad - 5)).convert("L").tobytes(),
                                               before.crop((0, pad + 5, 1000, 1000 - pad - 5)).convert("L").tobytes()))
    top_mean = top_diff / (1000 * pad)
    core_mean = core_diff / (1000 * (1000 - 2 * pad - 10))
    assert top_mean > 5 and core_mean < 1                       # Text nur im unscharfen Rand (Kern: nur JPEG-Rauschen)
    # Kern trotz Beschriftung oben und Einblendung unten korrekt erkannt
    assert Image.open(io.BytesIO(cover.chapter_core(imaging.to_jpeg(out)))).size == (1000, 562)
    square = jpeg((10, 10, 10), size=(1000, 1000), pattern=True)
    assert cover.caption_overlay(square, "Kapitel Eins: X") == square  # kein unscharfer Rand → kein Text
    assert [cover.chapter_word(n) for n in (1, 5, 12, 13)] == ["Eins", "Fünf", "Zwölf", "13"]


def test_caption_setting_roundtrip(tmp_path: Path):
    from tv2m4b.config import Settings, load_settings, save_settings

    s = Settings(base=tmp_path)
    assert s.chapter_image_caption is True
    s.chapter_image_caption = False
    save_settings(s)
    assert load_settings(tmp_path).chapter_image_caption is False


def test_frame_count_setting_migration(tmp_path: Path):
    from tv2m4b.config import load_settings

    ini = tmp_path / "tv2m4b.ini"
    ini.write_text("[processing]\ncover_frame_interval = 300\ncover_frame_max = 30\n", encoding="utf-8")
    assert load_settings(tmp_path).cover_frame_count == 30       # alter Höchstwert wird übernommen
    ini.write_text("[processing]\ncover_frame_interval = 0\ncover_frame_max = 30\n", encoding="utf-8")
    assert load_settings(tmp_path).cover_frame_count == 0        # „aus“ bleibt aus
    ini.write_text("[processing]\ncover_frame_count = 80\ncover_frame_max = 30\n", encoding="utf-8")
    assert load_settings(tmp_path).cover_frame_count == 80
    assert load_settings(tmp_path / "leer").cover_frame_count == 50


# -- 0.2.11: Zwei-Bild-Collagen, Schriften, Zufall ---------------------------------

def test_two_image_layout_boxes_and_render():
    gap = max(2, 1000 // 250)
    boxes = cover.cell_boxes("stack75", 1000)
    assert boxes[0][:3] == (0, 0, 1000) and boxes[1][0] == 0
    assert boxes[0][3] == 747 and boxes[0][3] + gap + boxes[1][3] == 1000  # 3:1 der Fläche ohne Fuge
    assert [b[2] for b in cover.cell_boxes("side25", 1000)] == [249, 747]
    assert [b[3] for b in cover.cell_boxes("stack50", 1000)] == [498, 498]
    assert cover.cell_boxes("collage4", 1000) == [(0, 0, 498, 498), (502, 0, 498, 498),
                                                  (0, 502, 498, 498), (502, 502, 498, 498)]
    # ein rotes und ein blaues Bild – Fläche entspricht dem Anteil
    red, blue = jpeg("red"), jpeg("blue")
    c = content(sources=[red, blue])
    st = cover.CoverStyle.from_dict({"layout": "side75", "side75_refs": ["s:0", "s:1"], "show_title": False,
                                     "show_subtitle": False, "show_footer": False, "show_badge": False,
                                     "band": False})
    img = cover.render(c, st, 400)
    assert img.getpixel((150, 200))[0] > 200 and img.getpixel((370, 200))[2] > 200


def test_title_covers_two_images():
    assert cover.title_covers("stack75", "top") == "Der Titel (oben) liegt auf dem großen Bild (oben)."
    assert cover.title_covers("stack75", "bottom") == "Der Titel (unten) liegt auf dem kleinen Bild (unten)."
    assert cover.title_covers("stack25", "center") == "Der Titel (in der Mitte) liegt auf dem großen Bild (unten)."
    assert cover.title_covers("stack50", "top") == "Der Titel (oben) liegt auf dem oberen Bild."
    assert cover.title_covers("side75", "top") == "Der Titel (oben) liegt quer über beiden Bildern."
    assert cover.title_covers("cols3", "top") == "Der Titel (oben) liegt quer über allen 3 Spalten."
    assert cover.title_covers("collage9", "center") == "Der Titel (in der Mitte) liegt auf den Feldern 4–6."


def test_terminal_font_replaced_by_monoton():
    assert cover.CoverStyle.from_dict({"font": "terminal"}).font == "monoton"
    assert cover.CoverStyle.from_dict({"font": "gibtsnicht"}).font == "lato"


def test_random_uses_two_image_layouts_and_strip_title():
    import random as _r

    assert {"stack75", "side25"} <= set(cover.collage_layouts_for(2))
    assert not set(cover.collage_layouts_for(1))
    c = content(sources=[jpeg(col) for col in ("red", "green", "blue", "white")])
    seen = set()
    for seed in range(12):
        for st in cover.random_styles(c, n=10, seed=seed):
            seen.add(st.layout)
            if st.layout in cover.STRIP_TITLE_POSITION:
                assert st.position == cover.STRIP_TITLE_POSITION[st.layout]
    assert {"stack50", "stack75", "stack25", "side50", "side75", "side25"} <= seen
    # Zierschriften kommen vor, aber deutlich seltener vorn
    counts = {True: 0, False: 0}
    for seed in range(400):
        for k in cover.weighted_font_order(_r.Random(seed))[:9]:
            counts[cover.FONTS[k].decorative] += 1
    share = counts[True] / (counts[True] + counts[False])
    plain = sum(v.decorative for v in cover.FONTS.values()) / len(cover.FONTS)
    assert 0.03 < share < plain * 0.6  # vorkommen ja, aber seltener als bei gleicher Chance


def test_editor_font_preview_text_group_and_two_image_grid(m4b_file: Path, tmp_path: Path):
    from mutagen.mp4 import MP4
    from PySide6.QtCore import QModelIndex
    from PySide6.QtGui import QColor, QImage, QPainter
    from PySide6.QtWidgets import QApplication, QGroupBox, QStyleOptionViewItem

    QApplication.instance() or QApplication([])
    from tv2m4b.gui import cover_editor
    from tv2m4b.gui.cover_editor import CollageGrid, CoverEditorDialog

    f = tmp_path / "e.m4b"
    shutil.copy(m4b_file, f)
    m = MP4(f)
    m.add_tags() if m.tags is None else None
    cover.write_package(m.tags, cover.build_package(content(), cover.CoverStyle(), seed=1))
    m.save()
    dlg = CoverEditorDialog(f)
    # „Texte und Kürzung“ direkt unter „Schrift und Farben“
    titles = [g.title() for g in dlg.findChildren(QGroupBox)]
    assert titles.index("Texte und Kürzung") == titles.index("Schrift und Farben") + 1
    # Schriftliste alphabetisch, alle Schriften, Vorschau zeichnet sichtbar etwas
    labels = [dlg.font.itemText(i) for i in range(dlg.font.count())]
    assert labels == sorted(labels, key=str.casefold) and dlg.font.count() == len(cover.FONTS)
    assert all(cover_editor.qt_font_family(k) for k in cover.FONTS)  # alle bei Qt angemeldet
    delegate = dlg.font.itemDelegate()
    assert isinstance(delegate, cover_editor.FontPreviewDelegate)
    img = QImage(360, 34, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    painter = QPainter(img)
    opt = QStyleOptionViewItem()
    opt.rect = img.rect()
    opt.palette.setColor(opt.palette.ColorRole.Text, QColor("black"))
    delegate.paint(painter, opt, dlg.font.model().index(dlg.font.findData("monoton"), 0))
    painter.end()
    dark = sum(1 for x in range(0, 360, 2) for y in range(0, 34, 2) if img.pixelColor(x, y).value() < 128)
    assert dark > 20
    # Raster 75:25 übereinander: Felder 3:1, Rechtsklick „Bilder tauschen“
    grid = CollageGrid(dlg.pkg.content, cover.CoverStyle(layout="stack75"))
    grid._set_kind("stack75")
    sizes = [(s.image.width(), s.image.height()) for s in grid.slots]
    assert sizes[0][0] == sizes[1][0] and sizes[0][1] > 2.9 * sizes[1][1]
    grid._manual()[:] = ["s:0", ""]
    grid.swap(0, 1)
    assert grid.refs == ["", "s:0"]
    assert grid.result()["stack75_refs"] == ["", "s:0"] and grid.result()["layout"] == "stack75"
