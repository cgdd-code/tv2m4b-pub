"""Dialog „Metadaten bearbeiten“ (Archiv): Felder, Cover, Kapitel und Transkript eines Hörbuchs.

Aufbau (Reiter):

* **Metadaten** – kuratierte, bearbeitbare Felder (``editing.EDITABLE_FIELDS``),
  beim Album ein Menü mit den Vorschlägen der Einstellung „Album-Feld“ und eine
  Vorschau „So zeigt es ein Player“.
* **Alle Felder** – sämtliche Tags nur zum Lesen (auch technische Felder).
* **Cover und Bilder** – eingebettete Bilder, Button „Cover gestalten …“.
* **Kapitel** – Kapiteltitel direkt in der Tabelle bearbeiten, „Suchen und
  Ersetzen“ für alle Titel, Neubeschriftung der Kapitelbilder.
* **Transkript** – nur lesen.

Gespeichert wird erst mit „Speichern“ (sicher über eine Kopie, siehe
``editing.save``). Geänderte Felder sind mit „●“ markiert; beim Schließen mit
ungespeicherten Änderungen fragt der Dialog nach.

Alle Listen, Tabellen und Bilder haben ein Kontextmenü (Kopieren, Bild sichern …);
Textfelder bringen das Qt-Menü mit (dank ``install_german_translation`` auf Deutsch).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEventLoop, QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QGuiApplication, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemDelegate, QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QProgressDialog,
    QPushButton, QScrollArea, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from .. import chapter_captions, cover, editing, imaging, mp4chapters, tagging
from . import theme
from .widgets import copy_image, copy_text, format_duration, format_size, run_in_background, save_image_as

log = logging.getLogger(__name__)

#: so viele Zeichen zeigt die Tabelle „Alle Felder“ je Feld (Rest im Detailfeld)
TABLE_CHARS = 300
#: Markierung geänderter Felder/Kapitel
CHANGED = "● "
#: Spalten der Kapiteltabelle
C_IMAGE, C_START, C_TITLE, C_TOP, C_BOTTOM = range(5)
#: Zusatzdaten in Tabellenzellen: letzter Kapiteltitel bzw. „Bildtext in der Datei vermerkt“
PREV_ROLE = Qt.ItemDataRole.UserRole + 1
KNOWN_ROLE = Qt.ItemDataRole.UserRole + 2
#: Kantenlänge der Live-Vorschau (Punkt)
PREVIEW = 320
#: Erst wenn das Speichern länger dauert (Millisekunden), erscheint das Fortschrittsfenster
PROGRESS_DELAY = 300


def _pixmap(data: bytes) -> QPixmap:
    pm = QPixmap()
    pm.loadFromData(data)
    return pm


def _image_menu(menu: QMenu, parent, data: bytes, name: str, show: bool = True) -> None:
    """Einträge „Bild anzeigen / kopieren / sichern unter …“ an ein Menü anhängen."""
    if show:
        menu.addAction("Bild anzeigen", lambda: ImageViewer(data, name, parent).exec())
    menu.addAction("Bild kopieren", lambda: copy_image(data))
    menu.addAction("Bild sichern unter …", lambda: save_image_as(parent, data, name))


def _fit_to_screen(widget: QWidget, width: int, height: int) -> None:
    """Fenstergröße wünschen, aber nie größer als der sichtbare Bildschirm (13″-MacBook)."""
    screen = widget.screen() or QGuiApplication.primaryScreen()
    if screen is not None:
        geo = screen.availableGeometry()
        width, height = min(width, geo.width() - 40), min(height, geo.height() - 60)
    widget.resize(width, height)


class ImageViewer(QDialog):
    """Einzelbild in Originalgröße (max. 800 px) anzeigen; Rechtsklick: kopieren/sichern."""

    def __init__(self, data: bytes, title: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        layout = QVBoxLayout(self)
        lbl = QLabel()
        pm = _pixmap(data)
        lbl.setPixmap(pm.scaled(800, 800, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        lbl.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        def menu(pos):
            m = QMenu(self)
            _image_menu(m, self, data, title, show=False)
            m.exec(lbl.mapToGlobal(pos))
        lbl.customContextMenuRequested.connect(menu)
        layout.addWidget(lbl)
        layout.addWidget(QLabel(f"{pm.width()} × {pm.height()} Pixel, {format_size(len(data))}"))


class MetadataDialog(QDialog):
    """Metadaten, Kapitel, Cover- und Kapitelbilder einer M4B-Datei anzeigen und bearbeiten.

    :param album_mode: Einstellung „Album-Feld“ (markiert den passenden Vorschlag)
    :param caption_default: Einstellung „Kapitelbilder beschriften“ – bei geändertem
        Titel werden die Bilder dann automatisch zur Neubeschriftung vorgemerkt
    :param edit_cover: öffnet den Cover-Editor für die Datei, ``True`` = Cover gespeichert
    """

    def __init__(self, path: Path, parent=None, album_mode: str = "titel", caption_default: bool = True,
                 edit_cover: Callable[[Path, QWidget], bool] | None = None):
        super().__init__(parent)
        self.path = path
        self.album_mode = album_mode
        self.caption_default = caption_default
        self._edit_cover = edit_cover
        self.saved_any = False  # wurde in diesem Dialog etwas gespeichert? (Archiv neu laden)
        self._loading = False
        self._saving = False  # Speichern läuft gerade (sperrt erneutes Speichern und Schließen)
        self._record = None  # Bildtexte aus der Datei (chapter_captions), None = älteres Hörbuch
        self._pad = 0  # Höhe eines unscharfen Streifens der Kapitelbilder (0 = keiner)
        self._img_width = 1000
        self._episodes: list[str | None] = []  # Folgentitel je Kapitel (Serie)
        self._last_book_title = ""  # Hörbuchtitel, dem „Kapitel X: …“ oben zuletzt folgte
        self._desc_touched = False  # Kurzbeschreibung eigenständig (folgt nicht mehr der Beschreibung)
        self._syncing_desc = False  # Kurzbeschreibung wird gerade automatisch gesetzt
        self.setWindowTitle(f"Metadaten – {path.name}[*]")
        _fit_to_screen(self, 1200, 780)
        layout = QVBoxLayout(self)

        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)  # Rechtsklick: Kopieren
        layout.addWidget(self.info)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self.tabs.addTab(self._build_fields_tab(), "Metadaten")
        self.tabs.addTab(self._build_all_fields_tab(), "Alle Felder")
        self.tabs.addTab(self._build_cover_tab(), "Cover und Bilder")
        self.tabs.addTab(self._build_chapter_tab(), "Kapitel")
        self.transcript = QPlainTextEdit()
        self.transcript.setReadOnly(True)
        self.tabs.addTab(self.transcript, "Transkript")

        self.buttons = QDialogButtonBox()
        self.save_btn = theme.primary(self.buttons.addButton("Speichern", QDialogButtonBox.ButtonRole.AcceptRole))
        self.save_btn.setShortcut(QKeySequence(QKeySequence.StandardKey.Save))  # ⌘S (nur wenn aktiv)
        self.save_btn.setToolTip("Änderungen in die Datei schreiben (⌘S)")
        self.revert_btn = self.buttons.addButton("Änderungen verwerfen", QDialogButtonBox.ButtonRole.ResetRole)
        close = self.buttons.addButton("Schließen", QDialogButtonBox.ButtonRole.RejectRole)
        close.setAutoDefault(False)
        self.save_btn.clicked.connect(self.save)
        self.revert_btn.clicked.connect(self.revert)
        close.clicked.connect(self.reject)
        layout.addWidget(self.buttons)
        # Kein Knopf reagiert auf die Eingabetaste (siehe keyPressEvent). Ohne das würde Qt einen Knopf
        # automatisch zum Standard machen – zuletzt das Menü „Vorschlag“ – und die Eingabetaste in einem
        # Feld würde ihn auslösen; als Standard würde „Speichern“ beim Ersetzen gleich mitspeichern.
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.load()

    # ------------------------------------------------------------------ Aufbau
    def _build_fields_tab(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        intro = QLabel("Diese Felder zeigen Hörbuch-Player an. Änderungen werden erst mit „Speichern“ in die Datei "
                       "geschrieben – ohne neu zu kodieren. Dateiname und Cover bleiben unverändert.")
        intro.setWordWrap(True)
        theme.hint(intro)
        outer.addWidget(intro)
        form_host = QWidget()
        self.form = QFormLayout(form_host)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.field_edits: dict[str, QLineEdit | QPlainTextEdit] = {}
        self.field_labels: dict[str, QLabel] = {}
        for f in editing.EDITABLE_FIELDS:
            if f.multiline:
                w = QPlainTextEdit()
                w.setTabChangesFocus(True)
                # Kurzbeschreibung (max. 255 Zeichen) braucht weniger Platz als Beschreibung/Kommentar
                w.setFixedHeight(w.fontMetrics().lineSpacing() * (3 if f.key == "desc" else 4) + 12)
                w.textChanged.connect(self._fields_changed)
                if f.key == "desc":
                    w.textChanged.connect(self._desc_user_changed)
                elif f.key == "ldes":
                    w.textChanged.connect(self._sync_short_description)
            else:
                w = QLineEdit()
                w.textChanged.connect(self._fields_changed)
            w.setToolTip(f"{f.hint}\n(Feld {f.key})")
            label = QLabel(f.label + ":")
            label.setToolTip(w.toolTip())
            self.field_edits[f.key], self.field_labels[f.key] = w, label
            if f.key == "©alb":  # Album: Eingabe + Menü mit den Vorschlägen
                row = QHBoxLayout()
                row.setContentsMargins(0, 0, 0, 0)
                row.addWidget(w, 1)
                self.album_btn = QPushButton("Vorschlag")  # QPushButton mit Menü = nativer Aufklapp-Button
                self.album_btn.setToolTip("Album aus Titel und Thema bilden – wie die Einstellung „Album-Feld“")
                self.album_menu = QMenu(self.album_btn)
                self.album_menu.aboutToShow.connect(self._fill_album_menu)
                self.album_btn.setMenu(self.album_menu)
                row.addWidget(self.album_btn)
                holder = QWidget()
                holder.setLayout(row)
                self.form.addRow(label, holder)
            elif f.key == "desc":  # Kurzbeschreibung: voller Text, Knopf zum Kürzen daneben
                row = QHBoxLayout()
                row.setContentsMargins(0, 0, 0, 0)
                row.addWidget(w, 1)
                col = QVBoxLayout()
                self.desc_from_long_btn = QPushButton("Aus Beschreibung")
                self.desc_from_long_btn.setToolTip("Kurzbeschreibung wieder aus der Beschreibung bilden (voller Text); "
                                                   "danach folgt sie Änderungen der Beschreibung wieder")
                self.desc_from_long_btn.clicked.connect(self.short_description_from_long)
                self.desc_shorten_btn = QPushButton(f"Auf {editing.DESC_MAX} Zeichen kürzen")
                self.desc_shorten_btn.setToolTip(
                    f"An einer Wortgrenze auf {editing.DESC_MAX} Zeichen kürzen (Ende „ [...]“). Technisch ist das "
                    "Feld nicht begrenzt, manche Player – v. a. von Apple – zeigen aber nur so viele Zeichen.")
                self.desc_shorten_btn.clicked.connect(self.shorten_short_description)
                col.addWidget(self.desc_from_long_btn)
                col.addWidget(self.desc_shorten_btn)
                col.addStretch(1)
                row.addLayout(col)
                holder = QWidget()
                holder.setLayout(row)
                self.form.addRow(label, holder)
            else:
                self.form.addRow(label, w)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(form_host)
        outer.addWidget(scroll, 1)
        box = QGroupBox("So zeigt es ein Player (etwa Apple Bücher, BookPlayer, audiobookshelf)")
        bl = QVBoxLayout(box)
        self.preview = QLabel()
        self.preview.setWordWrap(True)
        self.preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bl.addWidget(self.preview)
        outer.addWidget(box)
        return page

    def _build_all_fields_tab(self) -> QWidget:
        # In der Tabelle je Feld nur eine gekürzte Zeile (schnell, kein Beachball);
        # der vollständige Wert erscheint im Textfeld darunter, sobald eine Zeile gewählt ist.
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        tbl = QTableWidget(0, 2)
        tbl.setHorizontalHeaderLabels(["Feld", "Wert"])
        tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        tbl.verticalHeader().setVisible(False)
        tbl.setWordWrap(False)
        tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        tbl.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        tbl.customContextMenuRequested.connect(lambda pos: self.all_fields_menu(pos).exec(
            tbl.viewport().mapToGlobal(pos)))
        self.all_fields = tbl
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setPlaceholderText("Zeile anklicken, um den vollständigen Wert zu sehen")
        self.detail.setMaximumHeight(200)
        tbl.currentCellChanged.connect(lambda row, *_: self.detail.setPlainText(
            tbl.item(row, 1).data(Qt.ItemDataRole.UserRole) if row >= 0 and tbl.item(row, 1) else ""))
        hint = QLabel("Alle Felder der Datei, nur zum Lesen – auch technische Felder, die tv2m4b für die "
                      "Erkennung „schon archiviert“ und den Cover-Editor braucht.")
        hint.setWordWrap(True)
        theme.hint(hint)
        lay.addWidget(hint)
        lay.addWidget(tbl, 1)
        lay.addWidget(self.detail)
        return page

    def _build_cover_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.cover_btn = theme.with_icon(QPushButton("Cover gestalten …"), "image")
        self.cover_btn.setToolTip("Cover-Editor öffnen – wie „Cover gestalten“ im Archiv")
        self.cover_btn.clicked.connect(self.open_cover_editor)
        self.cover_btn.setEnabled(self._edit_cover is not None)
        row.addWidget(self.cover_btn)
        hint = QLabel("Doppelklick zeigt ein Bild groß, Rechtsklick kopiert oder sichert es.")
        theme.hint(hint)
        row.addWidget(hint, 1)
        lay.addLayout(row)
        self.covers = QListWidget()
        self.covers.setViewMode(QListWidget.ViewMode.IconMode)
        self.covers.setIconSize(QSize(220, 220))
        self.covers.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.covers.itemDoubleClicked.connect(
            lambda it: ImageViewer(it.data(Qt.ItemDataRole.UserRole), it.text(), self).exec())
        self.covers.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.covers.customContextMenuRequested.connect(lambda pos: self.cover_menu(pos).exec(
            self.covers.viewport().mapToGlobal(pos)))
        lay.addWidget(self.covers, 1)
        return page

    def _build_chapter_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        # Suchen und Ersetzen – wahlweise in Titeln, Bildtexten oben/unten oder überall
        sr = QHBoxLayout()
        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText("Suchen, z. B. „ (Audiodeskription)“")
        self.replace_edit = QLineEdit()
        self.replace_edit.setPlaceholderText("Ersetzen durch (leer = entfernen)")
        self.replace_col = QComboBox()
        for label, cols in (("in Titeln", (C_TITLE,)), ("im Bildtext oben", (C_TOP,)),
                            ("im Bildtext unten", (C_BOTTOM,)), ("in allen Spalten", (C_TITLE, C_TOP, C_BOTTOM))):
            self.replace_col.addItem(label, cols)
        self.replace_btn = QPushButton("Alle ersetzen")
        self.replace_btn.clicked.connect(self.replace_in_titles)
        self.find_edit.returnPressed.connect(self.replace_in_titles)
        self.replace_edit.returnPressed.connect(self.replace_in_titles)
        sr.addWidget(self.find_edit, 1)
        sr.addWidget(self.replace_edit, 1)
        sr.addWidget(self.replace_col)
        sr.addWidget(self.replace_btn)
        lay.addLayout(sr)
        self.replace_info = QLabel("Titel und Bildtexte per Doppelklick bearbeiten. Beim Suchen spielt Groß-/"
                                   "Kleinschreibung keine Rolle.")
        theme.hint(self.replace_info)
        self.replace_info.setWordWrap(True)
        lay.addWidget(self.replace_info)

        # Hinweis für Hörbücher von vor 0.2.8 (Bildtexte nicht in der Datei vermerkt)
        self.legacy_row = QWidget()
        lr = QHBoxLayout(self.legacy_row)
        lr.setContentsMargins(0, 0, 0, 0)
        self.legacy_info = QLabel(
            "Dieses Hörbuch wurde vor Version 0.2.8 erstellt: Die Spalten zeigen die Vorbelegung, die Bilder tragen "
            "noch die alte Beschriftung. Neu beschriftet werden geänderte Zeilen – oder mit dem Knopf alle.")
        self.legacy_info.setWordWrap(True)
        self.legacy_btn = QPushButton("Alle Bilder neu beschriften")
        self.legacy_btn.setCheckable(True)
        self.legacy_btn.setToolTip("Beim Speichern alle Kapitelbilder mit den Texten der Tabelle neu beschriften")
        self.legacy_btn.toggled.connect(lambda _on: self._chapters_touched())
        lr.addWidget(self.legacy_info, 1)
        lr.addWidget(self.legacy_btn)
        lay.addWidget(self.legacy_row)

        chap = QTableWidget(0, 5)
        chap.setHorizontalHeaderLabels(["Bild", "Start", "Titel", "Bildtext oben", "Bildtext unten"])
        hh = chap.horizontalHeader()
        for col in (C_TITLE, C_TOP, C_BOTTOM):
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        chap.verticalHeader().setVisible(False)
        chap.setIconSize(QSize(96, 96))
        chap.setColumnWidth(C_IMAGE, 110)
        chap.setColumnWidth(C_START, 60)
        chap.setWordWrap(True)
        chap.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
                             | QAbstractItemView.EditTrigger.SelectedClicked)
        chap.cellDoubleClicked.connect(self._chapter_double_clicked)
        chap.itemChanged.connect(self._chapter_changed)
        chap.currentCellChanged.connect(lambda *_: self._preview_timer.start())
        chap.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        chap.customContextMenuRequested.connect(lambda pos: self.chapter_menu(pos).exec(
            chap.viewport().mapToGlobal(pos)))
        self.chapters = chap
        # Rechtsklick auf eine Spaltenüberschrift: diese Spalte leeren
        hh.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        hh.customContextMenuRequested.connect(lambda pos: self.header_menu(hh.logicalIndexAt(pos)).exec(
            hh.mapToGlobal(pos)))

        # Knöpfe unter der Tabelle: Bildtexte neu generieren, Spalten leeren
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(chap, 1)
        bar = QHBoxLayout()
        self.regenerate_btn = QPushButton("Texte aus Metadaten neu generieren")
        self.regenerate_btn.setToolTip(
            "Bildtext oben und unten aller Kapitel neu aus den Metadaten bilden (Vorbelegung): oben „Kapitel X: "
            "Hörbuchtitel“, unten Folgentitel (Serie) bzw. Kapiteltitel (Einzelsendung). Kapiteltitel bleiben.")
        self.regenerate_btn.clicked.connect(lambda: self.restore_defaults(list(range(self.chapters.rowCount()))))
        bar.addWidget(self.regenerate_btn)
        bar.addStretch(1)
        bar.addWidget(QLabel("Spalte leeren:"))
        self.clear_btns: dict[int, QPushButton] = {}
        for col, label in ((C_TITLE, "Titel"), (C_TOP, "Bildtext oben"), (C_BOTTOM, "Bildtext unten")):
            b = QPushButton(label)
            b.setToolTip(f"Alle Einträge der Spalte „{label}“ leeren – rückgängig mit „Änderungen verwerfen“"
                         + (" (leere Titel werden beim Speichern zu „Kapitel n“)" if col == C_TITLE else
                            " (leerer Bildtext = Rand ohne Schrift)"))
            b.clicked.connect(lambda _=False, c=col: self.clear_column(c))
            bar.addWidget(b)
            self.clear_btns[col] = b
        ll.addLayout(bar)

        # Live-Vorschau des gewählten Kapitelbilds (so, wie es nach dem Speichern aussieht)
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(8, 0, 0, 0)
        self.image_preview = QLabel()
        self.image_preview.setFixedSize(PREVIEW, PREVIEW)
        self.image_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_preview.setStyleSheet("background: #222;")
        self.preview_info = QLabel()
        self.preview_info.setWordWrap(True)
        self.preview_info.setFixedWidth(PREVIEW)
        sl.addWidget(QLabel("<b>Vorschau</b>"))
        sl.addWidget(self.image_preview)
        sl.addWidget(self.preview_info)
        sl.addStretch(1)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(left)
        split.addWidget(side)
        split.setStretchFactor(0, 1)
        split.setCollapsible(1, True)
        lay.addWidget(split, 1)
        self._preview_timer = QTimer(self)  # Vorschau erst nach kurzer Tipp-Pause neu berechnen
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(150)
        self._preview_timer.timeout.connect(self.update_image_preview)
        return page

    # ------------------------------------------------------------------ Laden
    def load(self) -> None:
        """Alle Reiter aus der Datei (neu) füllen – beim Öffnen, nach Speichern und Verwerfen."""
        self._loading = True
        try:
            md = tagging.read_metadata(self.path)
            self._chapter_info = mp4chapters.read_chapters(self.path)
            ch = self._chapter_info
            self.info.setText(
                f"<b>{self.path.name}</b><br>Dauer {format_duration(md.duration)} · {md.codec} · "
                f"{md.bitrate // 1000} kbit/s · {md.channels} Kanal/Kanäle · {md.sample_rate} Hz · "
                f"{format_size(self.path.stat().st_size)} · {len(ch.chapters)} Kapitel"
                f"{' mit Bildern' if ch.has_images else ''}")
            self._orig = editing.read_fields(self.path)
            self._last_book_title = editing.caption_title(self._orig["©nam"], self._orig["©grp"])
            for key, w in self.field_edits.items():
                (w.setPlainText if isinstance(w, QPlainTextEdit) else w.setText)(self._orig[key])
                if isinstance(w, QLineEdit):
                    w.setCursorPosition(0)
            # „Geändert“ heißt: anders als direkt nach dem Laden **angezeigt** – nicht anders als der Rohtext
            # der Datei. Mehrzeilige Textfelder geben manche Zeichen anders zurück (geschütztes Leerzeichen →
            # Leerzeichen, Windows-Zeilenende → Zeilenumbruch); solche Beschreibungen galten sonst schon beim
            # Öffnen als geändert, obwohl niemand etwas eingegeben hat.
            self._orig = self.values()
            self._fill_all_fields(md)
            self._fill_covers(md.covers)
            self._fill_chapters()
            self.transcript.setPlainText(md.transcript or "(kein Transkript – die Sendung hatte keine Untertitel)")
            # Kurzbeschreibung folgt der Beschreibung nur, wenn sie bisher daraus gebildet war
            # (sonst hat sie jemand bewusst anders gesetzt – nicht überschreiben).
            # Als „daraus gebildet“ gilt der volle Text (seit 0.2.9) und die beim Erstellen auf
            # 255 Zeichen gekürzte Form (tagging.write_tags).
            full = editing.auto_short_description(self._orig["ldes"])
            self._desc_touched = editing.short_description(self._orig["desc"]) not in (
                full, editing.shorten_description(full))
            self.legacy_btn.setChecked(False)
            self.legacy_row.setVisible(ch.has_images and self._record is None)
            for w in (self.regenerate_btn, self.clear_btns[C_TOP], self.clear_btns[C_BOTTOM]):
                w.setEnabled(ch.has_images)  # ohne Kapitelbilder gibt es keine Bildtexte
        finally:
            self._loading = False
        self._update_state()

    def _fill_all_fields(self, md) -> None:
        tbl = self.all_fields
        tbl.setRowCount(len(md.tags))
        for r, (k, v) in enumerate(md.tags):
            one_line = " ⏎ ".join(x.strip() for x in v.splitlines() if x.strip())
            if len(one_line) > TABLE_CHARS:
                one_line = one_line[:TABLE_CHARS].rstrip() + " …"
            tbl.setItem(r, 0, QTableWidgetItem(k))
            item = QTableWidgetItem(one_line)
            item.setData(Qt.ItemDataRole.UserRole, v)  # vollständiger Wert für Detailfeld und Kopieren
            tbl.setItem(r, 1, item)
        self.detail.clear()

    def _fill_covers(self, covers: list[bytes]) -> None:
        self.covers.clear()
        for i, data in enumerate(covers):
            it = QListWidgetItem(QIcon(_pixmap(data)), "Cover" if i == 0 else f"Bild {i + 1}")
            it.setData(Qt.ItemDataRole.UserRole, data)
            self.covers.addItem(it)
        self.tabs.setTabText(2, f"Cover und Bilder ({len(covers)})")

    def _fill_chapters(self) -> None:
        """Kapiteltabelle füllen: Titel und Bildtexte (vermerkt oder Vorbelegung), Streifenhöhe, Folgen."""
        from mutagen.mp4 import MP4

        chap, chapters = self.chapters, self._chapter_info.chapters
        tags = MP4(self.path).tags or {}
        self._record = chapter_captions.read(tags)
        rec = self._record if self._record and len(self._record.chapters) == len(chapters) else None
        if self._record is not None and rec is None:
            log.warning("Bildtexte passen nicht zur Kapitelzahl – Vorbelegung wird verwendet")
        self._record = rec
        first = next((c.image for c in chapters if c.image), None)
        img = imaging.open_image(first) if first else None
        self._img_width = img.width if img else 1000
        self._pad = (rec.pad if rec and rec.pad else 0) or (cover.padding_top(img) if img else 0)
        self._episodes = ([c.episode for c in rec.chapters] if rec
                          else chapter_captions.episode_labels_from_file(tags, chapters))
        book = editing.caption_title(self._orig["©nam"], self._orig["©grp"])
        chap.setRowCount(len(chapters))
        for r, c in enumerate(chapters):
            img_item = QTableWidgetItem()
            if c.image:
                img_item.setIcon(QIcon(_pixmap(c.image)))
                img_item.setData(Qt.ItemDataRole.UserRole, c.image)
            img_item.setFlags(img_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            start = QTableWidgetItem(format_duration(c.start))
            start.setFlags(start.flags() & ~Qt.ItemFlag.ItemIsEditable)
            chap.setItem(r, C_IMAGE, img_item)
            chap.setItem(r, C_START, start)
            title = QTableWidgetItem(c.title)
            title.setData(Qt.ItemDataRole.UserRole, c.title.strip())  # Originaltitel (für „geändert“)
            title.setData(PREV_ROLE, c.title)  # letzter Titel (für „Bildtext unten folgt dem Titel“)
            title.setToolTip("Doppelklick zum Bearbeiten")
            chap.setItem(r, C_TITLE, title)
            known = rec.chapters[r] if rec else None
            top0 = known.top if known and known.top is not None else chapter_captions.top_default(
                r + 1, book, self.caption_default)
            bottom0 = known.bottom if known and known.bottom is not None else chapter_captions.bottom_default(
                r, c.title, self._episodes[r], self.caption_default)
            for col, text in ((C_TOP, top0), (C_BOTTOM, bottom0)):
                it = QTableWidgetItem(text)
                it.setData(Qt.ItemDataRole.UserRole, text)  # Text, der (vermutlich) im Bild steht
                it.setData(KNOWN_ROLE, bool(known and (known.top if col == C_TOP else known.bottom) is not None))
                if not c.image:
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                chap.setItem(r, col, it)
                self._mark_caption(it)
            chap.setRowHeight(r, 100 if c.image else chap.verticalHeader().defaultSectionSize())
        self.tabs.setTabText(3, f"Kapitel ({len(chapters)})")
        if chapters:
            chap.setCurrentCell(0, C_TITLE)
        self._preview_timer.start()

    # ------------------------------------------------------------------ Werte und Zustand
    def values(self) -> dict[str, str]:
        """Aktuelle Eingaben aller bearbeitbaren Felder."""
        return {k: (w.toPlainText() if isinstance(w, QPlainTextEdit) else w.text()) for k, w in self.field_edits.items()}

    def changed_fields(self) -> dict[str, str]:
        """Nur die geänderten Felder (Leerraum am Rand zählt nicht als Änderung)."""
        return {k: v for k, v in self.values().items() if v.strip() != self._orig.get(k, "").strip()}

    def chapter_titles(self) -> list[str]:
        return [self.chapters.item(r, 2).text() for r in range(self.chapters.rowCount())]

    def chapter_titles_changed(self) -> bool:
        return any(self.chapters.item(r, C_TITLE).text().strip() != self.chapters.item(r, C_TITLE).data(
            Qt.ItemDataRole.UserRole) for r in range(self.chapters.rowCount()))

    def captions(self, row: int) -> tuple[str, str]:
        """Bildtexte (oben, unten) einer Zeile, wie sie in der Tabelle stehen."""
        return (" ".join(self.chapters.item(row, C_TOP).text().split()),
                " ".join(self.chapters.item(row, C_BOTTOM).text().split()))

    def _image_changed(self, row: int) -> bool:
        """Wird das Bild dieser Zeile beim Speichern neu erzeugt?"""
        if not self.chapters.item(row, C_IMAGE).data(Qt.ItemDataRole.UserRole):
            return False
        if self.legacy_btn.isChecked() and self._record is None:
            return True
        return self.captions(row) != (self.chapters.item(row, C_TOP).data(Qt.ItemDataRole.UserRole),
                                      self.chapters.item(row, C_BOTTOM).data(Qt.ItemDataRole.UserRole))

    def changed_images(self) -> list[int]:
        return [r for r in range(self.chapters.rowCount()) if self._image_changed(r)]

    def chapter_edit(self) -> editing.ChapterEdit:
        """Kapitel-Änderung für ``editing.save``: neue Titel, nur geänderte Bilder, Bildtexte zum Vermerken."""
        rows = self.changed_images()
        record = None
        if rows:
            items = []
            for r in range(self.chapters.rowCount()):
                top, bottom = self.captions(r)
                if r in rows or self.chapters.item(r, C_TOP).data(KNOWN_ROLE):
                    items.append(chapter_captions.ChapterCaption(top, bottom, self._episodes[r]))
                else:  # Bild bleibt, sein Text ist unbekannt (älteres Hörbuch)
                    items.append(chapter_captions.ChapterCaption(None, None, self._episodes[r]))
            record = chapter_captions.CaptionRecord(self._pad, items)
        return editing.ChapterEdit(
            titles=self.chapter_titles() if self.chapter_titles_changed() else None,
            images={r: self.captions(r) for r in rows}, record=record)

    def defaults(self, row: int) -> tuple[str, str]:
        """Vorbelegung der Bildtexte einer Zeile aus aktuellem Hörbuch- und Kapiteltitel."""
        v = self.values()
        book = editing.caption_title(v["©nam"], v["©grp"])
        return (chapter_captions.top_default(row + 1, book, self.caption_default),
                chapter_captions.bottom_default(row, self.chapters.item(row, C_TITLE).text(), self._episodes[row],
                                                self.caption_default))

    def restore_defaults(self, rows: list[int]) -> None:
        """Bildtexte auf die Vorbelegung zurücksetzen (Kontextmenü)."""
        self.commit_open_edit()  # offene Zelle zuerst, sonst überschreibt sie das Ergebnis später
        for r in rows:
            if self.chapters.item(r, C_IMAGE).data(Qt.ItemDataRole.UserRole):
                top, bottom = self.defaults(r)
                self.chapters.item(r, C_TOP).setText(top)
                self.chapters.item(r, C_BOTTOM).setText(bottom)

    def commit_open_edit(self) -> None:
        """Eine noch offene Zelleingabe der Kapiteltabelle übernehmen.

        Auf dem Mac nehmen Knöpfe beim Klick keinen Fokus. Wer in eine Zelle tippt und dann ohne
        Eingabetaste „Speichern“, „Alle ersetzen“ oder „Schließen“ anklickt, hat den Text deshalb noch
        nicht in der Tabelle – er stünde nur im Zelleditor und ginge beim Neuladen verloren (oder würde
        erst später, nach dem Speichern, übernommen). Vor jeder solchen Aktion wird er hier übernommen.
        """
        tbl = self.chapters
        if tbl.state() != QAbstractItemView.State.EditingState:
            return
        for ed in tbl.viewport().findChildren(QLineEdit):
            # isHidden statt isVisible: Auch ein Editor auf dem gerade nicht gezeigten Reiter „Kapitel“
            # zählt (Zelle bearbeitet, dann zu „Metadaten“ gewechselt). Geschlossene Editoren sind
            # ausgeblendet, bis Qt sie löscht.
            if not ed.isHidden():
                tbl.commitData(ed)  # → itemChanged → _chapter_changed (Markierung, „unten folgt Titel“)
                tbl.closeEditor(ed, QAbstractItemDelegate.EndEditHint.NoHint)

    def is_dirty(self) -> bool:
        self.commit_open_edit()
        return bool(self.changed_fields()) or not self.chapter_edit().empty

    def unsaved_summary(self) -> list[str]:
        """Was ist ungespeichert? (für die Rückfrage beim Schließen und das Protokoll)"""
        labels = {f.key: f.label for f in editing.EDITABLE_FIELDS}
        items = [labels.get(k, k) for k in self.changed_fields()]
        rows = self.chapters.rowCount()
        titles = [r + 1 for r in range(rows) if self.chapters.item(r, C_TITLE).text().strip()
                  != self.chapters.item(r, C_TITLE).data(Qt.ItemDataRole.UserRole)]
        if titles:
            items.append(f"Kapiteltitel ({_numbers(titles)})")
        images = [r + 1 for r in self.changed_images()]
        if images:
            items.append(f"Kapitelbilder neu beschriften ({_numbers(images)})")
        return items

    def _fields_changed(self, *_):
        if self._loading:
            return
        # Hörbuchtitel/Thema geändert → „Kapitel X: …“ oben folgt, solange er der Vorbelegung entsprach
        v = self.values()
        book = editing.caption_title(v["©nam"], v["©grp"])
        if book != self._last_book_title:
            old, self._last_book_title = self._last_book_title, book
            for r in range(self.chapters.rowCount()):
                item = self.chapters.item(r, C_TOP)
                if item.text() == chapter_captions.top_default(r + 1, old, self.caption_default):
                    item.setText(chapter_captions.top_default(r + 1, book, self.caption_default))
        self._update_state()

    def _desc_user_changed(self):
        """Kurzbeschreibung von Hand geändert → folgt der Beschreibung nicht mehr automatisch."""
        if not self._loading and not self._syncing_desc:
            self._desc_touched = True

    def short_description_from_long(self) -> None:
        """Knopf „Aus Beschreibung“: voller Text der Beschreibung; folgt ihr danach wieder."""
        self._desc_touched = False
        self._sync_short_description()

    def shorten_short_description(self) -> None:
        """Knopf „Auf 255 Zeichen kürzen“ – gilt danach als eigener Text (folgt nicht mehr)."""
        w = self.field_edits["desc"]
        w.setPlainText(editing.shorten_description(w.toPlainText()))
        self._desc_touched = True

    def _sync_short_description(self):
        """Beschreibung geändert → Kurzbeschreibung daraus bilden (wie beim Erstellen), solange unberührt."""
        if self._loading or self._desc_touched:
            return
        self._syncing_desc = True
        try:
            self.field_edits["desc"].setPlainText(
                editing.auto_short_description(self.field_edits["ldes"].toPlainText()))
        finally:
            self._syncing_desc = False

    def _chapter_changed(self, item: QTableWidgetItem):
        if self._loading or item.column() not in (C_TITLE, C_TOP, C_BOTTOM):
            return
        self._loading = True  # setFont/setText lösen erneut itemChanged aus
        try:
            r = item.row()
            if item.column() == C_TITLE:
                # Einzelsendung: Bildtext unten folgt dem Kapiteltitel, solange er dessen Vorbelegung war
                prev = item.data(PREV_ROLE)
                bottom = self.chapters.item(r, C_BOTTOM)
                if bottom.text() == chapter_captions.bottom_default(r, prev, self._episodes[r], self.caption_default):
                    bottom.setText(chapter_captions.bottom_default(r, item.text(), self._episodes[r],
                                                                   self.caption_default))
                    self._mark_caption(bottom)
                item.setData(PREV_ROLE, item.text())
                font = QFont(item.font())
                font.setBold(item.text().strip() != item.data(Qt.ItemDataRole.UserRole))
                item.setFont(font)
            else:
                self._mark_caption(item)
        finally:
            self._loading = False
        self._chapters_touched()

    def _mark_caption(self, item: QTableWidgetItem) -> None:
        """Bildtext-Zelle markieren: fett = geändert, orange = zu lang (wird im Bild mit „…“ gekürzt)."""
        font = QFont(item.font())
        font.setBold(" ".join(item.text().split()) != item.data(Qt.ItemDataRole.UserRole))
        item.setFont(font)
        fits = cover.strip_text_fits(item.text(), self._img_width, self._pad) if self._pad else True
        item.setForeground(QBrush() if fits else QBrush(QColor(210, 110, 0)))
        item.setToolTip("Doppelklick zum Bearbeiten" if fits else
                        "Zu lang: Der Text wird im Bild auf zwei Zeilen in kleinster Schrift mit „…“ gekürzt.")

    def clear_column(self, col: int) -> None:
        """Alle bearbeitbaren Einträge einer Spalte (Titel, Bildtext oben/unten) leeren."""
        self.commit_open_edit()  # offene Zelle zuerst, sonst überschreibt sie das Ergebnis später
        for r in range(self.chapters.rowCount()):
            item = self.chapters.item(r, col)
            if item.flags() & Qt.ItemFlag.ItemIsEditable:
                item.setText("")

    def header_menu(self, col: int) -> QMenu:
        """Rechtsklick auf eine Spaltenüberschrift: Spalte leeren bzw. Bildtexte neu generieren."""
        menu = QMenu(self)
        names = {C_TITLE: "Titel", C_TOP: "Bildtext oben", C_BOTTOM: "Bildtext unten"}
        if col in names:
            menu.addAction(f"Spalte „{names[col]}“ leeren", lambda: self.clear_column(col))
        if col in (C_TOP, C_BOTTOM):
            menu.addAction("Texte aus Metadaten neu generieren",
                           lambda: self.restore_defaults(list(range(self.chapters.rowCount()))))
        return menu

    def _chapters_touched(self) -> None:
        if not self._loading:
            self._update_state()
            self._preview_timer.start()

    def update_image_preview(self) -> None:
        """Vorschau des gewählten Kapitelbilds – mit den Texten der Tabelle, wie nach dem Speichern."""
        r = self.chapters.currentRow()
        data = self.chapters.item(r, C_IMAGE).data(Qt.ItemDataRole.UserRole) if r >= 0 else None
        if not data:
            self.image_preview.clear()
            self.preview_info.setText("Kein Kapitelbild." if r >= 0 else "")
            return
        top, bottom = self.captions(r)
        changed = self._image_changed(r)
        out = cover.render_strips(data, top, bottom, pad=self._pad or None) if changed else data
        self.image_preview.setPixmap(_pixmap(out).scaled(PREVIEW, PREVIEW, Qt.AspectRatioMode.KeepAspectRatio,
                                                         Qt.TransformationMode.SmoothTransformation))
        notes = [f"Kapitel {r + 1}: " + ("wird beim Speichern neu beschriftet." if changed else "unverändert.")]
        for name, text in (("oben", top), ("unten", bottom)):
            if self._pad and not cover.strip_text_fits(text, self._img_width, self._pad):
                notes.append(theme.colored_html("warning", f"Bildtext {name} ist zu lang und wird gekürzt."))
        if not self._pad:
            notes.append("Dieses Bild hat keinen unscharfen Rand – Bildtexte sind nicht möglich.")
        self.preview_info.setText("<br>".join(notes))

    def _update_state(self) -> None:
        """Markierungen „●“, Vorschau, Fenstertitel [*] und Buttons nachführen."""
        changed = self.changed_fields()
        for f in editing.EDITABLE_FIELDS:
            lbl = self.field_labels[f.key]
            text = (CHANGED if f.key in changed else "") + f.label + ":"
            if f.key == "desc":  # Zeichenzähler: Player kürzen sonst unkontrolliert
                n_desc = len(editing.short_description(self.field_edits["desc"].toPlainText()))
                long_desc = n_desc > editing.DESC_MAX  # nur ein Hinweis – technisch nicht begrenzt
                color = theme.tokens().warning if long_desc else theme.tokens().text_secondary
                text += (f"<br><span style='font-weight: normal; color: {color};'>{n_desc} Zeichen"
                         f"{f' (Apple zeigt {editing.DESC_MAX})' if long_desc else ''}</span>")
                self.desc_shorten_btn.setEnabled(long_desc)
                self.desc_from_long_btn.setEnabled(self.field_edits["desc"].toPlainText().strip()
                                                   != editing.auto_short_description(
                                                       self.field_edits["ldes"].toPlainText()))
            lbl.setText(text)
            font = lbl.font()
            font.setBold(f.key in changed)
            lbl.setFont(font)
        self.tabs.setTabText(0, (CHANGED if changed else "") + "Metadaten")
        dirty_chapters = self.chapter_titles_changed() or bool(self.changed_images())
        self.tabs.setTabText(3, (CHANGED if dirty_chapters else "") + f"Kapitel ({self.chapters.rowCount()})")
        v = self.values()
        self.preview.setText(
            f"<b>{_esc(v['©nam']) or '(ohne Titel)'}</b><br>{_esc(v['©alb']) or '(kein Album)'}"
            f"<br><span style='color: {theme.tokens().text_secondary};'>{_esc(v['©ART']) or '(kein Interpret)'}</span>")
        dirty = bool(changed) or bool(dirty_chapters)
        self.setWindowModified(dirty)
        self.save_btn.setEnabled(dirty)
        self.revert_btn.setEnabled(dirty)

    def _fill_album_menu(self) -> None:
        """Menü „Vorschlag“: Album nach den drei Varianten der Einstellung „Album-Feld“."""
        self.album_menu.clear()
        v = self.values()
        topic, title = v["©grp"].strip(), v["©nam"].strip()
        for mode, label in tagging.ALBUM_MODES.items():
            value = tagging.album_value(mode, topic, title)
            text = f"{label.split(' (')[0]}:  {value}" + ("   (Einstellung)" if mode == self.album_mode else "")
            act = self.album_menu.addAction(text, lambda val=value: self.field_edits["©alb"].setText(val))
            act.setEnabled(bool(value))

    # ------------------------------------------------------------------ Kapitel
    def replace_in_titles(self) -> int:
        """„Alle ersetzen“ in der gewählten Spalte (Titel, Bildtext oben/unten oder alle).

        Groß/Klein wird nicht beachtet, doppelte Leerzeichen werden bereinigt.
        """
        self.commit_open_edit()  # offene Zelle zuerst, sonst überschreibt sie das Ergebnis später
        needle = self.find_edit.text()
        if not needle:
            self.replace_info.setText("Bitte zuerst einen Suchtext eingeben.")
            return 0
        rx = re.compile(re.escape(needle), re.IGNORECASE)
        count = 0
        for r in range(self.chapters.rowCount()):
            for col in self.replace_col.currentData():
                item = self.chapters.item(r, col)
                if not item.flags() & Qt.ItemFlag.ItemIsEditable:
                    continue
                new, n = rx.subn(self.replace_edit.text(), item.text())
                if n:
                    count += n
                    item.setText(re.sub(r"\s{2,}", " ", new).strip())
        where = self.replace_col.currentText()
        self.replace_info.setText(f"{count} Stelle(n) {where} ersetzt." if count
                                  else f"„{needle}“ kommt {where} nicht vor.")
        return count

    def _chapter_double_clicked(self, row: int, col: int):
        if col == 0:
            data = self.chapters.item(row, 0).data(Qt.ItemDataRole.UserRole)
            if data:
                ImageViewer(data, self.chapters.item(row, C_TITLE).text(), self).exec()

    # ------------------------------------------------------------------ Kontextmenüs (getrennt → testbar)
    def all_fields_menu(self, pos) -> QMenu:
        menu = QMenu(self)
        row = self.all_fields.indexAt(pos).row()
        if row >= 0:
            self.all_fields.selectRow(row)
            key = self.all_fields.item(row, 0).text()
            value = self.all_fields.item(row, 1).data(Qt.ItemDataRole.UserRole)
            menu.addAction("Wert kopieren", lambda: copy_text(value))
            menu.addAction("Feld und Wert kopieren", lambda: copy_text(f"{key}: {value}"))
            menu.addSeparator()
        menu.addAction("Alle Felder kopieren", lambda: copy_text("\n".join(
            f"{self.all_fields.item(r, 0).text()}: {self.all_fields.item(r, 1).data(Qt.ItemDataRole.UserRole)}"
            for r in range(self.all_fields.rowCount()))))
        return menu

    def cover_menu(self, pos) -> QMenu:
        menu = QMenu(self)
        it = self.covers.itemAt(pos)
        if it is not None:
            self.covers.setCurrentItem(it)
            _image_menu(menu, self, it.data(Qt.ItemDataRole.UserRole), f"{self.path.stem} – {it.text()}")
            menu.addSeparator()
        act = menu.addAction(theme.icon("image"), "Cover gestalten …", self.open_cover_editor)
        act.setEnabled(self._edit_cover is not None)
        return menu

    def chapter_menu(self, pos) -> QMenu:
        menu = QMenu(self)
        idx = self.chapters.indexAt(pos)
        rows = list(range(self.chapters.rowCount()))
        if idx.isValid():
            r, col = idx.row(), idx.column()
            self.chapters.setCurrentCell(r, col if col in (C_TITLE, C_TOP, C_BOTTOM) else C_TITLE)
            title_item = self.chapters.item(r, C_TITLE)
            menu.addAction("Titel bearbeiten", lambda: self.chapters.editItem(title_item))
            menu.addAction("Titel kopieren", lambda: copy_text(title_item.text()))
            menu.addAction("Startzeit kopieren", lambda: copy_text(self.chapters.item(r, C_START).text()))
            orig = title_item.data(Qt.ItemDataRole.UserRole)
            undo = menu.addAction("Ursprünglichen Titel wiederherstellen", lambda: title_item.setText(orig))
            undo.setEnabled(title_item.text() != orig)
            data = self.chapters.item(r, C_IMAGE).data(Qt.ItemDataRole.UserRole)
            if data:
                menu.addSeparator()
                top, bottom = self.chapters.item(r, C_TOP), self.chapters.item(r, C_BOTTOM)
                menu.addAction("Bildtext oben bearbeiten", lambda: self.chapters.editItem(top))
                menu.addAction("Bildtext unten bearbeiten", lambda: self.chapters.editItem(bottom))
                menu.addAction("Bildtexte kopieren", lambda: copy_text(f"{top.text()}\n{bottom.text()}"))
                act = menu.addAction("Bildtexte: Vorbelegung wiederherstellen", lambda: self.restore_defaults([r]))
                act.setEnabled(self.captions(r) != self.defaults(r))
                menu.addSeparator()
                _image_menu(menu, self, data, f"{self.path.stem} – Kapitel {r + 1}")
            menu.addSeparator()
        if self._chapter_info.has_images:
            act = menu.addAction("Bildtexte aller Kapitel: Vorbelegung wiederherstellen",
                                 lambda: self.restore_defaults(rows))
            act.setEnabled(any(self.captions(r) != self.defaults(r) for r in rows
                               if self.chapters.item(r, C_IMAGE).data(Qt.ItemDataRole.UserRole)))
        menu.addAction("Kapitelliste kopieren", lambda: copy_text("\n".join(
            f"{self.chapters.item(r, C_START).text()}  {self.chapters.item(r, C_TITLE).text()}" for r in rows)))
        return menu

    # ------------------------------------------------------------------ Aktionen
    def open_cover_editor(self) -> None:
        if self._edit_cover is None:
            return
        if self._edit_cover(self.path, self):
            self.saved_any = True
            # Nur Bilder und „Alle Felder“ neu laden – ungespeicherte Eingaben bleiben erhalten.
            md = tagging.read_metadata(self.path)
            self._fill_covers(md.covers)
            self._fill_all_fields(md)

    def revert(self) -> None:
        self.load()

    def save(self) -> bool:
        """Geänderte Felder/Kapitel sicher speichern (im Hintergrund, mit Fortschrittsanzeige)."""
        if self._saving:  # zweiter Klick, während das erste Speichern noch läuft
            return False
        self.commit_open_edit()
        errors = editing.validate(self.values())
        if errors:
            QMessageBox.warning(self, "Metadaten", "Bitte korrigieren:\n\n" + "\n".join(errors))
            return False
        changes, chapters = self.changed_fields(), self.chapter_edit()
        if not changes and chapters.empty:
            return True
        self._saving = True
        try:
            result = self._run_save(changes, chapters)
        finally:
            self._saving = False
        if "error" in result:
            log.error("Speichern fehlgeschlagen: %s", result["error"])
            QMessageBox.warning(self, "Metadaten", f"Speichern fehlgeschlagen – die Datei ist unverändert.\n\n"
                                                   f"{result['error']}")
            return False
        self.saved_any = True
        self.reload_after_save()
        return True

    def _run_save(self, changes: dict[str, str], chapters: editing.ChapterEdit) -> dict:
        """``editing.save`` im Hintergrund ausführen und warten; Ergebnis ``{"ok": True}`` oder ``{"error": Text}``.

        Gewartet wird auf das **Ergebnis**, nicht auf das Fortschrittsfenster. Früher lief hier
        ``progress.exec()``, beendet durch ``progress.close()`` im Rückruf. ``QProgressDialog.setValue`` verarbeitet
        aber selbst Ereignisse: Traf die Fertig-Meldung genau dabei ein (beim letzten ``setValue(100)`` fast
        immer), ging das Beenden der äußeren Schleife unter macOS verloren, und ``exec()`` wartete endlos. Die Datei war gespeichert, der Dialog hielt sie weiter für ungespeichert, und
        „Schließen“ fragte immer wieder nach (Rückmeldung zu 0.4.0). Deshalb legen die Rückrufe den Stand nur ab;
        ein Zeitgeber zeigt ihn an und beendet die Schleife – notfalls beim nächsten Takt noch einmal.
        """
        result: dict = {}
        state = {"value": 0, "text": "Speichern …"}  # letzter Stand, auch bevor das Fenster erscheint
        progress: QProgressDialog | None = None
        loop = QEventLoop(self)

        def finish(key, value):
            result[key] = value
            loop.quit()

        def report(frac, text):
            state["value"], state["text"] = int(frac * 100), text

        def tick():
            if result:
                loop.quit()
            elif progress is not None:
                progress.setLabelText(state["text"])
                progress.setValue(state["value"])  # verarbeitet Ereignisse, siehe oben

        run_in_background(lambda r: editing.save(self.path, changes, chapters, r),
                          lambda _: finish("ok", True), lambda msg: finish("error", msg), report)
        # Meist ist das Speichern sofort fertig: kurz ohne Fenster warten. Eingaben bleiben solange in der
        # Warteschlange, damit nichts getippt wird, das beim Neuladen verloren ginge.
        QTimer.singleShot(PROGRESS_DELAY, loop.quit)
        loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        if not result:
            progress = QProgressDialog(state["text"], "", 0, 100, self)
            progress.setCancelButton(None)  # Abbrechen mittendrin wäre unsicher – dauert nur Sekunden
            progress.setWindowModality(Qt.WindowModality.WindowModal)
            progress.setAutoClose(False)  # geschlossen wird nur unten, nie aus einem Rückruf heraus
            progress.setAutoReset(False)
            progress.setWindowTitle("Metadaten speichern")
            progress.setValue(state["value"])
            timer = QTimer(loop)
            timer.setInterval(50)
            timer.timeout.connect(tick)
            timer.start()
            progress.show()  # kann schon Ereignisse verarbeiten → Ergebnis danach erneut prüfen
            while not result:
                loop.exec()
            timer.stop()
            progress.close()
            progress.deleteLater()
        loop.deleteLater()
        return result

    def reload_after_save(self) -> None:
        """Nach erfolgreichem Speichern neu laden – abgesichert.

        Scheitert das Neuladen, blieben sonst die alten Ausgangswerte stehen: Der Dialog hielte
        die eben gespeicherten Felder weiter für „nicht gespeichert“, und „Speichern“ in der
        Rückfrage schlüge erneut fehl, sodass er sich nur mit „Nicht speichern“ schließen ließ
        (Rückmeldung zu 0.2.15). Dann wenigstens den angezeigten (= gespeicherten) Stand als Ausgangswerte nehmen und
        den Fehler mit Aufrufstapel protokollieren.
        """
        try:
            self.load()
        except Exception as e:
            log.exception("Neuladen nach dem Speichern fehlgeschlagen: %s", self.path.name)
            self._loading = False
            try:
                # Felder und Kapiteltabelle: Der angezeigte Stand ist der gespeicherte → als Ausgangsstand übernehmen
                self._orig = self.values()
                self._loading = True
                for r in range(self.chapters.rowCount()):
                    title = self.chapters.item(r, C_TITLE)
                    title.setData(Qt.ItemDataRole.UserRole, title.text().strip())
                    top, bottom = self.captions(r)
                    self.chapters.item(r, C_TOP).setData(Qt.ItemDataRole.UserRole, top)
                    self.chapters.item(r, C_BOTTOM).setData(Qt.ItemDataRole.UserRole, bottom)
                self.legacy_btn.setChecked(False)
                self._loading = False
                self._update_state()
            except Exception:
                self._loading = False
                log.exception("Auch die Felder ließen sich nicht neu lesen")
            QMessageBox.warning(self, "Metadaten", "Gespeichert – aber die Anzeige konnte danach nicht vollständig "
                                f"aktualisiert werden ({e.__class__.__name__}: {e}).\n\nBitte den Dialog schließen und "
                                "neu öffnen. Details stehen im Protokoll (Ablage → Protokoll anzeigen).")

    def keyPressEvent(self, event) -> None:  # noqa: N802 – Qt-Methode
        """Eingabetaste löst im Dialog keinen Knopf aus (Speichern nur per Klick oder ⌘S).

        Felder, die die Taste selbst brauchen (Zelleditor, mehrzeilige Felder, Suchfeld), bekommen sie
        vorher; hier landet sie nur, wenn ein einzeiliges Feld sie durchreicht.
        """
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            return
        super().keyPressEvent(event)

    def done(self, r: int) -> None:  # noqa: D401 – Qt-Methode
        """Schließen abfangen: bei ungespeicherten Änderungen nachfragen.

        „Speichern“ in der Rückfrage speichert **und** schließt; offen bleibt der Dialog nur bei „Abbrechen“
        oder wenn das Speichern nicht geklappt hat (dann kam bereits eine Meldung).
        """
        if self._saving:  # Speichern läuft noch – danach geht es normal weiter
            return
        if self.is_dirty():
            what = self.unsaved_summary()
            log.info("Schließen mit ungespeicherten Änderungen: %s", "; ".join(what))
            ans = QMessageBox.question(
                self, "Ungespeicherte Änderungen",
                "Vor dem Schließen speichern? Geändert, aber noch nicht gespeichert:\n\n"
                + "\n".join(f"• {w}" for w in what),
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Save)
            if ans == QMessageBox.StandardButton.Cancel:
                return
            if ans == QMessageBox.StandardButton.Save and not self.save():
                return
        super().done(r)


def _numbers(nums: list[int], limit: int = 8) -> str:
    """Kapitelnummern kurz auflisten: „Kapitel 1, 3, 4“ bzw. „Kapitel 1, 2, … (15 Kapitel)“."""
    head = ", ".join(map(str, nums[:limit]))
    return f"Kapitel {head}" + (f", … ({len(nums)} Kapitel)" if len(nums) > limit else "")


def _esc(text: str) -> str:
    import html

    return html.escape(text.strip().splitlines()[0] if text.strip() else "")
