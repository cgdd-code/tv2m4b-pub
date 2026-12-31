"""Gestaltung der Oberfläche (seit 0.3.0): Farben, Abstände, Symbole, Stylesheet, Navigation.

Ziel ist ein modernes, nüchternes Erscheinungsbild, das sich wie eine Mac-App anfühlt
und auf allen macOS-Versionen gleich aussieht. Grundsätze:

* **Ein Ort für alle Gestaltungsentscheidungen.** Farben, Abstände und Radien stehen als
  *Tokens* in :class:`Tokens`; die Reiter verwenden nur *Rollen* („primary“, „hint“,
  „banner“ …), nie feste Farbwerte. Hell- und Dunkelmodus haben je einen Satz Tokens.
* **Klare Hierarchie der Knöpfe.** Pro Bereich höchstens eine Hauptaktion in
  Akzentfarbe (``role="primary"``, bzw. der Standardknopf eines Dialogs);
  löschende Aktionen in Rot (``role="destructive"``), alles andere zurückhaltend.
* **Symbole statt Emoji.** Emoji sehen je nach macOS-Version unterschiedlich aus und
  wirken verspielt. :func:`icon` zeichnet schlichte Liniensymbole selbst (QPainter) –
  in der Textfarbe, scharf auf Retina, automatisch passend zu Hell/Dunkel.
* **Selbst zeichnen statt nativ, wo macOS-Versionen abweichen** (vgl. Häkchen-Delegate
  in ``widgets.py``): Knöpfe, Seitenleiste und Gruppen-Kästen kommen aus dem Stylesheet
  bzw. eigenen Zeichenroutinen; Eingabefelder, Auswahllisten und Häkchen bleiben nativ.
* **Kontrast nach WCAG AA** (≥ 4,5 : 1 für Text): Das frühere ``color: gray`` für
  Hinweise lag auf hellem Fenstergrund bei etwa 3,7 : 1 und ist ersetzt.

Die Navigation (:class:`PageStack`) ersetzt die frühere Reiterleiste durch eine
Seitenleiste mit Abschnitten, Symbolen und Zählern. Sie bietet dieselben Methoden wie
``QTabWidget`` (``count``, ``widget``, ``tabText``, ``currentWidget`` …), damit der übrige
Code und die Tests unverändert damit arbeiten können.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor, QFont, QGuiApplication, QIcon, QIconEngine, QPainter, QPainterPath, QPalette, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
    QSizePolicy, QStackedWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout, QWidget,
)

# ---------------------------------------------------------------------------
# Tokens (Farben, Abstände, Radien)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Tokens:
    """Ein Satz Gestaltungswerte. Farben als ``#RRGGBB`` bzw. ``rgba(…)`` (für das Stylesheet)."""

    dark: bool
    window: str  # Fenstergrund
    surface: str  # Karten, Knöpfe, Tabellen
    surface_hover: str
    surface_pressed: str
    sidebar: str  # Grund der Seitenleiste
    border: str  # feine Linien
    border_strong: str  # Rand von Knöpfen
    text: str
    text_secondary: str  # Hinweise, Nebeninformationen (Kontrast ≥ 4,5 : 1 auf ``window``)
    success: str
    warning: str
    danger: str
    info_bg: str  # Hintergründe der Hinweis-Bänder (leicht getönt)
    warning_bg: str
    danger_bg: str
    success_bg: str


#: Abstände (Punkt) – 4er-Raster
SPACE_XS, SPACE_S, SPACE_M, SPACE_L, SPACE_XL = 4, 8, 12, 16, 24
#: Eckenradien: Bedienelemente bzw. Karten/Bänder
RADIUS_CONTROL, RADIUS_CARD = 6, 10
#: Breite der Seitenleiste
SIDEBAR_WIDTH = 196

LIGHT = Tokens(
    dark=False,
    window="#F5F5F7", surface="#FFFFFF", surface_hover="#F0F0F2", surface_pressed="#E4E4E7",
    sidebar="#ECECEF", border="#E0E0E4", border_strong="#C9C9CE",
    text="#1D1D1F", text_secondary="#5E5E66",  # 6,0 : 1 auf #F5F5F7
    success="#1A7F37", warning="#9A5B00", danger="#C4261D",
    info_bg="#EAF2FE", warning_bg="#FFF4E0", danger_bg="#FDECEA", success_bg="#E8F5EC",
)
DARK = Tokens(
    dark=True,
    window="#1E1E20", surface="#2A2A2D", surface_hover="#333337", surface_pressed="#3C3C41",
    sidebar="#252528", border="#3A3A3F", border_strong="#4A4A50",
    text="#F2F2F4", text_secondary="#A8A8B0",  # 7,4 : 1 auf #1E1E20
    success="#4CC26B", warning="#E0A33A", danger="#FF6B60",
    info_bg="#1F2D42", warning_bg="#3A2E17", danger_bg="#3D1F1D", success_bg="#1C3324",
)


def is_dark() -> bool:
    """Läuft die Oberfläche gerade im Dunkelmodus? (Fenstergrund der Palette ist dunkel)"""
    app = QGuiApplication.instance()
    if app is None:
        return False
    return QGuiApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128


def tokens() -> Tokens:
    """Aktueller Satz Tokens (hell oder dunkel)."""
    return DARK if is_dark() else LIGHT


def accent() -> QColor:
    """Akzentfarbe = Systemakzent (Systemeinstellungen → Erscheinungsbild), sonst macOS-Blau.

    Wichtig: ``ColorRole.Accent`` (seit Qt 6.6), nicht ``Highlight`` – auf dem Mac ist
    ``Highlight`` die blasse Farbe markierten Textes (z. B. #A5CDFF), zu hell für Knöpfe.
    """
    c = QGuiApplication.palette().color(QPalette.ColorGroup.Active, QPalette.ColorRole.Accent)
    # Grafit-Akzent bzw. Plattformen ohne Akzentfarbe: das klassische Blau
    if not c.isValid() or c.saturation() < 40:
        c = QColor("#0A84FF" if is_dark() else "#0071E3")
    return c


