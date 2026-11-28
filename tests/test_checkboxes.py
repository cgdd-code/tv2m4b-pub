"""Selbst gezeichnete Häkchen (CheckBoxDelegate) in Suche, Warteliste und Serien-Dialog.

Regression zu „Kästchen nur in der ersten Zeile“ (macOS 27): Jede Zeile muss
ein sichtbares Kästchen haben, Klicks darauf müssen umschalten.
"""

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem  # noqa: E402

from tv2m4b.config import Settings  # noqa: E402
from tv2m4b.gui.widgets import CheckBoxDelegate  # noqa: E402
from tv2m4b.models import Episode  # noqa: E402
from tv2m4b.pipeline import QueueStore  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def eps(n):
    return [Episode(id=f"id{i}", channel="ARD", topic="Serie", title=f"Serie: Folge {i}"
                    + (" (Audiodeskription)" if i == 2 else ""), duration=600, timestamp=1000 + i) for i in range(n)]


def _option(view, index) -> QStyleOptionViewItem:
    opt = QStyleOptionViewItem()
    opt.initFrom(view.viewport())
    opt.rect = view.visualRect(index)
    opt.fontMetrics = view.fontMetrics()
    return opt


def _box_visible(image, rect, dpr) -> bool:
    """Gibt es im Kästchen Pixel, die sich deutlich vom Zeilenhintergrund rechts daneben abheben?"""
    def px(x, y):
        return QColor(image.pixel(int(x * dpr), int(y * dpr)))
    bg = px(rect.right() + 3, rect.center().y()).lightness()
    # linke Kante (Rand) und Mitte (Füllung) abtasten
    samples = [px(rect.left(), rect.center().y()), px(rect.left() + 1, rect.center().y()),
               px(rect.center().x(), rect.center().y()), px(rect.center().x(), rect.top())]
    return max(abs(c.lightness() - bg) for c in samples) >= 50


def test_search_every_row_has_visible_box_and_click_toggles(qapp):
    from tv2m4b.gui.search_tab import SearchTab

    tab = SearchTab(Settings(), lambda: set())
    items = eps(6)
    tab.model.set_episodes(items)
    tab.model.set_checked([items[1], items[4]], True)
    tab.table.setMinimumHeight(400)
    tab.resize(900, 700)
    tab.show()
    qapp.processEvents()
    tab.table.selectRow(3)  # markierte Zeile muss ihr Kästchen ebenfalls zeigen
    qapp.processEvents()
    delegate = tab.table.itemDelegateForColumn(0)
    assert isinstance(delegate, CheckBoxDelegate)
    img = tab.table.viewport().grab().toImage()
    dpr = img.devicePixelRatio()
    for row in range(6):
        idx = tab.proxy.index(row, 0)
        box = CheckBoxDelegate.box_rect(_option(tab.table, idx))
        assert _box_visible(img, box, dpr), f"Zeile {row}: kein sichtbares Kästchen"

    # Klick (Loslassen) auf das Kästchen der letzten Zeile hakt an, zweiter Klick ab
    idx = tab.proxy.index(5, 0)
    opt = _option(tab.table, idx)
    centre = QPointF(CheckBoxDelegate.box_rect(opt).center())
    ep_id = tab.model.episodes[tab.proxy.mapToSource(idx).row()].id
    for expected in (True, False):
        ev = QMouseEvent(QEvent.Type.MouseButtonRelease, centre, centre, Qt.MouseButton.LeftButton,
                         Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
        assert delegate.editorEvent(ev, tab.proxy, opt, idx)
        assert (ep_id in tab.model.checked) is expected
    # Klick neben das Kästchen (in den Text) schaltet nicht um
    far = QPointF(opt.rect.right() - 2, opt.rect.center().y())
    ev = QMouseEvent(QEvent.Type.MouseButtonRelease, far, far, Qt.MouseButton.LeftButton,
                     Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    assert not delegate.editorEvent(ev, tab.proxy, opt, idx)
    tab.close()


def test_queue_every_row_has_box_and_group_toggle(qapp, tmp_path: Path):
    from tv2m4b.gui.queue_tab import QueueTab

    st = QueueStore(tmp_path)
    e = eps(5)
    st.add_group("A", e[:3])
    st.add_group("B", e[3:])
    tab = QueueTab(st)
    tab.set_checked([st.groups[0].jobs[1].job_id], True)  # A teilweise angehakt
    tab.resize(900, 400)
    tab.show()
    qapp.processEvents()
    delegate = tab.tree.itemDelegateForColumn(0)
    assert isinstance(delegate, CheckBoxDelegate)
    img = tab.tree.viewport().grab().toImage()
    dpr = img.devicePixelRatio()
    items = []
    for i in range(tab.tree.topLevelItemCount()):
        g = tab.tree.topLevelItem(i)
        items += [g] + [g.child(k) for k in range(g.childCount())]
    assert len(items) == 7
    for it in items:
        idx = tab.tree.indexFromItem(it, 0)
        box = CheckBoxDelegate.box_rect(_option(tab.tree, idx))
        assert _box_visible(img, box, dpr), f"{it.text(0)}: kein sichtbares Kästchen"

    # Teilweise angehaktes Hörbuch per Kästchen anhaken → alle Folgen angehakt
    g = tab.tree.topLevelItem(0)
    assert g.checkState(0) == Qt.CheckState.PartiallyChecked
    idx = tab.tree.indexFromItem(g, 0)
    assert CheckBoxDelegate.toggle(tab.tree.model(), idx)
    assert len(tab._checked) == 3
    tab.close()


def test_draw_box_states_and_dark_palette(qapp):
    """Alle drei Zustände sind zeichenbar – auch mit dunkler Palette sichtbar."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QPainter, QPalette
    from PySide6.QtWidgets import QStyle

    pal = QPalette()
    for role, col in ((QPalette.ColorRole.Base, QColor(30, 30, 30)), (QPalette.ColorRole.Text, QColor(230, 230, 230)),
                      (QPalette.ColorRole.Highlight, QColor(10, 100, 255)),
                      (QPalette.ColorRole.HighlightedText, QColor(255, 255, 255))):
        pal.setColor(role, col)
    opt = QStyleOptionViewItem()
    opt.palette = pal
    opt.state = QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Active
    for state in (Qt.CheckState.Unchecked, Qt.CheckState.PartiallyChecked, Qt.CheckState.Checked):
        img = QImage(24, 24, QImage.Format.Format_ARGB32)
        img.fill(QColor(30, 30, 30))
        p = QPainter(img)
        CheckBoxDelegate.draw_box(p, QRectF(2, 2, 18, 18), state, opt)
        p.end()
        # Rand links (leer) bzw. Füllung (an/teilweise) hebt sich vom dunklen Grund ab
        assert max(QColor(img.pixel(x, 11)).lightness() for x in range(2, 6)) > 90, state
