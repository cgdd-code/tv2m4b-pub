"""Kein Bedienelement überdeckt ein anderes (seit 0.3.1) – Hauptfenster, Dialoge, Cover-Editor.

Geprüft wird bei normaler und bei knapper Fenstergröße (13″-MacBook), mit Stylesheet.
Anlass: Im Bilder-Dialog des Cover-Editors rutschte bei knapper Höhe der Regler
„links ↔ rechts“ ins Bild, weil Qt die Rasterfelder stauchte.
"""

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402

from layout_check import overlaps  # noqa: E402  (tests/ liegt im Suchpfad)


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    from tv2m4b.gui.theme import apply_theme

    apply_theme(app)
    yield app
    app.setStyleSheet("")


def _show(qapp, w, size):
    w.resize(*size)
    w.show()
    qapp.processEvents()
    return w


@pytest.mark.parametrize("size", [(1250, 850), (1000, 700)])
def test_main_window_pages(qapp, tmp_path: Path, monkeypatch, size):
    from tv2m4b.config import Settings
    from tv2m4b.gui import main_window

    monkeypatch.setattr(main_window.MainWindow, "_check_tools", lambda self: None)
    win = _show(qapp, main_window.MainWindow(Settings(base=tmp_path)), size)
    for i in range(win.tabs.count()):
        win.tabs.setCurrentIndex(i)
        qapp.processEvents()
        assert overlaps(win) == [], win.tabs.tabText(i)
    win.close()


def test_welcome_and_about(qapp, tmp_path: Path):
    from tv2m4b.config import Settings
    from tv2m4b.gui.about_dialog import AboutDialog
    from tv2m4b.gui.welcome_dialog import WelcomeDialog

    dlg = _show(qapp, WelcomeDialog(Settings(base=tmp_path), translocated=True, icloud=True), (640, 520))
    for i in range(3):
        dlg.go(i)
        qapp.processEvents()
        assert overlaps(dlg) == [], f"Schritt {i + 1}"
    dlg.close()
    about = _show(qapp, AboutDialog(None, Settings(base=tmp_path)), (680, 600))
    assert overlaps(about) == []
    about.close()


@pytest.mark.parametrize("height", [860, 600])
def test_cover_image_picker_all_layouts(qapp, height):
    """Bilder-Dialog: alle Raster – nichts überdeckt die Felder, auch bei knapper Höhe (dann Scrollen)."""
    from test_cover import content, jpeg

    from tv2m4b import cover
    from tv2m4b.gui.cover_editor import ImagePickerDialog

    c = content(chapters=[jpeg((i * 40, 0, 0)) for i in range(4)], frames=[jpeg((0, 90, 0))], frame_labels=["5:21"])
    for kind in cover.LAYOUTS:
        p = _show(qapp, ImagePickerDialog(c, "", cover.CoverStyle.from_dict({"layout": kind}), ["a", "b", "c", "d"]),
                  (1320, height))
        assert overlaps(p) == [], kind
        # seit 0.3.2: keine Regler mehr unter den Feldern; Ausschnitt-Rahmen neben dem Raster, nie darüber
        g = p.grid
        crop = g.crop.geometry().translated(g.crop.parentWidget().mapTo(g, g.crop.parentWidget().rect().topLeft()))
        host = g.grid_host.geometry()
        assert not crop.intersects(host), kind
        for slot in g.slots:  # Felder nie gestaucht
            assert slot.image.size() == slot.image.minimumSize(), (kind, slot.index)
        p.close()


def test_cover_editor_dialog(qapp, m4b_file: Path, tmp_path: Path):
    import shutil

    from mutagen.mp4 import MP4
    from test_cover import content

    from tv2m4b import cover
    from tv2m4b.gui.cover_editor import CoverEditorDialog

    f = tmp_path / "e.m4b"
    shutil.copy(m4b_file, f)
    m = MP4(f)
    if m.tags is None:
        m.add_tags()
    cover.write_package(m.tags, cover.build_package(content(), cover.CoverStyle(), seed=1))
    m.save()
    dlg = _show(qapp, CoverEditorDialog(f), (1500, 860))
    assert overlaps(dlg) == []
    dlg.close()
