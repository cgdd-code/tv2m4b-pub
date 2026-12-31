"""Reiter „Einstellungen“: Pfade, Verarbeitung, Metadaten, Audioformat, Netzwerk, Über tv2m4b.

Die WebDAV-Verbindung steht seit 0.2.12 im eigenen Reiter „WebDAV“ (``webdav_tab.py``).

Aufbau seit 0.3.0: Die Gruppen stehen als Karten in einem scrollbaren Bereich mit
begrenzter Lesebreite; alle Formulare sind links ausgerichtet und haben dieselbe
Breite der Beschriftungsspalte. Unten steht eine **feste Fußleiste** mit „Einstellungen
speichern“ – sie bleibt beim Scrollen sichtbar und zeigt an, ob es ungespeicherte
Änderungen gibt (vorher lag der Knopf am Ende der langen Seite außer Sicht).
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

from .. import APP_NAME, __version__, dns, legal, tagging
from ..app_paths import find_tool, is_translocated
from ..config import CODECS, Settings, save_settings
from . import theme
from .widgets import form_layout, run_in_background

#: Größte Breite des Inhalts (Punkt) – längere Zeilen sind schwer zu lesen
MAX_CONTENT_WIDTH = 900


class PathEdit(QWidget):
    """Textfeld + „Wählen…“-Knopf für einen Ordner."""

    def __init__(self, value: str, base):
        super().__init__()
        self.base = base
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit(value)
        btn = theme.with_icon(QPushButton("Wählen …"), "folder")
        btn.setAutoDefault(False)  # in Dialogen (Willkommen) nicht zum blauen Standardknopf werden
        btn.clicked.connect(self._choose)
        lay.addWidget(self.edit, 1)
        lay.addWidget(btn)

    def _choose(self):
        # Im aktuell eingetragenen Ordner beginnen (falls vorhanden), sonst im Basisordner
        from pathlib import Path

        current = Path(self.value()).expanduser() if self.value() else None
        if current is not None and not current.is_absolute():
            current = Path(self.base) / current
        start = current if current is not None and current.exists() else Path(self.base)
        d = QFileDialog.getExistingDirectory(self, "Ordner wählen", str(start))
        if d:
            self.edit.setText(d)

    def value(self) -> str:
        return self.edit.text().strip()


class SettingsTab(QWidget):
    saved = Signal(object)  # neue Settings
    apply_album_field = Signal(str)  # Album-Feld vorhandener Hörbücher auf diese Variante setzen
    about_requested = Signal()  # Knopf „Über tv2m4b …“ → Hauptfenster öffnet den Über-Dialog

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(self.scroll, 1)
        inner = QWidget()
        inner.setObjectName("SettingsInner")
        inner.setStyleSheet("QWidget#SettingsInner { background: transparent; }")
        self.scroll.setWidget(inner)
        self.scroll.viewport().setAutoFillBackground(False)
        center = QHBoxLayout(inner)
        center.setContentsMargins(0, 0, theme.SPACE_S, 0)
        column = QWidget()
        column.setMaximumWidth(MAX_CONTENT_WIDTH)
        center.addWidget(column, 1)
        center.addStretch(0)
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACE_M)

        def form(group: QGroupBox) -> QFormLayout:
            """Formular wie überall im Programm: links ausgerichtet, gleiche Beschriftungsbreite."""
            f = form_layout(group)
            f.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return f

        if is_translocated():
            warn = QLabel(
                "macOS führt die App aus einem geschützten Ordner aus („App Translocation“). "
                "Daten werden deshalb in ~/Library/Application Support/tv2m4b gespeichert. Abhilfe: App im Finder "
                "in einen anderen Ordner verschieben oder im Terminal "
                "<code>xattr -dr com.apple.quarantine tv2m4b.app</code> ausführen."
            )
            theme.banner(warn, "warning")
            layout.addWidget(warn)

        # Pfade
        g = QGroupBox("Ordner (relative Angaben beziehen sich auf den Basisordner)")
        f = form(g)
        self.archive = PathEdit(settings.archive_dir, settings.base)
        self.work = PathEdit(settings.work_dir, settings.base)
        self.logs = PathEdit(settings.log_dir, settings.base)
        f.addRow("Archiv (fertige .m4b):", self.archive)
        f.addRow("Arbeitsordner:", self.work)
        f.addRow("Protokolle:", self.logs)
        for label, path in (("Basisordner:", settings.base), ("Konfigurationsdatei:", settings.ini_path)):
            value = theme.hint(QLabel(str(path)))
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            value.setMinimumWidth(1)
            value.setToolTip(str(path))
            f.addRow(label, value)
        layout.addWidget(g)

        # Verarbeitung
        g = QGroupBox("Verarbeitung")
        f = form(g)
        self.chapter_minutes = QSpinBox()
        self.chapter_minutes.setRange(1, 120)
        self.chapter_minutes.setSuffix(" min")
        self.chapter_minutes.setValue(settings.chapter_minutes)
        f.addRow("Kapitel und Kapitelbild alle:", self.chapter_minutes)
        self.cover_second = QDoubleSpinBox()
        self.cover_second.setRange(0, 600)
        self.cover_second.setSuffix(" s")
        self.cover_second.setValue(settings.cover_second)
        f.addRow("Cover-Screenshot bei (ohne Webbild):", self.cover_second)
        # Feste Zahl zusätzlicher Videobilder fürs Cover (für das ganze Hörbuch)
        self.frame_count = QSpinBox()
        self.frame_count.setRange(0, 200)
        self.frame_count.setSpecialValueText("aus")
        self.frame_count.setSuffix(" Bilder")
        self.frame_count.setValue(settings.cover_frame_count)
        self.frame_count.setToolTip(
            "So viele Videobilder stehen im Cover-Editor zur Auswahl – unabhängig von der Länge.\n"
            "Sie werden gleichmäßig über die Sendung verteilt (ohne Anfang und Ende),\n"
            "bei Serien nach Länge auf die Folgen. Fast gleiche Bilder werden durch\n"
            "Bilder aus der Nähe ersetzt. Bei sehr kurzen Sendungen können es weniger sein.")
        f.addRow("Zusätzliche Videobilder fürs Cover (pro Hörbuch):", self.frame_count)
        self.chapter_caption = QCheckBox("Kapitelbilder beschriften (oben „Kapitel Eins: Titel“, unten Folgen- bzw. "
                                         "Kapiteltitel)")
        self.chapter_caption.setChecked(settings.chapter_image_caption)
        f.addRow("", self.chapter_caption)
        self.max_retries = QSpinBox()
        self.max_retries.setRange(1, 10)
        self.max_retries.setValue(settings.max_retries)
        f.addRow("Versuche pro Schritt:", self.max_retries)
        layout.addWidget(g)

        # Suche – Quelle (seit 0.5.0 direkt bei den Sendern, siehe providers/)
        g = QGroupBox("Suche")
        f = form(g)
        self.search_source = QComboBox()
        self.search_source.addItem("Direkt bei ARD, ZDF, 3sat und ARTE", "direkt")
        self.search_source.addItem("MediathekViewWeb (auch ORF, SRF und DW)", "mvw")
        self.search_source.setCurrentIndex(max(0, self.search_source.findData(settings.search_source)))
        f.addRow("Suchen über:", self.search_source)
        self.auto_add = QCheckBox("Eindeutigen Suchtreffer automatisch in die Warteliste legen")
        self.auto_add.setChecked(settings.auto_add_unique)
        f.addRow("", self.auto_add)
        f.addRow("", theme.hint_label(
            "Die direkte Suche kann ganze Staffeln laden und findet auch die Dritten, KiKA, funk und phoenix. "
            "MediathekViewWeb kennt mehr Sender und ist die Alternative, wenn eine Mediathek gerade nicht antwortet."))
        layout.addWidget(g)

        # Metadaten – Belegung des Album-Felds (siehe tagging.album_value)
        g = QGroupBox("Metadaten")
        f = form(g)
        self.album_field = QComboBox()
        for key, label in tagging.ALBUM_MODES.items():
            self.album_field.addItem(label, key)
        self.album_field.setCurrentIndex(max(0, self.album_field.findData(settings.album_field)))
        self.album_field.currentIndexChanged.connect(self._update_album_example)
        f.addRow("Album-Feld enthält:", self.album_field)
        self.album_example = QLabel()
        self.album_example.setWordWrap(True)
        self.album_example.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.album_example.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        # Fest drei Zeilen Platz: Ein umbrechendes Label im Formular passt seine Höhe beim
        # Umschalten nicht zuverlässig an (längster Fall „Thema: Titel“ braucht 2–3 Zeilen).
        # Mindestbreite: Unter macOS hält QFormLayout Felder auf ihrer Wunschbreite
        # (FieldsStayAtSizeHint) – ein umbrechendes Label würde sonst sehr schmal.
        self.album_example.setMinimumWidth(self.album_example.fontMetrics().averageCharWidth() * 70)
        self.album_example.setMinimumHeight(self.album_example.fontMetrics().lineSpacing() * 3 + 4)
        self.album_example.setToolTip(f"Beispielsendung (ARTE)\nThema: {self._EXAMPLE_TOPIC}\nTitel: {self._EXAMPLE_TITLE}")
        # Text vor dem Einfügen setzen – sonst berechnet das Formular die Höhe des
        # umbrechenden Labels für einen leeren Text und schneidet später ab.
        self._update_album_example()
        f.addRow("Album im Beispiel:", self.album_example)
        # Vorhandene Hörbücher umstellen (früher Button im Archiv). Verwendet die hier
        # gewählte Variante – auch wenn sie noch nicht gespeichert ist.
        self.apply_album_btn = QPushButton("Auf vorhandene Hörbücher anwenden …")
        self.apply_album_btn.setToolTip("Album-Feld aller Hörbücher im Archiv auf die gewählte Variante setzen "
                                        "(nur Metadaten, ohne neu zu kodieren)")
        self.apply_album_btn.clicked.connect(lambda: self.apply_album_field.emit(self.album_field.currentData()))
        f.addRow("", self.apply_album_btn)
        hint = theme.hint_label("Viele Hörbuch-Player zeigen das Album an erster Stelle. Das Thema (Sendereihe) bleibt "
                      "unabhängig von dieser Einstellung in den Feldern Gruppierung und TV-Sendung erhalten. "
                      "Gilt für neue Hörbücher; vorhandene stellt der Button darüber um (einzelne: Rechtsklick im "
                      "Archiv oder „Vorschlag“ beim Album im Dialog „Metadaten bearbeiten“).")
        f.addRow("", hint)
        layout.addWidget(g)

        # Audio
        g = QGroupBox("Audioformat")
        f = form(g)
        self.codec = QComboBox()
        for key, (_fmt, label) in CODECS.items():
            self.codec.addItem(label, key)
        self.codec.setCurrentIndex(max(0, self.codec.findData(settings.codec)))
        f.addRow("Codec:", self.codec)
        self.bitrate = QSpinBox()
        self.bitrate.setRange(16, 320)
        self.bitrate.setSuffix(" kbit/s")
        self.bitrate.setValue(settings.bitrate_kbps)
        f.addRow("Bitrate (Ziel):", self.bitrate)
        self.strategy = QComboBox()
        for key, label in (("vbr_constrained", "VBR, an Zielbitrate gebunden (empfohlen)"),
                           ("vbr", "VBR frei (ignoriert die Bitrate bei HE-AAC, ca. 70 kbit/s)"),
                           ("abr", "ABR (Durchschnittsbitrate)"), ("cbr", "CBR (konstant)")):
            self.strategy.addItem(label, key)
        self.strategy.setCurrentIndex(max(0, self.strategy.findData(settings.strategy)))
        f.addRow("Bitratenmodus:", self.strategy)
        self.mono = QCheckBox("Mono (spart bei Sprache viel Platz; HE-AAC v2 wird dann zu v1)")
        self.mono.setChecked(settings.mono)
        f.addRow("", self.mono)
        self.loudnorm = QCheckBox("Lautheit angleichen (−18 LUFS)")
        self.loudnorm.setChecked(settings.loudnorm)
        f.addRow("", self.loudnorm)
        self.loudnorm_dynamic = QCheckBox("Dynamik zusätzlich angleichen (langsamer, z. B. für Spielfilme)")
        self.loudnorm_dynamic.setToolTip(
            "Aus (Standard): Lautheit wird gemessen und die ganze Sendung gleichmäßig angehoben – schnell, "
            "Dynamik bleibt erhalten.\nAn: leise und laute Stellen werden zusätzlich einander angeglichen "
            "(ffmpeg loudnorm) – etwa 7× langsamer.")
        self.loudnorm_dynamic.setChecked(settings.loudnorm_dynamic)
        self.loudnorm_dynamic.setEnabled(settings.loudnorm)
        self.loudnorm.toggled.connect(self.loudnorm_dynamic.setEnabled)
        f.addRow("", self.loudnorm_dynamic)
        layout.addWidget(g)

        # Netzwerk / DNS
        g = QGroupBox("Netzwerk – Namensauflösung (DNS)")
        f = form(g)
        self.dns_mode = QComboBox()
        for key, label in dns.MODES.items():
            self.dns_mode.addItem(label, key)
        self.dns_mode.setCurrentIndex(max(0, self.dns_mode.findData(settings.dns_mode)))
        f.addRow("Server-Namen auflösen über:", self.dns_mode)
        dns_test = theme.with_icon(QPushButton("DNS testen"), "test")
        dns_test.clicked.connect(self._test_dns)
        f.addRow("", dns_test)
        hint = theme.hint_label("Hilft bei Fehlern wie „Server konnte nicht gefunden werden (DNS)“ – etwa bei gestörtem "
                      "Router-DNS, VPN oder in virtuellen Maschinen. Cloudflare und Quad9 werden verschlüsselt "
                      "(DNS-over-HTTPS) über ihre festen IP-Adressen angefragt. Gilt für Suche, Downloads und "
                      "WebDAV; HLS-Streams (ffmpeg) nutzen immer den System-DNS.")
        f.addRow("", hint)
        layout.addWidget(g)

        # Werkzeuge
        g = QGroupBox("Werkzeuge")
        f = form(g)
        for name in ("ffmpeg", "ffprobe", "afconvert"):
            path = find_tool(name)
            value = QLabel(theme.status_html("ok", path) if path else theme.status_html("error", "nicht gefunden"))
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            f.addRow(f"{name}:", value)
        layout.addWidget(g)

        # Über tv2m4b: Version, Projektseite, Lizenz – Details im Über-Dialog (seit 0.3.1)
        g = QGroupBox(f"Über {APP_NAME}")
        f = form(g)
        f.addRow("Version:", QLabel(__version__))
        self.project_link = QLabel(f"<a href='{legal.PROJECT_URL}'>{legal.PROJECT_URL}</a>")
        self.project_link.setOpenExternalLinks(True)
        self.project_link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.project_link.setToolTip("Privates Repository – der Link funktioniert nur für Mitglieder")
        f.addRow("Projektseite:", self.project_link)
        f.addRow("Lizenz:", QLabel(f"{legal.LICENSE_NAME} (fertige App: siehe Lizenzen)"))
        about_btn = theme.with_icon(QPushButton(f"Über {APP_NAME} …"), "info")
        about_btn.setToolTip("Lizenzen der Bestandteile, Haftungsausschluss, Diagnose für Fehlerberichte")
        about_btn.clicked.connect(self.about_requested)
        f.addRow("", about_btn)
        layout.addWidget(g)

        layout.addStretch(1)

        # Gleiche Breite der Beschriftungsspalte in allen Karten → Felder fluchten untereinander.
        # Beschriftungen rechtsbündig (Mac-Konvention), Zahlenfelder schmal, Knöpfe in Textbreite.
        forms = [g.layout() for g in column.findChildren(QGroupBox) if isinstance(g.layout(), QFormLayout)]
        labels = []
        for fl in forms:
            for r in range(fl.rowCount()):
                item = fl.itemAt(r, QFormLayout.ItemRole.LabelRole)
                if item is not None and isinstance(item.widget(), QLabel):
                    labels.append(item.widget())
        width = max((lbl.sizeHint().width() for lbl in labels), default=0)
        for fl in forms:
            for r in range(fl.rowCount()):
                item = fl.itemAt(r, QFormLayout.ItemRole.LabelRole)
                field = fl.itemAt(r, QFormLayout.ItemRole.FieldRole)
                if item is None and field is not None:  # Zeile ohne Beschriftung (Häkchen, Hinweise)
                    fl.setWidget(r, QFormLayout.ItemRole.LabelRole, QLabel(""))
                    item = fl.itemAt(r, QFormLayout.ItemRole.LabelRole)
                if item is not None and isinstance(item.widget(), QLabel):
                    item.widget().setMinimumWidth(width)
                    item.widget().setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                w = field.widget() if field is not None else None
                if isinstance(w, (QSpinBox, QDoubleSpinBox)):
                    w.setMaximumWidth(150)
                elif isinstance(w, QComboBox):
                    w.setMaximumWidth(460)
                elif isinstance(w, QPushButton):
                    w.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        # Mehrzeiliges Beispiel: Beschriftung oben ausrichten
        self.album_example_label = next((lbl for lbl in labels if lbl.text() == "Album im Beispiel:"), None)
        if self.album_example_label is not None:
            self.album_example_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)

        # Feste Fußleiste: Zustand links, Speichern rechts (bleibt beim Scrollen sichtbar)
        footer = QWidget()
        footer.setObjectName("SettingsFooter")
        bar = QHBoxLayout(footer)
        bar.setContentsMargins(0, theme.SPACE_S, theme.SPACE_S, 0)
        self.dirty_label = theme.hint(QLabel(""))
        bar.addWidget(self.dirty_label, 1)
        self.save_btn = theme.primary(QPushButton("Einstellungen speichern"), "save")
        self.save_btn.clicked.connect(self.save)
        bar.addWidget(self.save_btn)
        outer.addWidget(footer)
        self._watch_changes(column)
        self._update_dirty()

    # -- Ungespeicherte Änderungen ---------------------------------------
    @property
    def settings(self) -> Settings:
        return self._settings

    @settings.setter
    def settings(self, s: Settings) -> None:
        # Auch das Hauptfenster setzt die Einstellungen (z. B. nach „Verbindung speichern“
        # im WebDAV-Reiter) – die Anzeige „ungespeichert“ folgt dann sofort.
        self._settings = s
        self._update_dirty()

    def _watch_changes(self, root: QWidget) -> None:
        """Jede Eingabe prüft, ob sich etwas gegenüber den gespeicherten Einstellungen geändert hat."""
        for w in root.findChildren(QLineEdit):
            w.textChanged.connect(self._update_dirty)
        for w in root.findChildren(QSpinBox) + root.findChildren(QDoubleSpinBox):
            w.valueChanged.connect(self._update_dirty)
        for w in root.findChildren(QComboBox):
            w.currentIndexChanged.connect(self._update_dirty)
        for w in root.findChildren(QCheckBox):
            w.toggled.connect(self._update_dirty)

    def is_dirty(self) -> bool:
        return self._collect() != self.settings

    def _update_dirty(self, *_) -> None:
        if not hasattr(self, "dirty_label"):
            return  # noch im Aufbau
        dirty = self.is_dirty()
        self.dirty_label.setText(theme.status_html("warning", "Ungespeicherte Änderungen") if dirty else
                                 "Alle Änderungen sind gespeichert.")

    def _collect(self) -> Settings:
        return replace(
            self.settings,
            archive_dir=self.archive.value() or "archiv", work_dir=self.work.value() or "arbeit",
            log_dir=self.logs.value() or "logs", chapter_minutes=self.chapter_minutes.value(),
            cover_second=self.cover_second.value(), max_retries=self.max_retries.value(),
            cover_frame_count=self.frame_count.value(),
            chapter_image_caption=self.chapter_caption.isChecked(),
            auto_add_unique=self.auto_add.isChecked(), codec=self.codec.currentData(),
            bitrate_kbps=self.bitrate.value(), strategy=self.strategy.currentData(), mono=self.mono.isChecked(),
            loudnorm=self.loudnorm.isChecked(), loudnorm_dynamic=self.loudnorm_dynamic.isChecked(),
            search_source=self.search_source.currentData(),
            dns_mode=self.dns_mode.currentData(), album_field=self.album_field.currentData(),
        )

    #: Beispielsendung für die Vorschau des Album-Felds (echter Mediathek-Fall)
    _EXAMPLE_TOPIC = "Geschichte - Das 20. Jahrhundert"
    _EXAMPLE_TITLE = "Durch Mord zur absoluten Macht - Hitler dezimiert die SA (Audiodeskription)"

    def _update_album_example(self, *_):
        """Vorschau: Was steht mit der gewählten Einstellung im Album-Feld?"""
        value = tagging.album_value(self.album_field.currentData(), self._EXAMPLE_TOPIC, self._EXAMPLE_TITLE)
        self.album_example.setText(f"„{value}“")
        self.album_example.updateGeometry()

    def save(self):
        s = self._collect()
        try:
            s.ensure_dirs()
            save_settings(s)
        except OSError as e:
            QMessageBox.warning(self, "Einstellungen", f"Speichern fehlgeschlagen:\n{e}")
            return
        self.settings = s
        self.saved.emit(s)
        # Rückmeldung in der Fußleiste und Statuszeile statt eines Meldungsfensters
        self.dirty_label.setText(theme.status_html("ok", "Gespeichert."))

    def _test_dns(self):
        """System-DNS, Cloudflare und Quad9 nacheinander testen (im Hintergrund)."""

        def work(_r):
            lines = []
            for provider in ("system", "cloudflare", "quad9"):
                try:
                    lines.append("✓ " + dns.test_provider(provider))
                except Exception as e:
                    lines.append(f"✕ {dns.PROVIDER_NAMES.get(provider, 'System-DNS')}: {e}")
            return "\n".join(lines)

        run_in_background(work, lambda m: QMessageBox.information(self, "DNS-Test", m),
                          lambda m: QMessageBox.warning(self, "DNS-Test", m))


__all__ = ["SettingsTab"]
