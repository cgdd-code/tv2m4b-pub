"""Wiederverwendbare GUI-Bausteine: Senderfilter, Log-Ansicht, Hintergrund-Aufgaben, Häkchen in Listen,
Zwischenablage/Bild sichern (Kontextmenüs) und deutsche Qt-Texte."""

from __future__ import annotations

import threading
import traceback
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QPlainTextEdit,
    QPushButton, QSizePolicy, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout, QWidget,
)

from ..mvw_api import ALL_CHANNELS, CHANNEL_GROUPS


# ---------------------------------------------------------------------------
# Deutsche Texte für Qt-eigene Elemente
# ---------------------------------------------------------------------------


def install_german_translation(app) -> bool:
    """Qt-eigene Texte (Kontextmenüs von Textfeldern, Standard-Buttons …) auf Deutsch.

    Ohne Übersetzung zeigt z. B. das Rechtsklick-Menü eines Textfelds „Copy“ und
    „Paste“. Die Übersetzungsdatei ``qtbase_de.qm`` liefert PySide6 mit; PyInstaller
    packt sie ins App-Bundle (``Contents/Resources/PySide6/Qt/translations``).
    """
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator

    translator = QTranslator(app)  # Elternobjekt hält den Übersetzer am Leben
    path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load(QLocale(QLocale.Language.German, QLocale.Country.Germany), "qtbase", "_", path):
        app.installTranslator(translator)
        return True
    return False


# ---------------------------------------------------------------------------
# Zwischenablage und „Bild sichern unter …“ (für Kontextmenüs)
# ---------------------------------------------------------------------------


def form_layout(parent: QWidget | None = None) -> QFormLayout:
    """Formular, das auf dem Mac die volle Breite nutzt.

    Qts macOS-Stil lässt Felder sonst auf ihrer Mindestgröße („FieldsStayAtSizeHint“)
    und zentriert das Formular: Eingabefelder bleiben schmal, und mehrzeilige Texte
    (``QLabel`` mit Zeilenumbruch) bekommen nur eine Zeile Höhe – der Rest war
    abgeschnitten (Rückmeldung zum Reiter Audiobookshelf, 0.2.13).
    """
    form = QFormLayout(parent)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
    return form


def info_label(text: str = "") -> QLabel:
    """Ergebnis- bzw. Hinweistext für Formulare: **ohne** automatischen Umbruch.

    Zeilenumbrüche setzt der Aufrufer selbst (``\n`` bzw. ``<br>``). Hintergrund: Bei
    automatisch umbrechenden Texten hängt die Höhe von der Breite ab; diese Höhe verteilt
    Qt zwischen Gruppen-Kästen und einer dehnbaren Tabelle nicht zuverlässig – auf dem Mac
    wurden Texte abgeschnitten. Ohne Umbruch ist die Höhe vorab bekannt. Mindestbreite 1,
    damit lange Zeilen das Fenster nicht verbreitern; der volle Text steht im Tooltip.
    """
    lbl = QLabel()
    lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    lbl.setMinimumWidth(1)
    set_info(lbl, text)
    return lbl


def set_info(lbl: QLabel, text: str) -> None:
    """Text eines ``info_label`` setzen (Tooltip = voller Text, ohne HTML-Tags)."""
    import re as _re

    lbl.setText(text)
    plain = _re.sub(r"<br\s*/?>", "\n", text)
    lbl.setToolTip(_re.sub(r"<[^>]+>", "", plain))


def copy_text(text: str) -> None:
    """Text in die Zwischenablage legen."""
    QApplication.clipboard().setText(text)


def copy_image(data: bytes) -> bool:
    """JPEG/PNG-Daten als Bild in die Zwischenablage legen (zum Einsetzen in Vorschau, Pages …)."""
    from PySide6.QtGui import QImage

    img = QImage.fromData(data)
    if img.isNull():
        return False
    QApplication.clipboard().setImage(img)
    return True


def safe_filename(text: str, fallback: str = "Bild") -> str:
    """Text als Dateinamen verwendbar machen (ohne / : und Steuerzeichen, max. 80 Zeichen)."""
    import re

    name = re.sub(r"[/:\\\x00-\x1f]+", "-", text).strip(" .-")
    return name[:80] or fallback


