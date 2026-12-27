"""Dateinamen nach der Konvention ``<Thema>_<Titel>_YYYY-MM-DD_tv2m4b.m4b``.

* Datum = Tag der Erstellung (Download).
* Unzulässige bzw. problematische Zeichen werden ersetzt (auch für WebDAV
  und FAT/exFAT-Datenträger geeignet).
* Länge des Namensanteils vor dem Datum max. ~120 Zeichen.
* Bei Namenskonflikten: ``_V1``, ``_V2`` … vor der Endung.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from pathlib import Path

SUFFIX = "tv2m4b"
MAX_STEM = 120


def sanitize(text: str) -> str:
    """Text dateinamentauglich machen (Umlaute bleiben erhalten)."""
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", text)  # verbotene Zeichen
    text = re.sub(r"[\s_]+", " ", text).strip(" .-")
    text = text.replace(" ", "-")
    text = re.sub(r"-{2,}", "-", text)
    return text


def build_stem(topic: str, title: str, max_len: int = MAX_STEM) -> str:
    """``Thema_Titel`` – wobei ein im Titel bereits enthaltenes Thema nicht doppelt erscheint."""
    t, ti = sanitize(topic), sanitize(title)
    if t and ti.lower().startswith(t.lower()):
        ti = ti[len(t):].lstrip("-–—")  # „Serie – Staffel 1“ → „Staffel-1“
    stem = f"{t}_{ti}" if t and ti else (t or ti or "Sendung")
    if len(stem) > max_len:
        stem = stem[:max_len].rstrip("-_")
    return stem


def output_path(archive_dir: Path, topic: str, title: str, day: date | None = None) -> Path:
    """Freien Dateinamen im Archiv ermitteln (mit ``_V1``, ``_V2`` … bei Konflikten)."""
    day = day or date.today()
    base = f"{build_stem(topic, title)}_{day.isoformat()}_{SUFFIX}"
    candidate = archive_dir / f"{base}.m4b"
    n = 1
    while candidate.exists():
        candidate = archive_dir / f"{base}_V{n}.m4b"
        n += 1
    return candidate
