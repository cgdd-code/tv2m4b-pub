"""Dialog „Metadaten bearbeiten“: Felder, Album-Vorschlag, Kapitel, Kontextmenüs, Cover-Button, Speichern."""

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from mutagen.mp4 import MP4  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton  # noqa: E402

from tv2m4b.mp4chapters import Chapter, read_chapters, write_chapters  # noqa: E402

from test_editing import chapter_image  # noqa: E402  (tests/ liegt im Suchpfad von pytest)

TOPIC = "Geschichte - Das 20. Jahrhundert"
TITLE = "Durch Mord zur absoluten Macht - Hitler dezimiert die SA (Audiodeskription)"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def book(m4b_file: Path, tmp_path: Path) -> Path:
    f = tmp_path / "buch.m4b"
    write_chapters(m4b_file, f, [Chapter(0, "Teil eins (Audiodeskription)", chapter_image("red", "Kapitel Eins: X")),
                                 Chapter(40, "Teil zwei (Audiodeskription)", chapter_image("green", "Kapitel Zwei: X"))])
    m = MP4(f)
    m.add_tags() if m.tags is None else None
    m.tags["©nam"], m.tags["©alb"] = [TITLE], [TOPIC]
    m.tags["©grp"], m.tags["tvsh"], m.tags["©ART"] = [TOPIC], [TOPIC], ["ARTE.DE"]
    m.save()
    return f


def dialog(book, **kw):
    from tv2m4b.gui.metadata_dialog import MetadataDialog

    return MetadataDialog(book, **kw)


def test_fields_dirty_marker_and_save(qapp, book: Path):
    d = dialog(book)
    assert not d.save_btn.isEnabled() and not d.isWindowModified()
    d.field_edits["©nam"].setText("Hitler dezimiert die SA")
    assert d.changed_fields() == {"©nam": "Hitler dezimiert die SA"}
    assert d.field_labels["©nam"].text().startswith("●") and d.save_btn.isEnabled() and d.isWindowModified()
    assert "Hitler dezimiert die SA" in d.preview.text()
    # Hörbuchtitel geändert → „Kapitel X: …“ oben folgt (war Vorbelegung) → beide Bilder werden neu beschriftet
    assert d.chapters.item(0, 3).text() == "Kapitel Eins: Hitler dezimiert die SA"
    assert d.changed_images() == [0, 1]
    d.chapters.item(1, 3).setText("Eigener Text")  # von Hand → folgt nicht mehr
    d.field_edits["©nam"].setText("Hitler dezimiert die SA!")
    assert d.chapters.item(0, 3).text() == "Kapitel Eins: Hitler dezimiert die SA!"
    assert d.chapters.item(1, 3).text() == "Eigener Text"
    assert d.save()
    assert MP4(book).tags["©nam"] == ["Hitler dezimiert die SA!"]
    from tv2m4b import chapter_captions as cc

    rec = cc.read(MP4(book).tags)
    assert [c.top for c in rec.chapters] == ["Kapitel Eins: Hitler dezimiert die SA!", "Eigener Text"]
    assert rec.pad > 0 and d.legacy_row.isHidden()  # jetzt vermerkt → kein Hinweis mehr
    assert d.saved_any and not d.is_dirty() and not d.field_labels["©nam"].text().startswith("●")


def test_invalid_input_is_not_saved(qapp, book: Path, monkeypatch):
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: warned.append(a[2])))
    d = dialog(book)
    d.field_edits["©day"].setText("25.08.2020")
    assert not d.save() and "JJJJ-MM-TT" in warned[0]
    assert "©day" not in MP4(book).tags