def color(name: str) -> QColor:
    """Token als ``QColor`` (z. B. ``color("text_secondary")`` für Tabellenzellen)."""
    if name == "accent":
        return accent()
    return QColor(getattr(tokens(), name))


def _rgba(c: QColor, alpha: float) -> str:
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha:.2f})"


def _shade(c: QColor, factor: int) -> str:
    """Akzent für Hover/Gedrückt etwas heller bzw. dunkler."""
    return (c.lighter(factor) if factor > 100 else c.darker(200 - factor)).name()


# ---------------------------------------------------------------------------
# Symbole (selbst gezeichnet, Linienstil 24 × 24)
# ---------------------------------------------------------------------------

def _p(*pts) -> QPainterPath:
    """Linienzug durch die Punkte ``(x, y), (x, y) …``."""
    path = QPainterPath(QPointF(*pts[0]))
    for pt in pts[1:]:
        path.lineTo(QPointF(*pt))
    return path


def _draw_search(p: QPainter):
    p.drawEllipse(QPointF(10.5, 10.5), 6.5, 6.5)
    p.drawLine(QPointF(15.5, 15.5), QPointF(20.5, 20.5))


def _draw_queue(p: QPainter):
    for y in (6.0, 12.0, 18.0):
        p.drawLine(QPointF(9, y), QPointF(20.5, y))
        p.drawPoint(QPointF(4.5, y))


def _draw_archive(p: QPainter):
    p.drawRoundedRect(QRectF(3, 4, 18, 5), 1.2, 1.2)
    p.drawPath(_p((4.5, 9), (4.5, 19), (19.5, 19), (19.5, 9)))
    p.drawLine(QPointF(10, 13), QPointF(14, 13))


def _draw_cloud(p: QPainter):
    path = QPainterPath(QPointF(7, 18.5))
    path.cubicTo(3.5, 18.5, 2.5, 13.5, 6.2, 12.2)
    path.cubicTo(6.5, 7.5, 12.5, 5.5, 15, 9.5)
    path.cubicTo(19.5, 8.5, 22.5, 13, 20, 16.5)
    path.cubicTo(19.3, 17.8, 18.3, 18.5, 17, 18.5)
    path.closeSubpath()
    p.drawPath(path)


def _draw_headphones(p: QPainter):
    path = QPainterPath(QPointF(4, 17))
    path.lineTo(4, 12.5)
    path.arcTo(QRectF(4, 4, 16, 16), 180, -180)
    path.lineTo(20, 17)
    p.drawPath(path)
    p.drawRoundedRect(QRectF(3, 14, 4, 6.5), 1.5, 1.5)
    p.drawRoundedRect(QRectF(17, 14, 4, 6.5), 1.5, 1.5)


def _draw_settings(p: QPainter):
    # Schieberegler – schlichter als ein Zahnrad und eindeutig „Einstellungen“
    for y, x in ((6.5, 15.0), (12.0, 8.0), (17.5, 13.0)):
        p.drawLine(QPointF(3.5, y), QPointF(20.5, y))
        p.save()
        p.setBrush(p.pen().color())
        p.drawEllipse(QPointF(x, y), 2.1, 2.1)
        p.restore()


def _draw_play(p: QPainter):
    p.save()
    p.setBrush(p.pen().color())
    p.drawPath(_p((7, 4.5), (19, 12), (7, 19.5), (7, 4.5)))
    p.restore()


def _draw_stop(p: QPainter):
    p.save()
    p.setBrush(p.pen().color())
    p.drawRoundedRect(QRectF(6, 6, 12, 12), 2, 2)
    p.restore()


def _arrow_head(p: QPainter, tip: QPointF, angle_deg: float, size: float = 3.6):
    """Pfeilspitze an ``tip``, Richtung ``angle_deg`` (0° = rechts, im Uhrzeigersinn)."""
    a = math.radians(angle_deg)
    for d in (150, -150):
        b = a + math.radians(d)
        p.drawLine(tip, QPointF(tip.x() + size * math.cos(b), tip.y() + size * math.sin(b)))


def _draw_retry(p: QPainter):
    p.drawArc(QRectF(4.5, 4.5, 15, 15), 100 * 16, 290 * 16)
    _arrow_head(p, QPointF(10.7, 4.6), 200)


def _draw_undo(p: QPainter):
    path = QPainterPath(QPointF(5, 9.5))
    path.lineTo(14.5, 9.5)
    path.cubicTo(18, 9.5, 20, 11.8, 20, 14.3)
    path.cubicTo(20, 16.8, 18, 19, 14.5, 19)
    path.lineTo(10, 19)
    p.drawPath(path)
    _arrow_head(p, QPointF(5, 9.5), 180, 4.2)


def _draw_upload(p: QPainter):
    p.drawLine(QPointF(12, 15), QPointF(12, 4))
    _arrow_head(p, QPointF(12, 4), -90, 5)
    p.drawPath(_p((4.5, 14), (4.5, 19.5), (19.5, 19.5), (19.5, 14)))


def _draw_sync(p: QPainter):
    p.drawArc(QRectF(4.5, 4.5, 15, 15), 20 * 16, 140 * 16)
    p.drawArc(QRectF(4.5, 4.5, 15, 15), 200 * 16, 140 * 16)
    _arrow_head(p, QPointF(19.1, 9.4), 105, 3.4)
    _arrow_head(p, QPointF(4.9, 14.6), -75, 3.4)


def _draw_folder(p: QPainter):
    p.drawPath(_p((3.5, 18.5), (3.5, 6), (9.5, 6), (11.5, 8.5), (20.5, 8.5), (20.5, 18.5), (3.5, 18.5)))


