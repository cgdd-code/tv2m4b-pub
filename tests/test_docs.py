"""PDF-Dokumentation: Markdown-Konverter aus scripts/build_docs.py (ohne Qt WebEngine).

Prüft an den echten Dokumenten, dass nichts „roh“ im PDF landet (Markdown-Zeichen,
kaputte Tabellen) und dass alle internen Links ein Ziel haben.
"""

import html
import importlib.util
import re
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("build_docs", ROOT / "scripts" / "build_docs.py")
build_docs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_docs)


def test_slugify_like_github():
    assert build_docs.slugify("8. Probleme lösen") == "8-probleme-lösen"
    assert build_docs.slugify("6. Archiv, Metadaten und WebDAV") == "6-archiv-metadaten-und-webdav"
    assert build_docs.slugify("Wo liegen meine Dateien? („portabler Modus“)") == "wo-liegen-meine-dateien-portabler-modus"


def test_inline_formatting():
    out = build_docs.inline("**fett** und *kursiv*, `a | <b>` und [Link](#ziel) – 3 * 4")
    assert "<strong>fett</strong>" in out and "<em>kursiv</em>" in out
    assert "<code>a | &lt;b&gt;</code>" in out and '<a href="#ziel">Link</a>' in out
    assert "3 * 4" in out  # einzelnes Sternchen bleibt


def test_nested_list_and_table():
    md = "* a\n  * b\n    * c\n* d\n\n| x | y |\n|---|---|\n| `p | q` | 2 |\n"
    out, _ = build_docs.markdown_to_html(md)
    assert out.count("<ul>") == 3 and "<li>d" in out
    assert "<th>x</th>" in out and "<td><code>p | q</code></td><td>2</td>" in out


@pytest.mark.parametrize("name", list(build_docs.DOCS))
def test_real_docs_convert_cleanly(name):
    md = (ROOT / "docs" / name).read_text(encoding="utf-8")
    page = build_docs.build_html(md, "Test", "0.0.0", date(2026, 1, 1))
    # Text außerhalb von Code: keine Markdown-Reste
    text = re.sub(r"<(pre|code)>.*?</\1>", "", page, flags=re.S)
    text = re.sub(r"<style>.*?</style>", "", text, flags=re.S)
    plain = html.unescape(re.sub(r"<[^>]+>", "", text))
    assert "**" not in plain and "](" not in plain and "```" not in plain
    assert not re.search(r"^\s*\|", plain, flags=re.M), "Tabellenzeile nicht umgewandelt"
    # Alle internen Links (auch im Inhaltsverzeichnis) haben ein Ziel
    ids = set(re.findall(r'id="([^"]+)"', page))
    targets = {html.unescape(t) for t in re.findall(r"href=['\"]#([^'\"]+)['\"]", page)}
    assert targets and targets <= {html.unescape(i) for i in ids}, targets - ids
    # Tabellen: jede Zeile hat so viele Zellen wie der Kopf
    for table in re.findall(r"<table>.*?</table>", page, flags=re.S):
        heads = len(re.findall(r"<th>", table))
        for row in re.findall(r"<tr>(.*?)</tr>", table.split("</thead>")[1], flags=re.S):
            assert len(re.findall(r"<td>", row)) == heads


# -- Hilfe-Menü ------------------------------------------------------------------

def test_manual_path_dev_and_frozen(tmp_path, monkeypatch):
    from tv2m4b import app_paths

    # Entwicklung: gebautes PDF bevorzugt, sonst die Markdown-Quelle
    p = app_paths.manual_path()
    assert p is not None and p.is_file() and p.name in ("Benutzerhandbuch.pdf", "BENUTZERHANDBUCH.md")
    # Gebündelte App: PDF unter resources/docs im Bundle
    (tmp_path / "resources" / "docs").mkdir(parents=True)
    pdf = tmp_path / "resources" / "docs" / "Benutzerhandbuch.pdf"
    monkeypatch.setattr(app_paths, "is_frozen", lambda: True)
    monkeypatch.setattr(app_paths.sys, "_MEIPASS", str(tmp_path), raising=False)
    assert app_paths.manual_path() is None  # noch nicht vorhanden
    pdf.write_bytes(b"%PDF-1.4")
    assert app_paths.manual_path() == pdf


def test_help_menu_opens_manual(tmp_path, monkeypatch):
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QDesktopServices, QKeySequence
    from PySide6.QtWidgets import QApplication, QMessageBox

    QApplication.instance() or QApplication([])
    from tv2m4b.config import Settings
    from tv2m4b.gui import main_window

    monkeypatch.setattr(main_window.MainWindow, "_check_tools", lambda self: None)
    win = main_window.MainWindow(Settings(base=tmp_path))
    assert win.manual_action.text() == "tv2m4b-Benutzerhandbuch"
    assert win.manual_action.shortcut() == QKeySequence(QKeySequence.StandardKey.HelpContents)
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(lambda url: opened.append(url) or True))
    assert win.open_manual() and opened and opened[0].isLocalFile()
    # Ohne Handbuch: Hinweis statt Absturz
    monkeypatch.setattr(main_window, "manual_path", lambda: None)
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: None))
    assert not win.open_manual()
    win.close()