def test_short_description_follows_description_until_edited(qapp, book: Path):
    d = dialog(book)
    desc, ldes = d.field_edits["desc"], d.field_edits["ldes"]
    ldes.setPlainText("Am 30. Juni 1934\nließ Hitler die SA-Führung ermorden.")
    assert desc.toPlainText() == "Am 30. Juni 1934 ließ Hitler die SA-Führung ermorden."  # folgt automatisch
    label = d.field_labels["desc"].text()
    assert "53 Zeichen" in label and "Apple" not in label and not d.desc_shorten_btn.isEnabled()
    # Lange Beschreibung → voller Text, Hinweis und Knopf zum Kürzen
    long = "Wort " * 100
    ldes.setPlainText(long)
    assert desc.toPlainText() == long.strip() and "Apple zeigt 255" in d.field_labels["desc"].text()
    assert d.desc_shorten_btn.isEnabled()
    d.desc_shorten_btn.click()
    assert len(desc.toPlainText()) <= 255 and desc.toPlainText().endswith("[...]")
    ldes.setPlainText(long + " mehr")  # gekürzt = eigener Text → folgt nicht mehr
    assert len(desc.toPlainText()) <= 255
    d.desc_from_long_btn.click()  # wieder voller Text, folgt wieder
    assert desc.toPlainText() == long.strip() + " mehr"  # einzeilig, Leerraum zusammengefasst
    desc.setPlainText("Eigene Kurzfassung")  # von Hand → folgt nicht mehr
    ldes.setPlainText("Noch anders")
    assert desc.toPlainText() == "Eigene Kurzfassung"
    assert d.save()
    t = MP4(book).tags
    assert t["desc"] == ["Eigene Kurzfassung"] and t["ldes"] == ["Noch anders"]


def test_regenerate_and_clear_columns(qapp, book: Path):
    d = dialog(book)
    d.clear_column(3)
    assert d.captions(0)[0] == "" and d.changed_images() == [0, 1]
    d.clear_column(2)
    assert d.chapter_titles() == ["", ""]
    m = d.header_menu(4)
    assert [a.text() for a in m.actions()] == ["Spalte „Bildtext unten“ leeren", "Texte aus Metadaten neu generieren"]
    d.regenerate_btn.click()  # Bildtexte wieder aus den Metadaten (Kapiteltitel bleiben leer)
    assert d.captions(0) == (f"Kapitel Eins: {TITLE}", "") and d.captions(1)[1] == ""
    assert d.changed_images() == [1]  # unten war „Teil zwei …“, jetzt leer (Kapiteltitel geleert)


def test_album_suggestions(qapp, book: Path):
    d = dialog(book, album_mode="thema_titel")
    d._fill_album_menu()
    acts = d.album_menu.actions()
    assert len(acts) == 3 and "(Einstellung)" in acts[2].text()
    acts[0].trigger()  # „Titel“
    assert d.field_edits["©alb"].text() == TITLE
    acts[2].trigger()
    assert d.field_edits["©alb"].text() == f"{TOPIC}: {TITLE}"


def test_chapter_replace_edit_and_save(qapp, book: Path):
    d = dialog(book, caption_default=False)  # Einstellung aus → Vorbelegung leer
    assert not d.legacy_row.isHidden()  # älteres Hörbuch: Bildtexte nicht vermerkt
    assert d.captions(0) == ("", "") and d.changed_images() == []
    d.find_edit.setText(" (audiodeskription)")  # Groß/Klein egal
    assert d.replace_in_titles() == 2
    assert d.chapter_titles() == ["Teil eins", "Teil zwei"]
    assert d.chapters.item(0, 2).font().bold() and d.tabs.tabText(3).startswith("●")
    assert d.changed_images() == []  # nur Titel geändert → Bilder bleiben
    d.chapters.item(1, 2).setText("Schluss")
    images_before = [c.image for c in read_chapters(book).chapters]
    assert d.save()
    after = read_chapters(book).chapters
    assert [c.title for c in after] == ["Teil eins", "Schluss"]
    assert [a.image for a in after] == images_before  # Bilder unverändert
    assert MP4(book).tags["©nam"] == [TITLE]  # Tags unverändert