def save_image_as(parent, data: bytes, name: str) -> Path | None:
    """„Bild sichern unter …“: Speicherdialog (Vorschlag im Ordner Downloads) und Datei schreiben."""
    from PySide6.QtWidgets import QFileDialog

    ext = ".png" if data[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg"
    suggestion = Path.home() / "Downloads" / (safe_filename(name) + ext)
    target, _ = QFileDialog.getSaveFileName(parent, "Bild sichern unter", str(suggestion),
                                            "PNG-Bild (*.png)" if ext == ".png" else "JPEG-Bild (*.jpg *.jpeg)")
    if not target:
        return None
    path = Path(target)
    path.write_bytes(data)
    return path


# ---------------------------------------------------------------------------
# Häkchen in Listen (Suche, Warteliste, Serien-Dialog)
# ---------------------------------------------------------------------------


class CheckBoxDelegate(QStyledItemDelegate):
    """Zeichnet das Häkchen-Kästchen einer Listenzelle selbst – statt über den macOS-Stil.

    Hintergrund (Fehler ab macOS 27 „Golden Gate“ mit Qt 6.11): Der macOS-Stil
    von Qt zeichnet die Kästchen in Listen über native Bedienelemente. Auf
    neueren macOS-Versionen erschien das Kästchen nur noch in der ersten Zeile,
    die übrigen Zeilen blieben leer (anhaken ging trotzdem). Schon unter
    macOS 26 ist das leere Kästchen kaum sichtbar (Grau 230 auf Weiß 255).

    Dieser Delegate malt das Kästchen deshalb mit ``QPainter`` als Vektorgrafik:

    * unabhängig von macOS-Version, Retina-Faktor und Skalierung,
    * deutlicher Rand im leeren Zustand, Akzentfarbe mit Haken im angehakten,
      „–“ für „teilweise“ (Hörbuch-Zeilen der Warteliste),
    * Farben aus der Palette → passt zu Hell- und Dunkelmodus; in markierten
      Zeilen kehren sich die Farben um, damit das Kästchen sichtbar bleibt.

    Klicks auf das Kästchen und die Leertaste wertet der Delegate ebenfalls
    selbst aus, damit Klickfläche und Zeichnung immer übereinstimmen. Zellen
    ohne Häkchen (``ItemIsUserCheckable`` fehlt) zeichnet er ganz normal.
    """

    MARGIN = 4  # Abstand links vom Kästchen und zwischen Kästchen und Text (Pixel)

    # -- Hilfen ------------------------------------------------------------
    @staticmethod
    def _checkable(index) -> bool:
        return (index.isValid() and bool(index.flags() & Qt.ItemFlag.ItemIsUserCheckable)
                and index.data(Qt.ItemDataRole.CheckStateRole) is not None)

    @staticmethod
    def _state(index) -> Qt.CheckState:
        value = index.data(Qt.ItemDataRole.CheckStateRole)
        return Qt.CheckState(value.value if isinstance(value, Qt.CheckState) else int(value))

    @staticmethod
    def box_side(option) -> int:
        """Kantenlänge des Kästchens: folgt der Schriftgröße, 13–20 Pixel (logische Pixel)."""
        return max(13, min(20, round(option.fontMetrics.height() * 0.95)))

    @classmethod
    def box_rect(cls, option) -> QRect:
        """Lage des Kästchens: links in der Zelle, senkrecht zentriert."""
        side = cls.box_side(option)
        r = option.rect
        return QRect(r.left() + cls.MARGIN, r.top() + (r.height() - side) // 2, side, side)

    @classmethod
    def text_offset(cls, option) -> int:
        """Um so viele Pixel rückt der Zellentext nach rechts."""
        return cls.box_side(option) + 2 * cls.MARGIN

    @staticmethod
    def _style(opt):
        return opt.widget.style() if opt.widget is not None else QApplication.style()

    # -- Zeichnen ----------------------------------------------------------
    def paint(self, painter: QPainter, option, index) -> None:
        if not self._checkable(index):
            super().paint(painter, option, index)
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        # Das Stil-eigene Kästchen abschalten – wir zeichnen es selbst.
        opt.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        style = self._style(opt)
        # 1) Hintergrund (Wechselfarbe, Hervorhebung, Auswahl) über die ganze Zelle
        style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, opt, painter, opt.widget)
        # 2) Text/Symbol rechts neben dem Kästchen
        text_opt = QStyleOptionViewItem(opt)
        text_opt.rect = opt.rect.adjusted(self.text_offset(opt), 0, 0, 0)
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, text_opt, painter, opt.widget)
        # 3) das Kästchen
        self.draw_box(painter, QRectF(self.box_rect(opt)), self._state(index), opt)

    @staticmethod
    def draw_box(painter: QPainter, rect: QRectF, state: Qt.CheckState, opt) -> None:
        """Kästchen in ``rect`` zeichnen (Zustand ``state``, Farben aus ``opt.palette``)."""
        pal = opt.palette
        st = opt.state
        enabled = bool(st & QStyle.StateFlag.State_Enabled)
        cg = QPalette.ColorGroup.Active if st & QStyle.StateFlag.State_Active else QPalette.ColorGroup.Inactive
        # Umgekehrte Farben nur auf *dunkler* Auswahl (aktives Fenster: Akzentblau). Im
        # inaktiven Fenster ist die Auswahl hellgrau – dort bleibt es bei den normalen Farben,
        # sonst verschwände ein weißer Rand auf hellem Grund.
        selected = (bool(st & QStyle.StateFlag.State_Selected)
                    and pal.color(cg, QPalette.ColorRole.Highlight).lightness() < 160)
        # Akzentfarbe immer aus der aktiven Gruppe – im inaktiven Fenster wäre sie grau
        accent = pal.color(QPalette.ColorGroup.Active, QPalette.ColorRole.Highlight)
        on_accent = pal.color(QPalette.ColorGroup.Active, QPalette.ColorRole.HighlightedText)
        text = pal.color(cg, QPalette.ColorRole.Text)
        base = pal.color(cg, QPalette.ColorRole.Base)
        side = rect.width()
        r = rect.adjusted(0.5, 0.5, -0.5, -0.5)  # halbe Pixel → scharfe 1-px-Linien
        radius = side * 0.24

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not enabled:
            painter.setOpacity(0.45)
        if state == Qt.CheckState.Unchecked:
            # Leeres Kästchen: deutlicher Rand (Textfarbe, halbtransparent) auf Grundfarbe
            border = QColor(on_accent if selected else text)
            border.setAlpha(230 if selected else 150)
            painter.setPen(QPen(border, max(1.0, side / 14)))
            painter.setBrush(Qt.BrushStyle.NoBrush if selected else base)
            painter.drawRoundedRect(r, radius, radius)
        else:
            fill, mark = (on_accent, accent) if selected else (accent, on_accent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(r, radius, radius)
            pen = QPen(mark, max(1.6, side * 0.14))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            x, y, w = r.left(), r.top(), r.width()
            if state == Qt.CheckState.Checked:
                path = QPainterPath(QPointF(x + w * 0.26, y + w * 0.53))
                path.lineTo(QPointF(x + w * 0.43, y + w * 0.70))
                path.lineTo(QPointF(x + w * 0.75, y + w * 0.32))
                painter.drawPath(path)
            else:  # PartiallyChecked → waagerechter Strich
                painter.drawLine(QPointF(x + w * 0.28, y + w * 0.5), QPointF(x + w * 0.72, y + w * 0.5))
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        if not self._checkable(index):
            return super().sizeHint(option, index)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        size = self._style(opt).sizeFromContents(QStyle.ContentsType.CT_ItemViewItem, opt, QSize(), opt.widget)
        return QSize(size.width() + self.text_offset(opt), max(size.height(), self.box_side(opt) + 4))

    def updateEditorGeometry(self, editor, option, index) -> None:
        """Eingabefeld (z. B. Hörbuchname im Serien-Dialog) rechts neben dem Kästchen öffnen."""
        super().updateEditorGeometry(editor, option, index)
        if self._checkable(index):
            editor.setGeometry(editor.geometry().adjusted(self.text_offset(option), 0, 0, 0))

    # -- Bedienung ---------------------------------------------------------
    def editorEvent(self, event, model, option, index) -> bool:
        if not self._checkable(index) or not (index.flags() & Qt.ItemFlag.ItemIsEnabled):
            return False
        t = event.type()
        if t in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick):
            if event.button() != Qt.MouseButton.LeftButton:
                return False
            # Klickfläche etwas größer als das Kästchen (leichter zu treffen)
            hit = self.box_rect(option).adjusted(-self.MARGIN, -3, self.MARGIN, 3)
            if not hit.contains(event.position().toPoint()):
                return False
            if t == QEvent.Type.MouseButtonRelease:
                self.toggle(model, index)
            return True  # Drücken/Doppelklick auf dem Kästchen nicht weiterreichen
        if t == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Select):
            self.toggle(model, index)
            return True
        return False

    @classmethod
    def toggle(cls, model, index) -> bool:
        """Häkchen umschalten (teilweise → an; mit ``ItemIsUserTristate`` reihum)."""
        state = cls._state(index)
        if index.flags() & Qt.ItemFlag.ItemIsUserTristate:
            new = Qt.CheckState((state.value + 1) % 3)
        else:
            new = Qt.CheckState.Unchecked if state == Qt.CheckState.Checked else Qt.CheckState.Checked
        return model.setData(index, new.value, Qt.ItemDataRole.CheckStateRole)


