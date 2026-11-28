"""Reiter „Suche“: Suchfeld, Filter, Ergebnisliste mit Hervorhebung der Hörfassungen."""

from __future__ import annotations

import logging

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox,
    QPushButton, QSpinBox, QSplitter, QTableView, QTextBrowser, QVBoxLayout, QWidget,
)

from ..config import Settings
from ..models import Episode
from ..mvw_api import MediathekClient, SearchParams, dedupe, sort_for_display
from . import theme
from .widgets import ChannelFilter, CheckBoxDelegate, copy_text, format_duration, format_size, run_in_background

log = logging.getLogger(__name__)

COLUMNS = ["", "Sender", "Thema", "Titel", "Datum", "Dauer", "Größe", "UT"]
AD_COLOR = QColor(255, 244, 204)  # Hörfassungen: dezentes warmes Gelb (Text bleibt gut lesbar)
AD_COLOR_DARK = QColor(72, 60, 24)


class ResultModel(QAbstractTableModel):
    """Tabellenmodell der Suchergebnisse.

    Spalte 0 trägt das Häkchen. Die angehakten Sendungen liegen in
    ``checked`` (ID → Episode) und bleiben über neue Suchen hinweg erhalten –
    so lassen sich Sendungen aus mehreren Suchen sammeln.
    """

    checked_changed = Signal()

    def __init__(self):
        super().__init__()
        self.episodes: list[Episode] = []
        self.known_ids: set[str] = set()  # in Warteliste oder Archiv
        self.checked: dict[str, Episode] = {}  # Auswahl über alle Suchen hinweg
        self.dark = False

    def flags(self, index):
        f = super().flags(index)
        if index.isValid() and index.column() == 0:
            f |= Qt.ItemFlag.ItemIsUserCheckable
        return f

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if index.isValid() and index.column() == 0 and role == Qt.ItemDataRole.CheckStateRole:
            e = self.episodes[index.row()]
            if Qt.CheckState(value) == Qt.CheckState.Checked:
                self.checked[e.id] = e
            else:
                self.checked.pop(e.id, None)
            self.dataChanged.emit(index, index, [role])
            self.checked_changed.emit()
            return True
        return False

    def set_checked(self, episodes: list[Episode], on: bool) -> None:
        """Mehrere Sendungen an-/abhaken (z. B. aus dem Kontextmenü)."""
        for e in episodes:
            if on:
                self.checked[e.id] = e
            else:
                self.checked.pop(e.id, None)
        self._refresh_column0()

    def clear_checked(self) -> None:
        self.checked.clear()
        self._refresh_column0()

    def _refresh_column0(self) -> None:
        if self.episodes:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.episodes) - 1, 0))
        self.checked_changed.emit()

    def set_episodes(self, eps: list[Episode]):
        self.beginResetModel()
        self.episodes = eps
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.episodes)

    def columnCount(self, parent=QModelIndex()):
        return len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return COLUMNS[section]
        if role == Qt.ItemDataRole.ToolTipRole and section == 0:
            return "Häkchen = für die Warteliste vormerken · ★ = Hörfassung · ✓ = bereits in Warteliste oder Archiv"
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        e = self.episodes[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.CheckStateRole and col == 0:
            return Qt.CheckState.Checked if e.id in self.checked else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return ("★" if e.is_audio_description else "") + ("✓" if e.id in self.known_ids else "")
            if col == 1:
                return e.channel
            if col == 2:
                return e.topic
            if col == 3:
                return e.title
            if col == 4:
                d = e.broadcast_date
                return d.strftime("%d.%m.%Y %H:%M") if d else ""
            if col == 5:
                return format_duration(e.duration)
            if col == 6:
                return format_size(e.size)
            if col == 7:
                return "✓" if e.url_subtitle else ""
        if role == Qt.ItemDataRole.UserRole:  # Sortierschlüssel
            return [int(e.is_audio_description), e.channel, e.topic.lower(), e.title.lower(), e.timestamp,
                    e.duration, e.size, int(bool(e.url_subtitle))][col]
        if role == Qt.ItemDataRole.BackgroundRole and e.is_audio_description:
            return QBrush(AD_COLOR_DARK if self.dark else AD_COLOR)
        if role == Qt.ItemDataRole.FontRole and e.is_audio_description:
            f = QFont()
            f.setBold(True)
            return f
        if role == Qt.ItemDataRole.ForegroundRole and e.id in self.known_ids:
            return QBrush(theme.color("text_secondary"))  # schon in Warteliste/Archiv
        if role == Qt.ItemDataRole.ToolTipRole:
            return e.description[:500]
        return None


class SearchTab(QWidget):
    """Suche + Auswahl. Signal ``add_requested(liste, als_gruppe)`` an die Warteliste."""

    add_requested = Signal(list, bool, str)  # Episoden, als Gruppe?, Gruppentitel (hier immer einzeln)
    status = Signal(str)

    def __init__(self, settings: Settings, known_ids_provider):
        super().__init__()
        self.settings = settings
        self.known_ids_provider = known_ids_provider
        self.client = MediathekClient()
        self._params: SearchParams | None = None
        self._all: list[Episode] = []
        self._busy = False

        layout = QVBoxLayout(self)
        # Suchzeile
        row = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("Suchbegriff, z. B. „Tatort Hörfassung“ oder „Terra X“")
        self.query.setToolTip("Enter startet die Suche")
        self.query.setClearButtonEnabled(True)
        self.query.addAction(theme.icon("search", "text_secondary"), QLineEdit.ActionPosition.LeadingPosition)
        self.query.returnPressed.connect(self.search)
        self.search_btn = theme.primary(QPushButton("Suchen"), "search")
        self.search_btn.clicked.connect(self.search)
        row.addWidget(self.query, 1)
        row.addWidget(self.search_btn)
        layout.addLayout(row)

        # Filter
        self.channels = ChannelFilter()
        self.channels.set_selected(settings.channel_list())
        layout.addWidget(self.channels)
        # Filter als Raster in zwei Zeilen (eine Zeile machte das Fenster für ein
        # 13″-MacBook mit „Größerer Text“ zu breit, siehe test_layout.py):
        #   Laufzeit von [ ] bis [ ]   [ ] auch in Beschreibung   [ ] Hörfassungen zuerst
        #                              [ ] Dubletten ausblenden   [ ] nur Hörfassungen
        frow = QGridLayout()
        frow.setHorizontalSpacing(8)
        frow.setVerticalSpacing(2)
        frow.addWidget(QLabel("Laufzeit von"), 0, 0)
        self.dmin = QSpinBox()
        self.dmin.setRange(0, 1000)
        self.dmin.setSuffix(" min")
        self.dmin.setSpecialValueText("beliebig")
        self.dmin.setValue(settings.duration_min)
        frow.addWidget(self.dmin, 0, 1)
        frow.addWidget(QLabel("bis"), 0, 2)
        self.dmax = QSpinBox()
        self.dmax.setRange(0, 1000)
        self.dmax.setSuffix(" min")
        self.dmax.setSpecialValueText("beliebig")
        self.dmax.setValue(settings.duration_max)
        frow.addWidget(self.dmax, 0, 3)
        frow.setColumnMinimumWidth(4, 12)
        self.in_desc = QCheckBox("auch in Beschreibung suchen")
        self.in_desc.setChecked(settings.search_description)
        frow.addWidget(self.in_desc, 0, 5)
        self.hide_dupes = QCheckBox("Dubletten ausblenden")
        self.hide_dupes.setChecked(settings.hide_duplicates)
        self.hide_dupes.toggled.connect(self._apply_view)
        frow.addWidget(self.hide_dupes, 1, 5)
        self.ad_first = QCheckBox("Hörfassungen zuerst")
        self.ad_first.setChecked(True)
        self.ad_first.toggled.connect(self._apply_view)
        frow.addWidget(self.ad_first, 0, 6)
        self.ad_only = QCheckBox("nur Hörfassungen")
        self.ad_only.toggled.connect(self._apply_view)
        frow.addWidget(self.ad_only, 1, 6)
        frow.setColumnStretch(7, 1)
        layout.addLayout(frow)

        # Ergebnisse + Details
        split = QSplitter(Qt.Orientation.Vertical)
        self.model = ResultModel()
        self.model.dark = self.palette().window().color().lightness() < 128
        self.proxy = QSortFilterProxyModel()
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(Qt.ItemDataRole.UserRole)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        # Häkchen selbst zeichnen (robust gegen macOS-Stil/Skalierung, siehe CheckBoxDelegate)
        self.table.setItemDelegateForColumn(0, CheckBoxDelegate(self.table))
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        # Doppelklick hakt an/ab; Rechtsklick öffnet das Kontextmenü.
        self.table.doubleClicked.connect(self._toggle_row)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.selectionModel().selectionChanged.connect(self._show_details)
        self.model.checked_changed.connect(self._update_checked_label)
        split.addWidget(self.table)
        self.empty = theme.EmptyState(self.table, "search", "Noch keine Suche",
                                      "Suchbegriff oben eingeben und Enter drücken. Treffer anhaken und "
                                      "zur Warteliste hinzufügen.")
        self.details = QTextBrowser()
        self.details.setPlaceholderText("Details zur markierten Sendung erscheinen hier.")
        self.details.setOpenExternalLinks(True)
        split.addWidget(self.details)
        split.setSizes([500, 150])
        layout.addWidget(split, 1)

        # Aktionen
        # Links: Treffer (Anzahl, weitere laden) – rechts: Auswahl und die Hauptaktion
        arow = QHBoxLayout()
        self.info = theme.set_role(QLabel(""), "count")
        self.info.setMinimumWidth(1)
        arow.addWidget(self.info, 1)
        self.more_btn = theme.with_icon(QPushButton("Weitere Treffer laden"), "plus")
        self.more_btn.clicked.connect(self.load_more)
        self.more_btn.setEnabled(False)
        arow.addWidget(self.more_btn)
        arow.addSpacing(theme.SPACE_L)
        self.checked_label = theme.set_role(QLabel(), "count")
        arow.addWidget(self.checked_label)
        self.clear_btn = QPushButton("Auswahl leeren")
        self.clear_btn.clicked.connect(self.model.clear_checked)
        arow.addWidget(self.clear_btn)
        self.add_btn = theme.primary(QPushButton("Ausgewählte zur Warteliste hinzufügen"), "queue")
        self.add_btn.clicked.connect(self.add_checked)
        arow.addWidget(self.add_btn)
        layout.addLayout(arow)
        hint = theme.hint_label("Häkchen setzen (auch über mehrere Suchen hinweg), dann hinzufügen. Jede Sendung "
                                "wird zunächst ein eigenes Hörbuch – mehrere Folgen fasst du in der Warteliste "
                                "zusammen.")
        layout.addWidget(hint)
        self._update_checked_label()

    # ------------------------------------------------------------------
    def update_settings(self, s: Settings):
        self.settings = s

    def _current_params(self, offset: int = 0) -> SearchParams:
        return SearchParams(
            text=self.query.text(), channels=self.channels.selected(), duration_min=self.dmin.value(),
            duration_max=self.dmax.value(), search_description=self.in_desc.isChecked(), offset=offset,
            size=self.settings.page_size,
        )

    def search(self):
        if self._busy:
            return
        if not self.query.text().strip() and not self.channels.selected():
            QMessageBox.information(self, "Suche", "Bitte einen Suchbegriff eingeben oder Sender auswählen.")
            return
        self._params = self._current_params(0)
        self._all = []
        self._run(self._params)

    def load_more(self):
        if self._params is None or self._busy:
            return
        self._params.offset += self._params.size
        self._run(self._params)

    def _run(self, params: SearchParams):
        self._busy = True
        self.search_btn.setEnabled(False)
        self.more_btn.setEnabled(False)
        self.info.setText("Suche läuft …")
        run_in_background(lambda _r: self.client.search(params), self._on_result, self._on_error)

    def _on_error(self, msg: str):
        self._busy = False
        self.search_btn.setEnabled(True)
        self.info.setText("Fehler bei der Suche")
        QMessageBox.warning(self, "Suche fehlgeschlagen", msg)

    def _on_result(self, res):
        self._busy = False
        self.search_btn.setEnabled(True)
        seen = {e.id for e in self._all}
        self._all += [e for e in res.episodes if e.id not in seen]
        self.more_btn.setEnabled(res.offset + res.raw_count < res.total and res.raw_count > 0)
        self._apply_view()
        visible = self.model.episodes
        self.status.emit(f"{res.total} Treffer bei MediathekViewWeb, {len(visible)} angezeigt")
        # Eindeutiger Treffer → direkt in die Warteliste.
        if (len(visible) == 1 and res.offset == 0 and self.settings.auto_add_unique
                and visible[0].id not in self.model.known_ids):
            self.add_requested.emit([visible[0]], False, visible[0].title)
            self.status.emit(f"Eindeutiger Treffer „{visible[0].title}“ wurde zur Warteliste hinzugefügt")

    def _apply_view(self):
        eps = list(self._all)
        if self.hide_dupes.isChecked():
            eps, _ = dedupe(eps)
        if self.ad_only.isChecked():
            eps = [e for e in eps if e.is_audio_description]
        eps = sort_for_display(eps, self.ad_first.isChecked())
        self.model.known_ids = self.known_ids_provider()
        self.model.set_episodes(eps)
        self.proxy.sort(-1)  # API-Reihenfolge (bzw. Hörfassungen zuerst)
        n_ad = sum(e.is_audio_description for e in eps)
        if not eps:
            self.empty.set_text("Keine Treffer", "Anderen Suchbegriff versuchen oder Filter (Sender, Laufzeit, "
                                "„nur Hörfassungen“) lockern.")
        self.info.setText(f"{len(eps)} Treffer · {n_ad} Hörfassung(en) ★")
        self.info.setToolTip(f"{len(eps)} Sendungen angezeigt, davon {n_ad} Hörfassung(en) (★)")
        self._update_checked_label()

    def refresh_known(self):
        """✓-Markierungen neu berechnen (Warteliste/Archiv haben sich geändert).

        Wichtig: Nur ``dataChanged`` melden – die Struktur (Zeilen, Reihenfolge)
        bleibt gleich. Ein früher hier verwendetes ``layoutChanged`` ohne
        vorheriges ``layoutAboutToBeChanged`` ließ das QSortFilterProxyModel
        seine Zuordnung verwerfen, während die Tabelle ihren aktuellen Eintrag
        behielt → Absturz beim nächsten Fokuswechsel (0.1.0, Tab-Wechsel).
        """
        self.model.known_ids = self.known_ids_provider()
        rows, cols = self.model.rowCount(), self.model.columnCount()
        if rows:
            self.model.dataChanged.emit(self.model.index(0, 0), self.model.index(rows - 1, cols - 1))

    def selected_episodes(self) -> list[Episode]:
        rows = sorted({self.proxy.mapToSource(i).row() for i in self.table.selectionModel().selectedRows()})
        return [self.model.episodes[r] for r in rows]

    def _show_details(self):
        eps = self.selected_episodes()
        if not eps:
            self.details.clear()
            return
        e = eps[0]
        d = e.broadcast_date
        html = (
            f"<b>{e.title}</b> – {e.topic} ({e.channel})<br>"
            f"{d.strftime('%d.%m.%Y %H:%M') if d else ''} · {format_duration(e.duration)}"
            f"{' · Untertitel vorhanden' if e.url_subtitle else ''}<br><br>{e.description}"
        )
        if e.url_website:
            html += f"<br><br><a href='{e.url_website}'>Seite in der Mediathek öffnen</a>"
        if len(eps) > 1:
            html += f"<br><br><i>{len(eps)} Sendungen ausgewählt</i>"
        self.details.setHtml(html)

    # -- Häkchen ---------------------------------------------------------
    def _update_checked_label(self):
        n = len(self.model.checked)
        hidden = n - sum(1 for e in self.model.episodes if e.id in self.model.checked)
        text = f"{n} ausgewählt" + (f" (davon {hidden} aus früheren Suchen)" if hidden else "")
        self.checked_label.setText(text)
        self.add_btn.setEnabled(n > 0)
        self.clear_btn.setEnabled(n > 0)

    def _toggle_row(self, proxy_index):
        e = self.model.episodes[self.proxy.mapToSource(proxy_index).row()]
        self.model.set_checked([e], e.id not in self.model.checked)

    def _context_menu(self, pos):
        menu = self.build_context_menu(pos)
        if menu is not None:
            menu.exec(self.table.viewport().mapToGlobal(pos))

    def build_context_menu(self, pos) -> QMenu | None:
        """Kontextmenü für die Position ``pos`` aufbauen (getrennt vom Anzeigen → testbar)."""
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return None
        # Rechtsklick auf eine nicht markierte Zeile: nur diese Zeile betreffen.
        if not self.table.selectionModel().isRowSelected(idx.row(), QModelIndex()):
            self.table.selectRow(idx.row())
        eps = self.selected_episodes()
        menu = QMenu(self)
        n = len(eps)
        menu.addAction(f"Anhaken ({n})", lambda: self.model.set_checked(eps, True))
        menu.addAction(f"Häkchen entfernen ({n})", lambda: self.model.set_checked(eps, False))
        menu.addSeparator()
        menu.addAction(f"Sofort zur Warteliste hinzufügen ({n})", lambda: self._emit_add(eps))
        if n == 1 and eps[0].url_website:
            menu.addAction("Seite in der Mediathek öffnen",
                           lambda: QDesktopServices.openUrl(QUrl(eps[0].url_website)))
        menu.addSeparator()
        menu.addAction("Titel kopieren" if n == 1 else f"Titel kopieren ({n})",
                       lambda: copy_text("\n".join(e.title for e in eps)))
        if any(e.url_website for e in eps):
            menu.addAction("Mediathek-Adresse kopieren" if n == 1 else f"Mediathek-Adressen kopieren ({n})",
                           lambda: copy_text("\n".join(e.url_website for e in eps if e.url_website)))
        menu.addSeparator()
        menu.addAction("Alle angezeigten anhaken", lambda: self.model.set_checked(self.model.episodes, True))
        menu.addAction("Auswahl leeren (alle Suchen)", self.model.clear_checked)
        return menu

    def _emit_add(self, eps: list[Episode]):
        if eps:
            eps = sorted(eps, key=lambda e: e.timestamp)  # älteste zuerst = Folgenreihenfolge
            self.add_requested.emit(eps, False, "")

    def add_checked(self):
        """Alle angehakten Sendungen (aus allen Suchen) einzeln in die Warteliste legen."""
        eps = list(self.model.checked.values())
        if not eps:
            QMessageBox.information(self, "Warteliste", "Bitte zuerst Sendungen anhaken.")
            return
        self._emit_add(eps)
        self.model.clear_checked()