def test_captions_only_changed_images_preview_and_restore(qapp, book: Path):
    d = dialog(book)
    # Einzelsendung: oben „Kapitel X: Titel“, unten Kapiteltitel (erstes Kapitel leer)
    assert d.captions(0) == (f"Kapitel Eins: {TITLE}", "")
    assert d.captions(1) == (f"Kapitel Zwei: {TITLE}", "Teil zwei (Audiodeskription)")
    # Unten folgt dem Kapiteltitel, solange es die Vorbelegung war
    d.chapters.item(1, 2).setText("Röhm wird verhaftet")
    assert d.captions(1)[1] == "Röhm wird verhaftet"
    # Ersetzen nur im Bildtext unten
    d.replace_col.setCurrentIndex(2)
    d.find_edit.setText("Röhm")
    d.replace_edit.setText("Ernst Röhm")
    assert d.replace_in_titles() == 1 and d.chapter_titles()[1] == "Röhm wird verhaftet"
    assert d.captions(1)[1] == "Ernst Röhm wird verhaftet" and d.chapters.item(1, 4).font().bold()
    assert d.changed_images() == [1]  # nur dieses Bild wird neu erzeugt
    # Live-Vorschau zeigt das gewählte Bild mit den neuen Texten
    d.chapters.setCurrentCell(1, 4)
    d.update_image_preview()
    assert not d.image_preview.pixmap().isNull() and "neu beschriftet" in d.preview_info.text()
    # Zu langer Text wird markiert
    d.chapters.item(0, 4).setText("Sehr langer Text " * 30)
    assert "Zu lang" in d.chapters.item(0, 4).toolTip()
    # Vorbelegung wiederherstellen (Kontextmenü, alle Kapitel)
    d.restore_defaults([0, 1])
    assert d.captions(0) == (f"Kapitel Eins: {TITLE}", "")
    assert d.captions(1)[1] == "Röhm wird verhaftet" and d.changed_images() == [1]
    before = [c.image for c in read_chapters(book).chapters]
    assert d.save()
    after = [c.image for c in read_chapters(book).chapters]
    assert after[0] == before[0] and after[1] != before[1]
    # Wieder öffnen: vermerkte Texte erscheinen, Bild 1 als „bekannt“, Bild 0 unbekannt (älteres Hörbuch)
    d2 = dialog(book)
    assert d2.captions(1) == (f"Kapitel Zwei: {TITLE}", "Röhm wird verhaftet") and d2.changed_images() == []
    assert d2.legacy_row.isHidden()


def test_series_bottom_defaults_from_old_file(qapp, m4b_file: Path, tmp_path: Path):
    """Ältere Serie (ohne vermerkte Bildtexte): Folge je Kapitel aus den Folgenlängen, unten der Folgentitel."""
    import json

    from mutagen.mp4 import MP4FreeForm

    f = tmp_path / "serie.m4b"
    write_chapters(m4b_file, f, [Chapter(0, "S1·E1 – Anfang", chapter_image("red")),
                                 Chapter(20, "Satz in Folge eins.", chapter_image("blue")),
                                 Chapter(45, "2. Ohne Nummer", chapter_image("green")),
                                 Chapter(70, "Satz in Folge zwei.", chapter_image("gray"))])
    m = MP4(f)
    m.add_tags() if m.tags is None else None
    ns = "----:com.tv2m4b:"
    m.tags["©nam"], m.tags["©grp"] = ["Meine Serie"], ["Doku"]
    m.tags[ns + "mvw_ids"] = [MP4FreeForm(b"a=,b=")]
    m.tags[ns + "original_video"] = [MP4FreeForm(json.dumps([{"duration": 46}, {"duration": 44}]).encode())]
    m.save()
    d = dialog(f)
    assert [d.captions(r)[1] for r in range(4)] == ["S1·E1 – Anfang", "S1·E1 – Anfang",
                                                     "Folge 2 – Ohne Nummer", "Folge 2 – Ohne Nummer"]
    assert d.captions(2)[0] == "Kapitel Drei: Meine Serie"
    # Bei Serien folgt unten nicht dem Kapiteltitel
    d.chapters.item(1, 2).setText("Anderer Satz")
    assert d.captions(1)[1] == "S1·E1 – Anfang"
    # „Alle Bilder neu beschriften“ (älteres Hörbuch) → alle Bilder
    d.legacy_btn.setChecked(True)
    assert d.changed_images() == [0, 1, 2, 3] and d.is_dirty()