def _draw_plus(p: QPainter):
    p.drawLine(QPointF(12, 5), QPointF(12, 19))
    p.drawLine(QPointF(5, 12), QPointF(19, 12))


def _draw_trash(p: QPainter):
    p.drawLine(QPointF(4, 6.5), QPointF(20, 6.5))
    p.drawPath(_p((9.5, 6.5), (9.5, 4), (14.5, 4), (14.5, 6.5)))
    p.drawPath(_p((6, 6.5), (7, 20), (17, 20), (18, 6.5)))
    p.drawLine(QPointF(10.2, 10.5), QPointF(10.4, 16))
    p.drawLine(QPointF(13.8, 10.5), QPointF(13.6, 16))


def _draw_merge(p: QPainter):
    p.drawPath(_p((5, 4.5), (5, 9), (12, 13.5), (19, 9), (19, 4.5)))
    p.drawLine(QPointF(12, 13.5), QPointF(12, 20))
    _arrow_head(p, QPointF(12, 20), 90, 3.6)


def _draw_series(p: QPainter):
    for x in (4.0, 10.0, 16.0):
        p.drawRoundedRect(QRectF(x, 6, 4.5, 12), 1, 1)


def _draw_pencil(p: QPainter):
    p.drawPath(_p((5, 19), (5.5, 15.5), (15.5, 5.5), (18.5, 8.5), (8.5, 18.5), (5, 19)))
    p.drawLine(QPointF(13.5, 7.5), QPointF(16.5, 10.5))


def _draw_image(p: QPainter):
    p.drawRoundedRect(QRectF(3.5, 5, 17, 14), 2, 2)
    p.drawPath(_p((3.5, 16), (9, 11), (13.5, 15.5), (16, 13), (20.5, 17)))
    p.drawEllipse(QPointF(15.5, 9), 1.4, 1.4)


def _draw_reveal(p: QPainter):
    _draw_folder(p)
    p.drawLine(QPointF(10, 13.5), QPointF(14.5, 13.5))
    _arrow_head(p, QPointF(15, 13.5), 0, 2.6)


def _draw_refresh(p: QPainter):
    p.drawArc(QRectF(4.5, 4.5, 15, 15), 60 * 16, 300 * 16)
    _arrow_head(p, QPointF(15.8, 5.6), -30, 3.6)


def _draw_broom(p: QPainter):
    p.drawLine(QPointF(19, 4), QPointF(12, 12))
    p.drawPath(_p((9.5, 10.5), (13.5, 14.5), (11, 20), (4, 13), (9.5, 10.5)))
    p.drawLine(QPointF(7.5, 16.5), QPointF(9.5, 14.5))


def _draw_link(p: QPainter):
    p.drawRoundedRect(QRectF(3, 8.5, 10, 7), 3.5, 3.5)
    p.drawRoundedRect(QRectF(11, 8.5, 10, 7), 3.5, 3.5)


def _draw_login(p: QPainter):
    p.drawPath(_p((13, 4), (19.5, 4), (19.5, 20), (13, 20)))
    p.drawLine(QPointF(4, 12), QPointF(14.5, 12))
    _arrow_head(p, QPointF(14.5, 12), 0, 4)


def _draw_user(p: QPainter):
    p.drawEllipse(QPointF(12, 8), 3.8, 3.8)
    path = QPainterPath(QPointF(4.5, 20))
    path.cubicTo(4.5, 15, 8, 13.5, 12, 13.5)
    path.cubicTo(16, 13.5, 19.5, 15, 19.5, 20)
    p.drawPath(path)


def _draw_info(p: QPainter):
    p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
    p.drawLine(QPointF(12, 11), QPointF(12, 16.5))
    p.drawPoint(QPointF(12, 7.8))


def _draw_warning(p: QPainter):
    p.drawPath(_p((12, 3.8), (21, 19.5), (3, 19.5), (12, 3.8)))
    p.drawLine(QPointF(12, 9.5), QPointF(12, 13.8))
    p.drawPoint(QPointF(12, 16.6))


def _draw_error(p: QPainter):
    p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
    p.drawLine(QPointF(9, 9), QPointF(15, 15))
    p.drawLine(QPointF(15, 9), QPointF(9, 15))


def _draw_check(p: QPainter):
    p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
    p.drawPath(_p((8, 12.3), (10.8, 15), (16, 9.3)))


def _draw_book(p: QPainter):
    p.drawPath(_p((12, 6.5), (12, 19.5)))
    path = QPainterPath(QPointF(12, 6.5))
    path.cubicTo(9.5, 4.8, 6, 4.8, 3.5, 5.5)
    path.lineTo(3.5, 18.2)
    path.cubicTo(6, 17.5, 9.5, 17.6, 12, 19.5)
    path.cubicTo(14.5, 17.6, 18, 17.5, 20.5, 18.2)
    path.lineTo(20.5, 5.5)
    path.cubicTo(18, 4.8, 14.5, 4.8, 12, 6.5)
    p.drawPath(path)


def _draw_test(p: QPainter):
    # „Verbindung prüfen“: Puls-Linie
    p.drawPath(_p((3, 12.5), (7.5, 12.5), (10, 6), (14, 18.5), (16.5, 12.5), (21, 12.5)))


def _draw_save(p: QPainter):
    p.drawPath(_p((5, 4), (16.5, 4), (20, 7.5), (20, 20), (4, 20), (4, 4), (5, 4)))
    p.drawRect(QRectF(8, 4, 7, 4.5))
    p.drawRoundedRect(QRectF(7.5, 13, 9, 7), 1, 1)


