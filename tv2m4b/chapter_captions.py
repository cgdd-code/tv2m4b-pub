"""Bildtexte der Kapitelbilder: oben „Kapitel X: Hörbuchtitel“, unten Folgen- bzw. Kapiteltitel.

Jedes Kapitelbild hat oben und unten einen unscharfen Streifen (``imaging.square``).
Seit 0.2.8 stehen dort zwei Texte:

* **oben** (Vorbelegung): „Kapitel Eins: <Hörbuchtitel>“ – Nummer durchgehend im
  ganzen Hörbuch, Titel ohne vorangestelltes Thema.
* **unten** (Vorbelegung):
  * Serie (zusammengeführte Folgen): der Folgentitel, z. B. „S1·E2 – Die Welle“,
    ohne erkennbare Nummer „Folge 2 – Die Welle“ – auf allen Bildern der Folge.
    Er ersetzt die frühere kleine Einblendung „S1·E2“ unten links.
  * Einzelsendung: der Kapiteltitel; beim ersten Kapitel leer (dessen Titel ist der
    Sendungstitel und stünde sonst fast gleich oben und unten).

Ist die Einstellung „Kapitelbilder beschriften“ aus, sind beide Vorbelegungen leer.

Warum ein eigenes Feld in der Datei?
------------------------------------
Ins Bild gezeichnete Schrift lässt sich nicht zurücklesen. Damit der Dialog
„Metadaten bearbeiten“ die *tatsächlichen* Texte zeigt (auch selbst geänderte)
und nur geänderte Bilder neu erzeugt, steht im Freiform-Feld
``----:com.tv2m4b:chapter_captions`` (JSON, wenige hundert Byte)::

    {"v": 1, "pad": 219,
     "chapters": [{"top": "Kapitel Eins: …", "bottom": "", "episode": null}, …]}

* ``pad``: Höhe eines Streifens in Pixeln (sicherer als die Erkennung, wenn beide
  Streifen beschriftet sind).
* ``top``/``bottom``: Text im Bild; ``null`` = unbekannt (ältere Datei, Bild nicht
  neu erzeugt).
* ``episode``: Folgentitel für die Vorbelegung unten (nur bei Serien).

Ältere Dateien (ohne dieses Feld) bekommen die Vorbelegung; welche Kapitel zu
welcher Folge gehören, ergibt sich aus den gespeicherten Folgenlängen
(``original_video``), siehe ``episode_labels_from_file``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

TAG_KEY = "----:com.tv2m4b:chapter_captions"


@dataclass
class ChapterCaption:
    """Texte eines Kapitelbilds (``None`` = unbekannt)."""

    top: str | None = None
    bottom: str | None = None
    episode: str | None = None  # Folgentitel (Serie), Grundlage der Vorbelegung unten


@dataclass
class CaptionRecord:
    """Inhalt des Feldes ``chapter_captions``."""

    pad: int = 0
    chapters: list[ChapterCaption] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps({"v": 1, "pad": self.pad, "chapters": [
            {"top": c.top, "bottom": c.bottom, "episode": c.episode} for c in self.chapters]},
            ensure_ascii=False)

    @classmethod
    def from_json(cls, text: str) -> "CaptionRecord | None":
        try:
            d = json.loads(text)
            return cls(int(d.get("pad") or 0), [ChapterCaption(c.get("top"), c.get("bottom"), c.get("episode"))
                                                for c in d.get("chapters", [])])
        except (ValueError, TypeError, AttributeError):
            return None


def read(tags) -> CaptionRecord | None:
    """Feld aus mutagen-Tags lesen (``None`` bei älteren Dateien oder defektem Inhalt)."""
    v = (tags or {}).get(TAG_KEY)
    return CaptionRecord.from_json(bytes(v[0]).decode("utf-8", "replace")) if v else None


def write(tags, record: CaptionRecord) -> None:
    """Feld in mutagen-Tags schreiben (Speichern macht der Aufrufer)."""
    from mutagen.mp4 import MP4FreeForm

    tags[TAG_KEY] = [MP4FreeForm(record.to_json().encode("utf-8"))]


# ---------------------------------------------------------------------------
# Vorbelegung
# ---------------------------------------------------------------------------


def book_caption_title(title: str, topic: str) -> str:
    """Hörbuchtitel für „Kapitel X: …“ – ohne vorangestelltes Thema (wie ``Episode.clean_title``)."""
    t, topic = title.strip(), topic.strip()
    if topic and t.lower().startswith(topic.lower()):
        rest = t[len(topic):].lstrip(" :-–|")
        if rest:
            return rest
    return t


def top_default(number: int, book_title: str, enabled: bool = True) -> str:
    """Vorbelegung oben für Kapitel Nr. ``number`` (ab 1)."""
    from .cover import chapter_word

    if not enabled or not book_title.strip():
        return ""
    return f"Kapitel {chapter_word(number)}: {book_title.strip()}"


def bottom_default(index: int, chapter_title: str, episode: str | None, enabled: bool = True) -> str:
    """Vorbelegung unten: Folgentitel (Serie) bzw. Kapiteltitel (Einzelsendung, nicht beim ersten Kapitel)."""
    if not enabled:
        return ""
    if episode:
        return episode
    return "" if index == 0 else chapter_title.strip()


def episode_label(ep, number: int) -> str:
    """Folgentitel für die Vorbelegung unten (Pipeline): „S1·E2 – Titel“ bzw. „Folge 2 – Titel“."""
    from .series import parse_number, strip_numbering

    n = parse_number(ep.title)
    base = strip_numbering(ep.clean_title) or ep.clean_title
    return f"{n.label} – {base}" if n else f"Folge {number} – {ep.clean_title}"


def _label_from_first_chapter(title: str) -> str:
    """Erstes Kapitel einer Folge (Pipeline: „S1·E2 – Titel“ oder „2. Titel“) → Folgentitel."""
    m = re.match(r"^(\d+)\.\s+(.+)$", title.strip())
    return f"Folge {m.group(1)} – {m.group(2)}" if m else title.strip()


def episode_labels_from_file(tags, chapters) -> list[str | None]:
    """Folgentitel je Kapitel für ältere Dateien ohne ``chapter_captions``.

    Serie = mehrere Mediathek-IDs. Die Folgen liegen hintereinander; ihre Längen
    stehen in ``original_video`` (JSON, je Folge ``duration``). Erstes Kapitel einer
    Folge ist das Kapitel, das dem daraus berechneten Folgenbeginn am nächsten liegt
    (Video- und Tonlänge weichen leicht ab). Der Folgentitel ist der Titel dieses
    ersten Kapitels (so hat ihn die Pipeline gesetzt; „2. Titel“ → „Folge 2 – Titel“).
    Einzelsendung oder fehlende Angaben → lauter ``None``.
    """
    ns = "----:com.tv2m4b:"
    none = [None] * len(chapters)
    try:
        ids = [x for x in bytes(tags[ns + "mvw_ids"][0]).decode().split(",") if x]
        videos = json.loads(bytes(tags[ns + "original_video"][0]).decode())
        durations = [float(v.get("duration") or 0) for v in videos]
    except (KeyError, IndexError, ValueError, TypeError, AttributeError):
        return none
    if len(ids) < 2 or len(durations) != len(ids) or not all(durations):
        return none
    if not chapters:
        return none
    starts, t = [], 0.0
    for d in durations:
        starts.append(t)
        t += d
    # Erstes Kapitel jeder Folge = das Kapitel, dessen Start dem (aus Videolängen
    # geschätzten) Folgenbeginn am nächsten liegt – robuster als eine feste Schwelle,
    # weil das letzte Kapitel einer Folge kurz vor deren Ende beginnen kann.
    firsts = sorted({min(range(len(chapters)), key=lambda i: abs(chapters[i].start - s)) for s in starts})
    if len(firsts) != len(starts) or firsts[0] != 0:
        return none  # passt nicht zusammen (z. B. Folgen ohne eigenes Kapitel) → keine Folgentitel
    out: list[str | None] = []
    for k, first in enumerate(firsts):
        end = firsts[k + 1] if k + 1 < len(firsts) else len(chapters)
        out += [_label_from_first_chapter(chapters[first].title)] * (end - first)
    return out
