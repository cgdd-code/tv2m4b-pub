"""Regression: Absturz (EXC_BAD_ACCESS in QObject::event) bei Hintergrundaufgaben der GUI.

In 0.1.0 wurde das Signal-Objekt einer Hintergrundaufgabe gelöscht, während
seine Ergebnis-Meldung noch in der Qt-Warteschlange lag (z. B. beim
WebDAV-Verbindungstest). Diese Tests laufen ohne Bildschirm (offscreen).
"""

import gc
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QCoreApplication, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _wait(qapp, cond, timeout=15.0):
    end = time.monotonic() + timeout
    while not cond() and time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.01)


def test_many_background_tasks_without_references(qapp):
    from tv2m4b.gui.widgets import run_in_background

    results = []
    for _ in range(300):
        run_in_background(lambda report: (report(0.5, "x"), time.sleep(0.002), "ok")[2], results.append,
                          results.append)
    gc.collect()
    _wait(qapp, lambda: len(results) == 300)
    assert results == ["ok"] * 300


def test_webdav_test_button_unreachable_server(qapp, tmp_path, monkeypatch):
    """Der WebDAV-Testknopf mit nicht erreichbarem Server zeigt eine Meldung statt abzustürzen."""
    from tv2m4b.config import Settings
    from tv2m4b.gui import webdav_tab

    shown = []
    monkeypatch.setattr(webdav_tab.QMessageBox, "warning", staticmethod(lambda *a, **k: shown.append(("warn", a[2]))))
    monkeypatch.setattr(webdav_tab.QMessageBox, "information", staticmethod(lambda *a, **k: shown.append(("info", a[2]))))
    s = Settings(base=tmp_path)
    s.webdav_use_keyring = False
    tab = webdav_tab.WebDavTab(s)  # seit 0.2.12 eigener Reiter
    tab.dav_url.setText("http://127.0.0.1:9/dav")  # Port 9 (discard): Verbindung wird abgelehnt
    tab.dav_user.setText("nutzer")
    tab.dav_pw.setText("geheim")
    tab._test_webdav()
    gc.collect()
    _wait(qapp, lambda: bool(shown))
    assert shown and shown[0][0] == "warn" and "nicht erreichbar" in shown[0][1]


def test_search_table_survives_known_ids_refresh(qapp):
    """Regression: Absturz in QSortFilterProxyModel::mapToSource beim Tab-Wechsel.

    Ablauf wie beim Benutzer: Ergebnisse sortiert, Zeile gewählt, ✓-Markierung
    aktualisiert (nach „➜ Warteliste“/Archiv), danach Zugriff auf den aktuellen
    Eintrag (passiert bei focusIn).
    """
    from PySide6.QtCore import Qt

    from tv2m4b.config import Settings
    from tv2m4b.gui.search_tab import SearchTab
    from tv2m4b.models import Episode

    known: set[str] = set()
    tab = SearchTab(Settings(), lambda: known)
    tab._all = [Episode(id=str(i), channel="ARD", topic="T", title=f"Folge {i}", duration=60, timestamp=i)
                for i in range(100)]
    tab._apply_view()
    for r in range(20):
        tab.table.sortByColumn(3 + r % 2, Qt.SortOrder.AscendingOrder)
        tab.table.selectRow(80 - r)
        known.update(str(i) for i in range(r * 3))
        tab.refresh_known()
        idx = tab.table.currentIndex()
        assert tab.proxy.flags(idx)
        assert tab.proxy.mapToSource(idx).row() >= 0
    # ✓-Markierung kommt in der Anzeige an
    src = tab.model.index(0, 0)
    assert "✓" in tab.model.data(src) or tab.model.episodes[0].id not in known