# ---------------------------------------------------------------------------
# Hintergrund-Aufgaben (damit die Oberfläche nie einfriert)
# ---------------------------------------------------------------------------


class _Dispatcher(QObject):
    """Leitet Funktionsaufrufe aus Hintergrund-Threads in den GUI-Thread.

    Es gibt genau **ein** Exemplar, das so lange lebt wie das Programm.

    Hintergrund (Absturz in Version 0.1.0): Früher besaß jede Hintergrundaufgabe
    ein eigenes Signal-Objekt. Das wurde zusammen mit der Aufgabe gelöscht,
    während die Ergebnis-Meldung noch in der Qt-Ereigniswarteschlange lag.
    Qt stellte sie dann an ein gelöschtes Objekt zu → Speicherzugriffsfehler
    (``QObject::event`` / ``EXC_BAD_ACCESS``). Mit einem dauerhaften Objekt
    kann das nicht mehr passieren.
    """

    call = Signal(object)

    def __init__(self):
        super().__init__()
        # QueuedConnection: Die Funktion läuft im Thread dieses Objekts (GUI-Thread).
        self.call.connect(self._run, Qt.ConnectionType.QueuedConnection)

    @staticmethod
    def _run(fn):
        try:
            fn()
        except Exception:  # Fehler in GUI-Rückrufen dürfen das Programm nicht beenden
            traceback.print_exc()


