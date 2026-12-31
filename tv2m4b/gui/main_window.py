"""Hauptfenster: verbindet Suche, Warteliste, Archiv, Einstellungen und die Pipeline."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QKeySequence
from PySide6.QtWidgets import QMainWindow, QMessageBox

from .. import APP_LONG_NAME, APP_NAME, __version__
from ..app_paths import find_tool, manual_path
from ..config import Settings
from ..logging_setup import current_log_file, setup_logging
from ..pipeline import Event, Pipeline, QueueStore
from ..tagging import read_known_keys
from .archive_tab import ArchiveTab
from .import_dialog import ImportDialog
from .queue_tab import QueueTab
from .search_tab import SearchTab
from .settings_tab import SettingsTab
from .webdav_tab import WebDavTab
from .abs_tab import AbsTab
from .theme import PageStack
from .widgets import LogDialog

log = logging.getLogger(__name__)


class PipelineBridge(QObject):
    """Leitet Ereignisse der Hintergrund-Threads thread-sicher in den GUI-Thread weiter."""

    event = Signal(object)


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.setWindowTitle(f"{APP_NAME} {__version__} – {APP_LONG_NAME}")
        # Wunschgröße, aber nie größer als der sichtbare Bildschirm (13″-MacBook: 1470 × ~880 Punkt)
        screen = QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen is not None else None
        self.resize(min(1250, geo.width() - 40) if geo else 1250, min(850, geo.height() - 40) if geo else 850)

        self.store = QueueStore(settings.work_path)
        self.bridge = PipelineBridge()
        self.bridge.event.connect(self._on_event, Qt.ConnectionType.QueuedConnection)
        self.pipeline = Pipeline(self.store, lambda: self.settings, self.bridge.event.emit)
        self._archived_ids: set[str] = set()

        # Navigation: Seitenleiste mit Abschnitten statt Reiterleiste (seit 0.3.0, siehe theme.py).
        # ``self.tabs`` behält den Namen und die Methoden von QTabWidget.
        self.tabs = PageStack()
        self.setCentralWidget(self.tabs)
        self.search_tab = SearchTab(settings, self._known_ids)
        self.queue_tab = QueueTab(self.store)
        self.archive_tab = ArchiveTab(settings)
        self.webdav_tab = WebDavTab(settings)
        self.abs_tab = AbsTab(settings)
        self.settings_tab = SettingsTab(settings)
        self.tabs.addSection("Hörbücher erstellen")
        self.tabs.addTab(self.search_tab, "Suche", "search",
                         "Sendungen in den Mediatheken finden und für die Warteliste vormerken.")
        self.tabs.addTab(self.queue_tab, "Warteliste", "queue",
                         "Vorgemerkte Sendungen und eigene Videos in Hörbücher umwandeln.")
        self.tabs.addTab(self.archive_tab, "Archiv", "archive",
                         "Fertige Hörbücher bearbeiten und zur Veröffentlichung freigeben.")
        self.tabs.addSection("Veröffentlichen")
        self.tabs.addTab(self.webdav_tab, "WebDAV", "cloud",
                         "Freigegebene Hörbücher auf einen WebDAV-Server hochladen.")
        self.tabs.addTab(self.abs_tab, "Audiobookshelf", "headphones",
                         "Freigegebene Hörbücher mit einem Audiobookshelf-Server abgleichen.")
        self.tabs.addSection("Programm")
        self.tabs.addTab(self.settings_tab, "Einstellungen", "settings",
                         "Ordner, Verarbeitung, Metadaten, Audioformat und Netzwerk.")

        self.search_tab.add_requested.connect(self._add_to_queue)
        self.search_tab.status.connect(self._status)
        self.queue_tab.start_requested.connect(self.start)
        self.queue_tab.stop_requested.connect(self.pipeline.stop)
        self.queue_tab.retry_requested.connect(self.retry)
        self.queue_tab.retry_groups_requested.connect(self.retry)
        self.queue_tab.import_requested.connect(self.import_videos)
        self.queue_tab.status.connect(self._status)
        self.queue_tab.search_requested.connect(self._search_for)
        self.queue_tab.counts_changed.connect(self._update_queue_badge)
        self.archive_tab.status.connect(self._status)
        self.archive_tab.archive_changed.connect(self._scan_archive_ids)
        self.archive_tab.default_cover_style.connect(self._save_cover_style)
        self.settings_tab.saved.connect(self._settings_saved)
        # Freigaben: Archiv und WebDAV-Reiter halten sich gegenseitig aktuell
        for target in (self.webdav_tab, self.abs_tab):
            self.archive_tab.releases_changed.connect(target.refresh)
            self.archive_tab.archive_changed.connect(target.refresh)
            target.releases_changed.connect(self.archive_tab.refresh)
            target.status.connect(self._status)
            target.settings_saved.connect(self._settings_saved)
        self.settings_tab.apply_album_field.connect(self._apply_album_field)
        self.settings_tab.about_requested.connect(self._about)

        # Menü
        m = self.menuBar().addMenu("Ablage")
        self.import_action = QAction("Eigene Videos importieren …", self)
        self.import_action.setShortcut(QKeySequence.StandardKey.Open)  # ⌘O
        self.import_action.triggered.connect(lambda: self.import_videos([]))
        m.addAction(self.import_action)
        act = QAction("Protokoll anzeigen", self)
        act.setShortcut(QKeySequence("Ctrl+L"))
        act.triggered.connect(lambda: LogDialog(current_log_file(), self).exec())
        m.addAction(act)
        # Darstellung → Seiten wechseln mit ⌘1 … ⌘6 (Reihenfolge wie in der Seitenleiste)
        view_menu = self.menuBar().addMenu("Darstellung")
        for i in range(self.tabs.count()):
            nav = QAction(self.tabs.tabText(i), self)
            nav.setShortcut(QKeySequence(f"Ctrl+{i + 1}"))
            nav.triggered.connect(lambda _=False, k=i: self.tabs.setCurrentIndex(k))
            view_menu.addAction(nav)
        help_menu = self.menuBar().addMenu("Hilfe")
        manual = QAction(f"{APP_NAME}-Benutzerhandbuch", self)
        manual.setShortcut(QKeySequence.StandardKey.HelpContents)  # ⌘? wie in anderen Mac-Apps
        manual.triggered.connect(self.open_manual)
        help_menu.addAction(manual)
        self.manual_action = manual
        about = QAction(f"Über {APP_NAME}", self)
        # Mac-Konvention: steht im Programm-Menü „tv2m4b“ (Qt verschiebt den Eintrag dorthin);
        # zusätzlich erreichbar über Einstellungen → „Über tv2m4b …“
        about.setMenuRole(QAction.MenuRole.AboutRole)
        about.triggered.connect(self._about)
        help_menu.addAction(about)

        self._scan_archive_ids()
        self.queue_tab.refresh()  # Zähler in der Seitenleiste setzen
        self._status("Bereit")
        self._check_tools()
        if self.store.has_open_work():
            self._status("Die Warteliste enthält unerledigte Einträge – mit „Abarbeitung starten / fortsetzen“ weitermachen.")

    # ------------------------------------------------------------------
    def open_manual(self) -> bool:
        """Benutzerhandbuch (PDF aus dem App-Bundle) im Standardprogramm öffnen, meist Vorschau."""
        path = manual_path()
        if path is None or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.information(self, "Benutzerhandbuch",
                                    "Das Benutzerhandbuch wurde nicht gefunden. Es liegt auch im DMG im Ordner "
                                    "„Dokumentation“.")
            return False
        return True

    def _update_queue_badge(self, n_open: int, n_done: int, n_failed: int):
        """Zähler neben „Warteliste“: offene Hörbücher, rot bei Fehlern."""
        if n_failed:
            self.tabs.set_badge(self.queue_tab, str(n_failed), "danger", f"{n_failed} Hörbuch/Hörbücher mit Fehlern")
        else:
            self.tabs.set_badge(self.queue_tab, str(n_open) if n_open else "", tip=f"{n_open} Hörbuch/Hörbücher offen")

    def _status(self, text: str):
        self.statusBar().showMessage(text)

    def _check_tools(self):
        missing = [t for t in ("ffmpeg", "ffprobe", "afconvert") if not find_tool(t)]
        if missing:
            QMessageBox.warning(self, "Werkzeuge fehlen",
                                "Folgende Programme wurden nicht gefunden: " + ", ".join(missing) +
                                "\n\nSuchen ist möglich, die Umwandlung aber nicht. Im fertigen App-Bundle sind "
                                "ffmpeg/ffprobe enthalten; in der Entwicklungsumgebung bitte scripts/fetch_ffmpeg.sh ausführen.")

    def _known_ids(self) -> set[str]:
        return self.store.queued_episode_ids() | self.store.queued_web_keys() | self._archived_ids

    def _scan_archive_ids(self):
        ids: set[str] = set()
        for f in self.archive_tab.files():
            ids.update(read_known_keys(f))
        self._archived_ids = ids
        self.search_tab.refresh_known()

    def _add_to_queue(self, episodes: list, as_group: bool, title: str):
        added = 0
        if as_group:
            added += bool(self.store.add_group(title, episodes))
        else:
            for e in episodes:
                added += bool(self.store.add_group(e.title, [e]))
        skipped = (1 if as_group else len(episodes)) - added
        self.queue_tab.refresh()
        self.search_tab.refresh_known()
        msg = f"{added} Hörbuch/Hörbücher zur Warteliste hinzugefügt"
        if skipped:
            msg += f" ({skipped} waren schon in der Warteliste)"
        self._status(msg)

    def import_videos(self, paths: list) -> None:
        """Eigene Videodateien importieren (Knopf, ⌘O oder Finder-Drop auf die Warteliste)."""
        dlg = ImportDialog(paths, self.store.queued_episode_ids(), self._archived_ids, self)
        accepted, books = dlg.exec(), dlg.result_books()
        dlg.deleteLater()
        if not accepted:
            return
        added = sum(bool(self.store.add_group(title, episodes)) for title, episodes in books)
        self.tabs.setCurrentWidget(self.queue_tab)
        self.queue_tab.refresh()
        self._status(f"{added} Hörbuch/Hörbücher aus eigenen Videos zur Warteliste hinzugefügt")

    def _save_cover_style(self, style_json: str):
        """Standard-Coverstil für neue Hörbücher in der INI-Datei speichern."""
        from ..config import save_settings

        self.settings.cover_style = style_json
        self.settings_tab.settings.cover_style = style_json  # sonst überschreibt der Einstellungs-Reiter ihn
        save_settings(self.settings)
        self._status("Standard-Coverstil gespeichert")

    def _apply_album_field(self, mode: str):
        """Einstellungen → „Auf vorhandene Hörbücher anwenden …“: im Archiv ausführen (Fortschritt dort)."""
        self.tabs.setCurrentWidget(self.archive_tab)
        self.archive_tab.update_album_field(selected_only=False, mode=mode)

    def _search_for(self, text: str):
        """Suche (z. B. nach fehlenden Folgen einer Serie) im Reiter „Suche“ ausführen."""
        self.tabs.setCurrentWidget(self.search_tab)
        self.search_tab.query.setText(text)
        self.search_tab.search()

    def start(self):
        if not self.store.has_open_work():
            self._status("Die Warteliste enthält nichts zu tun.")
            return
        self.settings.ensure_dirs()
        self.pipeline.start()
        self.queue_tab.set_running(True)
        self._status("Abarbeitung läuft …")

    def retry(self, gids: list | None = None):
        """Fehlgeschlagene zurücksetzen – alle oder nur die angegebenen Hörbücher."""
        n = self.store.retry(gids or None)
        self.queue_tab.refresh()
        self._status(f"{n} Eintrag/Einträge zurückgesetzt")
        if n:
            self.start()

    def _settings_saved(self, s: Settings):
        old_work = self.settings.work_path
        self.settings = s
        setup_logging(s.log_path)
        from .. import dns

        dns.install(s.dns_mode)
        self.search_tab.update_settings(s)
        self.archive_tab.update_settings(s)
        self.webdav_tab.update_settings(s)
        self.abs_tab.update_settings(s)
        self.settings_tab.settings = s  # sonst schriebe „Einstellungen speichern“ alte WebDAV-Werte zurück
        if s.work_path != old_work:
            if self.pipeline.running:
                QMessageBox.information(self, "Arbeitsordner",
                                        "Der neue Arbeitsordner wird nach dem nächsten Programmstart verwendet.")
            else:
                self.store = QueueStore(s.work_path)
                self.pipeline.store = self.store
                self.queue_tab.store = self.store
                self.queue_tab.refresh()
        self._status("Einstellungen gespeichert")

    def _on_event(self, ev: Event):
        if ev.kind == "progress":
            self.queue_tab.set_progress(ev.job_id or ev.group_id, ev.text, ev.fraction)
        elif ev.kind == "changed":
            self.queue_tab.refresh()
        elif ev.kind == "finished":
            self.queue_tab.refresh()
            self.archive_tab.refresh()
            self._status(f"Fertig: {ev.text}")
        elif ev.kind in ("error", "message"):
            self.queue_tab.refresh()
            self._status(ev.text)
        elif ev.kind == "idle":
            self.queue_tab.set_running(False)
            self.queue_tab.refresh()
            self.archive_tab.refresh()
            failed = sum(1 for g in self.store.groups for j in g.jobs if j.state.name == "FAILED") + sum(
                1 for g in self.store.groups if g.state.name == "FAILED")
            self._status("Abarbeitung beendet" + (f" – {failed} Fehler, siehe Warteliste" if failed else ""))

    def _about(self):
        """Über-Dialog: Version, Projekt-Link, Lizenzen, Haftungsausschluss, Diagnose (about_dialog.py)."""
        from .about_dialog import AboutDialog

        AboutDialog(self, self.settings, current_log_file()).exec()

    def closeEvent(self, event):
        if self.pipeline.running:
            ans = QMessageBox.question(self, "Beenden",
                                       "Die Abarbeitung läuft noch. Jetzt beenden?\n"
                                       "Sie kann beim nächsten Start fortgesetzt werden.")
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.pipeline.stop()
            for t in list(self.pipeline._threads):
                t.join(timeout=10)
        self.store.save()
        event.accept()
