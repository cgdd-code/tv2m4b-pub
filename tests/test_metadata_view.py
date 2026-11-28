"""Metadaten-Ansicht: keine Binärdaten, technische Felder ausgeblendet, lange Werte begrenzt."""

import io
import json
import os
import shutil
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from mutagen.mp4 import MP4, AtomDataType, MP4FreeForm  # noqa: E402
from PIL import Image  # noqa: E402

from tv2m4b import cover, tagging  # noqa: E402

NS = "----:com.tv2m4b:"


def _jpeg() -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (400, 300), (10, 80, 160)).save(b, "JPEG")
    return b.getvalue()


def _prepare(m4b_file: Path, tmp_path: Path) -> Path:
    f = tmp_path / "m.m4b"
    shutil.copy(m4b_file, f)
    m = MP4(f)
    if m.tags is None:
        m.add_tags()
    t = m.tags
    t["©nam"] = ["Titel"]
    t["ldes"] = ["Lang " * 20_000]  # 100.000 Zeichen
    t["©lyr"] = ["Satz.\n" * 1000]
    t[NS + "mvw_ids"] = [MP4FreeForm(b"abc=,def=")]
    t[NS + "original_video"] = [MP4FreeForm(json.dumps([
        {"duration": 657, "width": 640, "height": 360, "video_codec": "h264", "audio_codec": "aac",
         "size": 55_100_000}]).encode())]
    t[NS + "source_urls"] = [MP4FreeForm(b"https://www.zdf.de/x")]
    t[NS + "rohdaten"] = [MP4FreeForm(b"\x00\x01\x02" * 500)]  # unbekanntes Binärfeld
    t[NS + "bild_als_text"] = [MP4FreeForm(_jpeg())]  # JPEG, aber als UTF-8 deklariert
    # wie eine Datei der Vorversion: Bilder eingebettet
    t[NS + "cover_variants"] = [MP4FreeForm(_jpeg(), dataformat=AtomDataType.JPEG)] * 10
    t[NS + "cover_sources"] = [MP4FreeForm(_jpeg(), dataformat=AtomDataType.JPEG)] * 2
    t[NS + "collage_sources"] = [MP4FreeForm(_jpeg(), dataformat=AtomDataType.JPEG)]
    pkg = cover.build_package(cover.CoverContent(title="T"), cover.CoverStyle(), 1)
    pkg.cache_id = "abc123"
    cover.write_package(t, pkg)
    m.save()
    return f


def test_hidden_and_summarized_fields(m4b_file: Path, tmp_path: Path):
    md = tagging.read_metadata(_prepare(m4b_file, tmp_path))
    labels = dict(md.tags)
    for hidden in ("cover_variants", "cover_sources", "collage_sources", "cover_content", "cover_style",
                   "cover_styles", "cover_cache_id", "mvw_ids", "iTunSMPB", "rohdaten", "bild_als_text"):
        assert not any(hidden in k for k in labels), hidden
    assert labels["Cover-Daten für den Editor"].startswith("10 Vorschläge, 2 Ausgangsbilder, 1 Collagebilder")
    assert labels["Original-Video"] == "640×360, H.264/AAC, 10:57 min, 55,1 MB"
    assert labels["Mediathek-Seite"] == "https://www.zdf.de/x"
    assert md.mvw_ids == ["abc=", "def="]  # intern weiterhin verfügbar
    assert len(labels["Beschreibung"]) <= tagging.MAX_TEXT + 100  # begrenzt
    assert "gekürzt" in labels["Beschreibung"]
    assert md.transcript.startswith("Satz.") and "Zeichen" in labels["Transkript"]
    assert max(len(v) for _, v in md.tags) < 25_000


def test_metadata_dialog_table_is_compact(m4b_file: Path, tmp_path: Path):
    from PySide6.QtWidgets import QApplication, QPlainTextEdit, QTableWidget

    QApplication.instance() or QApplication([])
    from tv2m4b.gui.archive_tab import TABLE_CHARS, MetadataDialog

    d = MetadataDialog(_prepare(m4b_file, tmp_path))
    tbl = next(t for t in d.findChildren(QTableWidget) if t.horizontalHeaderItem(0).text() == "Feld")
    cells = [tbl.item(r, 1).text() for r in range(tbl.rowCount())]
    assert all(len(c) <= TABLE_CHARS + 2 and "\n" not in c for c in cells)
    row = [tbl.item(r, 0).text() for r in range(tbl.rowCount())].index("Beschreibung")
    tbl.setCurrentCell(row, 1)
    detail = [w for w in d.findChildren(QPlainTextEdit) if w.placeholderText()][0]
    assert len(detail.toPlainText()) > TABLE_CHARS  # vollständiger (begrenzter) Wert im Detailfeld


def test_cover_summary_new_format(m4b_file: Path, tmp_path: Path):
    """Neue Dateien: nur Texte/Stile in der Datei, Bilder lokal."""
    f = tmp_path / "neu.m4b"
    shutil.copy(m4b_file, f)
    m = MP4(f)
    pkg = cover.build_package(cover.CoverContent(title="T", sources=[_jpeg()]), cover.CoverStyle(), 1)
    pkg.cache_id = "abc123"
    cover.write_package(m.tags, pkg)
    m.save()
    labels = dict(tagging.read_metadata(f).tags)
    assert labels["Cover-Daten für den Editor"].startswith("Texte und 10 Vorschläge in der Datei")
    assert labels["Cover-Daten für den Editor"].endswith("Bilder lokal gespeichert")