_ICONS: dict[str, Callable[[QPainter], None]] = {
    "search": _draw_search, "queue": _draw_queue, "archive": _draw_archive, "cloud": _draw_cloud,
    "headphones": _draw_headphones, "settings": _draw_settings, "play": _draw_play, "stop": _draw_stop,
    "retry": _draw_retry, "undo": _draw_undo, "upload": _draw_upload, "sync": _draw_sync,
    "folder": _draw_folder, "plus": _draw_plus, "trash": _draw_trash, "merge": _draw_merge,
    "series": _draw_series, "pencil": _draw_pencil, "image": _draw_image, "reveal": _draw_reveal,
    "refresh": _draw_refresh, "broom": _draw_broom, "link": _draw_link, "login": _draw_login,
    "user": _draw_user, "info": _draw_info, "warning": _draw_warning, "error": _draw_error,
    "check": _draw_check, "book": _draw_book, "test": _draw_test, "save": _draw_save,
}

#: Namen aller verfügbaren Symbole (für Tests und Doku)
ICON_NAMES = tuple(_ICONS)


def paint_icon(painter: QPainter, rect: QRectF, name: str, col: QColor, stroke: float = 1.8) -> None:
    """Symbol ``name`` in ``rect`` (quadratisch) mit Farbe ``col`` zeichnen."""
    draw = _ICONS[name]
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    side = min(rect.width(), rect.height())
    painter.translate(rect.center().x() - side / 2, rect.center().y() - side / 2)
    painter.scale(side / 24.0, side / 24.0)
    pen = QPen(col, stroke)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    draw(painter)
    painter.restore()


class _IconEngine(QIconEngine):
    """Zeichnet ein Symbol erst beim Anzeigen – in der dann gültigen Farbe.

    Dadurch passen Symbole sofort zum Hell-/Dunkelmodus und zum Zustand: gedimmt bei
    gesperrten Knöpfen, Auswahl-Textfarbe in markierten Listenzeilen. ``role`` wählt die
    Grundfarbe: ``"text"`` (Normalfall), ``"on_accent"`` (weiß, für Akzentknöpfe) oder ein
    Token-Name wie ``"danger"``.
    """

    def __init__(self, name: str, role: str = "text"):
        super().__init__()
        self.name = name
        self.role = role

    def _color(self, mode: QIcon.Mode) -> QColor:
        t = tokens()
        if mode == QIcon.Mode.Selected:
            return QGuiApplication.palette().color(QPalette.ColorRole.HighlightedText)
        if self.role == "on_accent":
            c = QColor("#FFFFFF")
        elif self.role == "accent":
            c = accent()
        elif self.role == "text":
            c = QColor(t.text)
        else:
            c = QColor(getattr(t, self.role))
        if mode == QIcon.Mode.Disabled:
            c.setAlphaF(0.35)
        return c

    def paint(self, painter: QPainter, rect: QRect, mode: QIcon.Mode, state: QIcon.State) -> None:
        paint_icon(painter, QRectF(rect), self.name, self._color(mode))

    def pixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QPixmap:
        # Mit Geräte-Pixelverhältnis 2 zeichnen → scharf auf Retina-Bildschirmen
        ratio = 2.0
        pm = QPixmap(size * ratio)
        pm.setDevicePixelRatio(ratio)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        self.paint(painter, QRect(0, 0, size.width(), size.height()), mode, state)
        painter.end()
        return pm

    def scaledPixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State, scale: float) -> QPixmap:
        pm = QPixmap(size * scale)
        pm.setDevicePixelRatio(scale)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        self.paint(painter, QRect(0, 0, size.width(), size.height()), mode, state)
        painter.end()
        return pm

    def clone(self) -> QIconEngine:
        return _IconEngine(self.name, self.role)

    def key(self) -> str:
        return "tv2m4b-symbol"


def icon(name: str, role: str = "text") -> QIcon:
    """Symbol als ``QIcon`` (für Knöpfe, Menüs, Listen). ``role`` siehe :class:`_IconEngine`."""
    if name not in _ICONS:
        raise KeyError(f"Unbekanntes Symbol: {name}")
    return QIcon(_IconEngine(name, role))


# ---------------------------------------------------------------------------
# Rollen für Widgets
# ---------------------------------------------------------------------------


def set_role(widget: QWidget, role: str, **props) -> QWidget:
    """Gestaltungsrolle setzen (``role`` und weitere Eigenschaften) und Stil neu anwenden.

    Das Stylesheet wählt über diese dynamischen Eigenschaften, z. B.
    ``QPushButton[role="primary"]`` oder ``QLabel[role="banner"][tone="danger"]``.
    """
    widget.setProperty("role", role)
    for k, v in props.items():
        widget.setProperty(k, v)
    repolish(widget)
    return widget


def repolish(widget: QWidget) -> None:
    """Stylesheet nach geänderter Eigenschaft neu auswerten."""
    st = widget.style()
    st.unpolish(widget)
    st.polish(widget)
    widget.update()


def primary(button: QPushButton, icon_name: str | None = None) -> QPushButton:
    """Hauptaktion eines Bereichs (Akzentfarbe, weißes Symbol)."""
    if icon_name:
        button.setIcon(icon(icon_name, "on_accent"))
    return set_role(button, "primary")


def only_primary_default(dialog: QWidget) -> None:
    """In Dialogen nur die Hauptaktion zum Standardknopf machen.

    Qt macht in Dialogen jeden fokussierten Knopf vorübergehend zum Standardknopf
    („autoDefault“). Weil das Stylesheet Standardknöpfe blau zeichnet, wurde sonst z. B.
    „Wählen …“ beim Durchklicken blau. Hier behalten nur Knöpfe mit ``role="primary"``
    diese Eigenschaft (Eingabetaste löst dann die Hauptaktion aus).
    """
    for b in dialog.findChildren(QPushButton):
        is_primary = b.property("role") == "primary"
        b.setAutoDefault(is_primary)
        if is_primary:
            b.setDefault(True)


