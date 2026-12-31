"""Dialog „Über tv2m4b“ (seit 0.3.1; vorher ein einfaches Meldungsfenster).

Aufbau: Kopf mit App-Symbol, Name, Version und Projekt-Link; darunter drei Reiter –
**Über** (Beschreibung, Vibe-Coding-Hinweis), **Lizenzen** (MIT + Tabelle der Bestandteile)
und **Haftungsausschluss**. Unten: *Projektseite*, *Fehler melden …*, *Diagnose kopieren*
und *Schließen*.

„Diagnose kopieren“ legt Version, macOS-Version, Qt-Version, Pfade, gefundene Werkzeuge
und die letzten Protokollzeilen in die Zwischenablage – zum Einfügen in einen
Fehlerbericht (Vorlage ``.github/ISSUE_TEMPLATE/fehlerbericht.yml``). Die Texte stammen
aus ``tv2m4b.legal``.
"""

from __future__ import annotations

import html
import platform
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPushButton, QTabWidget, QTextBrowser, QVBoxLayout,
)

from .. import APP_LONG_NAME, APP_NAME, __version__, cover, legal
from ..app_paths import find_tool, resource_path
from . import theme
from .widgets import copy_text

#: So viele Protokollzeilen kommen in die Diagnose
DIAG_LOG_LINES = 80


def diagnostics(settings=None, log_file: Path | None = None) -> str:
    """Text für Fehlerberichte: Umgebung, Pfade, Werkzeuge, letzte Protokollzeilen."""
    from PySide6 import __version__ as pyside_version
    from PySide6.QtCore import qVersion

    from ..app_paths import is_frozen, is_translocated

    mac = platform.mac_ver()[0] or platform.platform()
    lines = [
        f"{APP_NAME} {__version__}",
        f"macOS {mac} ({platform.machine()})",
        f"Qt {qVersion()}, PySide6 {pyside_version}, Python {platform.python_version()}",
        f"gebündelte App: {'ja' if is_frozen() else 'nein'}, geschützter Ordner (Translocation): "
        f"{'ja' if is_translocated() else 'nein'}",
    ]
    if settings is not None:
        lines.append(f"Basisordner: {settings.base}")
        lines.append(f"Archiv: {settings.archive_path}")
    for tool in ("ffmpeg", "ffprobe", "afconvert"):
        lines.append(f"{tool}: {find_tool(tool) or 'NICHT GEFUNDEN'}")
    if log_file is not None and Path(log_file).exists():
        tail = Path(log_file).read_text(encoding="utf-8", errors="replace").splitlines()[-DIAG_LOG_LINES:]
        lines += ["", f"--- letzte {len(tail)} Zeilen aus {Path(log_file).name} ---", *tail]
    return "\n".join(lines)


def _link(url: str, text: str | None = None) -> str:
    return f"<a href='{html.escape(url)}'>{html.escape(text or url)}</a>"


