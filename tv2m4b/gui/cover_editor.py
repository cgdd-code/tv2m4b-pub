"""Cover-Editor: Cover eines fertigen Hörbuchs gestalten (WYSIWYG).

Aufbau des Dialogs
------------------
* **links**: die 10 Vorschläge (aus der Datei; „Neue Vorschläge“ würfelt neu).
  Ein Klick übernimmt den Vorschlag in die Einstellungen rechts.
* **Mitte**: Live-Vorschau des Covers.
* **rechts**: alle Einstellungen – Schrift, Farben, Umrandung, Band, Position,
  Bild/Collage, ein-/ausgeblendete Elemente, Kürzungsregeln, eigene Texte.

„Übernehmen“ schreibt das Cover (1000×1000) als erstes Bild in die m4b-Datei
und speichert Stil und Vorschläge mit. „Als Standard für neue Hörbücher“
speichert den Stil in der INI-Datei.
"""

from __future__ import annotations

import random
from dataclasses import asdict, replace
from pathlib import Path

from PySide6.QtCore import QMimeData, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QDrag, QFont, QFontDatabase, QIcon, QImage, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QFormLayout, QFrame,
    QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLayout, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QSlider, QSpinBox, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from .. import cover
from . import theme
from .crop_frame import CropFrame

PREVIEW = 560


def _pixmap(data: bytes) -> QPixmap:
    pm = QPixmap()
    pm.loadFromData(data)
    return pm


class ColorButton(QPushButton):
    """Knopf, der eine Farbe zeigt und per Farbwähler ändert."""

    changed = Signal()

    def __init__(self, color: str):
        super().__init__()
        self.setFixedWidth(90)
        self.clicked.connect(self._pick)
        self.set_color(color)

    def set_color(self, color: str):
        self.color = color.upper()
        fg = "#000000" if cover.contrast(cover.rgb(self.color), (0, 0, 0)) > 7 else "#FFFFFF"
        self.setText(self.color)
        self.setStyleSheet(f"background:{self.color}; color:{fg}; border:1px solid #888; padding:3px;")

    def _pick(self):
        c = QColorDialog.getColor(QColor(self.color), self, "Farbe wählen")
        if c.isValid():
            self.set_color(c.name())
            self.changed.emit()


REF_MIME = "application/x-tv2m4b-ref"  # Ziehen eines Bildes aus den Quellen („s:0“, „c:3“, „f:5“)
SLOT_MIME = "application/x-tv2m4b-slot"  # Ziehen eines Rasterfeldes (Index als Text)
TILE = QSize(176, 99)  # Vorschaubild in den Quellenlisten (16:9)
GRID_CELL = QSize(196, 134)  # feste Kachelgröße inkl. Beschriftung → kein Verspringen


class RefList(QListWidget):
    """Bildquelle mit festen Kacheln; Bilder lassen sich ins Raster ziehen.

    Feste Rastergröße, einzeilige gekürzte Beschriftung (voller Text als Tooltip)
    und Auswahl per Hervorhebung statt Fettschrift – so verschiebt sich nichts.
    """

    def __init__(self):
        super().__init__()
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setIconSize(TILE)
        self.setGridSize(GRID_CELL)
        self.setUniformItemSizes(True)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setMovement(QListWidget.Movement.Static)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)

    def mimeData(self, items):
        md = QMimeData()
        if items:
            md.setData(REF_MIME, items[0].data(Qt.ItemDataRole.UserRole).encode())
        return md

    def mimeTypes(self):
        return [REF_MIME]


class GridSlot(QLabel):
    """Bildfläche eines Rasterfelds: Ziel für Bilder, selbst ziehbar (Tauschen/Leeren).

    Trackpad: Zwei-Finger-Wischen verschiebt den Ausschnitt in beide Richtungen,
    ⌘ + Wischen zoomt. Mausrad ohne Trackpad: senkrecht/waagerecht verschieben.
    """

    def __init__(self, panel: "CollageGrid", index: int):
        super().__init__()
        self.panel, self.index = panel, index
        self.setAcceptDrops(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self._press = None

    # Ziel
    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(REF_MIME) or (e.mimeData().hasFormat(SLOT_MIME) and not self.panel.is_single):
            e.acceptProposedAction()

    def dropEvent(self, e):
        md = e.mimeData()
        if md.hasFormat(REF_MIME):
            self.panel.set_slot(self.index, bytes(md.data(REF_MIME)).decode())
        elif md.hasFormat(SLOT_MIME):
            self.panel.swap(int(bytes(md.data(SLOT_MIME)).decode()), self.index)
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()

    # Quelle
    def mousePressEvent(self, e):
        self._press = e.position().toPoint() if e.button() == Qt.MouseButton.LeftButton else None

    def mouseReleaseEvent(self, e):
        # Klick ohne Ziehen → Feld auswählen (Ausschnitt-Rahmen zeigt dieses Feld)
        if self._press is not None and e.button() == Qt.MouseButton.LeftButton:
            self.panel.select(self.index)
        self._press = None

    def mouseMoveEvent(self, e):
        if self._press is None or self.panel.is_single or not self.panel.current_refs()[self.index]:
            return
        if (e.position().toPoint() - self._press).manhattanLength() < QApplication.startDragDistance():
            return
        drag = QDrag(self)
        md = QMimeData()
        md.setData(SLOT_MIME, str(self.index).encode())
        drag.setMimeData(md)
        if self.pixmap() is not None and not self.pixmap().isNull():
            drag.setPixmap(self.pixmap().scaled(80, 80, Qt.AspectRatioMode.KeepAspectRatio))
        self._press = None
        if drag.exec(Qt.DropAction.MoveAction | Qt.DropAction.CopyAction) == Qt.DropAction.IgnoreAction:
            self.panel.set_slot(self.index, "")  # aus dem Raster gezogen → Feld leeren

    def wheelEvent(self, e):
        if not self.panel.filled(self.index):
            return
        self.panel.select(self.index)
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:  # ⌘ auf dem Mac
            steps = (e.angleDelta().y() or e.pixelDelta().y()) / 120
            self.panel.add_zoom(self.index, 0.1 * steps)
        else:
            px, py = e.pixelDelta().x(), e.pixelDelta().y()
            if not px and not py:  # klassisches Mausrad
                px, py = e.angleDelta().x() / 4, e.angleDelta().y() / 4
            self.panel.pan(self.index, -px / max(1, self.width()), -py / max(1, self.height()))
        e.accept()

    def _menu(self, pos):
        m = QMenu(self)
        filled = self.panel.filled(self.index)
        if not self.panel.is_single:
            a = m.addAction("Feld leeren", lambda: self.panel.set_slot(self.index, ""))
            a.setEnabled(filled)
            if self.panel.n == 2:  # Zwei-Bild-Collage: beide Felder samt Ausschnitt tauschen
                m.addAction("Bilder tauschen", lambda: self.panel.swap(0, 1))
            m.addSeparator()
        act = m.addAction("Ausschnitt zurücksetzen (Mitte, 100 %)", lambda: self.panel.reset_cell(self.index))
        act.setEnabled(filled)
        for label, fx, fy in (("links", 0.0, None), ("rechts", 1.0, None), ("oben", None, 0.0), ("unten", None, 1.0)):
            act = m.addAction(f"Ausschnitt {label}", lambda fx=fx, fy=fy: self.panel.set_pos(self.index, fx, fy))
            act.setEnabled(filled)
        m.exec(self.mapToGlobal(pos))


class SlotWidget(QWidget):
    """Rasterfeld: nur die Bildfläche (seit 0.3.2).

    Bis 0.3.1 standen unter jedem Feld drei kleine Regler (↔ ↕ Lupe). Jetzt wählt ein Klick
    das Feld aus; den Ausschnitt bearbeitet man im Ausschnitt-Rahmen rechts daneben
    (``crop_frame.CropFrame``). Feste Größe: Das Feld lässt sich nie stauchen (0.3.1).
    """

    def __init__(self, panel: "CollageGrid", index: int, width: int, height: int):
        super().__init__()
        self.panel, self.index = panel, index
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        self.image = GridSlot(panel, index)
        self.image.setFixedSize(width, height)
        lay.addWidget(self.image)


_qt_families: dict[str, str] = {}


def qt_font_family(key: str) -> str:
    """Titelschrift ``key`` einmalig bei Qt anmelden; liefert den Familiennamen (leer bei Fehler)."""
    if key not in _qt_families:
        from ..app_paths import resource_path

        fid = QFontDatabase.addApplicationFont(str(resource_path(f"fonts/{cover.FONTS[key].title_file}")))
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        _qt_families[key] = fams[0] if fams else ""
    return _qt_families[key]


class FontPreviewDelegate(QStyledItemDelegate):
    """Schriftauswahl: Name in der Schrift selbst, dahinter die Kurzbeschreibung (grau, Systemschrift).

    Selbst gezeichnet (statt Qt-Standard), damit es auch auf macOS 27 sicher aussieht.
    """

    ROW = 34
    POPUP_WIDTH = 460

    def sizeHint(self, option, index):
        return QSize(max(320, super().sizeHint(option, index).width()), self.ROW)

    def paint(self, painter, option, index):
        key = index.data(Qt.ItemDataRole.UserRole)
        spec = cover.FONTS.get(key)
        if spec is None:
            return super().paint(painter, option, index)
        painter.save()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        pal = option.palette
        if selected:
            painter.fillRect(option.rect, pal.highlight())
        text_col = pal.highlightedText().color() if selected else pal.text().color()
        r = option.rect.adjusted(8, 0, -8, 0)
        fam = qt_font_family(key)
        f = QFont(fam) if fam else QFont(option.font)
        f.setPixelSize(19)
        painter.setFont(f)
        painter.setPen(QPen(text_col))
        name_w = painter.fontMetrics().horizontalAdvance(spec.name)
        painter.drawText(r, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), spec.name)
        small = QFont(option.font)
        small.setPixelSize(12)
        painter.setFont(small)
        gray = QColor(text_col)
        gray.setAlpha(150)
        painter.setPen(QPen(gray))
        painter.drawText(r.adjusted(name_w + 10, 0, 0, 0),
                         int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), spec.description)
        painter.restore()


