"""Reiter „WebDAV“: Verbindung, Freigaben und Abgleich mit dem WebDAV-Server.

Seit 0.2.12 ein eigener Reiter (vorher Teil von Archiv und Einstellungen), aufgebaut wie
der spätere Reiter „Audiobookshelf“:

* oben die **Verbindung** (Server, Benutzer, Passwort, Zielordner, Test, Speichern),
* darunter die **Abgleichstabelle**: alle Hörbücher des Archivs mit Freigabe-Haken und
  Zustand am Ziel, dazu Dateien, die nur auf dem Server liegen,
* unten **Abgleichen**, **Freigegebene hochladen** und **Abbrechen**.

Hochgeladen werden nur Hörbücher, die für WebDAV **freigegeben** sind (Statusdatei im
Archiv, siehe ``release_state``). Freigeben lässt sich hier oder im Archiv. Auf dem
Server wird nie etwas gelöscht.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..config import Settings, get_password, save_settings, set_password
from ..release_state import ReleaseStore
from ..webdav import RemoteFile, WebDavClient, remote_state
from . import theme
from .widgets import CheckBoxDelegate, form_layout, format_size, info_label, run_in_background

log = logging.getLogger(__name__)

TARGET = "webdav"
C_NAME, C_RELEASE, C_STATE, C_SIZE = range(4)

#: Zustand (freigegeben?, Zustand am Ziel) → Anzeigetext. Zustand am Ziel: ``remote_state`` bzw. None = nicht abgeglichen.
STATE_TEXT = {
    (True, None): "freigegeben – noch nicht abgeglichen",
    (True, "fehlt"): "neu – wird hochgeladen",
    (True, "veraltet"): "geändert – wird hochgeladen",
    (True, "vorhanden"): "✓ aktuell",
    (False, None): "nicht freigegeben",
    (False, "fehlt"): "nicht freigegeben",
    (False, "veraltet"): "auf dem Server (veraltet, nicht freigegeben)",
    (False, "vorhanden"): "auf dem Server (nicht freigegeben)",
}
ONLY_REMOTE = "nur auf dem Server"


class WebDavTab(QWidget):
    status = Signal(str)
    settings_saved = Signal(object)  # neue Settings nach „Speichern“
    releases_changed = Signal()  # Freigaben hier geändert → Archiv nachziehen

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self._remote: dict[str, RemoteFile] | None = None  # letzter Abgleich (None = noch keiner)
        self._cancel = threading.Event()
        self._filling = False
        layout = QVBoxLayout(self)

        # --- Verbindung ----------------------------------------------------
        g = QGroupBox("Verbindung")
        f = form_layout(g)
        self.dav_url = QLineEdit(settings.webdav_url)
        self.dav_user = QLineEdit(settings.webdav_user)
        self.dav_pw = QLineEdit(get_password(settings))
        self.dav_pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.dav_target = QLineEdit(settings.webdav_target)
        self.dav_keyring = QCheckBox("Passwort im macOS-Schlüsselbund speichern (sonst in der INI-Datei)")
        self.dav_keyring.setChecked(settings.webdav_use_keyring)
        f.addRow("Server-URL:", self.dav_url)
        f.addRow("Benutzername:", self.dav_user)
        f.addRow("Passwort:", self.dav_pw)
        f.addRow("Zielordner:", self.dav_target)
        f.addRow("", self.dav_keyring)
        row = QHBoxLayout()
        self.test_btn = theme.with_icon(QPushButton("Verbindung testen"), "test")
        self.test_btn.clicked.connect(self._test_webdav)
        self.save_btn = theme.with_icon(QPushButton("Verbindung speichern"), "save")
        self.save_btn.clicked.connect(self.save)
        row.addWidget(self.test_btn)
        row.addWidget(self.save_btn)
        row.addStretch(1)
        f.addRow("", row)
        # Ohne Umbruch: umbrechende Texte bekommen im Formular sonst zu viel/zu wenig Höhe (vgl. info_label)
        hint = theme.hint_label("Koofr: In den Koofr-Einstellungen unter „Passwörter“ ein App-Passwort für WebDAV "
                                "anlegen.", wrap=False)
        hint.setMinimumWidth(1)
        f.addRow("", hint)
        layout.addWidget(g)

        # --- Abgleich ------------------------------------------------------
        self.release_hint = theme.banner(QLabel(), "info")
        layout.addWidget(self.release_hint)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Datei", "Freigabe", "Zustand", "Größe"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(C_NAME, QHeaderView.ResizeMode.Stretch)
        for c in (C_RELEASE, C_STATE, C_SIZE):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setItemDelegateForColumn(C_RELEASE, CheckBoxDelegate(self.table))
        self.table.itemChanged.connect(self._item_changed)
        layout.addWidget(self.table, 1)
        self.empty = theme.EmptyState(self.table, "cloud", "Keine Hörbücher im Archiv",
                                      "Sobald Hörbücher fertig sind, lassen sie sich hier freigeben und hochladen.")

        bar = QHBoxLayout()
        self.compare_btn = theme.with_icon(QPushButton("WebDAV abgleichen"), "sync")
        self.compare_btn.setToolTip("Prüfen, welche freigegebenen Hörbücher auf dem Server fehlen oder geändert wurden")
        self.compare_btn.clicked.connect(self.compare_remote)
        self.upload_btn = theme.primary(QPushButton("Freigegebene hochladen"), "upload")
        self.upload_btn.setToolTip("Neue und geänderte freigegebene Hörbücher übertragen (auf dem Server wird nie "
                                   "etwas gelöscht)")
        self.upload_btn.clicked.connect(self.upload)
        self.cancel_btn = QPushButton("Abbrechen")
        self.cancel_btn.clicked.connect(self._cancel.set)
        self.cancel_btn.setEnabled(False)
        self.summary = theme.set_role(QLabel(), "count")
        self.summary.setMinimumWidth(1)  # lange Texte dürfen das Fenster nicht verbreitern
        for w in (self.compare_btn, self.upload_btn, self.cancel_btn):
            bar.addWidget(w)
        bar.addWidget(self.summary, 1)
        layout.addLayout(bar)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)
        self.refresh()

    # -- Einstellungen ---------------------------------------------------
    def update_settings(self, s: Settings) -> None:
        """Neue Einstellungen (z. B. anderer Archivordner) übernehmen – Abgleich ist danach ungültig."""
        changed_server = (s.webdav_url, s.webdav_user, s.webdav_target) != (
            self.settings.webdav_url, self.settings.webdav_user, self.settings.webdav_target)
        if changed_server or s.archive_path != self.settings.archive_path:
            self._remote = None
        self.settings = s
        self.refresh()

    def _collect(self) -> Settings:
        return replace(self.settings, webdav_url=self.dav_url.text().strip(), webdav_user=self.dav_user.text().strip(),
                       webdav_target=self.dav_target.text().strip().strip("/"),
                       webdav_use_keyring=self.dav_keyring.isChecked())

    def save(self) -> None:
        """Verbindungsdaten speichern (Passwort im Schlüsselbund bzw. in der INI)."""
        s = self._collect()
        where = set_password(s, self.dav_pw.text()) if self.dav_pw.text() or s.webdav_password_ini else "–"
        try:
            save_settings(s)
        except OSError as e:
            QMessageBox.warning(self, "WebDAV", f"Speichern fehlgeschlagen:\n{e}")
            return
        self.settings_saved.emit(s)  # Hauptfenster verteilt die neuen Einstellungen (auch an diesen Reiter)
        info = {"keyring": " Passwort liegt im Schlüsselbund.", "ini": " Passwort liegt in der INI-Datei."}.get(where, "")
        QMessageBox.information(self, "WebDAV", "Verbindung gespeichert." + info)

    def _test_webdav(self) -> None:
        s = self._collect()
        client = WebDavClient(s.webdav_url, s.webdav_user, self.dav_pw.text(), s.webdav_target)

        def work(_r):
            with client:
                return client.test()

        run_in_background(work, lambda m: QMessageBox.information(self, "WebDAV", m),
                          lambda m: QMessageBox.warning(self, "WebDAV", m))

    # -- Tabelle -----------------------------------------------------------
    def releases(self) -> ReleaseStore:
        return ReleaseStore(self.settings.archive_path)

    def files(self) -> list[Path]:
        p = self.settings.archive_path
        return sorted(p.glob("*.m4b"), key=lambda f: f.stat().st_mtime, reverse=True) if p.exists() else []

    def row_state(self, f: Path, released: bool) -> str:
        return STATE_TEXT[(released, None if self._remote is None else remote_state(f, self._remote))]

    def refresh(self) -> None:
        """Tabelle aus Archiv, Freigaben und letztem Abgleich neu aufbauen."""
        files = self.files()
        released = self.releases().released(TARGET)
        names = {f.name for f in files}
        only_remote = sorted(n for n in (self._remote or {}) if n not in names)
        self._filling = True
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(files) + len(only_remote))
        for r, f in enumerate(files):
            on = f.name in released
            name = QTableWidgetItem(f.name)
            name.setData(Qt.ItemDataRole.UserRole, f.name)
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
            check.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            check.setToolTip("Für WebDAV freigeben (geprüft und fertig)")
            state = QTableWidgetItem(self.row_state(f, on))
            if not on:
                state.setForeground(theme.color("text_secondary"))
            size = QTableWidgetItem(format_size(f.stat().st_size))
            for c, it in ((C_NAME, name), (C_RELEASE, check), (C_STATE, state), (C_SIZE, size)):
                self.table.setItem(r, c, it)
        for k, n in enumerate(only_remote):
            r = len(files) + k
            name = QTableWidgetItem(n)
            name.setForeground(theme.color("text_secondary"))
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)  # nicht freigebbar (fehlt lokal)
            state = QTableWidgetItem(ONLY_REMOTE)
            state.setForeground(theme.color("text_secondary"))
            for c, it in ((C_NAME, name), (C_RELEASE, check), (C_STATE, state),
                          (C_SIZE, QTableWidgetItem(format_size(self._remote[n].size)))):
                self.table.setItem(r, c, it)
        self.table.setSortingEnabled(True)
        self._filling = False
        self._update_summary(files, released)

    def _update_summary(self, files: list[Path], released: set[str]) -> None:
        local = {f.name for f in files}
        n_rel = len(released & local)
        if n_rel == 0:
            self.release_hint.setText(
                "<b>Noch keine Hörbücher für WebDAV freigegeben.</b> Hochgeladen werden nur freigegebene "
                "Hörbücher – Haken in der Spalte „Freigabe“ setzen (hier oder im Archiv, Spalte „WebDAV“).")
        else:
            self.release_hint.setText("Hochgeladen werden nur freigegebene Hörbücher. Auf dem Server wird nie etwas "
                                      "gelöscht.")
        # Ohne Freigaben ein deutliches Band, sonst nur ein leiser Hinweis
        theme.set_tone(self.release_hint, "info" if n_rel == 0 else "quiet")
        if self._remote is None:
            self.summary.setText(f"{n_rel} von {len(files)} freigegeben · noch nicht abgeglichen")
        else:
            todo = self.pending()
            self.summary.setText(f"{n_rel} von {len(files)} freigegeben · {len(todo)} hochzuladen · "
                                 f"{len(self._remote)} Datei(en) auf dem Server")
        self.summary.setToolTip(self.summary.text())

    def pending(self, remote: dict[str, RemoteFile] | None = None) -> list[Path]:
        """Freigegebene Hörbücher, die am Ziel fehlen oder veraltet sind."""
        remote = self._remote if remote is None else remote
        released = self.releases().released(TARGET)
        return [f for f in self.files() if f.name in released and remote_state(f, remote or {}) != "vorhanden"]

    def _item_changed(self, item: QTableWidgetItem) -> None:
        """Freigabe-Haken geklickt → Statusdatei, Zustand und Archiv nachziehen."""
        if self._filling or item.column() != C_RELEASE:
            return
        name = self.table.item(item.row(), C_NAME).data(Qt.ItemDataRole.UserRole)
        if not name:
            return
        self.releases().set_released([name], TARGET, item.checkState() == Qt.CheckState.Checked)
        self.refresh()
        self.releases_changed.emit()

    # -- Abgleich ----------------------------------------------------------
    def _client(self) -> WebDavClient | None:
        s = self.settings
        if not s.webdav_url or not s.webdav_user:
            QMessageBox.information(self, "WebDAV", "Bitte zuerst Server, Benutzer und Passwort eintragen und "
                                                    "„Verbindung speichern“.")
            return None
        return WebDavClient(s.webdav_url, s.webdav_user, get_password(s), s.webdav_target)

    def compare_remote(self) -> None:
        client = self._client()
        if client is None:
            return
        self.status.emit("WebDAV-Abgleich läuft …")

        def work(_r):
            with client:
                client.ensure_dir()
                return client.list_files()

        run_in_background(work, self._on_remote, lambda m: QMessageBox.warning(self, "WebDAV", m))

    def _on_remote(self, remote: dict) -> None:
        self._remote = remote
        self.refresh()
        self.status.emit(f"WebDAV: {len(remote)} Datei(en) am Ziel, {len(self.pending())} freigegebene noch nicht "
                         "oder nicht aktuell hochgeladen")

    def upload(self) -> None:
        released = self.releases().released(TARGET)
        if not any(f.name in released for f in self.files()):  # erst prüfen, dann verbinden
            QMessageBox.information(self, "WebDAV", "Es sind keine Hörbücher für WebDAV freigegeben.\n\n"
                                                    "Freigeben: Haken in der Spalte „Freigabe“ (hier oder im Archiv).")
            return
        client = self._client()
        if client is None:
            return
        self._cancel.clear()
        self.upload_btn.setEnabled(False)
        self.compare_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        result: dict = {}

        def work(report):
            uploaded = []
            with client:
                client.ensure_dir()
                todo = self.pending(client.list_files())
                for i, f in enumerate(todo):
                    for attempt in range(3):  # einfache Wiederholung bei Netzwerkfehlern
                        try:
                            client.upload(f, self._cancel, lambda x, i=i, f=f: report((i + x) / len(todo), f.name))
                            uploaded.append(f.name)
                            break
                        except Exception as e:
                            if self._cancel.is_set() or attempt == 2:
                                raise
                            log.warning("Upload %s fehlgeschlagen (%s) – neuer Versuch", f.name, e)
                result["remote"] = client.list_files()
            return uploaded

        def done(uploaded):
            self._finish_upload()
            self._remote = result.get("remote", self._remote)
            self.refresh()
            msg = (f"{len(uploaded)} Datei(en) hochgeladen." if uploaded
                   else "Alle freigegebenen Hörbücher sind bereits aktuell auf dem WebDAV-Ziel.")
            self.status.emit(msg)
            QMessageBox.information(self, "WebDAV", msg)

        def failed(msg):
            self._finish_upload()
            QMessageBox.warning(self, "WebDAV", f"Upload fehlgeschlagen:\n{msg}")

        def progress(frac, name):
            self.progress.setValue(int(frac * 100))
            self.progress.setFormat(f"{name} – %p %")

        run_in_background(work, done, failed, progress)

    def _finish_upload(self) -> None:
        self.upload_btn.setEnabled(True)
        self.compare_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.progress.setVisible(False)
