"""Vorschau-Dialog der Serienerkennung.

Zeigt die erkannten Serien mit vorgeschlagener Reihenfolge, Folgennummern,
Duplikaten und Lücken. Jede Serie kann einzeln angenommen/abgewählt und ihr
Titel geändert werden. Erst „Übernehmen“ verändert die Warteliste – und das
als **ein** Rückgängig-Schritt.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QHeaderView, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout,
)

from .. import series
from ..pipeline import QueueStore
from .widgets import CheckBoxDelegate


class SeriesDialog(QDialog):
    #: Suche nach fehlenden Folgen anstoßen (Suchtext)
    search_requested = Signal(str)

    def __init__(self, store: QueueStore, job_ids: list[str] | None, parent=None):
        super().__init__(parent)
        self.store = store
        self.job_ids = job_ids
        self.proposals: list[series.SeriesProposal] = []
        self.setWindowTitle("Serien erkennen – Vorschau")
        self.resize(1000, 620)
        layout = QVBoxLayout(self)
        scope = f"{len(job_ids)} angehakte Sendungen" if job_ids else "alle offenen Sendungen der Warteliste"
        intro = QLabel(
            f"Untersucht wurden <b>{scope}</b>. Sendungen mit gleichem Thema und erkennbarer Folgennummer "
            "(z. B. „S01E02“, „(S2026/E11)“, „Folge 2“, „(2/6)“, „Teil II“) werden zu einem Hörbuch "
            "zusammengefasst und sortiert. Häkchen = Vorschlag übernehmen; Titel per Doppelklick änderbar."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.split = QCheckBox("Staffeln getrennt (je Staffel ein eigenes Hörbuch)")
        self.split.setChecked(True)
        self.split.toggled.connect(self.analyze)
        layout.addWidget(self.split)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Hörbuch / Folge", "Nr.", "Sender", "Gesendet", "Hinweis"])
        # Häkchen selbst zeichnen (robust gegen macOS-Stil/Skalierung, siehe CheckBoxDelegate)
        self.tree.setItemDelegateForColumn(0, CheckBoxDelegate(self.tree))
        # Alle Spalten per Maus verstellbar (Interactive); die letzte füllt den Rest.
        hh = self.tree.header()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(True)
        for col, width in enumerate((440, 90, 70, 90)):
            hh.resizeSection(col, width)
        self.tree.currentItemChanged.connect(self._update_search_button)
        layout.addWidget(self.tree, 1)

        self.warnings = QLabel()
        self.warnings.setWordWrap(True)
        layout.addWidget(self.warnings)

        bb = QDialogButtonBox()
        self.search_btn = bb.addButton("Nach fehlenden Folgen suchen", QDialogButtonBox.ButtonRole.ActionRole)
        self.search_btn.clicked.connect(self._search_missing)
        self.apply_btn = bb.addButton("Übernehmen", QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        layout.addWidget(bb)
        self.analyze()

    # ------------------------------------------------------------------
    def analyze(self):
        cands = self.store.series_candidates(self.job_ids)
        self.proposals = series.analyze(cands, split_seasons=self.split.isChecked())
        self.tree.clear()
        warn_lines = []
        for k, p in enumerate(self.proposals):
            top = QTreeWidgetItem([p.title, "", "", "", "; ".join(p.warnings)])
            top.setFlags(top.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEditable)
            top.setCheckState(0, Qt.CheckState.Checked)
            top.setData(0, Qt.ItemDataRole.UserRole, k)
            top.setToolTip(4, "\n".join(p.warnings))
            f = top.font(0)
            f.setBold(True)
            top.setFont(0, f)
            if p.warnings:
                top.setForeground(4, QBrush(QColor(200, 120, 0)))
            self.tree.addTopLevelItem(top)
            for it in p.items:
                d = it.episode.broadcast_date
                child = QTreeWidgetItem([it.episode.title, it.number.label if it.number else "?",
                                         it.episode.channel, d.strftime("%d.%m.%Y") if d else "",
                                         "" if it.number else "keine Nummer erkannt – nach Datum einsortiert"])
                child.setFlags(child.flags() & ~Qt.ItemFlag.ItemIsEditable)
                top.addChild(child)
            for it in p.duplicates:
                child = QTreeWidgetItem([it.episode.title, it.number.label if it.number else "",
                                         it.episode.channel, "", "Duplikat – bleibt als einzelnes Hörbuch stehen"])
                font = QFont()
                font.setItalic(True)
                child.setFont(0, font)
                for c in range(5):
                    child.setForeground(c, QBrush(QColor(140, 140, 140)))
                top.addChild(child)
            top.setExpanded(True)
            for w in p.warnings:
                warn_lines.append(f"<b>{p.title}</b>: {w}")
        if not self.proposals:
            self.warnings.setText("Keine Serien erkannt. Tipp: Folgen einer Serie haben dasselbe Thema und eine "
                                  "Folgennummer im Titel – oder sehr ähnliche Titel.")
        else:
            self.warnings.setText("<br>".join(warn_lines))
        self.apply_btn.setEnabled(bool(self.proposals))
        self._update_search_button()

    def _current_proposal(self) -> series.SeriesProposal | None:
        item = self.tree.currentItem()
        while item is not None and item.parent() is not None:
            item = item.parent()
        if item is None:
            return self.proposals[0] if len(self.proposals) == 1 else None
        return self.proposals[item.data(0, Qt.ItemDataRole.UserRole)]

    def _update_search_button(self, *_):
        p = self._current_proposal()
        self.search_btn.setEnabled(bool(p and p.missing))
        self.search_btn.setToolTip(f"Sucht in den Mediatheken nach „{p.topic}“" if p and p.missing else
                                   "Eine Serie mit fehlenden Folgen auswählen")

    def _search_missing(self):
        p = self._current_proposal()
        if p is not None:
            self.search_requested.emit(p.topic)

    def accepted_proposals(self) -> list[series.SeriesProposal]:
        """Angehakte Vorschläge mit ggf. geändertem Titel."""
        out = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top.checkState(0) == Qt.CheckState.Checked:
                p = self.proposals[top.data(0, Qt.ItemDataRole.UserRole)]
                p.title = top.text(0).strip() or p.title
                out.append(p)
        return out


__all__ = ["SeriesDialog", "QPushButton"]