def font_combo() -> QComboBox:
    """Auswahlliste aller Cover-Schriften (alphabetisch, mit Vorschau), Daten = Schlüssel aus ``cover.FONTS``."""
    box = QComboBox()
    for key, spec in sorted(cover.FONTS.items(), key=lambda kv: kv[1].label.casefold()):
        box.addItem(spec.label, key)
        box.setItemData(box.count() - 1, spec.label, Qt.ItemDataRole.ToolTipRole)
    box.setItemDelegate(FontPreviewDelegate(box))
    box.setMaxVisibleItems(16)
    box.view().setMinimumWidth(FontPreviewDelegate.POPUP_WIDTH)  # Name + Beschreibung ungekürzt
    return box


SLOT_KINDS = tuple(cover.GRIDS)  # alle Collage-Arten (2×2, 3×3, Zeilen, Spalten, zwei Bilder)
GRID_AREA = 426  # Kantenlänge der Rastervorschau (Pixel)
CROP_SIDE = 300  # Kantenlänge des Ausschnitt-Rahmens (Pixel)
SINGLE_CROP_SIDE = 220  # Ausschnitt-Rahmen des Einzelbilds im Haupteditor (Einstellungsspalte)


class CollageGrid(QWidget):
    """Raster (Einzelbild, 2×2, 3×3, 3 Zeilen/Spalten, zwei Bilder) mit Vorschau des tatsächlichen Ausschnitts."""

    changed = Signal()
    single_image_dropped = Signal(str)

    def __init__(self, content: cover.CoverContent, style: cover.CoverStyle, image_ref: str = ""):
        super().__init__()
        self.content = content
        self.position = style.position
        self.image_ref = image_ref
        self.state: dict[str, list[str]] = {}
        self.fx: dict[str, list[float]] = {}
        self.fy: dict[str, list[float]] = {}
        self.zooms: dict[str, list[float]] = {}
        for layout in SLOT_KINDS:
            refs, fx, fy, zoom = style.grid_for(layout)
            self.state[layout], self.fx[layout], self.fy[layout], self.zooms[layout] = \
                list(refs), list(fx), list(fy), list(zoom)
        self.single = [style.single_fx, style.single_fy, style.single_zoom]
        self.single_image_index = style.image_index
        self.bg = style.collage_bg
        self.layout_kind = style.layout if style.layout in SLOT_KINDS else "single"
        self._thumbs: dict[tuple, QPixmap] = {}
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.size_box = QComboBox()
        self.size_box.addItem("Einzelbild", "single")
        for key in SLOT_KINDS:
            self.size_box.addItem(cover.LAYOUTS[key].replace("Collage ", "Raster "), key)
        self.size_box.setCurrentIndex(self.size_box.findData(self.layout_kind))
        self.size_box.currentIndexChanged.connect(lambda _i: self._set_kind(self.size_box.currentData()))
        top.addWidget(self.size_box)
        top.addStretch(1)
        self.bg_label = QLabel("Grundfarbe:")
        top.addWidget(self.bg_label)
        self.bg_btn = ColorButton(self.bg)
        self.bg_btn.changed.connect(self._bg_changed)
        top.addWidget(self.bg_btn)
        lay.addLayout(top)
        self.grid_host = QWidget()
        self.grid_layout = QGridLayout(self.grid_host)
        self.grid_layout.setContentsMargins(0, 0, 0, 0)
        self.grid_layout.setSpacing(6)
        # Raster links, Ausschnitt-Rahmen des gewählten Feldes rechts (seit 0.3.2)
        middle = QHBoxLayout()
        middle.setSpacing(theme.SPACE_L)
        middle.addWidget(self.grid_host, 0, Qt.AlignmentFlag.AlignTop)
        crop_box = QVBoxLayout()
        crop_box.setSpacing(theme.SPACE_S)
        self.crop_title = QLabel()
        crop_box.addWidget(self.crop_title)
        self.crop = CropFrame(side=CROP_SIDE)
        self.crop.setFixedSize(CROP_SIDE, CROP_SIDE)
        self.crop.changed.connect(self._crop_changed)
        crop_box.addWidget(self.crop)
        zoom_row = QHBoxLayout()
        lupe = QLabel()
        lupe.setPixmap(theme.icon("search", "text_secondary").pixmap(QSize(14, 14)))
        lupe.setToolTip("Vergrößerung")
        zoom_row.addWidget(lupe)
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self.zoom_slider.setToolTip("Vergrößerung – Feinjustage (auch Scrollen im Rahmen)")
        self.zoom_slider.setAccessibleName("Vergrößerung")
        self.zoom_slider.valueChanged.connect(lambda v: self.crop.set_zoom(v / 100))
        zoom_row.addWidget(self.zoom_slider, 1)
        self.zoom_value = QLabel("100 %")
        self.zoom_value.setFixedWidth(46)
        zoom_row.addWidget(self.zoom_value)
        crop_box.addLayout(zoom_row)
        self.crop_reset = theme.with_icon(QPushButton("Zurücksetzen"), "refresh")
        self.crop_reset.setToolTip("Ausschnitt auf Mitte und 100 % (auch Doppelklick in den Rahmen)")
        self.crop_reset.clicked.connect(lambda: self.reset_cell(self.selected))
        crop_box.addWidget(self.crop_reset, 0, Qt.AlignmentFlag.AlignLeft)
        self.crop_hint = theme.hint_label("Rahmen ziehen = verschieben · Ecke ziehen = vergrößern · "
                                          "Scrollen = Zoom · Doppelklick = zurücksetzen")
        self.crop_hint.setFixedWidth(CROP_SIDE)
        crop_box.addWidget(self.crop_hint)
        crop_box.addStretch(1)
        middle.addLayout(crop_box)
        middle.addStretch(1)
        lay.addLayout(middle)
        self.title_hint = QLabel()
        self.title_hint.setWordWrap(True)
        lay.addWidget(self.title_hint)
        self.help = QLabel()
        self.help.setWordWrap(True)
        theme.hint(self.help)
        lay.addWidget(self.help)
        self.buttons = QWidget()
        row = QHBoxLayout(self.buttons)
        row.setContentsMargins(0, 0, 0, 0)
        fill = QPushButton("Automatisch füllen")
        fill.clicked.connect(self.auto_fill)
        clear = QPushButton("Alle leeren")
        clear.clicked.connect(self.clear_all)
        row.addWidget(fill)
        row.addWidget(clear)
        lay.addWidget(self.buttons)
        lay.addStretch(1)
        self.slots: list[SlotWidget] = []
        self.selected = 0  # gewähltes Feld (Ausschnitt-Rahmen)
        self._qimages: dict[str, QImage] = {}
        self._build()

    # -- Zustand -----------------------------------------------------------
    @property
    def is_single(self) -> bool:
        return self.layout_kind == "single"

    @property
    def n(self) -> int:
        if self.is_single:
            return 1
        rows, cols, _ = cover.GRIDS[self.layout_kind]
        return rows * cols

    @property
    def refs(self) -> list[str]:
        """Gespeicherte (manuelle) Belegung; automatisch = lauter leere Verweise."""
        if self.is_single:
            return [self.image_ref]
        return self.state[self.layout_kind] or [""] * self.n

    def is_manual(self) -> bool:
        return self.is_single or bool(self.state[self.layout_kind])

    def auto_refs(self) -> list[str]:
        """Verweise der automatischen Wahl (wie ``cover.grid_cells``: Pool der Reihe nach)."""
        pool = cover.collage_pool_refs(self.content)
        return [pool[k % len(pool)] for k in range(self.n)] if pool else [""] * self.n

    def current_refs(self) -> list[str]:
        """Was in den Feldern zu sehen ist – manuell oder automatisch gewählt."""
        return self.refs if self.is_manual() else self.auto_refs()

    def filled(self, k: int) -> bool:
        """Zeigt das Feld ein Bild (manuell oder automatisch)? Dann ist es bearbeitbar (seit 0.3.2)."""
        if self.is_single:
            return self._single_data() is not None
        return 0 <= k < self.n and bool(self.current_refs()[k])

    def _single_data(self) -> bytes | None:
        st = cover.CoverStyle(image_ref=self.image_ref, image_index=self.single_image_index)
        return cover.single_image(self.content, st)

    def _manual(self) -> list[str]:
        """Für eine Änderung in den manuellen Modus wechseln.

        Seit 0.3.2 wird dabei die **automatische Wahl übernommen** (vorher: alle Felder leer).
        So sind die vorbelegten Bilder sofort bearbeitbar, und nichts verschwindet.
        """
        k = self.layout_kind
        if not self.state[k]:
            n = self.n
            self.state[k], self.fx[k], self.fy[k], self.zooms[k] = self.auto_refs(), [0.5] * n, [0.5] * n, [1.0] * n
        return self.state[k]

    def _values(self, k: int) -> list[float]:
        """[fx, fy, zoom] des Feldes k (Einzelbild: gemeinsame Werte; automatisch: Mitte, 100 %)."""
        if self.is_single:
            return self.single
        if not self.is_manual():
            return [0.5, 0.5, 1.0]
        lk = self.layout_kind
        return [self.fx[lk][k], self.fy[lk][k], self.zooms[lk][k]]

    def _store(self, k: int, fx: float, fy: float, zoom: float):
        if self.is_single:
            self.single = [fx, fy, zoom]
            return
        self._manual()  # automatische Wahl übernehmen, falls noch nicht geschehen
        lk = self.layout_kind
        self.fx[lk][k], self.fy[lk][k], self.zooms[lk][k] = fx, fy, zoom

    def set_single(self, ref: str):
        self.image_ref = ref
        self.single = [0.5, 0.5, self.single[2]]
        if self.is_single:
            self._refresh()

    def set_slot(self, k: int, ref: str):
        if self.is_single:
            self.set_single(ref)
            self.single_image_dropped.emit(ref)
            return
        self._manual()[k] = ref
        self._store(k, 0.5, 0.5, 1.0)
        self._refresh()

    def swap(self, a: int, b: int):
        if a == b or self.is_single:
            return
        refs = self._manual()
        lk = self.layout_kind
        for arr in (refs, self.fx[lk], self.fy[lk], self.zooms[lk]):
            arr[a], arr[b] = arr[b], arr[a]
        self._refresh()

    def fill_next(self, ref: str):
        """Doppelklick auf ein Quellbild: nächstes leeres Feld füllen, sonst das gewählte ersetzen."""
        if self.is_single:
            self.set_slot(0, ref)
            return
        refs = self._manual()
        self.set_slot(refs.index("") if "" in refs else self.selected, ref)

    def set_pos(self, k: int, fx: float | None, fy: float | None, from_slider: bool = False):
        v = self._values(k)
        self._store(k, v[0] if fx is None else min(1.0, max(0.0, fx)),
                    v[1] if fy is None else min(1.0, max(0.0, fy)), v[2])
        self._refresh(update_sliders=not from_slider)

    def pan(self, k: int, dx: float, dy: float):
        v = self._values(k)
        self.set_pos(k, v[0] + dx, v[1] + dy)

    def set_zoom(self, k: int, value: float, from_slider: bool = False):
        v = self._values(k)
        hi = cover.SINGLE_ZOOM_MAX if self.is_single else cover.ZOOM_MAX
        self._store(k, v[0], v[1], min(hi, max(1.0, value)))
        self._refresh(update_sliders=not from_slider)

    def add_zoom(self, k: int, delta: float):
        self.set_zoom(k, self._values(k)[2] + delta)

    def reset_cell(self, k: int):
        if not self.filled(k):
            return
        self._store(k, 0.5, 0.5, 1.0)
        self._refresh()

    # -- Auswahl und Ausschnitt-Rahmen ---------------------------------------
    def select(self, k: int) -> None:
        """Feld k im Ausschnitt-Rahmen bearbeiten."""
        self.selected = max(0, min(k, self.n - 1))
        self._refresh()

    def _qimage(self, k: int) -> QImage | None:
        if self.is_single:
            data, key = self._single_data(), f"single:{self.image_ref}:{self.single_image_index}"
        else:
            ref = self.current_refs()[k]
            data, key = (cover.resolve_ref(self.content, ref) if ref else None), ref
        if data is None:
            return None
        if key not in self._qimages:
            self._qimages[key] = QImage.fromData(data)
        return self._qimages[key]

    def _sync_crop(self) -> None:
        """Ausschnitt-Rahmen, Zoom-Regler und Überschrift auf das gewählte Feld einstellen."""
        k = self.selected if self.selected < self.n else 0
        self.selected = k
        img = self._qimage(k) if self.filled(k) else None
        hi = cover.SINGLE_ZOOM_MAX if self.is_single else cover.ZOOM_MAX
        cell = self.slots[k].image if self.slots else None
        aspect = cell.width() / max(1, cell.height()) if cell is not None else 1.0
        self.crop.set_image(img, "single" if self.is_single else "cell", aspect, hi)
        self.crop.placeholder = ("Kein Bild – links eines anklicken oder hineinziehen" if self.is_single
                                 else "Leeres Feld – Bild von links hineinziehen oder doppelklicken")
        fx, fy, zoom = self._values(k)
        self.crop.set_values(fx, fy, zoom)
        self.zoom_slider.blockSignals(True)
        self.zoom_slider.setRange(100, int(hi * 100))
        self.zoom_slider.setValue(int(round(zoom * 100)))
        self.zoom_slider.blockSignals(False)
        self.zoom_value.setText(f"{int(round(zoom * 100))} %")
        for w in (self.zoom_slider, self.crop_reset):
            w.setEnabled(img is not None)
        what = "Einzelbild" if self.is_single else f"Feld {k + 1}"
        auto = "" if self.is_manual() else " · automatisch gewählt"
        self.crop_title.setText(f"<b>Ausschnitt – {what}</b>{auto}")

    def _crop_changed(self, fx: float, fy: float, zoom: float) -> None:
        """Rahmen gezogen bzw. gezoomt → Werte speichern (übernimmt ggf. die automatische Wahl)."""
        if not self.filled(self.selected):
            return
        self._store(self.selected, fx, fy, zoom)
        self._refresh()

    def auto_fill(self):
        """Raster sichtbar mit Kapitel-/Ausgangs- und Videobildern füllen (danach frei änderbar)."""
        if self.is_single:
            return
        pool = [f"c:{i}" for i in range(len(self.content.chapters))] or \
               [f"s:{i}" for i in range(len(self.content.sources))]
        pool += [f"f:{i}" for i in range(len(self.content.frames))]
        k, n = self.layout_kind, self.n
        self.state[k] = (pool + [""] * n)[:n]
        self.fx[k], self.fy[k], self.zooms[k] = [0.5] * n, [0.5] * n, [1.0] * n
        self._refresh()

    def clear_all(self):
        if self.is_single:
            return
        k, n = self.layout_kind, self.n
        self.state[k], self.fx[k], self.fy[k], self.zooms[k] = [""] * n, [0.5] * n, [0.5] * n, [1.0] * n
        self._refresh()

    def reset(self):
        """Zurück auf automatische Wahl (alle Rasterarten, Einzelbild ungezoomt)."""
        for k in SLOT_KINDS:
            self.state[k], self.fx[k], self.fy[k], self.zooms[k] = [], [], [], []
        self.image_ref = ""
        self.single = [0.5, 0.5, 1.0]
        self._refresh()

    def _bg_changed(self):
        self.bg = self.bg_btn.color
        self._refresh()

    def _set_kind(self, kind: str):
        self.layout_kind = kind
        self._build()

    # -- Anzeige -----------------------------------------------------------
    def _build(self):
        for sl in self.slots:  # alte Felder sofort entfernen (sonst schimmern sie bis zum Löschen durch)
            self.grid_layout.removeWidget(sl)
            sl.setParent(None)
            sl.deleteLater()
        self.slots = []
        # Feldgrößen wie im Cover (auch ungleich, z. B. 75:25) – damit zeigt die Vorschau den echten Ausschnitt
        row_w, col_w = ((1,), (1,)) if self.is_single else cover.grid_weights(self.layout_kind)
        heights = cover.split_sizes(GRID_AREA, row_w, 6)
        widths = cover.split_sizes(GRID_AREA, col_w, 6)
        cols = len(widths)
        self.selected = min(self.selected, self.n - 1)
        for k in range(self.n):
            sl = SlotWidget(self, k, widths[k % cols], heights[k // cols])
            self.grid_layout.addWidget(sl, k // cols, k % cols, Qt.AlignmentFlag.AlignTop)
            self.slots.append(sl)
        for w_ in (self.buttons, self.bg_label, self.bg_btn):
            w_.setVisible(not self.is_single)
        if self.is_single:
            self.title_hint.setText("")
            self.help.setText("Einzelbild: links anklicken oder hineinziehen. Im Ausschnitt-Rahmen rechts: 100 % = "
                              "ganzes Bild (schraffierter Rand wird unscharf aufgefüllt), ab ca. 178 % füllt ein "
                              "16:9-Bild das Quadrat; dann lässt sich der Rahmen verschieben.")
        else:
            self.title_hint.setText(cover.title_covers(self.layout_kind, self.position))
            self.help.setText("Feld anklicken → rechts den Ausschnitt einstellen. Bilder von links hineinziehen "
                              "(Doppelklick = nächstes leeres bzw. gewähltes Feld). Felder untereinander ziehen = "
                              "tauschen, aus dem Raster ziehen oder Rechtsklick = leeren. Trackpad im Feld: zwei "
                              "Finger verschieben, ⌘ + Wischen zoomt.")
        self._refresh()

    def _refresh(self, update_sliders: bool = True):  # update_sliders: nur noch aus Kompatibilität
        manual = self.is_manual()
        refs = self.current_refs()
        acc = theme.accent().name()
        for k, sw in enumerate(self.slots):
            sl = sw.image
            ref = refs[k]
            fx, fy, zoom = self._values(k)
            if self.is_single:
                data = self._single_data()
            else:
                data = cover.resolve_ref(self.content, ref) if ref else None
            img = cover._open(data) if data is not None else None
            if img is None:
                sl.setPixmap(QPixmap())
                sl.setText("leer" if manual else "automatisch")
                fg = "#FFFFFF" if cover.rel_luminance(cover.rgb(self.bg)) < 0.4 else "#000000"
                sl.setStyleSheet(f"background:{self.bg}; color:{fg}; border:1px dashed #888;")
            else:
                key = (ref or f"auto{k}", self.single_image_index if self.is_single else 0, round(fx, 3),
                       round(fy, 3), round(zoom, 3), sl.width(), sl.height(), self.is_single)
                if key not in self._thumbs:
                    if self.is_single:
                        pic = cover.compose_single(img, sl.width(), fx, fy, zoom)
                    else:
                        pic = cover.crop_cell(img, sl.width(), sl.height(), fx, fy, zoom)
                    self._thumbs[key] = _pixmap(cover.to_jpeg(pic, 80))
                sl.setText("")
                sl.setPixmap(self._thumbs[key])
                # gewähltes Feld: Akzentrahmen; sonst durchgezogen (von Hand) bzw. gestrichelt (automatisch)
                if k == self.selected and not self.is_single:
                    border = f"3px solid {acc}"
                else:
                    border = "1px solid #888" if manual else "1px dashed #888"
                sl.setStyleSheet(f"background:{self.bg}; border:{border};")
            sl.setToolTip((ref + (" · automatisch gewählt – bearbeiten übernimmt die Auswahl" if not manual else ""))
                          if ref else "leeres Feld (Grundfarbe)")
        self._sync_crop()
        self.changed.emit()

    # -- Ergebnis ----------------------------------------------------------
    def result(self) -> dict:
        out: dict = {"collage_bg": self.bg, "layout": self.layout_kind, "single_fx": self.single[0],
                     "single_fy": self.single[1], "single_zoom": self.single[2]}
        for k in SLOT_KINDS:
            manual = bool(self.state[k])
            out[f"{k}_refs"] = list(self.state[k])
            out[f"{k}_fx"] = list(self.fx[k]) if manual else []
            out[f"{k}_fy"] = list(self.fy[k]) if manual else []
            out[f"{k}_zoom"] = list(self.zooms[k]) if manual else []
        return out


class ImagePickerDialog(QDialog):
    """Bilder für das Cover wählen: Einzelbild (Klick) und Collage-Raster (Ziehen).

    Links die Quellen (Webseiten-/Ausgangsbilder, Kapitelbilder, Videobilder) mit
    festen Kacheln, rechts das Raster 2×2 bzw. 3×3 mit Vorschau des Ausschnitts.
    """

    def __init__(self, content: cover.CoverContent, image_ref: str, style: cover.CoverStyle,
                 chapter_labels: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Bilder für das Cover auswählen")
        self.resize(1320, 860)
        self.image_ref = image_ref
        root = QHBoxLayout(self)

        left = QVBoxLayout()
        left.addWidget(QLabel("<b>Klick</b> = Bild für das Einzelbild-Cover (blau hervorgehoben) · "
                              "<b>Ziehen</b> oder <b>Doppelklick</b> = Bild ins Collage-Raster"))
        self.lists: list[RefList] = []
        for title, kind, images, labels in (
            ("Webseiten- und Ausgangsbilder", "s", content.sources,
             [f"Bild {i + 1}" for i in range(len(content.sources))]),
            ("Kapitelbilder (ohne unscharfen Rand und Einblendung)", "c", content.chapters, chapter_labels),
            ("Videobilder (alle N Sekunden, nur lokal gespeichert)", "f", content.frames, content.frame_labels),
        ):
            if kind != "s" and not images:
                continue
            left.addWidget(QLabel(f"<b>{title}</b> ({len(images)})"))
            lw = RefList()
            for i, data in enumerate(images):
                ref = f"{kind}:{i}"
                text = labels[i] if i < len(labels) else ref
                it = QListWidgetItem(QIcon(_pixmap(cover.to_jpeg(cover._cover_crop_wide(data), 70))), text)
                it.setData(Qt.ItemDataRole.UserRole, ref)
                it.setToolTip(text)
                it.setSizeHint(GRID_CELL)
                lw.addItem(it)
            lw.setMinimumHeight(GRID_CELL.height() + 20)  # mindestens eine volle Zeile inkl. Beschriftung
            lw.itemClicked.connect(self._clicked)
            lw.itemDoubleClicked.connect(lambda it: self.grid.fill_next(it.data(Qt.ItemDataRole.UserRole)))
            left.addWidget(lw, {"s": 1, "c": 2, "f": 3}[kind])
            self.lists.append(lw)
        self.status = QLabel()
        left.addWidget(self.status)
        root.addLayout(left, 1)

        right = QVBoxLayout()
        right.addWidget(QLabel("<b>Collage-Raster</b>"))
        self.grid = CollageGrid(content, style, image_ref)
        self.grid.changed.connect(self._update_label)
        self.grid.single_image_dropped.connect(self._single_dropped)
        # Raster in einem Scrollbereich: Reicht die Fensterhöhe nicht (13″-MacBook), wird
        # gescrollt statt gestaucht – Regler und Bilder überlappen nie (test_overlap.py).
        self.grid_scroll = QScrollArea()
        self.grid_scroll.setWidgetResizable(True)
        self.grid_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.grid_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.grid_scroll.setWidget(self.grid)
        self.grid_scroll.setMinimumWidth(self.grid.minimumSizeHint().width() + 20)
        right.addWidget(self.grid_scroll, 1)
        row = QHBoxLayout()
        auto = QPushButton("Automatisch (alles zurücksetzen)")
        auto.clicked.connect(self._reset)
        ok = QPushButton("Übernehmen")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        cancel = QPushButton("Abbrechen")
        cancel.clicked.connect(self.reject)
        row.addWidget(auto)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(ok)
        right.addLayout(row)
        root.addLayout(right)
        self._mark_single()
        self._update_label()

    def _clicked(self, item: QListWidgetItem):
        self.image_ref = item.data(Qt.ItemDataRole.UserRole)
        self.grid.set_single(self.image_ref)
        self._mark_single()
        self._update_label()

    def _single_dropped(self, ref: str):
        self.image_ref = ref
        self._mark_single()
        self._update_label()

    def _mark_single(self):
        """Gewähltes Einzelbild per Hintergrundfarbe markieren (ändert keine Größen)."""
        for lw in self.lists:
            for i in range(lw.count()):
                it = lw.item(i)
                chosen = it.data(Qt.ItemDataRole.UserRole) == self.image_ref
                it.setBackground(QBrush(QColor(46, 134, 171, 110)) if chosen else QBrush())
                if not chosen and it.isSelected():
                    it.setSelected(False)

    def _name(self, ref: str) -> str:
        for lw in self.lists:
            for i in range(lw.count()):
                if lw.item(i).data(Qt.ItemDataRole.UserRole) == ref:
                    return lw.item(i).text()
        return ref

    def _update_label(self):
        single = "automatisch" if not self.image_ref else self._name(self.image_ref)
        if self.grid.is_single:
            z = self.grid.single[2]
            self.status.setText(f"Einzelbild: <b>{single}</b> · Vergrößerung <b>{z * 100:.0f} %</b>")
            return
        refs = self.grid.state[self.grid.layout_kind]
        grid = f"{sum(1 for r in refs if r)} von {self.grid.n} Feldern belegt" if refs else "automatisch"
        name = cover.LAYOUTS[self.grid.layout_kind].replace("Collage ", "")
        self.status.setText(f"Einzelbild: <b>{single}</b> · Collage ({name}): <b>{grid}</b>")

    def _reset(self):
        self.image_ref = ""
        self.grid.reset()
        self._mark_single()
        self._update_label()

    def result(self) -> dict:
        r = self.grid.result()
        r["image_ref"] = self.image_ref
        return r


class PreviewLabel(QLabel):
    """Cover-Vorschau. Im Modus „Frei gestalten“ lassen sich Elemente verschieben.

    * Ziehen mit der Maus; nahe der Bildmitte rastet das Element ein (Hilfslinie).
    * Angeklicktes Element: Pfeiltasten verschieben um 1 %, mit ⇧ um 5 %.
    """

    SNAP = 0.015  # Einrastbereich um die Mitte (Anteil der Kantenlänge)

    def __init__(self, editor: "CoverEditorDialog"):
        super().__init__()
        self.editor = editor
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._drag: tuple[str, float, float] | None = None  # (Element, Versatz x, Versatz y) in Pixeln
        self.selected: str | None = None

    def _hit(self, pos) -> str | None:
        if not self.editor.free_layout.isChecked():
            return None
        lay = self.editor.last_layout
        if lay is None:
            return None
        x, y = pos.x(), pos.y()
        for name in ("badges", "footer", "free_text", "subtitle", "title"):  # oben liegende Elemente zuerst
            e = lay.elements.get(name)
            if e and e.box[0] - 6 <= x <= e.box[2] + 6 and e.box[1] - 6 <= y <= e.box[3] + 6:
                return name
        return None

    def mousePressEvent(self, e):
        name = self._hit(e.position())
        self.selected = name
        if name:
            box = self.editor.last_layout.elements[name].box
            cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            self._drag = (name, e.position().x() - cx, e.position().y() - cy)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.editor._timer.start(30)  # Auswahlrahmen zeichnen

    def mouseMoveEvent(self, e):
        if self._drag:
            name, ox, oy = self._drag
            x = (e.position().x() - ox) / PREVIEW
            y = (e.position().y() - oy) / PREVIEW
            snap_x, snap_y = abs(x - 0.5) < self.SNAP, abs(y - 0.5) < self.SNAP
            self.editor.guides = (snap_x, snap_y)
            self.editor.move_element(name, 0.5 if snap_x else x, 0.5 if snap_y else y)
        else:
            self.setCursor(Qt.CursorShape.OpenHandCursor if self._hit(e.position()) else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, e):
        self._drag = None
        self.editor.guides = (False, False)
        self.editor._timer.start(30)
        self.setCursor(Qt.CursorShape.OpenHandCursor if self._hit(e.position()) else Qt.CursorShape.ArrowCursor)

    def keyPressEvent(self, e):
        steps = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
        if self.selected and e.key() in steps and self.editor.free_layout.isChecked():
            step = 0.05 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 0.01
            dx, dy = steps[e.key()]
            x, y = self.editor.element_pos(self.selected)
            self.editor.move_element(self.selected, x + dx * step, y + dy * step)
            e.accept()
            return
        super().keyPressEvent(e)


class CoverEditorDialog(QDialog):
    #: neuer Standardstil (JSON) für neue Hörbücher
    default_style_saved = Signal(str)

    def __init__(self, path: Path, cache_root: Path | None = None, parent=None):
        super().__init__(parent)
        self.path = path
        self.cache_root = cache_root
        self.setWindowTitle(f"Cover gestalten – {path.name}")
        self.resize(1420, 840)
        pkg = cover.read_package(path, cache_root)
        self.legacy = pkg is None
        self.pkg = pkg or cover.package_from_legacy(path)
        if not self.pkg.styles:
            self.pkg.styles = cover.random_styles(self.pkg.content, self.pkg.style, 10, seed=1)
            self.pkg.variants = []
        self.style = cover.CoverStyle.from_dict(asdict(self.pkg.style))
        self._chapter_labels: list[str] = []
        self._chapters_loaded = False
        self._grid = self._grid_of(self.style)
        if self._uses_chapters(self.style):
            self._ensure_chapters()
        self._image_index = self.style.image_index
        self._image_ref = self.style.image_ref
        self._loading = False
        self._timer = QTimer(self, singleShot=True, interval=120)
        self._timer.timeout.connect(self._render_preview)

        root = QHBoxLayout(self)

        # --- links: Vorschläge ---------------------------------------------
        left = QVBoxLayout()
        left.addWidget(QLabel("<b>Vorschläge</b> (Klick = übernehmen)"))
        self.variants = QListWidget()
        self.variants.setViewMode(QListWidget.ViewMode.IconMode)
        self.variants.setIconSize(QSize(150, 150))
        self.variants.setMovement(QListWidget.Movement.Static)
        self.variants.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.variants.setFixedWidth(360)
        self.variants.itemClicked.connect(self._pick_variant)
        left.addWidget(self.variants, 1)
        reroll = theme.with_icon(QPushButton("Neue Vorschläge"), "refresh")
        reroll.clicked.connect(self._reroll)
        left.addWidget(reroll)
        root.addLayout(left)

        # --- Mitte: Vorschau ------------------------------------------------
        mid = QVBoxLayout()
        self.preview = PreviewLabel(self)
        self.last_layout = None
        self.guides = (False, False)  # Hilfslinien (senkrecht, waagerecht) beim Einrasten
        self.preview.setFixedSize(PREVIEW, PREVIEW)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet("background:#222; border:1px solid #555;")
        mid.addWidget(self.preview)
        info = QLabel("Vorschau in Originalproportionen. „Übernehmen“ schreibt das Cover in 1000×1000 Pixeln "
                      "in die Datei. Hinweis: Die Datei ändert sich dadurch und wird beim nächsten "
                      "WebDAV-Abgleich erneut hochgeladen.")
        info.setWordWrap(True)
        info.setFixedWidth(PREVIEW)
        theme.hint(info)
        mid.addWidget(info)
        if self.pkg.images_from != "cache":
            hint = theme.banner(QLabel("Keine lokalen Cover-Daten zu diesem Hörbuch gefunden (z. B. anderer Mac "
                                       "oder aufgeräumt). Verwendet werden die Bilder aus der Datei: Zusatzbilder "
                                       "und Kapitelbilder."), "info")
            hint.setFixedWidth(PREVIEW)
            mid.addWidget(hint)
        mid.addStretch(1)
        btns = QHBoxLayout()
        self.default_btn = QPushButton("Als Standard für neue Hörbücher")
        self.default_btn.clicked.connect(self._save_default)
        apply_btn = QPushButton("Übernehmen")
        apply_btn.setDefault(True)
        apply_btn.clicked.connect(self._apply)
        cancel = QPushButton("Abbrechen")
        cancel.clicked.connect(self.reject)
        btns.addWidget(self.default_btn)
        btns.addStretch(1)
        btns.addWidget(cancel)
        btns.addWidget(apply_btn)
        mid.addLayout(btns)
        root.addLayout(mid)

        # --- rechts: Einstellungen -------------------------------------------
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(510)  # Platz für Haken, zwei Regler und ↺ nebeneinander (Frei gestalten)
        panel = QWidget()
        scroll.setWidget(panel)
        form_root = QVBoxLayout(panel)

        g = QGroupBox("Schrift und Farben")
        f = QFormLayout(g)
        self.font = font_combo()
        f.addRow("Schriftart:", self.font)
        self.text_color = ColorButton(self.style.text_color)
        f.addRow("Schriftfarbe:", self.text_color)
        self.stroke_color = ColorButton(self.style.stroke_color)
        f.addRow("Umrandung:", self.stroke_color)
        self.stroke_width = QSlider(Qt.Orientation.Horizontal)
        self.stroke_width.setRange(0, 12)
        f.addRow("Umrandungsstärke:", self.stroke_width)
        self.accent = ColorButton(self.style.accent_color)
        f.addRow("Plaketten-Farbe:", self.accent)
        form_root.addWidget(g)

        g = QGroupBox("Texte und Kürzung")
        f = QFormLayout(g)
        # Eigener Titel: Haken aus → Feld ausgegraut, zeigt live den automatischen Titel (nach den
        # Kürzungsregeln); Haken an → der Text im Feld ist der Titel (vorbelegt mit dem angezeigten).
        self.custom_title_check = QCheckBox("Eigener Titel:")
        self.custom_title_check.setToolTip("Titel frei festlegen statt aus den Metadaten (mit Kürzungsregeln)")
        self.custom_title = QLineEdit()
        self.custom_title.setToolTip("Haken setzen, um den Titel zu ändern")
        self.custom_title_check.toggled.connect(self._custom_title_toggled)
        f.addRow(self.custom_title_check, self.custom_title)
        self.max_lines = QSpinBox()
        self.max_lines.setRange(1, 4)
        f.addRow("Max. Titelzeilen:", self.max_lines)
        self.strip_brackets = QCheckBox("Klammerzusätze und Folgennummern entfernen")
        self.strip_topic = QCheckBox("Thema vor dem Titel entfernen („Tatort: …“)")
        f.addRow(self.strip_brackets)
        f.addRow(self.strip_topic)
        self.subtitle = QLineEdit(self.pkg.content.subtitle)
        f.addRow("Untertitel:", self.subtitle)
        self.footer = QLineEdit(self.pkg.content.footer)
        f.addRow("Fußzeile:", self.footer)
        self.badge = QLineEdit(self.pkg.content.badge)
        f.addRow("Plakette:", self.badge)
        form_root.addWidget(g)

        g = QGroupBox("Hintergrundband (halbtransparent)")
        f = QFormLayout(g)
        self.band = QCheckBox("Band hinter dem Text")
        f.addRow(self.band)
        self.band_color = ColorButton(self.style.band_color)
        f.addRow("Farbe:", self.band_color)
        self.band_mode = QComboBox()
        for key, label in cover.BAND_MODES.items():
            self.band_mode.addItem(label, key)
        f.addRow("Band:", self.band_mode)
        self.band_opacity = QSlider(Qt.Orientation.Horizontal)
        self.band_opacity.setRange(0, 100)
        f.addRow("Deckkraft:", self.band_opacity)
        form_root.addWidget(g)

        g = QGroupBox("Aufbau")
        f = QFormLayout(g)
        self.position = QComboBox()
        for key, label in cover.POSITIONS.items():
            self.position.addItem(f"Titel {label}", key)
        f.addRow("Position:", self.position)
        self.layout_box = QComboBox()
        for key, label in cover.LAYOUTS.items():
            self.layout_box.addItem(label, key)
        f.addRow("Bild:", self.layout_box)
        self.image_label = QLabel()
        self.image_label.setWordWrap(True)
        pick = theme.with_icon(QPushButton("Bilder auswählen …"), "image")
        pick.setToolTip("Webseitenbilder und Kapitelbilder für Einzelbild und Collage wählen")
        pick.clicked.connect(self._pick_images)
        f.addRow("Bilder:", self.image_label)
        f.addRow("", pick)
        # Einzelbild: Ausschnitt und Vergrößerung (nur sichtbar bei „Einzelbild“)
        self.single_box = QWidget()
        sf = QFormLayout(self.single_box)
        sf.setContentsMargins(0, 0, 0, 0)
        # Seit 0.3.2: Ausschnitt-Rahmen statt der Regler ↔/↕ (die bleiben unsichtbar als Wertespeicher);
        # der Zoom-Regler bleibt für die Feinjustage.
        self.single_fx = self._labeled_slider(0, 100, "%")
        self.single_fy = self._labeled_slider(0, 100, "%")
        for w in (self.single_fx, self.single_fy):
            w.setParent(self.single_box)
            w.hide()
        self.single_zoom = self._labeled_slider(100, int(cover.SINGLE_ZOOM_MAX * 100), "%")
        self.single_crop = CropFrame(side=SINGLE_CROP_SIDE)
        self.single_crop.setFixedHeight(SINGLE_CROP_SIDE)
        self.single_crop.changed.connect(self._single_crop_changed)
        sf.addRow("Einzelbild – Ausschnitt:", self.single_crop)
        sf.addRow("Einzelbild Vergrößerung:", self.single_zoom)
        f.addRow(self.single_box)
        # Frei gestalten
        self.free_layout = QCheckBox("Frei gestalten")
        self.free_layout.setToolTip("Elemente per Regler oder durch Ziehen in der Vorschau frei platzieren")
        self.free_layout.toggled.connect(self._free_toggled)
        f.addRow(self.free_layout)
        self.free_hint = QLabel("Elemente mit den Reglern verschieben oder in der Vorschau mit der Maus ziehen.")
        self.free_hint.setWordWrap(True)
        theme.hint(self.free_hint)
        f.addRow(self.free_hint)
        self.free_box = QWidget()
        fg = QGridLayout(self.free_box)
        fg.setContentsMargins(0, 0, 0, 0)
        fg.setHorizontalSpacing(4)
        self.elem_sliders: dict[str, tuple[QWidget, QWidget]] = {}
        self.elem_checks: dict[str, QCheckBox] = {}
        row = 0
        for name, label in cover.ELEMENTS.items():
            cb = QCheckBox(label)
            cb.setToolTip("Element ein-/ausblenden (gleichbedeutend mit „Elemente“ weiter unten)")
            x = self._labeled_slider(0, 100, "%")
            y = self._labeled_slider(0, 100, "%")
            fg.addWidget(cb, row, 0)
            fg.addWidget(QLabel("←→"), row, 1)
            fg.addWidget(x, row, 2)
            fg.addWidget(QLabel("↑↓"), row, 3)
            fg.addWidget(y, row, 4)
            fg.addWidget(self._reset_button(lambda n=name: self.reset_element(n),
                                            "Auf die automatische Position zurücksetzen"), row, 5)
            self.elem_sliders[name] = (x, y)
            self.elem_checks[name] = cb
            row += 1
        # Ausrichtung und Breite (mit Zurücksetzen)
        self.title_align = QComboBox()
        for key, label in cover.ALIGNS.items():
            self.title_align.addItem(label, key)
        fg.addWidget(QLabel("Ausrichtung:"), row, 0)
        fg.addWidget(self.title_align, row, 1, 1, 4)
        fg.addWidget(self._reset_button(lambda: self.title_align.setCurrentIndex(
            self.title_align.findData("center")), "Zurück auf zentriert"), row, 5)
        row += 1
        self.title_width = self._labeled_slider(40, 100, "%")
        fg.addWidget(QLabel("Breite Titel:"), row, 0)
        fg.addWidget(self.title_width, row, 1, 1, 4)
        fg.addWidget(self._reset_button(lambda: self.title_width.slider.setValue(100), "Zurück auf 100 %"), row, 5)
        row += 1
        # Freitext (anfangs aus)
        self.free_text_check = QCheckBox("Freitext")
        self.free_text_check.setToolTip("Eigenen Text frei auf dem Cover platzieren")
        self.free_text_edit = QPlainTextEdit()
        self.free_text_edit.setPlaceholderText("z. B. „Teil 1 von 3“ – Zeilenumbrüche bleiben erhalten")
        self.free_text_edit.setFixedHeight(54)
        fg.addWidget(self.free_text_check, row, 0)
        fg.addWidget(self.free_text_edit, row, 1, 1, 4)
        fg.addWidget(self._reset_button(self.reset_free_text, "Position, Größe und Schrift zurücksetzen"), row, 5)
        row += 1
        fx = self._labeled_slider(0, 100, "%")
        fy = self._labeled_slider(0, 100, "%")
        fg.addWidget(QLabel("←→"), row, 1)
        fg.addWidget(fx, row, 2)
        fg.addWidget(QLabel("↑↓"), row, 3)
        fg.addWidget(fy, row, 4)
        self.elem_sliders["free_text"] = (fx, fy)
        self.elem_checks["free_text"] = self.free_text_check
        row += 1
        self.free_text_scale = self._labeled_slider(50, 300, "%")
        self.free_text_font = QComboBox()
        for key, label in cover.FREE_TEXT_FONTS.items():
            self.free_text_font.addItem(f"Schrift {label}", key)
        fg.addWidget(QLabel("Größe"), row, 1)
        fg.addWidget(self.free_text_scale, row, 2)
        fg.addWidget(self.free_text_font, row, 3, 1, 2)
        row += 1
        reset_all = QPushButton("↺ Alle zurücksetzen")
        reset_all.setToolTip("Alle Elemente auf die automatische Anordnung, Ausrichtung zentriert, Breite 100 %")
        reset_all.clicked.connect(self.reset_all_elements)
        fg.addWidget(reset_all, row, 0, 1, 6)
        f.addRow(self.free_box)
        form_root.addWidget(g)

        g = QGroupBox("Größen (100 % = Standard)")
        f = QFormLayout(g)
        self.badge_scale = self._scale_slider()
        self.subtitle_scale = self._scale_slider()
        self.footer_scale = self._scale_slider()
        f.addRow("Plaketten:", self.badge_scale)
        f.addRow("Untertitel:", self.subtitle_scale)
        f.addRow("Fußzeile:", self.footer_scale)
        form_root.addWidget(g)

        g = QGroupBox("Elemente")
        f = QFormLayout(g)
        self.show_title = QCheckBox("Titel")
        self.show_subtitle = QCheckBox("Untertitel (z. B. Staffel · Folgen)")
        self.show_footer = QCheckBox("Fußzeile (Sender/Thema)")
        self.show_badge = QCheckBox("Folgen-Plakette")
        self.show_ad = QCheckBox("Plakette „Hörfassung“")
        for w in (self.show_title, self.show_subtitle, self.show_footer, self.show_badge, self.show_ad):
            f.addRow(w)
        form_root.addWidget(g)

        form_root.addStretch(1)
        root.addWidget(scroll, 1)

        # Signale → Vorschau
        for w in (self.font, self.position, self.layout_box, self.title_align, self.band_mode):
            w.currentIndexChanged.connect(self._changed)
        self.layout_box.currentIndexChanged.connect(self._update_visibility)
        for w in (self.single_fx, self.single_fy, self.single_zoom, self.title_width):
            w.slider.valueChanged.connect(self._changed)
        self.single_zoom.slider.valueChanged.connect(self._update_single_room)
        self.single_zoom.slider.valueChanged.connect(lambda v: self.single_crop.set_zoom(v / 100))
        for x, y in self.elem_sliders.values():
            x.slider.valueChanged.connect(self._changed)
            y.slider.valueChanged.connect(self._changed)
        self.free_text_scale.slider.valueChanged.connect(self._changed)
        self.free_text_font.currentIndexChanged.connect(self._changed)
        self.free_text_edit.textChanged.connect(self._changed)
        # Haken im freien Modus ↔ Bereich „Elemente“ (Plaketten: ein Haken für beide)
        self._element_links = {"title": [self.show_title], "subtitle": [self.show_subtitle],
                               "footer": [self.show_footer], "badges": [self.show_badge, self.show_ad]}
        for name, cb in self.elem_checks.items():
            cb.toggled.connect(lambda on, n=name: self._element_toggled(n, on))
        for name, targets in self._element_links.items():
            for t in targets:
                t.toggled.connect(lambda _on, n=name: self._sync_element_check(n))
        for w in (self.stroke_width, self.band_opacity, self.max_lines):
            w.valueChanged.connect(self._changed)
        for w in (self.badge_scale, self.subtitle_scale, self.footer_scale):
            w.slider.valueChanged.connect(self._changed)
        for w in (self.band, self.show_title, self.show_subtitle, self.show_footer, self.show_badge, self.show_ad,
                  self.strip_brackets, self.strip_topic):
            w.toggled.connect(self._changed)
        for w in (self.text_color, self.stroke_color, self.accent, self.band_color):
            w.changed.connect(self._changed)
        for w in (self.custom_title, self.subtitle, self.footer, self.badge):
            w.textChanged.connect(self._changed)

        self._fill_variants()
        self._load_style(self.style)

    # ------------------------------------------------------------------
    def _scale_slider(self) -> QWidget:
        """Schieberegler 50–200 % mit Prozentanzeige."""
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        w.slider = QSlider(Qt.Orientation.Horizontal)
        w.slider.setRange(50, 200)
        w.slider.setSingleStep(5)
        w.slider.setPageStep(25)
        w.value_label = QLabel("100 %")
        w.value_label.setFixedWidth(48)
        w.slider.valueChanged.connect(lambda v, lab=w.value_label: lab.setText(f"{v} %"))
        lay.addWidget(w.slider, 1)
        lay.addWidget(w.value_label)
        return w

    def _labeled_slider(self, lo: int, hi: int, unit: str) -> QWidget:
        """Schieberegler mit Wertanzeige."""
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        w.slider = QSlider(Qt.Orientation.Horizontal)
        w.slider.setRange(lo, hi)
        w.value_label = QLabel(f"{lo} {unit}")
        w.value_label.setFixedWidth(44)
        w.slider.setMinimumWidth(60)
        w.slider.valueChanged.connect(lambda v, lab=w.value_label: lab.setText(f"{v} {unit}"))
        lay.addWidget(w.slider, 1)
        lay.addWidget(w.value_label)
        return w

    @staticmethod
    def _set_quiet(slider_widget: QWidget, value: int):
        sl = slider_widget.slider
        sl.blockSignals(True)
        sl.setValue(value)
        sl.blockSignals(False)
        slider_widget.value_label.setText(f"{value} %")

    def _update_visibility(self, *_):
        single = self.layout_box.currentData() == "single"
        self.single_box.setVisible(single)
        free = self.free_layout.isChecked()
        self.free_box.setVisible(free)
        self.free_hint.setVisible(free)
        self.position.setEnabled(not free)
        self._update_single_room()

    def _reset_button(self, slot, tip: str) -> QPushButton:
        b = QPushButton("↺")
        b.setFixedWidth(30)
        b.setToolTip(tip)
        b.clicked.connect(slot)
        return b

    def _element_toggled(self, name: str, on: bool):
        """Haken im freien Modus geändert → „Elemente“ nachziehen und Regler freigeben."""
        for t in self._element_links.get(name, []):
            if t.isChecked() != on:
                t.blockSignals(True)
                t.setChecked(on)
                t.blockSignals(False)
        self._update_element_enabled()
        self._changed()

    def _sync_element_check(self, name: str):
        """Haken unter „Elemente“ geändert → Haken im freien Modus nachziehen."""
        on = any(t.isChecked() for t in self._element_links[name])
        cb = self.elem_checks[name]
        if cb.isChecked() != on:
            cb.blockSignals(True)
            cb.setChecked(on)
            cb.blockSignals(False)
        self._update_element_enabled()

    def _update_element_enabled(self):
        for name, (x, y) in self.elem_sliders.items():
            on = self.elem_checks[name].isChecked()
            x.setEnabled(on)
            y.setEnabled(on)
        ft = self.free_text_check.isChecked()
        for w in (self.free_text_edit, self.free_text_scale, self.free_text_font):
            w.setEnabled(ft)

    def auto_positions(self) -> dict[str, tuple[float, float]]:
        """Automatische Position (Mittelpunkt) jedes Elements – auch wenn es gerade ausgeblendet ist."""
        auto = replace(self.current_style(), free_layout=False, show_title=True, show_subtitle=True,
                       show_footer=True, show_badge=True, show_ad_badge=True)
        content = self.current_content()
        if not content.badge and not content.is_ad:
            content = replace(content, badge="E1")  # Platzhalter, damit die Plaketten-Position bekannt ist
        if not content.subtitle:
            content = replace(content, subtitle="Untertitel")
        if not content.footer:
            content = replace(content, footer="Fußzeile")
        lay = cover.compute_layout(content, auto, cover.SIZE)
        out = {}
        for name, e in lay.elements.items():
            out[name] = ((e.box[0] + e.box[2]) / 2 / cover.SIZE, (e.box[1] + e.box[3]) / 2 / cover.SIZE)
        out["free_text"] = cover.FREE_TEXT_DEFAULT
        return out

    def reset_element(self, name: str):
        pos = self.auto_positions().get(name)
        if pos:
            x, y = self.elem_sliders[name]
            self._set_quiet(x, int(round(pos[0] * 100)))
            self._set_quiet(y, int(round(pos[1] * 100)))
            self._changed()

    def reset_free_text(self):
        x, y = self.elem_sliders["free_text"]
        self._set_quiet(x, int(round(cover.FREE_TEXT_DEFAULT[0] * 100)))
        self._set_quiet(y, int(round(cover.FREE_TEXT_DEFAULT[1] * 100)))
        self._set_quiet(self.free_text_scale, 100)
        self.free_text_font.setCurrentIndex(self.free_text_font.findData("small"))
        self._changed()

    def reset_all_elements(self):
        positions = self.auto_positions()
        for name, (x, y) in self.elem_sliders.items():
            if name in positions:
                self._set_quiet(x, int(round(positions[name][0] * 100)))
                self._set_quiet(y, int(round(positions[name][1] * 100)))
        self.title_align.setCurrentIndex(self.title_align.findData("center"))
        self._set_quiet(self.title_width, 100)
        self._changed()

    def _single_crop_changed(self, fx: float, fy: float, zoom: float):
        """Ausschnitt-Rahmen des Einzelbilds bedient → Werte übernehmen und Vorschau neu zeichnen."""
        self._set_quiet(self.single_fx, int(round(fx * 100)))
        self._set_quiet(self.single_fy, int(round(fy * 100)))
        self._set_quiet(self.single_zoom, int(round(zoom * 100)))
        self._changed()

    def _update_single_room(self, *_):
        """Einzelbild: Ausschnitt-Rahmen mit Bild und Werten versorgen (und Regler ausgrauen)."""
        data = cover.single_image(self.pkg.content, cover.CoverStyle(image_ref=self._image_ref,
                                                                      image_index=self._image_index))
        key = (self._image_ref, self._image_index)
        if getattr(self, "_single_crop_key", None) != key:
            self._single_crop_key = key
            self.single_crop.set_image(QImage.fromData(data) if data is not None else None, "single", 1.0,
                                       cover.SINGLE_ZOOM_MAX)
        self.single_crop.set_values(self.single_fx.slider.value() / 100, self.single_fy.slider.value() / 100,
                                    self.single_zoom.slider.value() / 100)
        if data is None:
            room = (False, False)
        else:
            img = cover._open(data)
            room = cover.single_room(img.width, img.height, self.single_zoom.slider.value() / 100)
        for w, ok in ((self.single_fx, room[0]), (self.single_fy, room[1])):
            w.setEnabled(ok)
            w.setToolTip("" if ok else "Erst vergrößern, dann verschiebbar")

    def _free_toggled(self, on: bool):
        """Beim Einschalten die aktuelle automatische Anordnung übernehmen – nichts springt."""
        if on and not self._loading:
            positions = self.auto_positions()
            for name, (x, y) in self.elem_sliders.items():
                if name in positions and name != "free_text":
                    self._set_quiet(x, int(round(positions[name][0] * 100)))
                    self._set_quiet(y, int(round(positions[name][1] * 100)))
        self._update_visibility()
        self._changed()

    def element_pos(self, name: str) -> tuple[float, float]:
        x, y = self.elem_sliders[name]
        return x.slider.value() / 100, y.slider.value() / 100

    def move_element(self, name: str, x: float, y: float):
        """Element aus der Vorschau gezogen → Regler setzen und neu zeichnen."""
        sx, sy = self.elem_sliders[name]
        self._set_quiet(sx, int(round(min(1, max(0, x)) * 100)))
        self._set_quiet(sy, int(round(min(1, max(0, y)) * 100)))
        self._timer.start(30)

    def _ensure_chapters(self):
        """Kapitelbilder (16:9-Kern) einmalig aus der Datei laden."""
        if self._chapters_loaded:
            return
        from ..chapters import format_clock
        from ..mp4chapters import read_chapters

        from mutagen.mp4 import MP4

        from .. import chapter_captions

        record = chapter_captions.read(MP4(self.path).tags)  # bekannte Streifenhöhe (seit 0.2.8)
        pad = record.pad if record else None
        chapters = [c for c in read_chapters(self.path).chapters if c.image]
        self.pkg.content.chapters = [cover.shrink_jpeg(cover.chapter_core(c.image, pad), 1000) for c in chapters]
        self._chapter_labels = [f"{format_clock(c.start)} · {c.title[:40]}" for c in chapters]
        self._chapters_loaded = True

    @staticmethod
    def _grid_of(s: cover.CoverStyle) -> dict:
        out: dict = {"collage_bg": s.collage_bg}
        for k in SLOT_KINDS:
            refs, fx, fy, zoom = s.grid_for(k)
            out[f"{k}_refs"] = list(refs)
            out[f"{k}_fx"] = list(fx) if refs else []
            out[f"{k}_fy"] = list(fy) if refs else []
            out[f"{k}_zoom"] = list(zoom) if refs else []
        return out

    @staticmethod
    def _uses_chapters(s: cover.CoverStyle) -> bool:
        refs = [s.image_ref] + [r for k in SLOT_KINDS for r in s.grid_for(k)[0]]
        return any(r.startswith("c:") for r in refs if r)

    def _update_image_label(self):
        if self._image_ref:
            kind, _, idx = self._image_ref.partition(":")
            single = {"c": "Kapitelbild", "f": "Videobild"}.get(kind, "Bild") + f" {int(idx) + 1}"
        else:
            single = f"automatisch (Bild {self._image_index + 1})"
        parts = []
        for k in SLOT_KINDS:
            refs = self._grid[f"{k}_refs"]
            if refs:
                parts.append(f"{cover.LAYOUTS[k].replace('Collage ', '')}: {sum(1 for r in refs if r)}/{len(refs)} belegt")
        collage = ", ".join(parts) or "automatisch"
        self.image_label.setText(f"Einzelbild: {single}<br>Collage: {collage}")

    def _pick_images(self):
        self._ensure_chapters()
        dlg = ImagePickerDialog(self.pkg.content, self._image_ref, self.current_style(), self._chapter_labels, self)
        if dlg.exec():
            r = dlg.result()
            self._image_ref = r.pop("image_ref")
            kind = r.pop("layout")
            single = (r.pop("single_fx"), r.pop("single_fy"), r.pop("single_zoom"))
            self._grid = r
            self._loading = True
            self._set_quiet(self.single_fx, int(round(single[0] * 100)))
            self._set_quiet(self.single_fy, int(round(single[1] * 100)))
            self._set_quiet(self.single_zoom, int(round(single[2] * 100)))
            self._loading = False
            if kind == "single":
                self.layout_box.setCurrentIndex(self.layout_box.findData("single"))
            elif self._grid[f"{kind}_refs"] and (self.layout_box.currentData() != "single" or not dlg.image_ref):
                # Raster bearbeitet → diese Collage-Art anzeigen
                self.layout_box.setCurrentIndex(self.layout_box.findData(kind))
            self._update_visibility()
            self._update_image_label()
            self._changed()

    def _fill_variants(self):
        self.variants.clear()
        for i, s in enumerate(self.pkg.styles):
            data = self.pkg.variants[i] if i < len(self.pkg.variants) else cover.to_jpeg(
                cover.render(self.pkg.content, s, 300), 80)
            it = QListWidgetItem(QIcon(_pixmap(data)), "Standard" if i == 0 else f"Vorschlag {i + 1}")
            it.setData(Qt.ItemDataRole.UserRole, i)
            self.variants.addItem(it)

    def _reroll(self):
        self.pkg.styles = cover.random_styles(self.pkg.content, self.style, 10, seed=random.randrange(1 << 30))
        self.pkg.variants = [cover.to_jpeg(cover.render(self.pkg.content, s, 300), 80) for s in self.pkg.styles]
        self._fill_variants()

    def _pick_variant(self, item: QListWidgetItem):
        self._load_style(self.pkg.styles[item.data(Qt.ItemDataRole.UserRole)])

    def _load_style(self, s: cover.CoverStyle):
        self._loading = True
        self.font.setCurrentIndex(max(0, self.font.findData(s.font)))
        self.text_color.set_color(s.text_color)
        self.stroke_color.set_color(s.stroke_color)
        self.stroke_width.setValue(s.stroke_width)
        self.accent.set_color(s.accent_color)
        self.band.setChecked(s.band)
        self.band_color.set_color(s.band_color)
        self.band_opacity.setValue(s.band_opacity)
        self.position.setCurrentIndex(max(0, self.position.findData(s.position)))
        self.layout_box.setCurrentIndex(max(0, self.layout_box.findData(s.layout)))
        self._image_index = s.image_index
        self._image_ref = s.image_ref
        self._grid = self._grid_of(s)
        if self._uses_chapters(s):
            self._ensure_chapters()
        self._update_image_label()
        self._set_quiet(self.single_fx, int(round(s.single_fx * 100)))
        self._set_quiet(self.single_fy, int(round(s.single_fy * 100)))
        self._set_quiet(self.single_zoom, int(round(s.single_zoom * 100)))
        self._update_single_room()  # Ausschnitt-Rahmen nachführen
        self.free_layout.setChecked(s.free_layout)
        for name, (x, y) in self.elem_sliders.items():
            self._set_quiet(x, int(round(getattr(s, f"{name}_x") * 100)))
            self._set_quiet(y, int(round(getattr(s, f"{name}_y") * 100)))
        self.title_align.setCurrentIndex(max(0, self.title_align.findData(s.title_align)))
        self.free_text_check.blockSignals(True)
        self.free_text_check.setChecked(s.free_text_enabled)
        self.free_text_check.blockSignals(False)
        self.free_text_edit.blockSignals(True)
        self.free_text_edit.setPlainText(s.free_text)
        self.free_text_edit.blockSignals(False)
        self._set_quiet(self.free_text_scale, s.free_text_scale)
        self.free_text_font.setCurrentIndex(max(0, self.free_text_font.findData(s.free_text_font)))
        self._set_quiet(self.title_width, s.title_width)
        self.band_mode.setCurrentIndex(max(0, self.band_mode.findData(s.band_mode)))
        self._update_visibility()
        self.badge_scale.slider.setValue(s.badge_scale)
        self.subtitle_scale.slider.setValue(s.subtitle_scale)
        self.footer_scale.slider.setValue(s.footer_scale)
        self.show_title.setChecked(s.show_title)
        self.show_subtitle.setChecked(s.show_subtitle)
        self.show_footer.setChecked(s.show_footer)
        self.show_badge.setChecked(s.show_badge)
        self.show_ad.setChecked(s.show_ad_badge)
        self.max_lines.setValue(s.max_title_lines)
        self.strip_brackets.setChecked(s.strip_brackets)
        self.strip_topic.setChecked(s.strip_topic)
        self.custom_title_check.blockSignals(True)
        self.custom_title_check.setChecked(bool(s.custom_title))
        self.custom_title_check.blockSignals(False)
        self.custom_title.blockSignals(True)
        self.custom_title.setText(s.custom_title)
        self.custom_title.blockSignals(False)
        self._sync_title_field()
        for name in self._element_links:
            self._sync_element_check(name)
        self._update_element_enabled()
        self._loading = False
        self._changed()

    def current_style(self) -> cover.CoverStyle:
        return cover.CoverStyle.from_dict(dict(
            font=self.font.currentData(), text_color=self.text_color.color, stroke_color=self.stroke_color.color,
            stroke_width=self.stroke_width.value(), accent_color=self.accent.color, band=self.band.isChecked(),
            band_color=self.band_color.color, band_opacity=self.band_opacity.value(),
            position=self.position.currentData(), layout=self.layout_box.currentData(),
            image_index=self._image_index, image_ref=self._image_ref, **self._grid,
            single_fx=self.single_fx.slider.value() / 100, single_fy=self.single_fy.slider.value() / 100,
            single_zoom=self.single_zoom.slider.value() / 100, free_layout=self.free_layout.isChecked(),
            title_align=self.title_align.currentData(), title_width=self.title_width.slider.value(),
            band_mode=self.band_mode.currentData(),
            free_text_enabled=self.free_text_check.isChecked(), free_text=self.free_text_edit.toPlainText(),
            free_text_scale=self.free_text_scale.slider.value(), free_text_font=self.free_text_font.currentData(),
            **{f"{n}_{a}": w.slider.value() / 100 for n, pair in self.elem_sliders.items()
               for a, w in zip(("x", "y"), pair)},
            badge_scale=self.badge_scale.slider.value(), subtitle_scale=self.subtitle_scale.slider.value(),
            footer_scale=self.footer_scale.slider.value(), show_title=self.show_title.isChecked(),
            show_subtitle=self.show_subtitle.isChecked(), show_footer=self.show_footer.isChecked(),
            show_badge=self.show_badge.isChecked(), show_ad_badge=self.show_ad.isChecked(),
            max_title_lines=self.max_lines.value(), strip_brackets=self.strip_brackets.isChecked(),
            strip_topic=self.strip_topic.isChecked(),
            custom_title=self.custom_title.text().strip() if self.custom_title_check.isChecked() else "",
        ))

    def current_content(self) -> cover.CoverContent:
        return replace(self.pkg.content, subtitle=self.subtitle.text().strip(), footer=self.footer.text().strip(),
                       badge=self.badge.text().strip())

    def auto_title(self) -> str:
        """Titel, wie ihn die Kürzungsregeln aus den Metadaten bilden (ohne eigenen Titel)."""
        return cover.display_title(self.current_content(), replace(self.current_style(), custom_title=""))

    def _sync_title_field(self) -> None:
        """Feld „Eigener Titel“ nachführen: ohne Haken ausgegraut mit dem automatischen Titel."""
        own = self.custom_title_check.isChecked()
        self.custom_title.setEnabled(own)
        for w in (self.strip_brackets, self.strip_topic):  # wirken nur auf den automatischen Titel
            w.setEnabled(not own)
            w.setToolTip("" if not own else "Gilt nur ohne eigenen Titel")
        if not own:
            self.custom_title.blockSignals(True)
            self.custom_title.setText(self.auto_title())
            self.custom_title.setCursorPosition(0)
            self.custom_title.blockSignals(False)

    def _custom_title_toggled(self, on: bool) -> None:
        """Haken gesetzt → Feld enthält schon den angezeigten Titel und ist bearbeitbar."""
        if on and not self.custom_title.text().strip():
            self.custom_title.setText(self.auto_title())
        self._sync_title_field()
        if on and not self._loading:
            self.custom_title.setFocus()
            self.custom_title.selectAll()
        self._changed()

    def _changed(self, *_):
        if not self._loading:
            if not self.custom_title_check.isChecked():
                self._sync_title_field()
            self._timer.start()

    def _render_preview(self):
        content, style = self.current_content(), self.current_style()
        self.last_layout = cover.compute_layout(content, style, PREVIEW)
        img = cover.render(content, style, PREVIEW, layout=self.last_layout)
        pm = _pixmap(cover.to_jpeg(img, 90))
        if style.free_layout:  # Auswahlrahmen und Hilfslinien nur in der Vorschau (nicht im Cover)
            from PySide6.QtGui import QPainter, QPen

            painter = QPainter(pm)
            pen = QPen(QColor(0, 200, 255), 1, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            if self.guides[0]:
                painter.drawLine(PREVIEW // 2, 0, PREVIEW // 2, PREVIEW)
            if self.guides[1]:
                painter.drawLine(0, PREVIEW // 2, PREVIEW, PREVIEW // 2)
            sel = self.preview.selected
            if sel and sel in self.last_layout.elements:
                b = self.last_layout.elements[sel].box
                painter.drawRect(b[0] - 3, b[1] - 3, b[2] - b[0] + 6, b[3] - b[1] + 6)
            painter.end()
        self.preview.setPixmap(pm)
        readable = cover.readable(self.current_content(), self.current_style())
        self.preview.setToolTip("" if readable else "Hinweis: Der Titel könnte schlecht lesbar sein "
                                                    "(wenig Kontrast oder unruhiger Hintergrund).")

    def _save_default(self):
        blank = {f"{k}_{x}": [] for k in SLOT_KINDS for x in ("refs", "fx", "fy", "zoom")}
        s = replace(self.current_style(), custom_title="", image_index=0, image_ref="", **blank)
        self.default_style_saved.emit(s.to_json())
        QMessageBox.information(self, "Standardstil", "Dieser Stil wird ab jetzt für neue Hörbücher verwendet "
                                "(eigener Titel und Bildauswahl ausgenommen).")

    def _apply(self):
        self.pkg.content = self.current_content()
        try:
            if self.cache_root is not None:
                # Bilder lokal sichern (aktualisiert auch den Archivpfad, falls umbenannt)
                if len(self.pkg.variants) != len(self.pkg.styles):
                    self.pkg.variants = [cover.to_jpeg(cover.render(self.pkg.content, s, 300), 80)
                                         for s in self.pkg.styles]
                cover.save_images(self.cache_root, self.pkg, archive_file=self.path)
            cover.apply_to_file(self.path, self.pkg, self.current_style())
        except Exception as e:
            QMessageBox.warning(self, "Cover", f"Cover konnte nicht gespeichert werden:\n{e}")
            return
        self.accept()
