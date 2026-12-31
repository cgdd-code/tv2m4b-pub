"""Willkommensdialog beim ersten Start (seit 0.3.1).

Erscheint, wenn im Basisordner (neben der App, siehe ``app_paths.base_dir``) noch **keine**
``tv2m4b.ini`` liegt – also beim allerersten
Start nach der Installation aus der DMG, aber auch, wenn die INI-Datei später fehlt (z. B.
gelöscht oder App in einen neuen Ordner verschoben). Drei Schritte:

1. **Willkommen** – was tv2m4b macht; Warnung, falls macOS die App aus einem geschützten
   Ordner startet („App Translocation“, siehe ``app_paths.is_translocated``).
2. **Ordner** – Archiv, Arbeitsordner und Protokolle, vorbelegt mit
   ``~/Documents/tv2m4b/…`` (im Finder „Dokumente“), jeweils mit „Wählen …“. Wird
   „Dokumente“ mit iCloud Drive synchronisiert (seit 0.3.2 erkannt), lautet der Vorschlag
   stattdessen ``~/Music/tv2m4b`` (Hörbücher) und die macOS-Standardorte in ``~/Library``
   für Zwischendateien und Protokolle – große Videodateien sollen nicht in die Cloud.
3. **Hinweise** – Kurzanleitung und Haftungsausschluss.

**Überspringen** (jederzeit) und das Schließen des Fensters übernehmen die Vorschläge bzw.
die bis dahin gemachten Eingaben – es gibt keinen Weg, ohne gültige Ordner weiterzumachen.
Ergebnis: :meth:`WelcomeDialog.result_settings`.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from .. import APP_NAME, legal
from ..app_paths import documents_in_icloud, is_translocated
from ..config import Settings
from . import theme
from .settings_tab import PathEdit
from .widgets import form_layout

#: Vorschläge für die Ordner (``~`` bleibt in der INI stehen → funktioniert für jeden Benutzer)
DEFAULT_DIRS = {
    "archive_dir": "~/Documents/tv2m4b/archiv",
    "work_dir": "~/Documents/tv2m4b/arbeit",
    "log_dir": "~/Documents/tv2m4b/logs",
}
#: Vorschläge, wenn „Dokumente“ mit iCloud Drive synchronisiert wird: Hörbücher sichtbar in
#: „Musik“ (nicht synchronisiert), Zwischendateien und Protokolle an den macOS-Standardorten
ICLOUD_DIRS = {
    "archive_dir": "~/Music/tv2m4b",
    "work_dir": "~/Library/Application Support/tv2m4b/arbeit",
    "log_dir": "~/Library/Logs/tv2m4b",
}


def default_dirs(icloud: bool | None = None) -> dict[str, str]:
    """Ordner-Vorschläge – abhängig davon, ob „Dokumente“ in iCloud liegt."""
    return dict(ICLOUD_DIRS if (documents_in_icloud() if icloud is None else icloud) else DEFAULT_DIRS)


class WelcomeDialog(QDialog):
    """Drei Schritte mit „Zurück“, „Weiter“/„Fertig“ und „Überspringen“."""

    def __init__(self, settings: Settings, parent=None, translocated: bool | None = None,
                 icloud: bool | None = None):
        super().__init__(parent)
        self.settings = settings
        self.icloud = documents_in_icloud() if icloud is None else icloud
        self.defaults = default_dirs(self.icloud)
        self.skipped = False
        self.setWindowTitle(f"Willkommen bei {APP_NAME}")
        self.setMinimumWidth(640)
        translocated = is_translocated() if translocated is None else translocated

        root = QVBoxLayout(self)
        root.setContentsMargins(theme.SPACE_XL, theme.SPACE_XL, theme.SPACE_XL, theme.SPACE_L)
        root.setSpacing(theme.SPACE_M)
        self.step_label = theme.hint(QLabel())
        root.addWidget(self.step_label)
        self.pages = QStackedWidget()
        root.addWidget(self.pages, 1)

        # --- Schritt 1: Willkommen -------------------------------------------
        p1 = QWidget()
        v = QVBoxLayout(p1)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(theme.set_role(QLabel(f"Willkommen bei {APP_NAME}"), "pageTitle"))
        intro = QLabel(
            "tv2m4b macht aus Sendungen der öffentlich-rechtlichen Mediatheken Hörbücher – besonders "
            "gut aus <b>Hörfassungen</b> (Audiodeskription). Du suchst Sendungen, hakst sie an und "
            "startest die Umwandlung. Heraus kommt eine kleine <b>M4B-Datei</b> mit Kapiteln, "
            "Kapitelbildern, Cover und Metadaten. Auch <b>eigene Videos</b> und ganze Staffeln kannst du in die "
            "Warteliste ziehen.<br><br>"
            "In zwei kurzen Schritten legst du fest, wo die Hörbücher gespeichert werden. Mit "
            "<b>Überspringen</b> übernimmst du einfach die Vorschläge – alles lässt sich später in den "
            "Einstellungen ändern.")
        intro.setWordWrap(True)
        v.addWidget(intro)
        self.translocation_band = theme.banner(QLabel(
            "<b>Hinweis:</b> macOS startet die App gerade aus einem geschützten Ordner (z. B. direkt "
            "aus der DMG oder dem Download-Ordner). Die Einstellungen landen dann in "
            "<i>~/Library/Application Support/tv2m4b</i>. Besser: Programm beenden, <b>tv2m4b.app in "
            "einen eigenen Ordner ziehen</b> (z. B. „Programme“ oder „Dokumente“) und von dort starten."),
            "warning")
        self.translocation_band.setVisible(translocated)
        v.addWidget(self.translocation_band)
        v.addStretch(1)
        self.pages.addWidget(p1)

        # --- Schritt 2: Ordner ---------------------------------------------
        p2 = QWidget()
        v = QVBoxLayout(p2)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(theme.set_role(QLabel("Wo sollen die Dateien liegen?"), "pageTitle"))
        if self.icloud:
            v.addWidget(theme.banner(QLabel(
                "Dein Ordner <b>„Dokumente“ wird mit iCloud Drive synchronisiert</b>. Damit große Videodateien "
                "nicht in die Cloud wandern, schlägt tv2m4b andere Orte vor: die Hörbücher im Ordner "
                "<b>„Musik“</b>, Zwischendateien und Protokolle unsichtbar in der „Library“."), "info"))
        else:
            v.addWidget(theme.hint_label(
                "Vorgeschlagen ist ein Ordner „tv2m4b“ in deinen Dokumenten. Die Ordner werden beim "
                "Fertigstellen angelegt, falls es sie noch nicht gibt."))
        f = form_layout()
        f.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.archive = PathEdit(self.defaults["archive_dir"], settings.base)
        self.work = PathEdit(self.defaults["work_dir"], settings.base)
        self.logs = PathEdit(self.defaults["log_dir"], settings.base)
        f.addRow("Fertige Hörbücher (Archiv):", self.archive)
        f.addRow("Zwischendateien (Arbeitsordner):", self.work)
        f.addRow("Protokolle:", self.logs)
        v.addLayout(f)
        ini = theme.hint(QLabel(f"Die Einstellungen selbst stehen in {settings.ini_path}"))
        ini.setWordWrap(True)
        ini.setMinimumWidth(1)
        v.addWidget(ini)
        v.addStretch(1)
        self.pages.addWidget(p2)

        # --- Schritt 3: Hinweise -------------------------------------------
        p3 = QWidget()
        v = QVBoxLayout(p3)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(theme.set_role(QLabel("So geht's"), "pageTitle"))
        howto = QLabel(
            "1. <b>Suche</b>: Sendung suchen, Häkchen setzen, „Einzeln zur Warteliste“ oder „Als ein Hörbuch“.<br>"
            "2. <b>Warteliste</b>: „Abarbeitung starten“ – tv2m4b lädt und wandelt um.<br>"
            "3. <b>Archiv</b>: fertige Hörbücher ansehen, Cover gestalten, freigeben.<br>"
            "Optional: <b>WebDAV</b> oder <b>Audiobookshelf</b> zum Hochladen.<br><br>"
            "Das ausführliche Handbuch öffnest du jederzeit mit <b>Hilfe → tv2m4b-Benutzerhandbuch</b> (⌘?).")
        howto.setWordWrap(True)
        v.addWidget(howto)
        disclaimer = theme.banner(QLabel("<b>Haftungsausschluss</b><br>" + legal.disclaimer_text("<br><br>")),
                                  "info")
        v.addWidget(disclaimer)
        v.addStretch(1)
        self.pages.addWidget(p3)

        # --- Knöpfe ---------------------------------------------------------
        row = QHBoxLayout()
        self.skip_btn = QPushButton("Überspringen")
        self.skip_btn.setToolTip("Vorschläge übernehmen und direkt loslegen")
        self.skip_btn.setFlat(True)
        self.skip_btn.clicked.connect(self.skip)
        self.back_btn = QPushButton("Zurück")
        self.back_btn.clicked.connect(lambda: self.go(self.pages.currentIndex() - 1))
        self.next_btn = theme.primary(QPushButton("Weiter"))
        self.next_btn.clicked.connect(self._next)
        row.addWidget(self.skip_btn)
        row.addStretch(1)
        row.addWidget(self.back_btn)
        row.addWidget(self.next_btn)
        root.addLayout(row)
        self.go(0)
        theme.only_primary_default(self)  # nur die Hauptaktion blau (siehe theme)

    # ------------------------------------------------------------------
    def go(self, index: int) -> None:
        """Zu Schritt ``index`` (0–2) wechseln und Knöpfe anpassen."""
        index = max(0, min(index, self.pages.count() - 1))
        self.pages.setCurrentIndex(index)
        last = index == self.pages.count() - 1
        self.step_label.setText(f"Schritt {index + 1} von {self.pages.count()}")
        self.back_btn.setEnabled(index > 0)
        self.next_btn.setText("Fertig – loslegen" if last else "Weiter")
        self.skip_btn.setVisible(not last)

    def _next(self) -> None:
        if self.pages.currentIndex() == self.pages.count() - 1:
            self.accept()
        else:
            self.go(self.pages.currentIndex() + 1)

    def skip(self) -> None:
        """Vorschläge bzw. bisherige Eingaben übernehmen und schließen."""
        self.skipped = True
        self.accept()

    def result_settings(self) -> Settings:
        """Einstellungen mit den gewählten Ordnern (leere Felder → Vorschlag)."""
        return replace(
            self.settings,
            archive_dir=self.archive.value() or self.defaults["archive_dir"],
            work_dir=self.work.value() or self.defaults["work_dir"],
            log_dir=self.logs.value() or self.defaults["log_dir"],
        )


def run_first_start(settings: Settings, parent=None) -> Settings:
    """Willkommensdialog zeigen und die Einstellungen mit den gewählten Ordnern liefern.

    Egal wie der Dialog endet (Fertig, Überspringen, Fenster schließen): Es gibt danach
    gültige Ordner – im Zweifel die Vorschläge.
    """
    dlg = WelcomeDialog(settings, parent)
    dlg.exec()
    return dlg.result_settings()


__all__ = ["DEFAULT_DIRS", "ICLOUD_DIRS", "WelcomeDialog", "default_dirs", "run_first_start"]
