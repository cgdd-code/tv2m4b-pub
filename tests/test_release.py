"""Freigaben (Statusdatei), Haken im Archiv und Reiter „WebDAV“ (seit 0.2.12)."""

import json
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tv2m4b.config import Settings  # noqa: E402
from tv2m4b.release_state import STATUS_FILE, ReleaseStore  # noqa: E402
from tv2m4b.webdav import RemoteFile  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    s = Settings(base=tmp_path)
    s.ensure_dirs()
    for i, name in enumerate(("a.m4b", "b.m4b", "c.m4b")):
        f = s.archive_path / name
        f.write_bytes(b"x" * (100 + i))
        os.utime(f, (1_700_000_000 + i, 1_700_000_000 + i))
    return s


# -- Statusdatei -------------------------------------------------------------

def test_store_roundtrip_unknown_fields_and_prune(tmp_path: Path):
    st = ReleaseStore(tmp_path)
    assert st.released("webdav") == set() and not st.path.exists()
    assert st.set_released(["a.m4b", "b.m4b"], "webdav", True) == 2
    assert st.set_released(["a.m4b"], "webdav", True) == 0  # schon freigegeben → keine Änderung
    st.set_released(["b.m4b"], "abs", True)
    data = json.loads((tmp_path / STATUS_FILE).read_text())
    assert data["version"] == 1 and data["files"]["a.m4b"]["webdav"]["released"] is True
    assert data["files"]["a.m4b"]["webdav"]["at"]
    # unbekannte Felder (spätere Versionen) bleiben erhalten
    data["files"]["a.m4b"]["abs"] = {"released": False, "item_id": "xyz"}
    (tmp_path / STATUS_FILE).write_text(json.dumps(data))
    st2 = ReleaseStore(tmp_path)
    st2.set_released(["c.m4b"], "webdav", True)
    assert json.loads((tmp_path / STATUS_FILE).read_text())["files"]["a.m4b"]["abs"]["item_id"] == "xyz"
    assert st2.released("webdav") == {"a.m4b", "b.m4b", "c.m4b"} and st2.released("abs") == {"b.m4b"}
    assert st2.prune({"a.m4b"}) == 2 and ReleaseStore(tmp_path).released("webdav") == {"a.m4b"}
    with pytest.raises(ValueError):
        st2.set_released(["a.m4b"], "ftp", True)


def test_store_broken_file_is_set_aside(tmp_path: Path):
    (tmp_path / STATUS_FILE).write_text("{kaputt")
    st = ReleaseStore(tmp_path)
    assert st.released("webdav") == set()
    assert (tmp_path / (STATUS_FILE + ".defekt")).read_text() == "{kaputt"
    st.set_released(["a.m4b"], "webdav", True)
    assert ReleaseStore(tmp_path).is_released("a.m4b", "webdav")


# -- Archiv -----------------------------------------------------------------

def _row(tab, name: str) -> int:
    from tv2m4b.gui.archive_tab import C_NAME

    return next(r for r in range(tab.table.rowCount()) if Path(tab.table.item(r, C_NAME).data(256)).name == name)


