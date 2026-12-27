"""Dialog „Eigene Videos importieren“ (seit 0.4.0).

Zeigt die gefundenen Dateien als Vorschlag „Hörbuch → Folgen“ (Erkennung und Prüfung:
``local_import.py``). Erst „Zur Warteliste hinzufügen“ übernimmt etwas; die Videodateien
selbst werden nur gelesen.

* Häkchen = übernehmen. Schon wartende Dateien sind gesperrt, schon archivierte nur abgewählt.
* Doppelklick ändert Titel (Hörbuch/Folge) und die Serie (Hörbuch-Zeile).
* ⌥↑/⌥↓ bzw. die Pfeil-Knöpfe ändern die Reihenfolge innerhalb eines Hörbuchs.
* Mehrere Tonspuren: Auswahl in der Spalte „Tonspur“.
* Weitere Dateien oder Ordner lassen sich über Knöpfe oder aus dem Finder dazulegen.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from .. import local_import
from ..ffmpeg_tools import Track
from ..local_import import Candidate
from ..models import Episode
from . import theme
from .widgets import CheckBoxDelegate, form_layout, format_duration, run_in_background

_ROLE = Qt.ItemDataRole.UserRole
C_TITLE, C_NUM, C_DUR, C_AUDIO, C_SUB, C_HINT = range(6)

_LANGUAGES = {"de": "Deutsch", "en": "Englisch", "fr": "Französisch", "fre": "Französisch", "fra": "Französisch",
              "es": "Spanisch", "spa": "Spanisch", "it": "Italienisch", "ita": "Italienisch", "ger": "Deutsch",
              "deu": "Deutsch", "eng": "Englisch"}


def dropped_paths(mime) -> list[Path]:
    """Dateien/Ordner aus einem Finder-Drop (leer, wenn es keine lokalen Dateien sind)."""
    return [Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()] if mime.hasUrls() else []


def track_label(t: Track) -> str:
    """„2: Deutsch – Audiodeskription“"""
    parts = [x for x in (_LANGUAGES.get(t.language, t.language), t.title) if x]
    if t.visual_impaired and not local_import.is_audio_description(Track(0, title=t.title)):
        parts.append("Audiodeskription")
    return f"{t.index + 1}: {' – '.join(parts) or 'Sprache unbekannt'}"


@dataclass
class Book:
    """Ein vorgeschlagenes Hörbuch; ``custom`` = Titel vom Nutzer geändert."""

    title: str
    items: list[Candidate] = field(default_factory=list)
    custom: bool = False


class ImportDialog(QDialog):
    def __init__(self, paths: list[Path] | None = None, queued: set[str] | None = None,
                 archived: set[str] | None = None, parent=None):
        super().__init__(parent)
        self.queued, self.archived = queued or set(), archived or set()
        self.candidates: list[Candidate] = []
        self.books: list[Book] = []
        self._unchecked: set[str] = set()  # Kennungen der abgewählten Dateien
        self._building = False
        self._waiting: list[Path] = []  # während einer Prüfung dazugelegte Pfade
        self._busy = False
        self._closed = False
        self.cancel = threading.Event()
        self.setAcceptDrops(True)
        self.setWindowTitle("Eigene Videos importieren")
        self.resize(1000, 640)

        lay = QVBoxLayout(self)
        intro = QLabel("Aus eigenen Videodateien oder ganzen Staffeln werden Hörbücher. Die Videos bleiben, wo sie sind, "
                       "und werden <b>nur gelesen</b>. Bitte Laufwerke angeschlossen lassen, bis die Hörbücher fertig sind.")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        row = QHBoxLayout()
        self.files_btn = theme.with_icon(QPushButton("Dateien wählen …"), "plus")
        self.files_btn.clicked.connect(self._choose_files)
        self.folder_btn = theme.with_icon(QPushButton("Ordner wählen …"), "folder")
        self.folder_btn.setToolTip("Ordner mit allen Unterordnern, z. B. eine Serie mit mehreren Staffeln")
        self.folder_btn.clicked.connect(self._choose_folder)
        row.addWidget(self.files_btn)
        row.addWidget(self.folder_btn)
        row.addStretch(1)
        self.up_btn = QPushButton("Nach oben")
        self.up_btn.setToolTip("Folge im Hörbuch nach oben (⌥↑)")
        self.up_btn.clicked.connect(lambda: self.move_current(-1))
        self.down_btn = QPushButton("Nach unten")
        self.down_btn.setToolTip("Folge im Hörbuch nach unten (⌥↓)")
        self.down_btn.clicked.connect(lambda: self.move_current(1))
        row.addWidget(self.up_btn)
        row.addWidget(self.down_btn)
        lay.addLayout(row)

        self.per_season = QCheckBox("Je Staffel ein Hörbuch (sonst wird jede Datei ein eigenes Hörbuch)")
        self.per_season.setChecked(True)
        self.per_season.toggled.connect(lambda _on: self.regroup())
        lay.addWidget(self.per_season)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Hörbuch / Folge", "Serie / Folge", "Dauer", "Tonspur", "Untertitel", "Hinweis"])
        self.tree.setItemDelegateForColumn(C_TITLE, CheckBoxDelegate(self.tree))
        # Nur Titel und Serie sind änderbar → Bearbeiten gezielt starten (Qt kennt das nur je Zeile)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.itemDoubleClicked.connect(self._edit)
        self.tree.itemChanged.connect(self._item_changed)
        self.tree.currentItemChanged.connect(lambda *_: self._update_buttons())
        hh = self.tree.header()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(True)
        for col, width in ((C_TITLE, 290), (C_NUM, 110), (C_DUR, 60), (C_AUDIO, 245), (C_SUB, 75)):
            hh.resizeSection(col, width)
        lay.addWidget(self.tree, 1)
        self.empty = theme.EmptyState(self.tree, "book", "Noch keine Videos gewählt",
                                      "Dateien oder Ordner wählen – oder aus dem Finder hierher ziehen.")
        for keys, delta in (("Alt+Up", -1), ("Alt+Down", 1)):
            QShortcut(QKeySequence(keys), self.tree).activated.connect(lambda d=delta: self.move_current(d))

        f = form_layout()
        self.author = QLineEdit(local_import.DEFAULT_AUTHOR)
        self.author.setToolTip("Steht im Hörbuch als Interpret und in Audiobookshelf als Autor, z. B. Sender oder Studio")
        f.addRow("Autor/Quelle:", self.author)
        lay.addLayout(f)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        lay.addWidget(self.progress)
        self.summary = theme.hint_label("Titel und Serie lassen sich per Doppelklick ändern.")
        lay.addWidget(self.summary)

        bb = QDialogButtonBox()
        self.add_btn = theme.primary(bb.addButton("Zur Warteliste hinzufügen",
                                                  QDialogButtonBox.ButtonRole.AcceptRole))
        bb.addButton(QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        theme.only_primary_default(self)  # nur die Hauptaktion blau (siehe theme)
        self._update_buttons()
        if paths:
            self.add_paths(paths)

    # -- Dateien hinzufügen -------------------------------------------------
    def _choose_files(self) -> None:
        pattern = " ".join(f"*{e} *{e.upper()}" for e in sorted(local_import.VIDEO_EXTS))
        names, _ = QFileDialog.getOpenFileNames(self, "Videodateien wählen", "", f"Videos ({pattern})")
        self.add_paths([Path(n) for n in names])

    def _choose_folder(self) -> None:
        name = QFileDialog.getExistingDirectory(self, "Ordner mit Videos wählen")
        if name:
            self.add_paths([Path(name)])

    def dragEnterEvent(self, event) -> None:
        if dropped_paths(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = dropped_paths(event.mimeData())
        if paths:
            # „Kopieren“ melden: Der Finder darf die Originale nicht als verschoben betrachten
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            QTimer.singleShot(0, lambda: self.add_paths(paths))

    def add_paths(self, paths: list[Path]) -> None:
        """Dateien/Ordner im Hintergrund durchsuchen und prüfen, danach die Liste ergänzen."""
        if not paths or self._closed:
            return
        if self._busy:
            self._waiting += paths
            return
        self._busy = True
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.summary.setText("Videos werden gesucht und geprüft …")
        self._update_buttons()
        run_in_background(lambda report: local_import.collect(paths, report, self.cancel),
                          self._collected, self._failed, self._report)

    def _report(self, fraction: float, name: str) -> None:
        if not self._closed:
            self.progress.setValue(round(fraction * 100))
            self.summary.setText(f"Geprüft: {name}")

    def _failed(self, message: str) -> None:
        if self._closed:
            return
        self._finish_loading()
        QMessageBox.warning(self, "Eigene Videos", f"Die Dateien konnten nicht geprüft werden:\n{message}")

    def _collected(self, found: list[Candidate]) -> None:
        if self._closed:
            return
        paths = {c.path for c in self.candidates}
        ids = {c.id: c for c in self.candidates if c.id}
        for c in found:
            if c.path in paths:
                continue  # schon in der Liste
            if c.id in ids:
                c.error, c.id = f"Kopie von „{ids[c.id].path.name}“", ""
            if c.id in self.archived:
                self._unchecked.add(c.id)
            self.candidates.append(c)
        self._finish_loading()
        if not self.candidates:
            self.empty.set_text("Keine Videos gefunden", "Unterstützt werden z. B. MP4, MKV, MOV, AVI, TS und WebM.")
        self.regroup()

    def _finish_loading(self) -> None:
        self._busy = False
        self.progress.setVisible(False)
        waiting, self._waiting = self._waiting, []
        self._update_buttons()
        if waiting:
            self.add_paths(waiting)

    # -- Darstellung ----------------------------------------------------------
    def regroup(self) -> None:
        """Vorschlag neu bilden (neue Dateien, anderer Schalter, andere Serie). Eigene Titel bleiben."""
        custom = {frozenset(c.path for c in b.items): b.title for b in self.books if b.custom}
        usable = [c for c in self.candidates if not c.error]
        self.books = []
        for title, items in local_import.group(usable, self.per_season.isChecked()):
            own = custom.get(frozenset(c.path for c in items))
            self.books.append(Book(own or title, items, own is not None))
        self.rebuild()

    def _locked(self, c: Candidate) -> bool:
        return c.id in self.queued

    def _hint(self, c: Candidate) -> str:
        if self._locked(c):
            return "steht schon in der Warteliste"
        if c.id in self.archived:
            return "schon im Archiv"
        return c.path.name

    def rebuild(self, current: Candidate | None = None) -> None:
        self._building = True
        self.tree.clear()
        for b, book in enumerate(self.books):
            series_name = book.items[0].series
            top = QTreeWidgetItem([book.title, series_name, format_duration(sum(c.duration for c in book.items))])
            top.setData(0, _ROLE, (b, -1))
            top.setIcon(0, theme.icon("book", "accent"))
            top.setFlags(top.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate
                         | Qt.ItemFlag.ItemIsEditable)
            font = top.font(0)
            font.setBold(True)
            top.setFont(0, font)
            self.tree.addTopLevelItem(top)
            for i, c in enumerate(book.items):
                it = QTreeWidgetItem([c.display_title, c.number_label, format_duration(c.duration), "",
                                      "ja" if c.has_subtitles else "–", self._hint(c)])
                it.setData(0, _ROLE, (b, i))
                it.setToolTip(C_HINT, str(c.path))
                it.setToolTip(C_SUB, "Untertitel liefern Vorschläge für die Kapitelnamen")
                top.addChild(it)
                it.setCheckState(0, Qt.CheckState.Unchecked if self._locked(c) or c.id in self._unchecked
                                 else Qt.CheckState.Checked)
                it.setFlags((it.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEditable)
                            & ~(Qt.ItemFlag.ItemIsEnabled if self._locked(c) else Qt.ItemFlag.NoItemFlags))
                if len(c.audio_tracks) > 1 and not self._locked(c):
                    self.tree.setItemWidget(it, C_AUDIO, self._track_box(c, it))
                elif c.audio_tracks:
                    it.setText(C_AUDIO, track_label(c.audio_tracks[min(c.audio_track, len(c.audio_tracks) - 1)]))
                if c is current:
                    self.tree.setCurrentItem(it)
            top.setExpanded(True)
        broken = [c for c in self.candidates if c.error]
        if broken:
            top = QTreeWidgetItem([f"Nicht verwendbar ({len(broken)})"])
            top.setIcon(0, theme.icon("warning", "warning"))
            self.tree.addTopLevelItem(top)
            for c in broken:
                it = QTreeWidgetItem([c.path.name, "", "", "", "", c.error])
                it.setToolTip(0, str(c.path))
                it.setToolTip(C_HINT, c.error)
                for col in range(6):
                    it.setForeground(col, QBrush(theme.color("text_secondary")))
                top.addChild(it)
            top.setExpanded(True)
        self._building = False
        self._update_buttons()

    def _track_box(self, c: Candidate, item: QTreeWidgetItem) -> QComboBox:
        box = QComboBox()
        for t in c.audio_tracks:
            box.addItem(track_label(t), t.index)
        box.setCurrentIndex(box.findData(c.audio_track))

        def changed(_i: int) -> None:
            c.choose_audio(box.currentData())
            item.setText(C_SUB, "ja" if c.has_subtitles else "–")
            self._refresh_titles()

        box.currentIndexChanged.connect(changed)
        return box

    def _refresh_titles(self) -> None:
        """Automatische Titel von Einzel-Hörbüchern nachziehen (enthalten Nummer und „(Hörfassung)“)."""
        self._building = True
        for i, book in enumerate(self.books):
            if len(book.items) == 1 and not book.custom:
                book.title = book.items[0].episode_title()
                self.tree.topLevelItem(i).setText(0, book.title)
        self._building = False

    # -- Bearbeiten -------------------------------------------------------------
    def _key(self, item: QTreeWidgetItem | None) -> tuple[int, int] | None:
        data = item.data(0, _ROLE) if item is not None else None
        return tuple(data) if data is not None else None

    def _edit(self, item: QTreeWidgetItem, column: int) -> None:
        key = self._key(item)
        if key and (column == C_TITLE or (column == C_NUM and key[1] < 0)):
            self.tree.editItem(item, column)

    def _item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        key = self._key(item)
        if self._building or key is None:
            return
        b, i = key
        book = self.books[b]
        if i < 0:
            text = item.text(column).strip()
            if column == C_TITLE and text != book.title:
                book.custom = bool(text)
                book.title = text or book.title
                QTimer.singleShot(0, self.regroup if not text else self.rebuild)
            elif column == C_NUM and text != book.items[0].series:
                for c in book.items:
                    c.series = text
                QTimer.singleShot(0, self.regroup)  # erst nach dem Ende der Eingabe neu aufbauen
        else:
            c = book.items[i]
            if column == C_TITLE:
                if item.checkState(0) == Qt.CheckState.Checked:
                    self._unchecked.discard(c.id)
                elif not self._locked(c):
                    self._unchecked.add(c.id)
                text = item.text(0).strip()
                if text != c.display_title:
                    c.title = text
                    self._building = True
                    item.setText(0, c.display_title)
                    self._building = False
                    self._refresh_titles()
        self._update_buttons()

    def move_current(self, delta: int) -> None:
        key = self._key(self.tree.currentItem())
        if key is None or key[1] < 0:
            return
        items = self.books[key[0]].items
        new = key[1] + delta
        if 0 <= new < len(items):
            items[key[1]], items[new] = items[new], items[key[1]]
            self.rebuild(items[new])

    # -- Ergebnis -----------------------------------------------------------------
    def _chosen(self, book: Book) -> list[Candidate]:
        return [c for c in book.items if not self._locked(c) and c.id not in self._unchecked]

    def _update_buttons(self) -> None:
        n_books = sum(bool(self._chosen(b)) for b in self.books)
        n_files = sum(len(self._chosen(b)) for b in self.books)
        self.add_btn.setEnabled(n_files > 0 and not self._busy)
        key = self._key(self.tree.currentItem())
        movable = key is not None and key[1] >= 0 and key[0] < len(self.books)
        self.up_btn.setEnabled(movable and key[1] > 0)
        self.down_btn.setEnabled(movable and key[1] < len(self.books[key[0]].items) - 1)
        if self.candidates and not self._busy:
            self.summary.setText(f"{n_files} {'Video' if n_files == 1 else 'Videos'} → {n_books} "
                                 f"{'Hörbuch' if n_books == 1 else 'Hörbücher'}. "
                                 "Titel und Serie per Doppelklick ändern.")

    def result_books(self) -> list[tuple[str, list[Episode]]]:
        """Angehaktes als (Hörbuchtitel, Folgen) für ``QueueStore.add_group``."""
        author = self.author.text()
        return [(b.title, [c.to_episode(author) for c in self._chosen(b)]) for b in self.books if self._chosen(b)]

    def done(self, result: int) -> None:
        """Schließen auf jedem Weg: laufende Prüfung abbrechen, späte Rückmeldungen ignorieren."""
        self._closed = True
        self.cancel.set()
        super().done(result)
