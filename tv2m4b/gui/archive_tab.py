"""Reiter „Archiv“: fertige Hörbücher, Metadaten bearbeiten, Cover gestalten, Freigaben.

Der Dialog „Metadaten bearbeiten“ steht in ``metadata_dialog.py``. Der Abgleich mit
WebDAV ist seit 0.2.12 ein eigener Reiter (``webdav_tab.py``); hier werden die Hörbücher
nur **freigegeben** (Spalten WebDAV, ABS und Beide, Statusdatei ``release_state``).
"""

from __future__ import annotations

import logging
import subprocess
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QProgressBar, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .. import cover_cache
from ..config import Settings
from ..release_state import TARGETS, ReleaseStore
from .metadata_dialog import TABLE_CHARS, ImageViewer, MetadataDialog  # noqa: F401 – auch für ältere Importe
from . import theme
from .widgets import CheckBoxDelegate, copy_text, format_duration, format_size, run_in_background

log = logging.getLogger(__name__)

#: Spalten der Archivtabelle; die Freigabe-Spalten tragen das Ziel bzw. „both“ als Spaltendaten
C_NAME, C_SIZE, C_DURATION, C_CREATED, C_WEBDAV, C_ABS, C_BOTH = range(7)
RELEASE_COLUMNS = {C_WEBDAV: "webdav", C_ABS: "abs", C_BOTH: "both"}
RELEASE_TIPS = {
    C_WEBDAV: "Für WebDAV freigeben (geprüft und fertig) – hochgeladen wird im Reiter „WebDAV“",
    C_ABS: "Für Audiobookshelf freigeben (geprüft und fertig)",
    C_BOTH: "Für WebDAV und Audiobookshelf freigeben – halb gefüllt: nur für eins von beiden",
}