def destructive(button: QPushButton, icon_name: str | None = None) -> QPushButton:
    """Löschende/entfernende Aktion (rote Schrift)."""
    if icon_name:
        button.setIcon(icon(icon_name, "danger"))
    return set_role(button, "destructive")


def with_icon(button, icon_name: str):
    """Knopf (oder ``QAction``) mit Symbol in Textfarbe versehen."""
    button.setIcon(icon(icon_name))
    return button


def hint(label: QLabel) -> QLabel:
    """Hinweis- bzw. Nebentext (zweite Textfarbe, ausreichend Kontrast)."""
    return set_role(label, "hint")


def hint_label(text: str, wrap: bool = True) -> QLabel:
    """Neues Hinweis-Label."""
    lbl = QLabel(text)
    lbl.setWordWrap(wrap)
    if wrap:
        lbl.setMinimumWidth(1)
    return hint(lbl)


def banner(label: QLabel, tone: str = "info") -> QLabel:
    """Getöntes Hinweis-Band (``tone``: info, warning, danger, success)."""
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.RichText)
    return set_role(label, "banner", tone=tone)


def set_tone(label: QLabel, tone: str) -> None:
    """Ton eines Bandes ändern (z. B. von Hinweis zu Warnung)."""
    label.setProperty("tone", tone)
    repolish(label)


#: Kennzeichen für Zustandsmeldungen – Form *und* Farbe, damit sie ohne Farbsehen lesbar bleiben
_STATUS_GLYPHS = {"ok": ("✓", "success"), "error": ("✕", "danger"), "warning": ("!", "warning"),
                  "info": ("i", "text_secondary"), "tip": ("→", "text_secondary")}


def status_html(kind: str, text: str) -> str:
    """Zustandstext mit farbigem Kennzeichen (HTML), z. B. ``status_html("ok", "erreichbar")``."""
    glyph, tok = _STATUS_GLYPHS[kind]
    return f"<span style='color:{getattr(tokens(), tok)}; font-weight:600;'>{glyph}</span>&nbsp;{text}"


def colored_html(tone: str, text: str) -> str:
    """Text in einer Token-Farbe (HTML), z. B. Warnungen in Formularen."""
    return f"<span style='color:{getattr(tokens(), tone)};'>{text}</span>"


# ---------------------------------------------------------------------------
# Stylesheet
# ---------------------------------------------------------------------------


def stylesheet(t: Tokens | None = None) -> str:
    """Programmweites Stylesheet aus den Tokens (hell bzw. dunkel)."""
    t = t or tokens()
    acc = accent()
    acc_hover = _shade(acc, 112 if not t.dark else 118)
    acc_pressed = _shade(acc, 88)
    focus = _rgba(acc, 0.55)
    return f"""
/* --- Knöpfe -------------------------------------------------------------- */
QPushButton {{
    background: {t.surface};
    color: {t.text};
    border: 1px solid {t.border_strong};
    border-radius: {RADIUS_CONTROL}px;
    padding: 5px 14px;
    min-height: 18px;
}}
QPushButton:hover {{ background: {t.surface_hover}; }}
QPushButton:pressed {{ background: {t.surface_pressed}; }}
QPushButton:focus {{ border: 2px solid {focus}; padding: 4px 13px; }}
QPushButton:disabled {{ color: {_rgba(QColor(t.text), 0.35)}; border-color: {t.border};
    background: {_rgba(QColor(t.surface), 0.6)}; }}
QPushButton:flat {{ background: transparent; border: none; color: {acc.name()}; padding: 5px 6px; }}
QPushButton:flat:hover {{ color: {acc_hover}; }}
QPushButton:flat:focus {{ border: none; padding: 5px 6px; text-decoration: underline; }}
QPushButton[role="primary"], QPushButton:default {{
    background: {acc.name()};
    color: #FFFFFF;
    border: 1px solid {acc_pressed};
    font-weight: 600;
}}
QPushButton[role="primary"]:hover, QPushButton:default:hover {{ background: {acc_hover}; }}
QPushButton[role="primary"]:pressed, QPushButton:default:pressed {{ background: {acc_pressed}; }}
QPushButton[role="primary"]:focus, QPushButton:default:focus {{
    border: 2px solid {_rgba(acc, 0.45) if not t.dark else '#FFFFFF'}; padding: 4px 13px; }}
QPushButton[role="primary"]:disabled, QPushButton:default:disabled {{
    /* gesperrt wie jeder andere Knopf – blasses Blau mit weißer Schrift wäre unlesbar */
    background: {_rgba(QColor(t.surface), 0.6)}; color: {_rgba(QColor(t.text), 0.35)};
    border: 1px solid {t.border}; font-weight: 600; }}
QPushButton[role="destructive"] {{ color: {t.danger}; }}
QPushButton[role="destructive"]:disabled {{ color: {_rgba(QColor(t.danger), 0.4)}; }}

/* --- Texte ---------------------------------------------------------------- */
QLabel[role="hint"] {{ color: {t.text_secondary}; }}
QLabel[role="pageTitle"] {{ font-size: 20px; font-weight: 600; color: {t.text}; }}
QLabel[role="pageSubtitle"] {{ color: {t.text_secondary}; }}
QLabel[role="count"] {{ color: {t.text_secondary}; }}
QLabel[role="emptyTitle"] {{ font-size: 15px; font-weight: 600; color: {t.text}; background: transparent; }}
QLabel[role="emptyText"] {{ color: {t.text_secondary}; background: transparent; }}
QLabel[role="banner"] {{
    border-radius: {RADIUS_CONTROL + 2}px; padding: 8px 12px; color: {t.text};
    background: {t.info_bg}; border: 1px solid {_rgba(acc, 0.25)};
}}
QLabel[role="banner"][tone="warning"] {{ background: {t.warning_bg}; border-color: {_rgba(QColor(t.warning), 0.35)}; }}
QLabel[role="banner"][tone="danger"] {{ background: {t.danger_bg}; border-color: {_rgba(QColor(t.danger), 0.4)}; }}
QLabel[role="banner"][tone="success"] {{ background: {t.success_bg}; border-color: {_rgba(QColor(t.success), 0.35)}; }}
QLabel[role="banner"][tone="quiet"] {{ background: transparent; border-color: transparent; padding: 2px 0px;
    color: {t.text_secondary}; }}

/* --- Gruppen als Karten ----------------------------------------------------- */
QGroupBox {{
    background: {t.surface};
    border: 1px solid {t.border};
    border-radius: {RADIUS_CARD}px;
    margin-top: 1.5em;           /* Platz für den Titel über der Karte */
    padding: 4px 0px 0px 0px;
    font-weight: 600;            /* gilt nur für den Titel – Kinder setzen unten zurück */
}}
QGroupBox > QWidget, QGroupBox QLabel, QGroupBox QCheckBox, QGroupBox QPushButton,
QGroupBox QLineEdit, QGroupBox QComboBox, QGroupBox QAbstractSpinBox {{ font-weight: 400; }}
QGroupBox QPushButton[role="primary"], QGroupBox QPushButton:default {{ font-weight: 600; }}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 2px;
    padding: 0px 0px 0px 0px;
    color: {t.text};
}}

/* --- Seitenleiste ---------------------------------------------------------- */
QListWidget#Sidebar {{
    background: {t.sidebar};
    border: none;
    border-right: 1px solid {t.border};
    outline: none;
    padding: 8px 8px;
}}
QWidget#PageHeader {{ background: transparent; }}
QFrame#HeaderRule {{ background: {t.border}; max-height: 1px; min-height: 1px; border: none; }}

/* --- Statuszeile ----------------------------------------------------------- */
QStatusBar {{ color: {t.text_secondary}; border-top: 1px solid {t.border}; }}
QStatusBar::item {{ border: none; }}

/* --- Fortschrittsbalken: schlank, Akzentfarbe -------------------------------- */
QProgressBar {{
    border: 1px solid {t.border}; border-radius: 4px; background: {t.surface};
    text-align: center; color: {t.text}; min-height: 14px; max-height: 16px;
}}
QProgressBar::chunk {{ background: {_rgba(acc, 0.85)}; border-radius: 3px; }}
"""


