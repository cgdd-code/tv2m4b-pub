"""Sicheres Löschen von Ordnern (seit 0.3.3).

Anlass (Veröffentlichungs-Check, Kriterium A1): Ordnernamen wie die Cover-Kennung
(``cover_cache_id`` aus den Metadaten einer M4B-Datei) oder Gruppen-Kennungen aus der
gespeicherten Warteliste (``queue.json``) wurden ungeprüft zu Pfaden zusammengesetzt und
dann mit ``shutil.rmtree`` gelöscht. Eine präparierte Datei mit einer Kennung wie
``../../Documents`` hätte so Ordner **außerhalb** des Arbeitsbereichs löschen können.

Zwei Schutzschichten:

1. :func:`is_safe_id` – Kennungen, die zu Ordnernamen werden, bestehen nur aus
   Kleinbuchstaben a–f und Ziffern (8–40 Zeichen, wie ``uuid4().hex`` bzw. SHA-1).
   Alles andere wird beim Lesen verworfen.
2. :func:`remove_tree` – löscht nur, wenn der Ordner nach Auflösen aller ``..`` und
   symbolischen Verknüpfungen **echt unterhalb** des erlaubten Basisordners liegt (nie den
   Basisordner selbst). Sonst wird nichts gelöscht und eine Warnung protokolliert.
"""

from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path

log = logging.getLogger(__name__)

#: Erlaubte Kennungen für Ordnernamen (hexadezimal, 8–40 Zeichen)
SAFE_ID = re.compile(r"^[0-9a-f]{8,40}$")


def is_safe_id(value: str) -> bool:
    """Taugt ``value`` als Ordnername einer Kennung (nur 0–9, a–f; 8–40 Zeichen)?"""
    return bool(SAFE_ID.fullmatch(value or ""))


def is_inside(path: Path, base: Path) -> bool:
    """Liegt ``path`` (aufgelöst) echt unterhalb von ``base`` (aufgelöst)?"""
    try:
        p, b = Path(path).resolve(), Path(base).resolve()
    except OSError:
        return False
    return p != b and b in p.parents


def remove_tree(path: Path, base: Path) -> bool:
    """Ordner ``path`` löschen – aber nur, wenn er echt unterhalb von ``base`` liegt.

    Liefert ``True``, wenn gelöscht wurde (oder nichts zu löschen war), sonst ``False``.
    Fehler beim Löschen werden wie bisher (``ignore_errors``) übergangen.
    """
    if not is_inside(path, base):
        log.warning("Löschen verweigert – %s liegt nicht unterhalb von %s", path, base)
        return False
    shutil.rmtree(path, ignore_errors=True)
    return True


__all__ = ["SAFE_ID", "is_inside", "is_safe_id", "remove_tree"]