class ArchiveTab(QWidget):
    status = Signal(str)
    archive_changed = Signal()
    releases_changed = Signal()  # Freigaben hier geändert → Reiter WebDAV/ABS nachziehen
    default_cover_style = Signal(str)  # neuer Standard-Coverstil (JSON)

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self._filling = False  # Tabelle wird gerade gefüllt (Haken-Änderungen dann ignorieren)
        self._album_running = False  # „Album-Feld aktualisieren“ läuft
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        self.path_label = theme.hint(QLabel())
        self.path_label.setMinimumWidth(1)  # langer Pfad darf das Fenster nicht verbreitern
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        top.addWidget(self.path_label, 1)
        b = theme.with_icon(QPushButton("Aktualisieren"), "refresh")
        b.clicked.connect(self.refresh)
        top.addWidget(b)
        layout.addLayout(top)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Datei", "Größe", "Dauer", "Erstellt", "WebDAV", "ABS", "Beide"])
        for col, tip in RELEASE_TIPS.items():
            self.table.horizontalHeaderItem(col).setToolTip(tip)
            # Häkchen selbst zeichnen (macOS 27 zeichnet sie sonst nur in der ersten Zeile, siehe widgets)
            self.table.setItemDelegateForColumn(col, CheckBoxDelegate(self.table))
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemChanged.connect(self._item_changed)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setSortingEnabled(True)
        self.table.doubleClicked.connect(self.show_metadata)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        layout.addWidget(self.table, 1)
        self.empty = theme.EmptyState(self.table, "archive", "Noch keine Hörbücher im Archiv",
                                      "Fertige Hörbücher erscheinen hier, sobald die Warteliste abgearbeitet ist.")

        # Buttons als Raster in zwei Zeilen, Zusammengehöriges untereinander. Eine einzige
        # Zeile war breiter als der Bildschirm eines 13″-MacBook (Qt lässt das Fenster nie
        # schmaler werden als die breiteste Zeile). Test: test_layout.py
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(10)  # Luft zwischen den übereinanderliegenden Knöpfen

        def button(label: str, fn, tip: str = "") -> QPushButton:
            b = QPushButton(label)
            b.clicked.connect(fn)
            if tip:
                b.setToolTip(tip)
            return b

        self.meta_btn = button("Metadaten bearbeiten …", self.show_metadata,
                               "Titel, Album, Kapitel usw. ansehen und ändern; Bilder und Transkript ansehen")
        self.reveal_btn = button("Im Finder zeigen", self.reveal)
        self.cover_btn = button("Cover gestalten …", self.edit_cover)
        self.cleanup_btn = button("Cover-Daten aufräumen …", self.cleanup_cover_data,
                                  "Lokal gespeicherte Cover-Bilder von Hörbüchern löschen, die nicht mehr im Archiv sind")
        for col, (top_btn, bottom_btn) in enumerate(((self.meta_btn, self.reveal_btn),
                                                     (self.cover_btn, self.cleanup_btn))):
            grid.addWidget(top_btn, 0, col)
            grid.addWidget(bottom_btn, 1, col)
        for btn, name in ((self.meta_btn, "pencil"), (self.reveal_btn, "reveal"), (self.cover_btn, "image"),
                          (self.cleanup_btn, "broom")):
            theme.with_icon(btn, name)
        hint = theme.hint_label("Freigeben mit den Haken rechts (WebDAV, ABS, Beide). Hochgeladen wird in den "
                                "Bereichen „WebDAV“ und „Audiobookshelf“.")
        grid.addWidget(hint, 0, 2, 2, 1)
        grid.setColumnStretch(2, 1)
        layout.addLayout(grid)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)
        self.refresh()

    def update_settings(self, s: Settings):
        self.settings = s
        self.refresh()

    def releases(self) -> ReleaseStore:
        """Freigaben des aktuellen Archivordners (bei jedem Zugriff frisch von der Platte)."""
        return ReleaseStore(self.settings.archive_path)

    def files(self) -> list[Path]:
        p = self.settings.archive_path
        return sorted(p.glob("*.m4b"), key=lambda f: f.stat().st_mtime, reverse=True) if p.exists() else []

    def refresh(self):
        self.path_label.setText(f"Ordner: {self.settings.archive_path}")
        self.path_label.setToolTip(str(self.settings.archive_path))
        files = self.files()
        store = self.releases()
        self._filling = True
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(files))
        for r, f in enumerate(files):
            st = f.stat()
            name = QTableWidgetItem(f.name)
            name.setData(Qt.ItemDataRole.UserRole, str(f))
            self.table.setItem(r, 0, name)
            size = QTableWidgetItem(format_size(st.st_size))
            size.setData(Qt.ItemDataRole.UserRole + 1, st.st_size)
            self.table.setItem(r, 1, size)
            try:
                from mutagen.mp4 import MP4

                dur = format_duration(MP4(f).info.length)
            except Exception:
                dur = "?"
            self.table.setItem(r, 2, QTableWidgetItem(dur))
            self.table.setItem(r, 3, QTableWidgetItem(datetime.fromtimestamp(st.st_mtime).strftime("%d.%m.%Y %H:%M")))
            for col in RELEASE_COLUMNS:
                it = QTableWidgetItem()
                it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
                it.setToolTip(RELEASE_TIPS[col])
                self.table.setItem(r, col, it)
            self._show_release(r, store.is_released(f.name, "webdav"), store.is_released(f.name, "abs"))
        self.table.setSortingEnabled(True)
        self._filling = False
        self._auto_cleanup(files)
        self.archive_changed.emit()

    # -- Freigaben ---------------------------------------------------------
    def _show_release(self, row: int, webdav: bool, abs_: bool) -> None:
        """Haken einer Zeile setzen; „Beide“ ist halb gefüllt, wenn nur ein Ziel freigegeben ist."""
        was, self._filling = self._filling, True
        on = Qt.CheckState.Checked
        off = Qt.CheckState.Unchecked
        self.table.item(row, C_WEBDAV).setCheckState(on if webdav else off)
        self.table.item(row, C_ABS).setCheckState(on if abs_ else off)
        self.table.item(row, C_BOTH).setCheckState(
            on if webdav and abs_ else Qt.CheckState.PartiallyChecked if webdav or abs_ else off)
        self._filling = was

    def _item_changed(self, item: QTableWidgetItem) -> None:
        """Haken geklickt → Statusdatei ändern. „Beide“: an (auch aus „halb“) = beide frei, aus = keins."""
        if self._filling or item.column() not in RELEASE_COLUMNS:
            return
        name_item = self.table.item(item.row(), C_NAME)
        if name_item is None:
            return
        name = Path(name_item.data(Qt.ItemDataRole.UserRole)).name
        on = item.checkState() != Qt.CheckState.Unchecked
        target = RELEASE_COLUMNS[item.column()]
        self.set_released([name], list(TARGETS) if target == "both" else [target], on)

    def set_released(self, names: list[str], targets: list[str], on: bool) -> None:
        """Freigabe für ``targets`` setzen bzw. zurücknehmen und die Haken nachziehen."""
        store = self.releases()
        for t in targets:
            store.set_released(names, t, on, save=False)
        store.save()
        rows = {Path(self.table.item(r, C_NAME).data(Qt.ItemDataRole.UserRole)).name: r
                for r in range(self.table.rowCount())}
        for n in names:
            if n in rows:
                self._show_release(rows[n], store.is_released(n, "webdav"), store.is_released(n, "abs"))
        what = " und ".join(TARGETS[t] for t in targets)
        self.status.emit(f"{len(names)} Hörbuch/Hörbücher für {what} {'freigegeben' if on else 'nicht mehr freigegeben'}")
        self.releases_changed.emit()

    # -- lokale Cover-Daten ------------------------------------------------
    def _auto_cleanup(self, files: list[Path]):
        """Cover-Daten von Hörbüchern löschen, die aus *diesem* Archivordner verschwunden sind."""
        root = cover_cache.cache_root(self.settings.work_path)
        if not self.settings.archive_path.is_dir():
            return
        try:
            rep = cover_cache.find_orphans(root, files, only_archive_dir=self.settings.archive_path)
            if rep.orphans:
                cover_cache.delete(rep.orphans)
                self.status.emit(f"Cover-Daten von {len(rep.orphans)} gelöschten Hörbüchern entfernt "
                                 f"({rep.orphan_bytes / 1e6:.1f} MB)".replace(".", ","))
            self.cleanup_btn.setToolTip(f"Lokale Cover-Daten: {(rep.total_bytes - rep.orphan_bytes) / 1e6:.1f} MB"
                                        .replace(".", ",") + " – Klick löscht Daten zu nicht mehr vorhandenen Hörbüchern")
        except OSError as e:
            log.warning("Cover-Daten nicht prüfbar: %s", e)

    def cleanup_cover_data(self):
        """Alle Cover-Daten ohne zugehöriges Hörbuch im aktuellen Archiv löschen (auch aus anderen Archivordnern)."""
        root = cover_cache.cache_root(self.settings.work_path)
        rep = cover_cache.find_orphans(root, self.files())
        mb = lambda n: f"{n / 1e6:.1f} MB".replace(".", ",")  # noqa: E731
        if not rep.orphans:
            QMessageBox.information(self, "Cover-Daten", f"Nichts aufzuräumen. Lokale Cover-Daten: {rep.kept} "
                                    f"Hörbuch/Hörbücher, {mb(rep.total_bytes)}.")
            return
        ans = QMessageBox.question(self, "Cover-Daten aufräumen",
                                   f"{len(rep.orphans)} Einträge ({mb(rep.orphan_bytes)}) gehören zu keinem Hörbuch "
                                   f"im aktuellen Archiv und werden gelöscht.\n\nBehalten werden {rep.kept} "
                                   "Einträge. Fortfahren?")
        if ans == QMessageBox.StandardButton.Yes:
            cover_cache.delete(rep.orphans)
            self.status.emit(f"{len(rep.orphans)} Cover-Daten-Einträge gelöscht ({mb(rep.orphan_bytes)})")

    def _selected_file(self) -> Path | None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            QMessageBox.information(self, "Archiv", "Bitte zuerst eine Datei auswählen.")
            return None
        return Path(self.table.item(rows[0].row(), 0).data(Qt.ItemDataRole.UserRole))

    def show_metadata(self, *_):
        """Dialog „Metadaten bearbeiten“ für die gewählte Datei."""
        f = self._selected_file()
        if f is None:
            return
        try:
            dlg = MetadataDialog(f, self, album_mode=self.settings.album_field,
                                 caption_default=self.settings.chapter_image_caption,
                                 edit_cover=lambda path, parent: self.edit_cover_for(path, parent))
        except Exception as e:
            log.exception("Metadaten nicht lesbar")
            QMessageBox.warning(self, "Metadaten", f"Datei konnte nicht gelesen werden:\n{e}")
            return
        dlg.exec()
        if dlg.saved_any:
            self.refresh()
            self.status.emit(f"Gespeichert: {f.name} (freigegebene Ziele werden beim nächsten Abgleich aktualisiert)")

    def edit_cover(self, *_):
        """Cover-Editor für die gewählte Datei öffnen (Button/Kontextmenü im Archiv)."""
        f = self._selected_file()
        if f is not None and self.edit_cover_for(f, self):
            self.refresh()

    def edit_cover_for(self, f: Path, parent: QWidget) -> bool:
        """Cover-Editor für ``f`` öffnen – auch aus dem Metadaten-Dialog. ``True`` = neues Cover gespeichert."""
        from .cover_editor import CoverEditorDialog

        try:
            dlg = CoverEditorDialog(f, cover_cache.cache_root(self.settings.work_path), parent)
        except Exception as e:
            log.exception("Cover-Editor konnte nicht geöffnet werden")
            QMessageBox.warning(parent, "Cover", f"Datei konnte nicht gelesen werden:\n{e}")
            return False
        dlg.default_style_saved.connect(self.default_cover_style)
        if dlg.exec():
            self.status.emit(f"Neues Cover gespeichert: {f.name} (freigegebene Ziele werden beim nächsten Abgleich "
                             "aktualisiert)")
            return True
        return False

    def _context_menu(self, pos):
        menu = self.build_context_menu(pos)
        if menu is not None:
            menu.exec(self.table.viewport().mapToGlobal(pos))

    def build_context_menu(self, pos):
        """Kontextmenü für die Position ``pos`` aufbauen (getrennt vom Anzeigen → testbar)."""
        from PySide6.QtWidgets import QMenu

        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return None
        if not self.table.selectionModel().isRowSelected(idx.row(), idx.parent()):
            self.table.selectRow(idx.row())  # Mehrfachauswahl beim Rechtsklick erhalten
        files = self.selected_files()
        menu = QMenu(self)
        menu.addAction("Metadaten bearbeiten …", self.show_metadata)
        menu.addAction(theme.icon("image"), "Cover gestalten …", self.edit_cover)
        menu.addAction("Im Finder zeigen", self.reveal)
        menu.addSeparator()
        menu.addAction("Dateiname kopieren" if len(files) == 1 else f"Dateinamen kopieren ({len(files)})",
                       lambda: copy_text("\n".join(f.name for f in files)))
        menu.addAction("Pfad kopieren" if len(files) == 1 else f"Pfade kopieren ({len(files)})",
                       lambda: copy_text("\n".join(str(f) for f in files)))
        menu.addSeparator()
        names = [f.name for f in files]
        n = f" ({len(names)})" if len(names) > 1 else ""
        rel = menu.addMenu(f"Freigeben{n}")
        rel.addAction("für WebDAV", lambda: self.set_released(names, ["webdav"], True))
        rel.addAction("für Audiobookshelf", lambda: self.set_released(names, ["abs"], True))
        rel.addAction("für beide", lambda: self.set_released(names, list(TARGETS), True))
        unrel = menu.addMenu(f"Freigabe zurücknehmen{n}")
        unrel.addAction("für WebDAV", lambda: self.set_released(names, ["webdav"], False))
        unrel.addAction("für Audiobookshelf", lambda: self.set_released(names, ["abs"], False))
        unrel.addAction("für beide", lambda: self.set_released(names, list(TARGETS), False))
        menu.addSeparator()
        menu.addAction(f"Album-Feld nach Einstellung aktualisieren ({len(files)}) …",
                       lambda: self.update_album_field(selected_only=True))
        return menu

    def selected_files(self) -> list[Path]:
        return [Path(self.table.item(i.row(), 0).data(Qt.ItemDataRole.UserRole))
                for i in self.table.selectionModel().selectedRows()]

    # -- Album-Feld --------------------------------------------------------
    def update_album_field(self, selected_only: bool, mode: str | None = None):
        """Album-Feld (``©alb``) der gewählten bzw. aller Hörbücher nach der Einstellung neu setzen.

        Aufruf über das Kontextmenü (markierte Dateien) oder aus den Einstellungen
        („Auf vorhandene Hörbücher anwenden …“, alle Dateien, ``mode`` = gewählte Variante).

        Ändert nur Metadaten (mutagen), Ton, Kapitel und Cover bleiben unberührt.
        Geänderte Dateien gelten danach beim Abgleich (WebDAV, ABS) als „geändert“.
        """
        from ..tagging import ALBUM_MODES, update_album

        files = self.selected_files() if selected_only else self.files()
        if not files:
            QMessageBox.information(self, "Album-Feld", "Keine Hörbücher ausgewählt.")
            return
        mode = mode or self.settings.album_field
        label = ALBUM_MODES.get(mode, mode)
        ans = QMessageBox.question(
            self, "Album-Feld aktualisieren",
            f"Album-Feld von {len(files)} Hörbuch/Hörbüchern auf „{label}“ setzen?\n\n"
            "Nur die Metadaten werden geändert. Das Thema bleibt in Gruppierung und TV-Sendung erhalten. "
            "Freigegebene Hörbücher werden beim nächsten Abgleich erneut übertragen.")
        if ans != QMessageBox.StandardButton.Yes:
            return
        if self._album_running:
            QMessageBox.information(self, "Album-Feld", "Das Album-Feld wird gerade schon aktualisiert.")
            return
        self._album_running = True

        def work(report):
            changed, errors = 0, []
            for i, f in enumerate(files):
                report(i / len(files), f.name)
                try:
                    old, new = update_album(f, mode)
                    if old != new:
                        changed += 1
                        log.info("Album-Feld %s: „%s“ → „%s“", f.name, old, new)
                except Exception as e:  # einzelne defekte Datei soll den Rest nicht aufhalten
                    log.exception("Album-Feld von %s nicht änderbar", f)
                    errors.append(f"{f.name}: {e}")
            return changed, errors

        def done(result):
            changed, errors = result
            self._album_running = False
            self.progress.setVisible(False)
            self.refresh()
            msg = f"Album-Feld bei {changed} von {len(files)} Hörbuch/Hörbüchern geändert."
            self.status.emit(msg)
            if errors:
                QMessageBox.warning(self, "Album-Feld", msg + "\n\nFehler:\n" + "\n".join(errors[:10]))
            else:
                QMessageBox.information(self, "Album-Feld", msg)

        def failed(msg):
            self._album_running = False
            self.progress.setVisible(False)
            QMessageBox.warning(self, "Album-Feld", msg)

        def progress(frac, name):
            self.progress.setVisible(True)
            self.progress.setValue(int(frac * 100))
            self.progress.setFormat(f"Album-Feld: {name} – %p %")

        run_in_background(work, done, failed, progress)

    def reveal(self):
        f = self._selected_file()
        if f is not None:
            subprocess.run(["open", "-R", str(f)], check=False)