def test_context_menus(qapp, book: Path):
    d = dialog(book)
    d.resize(1000, 700)
    d.show()
    qapp.processEvents()
    texts = lambda m: [a.text() for a in m.actions() if a.text()]  # noqa: E731
    # Alle Felder
    d.tabs.setCurrentIndex(1)
    qapp.processEvents()
    pos = d.all_fields.visualItemRect(d.all_fields.item(0, 1)).center()
    m = d.all_fields_menu(pos)
    assert texts(m)[:3] == ["Wert kopieren", "Feld und Wert kopieren", "Alle Felder kopieren"]
    m.actions()[0].trigger()
    assert QApplication.clipboard().text() == d.all_fields.item(0, 1).data(0x0100)
    # Kapitel
    d.tabs.setCurrentIndex(3)
    qapp.processEvents()
    pos = d.chapters.visualItemRect(d.chapters.item(0, 2)).center()
    m = d.chapter_menu(pos)
    assert {"Titel bearbeiten", "Titel kopieren", "Bild kopieren", "Bild sichern unter …",
            "Kapitelliste kopieren"} <= set(texts(m))
    next(a for a in m.actions() if a.text() == "Titel kopieren").trigger()
    assert QApplication.clipboard().text() == "Teil eins (Audiodeskription)"
    # Cover: ohne Bilder nur „Cover gestalten“ (deaktiviert ohne Editor-Rückruf)
    m = d.cover_menu(d.covers.viewport().rect().center())
    assert texts(m) == ["Cover gestalten …"] and not m.actions()[0].isEnabled()
    d.close()


def test_cover_button_calls_editor_and_reloads(qapp, book: Path):
    calls = []

    def fake_editor(path, parent):
        calls.append(path)
        from mutagen.mp4 import MP4Cover
        m = MP4(path)
        m.tags["covr"] = [MP4Cover(chapter_image("blue"), MP4Cover.FORMAT_JPEG)]
        m.save()
        return True
    d = dialog(book, edit_cover=fake_editor)
    d.field_edits["©gen"].setText("Doku")  # ungespeicherte Eingabe bleibt erhalten
    assert d.cover_btn.isEnabled()
    d.cover_btn.click()
    assert calls == [book] and d.covers.count() == 1 and d.tabs.tabText(2) == "Cover und Bilder (1)"
    assert d.field_edits["©gen"].text() == "Doku" and d.saved_any


def test_close_with_unsaved_changes_asks(qapp, book: Path, monkeypatch):
    d = dialog(book)
    d.field_edits["©gen"].setText("Doku")
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Cancel))
    d.reject()
    assert d.isVisible() or d.result() == 0 and d.is_dirty()  # nicht geschlossen, Eingabe noch da
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Save))
    d.reject()
    assert MP4(book).tags["©gen"] == ["Doku"]


def test_german_qt_translation(qapp):
    from tv2m4b.gui.widgets import install_german_translation

    assert install_german_translation(qapp)
    assert QApplication.translate("QWidgetTextControl", "&Copy") == "&Kopieren"


