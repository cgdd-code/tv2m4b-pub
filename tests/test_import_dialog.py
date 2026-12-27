"""Import-Dialog, Knopf/⌘O und Finder-Drop auf die Warteliste (seit 0.4.0)."""

import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox  # noqa: E402

from layout_check import overlaps  # noqa: E402
from tv2m4b import local_import as li  # noqa: E402
from tv2m4b.config import Settings  # noqa: E402
from tv2m4b.ffmpeg_tools import Track  # noqa: E402
from tv2m4b.gui import import_dialog, main_window  # noqa: E402
from tv2m4b.gui.import_dialog import C_AUDIO, C_NUM, ImportDialog  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def wait(qapp, cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def fake_collect(paths, report=None, cancel=None):
    """Erkennung echt, Prüfung mit ffprobe nachgestellt (Pfade müssen nicht existieren)."""
    out = li.identify([Path(p) for p in paths])
    for c in out:
        c.id, c.duration = f"local-{c.path.name}", 600.0
        c.audio_tracks = [Track(0, "aac", "eng"), Track(1, "aac", "ger", "Audiodeskription")]
        c.audio_track = 1
        if "kaputt" in c.path.name:
            c.error, c.id = "nicht lesbar", ""
    return out


SEASON = [Path("/v/Küste/Staffel 1") / n for n in ("1 Sturm.mkv", "2 Ebbe.mkv", "3 Flut.mkv", "4 kaputt.mkv")]
FILM = Path("/v/Filme/Ein Sommer.mkv")


@pytest.fixture
def dialog(qapp, monkeypatch):
    monkeypatch.setattr(li, "collect", fake_collect)

    def make(paths, **kw):
        dlg = ImportDialog(paths, **kw)
        dlg.show()
        assert wait(qapp, lambda: not dlg._busy)
        return dlg
    return make


def test_proposal_and_result(dialog):
    dlg = dialog(SEASON + [FILM], archived={"local-3 Flut.mkv"})
    assert [b.title for b in dlg.books] == ["Küste – Staffel 1", "Ein Sommer (Hörfassung)"]
    top = dlg.tree.topLevelItem(0)
    assert top.checkState(0) == Qt.CheckState.PartiallyChecked  # „Flut“ ist schon im Archiv → abgewählt
    assert dlg.tree.topLevelItem(2).text(0) == "Nicht verwendbar (1)"
    dlg.author.setText("Studio X")
    (t1, eps), (t2, film) = dlg.result_books()
    assert t1 == "Küste – Staffel 1" and [e.title for e in eps] == ["Sturm (Hörfassung) (S01/E01)",
                                                                    "Ebbe (Hörfassung) (S01/E02)"]
    assert {e.channel for e in eps} == {"Studio X"} and eps[0].audio_track == 1 and film[0].topic == ""
    # archivierte Folge doch noch anhaken
    top.child(2).setCheckState(0, Qt.CheckState.Checked)
    assert len(dlg.result_books()[0][1]) == 3
    dlg.per_season.setChecked(False)
    assert [t for t, _ in dlg.result_books()][0] == "Sturm (Hörfassung) (S01/E01)" and len(dlg.books) == 4
    dlg.reject()


def test_edit_reorder_and_track(qapp, dialog):
    dlg = dialog(SEASON[:3] + [FILM], queued={"local-3 Flut.mkv"})
    top = dlg.tree.topLevelItem(0)
    assert not top.child(2).flags() & Qt.ItemFlag.ItemIsEnabled and "Warteliste" in top.child(2).text(5)
    top.child(0).setText(0, "Orkan")
    dlg.tree.setCurrentItem(top.child(1))
    dlg.move_current(-1)
    assert [e.title for e in dlg.result_books()[0][1]] == ["Ebbe (Hörfassung) (S01/E02)", "Orkan (Hörfassung) (S01/E01)"]
    assert dlg.tree.currentItem().text(0) == "Ebbe" and not dlg.up_btn.isEnabled()
    # Tonspur wechseln: Zusatz „(Hörfassung)“ verschwindet, auch im Titel des Einzel-Hörbuchs
    film = dlg.tree.topLevelItem(1)
    box = dlg.tree.itemWidget(film.child(0), C_AUDIO)
    assert isinstance(box, QComboBox) and box.currentText() == "2: Deutsch – Audiodeskription"
    box.setCurrentIndex(0)
    assert dlg.result_books()[1][0] == "Ein Sommer" and dlg.result_books()[1][1][0].audio_track == 0
    # Serie ändern → Titel zieht mit; eigener Titel hat Vorrang und übersteht Neuaufbau
    dlg.tree.topLevelItem(0).setText(C_NUM, "Die Küste")
    assert wait(qapp, lambda: dlg.books[0].title == "Die Küste – Staffel 1")
    assert all(e.topic == "Die Küste" for e in dlg.result_books()[0][1])
    dlg.tree.topLevelItem(0).setText(0, "Mein Buch")
    qapp.processEvents()
    dlg.regroup()
    assert dlg.result_books()[0][0] == "Mein Buch"
    dlg.reject()


def test_add_more_files_and_close_while_busy(qapp, dialog, monkeypatch):
    dlg = dialog(SEASON[:1])
    dlg.add_paths(SEASON[:2])
    dlg.add_paths([FILM])  # während der Prüfung dazugelegt
    assert wait(qapp, lambda: not dlg._busy and len(dlg.candidates) == 3)
    assert [len(b.items) for b in dlg.books] == [2, 1]

    def slow(paths, report=None, cancel=None):
        assert cancel.wait(5)  # Schließen bricht die Prüfung ab
        return fake_collect(paths)

    monkeypatch.setattr(li, "collect", slow)
    dlg.add_paths(SEASON[2:3])
    assert not dlg.add_btn.isEnabled()
    dlg.reject()
    for _ in range(20):
        qapp.processEvents()
        time.sleep(0.01)
    assert len(dlg.candidates) == 3  # späte Rückmeldung ignoriert


@pytest.mark.parametrize("size", [(760, 520), (1000, 640)])
def test_layout_without_overlaps(qapp, dialog, size):
    dlg = dialog(SEASON + [FILM])
    dlg.resize(*size)
    qapp.processEvents()
    assert overlaps(dlg) == [] and dlg.minimumSizeHint().width() < 1000
    dlg.reject()


@pytest.fixture
def window(qapp, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(main_window.MainWindow, "_check_tools", lambda self: None)
    monkeypatch.setattr(li, "collect", fake_collect)
    win = main_window.MainWindow(Settings(base=tmp_path))
    win.show()
    win.tabs.setCurrentWidget(win.queue_tab)
    qapp.processEvents()
    yield win
    win.close()


def drop_files(target, paths) -> QDropEvent:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    args = (Qt.DropAction.MoveAction | Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier)
    enter = QDragEnterEvent(QPoint(20, 20), *args)
    QApplication.sendEvent(target, enter)
    assert enter.isAccepted()
    ev = QDropEvent(QPointF(20, 20), *args)
    QApplication.sendEvent(target, ev)
    return ev


def test_finder_drop_button_and_shortcut(qapp, window, monkeypatch):
    calls = []

    class Fake:
        def __init__(self, paths, queued, archived, parent):
            calls.append(paths)

        def exec(self):
            return 1

        def result_books(self):
            (title, items), = li.group(fake_collect(SEASON[:2]))
            return [(title, [c.to_episode() for c in items])]

        def deleteLater(self):
            pass

    monkeypatch.setattr(main_window, "ImportDialog", Fake)
    ev = drop_files(window.queue_tab.tree.viewport(), SEASON[:2])
    assert ev.dropAction() == Qt.DropAction.CopyAction  # nie „verschoben“ – sonst räumte der Finder auf
    assert wait(qapp, lambda: calls == [SEASON[:2]])
    assert [g.title for g in window.store.groups] == ["Küste – Staffel 1"]
    # derselbe Import noch einmal (Knopf): wartende Dateien werden übersprungen
    window.queue_tab.import_btn.click()
    window.import_action.trigger()
    assert calls[1:] == [[], []] and len(window.store.groups) == 1
    assert window.import_action.shortcut().toString() == "Ctrl+O"


def test_foreign_text_drop_moves_nothing(qapp, window):
    """Text aus einem anderen Programm darf nicht als Verschieben der aktuellen Zeile gelten."""
    from tv2m4b.models import Episode

    for i in range(2):
        window.store.add_group(f"G{i}", [Episode(f"e{i}", "ZDF", "T", f"Titel {i}")])
    tab = window.queue_tab
    tab.refresh()
    tab.tree.setCurrentItem(tab.tree.topLevelItem(0))
    moved = []
    tab.tree.drop_requested.connect(lambda *a: moved.append(a))
    mime = QMimeData()
    mime.setText("hallo")
    ev = QDropEvent(QPointF(20, 20), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(tab.tree.viewport(), ev)
    qapp.processEvents()
    assert moved == [] and [g.title for g in window.store.groups] == ["G0", "G1"]
    assert import_dialog.dropped_paths(mime) == []