class AboutDialog(QDialog):
    """Über tv2m4b: Version, Projekt-Link, Lizenzen, Haftungsausschluss, Diagnose."""

    def __init__(self, parent=None, settings=None, log_file: Path | None = None):
        super().__init__(parent)
        self.settings = settings
        self.log_file = log_file
        self.setWindowTitle(f"Über {APP_NAME}")
        self.resize(680, 600)
        root = QVBoxLayout(self)
        root.setContentsMargins(theme.SPACE_XL, theme.SPACE_XL, theme.SPACE_XL, theme.SPACE_L)
        root.setSpacing(theme.SPACE_M)

        # Kopf: Symbol, Name, Version, Link
        head = QHBoxLayout()
        icon_label = QLabel()
        for name in ("tv2m4b.png", "tv2m4b.icns"):
            path = resource_path(name)
            if path.exists():
                icon_label.setPixmap(QIcon(str(path)).pixmap(QSize(72, 72)))
                break
        head.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(theme.set_role(QLabel(f"{APP_NAME} {__version__}"), "pageTitle"))
        text.addWidget(theme.hint(QLabel(APP_LONG_NAME)))
        self.link_label = QLabel(_link(legal.PROJECT_URL))
        self.link_label.setOpenExternalLinks(True)
        self.link_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        text.addWidget(self.link_label)
        head.addLayout(text, 1)
        root.addLayout(head)

        # Reiter
        self.tabs = QTabWidget()
        self.tabs.addTab(self._browser(self._about_html()), "Über")
        self.tabs.addTab(self._browser(self._license_html()), "Lizenzen")
        self.tabs.addTab(self._browser(self._disclaimer_html()), "Haftungsausschluss")
        root.addWidget(self.tabs, 1)

        # Knöpfe
        row = QHBoxLayout()
        site = theme.with_icon(QPushButton("Projektseite"), "link")
        site.setToolTip(legal.PROJECT_URL)
        site.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(legal.PROJECT_URL)))
        report = theme.with_icon(QPushButton("Fehler melden …"), "warning")
        report.setToolTip("Fehlerbericht auf GitHub anlegen – vorher „Diagnose kopieren“ und dort einfügen")
        report.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(legal.ISSUES_URL)))
        self.diag_btn = theme.with_icon(QPushButton("Diagnose kopieren"), "info")
        self.diag_btn.setToolTip("Version, macOS, Pfade und die letzten Protokollzeilen in die Zwischenablage "
                                 "legen – für Fehlerberichte")
        self.diag_btn.clicked.connect(self.copy_diagnostics)
        close = theme.primary(QPushButton("Schließen"))
        close.setDefault(True)
        close.clicked.connect(self.accept)
        for b in (site, report, self.diag_btn):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(close)
        root.addLayout(row)
        self.copied_label = theme.hint(QLabel(""))
        root.addWidget(self.copied_label)
        theme.only_primary_default(self)  # nur die Hauptaktion blau (siehe theme)

    # ------------------------------------------------------------------
    @staticmethod
    def _browser(content: str) -> QTextBrowser:
        tb = QTextBrowser()
        tb.setOpenExternalLinks(True)
        tb.setHtml(content)
        return tb

    @staticmethod
    def _about_html() -> str:
        fonts = ", ".join(spec.name for spec in cover.FONTS.values())
        return (
            "<p>tv2m4b sucht Sendungen in den Mediatheken des öffentlich-rechtlichen Rundfunks "
            "(ARD, ZDF, 3sat, ARTE; auf Wunsch über MediathekViewWeb), lädt sie in kleinster Qualität und macht daraus platzsparende "
            "M4B-Hörbücher mit Kapiteln, Kapitelbildern, Cover und Metadaten. Das geht auch mit eigenen "
            "Videodateien und ganzen Staffeln.</p>"
            f"<p><b>Vibe Coding.</b> {html.escape(legal.VIBECODE)}</p>"
            f"<p><b>Datenschutz.</b> {html.escape(legal.PRIVACY)}</p>"
            "<p>Suche: direkt bei den Sendern (nach oerr-dl und MediathekView) oder MediathekViewWeb · Audio: Apple Core Audio (afconvert) · "
            "Dekodierung: FFmpeg · Oberfläche: Qt for Python (PySide6)</p>"
            f"<p>Schriften: {html.escape(fonts)}</p>"
            f"<p>{_link(legal.PROJECT_URL, 'Projektseite auf GitHub')}</p>"
        )

    @staticmethod
    def _license_html() -> str:
        rows = "".join(
            f"<tr><td>{html.escape(c.name)}</td><td>{html.escape(c.license)}</td>"
            f"<td>{html.escape(c.note)}</td></tr>" for c in legal.COMPONENTS)
        return (
            f"<p><b>{html.escape(legal.LICENSE_NAME)}</b> – {html.escape(legal.COPYRIGHT)}</p>"
            f"<p>{html.escape(legal.LICENSE_SUMMARY)}</p>"
            "<table cellpadding='4' cellspacing='0' border='0'>"
            "<tr><th align='left'>Bestandteil</th><th align='left'>Lizenz</th><th align='left'>Hinweis</th></tr>"
            f"{rows}</table>"
        )

    @staticmethod
    def _disclaimer_html() -> str:
        return "".join(f"<p>{html.escape(p)}</p>" for p in legal.DISCLAIMER)

    def copy_diagnostics(self) -> str:
        text = diagnostics(self.settings, self.log_file)
        copy_text(text)
        self.copied_label.setText(theme.status_html("ok", "Diagnose in der Zwischenablage – im Fehlerbericht "
                                                          "einfügen (⌘V)."))
        return text


__all__ = ["AboutDialog", "diagnostics"]
