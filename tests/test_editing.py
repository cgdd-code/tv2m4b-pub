"""Metadaten/Kapitel bearbeiten (tv2m4b.editing) und Neubeschriftung der Kapitelbilder."""

import io
import subprocess
from pathlib import Path

import pytest
from mutagen.mp4 import MP4
from PIL import Image, ImageDraw

from tv2m4b import cover, editing, imaging
from tv2m4b.mp4chapters import Chapter, read_chapters, write_chapters


def frame(color, size=(640, 360)) -> Image.Image:
    """Standbild mit Kanten (sonst erkennt ``padding_top`` keinen scharfen Kern)."""
    img = Image.new("RGB", size, color)
    d = ImageDraw.Draw(img)
    for x in range(0, size[0], 20):
        d.line((x, 0, x, size[1]), fill=(255, 255, 255), width=2)
    return img


def chapter_image(color, caption="") -> bytes:
    data = imaging.to_jpeg(imaging.square(frame(color), size=1000), 88)
    return cover.caption_overlay(data, caption) if caption else data


@pytest.fixture
def book(m4b_file: Path, tmp_path: Path) -> Path:
    f = tmp_path / "buch.m4b"
    write_chapters(m4b_file, f, [Chapter(0, "Eins", chapter_image("red", "Kapitel Eins: Alter Titel")),
                                 Chapter(40, "Zwei", chapter_image("green", "Kapitel Zwei: Alter Titel"))])
    m = MP4(f)
    m.add_tags() if m.tags is None else None
    m.tags["©nam"], m.tags["©grp"], m.tags["tvsh"] = ["Tatort: Alter Titel"], ["Tatort"], ["Tatort"]
    m.tags["©day"] = ["2020-08-25"]
    m.save()
    return f


def test_read_validate_and_caption_title():
    assert editing.validate({"©nam": "x", "©day": "2020-08-25"}) == []
    assert editing.validate({"©nam": "x", "©day": "2020"}) == []
    assert len(editing.validate({"©nam": " ", "©day": "25.08.2020"})) == 2
    assert editing.caption_title("Tatort: Die Welle", "Tatort") == "Die Welle"
    assert editing.caption_title("Die Welle", "Tatort") == "Die Welle"
    from tv2m4b import chapter_captions as cc

    assert cc.top_default(2, "X") == "Kapitel Zwei: X" and cc.top_default(2, " ") == ""
    assert cc.top_default(2, "X", enabled=False) == ""


def test_save_tags_only_mirrors_and_keeps_audio(book: Path):
    before = MP4(book).info.length
    editing.save(book, {"©nam": "Neuer Titel", "©grp": "Krimi", "ldes": "Zeile 1\nZeile 2", "©day": ""})
    t = MP4(book).tags
    assert t["©nam"] == ["Neuer Titel"]
    assert t["©grp"] == ["Krimi"] and t["tvsh"] == ["Krimi"]  # Thema gespiegelt
    assert t["ldes"] == ["Zeile 1\nZeile 2"] and t["desc"] == ["Zeile 1 Zeile 2"]
    assert "©day" not in t  # leer = gelöscht
    assert abs(MP4(book).info.length - before) < 0.01
    assert [c.title for c in read_chapters(book).chapters] == ["Eins", "Zwei"]  # Kapitel unberührt
    assert not list(book.parent.glob(".*.tmp"))  # keine Reste


def test_short_description(book: Path):
    """Kurzbeschreibung: eigenes Feld, folgt der Beschreibung (voller Text), 255 nur als Empfehlung."""
    assert "desc" in editing.FIELD_KEYS
    assert editing.validate({"©nam": "x", "desc": "a" * 1000}) == []  # technisch nicht begrenzt
    long = "Wort " * 100
    assert editing.auto_short_description(long) == long.strip()  # voller Text, einzeilig
    short = editing.shorten_description(long)
    assert len(short) <= 255 and short.endswith("[...]") and editing.shorten_description("kurz") == "kurz"
    # Ohne eigene Kurzbeschreibung folgt sie der Beschreibung mit vollem Text
    editing.save(book, {"ldes": "Zeile 1\nZeile 2 " + long})
    assert MP4(book).tags["desc"] == [editing.short_description("Zeile 1 Zeile 2 " + long)]
    # Eigener Text gewinnt gegen die Spiegelung aus der Beschreibung, Zeilenumbrüche werden zu Leerzeichen
    editing.save(book, {"ldes": long, "desc": "Kurz\nund  gut"})
    t = MP4(book).tags
    assert t["desc"] == ["Kurz und gut"] and t["ldes"] == [long.strip()]
    editing.save(book, {"desc": ""})
    assert "desc" not in MP4(book).tags