def test_archive_release_columns_and_both(qapp, settings: Settings):
    from tv2m4b.gui.archive_tab import C_ABS, C_BOTH, C_WEBDAV, ArchiveTab
    from tv2m4b.gui.widgets import CheckBoxDelegate

    tab = ArchiveTab(settings)
    signals = []
    tab.releases_changed.connect(lambda: signals.append(1))
    assert tab.table.columnCount() == 7
    assert [tab.table.horizontalHeaderItem(c).text() for c in (C_WEBDAV, C_ABS, C_BOTH)] == ["WebDAV", "ABS", "Beide"]
    assert all(isinstance(tab.table.itemDelegateForColumn(c), CheckBoxDelegate) for c in (C_WEBDAV, C_ABS, C_BOTH))
    r = _row(tab, "a.m4b")
    # WebDAV anhaken → Beide halb
    tab.table.item(r, C_WEBDAV).setCheckState(Qt.CheckState.Checked)
    store = ReleaseStore(settings.archive_path)
    assert store.is_released("a.m4b", "webdav") and not store.is_released("a.m4b", "abs")
    assert tab.table.item(r, C_BOTH).checkState() == Qt.CheckState.PartiallyChecked and signals
    # Klick auf halb gefülltes „Beide“ (Delegate: teilweise → an) → beide frei
    CheckBoxDelegate.toggle(tab.table.model(), tab.table.model().index(r, C_BOTH))
    r = _row(tab, "a.m4b")
    assert tab.table.item(r, C_ABS).checkState() == Qt.CheckState.Checked
    assert tab.table.item(r, C_BOTH).checkState() == Qt.CheckState.Checked
    assert ReleaseStore(settings.archive_path).released("abs") == {"a.m4b"}
    # „Beide“ aus → keins
    tab.table.item(r, C_BOTH).setCheckState(Qt.CheckState.Unchecked)
    store = ReleaseStore(settings.archive_path)
    assert not store.released("webdav") and not store.released("abs")
    assert tab.table.item(_row(tab, "a.m4b"), C_WEBDAV).checkState() == Qt.CheckState.Unchecked
    # Neuaufbau liest den Stand aus der Statusdatei
    ReleaseStore(settings.archive_path).set_released(["b.m4b"], "abs", True)
    tab.refresh()
    assert tab.table.item(_row(tab, "b.m4b"), C_BOTH).checkState() == Qt.CheckState.PartiallyChecked


def test_archive_context_menu_releases_selection(qapp, settings: Settings):
    from tv2m4b.gui.archive_tab import ArchiveTab

    tab = ArchiveTab(settings)
    tab.table.selectAll()
    pos = tab.table.visualItemRect(tab.table.item(0, 0)).center()
    menu = tab.build_context_menu(pos)
    sub = {a.text(): a.menu() for a in menu.actions() if a.menu()}
    assert set(sub) == {"Freigeben (3)", "Freigabe zurücknehmen (3)"}
    acts = {a.text(): a for a in sub["Freigeben (3)"].actions()}
    assert set(acts) == {"für WebDAV", "für Audiobookshelf", "für beide"}
    acts["für beide"].trigger()
    store = ReleaseStore(settings.archive_path)
    assert store.released("webdav") == store.released("abs") == {"a.m4b", "b.m4b", "c.m4b"}
    {a.text(): a for a in sub["Freigabe zurücknehmen (3)"].actions()}["für Audiobookshelf"].trigger()
    store = ReleaseStore(settings.archive_path)
    assert store.released("abs") == set() and len(store.released("webdav")) == 3


# -- Reiter WebDAV ------------------------------------------------------------

