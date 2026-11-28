"""Ausschnitt-Rahmen (``gui/crop_frame.py``, seit 0.3.2): Geometrie wie im Cover, Maus und Tastatur."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tv2m4b import cover  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def frame(qapp, w=1600, h=900, mode="cell", aspect=3.0, zmax=2.5):
    from tv2m4b.gui.crop_frame import CropFrame

    f = CropFrame(side=300)
    f.resize(300, 300)
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(0x336699)
    f.set_image(img, mode, aspect, zmax)
    f.show()
    qapp.processEvents()
    return f


def test_cell_box_matches_cover_crop(qapp):
    """Rasterfeld: Rahmen = genau der Ausschnitt, den cover.crop_cell verwendet."""
    f = frame(qapp, aspect=426 / 140)
    for fx, fy, zoom in ((0.5, 0.5, 1.0), (0.0, 1.0, 2.0), (0.3, 0.8, 2.5)):
        f.set_values(fx, fy, zoom)
        bw, bh = cover._crop_box(1600, 900, 426, 140, zoom)
        b = f.box()
        assert b.width() == pytest.approx(bw) and b.height() == pytest.approx(bh)
        assert b.left() == pytest.approx((1600 - bw) * fx) and b.top() == pytest.approx((900 - bh) * fy)
    f.set_values(0.5, 0.5, 1.0)
    assert f.room() == (False, True)  # breiter Streifen bei 100 %: nur senkrecht


def test_single_box_matches_compose_single(qapp):
    """Einzelbild: Quadrat (bei 100 % größer als das Bild, mittig), verschiebbar sobald das Bild größer ist."""
    f = frame(qapp, mode="single", zmax=cover.SINGLE_ZOOM_MAX)
    f.set_values(0.5, 0.5, 1.0)
    b = f.box()
    assert b.width() == pytest.approx(1600) and b.top() == pytest.approx((900 - 1600) / 2)
    assert f.room() == (False, False)
    f.set_values(0.0, 0.5, 2.0)  # Seite 800 < Bildbreite → links bündig, senkrecht mittig
    b = f.box()
    assert b.width() == pytest.approx(800) and b.left() == pytest.approx(0) and b.top() == pytest.approx(50)
    assert f.room() == (True, True)


def test_drag_corner_wheel_keys(qapp):
    f = frame(qapp, aspect=1.0)
    seen = []
    f.changed.connect(lambda *v: seen.append(v))
    f.set_values(0.5, 0.5, 2.0)
    assert not seen  # set_values meldet nichts
    # Rahmen nach links ziehen
    r = f._to_widget(f.box())
    start = r.center().toPoint()
    QTest.mousePress(f, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(f, start - QPoint(400, 0))
    QTest.mouseRelease(f, Qt.MouseButton.LeftButton, pos=start - QPoint(400, 0))
    assert f.fx == pytest.approx(0.0) and seen  # am linken Rand angekommen, nicht darüber hinaus
    # Ecke unten rechts nach außen ziehen → größerer Ausschnitt = kleinerer Zoom
    r = f._to_widget(f.box())
    corner = r.bottomRight().toPoint()
    QTest.mousePress(f, Qt.MouseButton.LeftButton, pos=corner)
    QTest.mouseMove(f, corner + QPoint(30, 30))
    QTest.mouseRelease(f, Qt.MouseButton.LeftButton, pos=corner + QPoint(30, 30))
    assert 1.0 <= f.zoom < 2.0
    # Tastatur
    f.set_values(0.5, 0.5, 2.0)
    QTest.keyClick(f, Qt.Key.Key_Right)
    assert f.fx == pytest.approx(0.52)
    QTest.keyClick(f, Qt.Key.Key_Plus)
    assert f.zoom == pytest.approx(2.2)
    QTest.keyClick(f, Qt.Key.Key_0)
    assert f.values() == (0.5, 0.5, 1.0)
    # Klick neben den Rahmen setzt ihn dorthin
    f.set_values(0.5, 0.5, 2.0)
    target = f._to_widget(f._canvas()).topLeft().toPoint() + QPoint(5, 5)
    QTest.mousePress(f, Qt.MouseButton.LeftButton, pos=target)
    QTest.mouseRelease(f, Qt.MouseButton.LeftButton, pos=target)
    assert f.fx == pytest.approx(0.0) and f.fy == pytest.approx(0.0)
    f.close()


def test_no_image_is_disabled(qapp):
    from tv2m4b.gui.crop_frame import CropFrame

    f = CropFrame()
    f.set_image(None)
    assert not f.isEnabled() and f.room() == (False, False)
    f.zoom_by(2)  # ohne Bild: nichts passiert
    assert f.zoom == 1.0