class _ThemeWatcher(QObject):
    """Stylesheet neu setzen, wenn macOS zwischen Hell und Dunkel umschaltet."""

    def __init__(self, app: QApplication):
        super().__init__(app)
        self._app = app
        self._dark = is_dark()
        hints = QGuiApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(lambda *_: self.reapply())
        app.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        if obj is self._app and event.type() == QEvent.Type.ApplicationPaletteChange:
            self.reapply()
        return False

    def reapply(self) -> None:
        dark = is_dark()
        if dark != self._dark:
            self._dark = dark
            self._app.setStyleSheet(stylesheet())


def apply_theme(app: QApplication) -> None:
    """Gestaltung für das ganze Programm einschalten (einmal nach dem Erzeugen der ``QApplication``)."""
    app.setStyleSheet(stylesheet())
    if not hasattr(app, "_tv2m4b_theme"):
        app._tv2m4b_theme = _ThemeWatcher(app)  # am Leben halten


def tighten(root: QWidget) -> None:
    """Innenabstände der Karten (Gruppen-Kästen) vereinheitlichen.

    Der macOS-Stil gibt Layouts in Gruppen-Kästen sehr große Ränder (~20 Punkt) und
    Formularzeilen viel Abstand; zusammen mit den Karten des Stylesheets wirkte das
    luftig und kostete Höhe, die der Tabelle fehlte (13″-MacBook).
    """
    from PySide6.QtWidgets import QFormLayout, QGroupBox

    for box in [root] + root.findChildren(QGroupBox):
        if not isinstance(box, QGroupBox) or box.layout() is None:
            continue
        lay = box.layout()
        lay.setContentsMargins(SPACE_M, SPACE_S, SPACE_M, SPACE_M)
        if isinstance(lay, QFormLayout):
            lay.setVerticalSpacing(SPACE_S)
            lay.setHorizontalSpacing(SPACE_M)


# ---------------------------------------------------------------------------
# Leerzustände für Listen und Tabellen
# ---------------------------------------------------------------------------