_dispatcher: _Dispatcher | None = None


def _get_dispatcher() -> _Dispatcher:
    """Dispatcher erzeugen (muss beim ersten Aufruf im GUI-Thread passieren)."""
    global _dispatcher
    if _dispatcher is None:
        _dispatcher = _Dispatcher()
    return _dispatcher


def run_in_background(fn: Callable, on_done: Callable | None = None, on_failed: Callable | None = None,
                      on_progress: Callable | None = None) -> threading.Thread:
    """``fn(report)`` in einem Hintergrund-Thread ausführen.

    ``on_done(ergebnis)``, ``on_failed(fehlertext)`` und
    ``on_progress(anteil, text)`` werden im GUI-Thread aufgerufen.
    ``report(anteil, text)`` darf aus ``fn`` heraus aufgerufen werden.
    Muss aus dem GUI-Thread aufgerufen werden.
    """
    dispatcher = _get_dispatcher()

    def post(callback: Callable | None, *args) -> None:
        if callback is not None:
            dispatcher.call.emit(lambda: callback(*args))

    def worker():
        try:
            result = fn(lambda f, t="": post(on_progress, float(f), str(t)))
        except Exception as e:  # Fehler als Text an die GUI melden
            traceback.print_exc()
            post(on_failed, str(e) or e.__class__.__name__)
        else:
            post(on_done, result)

    thread = threading.Thread(target=worker, name="GUI-Hintergrund", daemon=True)
    thread.start()
    return thread


# ---------------------------------------------------------------------------
# Senderfilter
# ---------------------------------------------------------------------------