def test_open_cell_edit_is_saved_and_listed(qapp, book: Path, monkeypatch):
    """Getippt, aber nicht bestätigt (Mac: Knopf nimmt keinen Fokus) – Speichern übernimmt die Zelle."""
    from PySide6.QtWidgets import QLineEdit

    d = dialog(book)
    d.show()
    d.tabs.setCurrentIndex(3)
    d.chapters.setCurrentCell(1, 2)
    d.chapters.editItem(d.chapters.item(1, 2))
    editor = [e for e in d.chapters.viewport().findChildren(QLineEdit) if e.isVisible()][0]
    editor.setText("Getippt")
    d.tabs.setCurrentIndex(0)  # zu „Metadaten“ gewechselt – der Editor ist jetzt unsichtbar, aber offen
    assert d.unsaved_summary() == []  # Zelle noch nicht übernommen …
    assert d.is_dirty()  # … is_dirty übernimmt sie
    # Einzelsendung: Bildtext unten folgt dem Titel → Bild wird neu beschriftet
    assert d.unsaved_summary() == ["Kapiteltitel (Kapitel 2)", "Kapitelbilder neu beschriften (Kapitel 2)"]
    assert d.save() and not d.is_dirty()
    assert read_chapters(book).chapters[1].title == "Getippt"
    # offene Zelle wird vor „Alle ersetzen“ übernommen, statt das Ergebnis später zu überschreiben
    d.tabs.setCurrentIndex(3)
    d.chapters.editItem(d.chapters.item(0, 2))
    [e for e in d.chapters.viewport().findChildren(QLineEdit) if e.isVisible()][0].setText("Teil eins neu")
    d.find_edit.setText("neu")
    d.replace_edit.setText("NEU")
    assert d.replace_in_titles() == 1 and d.chapter_titles()[0] == "Teil eins NEU"
    # Rückfrage beim Schließen nennt, was ungespeichert ist
    d.field_edits["©gen"].setText("Doku")
    asked = {}

    def question(parent, title, text, *a, **k):
        asked["text"] = text
        return QMessageBox.StandardButton.Cancel

    monkeypatch.setattr(QMessageBox, "question", staticmethod(question))
    d.reject()
    assert "• Genre" in asked["text"] and "• Kapiteltitel (Kapitel 1)" in asked["text"]


def test_enter_triggers_no_button(qapp, book: Path):
    """Eingabetaste im Such-/Ersetzenfeld ersetzt nur; sie speichert nicht und öffnet kein Menü."""
    from PySide6.QtTest import QTest

    d = dialog(book)
    d.show()
    clicked = []
    for b in d.findChildren(QPushButton):
        b.clicked.connect(lambda *_, t=b.text(): clicked.append(t))
    d.find_edit.setText(" (Audiodeskription)")
    QTest.keyClick(d.replace_edit, Qt.Key.Key_Return)
    QTest.keyClick(d.field_edits["©nam"], Qt.Key.Key_Return)
    assert clicked == [] and d.chapter_titles() == ["Teil eins", "Teil zwei"]
    assert MP4(book).tags["©nam"] == [TITLE] and d.is_dirty()  # nichts gespeichert


def test_failed_reload_after_save_does_not_leave_dialog_dirty(qapp, book: Path, monkeypatch):
    """Regression 0.2.15: Scheitert das Neuladen nach dem Speichern, darf der Dialog nicht „ungespeichert“ bleiben."""
    from tv2m4b.gui import metadata_dialog

    warned = []
    monkeypatch.setattr(metadata_dialog.QMessageBox, "warning", staticmethod(lambda *a, **k: warned.append(a[2])))
    d = dialog(book)
    d.field_edits["©nam"].setText("Neuer Titel")
    d.field_edits["©alb"].setText("Neues Album")

    def broken_fill():
        raise RuntimeError("Testfehler")

    monkeypatch.setattr(d, "_fill_chapters", broken_fill)
    assert d.save()
    assert warned and "Gespeichert" in warned[0] and "Testfehler" in warned[0]
    assert not d.is_dirty() and d.unsaved_summary() == []  # Ausgangswerte aus der Datei erneuert
    assert MP4(book).tags["©nam"] == ["Neuer Titel"]