class EmptyState(QWidget):
    """Freundlicher Hinweis mitten in einer leeren Liste („Noch keine …“ + was zu tun ist).

    Wird als Kind des Viewports angelegt und blendet sich selbst ein bzw. aus, sobald das
    Modell Zeilen bekommt oder verliert. Mausklicks gehen durch (Kontextmenü bleibt nutzbar).
    Ist die Liste zu niedrig für alles, wird der Hinweis kompakter statt abgeschnitten (``_fit``).
    """

    TEXT_WIDTH = 460  # angenehme Zeilenlänge, solange genug Höhe da ist

    def __init__(self, view: QAbstractItemView, icon_name: str, title: str, text: str = ""):
        super().__init__(view.viewport())
        self.view = view
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay = QVBoxLayout(self)
        lay.setSpacing(SPACE_S)
        lay.setSizeConstraint(QVBoxLayout.SizeConstraint.SetNoConstraint)  # nie größer als die Liste
        self._icon_name = icon_name
        self.icon_label = QLabel()
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title = set_role(QLabel(title), "emptyTitle")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text = set_role(QLabel(text), "emptyText")
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text.setWordWrap(True)
        self.text.setVisible(bool(text))
        lay.addStretch(1)
        for w in (self.icon_label, self.title):
            lay.addWidget(w)
        row = QHBoxLayout()  # hält den Text bei begrenzter Breite in der Mitte
        row.addStretch(1)
        row.addWidget(self.text)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(1)
        self._update_icon()
        view.viewport().installEventFilter(self)
        self.attach(view.model())

    def attach(self, model) -> None:
        """Modell beobachten (nach ``setModel`` erneut aufrufen)."""
        if model is None:
            return
        for sig in (model.rowsInserted, model.rowsRemoved, model.modelReset, model.layoutChanged):
            sig.connect(self.sync)
        self.sync()

    def set_text(self, title: str, text: str = "") -> None:
        self.title.setText(title)
        self.text.setText(text)
        self._fit()

    def _fit(self) -> None:
        """Hinweis an die Höhe der Liste anpassen: erst breiterer Text, dann ohne Symbol, zuletzt nur der Titel."""
        m = self.layout().contentsMargins()
        width = max(1, self.width() - m.left() - m.right())
        gap = self.layout().spacing()
        room = self.height() - m.top() - m.bottom() - 2 * gap  # Abstand auch zu den Dehnflächen oben/unten
        head = self.title.sizeHint().height()
        text = bool(self.text.text())
        for symbol, limit in ((True, min(self.TEXT_WIDTH, width)), (True, width), (False, width)):
            need = head + (self.icon_label.sizeHint().height() + gap if symbol else 0)
            need += self.text.heightForWidth(limit) + gap if text else 0
            if need <= room:
                break
        else:
            text = False
        self.icon_label.setVisible(symbol)
        self.text.setVisible(text)
        self.text.setFixedWidth(limit)

    def _update_icon(self) -> None:
        pm = icon(self._icon_name, "text_secondary").pixmap(QSize(40, 40))
        self.icon_label.setPixmap(pm)

    def sync(self, *_) -> None:
        model = self.view.model()
        empty = model is None or model.rowCount() == 0
        self.setVisible(empty)
        if empty:
            self.setGeometry(self.view.viewport().rect())
            self._fit()
            self.raise_()

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.Resize:
            self.setGeometry(self.view.viewport().rect())
            self._fit()
        return False

    def changeEvent(self, event) -> None:
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._update_icon()
        super().changeEvent(event)


# ---------------------------------------------------------------------------
# Seitenkopf
# ---------------------------------------------------------------------------


class PageHeader(QWidget):
    """Kopf einer Seite: Titel und ein Satz, wofür die Seite da ist."""

    def __init__(self, title: str, subtitle: str = ""):
        super().__init__()
        self.setObjectName("PageHeader")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(SPACE_XL, SPACE_L, SPACE_XL, SPACE_M)
        lay.setSpacing(2)
        self.title = set_role(QLabel(title), "pageTitle")
        self.subtitle = set_role(QLabel(subtitle), "pageSubtitle")
        self.subtitle.setMinimumWidth(1)
        self.subtitle.setVisible(bool(subtitle))
        lay.addWidget(self.title)
        lay.addWidget(self.subtitle)


# ---------------------------------------------------------------------------
# Navigation: Seitenleiste + Seitenstapel
# ---------------------------------------------------------------------------

_KEY_ROLE = Qt.ItemDataRole.UserRole + 1  # Seitenindex (None = Abschnittsüberschrift)
_ICON_ROLE = Qt.ItemDataRole.UserRole + 2
_BADGE_ROLE = Qt.ItemDataRole.UserRole + 3
_BADGE_TONE_ROLE = Qt.ItemDataRole.UserRole + 4


class SidebarDelegate(QStyledItemDelegate):
    """Zeichnet die Einträge der Seitenleiste selbst (Symbol, Text, Zähler, Auswahl).

    Selbst gezeichnet, damit die Leiste auf allen macOS-Versionen gleich aussieht und
    der Zähler (z. B. offene Einträge der Warteliste) als „Pille“ rechts erscheint.
    """

    ROW_H, HEADER_H = 32, 30

    def sizeHint(self, option, index) -> QSize:
        header = index.data(_KEY_ROLE) is None
        return QSize(option.rect.width(), self.HEADER_H if header else self.ROW_H)

    def paint(self, painter: QPainter, option, index) -> None:
        t = tokens()
        r = QRectF(option.rect)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        text = index.data(Qt.ItemDataRole.DisplayRole) or ""
        if index.data(_KEY_ROLE) is None:  # Abschnittsüberschrift
            f = QFont(option.font)
            f.setPointSizeF(max(9.0, f.pointSizeF() * 0.85))
            f.setWeight(QFont.Weight.DemiBold)
            painter.setFont(f)
            painter.setPen(QColor(t.text_secondary))
            painter.drawText(r.adjusted(10, 0, -6, -4), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
                             text)
            painter.restore()
            return
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        active = bool(option.state & QStyle.StateFlag.State_Active)
        acc = accent()
        box = r.adjusted(0, 2, 0, -2)
        if selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(acc if active else QColor(t.surface_pressed))
            painter.drawRoundedRect(box, RADIUS_CONTROL, RADIUS_CONTROL)
        elif hover:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.surface_hover if not t.dark else t.surface))
            painter.drawRoundedRect(box, RADIUS_CONTROL, RADIUS_CONTROL)
        fg = QColor("#FFFFFF") if (selected and active) else QColor(t.text)
        icon_name = index.data(_ICON_ROLE)
        x = box.left() + 10
        if icon_name:
            ic_col = fg if (selected and active) else acc
            paint_icon(painter, QRectF(x, box.center().y() - 9, 18, 18), icon_name, ic_col, 1.7)
            x += 28
        badge = index.data(_BADGE_ROLE) or ""
        badge_w = 0.0
        if badge:
            bf = QFont(option.font)
            bf.setPointSizeF(max(9.0, bf.pointSizeF() * 0.85))
            bf.setWeight(QFont.Weight.DemiBold)
            painter.setFont(bf)
            from PySide6.QtGui import QFontMetricsF

            fm = QFontMetricsF(bf)
            badge_w = max(20.0, fm.horizontalAdvance(badge) + 12)
            pill = QRectF(box.right() - 8 - badge_w, box.center().y() - 9, badge_w, 18)
            tone = index.data(_BADGE_TONE_ROLE) or "neutral"
            if selected and active:
                bg, col = QColor(255, 255, 255, 60), QColor("#FFFFFF")
            elif tone == "danger":
                bg, col = QColor(t.danger), QColor("#FFFFFF")
            else:
                bg, col = QColor(t.border_strong if not t.dark else t.border_strong), QColor(t.text)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(pill, 9, 9)
            painter.setPen(col)
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, badge)
        f = QFont(option.font)
        if selected:
            f.setWeight(QFont.Weight.DemiBold)
        painter.setFont(f)
        painter.setPen(fg)
        text_rect = QRectF(x, box.top(), box.right() - x - (badge_w + 14 if badge else 8), box.height())
        elided = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(text_rect.width()))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)
        painter.restore()


