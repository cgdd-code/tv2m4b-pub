"""Metadaten und Kapitel fertiger Hörbücher bearbeiten (Metadaten-Dialog im Archiv).

Was ist bearbeitbar?
--------------------
Eine **kuratierte Liste** von Textfeldern (``EDITABLE_FIELDS``) – die Felder, die
Hörbuch-Player anzeigen. Technische Felder (Mediathek-IDs, Original-Video,
Kennung der Cover-Daten …) bleiben schreibgeschützt: Davon hängen die Erkennung
„schon archiviert“, die Serienerkennung und der Cover-Editor ab.

Einige Felder werden gespiegelt, damit die Datei in sich stimmig bleibt:

* ``©grp`` (Thema) → auch ``tvsh`` (TV-Sendung). Beide liest ``topic_from_tags``.
* ``ldes`` (Beschreibung) → ``desc`` (Kurzbeschreibung, max. 255 Zeichen) wird daraus
  neu gebildet, solange die Kurzbeschreibung nicht selbst geändert wurde.

Dazu kommen die **Kapiteltitel** und die **Bildtexte** der Kapitelbilder (oben
„Kapitel Eins: Hörbuchtitel“, unten Folgen- bzw. Kapiteltitel, siehe
``chapter_captions``). Neu erzeugt werden nur Bilder, deren Texte sich geändert haben
(``cover.render_strips``: beide Streifen aus dem Bildkern, dann beschriftet).

Sicheres Speichern
------------------
Es wird nie direkt in die Archivdatei geschrieben. Stattdessen:

1. Kopie neben der Datei anlegen (``.<name>.bearbeiten.tmp``) – auf APFS als
   Klon (``cp -c``, sofort und ohne zusätzlichen Speicher). Sollen Kapitel
   geändert werden, schreibt ``mp4chapters.write_chapters`` die Kopie neu
   (Audiodaten werden unverändert übernommen, nichts wird neu kodiert).
2. Tags in der Kopie mit mutagen ändern.
3. Kopie per ``os.replace`` an die Stelle der Datei setzen (atomar).

Bricht etwas ab (Absturz, Platte voll), bleibt die Archivdatei unverändert; die
Kopie wird gelöscht. Die neue Änderungszeit sorgt dafür, dass der WebDAV-Abgleich
die Datei als „geändert – neu hochladen“ erkennt.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from textwrap import shorten
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from .chapter_captions import CaptionRecord

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Field:
    """Ein bearbeitbares Feld im Metadaten-Dialog."""

    key: str  # iTunes-Atom
    label: str  # Beschriftung im Dialog
    multiline: bool = False
    hint: str = ""  # Tooltip: wofür Player das Feld verwenden


#: Reihenfolge = Reihenfolge im Dialog
EDITABLE_FIELDS: tuple[Field, ...] = (
    Field("©nam", "Titel", hint="Name des Hörbuchs – zeigen alle Player"),
    Field("©alb", "Album", hint="Viele Hörbuch-Player zeigen das Album an erster Stelle"),
    Field("©ART", "Interpret", hint="Bei tv2m4b der Sender"),
    Field("aART", "Albuminterpret", hint="Bei tv2m4b der Sender; manche Player sortieren danach"),
    Field("©wrt", "Komponist / Sprecher", hint="Manche Hörbuch-Player zeigen den Komponisten als Sprecher"),
    Field("©grp", "Thema (Gruppierung)",
          hint="Sendereihe bzw. Thema. Wird auch als „TV-Sendung“ gespeichert und vom Cover verwendet"),
    Field("©day", "Datum", hint="Sendedatum als JJJJ-MM-TT (oder nur JJJJ)"),
    Field("©gen", "Genre", hint="Bei tv2m4b „Hörbuch“"),
    Field("desc", "Kurzbeschreibung", True,
          "Text, den viele Player in Listen zeigen. Folgt der Beschreibung (voller Text), solange du ihn nicht "
          "selbst änderst. Technisch nicht begrenzt; manche Player (v. a. Apple) zeigen nur 255 Zeichen – "
          "„Auf 255 Zeichen kürzen“ hilft"),
    Field("ldes", "Beschreibung", True, "Ausführliche Beschreibung"),
    Field("©cmt", "Kommentar", True, "Quelle der Sendung (Sender, Mediathek-Adresse, Sendedatum)"),
)
FIELD_KEYS = tuple(f.key for f in EDITABLE_FIELDS)

_DATE_RE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")


def read_fields(path: Path) -> dict[str, str]:
    """Aktuelle Werte der bearbeitbaren Felder (fehlende Felder = ``""``)."""
    from mutagen.mp4 import MP4

    tags = MP4(path).tags or {}
    out: dict[str, str] = {}
    for key in FIELD_KEYS:
        v = tags.get(key)
        out[key] = "\n".join(str(x) for x in v) if v else ""
    return out


def validate(values: dict[str, str]) -> list[str]:
    """Eingaben prüfen; Rückgabe: verständliche Fehlermeldungen (leer = alles in Ordnung)."""
    errors = []
    if not values.get("©nam", "").strip():
        errors.append("Der Titel darf nicht leer sein – Player zeigen sonst den Dateinamen.")
    day = values.get("©day", "").strip()
    if day and not _DATE_RE.match(day):
        errors.append(f"Datum „{day}“: bitte als JJJJ-MM-TT (z. B. 2020-08-25) oder nur JJJJ angeben.")
    return errors


#: Empfohlene Höchstlänge der Kurzbeschreibung (``desc``). Keine technische Grenze des
#: MP4-Formats – das Feld kann beliebig lang sein –, sondern eine Konvention aus iTunes:
#: manche Player (v. a. von Apple) zeigen nur so viele Zeichen. Im Dialog nur ein Hinweis.
DESC_MAX = 255


def short_description(text: str) -> str:
    """Kurzbeschreibung normalisieren: einzeilig, Leerraum zusammengefasst (Zeilenumbrüche zeigen Player nicht)."""
    return " ".join(text.split())


def auto_short_description(long_text: str) -> str:
    """Kurzbeschreibung aus der Beschreibung bilden: der **volle** Text, einzeilig (seit 0.2.9)."""
    return short_description(long_text)


def shorten_description(text: str) -> str:
    """„Auf 255 Zeichen kürzen“: an einer Wortgrenze kürzen, wie ``tagging.write_tags`` (Platzhalter „ [...]“)."""
    text = short_description(text)
    return shorten(text, DESC_MAX) if len(text) > DESC_MAX else text


def caption_title(title: str, topic: str) -> str:
    """Hörbuchtitel für „Kapitel X: …“ (Kurzform, siehe ``chapter_captions.book_caption_title``)."""
    from .chapter_captions import book_caption_title

    return book_caption_title(title, topic)


def apply_tags(tags, changes: dict[str, str]) -> None:
    """Geänderte Felder in mutagen-Tags übernehmen (leerer Wert = Feld löschen).

    Die Kurzbeschreibung (``desc``) folgt einer geänderten Beschreibung (``ldes``)
    automatisch – außer sie ist selbst unter den Änderungen (dann gilt der eigene Text).
    """
    for key in changes:
        if key not in FIELD_KEYS:
            raise ValueError(f"Feld {key} ist nicht bearbeitbar")
    for key, value in changes.items():
        if key == "desc":
            value = short_description(value)
        elif key in ("ldes", "©cmt"):
            value = value.strip("\n ")
        else:
            value = value.strip()
        mirror = ["tvsh"] if key == "©grp" else []
        if not value:
            for k in [key] + mirror:
                tags.pop(k, None)
        else:
            tags[key] = [value]
            if key == "©grp":
                tags["tvsh"] = [value]
        if key == "ldes" and "desc" not in changes:
            short = auto_short_description(value)
            if short:
                tags["desc"] = [short]
            else:
                tags.pop("desc", None)


@dataclass
class ChapterEdit:
    """Gewünschte Kapitel-Änderung.

    :param titles: neue Titel in der Reihenfolge der Kapitel (``None`` = unverändert)
    :param images: Kapitel (Index ab 0) → (Bildtext oben, Bildtext unten); nur diese
        Bilder werden neu erzeugt (beide Streifen aus dem Bildkern, dann beschriftet)
    :param record: Bildtexte aller Kapitel für das Feld ``chapter_captions``
        (``None`` = Feld nicht ändern)
    """

    titles: list[str] | None = None
    images: dict[int, tuple[str, str]] = field(default_factory=dict)
    record: "CaptionRecord | None" = None

    @property
    def empty(self) -> bool:
        return self.titles is None and not self.images and self.record is None

    @property
    def rewrite(self) -> bool:
        """Muss die Datei neu geschrieben werden (Kapiteltitel oder -bilder)?"""
        return self.titles is not None or bool(self.images)


def _temp_path(path: Path) -> Path:
    return path.with_name(f".{path.name}.bearbeiten.tmp")


def _clone(src: Path, dst: Path) -> None:
    """Datei kopieren – auf APFS als Klon (sofort, belegt keinen zusätzlichen Platz)."""
    try:
        subprocess.run(["/bin/cp", "-c", str(src), str(dst)], check=True, capture_output=True, timeout=600)
    except (OSError, subprocess.SubprocessError):
        shutil.copyfile(src, dst)


def _rewrite_chapters(src: Path, dst: Path, edit: ChapterEdit, report: Callable) -> None:
    """Kapitel mit neuen Titeln und – nur wo gewünscht – neu beschrifteten Bildern schreiben."""
    from . import cover, imaging, mp4chapters

    rc = mp4chapters.read_chapters(src)
    if not rc.chapters:
        raise ValueError("Die Datei hat keine Kapitel.")
    titles = edit.titles if edit.titles is not None else [c.title for c in rc.chapters]
    if len(titles) != len(rc.chapters) or any(i >= len(rc.chapters) for i in edit.images):
        raise ValueError("Die Anzahl der Kapitel hat sich geändert – bitte den Dialog neu öffnen.")
    pad = edit.record.pad if edit.record is not None else None
    chapters = []
    done = 0
    for i, (c, title) in enumerate(zip(rc.chapters, titles)):
        image = c.image
        if image and i in edit.images:
            done += 1
            report(0.05 + 0.65 * done / len(edit.images), f"Kapitelbild {i + 1} beschriften")
            top, bottom = edit.images[i]
            image = cover.render_strips(image, top, bottom, pad=pad)
        chapters.append(mp4chapters.Chapter(c.start, title.strip() or f"Kapitel {i + 1}", image))
    first = next((c.image for c in chapters if c.image), None)
    size = imaging.open_image(first).size if first else (1000, 1000)
    report(0.75, "Kapitel schreiben")
    mp4chapters.write_chapters(src, dst, chapters, image_size=size)


def save(path: Path, changes: dict[str, str], chapters: ChapterEdit | None = None,
         report: Callable[[float, str], None] | None = None) -> None:
    """Änderungen sicher in die Hörbuchdatei schreiben (siehe Modulbeschreibung)."""
    from mutagen.mp4 import MP4

    report = report or (lambda _f, _t="": None)
    chapters = chapters or ChapterEdit()
    tmp = _temp_path(path)
    tmp.unlink(missing_ok=True)
    try:
        if chapters.rewrite:
            _rewrite_chapters(path, tmp, chapters, report)
        else:
            report(0.1, "Kopie anlegen")
            _clone(path, tmp)
        shutil.copymode(path, tmp)
        if changes or chapters.record is not None:
            from . import chapter_captions

            report(0.9, "Metadaten schreiben")
            m = MP4(tmp)
            if m.tags is None:
                m.add_tags()
            apply_tags(m.tags, changes)
            if chapters.record is not None:
                chapter_captions.write(m.tags, chapters.record)
            m.save()
        os.replace(tmp, path)
        # Neue Änderungszeit erzwingen (ein Klon behält sonst die alte) → WebDAV erkennt die Änderung
        os.utime(path)
        log.info("Bearbeitet: %s (Felder: %s, Kapiteltitel: %s, neu beschriftete Bilder: %d)", path.name,
                 ", ".join(changes) or "–", "ja" if chapters.titles is not None else "nein", len(chapters.images))
        report(1.0, "Gespeichert")
    finally:
        tmp.unlink(missing_ok=True)