def test_unexpected_errors_are_logged(caplog):
    import sys

    from tv2m4b.gui.app import install_exception_logging

    old = sys.excepthook
    try:
        sys.excepthook = lambda *a: None
        install_exception_logging()
        try:
            raise ValueError("im Slot")
        except ValueError:
            sys.excepthook(*sys.exc_info())
        assert any("Unerwarteter Fehler" in r.message and r.exc_info for r in caplog.records)
    finally:
        sys.excepthook = old


def test_description_with_special_whitespace_is_not_dirty(qapp, book: Path, monkeypatch):
    """Rückmeldung zu 0.4.0: Das Textfeld gibt manche Zeichen anders zurück – das ist keine Änderung."""
    m = MP4(book)
    m.tags["ldes"] = ["Hat\u00a0Luther getroffen?\r\nZweite Zeile\u2028Dritte"]
    m.tags["©cmt"] = ["Sender:\u00a0ZDF\r\nThema"]
    m.save()
    before = book.read_bytes()
    asked = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: asked.append(a[2])))
    d = dialog(book)
    assert not d.is_dirty() and d.unsaved_summary() == [] and not d.save_btn.isEnabled()
    d.reject()
    assert asked == [] and book.read_bytes() == before
    # Eine echte Änderung wird weiterhin erkannt; danach ist wieder alles gespeichert
    d = dialog(book)
    d.field_edits["ldes"].setPlainText(d.field_edits["ldes"].toPlainText() + "\nNeu")
    assert "Beschreibung" in d.unsaved_summary() and "Kommentar" not in d.unsaved_summary()
    assert d.save() and not d.is_dirty()
    assert MP4(book).tags["©cmt"] == ["Sender:\u00a0ZDF\r\nThema"]  # unberührtes Feld bleibt bytegenau


def test_chapter_title_with_outer_space_is_not_dirty(qapp, book: Path):
    chapters = read_chapters(book).chapters
    f = book.with_name("rand.m4b")
    write_chapters(book, f, [Chapter(c.start, f" {c.title} ", c.image) for c in chapters])
    assert not dialog(f).is_dirty()


@pytest.mark.parametrize("delay", [0, 0.6])
def test_save_from_close_prompt_closes_dialog(qapp, book: Path, monkeypatch, delay):
    """„Speichern“ in der Rückfrage speichert und schließt – auch wenn die Fertig-Meldung eintrifft, während
    das Fortschrittsfenster selbst Ereignisse verarbeitet (hier in ``showEvent`` nachgestellt)."""
    import time

    from PySide6.QtWidgets import QProgressDialog

    from tv2m4b import editing
    from tv2m4b.gui import metadata_dialog

    asked, shown, real_save = [], [], editing.save

    class SlowShow(QProgressDialog):
        def showEvent(self, event):  # noqa: N802 – Qt-Methode
            shown.append(True)
            super().showEvent(event)
            end = time.monotonic() + 0.8
            while time.monotonic() < end:
                QApplication.processEvents()
                d.reject()  # ungeduldiger Klick auf „Schließen“ währenddessen fragt nicht erneut

    def slow_save(*a, **k):
        time.sleep(delay)
        real_save(*a, **k)

    def question(*a, **k):
        asked.append(a[2])
        return QMessageBox.StandardButton.Save

    monkeypatch.setattr(metadata_dialog, "QProgressDialog", SlowShow)
    monkeypatch.setattr(metadata_dialog.editing, "save", slow_save)
    monkeypatch.setattr(QMessageBox, "question", staticmethod(question))
    d = dialog(book)
    d.show()
    d.field_edits["ldes"].setPlainText("Neue Beschreibung")
    d.reject()
    assert len(asked) == 1 and not d.isVisible() and not d.is_dirty()
    assert bool(shown) == bool(delay)  # schnelles Speichern zeigt kein Fortschrittsfenster
    assert MP4(book).tags["ldes"] == ["Neue Beschreibung"]
