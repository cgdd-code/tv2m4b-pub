"""Gestaltung (theme.py, seit 0.3.0): Symbole, Kontrast, Seitenleiste, Leerzustände, Einstellungen.

Läuft ohne Bildschirm (offscreen) und **mit** eingeschaltetem Stylesheet wie in der App.
"""

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSize  # noqa: E402
from PySide6.QtGui import QColor, QIcon  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    from tv2m4b.gui.theme import apply_theme

    apply_theme(app)
    yield app
    app.setStyleSheet("")  # andere Testmodule ohne Stylesheet laufen lassen


def _window(tmp_path: Path, monkeypatch):
    from tv2m4b.config import Settings
    from tv2m4b.gui import main_window

    monkeypatch.setattr(main_window.MainWindow, "_check_tools", lambda self: None)
    return main_window.MainWindow(Settings(base=tmp_path))


def _luminance(c: QColor) -> float:
    def ch(v: float) -> float:
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * ch(c.redF()) + 0.7152 * ch(c.greenF()) + 0.0722 * ch(c.blueF())


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(QColor(a)), _luminance(QColor(b))), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@pytest.mark.parametrize("dark", [False, True])
def test_text_contrast_wcag_aa(dark):
    """Haupt- und Nebentext erreichen auf Fenster und Karten mindestens 4,5 : 1 (WCAG AA)."""
    from tv2m4b.gui.theme import DARK, LIGHT

    t = DARK if dark else LIGHT
    for bg in (t.window, t.surface, t.sidebar):
        assert contrast(t.text, bg) >= 7
        assert contrast(t.text_secondary, bg) >= 4.5, bg
    for tone, bg in ((t.danger, t.window), (t.success, t.window), (t.warning, t.window)):
        assert contrast(tone, bg) >= 3, tone  # farbige Kennzeichen (zusätzlich mit Form, siehe status_html)
    for tone_bg in (t.info_bg, t.warning_bg, t.danger_bg, t.success_bg):
        assert contrast(t.text, tone_bg) >= 7  # Text in Hinweis-Bändern


def test_all_icons_render(qapp):
    """Jedes Symbol zeichnet sichtbare Pixel – normal, gesperrt und markiert."""
    from tv2m4b.gui.theme import ICON_NAMES, icon

    for name in ICON_NAMES:
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Disabled, QIcon.Mode.Selected):
            img = icon(name).pixmap(QSize(24, 24), mode).toImage()
            assert not img.isNull()
            opaque = sum(img.pixelColor(x, y).alpha() > 40 for x in range(img.width()) for y in range(img.height()))
            assert opaque > 20, f"Symbol {name} ({mode}) ist leer"
    with pytest.raises(KeyError):
        icon("gibt-es-nicht")


def test_navigation_like_tabwidget(qapp, tmp_path, monkeypatch):
    """Seitenleiste: Reihenfolge, Abschnitte, ⌘1…⌘6 und Wechsel per Code."""
    win = _window(tmp_path, monkeypatch)
    tabs = win.tabs
    assert [tabs.tabText(i) for i in range(tabs.count())] == [
        "Suche", "Warteliste", "Archiv", "WebDAV", "Audiobookshelf", "Einstellungen"]
    assert tabs.currentWidget() is win.search_tab
    # Abschnittsüberschriften sind nicht anwählbar
    headers = [tabs.sidebar.item(r) for r in range(tabs.sidebar.count()) if not tabs.sidebar.item(r).flags()]
    assert [h.text() for h in headers] == ["HÖRBÜCHER ERSTELLEN", "VERÖFFENTLICHEN", "PROGRAMM"]
    tabs.setCurrentWidget(win.abs_tab)
    assert tabs.currentIndex() == 4 and tabs.stack.currentWidget().isAncestorOf(win.abs_tab)
    # Klick in die Seitenleiste wechselt die Seite
    tabs.sidebar.setCurrentRow(tabs._rows[1])
    assert tabs.currentWidget() is win.queue_tab
    # Menü „Darstellung“ mit ⌘1 … ⌘6
    view = next(a.menu() for a in win.menuBar().actions() if a.text() == "Darstellung")
    keys = [a.shortcut().toString() for a in view.actions()]
    assert keys == [f"Ctrl+{i}" for i in range(1, 7)]
    view.actions()[5].trigger()
    assert tabs.currentWidget() is win.settings_tab
    win.close()


def test_queue_badge(qapp, tmp_path, monkeypatch):
    """Zähler neben „Warteliste“: offene Hörbücher, rot und mit Fehlerzahl bei Fehlern."""
    from tv2m4b.models import Episode, EpisodeState

    win = _window(tmp_path, monkeypatch)
    assert win.tabs.badge(win.queue_tab) == ""
    eps = [Episode(id=str(i), channel="ARD", topic="T", title=f"Folge {i}", duration=60) for i in range(3)]
    win._add_to_queue(eps, False, "")
    assert win.tabs.badge(win.queue_tab) == "3"
    win.store.groups[0].jobs[0].state = EpisodeState.FAILED
    win.queue_tab.refresh()
    assert win.tabs.badge(win.queue_tab) == "1"
    assert "Fehlern" in win.tabs.sidebar.item(win.tabs._rows[1]).toolTip()
    win.close()


