"""Datenmodelle: Sendung (Suchergebnis), Warteliste mit Gruppen und Bearbeitungsstatus.

Alle Klassen sind einfache Dataclasses und lassen sich verlustfrei nach JSON
serialisieren. Die Warteliste wird nach jeder Statusänderung in
``<arbeit>/queue.json`` gespeichert – dadurch kann die Verarbeitung nach einem
Absturz oder Beenden fortgesetzt werden.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum

# Begriffe, die auf eine Hörfassung/Audiodeskription hindeuten.
_AD_PATTERN = re.compile(r"h(ö|oe)rfassung|audiodeskription|\(AD\)|\bAD\b\s*$|\bmit AD\b", re.IGNORECASE)

# Zusätze, die bei der Dublettenerkennung ignoriert werden.
_VARIANT_PATTERN = re.compile(
    r"\((h(ö|oe)rfassung|audiodeskription|ad|mit untertitel(n)?|gebärdensprache|mit gebärdensprache|"
    r"originalversion|ov|klare sprache|englische fassung|ut)\)|\s-\s(hörfassung|audiodeskription)$",
    re.IGNORECASE,
)


@dataclass
class Episode:
    """Eine Sendung aus der Suche – direkt beim Sender oder über MediathekViewWeb (alle verfügbaren Metadaten).

    Seit 0.4.0 auch eine **eigene Videodatei** (``local_import.py``): Dann ist ``local_path``
    gesetzt, die Adressen sind leer, ``channel`` enthält Autor/Quelle und ``topic`` die Serie.
    """

    id: str
    channel: str
    topic: str
    title: str
    description: str = ""
    timestamp: int = 0  # Sendezeit als Unix-Zeit
    duration: int = 0  # Sekunden
    size: int = 0  # Bytes (Angabe der API, bezieht sich auf url_video)
    url_website: str = ""
    url_subtitle: str = ""
    url_video: str = ""
    url_video_low: str = ""
    url_video_hd: str = ""
    filmliste_timestamp: int = 0
    # -- nur eigene Videodateien (alle mit Vorgabe: ältere queue.json bleiben lesbar) --
    local_path: str = ""  # Original auf dem Mac – wird nur gelesen, nie verändert oder gelöscht
    audio_track: int = 0  # Nummer der Tonspur (nur Tonspuren gezählt, ab 0)
    subtitle_track: int = -1  # eingebettete Untertitelspur mit Text (-1 = keine)
    local_subtitle: str = ""  # Untertiteldatei neben dem Video (hat Vorrang vor subtitle_track)
    local_images: list[str] = field(default_factory=list)  # Bilder neben dem Video (poster.jpg …)

    @classmethod
    def from_api(cls, d: dict) -> "Episode":
        """Ergebnisobjekt der API in eine ``Episode`` umwandeln."""

        def _int(v) -> int:
            try:
                return int(v or 0)
            except (TypeError, ValueError):
                return 0

        return cls(
            id=str(d.get("id", "")) or uuid.uuid4().hex,
            channel=d.get("channel", "") or "",
            topic=d.get("topic", "") or "",
            title=d.get("title", "") or "",
            description=d.get("description", "") or "",
            timestamp=_int(d.get("timestamp")),
            duration=_int(d.get("duration")),
            size=_int(d.get("size")),
            url_website=d.get("url_website", "") or "",
            url_subtitle=d.get("url_subtitle", "") or "",
            url_video=d.get("url_video", "") or "",
            url_video_low=d.get("url_video_low", "") or "",
            url_video_hd=d.get("url_video_hd", "") or "",
            filmliste_timestamp=_int(d.get("filmlisteTimestamp")),
        )

    # -- abgeleitete Eigenschaften ------------------------------------------
    @property
    def is_local(self) -> bool:
        """Eigene Videodatei statt Mediathek-Sendung?"""
        return bool(self.local_path)

    @property
    def is_audio_description(self) -> bool:
        """Hörfassung bzw. Audiodeskription? (wird in der GUI hervorgehoben)"""
        return bool(_AD_PATTERN.search(self.title))

    @property
    def broadcast_date(self) -> datetime | None:
        if not self.timestamp:
            return None
        return datetime.fromtimestamp(self.timestamp, tz=timezone.utc).astimezone()

    @property
    def dupe_key(self) -> str:
        """Schlüssel zur Dublettenerkennung: Thema + Titel ohne Varianten-Zusätze + Dauer (grob)."""
        title = _VARIANT_PATTERN.sub("", self.title).strip(" -–:").lower()
        title = re.sub(r"\s+", " ", title)
        return f"{self.topic.lower()}|{title}|{round(self.duration / 180)}"

    @property
    def clean_title(self) -> str:
        """Titel ohne vorangestelltes Thema (aus „Tatort: Die Welle“ wird „Die Welle“)."""
        t = self.title.strip()
        topic = self.topic.strip()
        if topic and t.lower().startswith(topic.lower()):
            rest = t[len(topic):].lstrip(" :-–|")
            if rest:
                return rest
        return t


class EpisodeState(str, Enum):
    """Bearbeitungszustand einer einzelnen Sendung."""

    PENDING = "wartet"
    DOWNLOADING = "lädt"
    DOWNLOADED = "geladen"
    PROCESSING = "verarbeitet"
    READY = "bereit"  # Audio + Bilder extrahiert, Video gelöscht
    FAILED = "fehlgeschlagen"


class GroupState(str, Enum):
    """Zustand einer Gruppe (= ein Hörbuch)."""

    WAITING = "wartet"
    ENCODING = "kodiert"
    DONE = "fertig"
    FAILED = "fehlgeschlagen"


@dataclass
class ChapterMark:
    """Kapitel innerhalb einer Sendung (Zeit relativ zum Sendungsbeginn)."""

    start: float
    title: str
    image: str = ""  # Dateiname des Kapitelbildes (JPEG) im Arbeitsordner


@dataclass
class EpisodeJob:
    """Eine Sendung in der Warteliste inkl. aller Zwischenergebnisse."""

    episode: Episode
    state: EpisodeState = EpisodeState.PENDING
    attempts: int = 0
    error: str = ""
    progress: float = 0.0  # 0..1 innerhalb des aktuellen Schritts
    # Zwischenergebnisse (Dateinamen relativ zum Arbeitsordner der Gruppe)
    video_file: str = ""
    video_url_used: str = ""
    subtitle_file: str = ""
    web_images: list[str] = field(default_factory=list)  # nach Pixelfläche absteigend
    audio_file: str = ""
    audio_duration: float = 0.0
    cover_screenshot: str = ""
    chapters: list[ChapterMark] = field(default_factory=list)
    transcript: str = ""
    video_info: dict = field(default_factory=dict)  # Metadaten aus ffprobe
    cover_frames: list[dict] = field(default_factory=list)  # Videobilder fürs Cover: {"file", "t"}
    assets_done: bool = False  # Untertitel + Webseitenbilder bereits geladen
    retry_after: float = 0.0  # Unix-Zeit, vor der kein neuer Versuch erfolgt

    @property
    def job_id(self) -> str:
        """Stabiler, dateisystemtauglicher Bezeichner (Arbeitsordner ``jobs/<job_id>``)."""
        import hashlib

        return hashlib.sha1(self.episode.id.encode("utf-8")).hexdigest()[:12]

    @property
    def stable_state(self) -> EpisodeState:
        """Zustand, auf den nach Abbruch/Absturz zurückgesetzt wird."""
        if self.state == EpisodeState.DOWNLOADING:
            return EpisodeState.PENDING
        if self.state == EpisodeState.PROCESSING:
            return EpisodeState.DOWNLOADED
        return self.state


@dataclass
class QueueGroup:
    """Eine Gruppe von Sendungen, aus der **ein** Hörbuch entsteht."""

    title: str
    jobs: list[EpisodeJob]
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    state: GroupState = GroupState.WAITING
    attempts: int = 0
    error: str = ""
    output_file: str = ""  # Pfad der fertigen m4b
    retry_after: float = 0.0
    created: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    @property
    def is_series(self) -> bool:
        return len(self.jobs) > 1

    @property
    def all_ready(self) -> bool:
        return bool(self.jobs) and all(j.state == EpisodeState.READY for j in self.jobs)


# ---------------------------------------------------------------------------
# JSON-(De-)Serialisierung
# ---------------------------------------------------------------------------


def group_to_dict(g: QueueGroup) -> dict:
    d = asdict(g)
    d["state"] = g.state.name
    for jd, j in zip(d["jobs"], g.jobs):
        jd["state"] = j.state.name
    return d


def group_from_dict(d: dict) -> QueueGroup:
    jobs = []
    for jd in d.get("jobs", []):
        jd = dict(jd)
        ep = Episode(**jd.pop("episode"))
        chapters = [ChapterMark(**c) for c in jd.pop("chapters", [])]
        state = EpisodeState[jd.pop("state", "PENDING")]
        known = set(EpisodeJob.__dataclass_fields__)
        jobs.append(EpisodeJob(episode=ep, chapters=chapters, state=state, **{k: v for k, v in jd.items() if k in known}))
    d = dict(d)
    d.pop("jobs", None)
    # Die Kennung wird zum Ordnernamen (arbeit/groups/<id>) – nur hexadezimale Kennungen
    # zulassen, sonst neu vergeben (Schutz vor „../..“ in einer manipulierten queue.json).
    from .safe_fs import is_safe_id

    if not is_safe_id(str(d.get("id", ""))):
        d["id"] = uuid.uuid4().hex[:12]
    state = GroupState[d.pop("state", "WAITING")]
    known = set(QueueGroup.__dataclass_fields__)
    return QueueGroup(jobs=jobs, state=state, **{k: v for k, v in d.items() if k in known})