class PageStack(QWidget):
    """Seitenleiste links, Seiten rechts – mit derselben Schnittstelle wie ``QTabWidget``.

    ``addTab(seite, titel, …)`` legt einen Eintrag in der Seitenleiste an und setzt die
    Seite mit Seitenkopf (Titel + Erklärung) in den Stapel. ``widget(i)`` liefert die
    Seite selbst (ohne Kopf), damit ``currentWidget() is archive_tab`` usw. weiter gilt.
    ⌘1 … ⌘9 springen zur jeweiligen Seite.
    """

    currentChanged = Signal(int)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._pages: list[QWidget] = []
        self._titles: list[str] = []
        self._rows: list[int] = []  # Seitenindex → Zeile in der Liste
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.sidebar = QListWidget()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(SIDEBAR_WIDTH)
        self.sidebar.setItemDelegate(SidebarDelegate(self.sidebar))
        self.sidebar.setMouseTracking(True)
        self.sidebar.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sidebar.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.sidebar.setAccessibleName("Navigation")
        self.sidebar.currentRowChanged.connect(self._row_changed)
        self.stack = QStackedWidget()
        lay.addWidget(self.sidebar)
        lay.addWidget(self.stack, 1)

    # -- Aufbau ------------------------------------------------------------
    def addSection(self, title: str) -> None:
        """Abschnittsüberschrift in der Seitenleiste (nicht anwählbar)."""
        item = QListWidgetItem(title.upper() if len(title) < 20 else title)
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        item.setData(_KEY_ROLE, None)
        self.sidebar.addItem(item)

    def addTab(self, page: QWidget, title: str, icon_name: str = "", subtitle: str = "") -> int:
        idx = len(self._pages)
        item = QListWidgetItem(title)
        item.setData(_KEY_ROLE, idx)
        item.setData(_ICON_ROLE, icon_name)
        item.setToolTip(subtitle)
        self.sidebar.addItem(item)
        self._rows.append(self.sidebar.count() - 1)
        container = QWidget()
        v = QVBoxLayout(container)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(PageHeader(title, subtitle))
        body = QWidget()
        b = QVBoxLayout(body)
        b.setContentsMargins(SPACE_L, 0, SPACE_L, SPACE_S)
        b.addWidget(page)
        v.addWidget(body, 1)
        tighten(page)
        self.stack.addWidget(container)
        self._pages.append(page)
        self._titles.append(title)
        if idx == 0:
            self.setCurrentIndex(0)
        return idx

    # -- QTabWidget-kompatible Abfragen --------------------------------------
    def count(self) -> int:
        return len(self._pages)

    def widget(self, i: int) -> QWidget | None:
        return self._pages[i] if 0 <= i < len(self._pages) else None

    def tabText(self, i: int) -> str:
        return self._titles[i]

    def indexOf(self, page: QWidget) -> int:
        return self._pages.index(page) if page in self._pages else -1

    def currentIndex(self) -> int:
        return self.stack.currentIndex()

    def currentWidget(self) -> QWidget | None:
        return self.widget(self.currentIndex())

    def setCurrentIndex(self, i: int) -> None:
        if 0 <= i < len(self._pages):
            self.sidebar.setCurrentRow(self._rows[i])

    def setCurrentWidget(self, page: QWidget) -> None:
        self.setCurrentIndex(self.indexOf(page))

    def set_badge(self, page: QWidget, text: str, tone: str = "neutral", tip: str = "") -> None:
        """Zähler rechts neben dem Seitennamen (leer = keiner); ``tone="danger"`` für Fehler.

        ``tip`` erklärt den Zähler (Tooltip und Bildschirmleser) – eine Zahl allein ist mehrdeutig.
        """
        i = self.indexOf(page)
        if i < 0:
            return
        item = self.sidebar.item(self._rows[i])
        item.setData(_BADGE_ROLE, text)
        item.setData(_BADGE_TONE_ROLE, tone)
        item.setData(Qt.ItemDataRole.AccessibleTextRole, self._titles[i] + (f", {tip or text}" if text else ""))
        subtitle = self.stack.widget(i).findChild(PageHeader).subtitle.text()
        item.setToolTip(subtitle + (f"\n{tip}" if text and tip else ""))

    def badge(self, page: QWidget) -> str:
        i = self.indexOf(page)
        return (self.sidebar.item(self._rows[i]).data(_BADGE_ROLE) or "") if i >= 0 else ""

    def _row_changed(self, row: int) -> None:
        item = self.sidebar.item(row)
        idx = item.data(_KEY_ROLE) if item is not None else None
        if idx is None:
            return
        if self.stack.currentIndex() != idx:
            self.stack.setCurrentIndex(idx)
            self.currentChanged.emit(idx)
