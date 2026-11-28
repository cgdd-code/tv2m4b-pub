"""Fensterbreite: Das Hauptfenster muss auf ein 13″-MacBook passen – auch mit „Größerer Text“.

MacBook Air 13″ (M4): Standard 1470 Punkt breit, „Größerer Text“ 1024 Punkt.
Bis Version 0.2.6 erzwang die einzeilige Buttonleiste im Archiv mindestens 1592 Punkt.
Geprüft wird die Mindestgröße, die Qt dem Fenster erlaubt (breiteste Zeile aller Reiter).
"""

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

MAX_MIN_WIDTH = 1000  # Spielraum zu 1024 (Fensterrahmen, etwas breitere Schrift unter anderen macOS-Versionen)


def test_main_window_fits_small_screen(tmp_path: Path, monkeypatch):
    QApplication.instance() or QApplication([])
    from tv2m4b.config import Settings
    from tv2m4b.gui import main_window

    monkeypatch.setattr(main_window.MainWindow, "_check_tools", lambda self: None)
    win = main_window.MainWindow(Settings(base=tmp_path))
    for i in range(win.tabs.count()):
        w = win.tabs.widget(i).minimumSizeHint().width()
        assert w < MAX_MIN_WIDTH, f"Reiter {win.tabs.tabText(i)}: Mindestbreite {w}"
    assert win.minimumSizeHint().width() < MAX_MIN_WIDTH
    win.close()


def test_archive_buttons_in_two_rows(tmp_path: Path):
    QApplication.instance() or QApplication([])
    from tv2m4b.config import Settings
    from tv2m4b.gui.archive_tab import ArchiveTab

    tab = ArchiveTab(Settings(base=tmp_path))
    texts = [b.text() for b in tab.findChildren(QPushButton)]
    assert "Album-Feld aktualisieren …" not in texts  # jetzt im Dialog/Kontextmenü/Einstellungen
    tab.resize(900, 500)
    tab.show()
    QApplication.processEvents()
    # zusammengehörige Knöpfe untereinander; WebDAV-Knöpfe sind seit 0.2.12 im eigenen Reiter
    assert tab.meta_btn.x() == tab.reveal_btn.x() and tab.cover_btn.x() == tab.cleanup_btn.x()
    assert len({b.y() for b in (tab.meta_btn, tab.cover_btn)}) == 1 and tab.reveal_btn.y() > tab.meta_btn.y()
    assert not hasattr(tab, "compare_btn") and not hasattr(tab, "upload_btn")
    tab.close()


def test_settings_apply_album_button_reaches_archive(tmp_path: Path, monkeypatch):
    QApplication.instance() or QApplication([])
    from tv2m4b.config import Settings
    from tv2m4b.gui import main_window

    monkeypatch.setattr(main_window.MainWindow, "_check_tools", lambda self: None)
    win = main_window.MainWindow(Settings(base=tmp_path))
    calls = []
    monkeypatch.setattr(win.archive_tab, "update_album_field", lambda **kw: calls.append(kw))
    st = win.settings_tab
    st.album_field.setCurrentIndex(st.album_field.findData("thema_titel"))
    st.apply_album_btn.click()
    assert calls == [{"selected_only": False, "mode": "thema_titel"}]
    assert win.tabs.currentWidget() is win.archive_tab
    win.close()