def test_technical_fields_are_not_editable(book: Path):
    with pytest.raises(ValueError):
        editing.save(book, {"----:com.tv2m4b:mvw_ids": "x"})
    assert MP4(book).tags["©nam"] == ["Tatort: Alter Titel"]  # Datei unverändert
    assert not list(book.parent.glob(".*.tmp"))


def test_chapter_titles_and_captions_without_growth(book: Path):
    from tv2m4b import chapter_captions as cc

    size0 = book.stat().st_size
    old = read_chapters(book).chapters
    for k in range(3):  # mehrfach speichern: alte Kapiteldaten dürfen sich nicht ansammeln
        rec = cc.CaptionRecord(219, [cc.ChapterCaption(f"Kapitel Eins: Neu {k}", "Unten", None),
                                     cc.ChapterCaption(None, None, None)])
        editing.save(book, {}, editing.ChapterEdit(titles=["Anfang", "Schluss"],
                                                   images={0: (f"Kapitel Eins: Neu {k}", "Unten")}, record=rec))
    new = read_chapters(book).chapters
    assert [c.title for c in new] == ["Anfang", "Schluss"]
    assert [round(c.start) for c in new] == [0, 40]
    assert new[0].image != old[0].image and new[1].image == old[1].image  # nur geänderte Bilder neu
    assert abs(book.stat().st_size - size0) < 100_000
    t = MP4(book).tags
    assert t["©nam"] == ["Tatort: Alter Titel"]  # Tags bleiben beim Kapitel-Neuschreiben
    stored = cc.read(t)
    assert stored.pad == 219 and stored.chapters[0].top == "Kapitel Eins: Neu 2" and stored.chapters[1].top is None
    assert subprocess.run(["afinfo", str(book)], capture_output=True).returncode == 0


def _diff(x, y, box):
    from PIL import ImageChops, ImageStat
    return ImageStat.Stat(ImageChops.difference(x.crop(box), y.crop(box))).mean[0]


def test_render_strips_regenerates_both_strips():
    """Alte Schrift oben und Einblendung unten verschwinden; Kern bleibt; neue Texte stehen oben und unten."""
    orig = cover.label_overlay(chapter_image("blue", "Kapitel Eins: Alter Titel ganz lang mit vielen Wörtern"), "S1·E2")
    clean = chapter_image("blue")
    a, b, o = (imaging.open_image(x).convert("L") for x in (cover.render_strips(orig, "", ""), clean, orig))
    pad = cover.padding_top(b)
    assert pad > 0
    top, bottom = (0, 0, 1000, pad), (0, 1000 - pad, 1000, 1000)
    assert _diff(o, b, top) > 5 and _diff(o, b, bottom) > 1  # vorher: Schrift oben, „S1·E2“ unten
    assert _diff(a, b, top) < 3 and _diff(a, b, bottom) < 3  # nachher: Streifen wie ohne Beschriftung
    assert _diff(a, o, (0, pad, 1000, 1000 - pad)) < 2  # Kern unverändert
    both = imaging.open_image(cover.render_strips(orig, "Kapitel Eins: Neu", "S1·E2 – Die Welle")).convert("L")
    assert _diff(both, b, top) > 3 and _diff(both, b, bottom) > 3
    # Erkennung des Rands klappt auch mit Schrift oben UND unten
    assert cover.padding_top(both) == pad
    # Bild ohne Rand bleibt unverändert
    plain = io.BytesIO()
    frame("red", (500, 500)).save(plain, "JPEG")
    assert cover.render_strips(plain.getvalue(), "x", "y") == plain.getvalue()


def test_strip_text_fits():
    assert cover.strip_text_fits("", 1000, 219) and cover.strip_text_fits("Kapitel Eins: Die Welle", 1000, 219)
    assert not cover.strip_text_fits("Sehr langer Text " * 30, 1000, 219)
    # ca. 150 Zeichen passen noch (zwei Zeilen in kleinster Schrift), ca. 200 nicht mehr – auch im 4:3-Streifen
    assert cover.strip_text_fits("Mittellanger Titel mit einigen Wörtern " * 4, 1000, 125)
    assert not cover.strip_text_fits("Mittellanger Titel mit einigen Wörtern " * 5, 1000, 125)


def test_failed_save_leaves_file_untouched(book: Path, monkeypatch):
    data = book.read_bytes()

    def boom(*a, **k):
        raise OSError("Platte voll")
    monkeypatch.setattr("tv2m4b.mp4chapters.write_chapters", boom)
    with pytest.raises(OSError):
        editing.save(book, {"©nam": "X"}, editing.ChapterEdit(titles=["a", "b"]))
    assert book.read_bytes() == data
    assert not list(book.parent.glob(".*.tmp"))