def test_empty_states(qapp, tmp_path, monkeypatch):
    """Leere Listen erklären, was zu tun ist; mit Inhalt verschwindet der Hinweis."""
    from tv2m4b.models import Episode

    win = _window(tmp_path, monkeypatch)
    win.resize(1200, 800)
    win.show()
    qapp.processEvents()
    for tab in (win.search_tab, win.queue_tab, win.archive_tab, win.webdav_tab, win.abs_tab):
        win.tabs.setCurrentWidget(tab)
        qapp.processEvents()
        assert tab.empty.isVisible(), tab
    win.tabs.setCurrentWidget(win.queue_tab)
    win._add_to_queue([Episode(id="1", channel="ARD", topic="T", title="Folge", duration=60)], False, "")
    qapp.processEvents()
    assert not win.queue_tab.empty.isVisible()
    # Suche ohne Treffer: anderer Text
    win.search_tab._all = []
    win.search_tab._apply_view()
    assert win.search_tab.empty.title.text() == "Keine Treffer"
    win.close()


def test_empty_state_is_never_cut_off(qapp, tmp_path, monkeypatch):
    """Niedrige Liste (z. B. „Einzelne Sender“ aufgeklappt): kompakter statt abgeschnitten."""
    win = _window(tmp_path, monkeypatch)
    win.resize(1100, 800)
    win.show()
    table, empty = win.search_tab.table, win.search_tab.empty
    seen = set()
    for width in (1000, 500):
        for height in range(70, 400, 10):
            table.setFixedSize(width, height)
            qapp.processEvents()
            view = table.viewport().rect()
            assert empty.geometry() == view
            shown = [w for w in (empty.icon_label, empty.title, empty.text) if w.isVisible()]
            for w in shown:
                need = w.heightForWidth(w.width()) if w is empty.text else w.sizeHint().height()
                assert w.height() >= need and view.contains(w.geometry()), (width, height, w.text())
            assert empty.title in shown
            seen.add(len(shown))
    assert seen == {1, 2, 3}
    win.close()


def test_search_field_mentions_address(qapp, tmp_path, monkeypatch):
    """Der Hinweis auf Mediathek-Adressen gilt nur für die direkte Suche."""
    from dataclasses import replace

    tab = _window(tmp_path, monkeypatch).search_tab
    assert "Adresse (URL)" in tab.query.placeholderText() and "Adresse" in tab.empty.text.text()
    tab.update_settings(replace(tab.settings, search_source="mvw"))
    assert "Adresse" not in tab.query.placeholderText() + tab.empty.text.text()


def test_primary_actions_and_no_emoji(qapp, tmp_path, monkeypatch):
    """Pro Bereich genau eine Hauptaktion; keine Emoji auf Knöpfen und in der Navigation."""
    import re

    win = _window(tmp_path, monkeypatch)
    emoji = re.compile("[\U0001F300-\U0001FAFF☀-➿⬀-⯿️]")
    for i in range(win.tabs.count()):
        page = win.tabs.widget(i)
        assert not emoji.search(win.tabs.tabText(i))
        buttons = page.findChildren(QPushButton)
        for b in buttons:
            assert not emoji.search(b.text()), b.text()
        primaries = [b.text() for b in buttons if b.property("role") == "primary"]
        assert len(primaries) <= 2, (win.tabs.tabText(i), primaries)  # Suche: „Suchen“ + „Hinzufügen“
    assert win.queue_tab.start_btn.property("role") == "primary"
    assert win.queue_tab.remove_btn.property("role") == "destructive"
    win.close()


def test_window_fits_small_screen_with_theme(qapp, tmp_path, monkeypatch):
    """Wie test_layout, aber mit Stylesheet und Seitenleiste (Knöpfe haben jetzt mehr Innenabstand)."""
    win = _window(tmp_path, monkeypatch)
    assert win.minimumSizeHint().width() < 1000
    for i in range(win.tabs.count()):
        assert win.tabs.widget(i).minimumSizeHint().width() + 196 < 1000, win.tabs.tabText(i)
    win.close()


def test_settings_unsaved_indicator(qapp, tmp_path, monkeypatch):
    """Einstellungen: Fußleiste zeigt ungespeicherte Änderungen; Speichern ohne Meldungsfenster."""
    from tv2m4b.gui import settings_tab

    monkeypatch.setattr(settings_tab.QMessageBox, "information",
                        staticmethod(lambda *a, **k: pytest.fail("kein Meldungsfenster beim Speichern")))
    win = _window(tmp_path, monkeypatch)
    st = win.settings_tab
    assert not st.is_dirty() and "gespeichert" in st.dirty_label.text()
    st.bitrate.setValue(st.bitrate.value() + 8)
    assert st.is_dirty() and "Ungespeicherte" in st.dirty_label.text()
    st.save()
    assert not st.is_dirty() and "Gespeichert" in st.dirty_label.text()
    assert win.settings.bitrate_kbps == st.bitrate.value()
    win.close()


def test_status_html_has_shape_and_color():
    """Zustände nie nur über Farbe: Kennzeichen ✓ / ✕ / ! plus Text."""
    from tv2m4b.gui.theme import status_html

    assert "✓" in status_html("ok", "erreichbar") and "erreichbar" in status_html("ok", "erreichbar")
    assert "✕" in status_html("error", "x") and "!" in status_html("warning", "x")