def test_webdav_tab_states_and_uploads_only_released(qapp, settings: Settings, monkeypatch):
    from tv2m4b.gui import webdav_tab
    from tv2m4b.gui.webdav_tab import C_NAME, C_RELEASE, C_STATE, WebDavTab

    tab = WebDavTab(settings)
    assert "Noch keine Hörbücher" in tab.release_hint.text()
    rows = {tab.table.item(r, C_NAME).text(): r for r in range(tab.table.rowCount())}
    assert set(rows) == {"a.m4b", "b.m4b", "c.m4b"}
    assert tab.table.item(rows["a.m4b"], C_STATE).text() == "nicht freigegeben"
    # Haken im Reiter → Statusdatei
    emitted = []
    tab.releases_changed.connect(lambda: emitted.append(1))
    tab.table.item(rows["a.m4b"], C_RELEASE).setCheckState(Qt.CheckState.Checked)
    assert ReleaseStore(settings.archive_path).released("webdav") == {"a.m4b"} and emitted
    ReleaseStore(settings.archive_path).set_released(["b.m4b"], "webdav", True)
    # Abgleich: a fehlt, b aktuell, c nur Server-seitig vorhanden (nicht freigegeben), x nur auf dem Server
    a, b, c = (settings.archive_path / n for n in ("a.m4b", "b.m4b", "c.m4b"))
    remote = {"b.m4b": RemoteFile(b.stat().st_size, b.stat().st_mtime + 10),
              "c.m4b": RemoteFile(c.stat().st_size, c.stat().st_mtime + 10),
              "x.m4b": RemoteFile(5, 0)}
    tab._on_remote(remote)
    states = {tab.table.item(r, C_NAME).text(): tab.table.item(r, C_STATE).text() for r in range(tab.table.rowCount())}
    assert states == {"a.m4b": "neu – wird hochgeladen", "b.m4b": "✓ aktuell",
                      "c.m4b": "auf dem Server (nicht freigegeben)", "x.m4b": "nur auf dem Server"}
    assert [f.name for f in tab.pending()] == ["a.m4b"]
    assert "1 hochzuladen" in tab.summary.text()
    # Hochladen: nur das freigegebene, fehlende „a“
    uploaded = []

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def ensure_dir(self):
            pass

        def list_files(self):
            return dict(remote, **{n: RemoteFile((settings.archive_path / n).stat().st_size, 2e9)
                                   for n in uploaded})

        def upload(self, f, cancel, progress):
            uploaded.append(f.name)
            progress(1.0)

    monkeypatch.setattr(webdav_tab, "WebDavClient", FakeClient)
    monkeypatch.setattr(webdav_tab, "get_password", lambda s: "pw")
    monkeypatch.setattr(webdav_tab.QMessageBox, "information", staticmethod(lambda *a, **k: None))
    settings.webdav_user = "nutzer"
    tab.update_settings(settings)
    done = []
    tab.status.connect(done.append)
    tab.upload()
    import time

    for _ in range(200):
        qapp.processEvents()
        if any("hochgeladen" in m for m in done):
            break
        time.sleep(0.01)
    assert uploaded == ["a.m4b"]
    assert tab.table.item(next(r for r in range(tab.table.rowCount())
                               if tab.table.item(r, C_NAME).text() == "a.m4b"), C_STATE).text() == "✓ aktuell"


def test_webdav_upload_without_releases_does_nothing(qapp, settings: Settings, monkeypatch):
    from tv2m4b.gui import webdav_tab

    shown = []
    monkeypatch.setattr(webdav_tab.QMessageBox, "information", staticmethod(lambda *a, **k: shown.append(a[2])))
    monkeypatch.setattr(webdav_tab, "WebDavClient", lambda *a, **k: pytest.fail("darf nicht verbinden"))
    settings.webdav_user = "nutzer"
    tab = webdav_tab.WebDavTab(settings)
    tab.upload()
    assert shown and "keine Hörbücher für WebDAV freigegeben" in shown[0]


def test_settings_from_webdav_tab_reach_settings_tab(qapp, settings: Settings, monkeypatch):
    """„Verbindung speichern“ im WebDAV-Reiter darf von „Einstellungen speichern“ nicht überschrieben werden."""
    from tv2m4b.gui import webdav_tab
    from tv2m4b.gui.main_window import MainWindow

    monkeypatch.setattr(webdav_tab.QMessageBox, "information", staticmethod(lambda *a, **k: None))
    settings.webdav_use_keyring = False
    win = MainWindow(settings)
    tabs = [win.tabs.tabText(i) for i in range(win.tabs.count())]
    assert tabs.index("WebDAV") == tabs.index("Archiv") + 1
    assert not hasattr(win.settings_tab, "dav_url")  # WebDAV nicht mehr in den Einstellungen
    win.webdav_tab.dav_url.setText("https://dav.example/dav")
    win.webdav_tab.dav_user.setText("ich")
    win.webdav_tab.save()
    assert win.settings.webdav_url == "https://dav.example/dav"
    assert win.settings_tab._collect().webdav_url == "https://dav.example/dav"
    win.close()
