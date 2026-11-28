"""Hilfe für Überlappungstests (seit 0.3.1): Überdecken sich Bedienelemente?

``overlaps(root)`` geht durch alle sichtbaren Widgets mit Layout und prüft, ob sich zwei
vom Layout verwaltete, sichtbare Geschwister-Widgets überschneiden. Das passiert, wenn
Qt ein Layout stauchen muss, weil weniger Platz da ist als die Mindestgröße verlangt –
so rutschte im Cover-Editor ein Regler ins Bild (0.3.0). Bewusst übereinanderliegende
Seiten (``QStackedLayout``: Reiter, Seitenstapel) zählen nicht.
"""

from __future__ import annotations

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QLayout, QStackedLayout, QWidget


def _managed(layout: QLayout) -> list[QWidget]:
    """Alle Widgets, die ``layout`` (einschließlich Unterlayouts) verwaltet."""
    out = []
    for i in range(layout.count()):
        item = layout.itemAt(i)
        if item.widget() is not None:
            out.append(item.widget())
        elif item.layout() is not None:
            out += _managed(item.layout())
    return out


def overlaps(root: QWidget, tolerance: int = 0) -> list[str]:
    """Beschreibungen aller Überlappungen unterhalb von ``root`` (leer = alles in Ordnung)."""
    found = []
    for w in [root] + root.findChildren(QWidget):
        lay = w.layout()
        if lay is None or not w.isVisible() or isinstance(lay, QStackedLayout):
            continue
        kids = [k for k in _managed(lay) if k.isVisible() and k.parentWidget() is w]
        for i, a in enumerate(kids):
            for b in kids[i + 1:]:
                r: QRect = a.geometry().intersected(b.geometry())
                if r.width() > tolerance and r.height() > tolerance:
                    found.append(f"{type(w).__name__}: {_name(a)} {a.geometry()} ∩ {_name(b)} {b.geometry()}")
    return found


def _name(w: QWidget) -> str:
    text = getattr(w, "text", None)
    label = text() if callable(text) else ""
    return f"{type(w).__name__}" + (f"({label[:30]!r})" if label else "")
