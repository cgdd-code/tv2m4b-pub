"""Reiter „Suche“: Suchfeld, Filter, Staffelauswahl, Ergebnisliste mit Hervorhebung der Hörfassungen.

Gesucht wird direkt bei den Sendern (``providers.DirectClient``, Vorgabe seit 0.5.0) oder über
MediathekViewWeb (``mvw_api.MediathekClient``); beide liefern ein ``SearchResult``. Nur die direkte
Suche kennt Serien: Dann erscheint über der Liste die Zeile zum Laden einer ganzen Staffel.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox,
    QPushButton, QSpinBox, QSplitter, QTableView, QTextBrowser, QVBoxLayout, QWidget,
)

from ..config import Settings
from ..models import Episode
from ..mvw_api import MediathekClient, SearchParams, dedupe, sort_for_display
from ..providers import DirectClient, web_key
from ..providers.client import UNSUPPORTED, is_url
from ..series import one_book
from ..versions import find, is_mixed, swap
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

    def is_known(self, e: Episode) -> bool:
        """Schon in Warteliste oder Archiv – auch wenn die Sendung über die andere Suche kam."""
        return e.id in self.known_ids or web_key(e.url_website) in self.known_ids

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
                return ("★" if e.is_audio_description else "") + ("✓" if self.is_known(e) else "")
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
        if role == Qt.ItemDataRole.ForegroundRole and self.is_known(e):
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
        self.client = self._make_client()
        self._params: SearchParams | None = None
        self._all: list[Episode] = []
        self._busy = False
        self._swapping = False  # sucht gerade andere Fassungen für „Als ein Hörbuch“
        self._book_selection: list[Episode] = []  # Auswahl beim Klick auf „Als ein Hörbuch“

        layout = QVBoxLayout(self)
        # Suchzeile
        row = QHBoxLayout()
        self.query = QLineEdit()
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

        # Hinweise der Suche (Sender nicht erreichbar, gesperrte Sendungen …)
        self.notes = theme.banner(QLabel(), "warning")
        self.notes.setWordWrap(True)
        self.notes.setVisible(False)
        layout.addWidget(self.notes)

        # Staffel laden (nur direkte Suche, sichtbar bei gefundenen Serien)
        self.series_bar = QWidget()
        srow = QHBoxLayout(self.series_bar)
        srow.setContentsMargins(0, 0, 0, 0)
        srow.addWidget(QLabel("Serie:"))
        self.series_box = QComboBox()
        self.series_box.setMinimumContentsLength(24)
        self.series_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.series_box.currentIndexChanged.connect(self._fill_seasons)
        srow.addWidget(self.series_box, 1)
        self.season_box = QComboBox()
        self.season_box.setMinimumContentsLength(11)
        srow.addWidget(self.season_box)
        self.season_btn = theme.with_icon(QPushButton("Staffel laden"), "series")
        self.season_btn.setToolTip("Alle verfügbaren Folgen der gewählten Staffel laden und anhaken")
        self.season_btn.clicked.connect(self.load_season)
        srow.addWidget(self.season_btn)
        self.series_bar.setVisible(False)
        layout.addWidget(self.series_bar)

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
        self.empty = theme.EmptyState(self.table, "search", "Noch keine Suche")  # Text: _apply_source
        self.details = QTextBrowser()
        self.details.setPlaceholderText("Details zur markierten Sendung erscheinen hier.")
        self.details.setOpenExternalLinks(True)
        split.addWidget(self.details)
        split.setSizes([500, 150])
        layout.addWidget(split, 1)

        # Aktionen
        # Zwei Zeilen, damit das Fenster auf kleine Bildschirme passt: Treffer (Anzahl, weitere laden) …
        arow = QHBoxLayout()
        self.info = theme.set_role(QLabel(""), "count")
        self.info.setMinimumWidth(1)
        arow.addWidget(self.info, 1)
        self.more_btn = theme.with_icon(QPushButton("Weitere Treffer laden"), "plus")
        self.more_btn.clicked.connect(self.load_more)
        self.more_btn.setEnabled(False)
        arow.addWidget(self.more_btn)
        layout.addLayout(arow)
        # … und darunter Auswahl und Hauptaktion
        arow = QHBoxLayout()
        self.checked_label = theme.set_role(QLabel(), "count")
        arow.addWidget(self.checked_label, 1)
        self.clear_btn = QPushButton("Auswahl leeren")
        self.clear_btn.clicked.connect(self.model.clear_checked)
        arow.addWidget(self.clear_btn)
        self.book_btn = theme.with_icon(QPushButton("Als ein Hörbuch"), "merge")
        self.book_btn.setToolTip("Alle ausgewählten Sendungen als ein gemeinsames Hörbuch in die Warteliste legen –\n"
                                 "bei Serien nach Folgennummer geordnet, doppelte Folgen nur einmal.\n"
                                 "Warnt, wenn Hörfassungen und Normalfassungen gemischt sind.")
        self.book_btn.clicked.connect(self.add_as_book)
        arow.addWidget(self.book_btn)
        self.add_btn = theme.primary(QPushButton("Einzeln zur Warteliste"), "queue")
        self.add_btn.setToolTip("Jede ausgewählte Sendung als eigenes Hörbuch in die Warteliste legen")
        self.add_btn.clicked.connect(self.add_checked)
        arow.addWidget(self.add_btn)
        layout.addLayout(arow)
        hint = theme.hint_label("Häkchen setzen (auch über mehrere Suchen hinweg), dann hinzufügen: „Einzeln“ macht aus "
                                "jeder Sendung ein eigenes Hörbuch, „Als ein Hörbuch“ fasst alle zusammen.")
        layout.addWidget(hint)
        self._apply_source()
        self._update_checked_label()

    # ------------------------------------------------------------------
    @property
    def direct(self) -> bool:
        """Direkt bei den Sendern suchen (sonst MediathekViewWeb)?"""
        return self.settings.search_source == "direkt"

    def _make_client(self):
        return DirectClient() if self.direct else MediathekClient()

    def update_settings(self, s: Settings):
        changed = s.search_source != self.settings.search_source
        self.settings = s
        if changed:
            # Den alten Client nicht schließen: Eine laufende Suche benutzt ihn vielleicht noch.
            self.client = self._make_client()
            self._params = None  # „Weitere Treffer“ gehört zur alten Quelle
            self.more_btn.setEnabled(False)
            self._set_series([])
            self._apply_source()

    def _apply_source(self) -> None:
        """Bedienelemente an die Suchquelle anpassen."""
        self.channels.set_unavailable(UNSUPPORTED if self.direct else (),
                                      "Nur über MediathekViewWeb (Einstellungen → Suche)")
        self.query.setPlaceholderText(
            "Suchbegriff, z. B. „Terra X“, oder Adresse (URL) einer Sendung oder Serie aus der Mediathek"
            if self.direct else "Suchbegriff, z. B. „Tatort Hörfassung“ oder „Terra X“")
        if self._params is None and not self._all:  # noch nichts gesucht
            self.empty.set_text("Noch keine Suche", "Suchbegriff" + (
                " oder die Adresse einer Mediathek-Seite" if self.direct else "")
                + " oben eingeben und Enter drücken. Treffer anhaken und zur Warteliste hinzufügen.")
        self.query.setToolTip("Enter startet die Suche" + (
            "\nAuch möglich: Adresse einer Sendung oder Serie aus der Mediathek von ARD, ZDF, 3sat oder ARTE"
            if self.direct else ""))

    def _current_params(self, offset: int = 0) -> SearchParams:
        return SearchParams(
            text=self.query.text(), channels=self.channels.selected(), duration_min=self.dmin.value(),
            duration_max=self.dmax.value(), search_description=self.in_desc.isChecked(), offset=offset,
            size=self.settings.page_size,
        )

    def search(self):
        if self._busy:
            return
        if not self.direct and is_url(self.query.text()):
            QMessageBox.information(self, "Suche", "Mediathek-Adressen öffnet nur die direkte Suche "
                                                   "(Einstellungen → Suche).")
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

    def _set_busy(self, busy: bool, text: str = "") -> None:
        self._busy = busy
        self.search_btn.setEnabled(not busy)
        self.season_btn.setEnabled(not busy)
        self._update_checked_label()
        if busy:
            self.more_btn.setEnabled(False)
            self.info.setText(text)

    def _run(self, params: SearchParams):
        self._set_busy(True, "Suche läuft …")
        client = self.client
        run_in_background(lambda _r: client.search(params), self._on_result, self._on_error)

    # -- Staffeln (direkte Suche) ----------------------------------------
    def _set_series(self, links: list) -> None:
        """Gefundene Serien zur Auswahl anbieten (leer = Zeile ausblenden)."""
        self.series_box.blockSignals(True)
        self.series_box.clear()
        for s in links:
            count = f"{len(s.seasons)} Staffel{'n' if len(s.seasons) != 1 else ''}" if s.seasons else "ohne Staffeln"
            self.series_box.addItem(f"{s.title} ({s.provider}, {count})", s)
        self.series_box.blockSignals(False)
        self._fill_seasons()
        self.series_bar.setVisible(bool(links))

    def _fill_seasons(self, *_) -> None:
        self.season_box.clear()
        link = self.series_box.currentData()
        if link is None:
            return
        for n in reversed(link.seasons):  # neueste zuerst
            self.season_box.addItem(f"Staffel {n}", n)
        if not link.seasons:
            self.season_box.addItem("Neueste Folgen", None)
        self.season_btn.setText("Staffel laden" if link.seasons else "Folgen laden")

    def load_season(self) -> None:
        """Gewählte Staffel laden; ihre Folgen ersetzen die Trefferliste und werden angehakt."""
        link = self.series_box.currentData()
        if link is None or self._busy:
            return
        season, client = self.season_box.currentData(), self.client
        self._set_busy(True, "Staffel wird geladen …" if link.seasons else "Folgen werden geladen …")
        run_in_background(lambda _r: client.load_season(link, season), self._on_season, self._on_error)

    def _on_season(self, res) -> None:
        self._set_busy(False)
        self._params = None
        self._all = list(res.episodes)
        self._show_notes(res.notes)
        self._apply_view()
        # Je Folge eine Fassung anhaken (Hörfassung bevorzugt), auch wenn Dubletten eingeblendet sind.
        best, _ = dedupe(self.model.episodes)
        new = [e for e in best if not self.model.is_known(e)]
        self.model.set_checked(new, True)
        text = f"{len(best)} Folgen geladen, {len(new)} angehakt"
        if len(new) < len(best):
            text += f" ({len(best) - len(new)} schon in Warteliste oder Archiv)"
        self.status.emit(text)

    def _show_notes(self, notes: list[str]) -> None:
        self.notes.setText("\n".join(notes))
        self.notes.setVisible(bool(notes))

    def _on_error(self, msg: str):
        self._set_busy(False)
        self.info.setText("Fehler bei der Suche")
        QMessageBox.warning(self, "Suche fehlgeschlagen", msg)

    def _on_result(self, res):
        self._set_busy(False)
        seen = {e.id for e in self._all}
        self._all += [e for e in res.episodes if e.id not in seen]
        self.more_btn.setEnabled(res.has_more)
        if res.offset == 0:
            self._set_series(res.series)
        notes = list(res.notes)
        if res.series and not self._all and res.offset == 0:
            notes.append("Serie gefunden – bitte eine Staffel wählen und laden.")
        self._show_notes(notes)
        self._apply_view()
        visible = self.model.episodes
        self.status.emit(f"{len(visible)} Treffer direkt bei den Sendern" if self.direct else
                         f"{res.total} Treffer bei MediathekViewWeb, {len(visible)} angezeigt")
        # Eindeutiger Treffer → direkt in die Warteliste.
        if (len(visible) == 1 and res.offset == 0 and self.settings.auto_add_unique
                and not (self.direct and (res.has_more or res.series)) and not self.model.is_known(visible[0])):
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
                                "„nur Hörfassungen“) lockern."
                                + (" ORF, SRF und DW findet nur MediathekViewWeb (Einstellungen → Suche)."
                                   if self.direct else ""))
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
        free = not self._swapping  # beim Suchen anderer Fassungen gilt die Auswahl vom Klick
        self.add_btn.setEnabled(n > 0 and free)
        self.book_btn.setEnabled(n > 1 and free)
        self.clear_btn.setEnabled(n > 0 and free)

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

    # -- Als ein Hörbuch ---------------------------------------------------
    def add_as_book(self):
        """Alle angehakten Sendungen als **ein** Hörbuch in die Warteliste legen.

        Wären Hörfassungen und Normalfassungen gemischt, entscheidet der Nutzer: auf eine Fassung
        tauschen, gemischt lassen oder abbrechen. Bis zur Entscheidung bleiben die Häkchen stehen.
        """
        checked = list(self.model.checked.values())
        if len(checked) < 2 or self._swapping:
            return
        self._book_selection = checked
        title, eps, left_out = one_book(checked)
        if not is_mixed(eps):
            self._finish_book(title, eps, left_out)
            return
        choice = self._ask_mixed(eps)
        if choice == "mixed":
            self._finish_book(title, eps, left_out)
        elif choice in ("ad", "normal"):
            self._unify(eps, left_out, choice == "ad")

    def _finish_book(self, title: str, eps: list[Episode], left_out: list[Episode], note: str = "") -> None:
        self.add_requested.emit(eps, True, title)
        # Nur die beim Klick angehakten: Was während der Suche nach Fassungen dazukam, bleibt ausgewählt.
        self.model.set_checked(self._book_selection, False)
        notes = [note] if note else []
        if left_out:
            notes.append(f"{len(left_out)} doppelte Fassung(en) ausgelassen: "
                         + ", ".join(e.title for e in left_out[:3]) + (" …" if len(left_out) > 3 else ""))
        if notes:
            self._show_notes(notes)

    def _unify(self, eps: list[Episode], left_out: list[Episode], want_ad: bool) -> None:
        """Alle Folgen auf eine Fassung bringen: aus den geladenen Treffern, sonst mit neuer Suche."""
        # ``_all`` enthält auch ausgeblendete Dubletten, ``left_out`` angehakte aus früheren Suchen.
        pool = left_out + self._all
        _, missing = swap(eps, pool, want_ad)
        if not missing:
            self._unified(eps, pool, [], want_ad)
            return
        if self._busy:
            QMessageBox.information(self, "Als ein Hörbuch", "Es läuft gerade eine Suche. Bitte warten, bis sie "
                                                            "fertig ist, und dann erneut versuchen.")
            return
        # Eigener Client: „Weitere Treffer laden“ behält seinen Stand; Zwischenspeicher und Drosselung
        # (beides in ``http``) bleiben gemeinsam.
        client = DirectClient(http=self.client.http) if self.direct else self.client
        more, info = self.more_btn.isEnabled(), self.info.text()
        self._swapping = True
        self._set_busy(True, "Andere Fassungen werden gesucht …")

        def done(pool_more: list[Episode], problems: list[str]) -> None:
            self._swapping = False
            self._set_busy(False)
            self.more_btn.setEnabled(more and self._params is not None)
            self.info.setText(info)
            self._unified(eps, pool + pool_more, problems, want_ad)

        run_in_background(lambda report: find(client, missing, want_ad, report), lambda res: done(*res),
                          lambda msg: done([], [msg]), lambda _f, text: self._swapping and self.info.setText(text))

    def _unified(self, eps: list[Episode], pool: list[Episode], problems: list[str], want_ad: bool) -> None:
        """Getauschte Folgen hinzufügen; fehlen welche, vorher nachfragen."""
        new, missing = swap(eps, pool, want_ad)
        if missing:
            choice = self._ask_missing(missing, len(eps), problems, want_ad)
            if choice == "found":
                new = [e for e in new if e.is_audio_description == want_ad]
            elif choice != "all":
                return
        swapped = len({e.id for e in new} - {e.id for e in eps})
        title, ordered, left_out = one_book(new)
        kind = "Hörfassung" if want_ad else "Normalfassung"
        self._finish_book(title, ordered, left_out,
                          f"{swapped} Folge(n) gegen die {kind} getauscht." if swapped else "")

    def _ask_mixed(self, eps: list[Episode]) -> str:
        """Warnung vor gemischten Fassungen: ``ad``, ``normal``, ``mixed`` oder ``""`` (Abbruch)."""
        n_ad = sum(e.is_audio_description for e in eps)
        n = len(eps) - n_ad
        return self._choose(
            "Gemischte Fassungen",
            f"Die Auswahl mischt {n_ad} {'Hörfassung' if n_ad == 1 else 'Hörfassungen'} und "
            f"{n} {'Normalfassung' if n == 1 else 'Normalfassungen'}.",
            "Im Hörbuch würde das Bildgeschehen nur in einem Teil der Folgen beschrieben. tv2m4b kann "
            "versuchen, alle Folgen in derselben Fassung zu finden.",
            [("ad", "Nur Hörfassungen"), ("normal", "Nur Normalfassungen"), ("mixed", "Gemischt hinzufügen")])

    def _ask_missing(self, missing: list[Episode], total: int, problems: list[str], want_ad: bool) -> str:
        """Nicht alle Fassungen gefunden: ``all``, ``found`` oder ``""`` (Abbruch)."""
        kind = "Hörfassung" if want_ad else "Normalfassung"
        found = total - len(missing)
        text = "\n".join(f"• {e.title}" for e in missing[:8])
        if len(missing) > 8:
            text += f"\n… und {len(missing) - 8} weitere"
        if problems:
            text += "\n\nDie Suche war nicht vollständig:\n" + "\n".join(p.split("\n")[0] for p in problems[:4])
        buttons = [("all", "Trotzdem hinzufügen")]
        if found:
            buttons.append(("found", f"Nur die gefundenen ({found})"))
        return self._choose(
            f"{kind} nicht gefunden", f"Für {len(missing)} von {total} Folgen wurde keine {kind} gefunden.",
            text + "\n\n„Trotzdem hinzufügen“ nimmt diese Folgen in der bisherigen Fassung.", buttons)

    def _choose(self, title: str, text: str, details: str, buttons: list[tuple[str, str]]) -> str:
        """Rückfrage mit eigenen Knöpfen; Abbrechen, Esc und Schließen liefern ``""``."""
        box = QMessageBox(QMessageBox.Icon.Warning, title, text, QMessageBox.StandardButton.NoButton, self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setInformativeText(details)
        keys = {box.addButton(label, QMessageBox.ButtonRole.AcceptRole): key for key, label in buttons}
        cancel = box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
        box.setEscapeButton(cancel)
        box.setDefaultButton(cancel)
        box.exec()
        choice = keys.get(box.clickedButton(), "")
        box.deleteLater()
        return choice

    def add_checked(self):
        """Alle angehakten Sendungen (aus allen Suchen) einzeln in die Warteliste legen."""
        eps = list(self.model.checked.values())
        if not eps:
            QMessageBox.information(self, "Warteliste", "Bitte zuerst Sendungen anhaken.")
            return
        self._emit_add(eps)
        self.model.clear_checked()
