"""Reiter „Warteliste“: Hörbücher (Gruppen) mit ihren Sendungen, Häkchen für Mehrfachaktionen.

Bedienkonzept
-------------
* Jede Zeile hat ein Häkchen. Das Häkchen eines Hörbuchs schaltet alle seine
  Sendungen mit (Qt „AutoTristate“: teilweise angehakt = Zwischenzustand).
* Intern merken wir uns nur die **angehakten Sendungen** (``job_id``). Daraus
  ergibt sich der Zustand der Hörbuch-Häkchen; die Auswahl übersteht so jedes
  Neuzeichnen der Liste.
* Aktionen wirken auf die angehakten Sendungen. Ist nichts angehakt, wirkt ein
  Rechtsklick auf die Zeile unter der Maus (Hörbuch = alle seine Sendungen).
* „Zusammenführen“ löst die angehakten Sendungen – auch aus verschiedenen
  Hörbüchern – heraus und macht daraus ein neues Hörbuch.
* **Drag & Drop** (``QueueTree``): Folgen innerhalb eines Hörbuchs umsortieren,
  in ein anderes Hörbuch ziehen oder zwischen Hörbücher ziehen (→ eigenes
  Hörbuch); ganze Hörbücher umsortieren. Qt bewegt dabei selbst nichts – der
  Drop wird in eine Store-Operation übersetzt und die Liste neu aufgebaut.
* ⌥↑/⌥↓ verschieben die aktuelle Zeile, ⌘Z macht die letzte Strukturänderung
  rückgängig. „Serien erkennen …“ öffnet den Vorschau-Dialog.
* „Eigene Videos …“ (seit 0.4.0) öffnet den Import-Dialog; Dateien und Ordner lassen sich dafür
  auch aus dem Finder auf die Warteliste ziehen.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMenu, QMessageBox, QPushButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..models import EpisodeState, GroupState
from ..series import parse_number
from ..pipeline import QueueStore
from . import theme
from .import_dialog import dropped_paths
from .widgets import CheckBoxDelegate, copy_text, format_duration

#: Zustand → Farb-Token (theme.Tokens)
STATE_COLORS = {
    "fehlgeschlagen": "danger",
    "fertig": "success",
    "bereit": "accent",
}

_ROLE = Qt.ItemDataRole.UserRole

# Spalten
C_TITLE, C_NUM, C_CHANNEL, C_DUR, C_STATE, C_PROGRESS, C_HINT = range(7)

_POS = {
    QAbstractItemView.DropIndicatorPosition.AboveItem: "above",
    QAbstractItemView.DropIndicatorPosition.BelowItem: "below",
    QAbstractItemView.DropIndicatorPosition.OnItem: "on",
    QAbstractItemView.DropIndicatorPosition.OnViewport: "end",
}


class QueueTree(QTreeWidget):
    """Baum mit Drag & Drop. Meldet Drops als (Quelle, Ziel, Position) statt selbst Zeilen zu bewegen."""

    drop_requested = Signal(tuple, tuple, str)
    files_dropped = Signal(list)  # Dateien/Ordner aus dem Finder (Pfade)

    def __init__(self):
        super().__init__()
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    # Drops aus anderen Programmen (Finder) sind Importe; nur eigene Zeilen werden verschoben.
    def _external_paths(self, event) -> list[Path]:
        return dropped_paths(event.mimeData()) if event.source() is not self else []

    def dragEnterEvent(self, event):
        if self._external_paths(event):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if self._external_paths(event):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        paths = self._external_paths(event)
        if paths:
            # „Kopieren“ melden: Der Finder darf die Originale nicht als verschoben betrachten
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            QTimer.singleShot(0, lambda: self.files_dropped.emit(paths))
            return
        if event.source() is not self:  # Fremdes ohne Dateien (z. B. Text) nicht als Verschieben deuten
            event.ignore()
            return
        src = self.currentItem()
        target = self.itemAt(event.position().toPoint())
        pos = _POS.get(self.dropIndicatorPosition(), "end")
        # Qt soll nichts verschieben/löschen – wir übersetzen den Drop selbst.
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        if src is None:
            return
        src_key = tuple(src.data(0, _ROLE))
        tgt_key = tuple(target.data(0, _ROLE)) if target is not None and pos != "end" else ()
        # Erst nach Ende des Drag-Vorgangs umbauen (der Baum wird dabei neu aufgebaut).
        QTimer.singleShot(0, lambda: self.drop_requested.emit(src_key, tgt_key, pos))


class QueueTab(QWidget):
    start_requested = Signal()
    stop_requested = Signal()
    retry_requested = Signal()  # alle Fehlgeschlagenen
    retry_groups_requested = Signal(list)  # nur bestimmte Hörbücher (IDs)
    search_requested = Signal(str)  # Suche nach fehlenden Folgen (Suchtext)
    import_requested = Signal(list)  # eigene Videos importieren (Pfade; leer = im Dialog wählen)
    status = Signal(str)
    counts_changed = Signal(int, int, int)  # offen, fertig, mit Fehlern (Zähler in der Seitenleiste)

    def __init__(self, store: QueueStore):
        super().__init__()
        self.store = store
        self._progress_text: dict[str, str] = {}  # job_id/group_id → Fortschrittstext
        self._checked: set[str] = set()  # angehakte Sendungen (job_id)
        self._building = False  # unterdrückt itemChanged während des Neuaufbaus

        layout = QVBoxLayout(self)
        ctl = QHBoxLayout()
        # Hauptaktion in Akzentfarbe; Symbole statt Textzeichen (▶ ■ ↻), siehe theme.py
        self.start_btn = theme.primary(QPushButton("Abarbeitung starten / fortsetzen"), "play")
        self.start_btn.clicked.connect(self.start_requested)
        self.stop_btn = theme.with_icon(QPushButton("Anhalten"), "stop")
        self.stop_btn.clicked.connect(self.stop_requested)
        self.stop_btn.setEnabled(False)
        self.retry_btn = theme.with_icon(QPushButton("Fehlgeschlagene wiederholen"), "retry")
        self.retry_btn.setToolTip("Alle fehlgeschlagenen Einträge zurücksetzen und erneut starten")
        self.retry_btn.clicked.connect(self.retry_requested)
        ctl.addWidget(self.start_btn)
        ctl.addWidget(self.stop_btn)
        ctl.addWidget(self.retry_btn)
        ctl.addStretch(1)
        self.summary = theme.set_role(QLabel(), "count")
        # Der Text darf das Fenster nicht verbreitern: Mindestbreite 1 statt Textbreite –
        # bei sehr schmalem Fenster wird er rechts abgeschnitten (vollständig im Tooltip).
        self.summary.setMinimumWidth(1)
        self.summary.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        ctl.addWidget(self.summary, 1)
        layout.addLayout(ctl)

        self.tree = QueueTree()
        self.tree.drop_requested.connect(self.handle_drop)
        self.tree.files_dropped.connect(self.import_requested)
        self.tree.setHeaderLabels(["Hörbuch / Sendung", "Folge", "Sender", "Dauer", "Status", "Fortschritt", "Hinweis"])
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setAlternatingRowColors(True)
        # Häkchen selbst zeichnen (robust gegen macOS-Stil/Skalierung, siehe CheckBoxDelegate)
        self.tree.setItemDelegateForColumn(0, CheckBoxDelegate(self.tree))
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.itemChanged.connect(self._item_changed)
        # Alle Spalten per Maus verstellbar; „Hinweis“ (letzte) füllt den Rest.
        hh = self.tree.header()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(True)
        for col, width in ((C_TITLE, 380), (C_NUM, 90), (C_CHANNEL, 70), (C_DUR, 70), (C_STATE, 100),
                           (C_PROGRESS, 150)):
            hh.resizeSection(col, width)
        layout.addWidget(self.tree, 1)
        self.empty = theme.EmptyState(self.tree, "queue", "Die Warteliste ist leer",
                                      "In der Suche Sendungen anhaken und „Einzeln zur Warteliste“ oder „Als ein Hörbuch“ wählen – "
                                      "oder eigene Videos aus dem Finder hierher ziehen.")
        # Tastenkürzel: ⌥↑/⌥↓ verschieben, ⌘Z macht rückgängig
        for keys, delta in (("Alt+Up", -1), ("Alt+Down", 1)):
            sc = QShortcut(QKeySequence(keys), self.tree)
            sc.activated.connect(lambda d=delta: self._move_current(d))
        undo_sc = QShortcut(QKeySequence(QKeySequence.StandardKey.Undo), self)
        undo_sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        undo_sc.activated.connect(self.undo)

        # Schlanke Aktionsleiste für die angehakten Einträge – zweizeilig, damit das Fenster
        # auch auf einem 13″-MacBook (mit „Größerer Text“) schmal genug werden kann:
        #   [n angehakt]  [Zusammenführen]     [Entfernen]     [Wiederholen]        [Alle anhaken]
        #                 [Serien erkennen …]  [↶ Rückgängig]  [Eigene Videos …]     [Keine]
        bar = QGridLayout()
        bar.setHorizontalSpacing(8)
        bar.setVerticalSpacing(10)  # Luft zwischen den übereinanderliegenden Knöpfen
        self.checked_label = theme.set_role(QLabel(), "count")
        bar.addWidget(self.checked_label, 0, 0)
        self.merge_btn = theme.with_icon(QPushButton("Zu einem Hörbuch zusammenführen"), "merge")
        self.merge_btn.clicked.connect(lambda: self.merge(self._checked_ids()))
        self.remove_btn = theme.destructive(QPushButton("Entfernen"), "trash")
        self.remove_btn.clicked.connect(lambda: self.remove(self._checked_ids()))
        self.retry_sel_btn = theme.with_icon(QPushButton("Wiederholen"), "retry")
        self.retry_sel_btn.clicked.connect(lambda: self.retry(self._checked_ids()))
        for col, b in enumerate((self.merge_btn, self.remove_btn, self.retry_sel_btn), start=1):
            bar.addWidget(b, 0, col)
        self.series_btn = theme.with_icon(QPushButton("Serien erkennen …"), "series")
        self.series_btn.setToolTip("Folgen derselben Serie erkennen, zusammenfassen und in die richtige Reihenfolge "
                                   "bringen (wirkt auf angehakte Sendungen, sonst auf alle offenen)")
        self.series_btn.clicked.connect(self.detect_series)
        bar.addWidget(self.series_btn, 1, 1)
        self.undo_btn = theme.with_icon(QPushButton("Rückgängig"), "undo")
        self.undo_btn.setToolTip("Letzte Änderung der Warteliste zurücknehmen (⌘Z)")
        self.undo_btn.clicked.connect(self.undo)
        bar.addWidget(self.undo_btn, 1, 2)
        self.import_btn = theme.with_icon(QPushButton("Eigene Videos …"), "plus")
        self.import_btn.setToolTip("Eigene Videodateien oder ganze Staffeln zu Hörbüchern machen (⌘O)")
        self.import_btn.clicked.connect(lambda: self.import_requested.emit([]))
        bar.addWidget(self.import_btn, 1, 3)
        bar.setColumnStretch(4, 1)
        all_btn = QPushButton("Alle anhaken")
        all_btn.clicked.connect(lambda: self.set_all_checked(True))
        none_btn = QPushButton("Keine")
        none_btn.clicked.connect(lambda: self.set_all_checked(False))
        bar.addWidget(all_btn, 0, 5)
        bar.addWidget(none_btn, 1, 5)
        layout.addLayout(bar)
        hint = theme.hint_label("Häkchen setzen und eine Aktion wählen – oder Rechtsklick für alle Befehle. Reihenfolge per "
                      "Ziehen mit der Maus oder ⌥↑/⌥↓ ändern; Folgen lassen sich auch in ein anderes Hörbuch ziehen. "
                      "Ein Hörbuch entsteht aus allen Sendungen seiner Gruppe.")
        layout.addWidget(hint)
        self.refresh()

    # ------------------------------------------------------------------
    def set_running(self, running: bool):
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)

    def set_progress(self, key: str, text: str, fraction: float):
        self._progress_text[key] = f"{text} {fraction * 100:.0f} %"
        item = self._find_item(key)
        if item is not None:
            self._building = True
            item.setText(C_PROGRESS, self._progress_text[key])
            self._building = False

    def _find_item(self, key: str) -> QTreeWidgetItem | None:
        for i in range(self.tree.topLevelItemCount()):
            g = self.tree.topLevelItem(i)
            if g.data(0, _ROLE)[1] == key:
                return g
            for k in range(g.childCount()):
                c = g.child(k)
                if c.data(0, _ROLE)[2] == key:
                    return c
        return None

    # -- Aufbau ----------------------------------------------------------
    def refresh(self):
        """Baum aus dem Store neu aufbauen; Häkchen, Auswahl und Aufklappzustand bleiben erhalten."""
        current = self.tree.currentItem()
        current_key = tuple(current.data(0, _ROLE)) if current is not None else None
        collapsed = {self.tree.topLevelItem(i).data(0, _ROLE)[1]
                     for i in range(self.tree.topLevelItemCount()) if not self.tree.topLevelItem(i).isExpanded()}
        self._building = True
        self.tree.clear()
        n_open = n_done = n_failed = 0
        existing: set[str] = set()
        with self.store.lock:
            for g in self.store.groups:
                total = sum(j.episode.duration for j in g.jobs)
                gi = QTreeWidgetItem([
                    g.title + (f"  ({len(g.jobs)} Folgen)" if g.is_series else ""), "",
                    ", ".join(dict.fromkeys(j.episode.channel for j in g.jobs)),
                    format_duration(total), g.state.value,
                    self._progress_text.get(g.id, "") if g.state == GroupState.ENCODING else "",
                    g.error or (Path(g.output_file).name if g.output_file else ""),
                ])
                gi.setData(0, _ROLE, ("g", g.id))
                gi.setIcon(0, theme.icon("book", "accent"))  # Hörbuch-Zeile (früher Emoji 📚)
                # AutoTristate: Häkchen des Hörbuchs folgt seinen Sendungen und umgekehrt.
                gi.setFlags(gi.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
                f = gi.font(0)
                f.setBold(True)
                gi.setFont(0, f)
                self._color(gi, g.state.value)
                if g.state == GroupState.DONE:
                    n_done += 1
                elif g.state == GroupState.FAILED or any(j.state == EpisodeState.FAILED for j in g.jobs):
                    n_failed += 1
                else:
                    n_open += 1
                self.tree.addTopLevelItem(gi)
                for j in g.jobs:
                    existing.add(j.job_id)
                    busy = j.state in (EpisodeState.DOWNLOADING, EpisodeState.PROCESSING)
                    num = parse_number(j.episode.title)
                    ji = QTreeWidgetItem([
                        j.episode.title, num.label if num else "", j.episode.channel,
                        format_duration(j.episode.duration), j.state.value,
                        self._progress_text.get(j.job_id, "") if busy else "",
                        j.error + (f" (Versuch {j.attempts})" if j.attempts and j.error else ""),
                    ])
                    ji.setData(0, _ROLE, ("j", g.id, j.job_id))
                    ji.setFlags(ji.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    ji.setToolTip(C_HINT, j.error)
                    self._color(ji, j.state.value)
                    gi.addChild(ji)
                    ji.setCheckState(0, Qt.CheckState.Checked if j.job_id in self._checked else Qt.CheckState.Unchecked)
                gi.setExpanded(g.id not in collapsed and g.state != GroupState.DONE)
        self._checked &= existing  # entfernte Sendungen vergessen
        # aktuelle Zeile wiederherstellen
        if current_key is not None:
            for i in range(self.tree.topLevelItemCount()):
                gi = self.tree.topLevelItem(i)
                for it in [gi] + [gi.child(k) for k in range(gi.childCount())]:
                    if tuple(it.data(0, _ROLE)) == current_key:
                        self.tree.setCurrentItem(it)
        self._building = False
        self.summary.setText(f"{n_open} offen · {n_done} fertig · {n_failed} mit Fehlern")
        self.summary.setToolTip(self.summary.text())
        self.counts_changed.emit(n_open, n_done, n_failed)
        self._update_bar()
        self.undo_btn.setEnabled(self.store.can_undo)

    @staticmethod
    def _color(item: QTreeWidgetItem, state: str):
        """Status farbig (Farbtöne aus theme.py, passend zu Hell/Dunkel); der Text bleibt die Hauptinformation."""
        if state in STATE_COLORS:
            item.setForeground(C_STATE, QBrush(theme.color(STATE_COLORS[state])))

    # -- Häkchen ---------------------------------------------------------
    def _item_changed(self, item: QTreeWidgetItem, column: int):
        if self._building or column != 0:
            return
        data = item.data(0, _ROLE)
        if data[0] != "j":
            return  # Hörbuch-Häkchen wirkt über AutoTristate auf die Sendungen
        if item.checkState(0) == Qt.CheckState.Checked:
            self._checked.add(data[2])
        else:
            self._checked.discard(data[2])
        self._update_bar()

    def _checked_ids(self) -> list[str]:
        """Angehakte Sendungen in Warteliste-Reihenfolge."""
        with self.store.lock:
            return [j.job_id for g in self.store.groups for j in g.jobs if j.job_id in self._checked]

    def set_all_checked(self, on: bool):
        with self.store.lock:
            self._checked = {j.job_id for g in self.store.groups for j in g.jobs} if on else set()
        self.refresh()

    def set_checked(self, job_ids: list[str], on: bool = True):
        if on:
            self._checked.update(job_ids)
        else:
            self._checked.difference_update(job_ids)
        self.refresh()

    def _update_bar(self):
        n = len(self._checked)
        self.checked_label.setText(f"{n} angehakt:")
        self.merge_btn.setEnabled(n >= 2)
        self.remove_btn.setEnabled(n > 0)
        self.retry_sel_btn.setEnabled(n > 0)

    # -- Aktionen (wirken auf eine Liste von Sendungen) ----------------
    def _groups_of(self, job_ids: list[str]) -> list[str]:
        gids = []
        for jid in job_ids:
            g = self.store.group_of(jid)
            if g is not None and g.id not in gids:
                gids.append(g.id)
        return gids

    def merge(self, job_ids: list[str]):
        if len(job_ids) < 2:
            QMessageBox.information(self, "Zusammenführen", "Bitte mindestens zwei Sendungen anhaken.")
            return
        from ..series import series_name

        wanted = set(job_ids)
        eps = [j.episode for g in self.store.groups for j in g.jobs if j.job_id in wanted]
        suggestion = series_name(eps)
        title, ok = QInputDialog.getText(self, "Zu einem Hörbuch zusammenführen",
                                         f"{len(job_ids)} Sendungen werden zu einem Hörbuch.\nTitel des Hörbuchs:",
                                         text=suggestion)
        if not ok:
            return
        g = self.store.merge_jobs(job_ids, title)
        if g is None:
            QMessageBox.information(self, "Zusammenführen",
                                    "Nicht möglich: Es braucht mindestens zwei Sendungen aus noch nicht fertigen, "
                                    "gerade nicht bearbeiteten Hörbüchern (oder sie bilden bereits genau ein Hörbuch).")
            return
        self._checked.clear()
        self.refresh()

    def split(self, job_ids: list[str]):
        n = self.store.split_jobs(job_ids)
        if not n:
            QMessageBox.information(self, "Aufteilen", "Nichts aufzuteilen (nur Sendungen aus Serien, "
                                    "die weder fertig noch gerade in Bearbeitung sind).")
        self.refresh()

    def remove(self, job_ids: list[str]):
        if not job_ids:
            return
        if QMessageBox.question(self, "Entfernen", f"{len(job_ids)} Sendung(en) aus der Warteliste entfernen?\n"
                                "Zwischendateien werden gelöscht; fertige Hörbücher und eigene Videodateien bleiben erhalten."
                                ) != QMessageBox.StandardButton.Yes:
            return
        _removed, skipped = self.store.remove_jobs(job_ids)
        if skipped:
            QMessageBox.information(self, "Entfernen", f"{skipped} Sendung(en) werden gerade bearbeitet und "
                                    "können erst nach dem Anhalten entfernt werden.")
        self.refresh()

    def retry(self, job_ids: list[str]):
        gids = self._groups_of(job_ids)
        if gids:
            self.retry_groups_requested.emit(gids)

    def rename(self, gid: str):
        g = self.store.find_group(gid)
        if g is None:
            return
        title, ok = QInputDialog.getText(self, "Umbenennen", "Titel des Hörbuchs:", text=g.title)
        if ok:
            self.store.rename_group(gid, title)
            self.refresh()

    def move(self, key: tuple, delta: int):
        if key[0] == "g":
            self.store.move_group(key[1], delta)
        else:
            self.store.move_job(key[1], key[2], delta)
        self.refresh()

    def reveal(self, gid: str):
        g = self.store.find_group(gid)
        if g is not None and g.output_file and Path(g.output_file).exists():
            subprocess.run(["open", "-R", g.output_file], check=False)

    # -- Drag & Drop / Verschieben -------------------------------------
    def handle_drop(self, src: tuple, tgt: tuple, pos: str) -> bool:
        """Drop in eine Store-Operation übersetzen.

        :param src: Schlüssel der gezogenen Zeile (``("g", gid)`` oder ``("j", gid, jid)``)
        :param tgt: Schlüssel der Zielzeile (leer = unterhalb aller Einträge)
        :param pos: ``above`` | ``below`` | ``on`` | ``end``
        """
        st = self.store
        gids = [g.id for g in st.groups]
        ok = False
        if src[0] == "g":
            rest = [x for x in gids if x != src[1]]
            if not tgt:
                index = len(rest)
            else:
                anchor = tgt[1]  # bei einer Folge als Ziel: deren Hörbuch
                if anchor == src[1]:
                    return False
                index = rest.index(anchor) + (0 if pos == "above" and tgt[0] == "g" else 1)
            ok = st.move_group_to(src[1], index)
        else:
            jid = src[2]
            if not tgt:
                ok = st.move_job_to_new_group(jid, len(gids))
            elif tgt[0] == "j":
                target_group = st.find_group(tgt[1])
                rest = [j.job_id for j in target_group.jobs if j.job_id != jid]
                if tgt[2] == jid:
                    return False
                index = rest.index(tgt[2]) + (0 if pos == "above" else 1)
                ok = st.move_job_to(jid, tgt[1], index)
            elif pos == "on":
                ok = st.move_job_to(jid, tgt[1], len(st.find_group(tgt[1]).jobs))
            else:  # zwischen Hörbüchern → eigenes Hörbuch an dieser Stelle
                index = gids.index(tgt[1]) + (0 if pos == "above" else 1)
                ok = st.move_job_to_new_group(jid, index)
        if not ok:
            self.status.emit("Verschieben nicht möglich (fertige oder gerade bearbeitete Hörbücher sind gesperrt).")
        self.refresh()
        return ok

    def _move_current(self, delta: int):
        item = self.tree.currentItem()
        if item is not None:
            self.move(tuple(item.data(0, _ROLE)), delta)

    def undo(self):
        ok, msg = self.store.undo()
        self.status.emit(msg)
        if ok:
            self._checked.clear()
        self.refresh()

    def detect_series(self):
        from .series_dialog import SeriesDialog

        dlg = SeriesDialog(self.store, self._checked_ids() or None, self)
        dlg.search_requested.connect(self.search_requested)
        if dlg.exec() and dlg.proposals:
            n = self.store.apply_series(dlg.accepted_proposals())
            self._checked.clear()
            self.refresh()
            self.status.emit(f"{n} Serie(n) zusammengefasst und sortiert – mit ⌘Z rückgängig zu machen.")

    def clear_done(self):
        self.store.clear_done()
        self.refresh()

    # -- Kontextmenü ------------------------------------------------------
    def _context_menu(self, pos):
        self.build_context_menu(pos).exec(self.tree.viewport().mapToGlobal(pos))

    def build_context_menu(self, pos) -> QMenu:
        """Kontextmenü für die Position ``pos`` aufbauen (getrennt vom Anzeigen → testbar)."""
        item = self.tree.itemAt(pos)
        checked = self._checked_ids()
        key = tuple(item.data(0, _ROLE)) if item is not None else None
        if checked:
            targets, scope = checked, f"{len(checked)} angehakte"
        elif key is not None:
            g = self.store.find_group(key[1])
            targets = [j.job_id for j in g.jobs] if key[0] == "g" and g else ([key[2]] if key[0] == "j" else [])
            scope = "dieses Hörbuch" if key[0] == "g" else "diese Sendung"
        else:
            targets, scope = [], ""

        menu = QMenu(self)
        if targets:
            m = menu.addAction(f"Zu einem Hörbuch zusammenführen ({scope})", lambda: self.merge(targets))
            m.setEnabled(len(targets) >= 2)
            menu.addAction(f"In Einzel-Hörbücher aufteilen ({scope})", lambda: self.split(targets))
            menu.addAction(f"Wiederholen ({scope})", lambda: self.retry(targets))
            menu.addAction(f"Entfernen ({scope})", lambda: self.remove(targets))
            menu.addSeparator()
        if key is not None:
            gid = key[1]
            if key[0] == "g":
                menu.addAction("Umbenennen …", lambda: self.rename(gid))
            menu.addAction("Nach oben", lambda: self.move(key, -1))
            menu.addAction("Nach unten", lambda: self.move(key, 1))
            g = self.store.find_group(gid)
            if g is not None and g.state == GroupState.DONE and g.output_file:
                menu.addAction("Fertige Datei im Finder zeigen", lambda: self.reveal(gid))
            if not checked and targets:
                menu.addAction("Anhaken", lambda: self.set_checked(targets, True))
            title = item.text(0)
            menu.addAction("Titel kopieren", lambda: copy_text(title))
            menu.addSeparator()
        menu.addAction("Eigene Videos importieren …", lambda: self.import_requested.emit([]))
        menu.addAction("Serien erkennen …", self.detect_series)
        undo = menu.addAction("Rückgängig", self.undo)
        undo.setEnabled(self.store.can_undo)
        menu.addSeparator()
        menu.addAction("Alle anhaken", lambda: self.set_all_checked(True))
        menu.addAction("Keine anhaken", lambda: self.set_all_checked(False))
        menu.addAction("Fertige ausblenden", self.clear_done)
        return menu