class ChannelFilter(QGroupBox):
    """Senderauswahl: Ländergruppen (Deutschland/Österreich/Schweiz/International) und Einzelsender.

    Ein Gruppen-Kästchen schaltet alle Sender der Gruppe; es zeigt den
    Zwischenzustand, wenn nur ein Teil gewählt ist. Sind alle oder keine Sender
    gewählt, wird nicht nach Sender gefiltert.
    """

    changed = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Sender", parent)
        self._group_boxes: dict[str, QCheckBox] = {}
        self._channel_boxes: dict[str, QCheckBox] = {}
        self._updating = False
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        for name in CHANNEL_GROUPS:
            cb = QCheckBox(name)
            cb.setTristate(True)
            cb.clicked.connect(lambda _=False, n=name: self._group_clicked(n))
            self._group_boxes[name] = cb
            top.addWidget(cb)
        # Zusammenfassung der Auswahl in derselben Zeile (spart eine ganze Zeile Höhe)
        from . import theme

        top.addSpacing(theme.SPACE_L)
        self.summary = theme.set_role(QLabel(), "hint")
        self.summary.setMinimumWidth(1)
        self.summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        top.addWidget(self.summary, 1)
        self.toggle_btn = QPushButton("Einzelne Sender ▸")
        self.toggle_btn.setFlat(True)
        self.toggle_btn.clicked.connect(self._toggle_details)
        top.addWidget(self.toggle_btn)
        layout.addLayout(top)

        self.details = QWidget()
        grid = QGridLayout(self.details)
        grid.setContentsMargins(0, 0, 0, 0)
        cols = 6
        for i, ch in enumerate(ALL_CHANNELS):
            cb = QCheckBox(ch)
            cb.toggled.connect(self._channel_toggled)
            self._channel_boxes[ch] = cb
            grid.addWidget(cb, i // cols, i % cols)
        btns = QHBoxLayout()
        for label, state in (("Alle", True), ("Keine", False)):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, s=state: self.set_selected(ALL_CHANNELS if s else []))
            btns.addWidget(b)
        btns.addStretch(1)
        grid.addLayout(btns, len(ALL_CHANNELS) // cols + 1, 0, 1, cols)
        self.details.setVisible(False)
        layout.addWidget(self.details)
        self._sync_groups()

    def _toggle_details(self):
        vis = not self.details.isVisible()
        self.details.setVisible(vis)
        self.toggle_btn.setText("Einzelne Sender ▾" if vis else "Einzelne Sender ▸")

    def _group_clicked(self, name: str):
        members = [c for c in CHANNEL_GROUPS[name] if self._channel_boxes[c].isEnabled()]
        all_on = all(self._channel_boxes[c].isChecked() for c in members)
        self._updating = True
        for c in members:
            self._channel_boxes[c].setChecked(not all_on)
        self._updating = False
        self._sync_groups()
        self.changed.emit()

    def _channel_toggled(self):
        if self._updating:
            return
        self._sync_groups()
        self.changed.emit()

    def _sync_groups(self):
        for name, members in CHANNEL_GROUPS.items():
            on = sum(self._channel_boxes[c].isChecked() for c in members)
            state = Qt.CheckState.Unchecked if on == 0 else (
                Qt.CheckState.Checked if on == len(members) else Qt.CheckState.PartiallyChecked)
            self._group_boxes[name].setCheckState(state)
        sel = self.selected()
        if not sel or len(sel) == len(ALL_CHANNELS):
            self.summary.setText("Alle Sender")
        else:
            self.summary.setText(", ".join(sel))
        self.summary.setToolTip(self.summary.text())

    def set_unavailable(self, channels: tuple[str, ...], tip: str = "") -> None:
        """Sender ausgrauen, die die gewählte Suche nicht kennt (Häkchen bleiben für später erhalten)."""
        for c, cb in self._channel_boxes.items():
            cb.setEnabled(c not in channels)
            cb.setToolTip(tip if c in channels else "")
        for name, members in CHANNEL_GROUPS.items():
            missing = all(c in channels for c in members)
            self._group_boxes[name].setEnabled(not missing)
            self._group_boxes[name].setToolTip(tip if missing else "")

    def selected(self) -> list[str]:
        return [c for c, cb in self._channel_boxes.items() if cb.isChecked()]

    def set_selected(self, channels: list[str]):
        self._updating = True
        for c, cb in self._channel_boxes.items():
            cb.setChecked(c in channels)
        self._updating = False
        self._sync_groups()
        self.changed.emit()


# ---------------------------------------------------------------------------
# Log-Ansicht
# ---------------------------------------------------------------------------


class LogDialog(QDialog):
    """Zeigt die letzten ~2000 Zeilen der Logdatei."""

    def __init__(self, log_file: Path | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Protokoll")
        self.resize(1000, 600)
        self.log_file = log_file
        layout = QVBoxLayout(self)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(self.text)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        refresh = bb.addButton("Aktualisieren", QDialogButtonBox.ButtonRole.ActionRole)
        refresh.clicked.connect(self.load)
        bb.rejected.connect(self.reject)
        layout.addWidget(bb)
        self.load()

    def load(self):
        if not self.log_file or not self.log_file.exists():
            self.text.setPlainText("(noch kein Protokoll vorhanden)")
            return
        lines = self.log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-2000:]
        self.text.setPlainText("\n".join(lines))
        self.text.verticalScrollBar().setValue(self.text.verticalScrollBar().maximum())


def format_duration(seconds: float) -> str:
    seconds = int(seconds or 0)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def format_size(n: int) -> str:
    if not n:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)
