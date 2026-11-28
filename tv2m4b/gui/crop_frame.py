"""Ausschnitt-Rahmen für Cover-Bilder (seit 0.3.2) – Verschieben und Vergrößern wie „Beschneiden“ in Fotos.

Zeigt das **ganze** Bild; ein heller Rahmen markiert den Teil, der im Cover sichtbar ist,
außerhalb ist abgedunkelt. Bedienung:

* **Rahmen ziehen** – Ausschnitt verschieben,
* **an einer Ecke ziehen** – Ausschnitt vergrößern/verkleinern (= Zoom), gegenüberliegende Ecke bleibt,
* **neben den Rahmen klicken** – Rahmen dorthin setzen (und gleich weiterziehen),
* **Scrollen / Zwei-Finger-Wischen** – Zoom um die Rahmenmitte,
* **Doppelklick** – zurücksetzen (Mitte, 100 %),
* **Tastatur** – Pfeile verschieben (⇧ = große Schritte), + / − zoomen, 0 setzt zurück.

Er ersetzt die drei kleinen Regler ↔ ↕ Lupe je Rasterfeld bzw. die Regler ↔ ↕ des
Einzelbilds; ein Zoom-Regler daneben bleibt für die Feinjustage.

Werte wie im Cover-Modul (``cover.crop_cell`` / ``cover.compose_single``): ``fx``/``fy`` 0…1
(Lage des Ausschnitts im verfügbaren Spielraum) und ``zoom`` ≥ 1. Zwei Arten:

* ``"cell"`` – Rasterfeld: Ausschnitt im Seitenverhältnis des Feldes, immer innerhalb des Bildes.
* ``"single"`` – Einzelbild (Quadrat): bei 100 % ist das Quadrat größer als das Bild (der Rest
  wird im Cover unscharf aufgefüllt – hier schraffiert dargestellt); verschieben lässt sich nur
  in Richtungen, in denen das Bild größer als der Ausschnitt ist.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import theme

HANDLE = 12  # Greiffläche der Ecken (Punkt)
MARGIN = 10  # Rand um das Bild im Widget


class CropFrame(QWidget):
    """Ganzes Bild mit verschiebbarem, an den Ecken skalierbarem Ausschnitt-Rahmen."""

    changed = Signal(float, float, float)  # fx, fy, zoom – nur bei Bedienung, nicht bei set_values

    def __init__(self, parent: QWidget | None = None, side: int = 300):
        super().__init__(parent)
        self._side = side
        self.image: QImage | None = None
        self.mode = "cell"
        self.aspect = 1.0
        self.zoom_max = 2.5
        self.fx = self.fy = 0.5
        self.zoom = 1.0
        self.placeholder = "Kein Bild"
        self._drag: tuple | None = None  # ("move", Start-Maus, Start-Links/Oben) bzw. ("resize", Ecke, Anker)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(160, 120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Bildausschnitt")
        self.setAccessibleDescription("Pfeiltasten verschieben, Plus und Minus zoomen, 0 setzt zurück")
        self.setToolTip("Rahmen ziehen = verschieben · Ecke ziehen = vergrößern · Scrollen = Zoom · "
                        "Doppelklick = zurücksetzen")

    def sizeHint(self) -> QSize:
        return QSize(self._side, self._side)

    # -- Daten ------------------------------------------------------------
    def set_image(self, image: QImage | None, mode: str = "cell", aspect: float = 1.0, zoom_max: float = 2.5):
        """Bild und Art festlegen (``aspect`` = Breite/Höhe des Rasterfelds; Einzelbild: 1)."""
        self.image = image if image is not None and not image.isNull() else None
        self.mode, self.aspect, self.zoom_max = mode, aspect if mode == "cell" else 1.0, zoom_max
        self.setEnabled(self.image is not None)
        self.update()

    def set_values(self, fx: float, fy: float, zoom: float):
        """Werte von außen setzen (ohne ``changed``)."""
        self.fx, self.fy = _clamp(fx), _clamp(fy)
        self.zoom = min(self.zoom_max, max(1.0, zoom))
        self.update()

    def values(self) -> tuple[float, float, float]:
        return self.fx, self.fy, self.zoom

    # -- Geometrie (in Bildpixeln) -----------------------------------------
    def _iw_ih(self) -> tuple[float, float]:
        return float(self.image.width()), float(self.image.height())

    def _base(self) -> tuple[float, float]:
        """Größe des Ausschnitts bei 100 %."""
        iw, ih = self._iw_ih()
        if self.mode == "single":
            s = max(iw, ih)  # Quadrat, in das das ganze Bild passt
            return s, s
        a = self.aspect
        return (ih * a, ih) if iw / ih > a else (iw, iw / a)

    def _box_size(self, zoom: float | None = None) -> tuple[float, float]:
        bw, bh = self._base()
        z = self.zoom if zoom is None else zoom
        return bw / z, bh / z

    def _canvas(self) -> QRectF:
        """Dargestellter Bereich in Bildpixeln: das Bild bzw. (Einzelbild) das 100-%-Quadrat."""
        iw, ih = self._iw_ih()
        if self.mode == "single":
            s = max(iw, ih)
            return QRectF((iw - s) / 2, (ih - s) / 2, s, s)
        return QRectF(0, 0, iw, ih)

    def _range(self, size: float, full: float) -> tuple[float, float]:
        """Erlaubter Bereich für die linke/obere Kante (min, max)."""
        if full - size > 0.5:
            return 0.0, full - size
        return (full - size) / 2, (full - size) / 2  # passt ganz hinein → mittig, nicht verschiebbar

    def box(self) -> QRectF:
        """Aktueller Ausschnitt in Bildpixeln."""
        iw, ih = self._iw_ih()
        bw, bh = self._box_size()
        lo_x, hi_x = self._range(bw, iw)
        lo_y, hi_y = self._range(bh, ih)
        return QRectF(lo_x + (hi_x - lo_x) * self.fx, lo_y + (hi_y - lo_y) * self.fy, bw, bh)

    def _set_box(self, left: float, top: float, zoom: float) -> None:
        """Ausschnitt aus Lage (Bildpixel) und Zoom setzen; begrenzt auf den Spielraum."""
        iw, ih = self._iw_ih()
        self.zoom = min(self.zoom_max, max(1.0, zoom))
        bw, bh = self._box_size()
        for attr, pos, size, full in (("fx", left, bw, iw), ("fy", top, bh, ih)):
            lo, hi = self._range(size, full)
            value = 0.5 if hi - lo < 0.5 else _clamp((pos - lo) / (hi - lo))
            setattr(self, attr, value)
        self.update()
        self.changed.emit(self.fx, self.fy, self.zoom)

    def room(self) -> tuple[bool, bool]:
        """Lässt sich der Ausschnitt waagerecht bzw. senkrecht verschieben?"""
        if self.image is None:
            return False, False
        iw, ih = self._iw_ih()
        bw, bh = self._box_size()
        return iw - bw > 0.5, ih - bh > 0.5

    # -- Abbildung Bild ↔ Widget -------------------------------------------
    def _mapping(self) -> tuple[float, QPointF]:
        """Maßstab und Verschiebung: Widget = Bildpixel × k + Versatz."""
        c = self._canvas()
        avail = QRectF(self.rect()).adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN)
        k = min(avail.width() / c.width(), avail.height() / c.height())
        off = QPointF(avail.center().x() - (c.center().x()) * k, avail.center().y() - (c.center().y()) * k)
        return k, off

    def _to_widget(self, r: QRectF) -> QRectF:
        k, off = self._mapping()
        return QRectF(r.x() * k + off.x(), r.y() * k + off.y(), r.width() * k, r.height() * k)

    def _to_image(self, p: QPointF) -> QPointF:
        k, off = self._mapping()
        return QPointF((p.x() - off.x()) / k, (p.y() - off.y()) / k)

    def _corners(self) -> dict[str, QPointF]:
        r = self._to_widget(self.box())
        return {"tl": r.topLeft(), "tr": r.topRight(), "bl": r.bottomLeft(), "br": r.bottomRight()}

    def _hit_corner(self, p: QPointF) -> str | None:
        for name, c in self._corners().items():
            if abs(p.x() - c.x()) <= HANDLE and abs(p.y() - c.y()) <= HANDLE:
                return name
        return None

    # -- Zeichnen ----------------------------------------------------------
    def paintEvent(self, _e):
        t = theme.tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.fillRect(self.rect(), QColor(t.surface_pressed))
        if self.image is None:
            p.setPen(QColor(t.text_secondary))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.placeholder)
            p.end()
            return
        iw, ih = self._iw_ih()
        canvas = self._to_widget(self._canvas())
        if self.mode == "single":  # Bereich außerhalb des Bildes = im Cover unscharf aufgefüllt
            p.fillRect(canvas, QColor(90, 90, 96))
            p.setPen(QPen(QColor(255, 255, 255, 40), 1))
            step = 8
            x = canvas.left() - canvas.height()
            while x < canvas.right():
                p.drawLine(QPointF(x, canvas.bottom()), QPointF(x + canvas.height(), canvas.top()))
                x += step
        img_rect = self._to_widget(QRectF(0, 0, iw, ih))
        p.drawImage(img_rect, self.image)
        frame = self._to_widget(self.box())
        # Abdunkeln außerhalb des Rahmens
        outside = QPainterPath()
        outside.addRect(canvas.united(img_rect))
        inner = QPainterPath()
        inner.addRect(frame)
        p.fillPath(outside.subtracted(inner), QColor(0, 0, 0, 140))
        # Drittel-Linien während des Ziehens
        if self._drag is not None:
            p.setPen(QPen(QColor(255, 255, 255, 90), 1))
            for i in (1, 2):
                x = frame.left() + frame.width() * i / 3
                y = frame.top() + frame.height() * i / 3
                p.drawLine(QPointF(x, frame.top()), QPointF(x, frame.bottom()))
                p.drawLine(QPointF(frame.left(), y), QPointF(frame.right(), y))
        # Rahmen: dunkle Kontur + weiße Linie (auf hellen und dunklen Bildern sichtbar)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 120), 3))
        p.drawRect(frame)
        p.setPen(QPen(QColor("#FFFFFF"), 1.5))
        p.drawRect(frame)
        # Eck-Griffe als kräftige Winkel
        pen = QPen(QColor("#FFFFFF"), 4)
        pen.setCapStyle(Qt.PenCapStyle.SquareCap)
        p.setPen(pen)
        arm = min(16.0, frame.width() / 3, frame.height() / 3)
        for c, (dx, dy) in zip((frame.topLeft(), frame.topRight(), frame.bottomLeft(), frame.bottomRight()),
                               ((1, 1), (-1, 1), (1, -1), (-1, -1))):
            p.drawLine(c, QPointF(c.x() + dx * arm, c.y()))
            p.drawLine(c, QPointF(c.x(), c.y() + dy * arm))
        if self.hasFocus():
            p.setPen(QPen(theme.accent(), 2))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 4, 4)
        p.end()

    # -- Maus --------------------------------------------------------------
    def mousePressEvent(self, e):
        if self.image is None or e.button() != Qt.MouseButton.LeftButton:
            return
        pos = e.position()
        corner = self._hit_corner(pos)
        box = self.box()
        if corner is not None:
            opposite = {"tl": "br", "tr": "bl", "bl": "tr", "br": "tl"}[corner]
            anchor = {"tl": box.topLeft(), "tr": box.topRight(), "bl": box.bottomLeft(),
                      "br": box.bottomRight()}[opposite]
            self._drag = ("resize", corner, anchor)
        else:
            if not self._to_widget(box).contains(pos):  # daneben geklickt → Rahmen dorthin
                c = self._to_image(pos)
                self._set_box(c.x() - box.width() / 2, c.y() - box.height() / 2, self.zoom)
                box = self.box()
            self._drag = ("move", self._to_image(pos), box.topLeft())
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self._drag is None:
            if self.image is None:
                return
            corner = self._hit_corner(pos)
            if corner in ("tl", "br"):
                self.setCursor(Qt.CursorShape.SizeFDiagCursor)
            elif corner in ("tr", "bl"):
                self.setCursor(Qt.CursorShape.SizeBDiagCursor)
            elif self._to_widget(self.box()).contains(pos):
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            return
        p = self._to_image(pos)
        if self._drag[0] == "move":
            _kind, start, top_left = self._drag
            self._set_box(top_left.x() + p.x() - start.x(), top_left.y() + p.y() - start.y(), self.zoom)
        else:
            _kind, corner, anchor = self._drag
            bw0, bh0 = self._base()
            # Breite aus der Mausbewegung (die größere Richtung zählt), Seitenverhältnis bleibt
            w = max(abs(p.x() - anchor.x()), abs(p.y() - anchor.y()) * (bw0 / bh0), 1.0)
            zoom = min(self.zoom_max, max(1.0, bw0 / w))
            w, h = bw0 / zoom, bh0 / zoom
            left = anchor.x() - w if corner in ("tl", "bl") else anchor.x()
            top = anchor.y() - h if corner in ("tl", "tr") else anchor.y()
            self._set_box(left, top, zoom)

    def mouseReleaseEvent(self, _e):
        self._drag = None
        self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor))
        self.update()

    def mouseDoubleClickEvent(self, _e):
        if self.image is not None:
            self.reset()

    def wheelEvent(self, e):
        if self.image is None:
            return
        delta = e.pixelDelta().y() or e.angleDelta().y() / 4
        self.zoom_by(1.0 + delta / 400)
        e.accept()

    # -- Tastatur und Befehle ------------------------------------------------
    def keyPressEvent(self, e):
        if self.image is None:
            return super().keyPressEvent(e)
        step = 0.1 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 0.02
        key = e.key()
        moves = {Qt.Key.Key_Left: (-step, 0), Qt.Key.Key_Right: (step, 0),
                 Qt.Key.Key_Up: (0, -step), Qt.Key.Key_Down: (0, step)}
        if key in moves:
            dx, dy = moves[key]
            self.fx, self.fy = _clamp(self.fx + dx), _clamp(self.fy + dy)
            self.update()
            self.changed.emit(self.fx, self.fy, self.zoom)
        elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom_by(1.1)
        elif key == Qt.Key.Key_Minus:
            self.zoom_by(1 / 1.1)
        elif key in (Qt.Key.Key_0, Qt.Key.Key_Backspace):
            self.reset()
        else:
            super().keyPressEvent(e)

    def zoom_by(self, factor: float) -> None:
        """Zoom ändern, Rahmenmitte bleibt (soweit der Spielraum es erlaubt)."""
        if self.image is None:
            return
        c = self.box().center()
        zoom = min(self.zoom_max, max(1.0, self.zoom * factor))
        bw, bh = self._box_size(zoom)
        self._set_box(c.x() - bw / 2, c.y() - bh / 2, zoom)

    def set_zoom(self, zoom: float) -> None:
        """Zoom setzen (z. B. vom Regler), Rahmenmitte bleibt."""
        if self.zoom:
            self.zoom_by(zoom / self.zoom)

    def reset(self) -> None:
        self.fx = self.fy = 0.5
        self.zoom = 1.0
        self.update()
        self.changed.emit(self.fx, self.fy, self.zoom)


def _clamp(v: float) -> float:
    return min(1.0, max(0.0, float(v)))


__all__ = ["CropFrame"]
