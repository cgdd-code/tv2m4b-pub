"""Warteliste (persistent) und Verarbeitungs-Pipeline.

Architektur
-----------
Zwei Hintergrund-Threads arbeiten die Warteliste ab („Pipeline“):

``Download-Thread``
    Lädt nacheinander für jede Sendung Untertitel, Webseitenbilder und die
    kleinste Videodatei. Um Speicherplatz zu sparen, liegen höchstens
    ``MAX_VIDEO_BACKLOG`` fertig geladene, noch unverarbeitete Videos vor.

``Verarbeitungs-Thread``
    1. Pro Sendung: Audio extrahieren (FLAC, lautheitsnormalisiert), Pausen
       erkennen, Kapitel berechnen, Kapitelbilder und ggf. Cover-Screenshot
       erstellen, **Video sofort löschen**.
    2. Sobald alle Sendungen einer Gruppe bereit sind: Audio zusammenfügen,
       mit afconvert nach M4B kodieren, Kapitel + Kapitelbilder schreiben,
       Cover erzeugen, Metadaten schreiben, prüfen, ins Archiv verschieben,
       Arbeitsdateien löschen.

Während Sendung 2 lädt, wird Sendung 1 bereits verarbeitet.

Eigene Videodateien (``Episode.is_local``, seit 0.4.0) durchlaufen dieselben Schritte. Statt
eines Downloads werden nur Untertitel und Bilder in den Arbeitsordner übernommen; das Video
wird an seinem Ort gelesen (``_video_path``) und **nie** kopiert, verändert oder gelöscht.

Zustände & Fortsetzen
---------------------
Jede Statusänderung wird sofort in ``<arbeit>/queue.json`` gespeichert. Beim
Programmstart werden „laufende“ Zustände auf den letzten stabilen Zustand
zurückgesetzt (``lädt`` → ``wartet``, ``verarbeitet`` → ``geladen``,
``kodiert`` → ``wartet``). Teil-Downloads werden per HTTP-Range fortgesetzt.

Fehler
------
Jeder Schritt wird bis zu ``max_retries``-mal mit wachsender Pause
wiederholt. Danach steht der Eintrag auf ``fehlgeschlagen`` und kann in der
GUI per „Wiederholen“ erneut angestoßen werden.

Arbeitsordner
-------------
::

    arbeit/
    ├── queue.json
    ├── jobs/<job_id>/     ← pro Sendung (unabhängig von der Gruppierung)
    │   ├── video.mp4(.part), subtitle.txt, web_1.jpg …
    │   ├── audio.flac, cover_shot.png, chapter_000.jpg …
    └── groups/<group_id>/ ← Zwischenergebnisse beim Kodieren einer Gruppe
"""

from __future__ import annotations

import json
import re
import logging
import math
import shutil
import threading
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import chapters as chapmod
from . import cover as covermod
from . import chapter_captions, cover_cache, safe_fs
from . import downloader, encoder, ffmpeg_tools, imaging, local_import, mp4chapters, naming, series, subtitles, tagging, webimages
from .config import Settings
from .ffmpeg_tools import Cancelled
from .models import (
    ChapterMark, Episode, EpisodeJob, EpisodeState, GroupState, QueueGroup, group_from_dict, group_to_dict,
)

log = logging.getLogger(__name__)

FRAME_DUPLICATE_DISTANCE = 2  # Bild-Hash-Abstand, ab dem Videobilder als „identisch“ gelten

# --- Zusätzliche Videobilder fürs Cover (feste Zahl pro Hörbuch) -------------
FRAME_EDGE_SKIP = 0.03      # Anfang/Ende (Senderlogo, Vorspann, Abspann) auslassen: je 3 % der Dauer
FRAME_MIN_SPACING = 10.0    # Sekunden Mindestabstand – kurze Sendungen bekommen ehrlich weniger Bilder
FRAME_MIN_PER_EPISODE = 3   # bei Serien: jede Folge bekommt (wenn möglich) mindestens so viele
FRAME_HEADROOM = 1.5        # Reserve beim Entnehmen, falls Folgen später neu gruppiert werden
# Ausweich-Positionen innerhalb des eigenen Abschnitts (Anteil der Abschnittsbreite),
# wenn ein Bild schwarz oder einem bereits behaltenen Bild zu ähnlich ist.
FRAME_RETRY_OFFSETS = (0.25, -0.25, 0.4, -0.4)


def allocate_frames(total: int, durations: list[float], minimum: int = FRAME_MIN_PER_EPISODE) -> list[int]:
    """``total`` Bilder nach Länge auf Folgen verteilen.

    Jede Folge erhält zuerst ``minimum`` Bilder (sofern ``total`` dafür reicht,
    sonst so gleichmäßig wie möglich), der Rest wird nach Dauer verteilt
    (Verfahren der größten Reste – die Summe ist immer genau ``total``).
    """
    n = len(durations)
    if n == 0 or total <= 0:
        return [0] * n
    base = min(minimum, total // n)
    counts = [base] * n
    rest = total - base * n
    weights = [max(0.0, d) for d in durations]
    wsum = sum(weights) or float(n)
    if not any(weights):
        weights = [1.0] * n
    shares = [rest * w / wsum for w in weights]
    for i, sh in enumerate(shares):
        counts[i] += int(sh)
    left = total - sum(counts)
    # Restplätze an die Folgen mit den größten Nachkommaanteilen (bei Gleichstand: längere zuerst)
    order = sorted(range(n), key=lambda i: (-(shares[i] - int(shares[i])), -weights[i], i))
    for i in order[:left]:
        counts[i] += 1
    return counts


def frame_times(duration: float, count: int) -> tuple[list[float], float]:
    """Zeitpunkte für ``count`` gleichmäßig verteilte Videobilder.

    Anfang und Ende (je ``FRAME_EDGE_SKIP``) bleiben frei. Der nutzbare Bereich
    wird in gleich breite Abschnitte geteilt, das Bild liegt jeweils in der
    Mitte. Bei kurzen Sendungen begrenzt ``FRAME_MIN_SPACING`` die Zahl.
    Rückgabe: (Zeitpunkte, Abschnittsbreite in s).
    """
    if count <= 0 or duration <= 1:
        return [], 0.0
    start, end = duration * FRAME_EDGE_SKIP, duration * (1 - FRAME_EDGE_SKIP)
    span = max(0.0, end - start)
    # Abstand zwischen Abschnittsmitten = span / count → höchstens span / Mindestabstand Bilder
    count = max(1, min(count, int(span // FRAME_MIN_SPACING)))
    step = span / count
    return [round(start + (i + 0.5) * step, 1) for i in range(count)], step


def pick_evenly(items: list, count: int) -> list:
    """``count`` Einträge möglichst gleichmäßig verteilt auswählen (Reihenfolge bleibt)."""
    if count >= len(items):
        return list(items)
    if count <= 0:
        return []
    return [items[int((i + 0.5) * len(items) / count)] for i in range(count)]
MAX_VIDEO_BACKLOG = 2  # max. gleichzeitig auf der Platte liegende, unverarbeitete Videos
RETRY_BASE_DELAY = 20  # Sekunden; wächst linear mit der Zahl der Versuche


# ---------------------------------------------------------------------------
# Ereignisse an die GUI
# ---------------------------------------------------------------------------


@dataclass
class Event:
    """Nachricht der Pipeline an die Oberfläche."""

    kind: str  # "changed" | "progress" | "finished" | "idle" | "error" | "message"
    group_id: str = ""
    job_id: str = ""
    text: str = ""
    fraction: float = 0.0


EventSink = Callable[[Event], None]


# ---------------------------------------------------------------------------
# Warteliste
# ---------------------------------------------------------------------------


class QueueStore:
    """Hält alle Gruppen, speichert sie als JSON und bietet Bearbeitungsfunktionen."""

    def __init__(self, work_dir: Path):
        self.work_dir = work_dir
        self.groups: list[QueueGroup] = []
        self.lock = threading.RLock()
        # Rückgängig: Stapel von Momentaufnahmen der Gruppenstruktur (nur im Speicher).
        self._undo: list[list[dict]] = []
        self.load()

    # -- Pfade --------------------------------------------------------------
    @property
    def queue_file(self) -> Path:
        return self.work_dir / "queue.json"

    def job_dir(self, job: EpisodeJob) -> Path:
        d = self.work_dir / "jobs" / job.job_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def group_dir(self, group: QueueGroup) -> Path:
        d = self.work_dir / "groups" / group.id
        d.mkdir(parents=True, exist_ok=True)
        return d

    # -- Persistenz ---------------------------------------------------------
    def load(self) -> None:
        if not self.queue_file.exists():
            return
        try:
            data = json.loads(self.queue_file.read_text(encoding="utf-8"))
            self.groups = [group_from_dict(g) for g in data.get("groups", [])]
        except Exception as e:  # defekte Datei nicht überschreiben, sondern sichern
            log.error("Warteliste nicht lesbar (%s) – wird gesichert und neu begonnen", e)
            self.queue_file.replace(self.queue_file.with_suffix(".defekt.json"))
            self.groups = []
        # Nach Absturz/Beenden: laufende Zustände zurücksetzen.
        for g in self.groups:
            if g.state == GroupState.ENCODING:
                g.state = GroupState.WAITING
            for j in g.jobs:
                j.state = j.stable_state
                j.progress = 0.0
                j.retry_after = 0.0
        self.save()

    def save(self) -> None:
        with self.lock:
            self.work_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.queue_file.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"version": 1, "groups": [group_to_dict(g) for g in self.groups]}, ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            tmp.replace(self.queue_file)  # atomar ersetzen

    # -- Bearbeiten ---------------------------------------------------------
    def queued_episode_ids(self) -> set[str]:
        with self.lock:
            return {j.episode.id for g in self.groups if g.state != GroupState.DONE for j in g.jobs}

    def queued_web_keys(self) -> set[str]:
        """Kennungen aus den Mediathek-Adressen der Warteliste (gleich für beide Suchen)."""
        from .providers import web_key

        with self.lock:
            urls = [j.episode.url_website for g in self.groups if g.state != GroupState.DONE for j in g.jobs]
        return {k for k in map(web_key, urls) if k}

    def add_group(self, title: str, episodes: list[Episode]) -> QueueGroup | None:
        """Neue Gruppe anlegen. Bereits wartende Sendungen werden übersprungen."""
        with self.lock:
            known = self.queued_episode_ids()
            eps = [e for e in episodes if e.id not in known]
            if not eps:
                return None
            g = QueueGroup(title=title, jobs=[EpisodeJob(e) for e in eps])
            self.groups.append(g)
            self.save()
            return g

    def find_group(self, gid: str) -> QueueGroup | None:
        return next((g for g in self.groups if g.id == gid), None)

    def is_active(self, g: QueueGroup) -> bool:
        return g.state == GroupState.ENCODING or any(
            j.state in (EpisodeState.DOWNLOADING, EpisodeState.PROCESSING) for j in g.jobs
        )

    def remove_group(self, gid: str) -> bool:
        with self.lock:
            g = self.find_group(gid)
            if g is None or self.is_active(g):
                return False
            self._snapshot()
            self.groups.remove(g)
            if g.state != GroupState.DONE:
                for j in g.jobs:
                    safe_fs.remove_tree(self.work_dir / "jobs" / j.job_id, self.work_dir)
            safe_fs.remove_tree(self.work_dir / "groups" / g.id, self.work_dir)
            self.save()
            return True

    def remove_job(self, gid: str, job_id: str) -> bool:
        """Einzelne Sendung aus einer Gruppe entfernen (z. B. wenn sie dauerhaft fehlschlägt)."""
        with self.lock:
            g = self.find_group(gid)
            if g is None or self.is_active(g) or g.state == GroupState.DONE:
                return False
            job = next((j for j in g.jobs if j.job_id == job_id), None)
            if job is None:
                return False
            self._snapshot()
            g.jobs.remove(job)
            safe_fs.remove_tree(self.work_dir / "jobs" / job.job_id, self.work_dir)
            if not g.jobs:
                self.groups.remove(g)
            self.save()
            return True

    def move_group(self, gid: str, delta: int) -> None:
        with self.lock:
            g = self.find_group(gid)
            if g is None:
                return
            i = self.groups.index(g)
            k = max(0, min(len(self.groups) - 1, i + delta))
            if k == i:
                return
            self._snapshot()
            self.groups.insert(k, self.groups.pop(i))
            self.save()

    def move_job(self, gid: str, job_id: str, delta: int) -> None:
        """Reihenfolge der Folgen innerhalb einer Gruppe ändern."""
        with self.lock:
            g = self.find_group(gid)
            if g is None or g.state in (GroupState.ENCODING, GroupState.DONE):
                return
            job = next((j for j in g.jobs if j.job_id == job_id), None)
            if job is None:
                return
            i = g.jobs.index(job)
            k = max(0, min(len(g.jobs) - 1, i + delta))
            if k == i:
                return
            self._snapshot()
            g.jobs.insert(k, g.jobs.pop(i))
            self.save()

    def rename_group(self, gid: str, title: str) -> None:
        with self.lock:
            g = self.find_group(gid)
            if g is not None and title.strip() and title.strip() != g.title:
                self._snapshot()
                g.title = title.strip()
                self.save()

    def merge_groups(self, gids: list[str]) -> QueueGroup | None:
        """Mehrere (noch nicht fertige) Gruppen zu einer zusammenführen."""
        with self.lock:
            gs = [g for g in self.groups if g.id in gids and g.state != GroupState.DONE and not self.is_active(g)]
            if len(gs) < 2:
                return None
            self._snapshot()
            first = gs[0]
            for g in gs[1:]:
                first.jobs.extend(g.jobs)
                self.groups.remove(g)
            first.state = GroupState.WAITING
            first.attempts = 0
            if first.title == first.jobs[0].episode.title:
                first.title = series.series_name([j.episode for j in first.jobs]) or first.title
            self.save()
            return first

    def split_group(self, gid: str) -> None:
        """Gruppe in Einzel-Hörbücher aufteilen."""
        with self.lock:
            g = self.find_group(gid)
            if g is None or len(g.jobs) < 2 or self.is_active(g) or g.state == GroupState.DONE:
                return
            self._snapshot()
            i = self.groups.index(g)
            new = [QueueGroup(title=j.episode.title, jobs=[j]) for j in g.jobs]
            self.groups[i : i + 1] = new
            self.save()

    # -- Mehrfachaktionen auf einzelne Sendungen (Häkchen in der Warteliste) --
    def _locate(self, job_ids: list[str]) -> list[tuple[QueueGroup, EpisodeJob]]:
        """(Gruppe, Sendung) für die gegebenen IDs in Warteliste-Reihenfolge."""
        wanted = set(job_ids)
        return [(g, j) for g in self.groups for j in g.jobs if j.job_id in wanted]

    def _editable(self, g: QueueGroup) -> bool:
        return g.state != GroupState.DONE and not self.is_active(g)

    def merge_jobs(self, job_ids: list[str], title: str = "", ordered: bool = False,
                   _record: bool = True) -> QueueGroup | None:
        """Angehakte Sendungen – auch aus verschiedenen Hörbüchern – zu einem neuen Hörbuch machen.

        Die Sendungen werden aus ihren bisherigen Hörbüchern herausgelöst (leer
        gewordene Hörbücher verschwinden). Das neue Hörbuch steht an der Stelle
        des ersten betroffenen Hörbuchs, die Folgen in Warteliste-Reihenfolge.
        Fertige oder gerade bearbeitete Hörbücher bleiben unangetastet.

        :param ordered: True = Folgen in der Reihenfolge von ``job_ids``
            (z. B. aus der Serienerkennung), sonst Warteliste-Reihenfolge.
        :return: das neue Hörbuch, oder ``None`` wenn weniger als zwei
            Sendungen verwendbar sind bzw. sich nichts ändern würde.
        """
        with self.lock:
            pairs = [(g, j) for g, j in self._locate(job_ids) if self._editable(g)]
            if len(pairs) < 2:
                return None
            groups: list[QueueGroup] = []  # betroffene Hörbücher, ohne Dubletten (Dataclass ist nicht hashbar)
            for g, _ in pairs:
                if all(g is not x for x in groups):
                    groups.append(g)
            if len(groups) == 1 and len(groups[0].jobs) == len(pairs):
                return None  # genau ein vollständiges Hörbuch angehakt – nichts zu tun
            if _record:
                self._snapshot()
            position = self.groups.index(groups[0])
            jobs = [j for _, j in pairs]
            if ordered:
                rank = {jid: k for k, jid in enumerate(job_ids)}
                jobs.sort(key=lambda j: rank[j.job_id])
            for g, j in pairs:
                g.jobs.remove(j)
            new = QueueGroup(title=title.strip() or series.series_name([j.episode for j in jobs]), jobs=jobs)
            self.groups.insert(position, new)
            self.groups = [g for g in self.groups if g.jobs]
            for g in groups:  # verbliebene Hörbücher dürfen neu starten
                if g.jobs:
                    g.state, g.attempts, g.error, g.retry_after = GroupState.WAITING, 0, "", 0.0
            self.save()
            return new

    def split_jobs(self, job_ids: list[str]) -> int:
        """Angehakte Sendungen aus Serien herauslösen – jede wird ein eigenes Hörbuch.

        :return: Anzahl neu entstandener Einzel-Hörbücher
        """
        with self.lock:
            n = 0
            if any(self._editable(g) and len(g.jobs) > 1 for g, _ in self._locate(job_ids)):
                self._snapshot()
            for g, j in self._locate(job_ids):
                if not self._editable(g) or len(g.jobs) < 2:
                    continue
                g.jobs.remove(j)
                self.groups.insert(self.groups.index(g) + 1 + n, QueueGroup(title=j.episode.title, jobs=[j]))
                g.state, g.attempts, g.error, g.retry_after = GroupState.WAITING, 0, "", 0.0
                n += 1
            if n:
                self.save()
            return n

    def remove_jobs(self, job_ids: list[str]) -> tuple[int, int]:
        """Angehakte Sendungen entfernen (fertige Hörbücher: nur aus der Liste).

        :return: (entfernt, übersprungen weil gerade in Bearbeitung)
        """
        with self.lock:
            removed = skipped = 0
            if any(not self.is_active(g) for g, _ in self._locate(job_ids)):
                self._snapshot()
            for g, j in self._locate(job_ids):
                if self.is_active(g):
                    skipped += 1
                    continue
                g.jobs.remove(j)
                if g.state != GroupState.DONE:
                    safe_fs.remove_tree(self.work_dir / "jobs" / j.job_id, self.work_dir)
                removed += 1
            for g in [g for g in self.groups if not g.jobs]:
                safe_fs.remove_tree(self.work_dir / "groups" / g.id, self.work_dir)
            self.groups = [g for g in self.groups if g.jobs]
            if removed:
                self.save()
            return removed, skipped

    def group_of(self, job_id: str) -> QueueGroup | None:
        return next((g for g in self.groups for j in g.jobs if j.job_id == job_id), None)

    # -- Verschieben (Drag & Drop, ⌥↑/⌥↓) ---------------------------------
    def move_group_to(self, gid: str, index: int) -> bool:
        """Hörbuch an Position ``index`` (bezogen auf die Liste *ohne* dieses Hörbuch) verschieben."""
        with self.lock:
            g = self.find_group(gid)
            if g is None:
                return False
            i = self.groups.index(g)
            rest = [x for x in self.groups if x is not g]
            index = max(0, min(len(rest), index))
            if index == i:
                return False
            self._snapshot()
            rest.insert(index, g)
            self.groups = rest
            self.save()
            return True

    def move_job_to(self, job_id: str, target_gid: str, index: int) -> bool:
        """Sendung in ein (anderes oder dasselbe) Hörbuch an Position ``index`` verschieben.

        ``index`` bezieht sich auf die Folgenliste des Ziels *ohne* die bewegte Sendung.
        Gesperrt sind fertige und gerade bearbeitete Hörbücher (Quelle und Ziel).
        """
        with self.lock:
            src = self.group_of(job_id)
            dst = self.find_group(target_gid)
            if src is None or dst is None or not self._editable(src) or not self._editable(dst):
                return False
            job = next(j for j in src.jobs if j.job_id == job_id)
            rest = [j for j in dst.jobs if j is not job]
            index = max(0, min(len(rest), index))
            if src is dst and dst.jobs.index(job) == index:
                return False
            self._snapshot()
            src.jobs.remove(job)
            rest.insert(index, job)
            dst.jobs = rest
            for g in (src, dst):
                g.state, g.attempts, g.error, g.retry_after = GroupState.WAITING, 0, "", 0.0
            self.groups = [g for g in self.groups if g.jobs]
            self.save()
            return True

    def move_job_to_new_group(self, job_id: str, index: int) -> bool:
        """Sendung aus ihrem Hörbuch lösen und als eigenes Hörbuch an Position ``index`` einfügen."""
        with self.lock:
            src = self.group_of(job_id)
            if src is None or not self._editable(src):
                return False
            if len(src.jobs) == 1:  # ist schon ein Einzel-Hörbuch → nur verschieben
                return self.move_group_to(src.id, index if index <= self.groups.index(src) else index - 1)
            self._snapshot()
            job = next(j for j in src.jobs if j.job_id == job_id)
            src.jobs.remove(job)
            src.state, src.attempts, src.error, src.retry_after = GroupState.WAITING, 0, "", 0.0
            self.groups.insert(max(0, min(len(self.groups), index)), QueueGroup(title=job.episode.title, jobs=[job]))
            self.save()
            return True

    # -- Serienerkennung ----------------------------------------------------
    def series_candidates(self, job_ids: list[str] | None = None) -> list[tuple[str, Episode]]:
        """Sendungen, die die Serienerkennung umgruppieren darf.

        Nur offene, nicht aktive Hörbücher. Bestehende Mehrfolgen-Hörbücher
        werden mitsortiert, aber nicht zerlegt – deshalb kommen ihre Folgen
        nur dann in Frage, wenn alle dasselbe Thema haben.
        """
        wanted = set(job_ids) if job_ids else None
        out: list[tuple[str, Episode]] = []
        with self.lock:
            for g in self.groups:
                if not self._editable(g):
                    continue
                if len(g.jobs) > 1 and len({j.episode.topic for j in g.jobs}) > 1:
                    continue
                for j in g.jobs:
                    if wanted is None or j.job_id in wanted:
                        out.append((j.job_id, j.episode))
        return out

    def apply_series(self, proposals: list) -> int:
        """Angenommene Serienvorschläge umsetzen (ein Rückgängig-Schritt für alle).

        :param proposals: ``series.SeriesProposal``-Objekte (Titel ggf. vom Benutzer geändert)
        :return: Anzahl gebildeter bzw. neu sortierter Hörbücher
        """
        with self.lock:
            if not proposals:
                return 0
            self._snapshot()
            n = 0
            for p in proposals:
                ids = p.job_ids
                groups = {id(self.group_of(j)) for j in ids}
                g = self.group_of(ids[0]) if ids else None
                if g is not None and len(groups) == 1 and len(g.jobs) == len(ids):
                    rank = {jid: k for k, jid in enumerate(ids)}
                    g.jobs.sort(key=lambda j: rank[j.job_id])  # schon ein Hörbuch → nur sortieren
                    g.title = p.title
                    n += 1
                elif self.merge_jobs(ids, p.title, ordered=True, _record=False) is not None:
                    n += 1
            self.save()
            return n

    # -- Rückgängig ---------------------------------------------------------
    UNDO_DEPTH = 30

    def _snapshot(self) -> None:
        """Aktuelle Struktur für „Rückgängig“ merken (vor jeder Strukturänderung aufrufen)."""
        self._undo.append([group_to_dict(g) for g in self.groups])
        del self._undo[: -self.UNDO_DEPTH]

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    def undo(self) -> tuple[bool, str]:
        """Letzte Strukturänderung zurücknehmen.

        Fortschritt bleibt erhalten: Noch vorhandene Sendungen werden mit ihrem
        aktuellen Bearbeitungsstand übernommen. Inzwischen entfernte Sendungen
        kommen als „wartet“ zurück (ihre Zwischendateien waren gelöscht).
        Hörbücher, die gerade bearbeitet werden, dürfen sich dabei nicht ändern.

        :return: (Erfolg, Meldung)
        """
        with self.lock:
            if not self._undo:
                return False, "Nichts rückgängig zu machen."
            snap = self._undo[-1]
            current = {j.job_id: j for g in self.groups for j in g.jobs}
            current_groups = {g.id: g for g in self.groups}
            snap_groups = [group_from_dict(d) for d in snap]
            snap_by_id = {g.id: g for g in snap_groups}
            for g in self.groups:
                if self.is_active(g):
                    old = snap_by_id.get(g.id)
                    if old is None or [j.job_id for j in old.jobs] != [j.job_id for j in g.jobs]:
                        return False, f"„{g.title}“ wird gerade bearbeitet – Rückgängig ist erst nach dem Anhalten möglich."
            self._undo.pop()
            restored: list[QueueGroup] = []
            used: set[str] = set()
            for old in snap_groups:
                if old.state == GroupState.DONE and old.id not in current_groups:
                    restored.append(old)  # ausgeblendetes fertiges Hörbuch zurückholen
                    continue
                jobs = []
                for j in old.jobs:
                    if j.job_id in current:
                        jobs.append(current[j.job_id])
                    else:
                        jobs.append(EpisodeJob(j.episode))  # war entfernt → neu beginnen
                    used.add(j.job_id)
                cur = current_groups.get(old.id)
                if cur is not None:
                    cur.title, cur.jobs = old.title, jobs
                    restored.append(cur)
                else:
                    old.jobs = jobs
                    old.state, old.attempts, old.error, old.retry_after = GroupState.WAITING, 0, "", 0.0
                    restored.append(old)
            # Seit der Momentaufnahme neu hinzugekommene Sendungen behalten.
            for g in self.groups:
                new_jobs = [j for j in g.jobs if j.job_id not in used]
                if new_jobs and all(r is not g for r in restored):
                    g.jobs = new_jobs
                    restored.append(g)
            self.groups = [g for g in restored if g.jobs]
            self.save()
            return True, "Letzte Änderung rückgängig gemacht."

    def retry(self, gids: list[str] | None = None) -> int:
        """Fehlgeschlagene Einträge (alle oder die angegebenen Gruppen) zurücksetzen."""
        n = 0
        with self.lock:
            for g in self.groups:
                if gids is not None and g.id not in gids:
                    continue
                for j in g.jobs:
                    if j.state == EpisodeState.FAILED:
                        j.state = EpisodeState.DOWNLOADED if _video_exists(self, j) else (
                            EpisodeState.READY if j.audio_file and (self.job_dir(j) / j.audio_file).exists()
                            else EpisodeState.PENDING)
                        j.attempts, j.error, j.retry_after = 0, "", 0.0
                        n += 1
                    elif j.attempts:
                        j.attempts, j.retry_after = 0, 0.0
                if g.state == GroupState.FAILED:
                    g.state, g.attempts, g.error, g.retry_after = GroupState.WAITING, 0, "", 0.0
                    n += 1
            self.save()
        return n

    def clear_done(self) -> None:
        with self.lock:
            if any(g.state == GroupState.DONE for g in self.groups):
                self._snapshot()
            self.groups = [g for g in self.groups if g.state != GroupState.DONE]
            self.save()

    def has_open_work(self) -> bool:
        with self.lock:
            return any(g.state in (GroupState.WAITING, GroupState.ENCODING) for g in self.groups)


def _video_path(store: QueueStore, j: EpisodeJob) -> Path | None:
    """Videodatei einer Sendung: eigenes Original bzw. Download im Arbeitsordner (``None`` = keins)."""
    if j.episode.is_local:
        return Path(j.episode.local_path)
    return store.job_dir(j) / j.video_file if j.video_file else None


def _video_exists(store: QueueStore, j: EpisodeJob) -> bool:
    path = _video_path(store, j)
    if path is None or (j.episode.is_local and not j.assets_done):
        return False
    return path.is_file()


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


class Pipeline:
    """Steuert die beiden Arbeits-Threads."""

    def __init__(self, store: QueueStore, settings: Callable[[], Settings], sink: EventSink):
        self.store = store
        self.settings = settings
        self.sink = sink
        self.cancel = threading.Event()
        self._threads: list[threading.Thread] = []
        self._last_progress = 0.0
        self._downloads_finished = threading.Event()

    # -- Steuerung ----------------------------------------------------------
    @property
    def running(self) -> bool:
        return any(t.is_alive() for t in self._threads)

    def start(self) -> None:
        if self.running:
            return
        self.cancel.clear()
        self._downloads_finished.clear()
        self._threads = [
            threading.Thread(target=self._guard, args=(self._download_loop,), name="Download", daemon=True),
            threading.Thread(target=self._guard, args=(self._process_loop,), name="Verarbeitung", daemon=True),
        ]
        for t in self._threads:
            t.start()
        log.info("Pipeline gestartet")

    def stop(self) -> None:
        """Laufende Schritte abbrechen; Zustände werden auf stabile Werte zurückgesetzt."""
        self.cancel.set()
        log.info("Pipeline wird angehalten")

    def _guard(self, fn) -> None:
        try:
            fn()
        except Exception as e:  # darf nie passieren – aber niemals still sterben
            log.exception("Unerwarteter Fehler im Thread")
            self.sink(Event("error", text=f"Interner Fehler: {e}"))
        finally:
            if threading.current_thread().name == "Download":
                self._downloads_finished.set()
            if not any(t.is_alive() and t is not threading.current_thread() for t in self._threads):
                self.sink(Event("idle"))

    # -- Hilfen -------------------------------------------------------------
    def _changed(self, g: QueueGroup | None = None, j: EpisodeJob | None = None) -> None:
        self.store.save()
        self.sink(Event("changed", g.id if g else "", j.job_id if j else ""))

    def _progress(self, g: QueueGroup, j: EpisodeJob | None, text: str, fraction: float) -> None:
        now = time.monotonic()
        if j is not None:
            j.progress = fraction
        if now - self._last_progress > 0.25 or fraction >= 1.0 or fraction == 0.0:
            self._last_progress = now
            self.sink(Event("progress", g.id, j.job_id if j else "", text, fraction))

    def _sleep(self, seconds: float) -> bool:
        """Unterbrechbares Warten. ``False``, wenn abgebrochen wurde."""
        return not self.cancel.wait(seconds)

    def _fail_job(self, g: QueueGroup, j: EpisodeJob, exc: Exception) -> None:
        s = self.settings()
        j.attempts += 1
        j.error = str(exc) or exc.__class__.__name__
        log.error("Fehler bei „%s“ (Versuch %d/%d): %s\n%s", j.episode.title, j.attempts, s.max_retries,
                  j.error, traceback.format_exc())
        if j.attempts >= s.max_retries:
            j.state = EpisodeState.FAILED
            self.sink(Event("error", g.id, j.job_id, f"„{j.episode.title}“ fehlgeschlagen: {j.error}"))
        else:
            j.state = j.stable_state
            j.retry_after = time.time() + RETRY_BASE_DELAY * j.attempts
            self.sink(Event("message", g.id, j.job_id,
                            f"„{j.episode.title}“: Fehler, neuer Versuch in {RETRY_BASE_DELAY * j.attempts} s"))
        self._changed(g, j)

    # -- Auswahl der nächsten Aufgabe --------------------------------------
    def _next_download(self) -> tuple[QueueGroup, EpisodeJob] | None:
        with self.store.lock:
            backlog = sum(1 for g in self.store.groups for j in g.jobs if j.state == EpisodeState.DOWNLOADED)
            if backlog >= MAX_VIDEO_BACKLOG:
                return None
            now = time.time()
            for g in self.store.groups:
                if g.state != GroupState.WAITING:
                    continue
                for j in g.jobs:
                    if j.state == EpisodeState.PENDING and j.retry_after <= now:
                        return g, j
        return None

    def _pending_downloads(self) -> bool:
        with self.store.lock:
            return any(j.state in (EpisodeState.PENDING, EpisodeState.DOWNLOADING)
                       for g in self.store.groups if g.state == GroupState.WAITING for j in g.jobs)

    def _next_process(self):
        with self.store.lock:
            now = time.time()
            for g in self.store.groups:
                if g.state != GroupState.WAITING:
                    continue
                for j in g.jobs:
                    if j.state == EpisodeState.DOWNLOADED and j.retry_after <= now:
                        return "episode", g, j
                if g.all_ready and g.retry_after <= now:
                    return "group", g, None
        return None

    def _work_remaining(self) -> bool:
        """Gibt es noch etwas, das ohne Benutzereingriff erledigt werden kann?"""
        with self.store.lock:
            for g in self.store.groups:
                if g.state not in (GroupState.WAITING, GroupState.ENCODING):
                    continue
                if any(j.state == EpisodeState.FAILED for j in g.jobs):
                    # Gruppe blockiert, aber andere Folgen dürfen noch vorbereitet werden.
                    if any(j.state not in (EpisodeState.FAILED, EpisodeState.READY) for j in g.jobs):
                        return True
                    continue
                return True
        return False

    # -- Download-Thread ---------------------------------------------------
    def _download_loop(self) -> None:
        while not self.cancel.is_set():
            item = self._next_download()
            if item is None:
                if not self._pending_downloads():
                    return  # nichts mehr zu laden
                if not self._sleep(1.0):
                    return
                continue
            g, j = item
            try:
                self._download(g, j)
            except Cancelled:
                j.state = j.stable_state
                self._changed(g, j)
                return
            except Exception as e:
                self._fail_job(g, j, e)

    def _download(self, g: QueueGroup, j: EpisodeJob) -> None:
        ep = j.episode
        d = self.store.job_dir(j)
        j.state, j.progress, j.error = EpisodeState.DOWNLOADING, 0.0, ""
        self._changed(g, j)
        if ep.is_local:
            self._prepare_local(g, j, d)
            return

        if not j.assets_done:
            self._progress(g, j, "Untertitel und Bilder", 0.0)
            sub = downloader.download_subtitle(ep.url_subtitle)
            if sub:
                (d / "subtitle.txt").write_bytes(sub)
                j.subtitle_file = "subtitle.txt"
            images = webimages.fetch_largest_images(ep.url_website, count=3)
            j.web_images = []
            for i, data in enumerate(images, start=1):
                name = f"web_{i}.img"
                (d / name).write_bytes(data)
                j.web_images.append(name)
            j.assets_done = True
            self.store.save()

        target = d / "video.mp4"
        if not target.exists():
            def prog(f: float):
                self._progress(g, j, "Video herunterladen", f)

            j.video_url_used = downloader.download_video(ep, target, self.cancel, prog,
                                                         url=j.video_url_used or None)
        j.video_file = target.name
        j.state, j.progress, j.attempts, j.retry_after = EpisodeState.DOWNLOADED, 1.0, 0, 0.0
        log.info("Download fertig: %s", ep.title)
        self._changed(g, j)

    def _prepare_local(self, g: QueueGroup, j: EpisodeJob, d: Path) -> None:
        """Eigene Videodatei vorbereiten: Untertitel und Bilder übernehmen, nichts herunterladen."""
        ep = j.episode
        video = Path(ep.local_path)
        if not video.is_file():
            raise FileNotFoundError(local_import.missing_text(video))
        if not j.assets_done:
            self._progress(g, j, "Untertitel und Bilder", 0.0)
            data = local_import.load_subtitle(ep, d, self.cancel)
            if data:
                (d / "subtitle.txt").write_bytes(data)
                j.subtitle_file = "subtitle.txt"
            j.web_images = []
            for i, img in enumerate(local_import.load_images(ep), start=1):
                name = f"web_{i}.img"
                (d / name).write_bytes(img)
                j.web_images.append(name)
            j.assets_done = True
        j.state, j.progress, j.attempts, j.retry_after = EpisodeState.DOWNLOADED, 1.0, 0, 0.0
        log.info("Eigenes Video bereit: %s", ep.title)
        self._changed(g, j)

    # -- Verarbeitungs-Thread ----------------------------------------------
    def _process_loop(self) -> None:
        while not self.cancel.is_set():
            item = self._next_process()
            if item is None:
                if self._downloads_finished.is_set() and not self._pending_downloads():
                    # Keine Downloads mehr – nur noch auf Wiederholungs-Wartezeiten warten?
                    with self.store.lock:
                        waiting = any(
                            (j.state == EpisodeState.DOWNLOADED) or (g.all_ready and g.state == GroupState.WAITING)
                            for g in self.store.groups for j in g.jobs
                        )
                    if not waiting:
                        return
                if not self._sleep(1.0):
                    return
                # Download-Thread ggf. neu starten, falls er wegen Wartezeiten beendet wurde.
                if self._downloads_finished.is_set() and self._next_download() is not None:
                    self._restart_downloader()
                continue
            kind, g, j = item
            try:
                if kind == "episode":
                    self._process_episode(g, j)
                else:
                    self._encode_group(g)
            except Cancelled:
                if j is not None:
                    j.state = j.stable_state
                else:
                    g.state = GroupState.WAITING
                self._changed(g, j)
                return
            except Exception as e:
                if j is not None:
                    self._fail_job(g, j, e)
                else:
                    self._fail_group(g, e)
            # Neue Downloads könnten jetzt erlaubt sein (Backlog kleiner).
            if self._downloads_finished.is_set() and self._next_download() is not None:
                self._restart_downloader()

    def _restart_downloader(self) -> None:
        self._downloads_finished.clear()
        t = threading.Thread(target=self._guard, args=(self._download_loop,), name="Download", daemon=True)
        self._threads.append(t)
        t.start()

    def _fail_group(self, g: QueueGroup, exc: Exception) -> None:
        s = self.settings()
        g.attempts += 1
        g.error = str(exc) or exc.__class__.__name__
        log.error("Fehler beim Erstellen von „%s“ (Versuch %d/%d): %s\n%s", g.title, g.attempts, s.max_retries,
                  g.error, traceback.format_exc())
        if g.attempts >= s.max_retries:
            g.state = GroupState.FAILED
            self.sink(Event("error", g.id, "", f"Hörbuch „{g.title}“ fehlgeschlagen: {g.error}"))
        else:
            g.state = GroupState.WAITING
            g.retry_after = time.time() + RETRY_BASE_DELAY * g.attempts
        self._changed(g)

    # .. Schritt 1: Sendung aufbereiten ...................................
    def _process_episode(self, g: QueueGroup, j: EpisodeJob) -> None:
        s = self.settings()
        ep = j.episode
        d = self.store.job_dir(j)
        video = _video_path(self.store, j)
        if video is None or not video.is_file():
            j.state = EpisodeState.PENDING
            raise FileNotFoundError(local_import.missing_text(video) if ep.is_local else
                                    "Videodatei fehlt – wird neu geladen")
        j.state, j.progress, j.error = EpisodeState.PROCESSING, 0.0, ""
        self._changed(g, j)

        # Original-Videodaten für die Metadaten festhalten.
        info = ffmpeg_tools.probe(video)
        j.video_info = {
            "duration": round(info.duration, 2), "width": info.width, "height": info.height,
            "video_codec": info.video_codec, "audio_codec": info.audio_codec, "audio_channels": info.audio_channels,
            "size": video.stat().st_size,
            # Eigene Videos: Container-Tags können Privates enthalten (z. B. Aufnahmeort) → weglassen
            "container_tags": {} if ep.is_local else info.tags or {},
        }
        if ep.audio_track < len(info.audio_tracks):
            track = info.audio_tracks[ep.audio_track]
            j.video_info.update(audio_codec=track.codec, audio_channels=track.channels)
        if not info.audio_codec:
            raise ffmpeg_tools.ToolError("Die Videodatei enthält keine Tonspur")

        # Untertitel (optional)
        cues: list[subtitles.Cue] = []
        if j.subtitle_file and (d / j.subtitle_file).exists():
            try:
                cues = subtitles.parse_subtitles((d / j.subtitle_file).read_bytes(), info.duration or ep.duration)
            except Exception as e:
                log.warning("Untertitel von „%s“ nicht lesbar: %s", ep.title, e)
        j.transcript = subtitles.transcript(cues)

        # Audio extrahieren (+ Pausenerkennung)
        flac = d / "audio.flac"
        silences = ffmpeg_tools.extract_audio(
            video, flac, info.duration or ep.duration, s.loudnorm, s.mono, self.cancel,
            lambda f, text: self._progress(g, j, text, f * 0.8), dynamic=s.loudnorm_dynamic,
            audio_track=ep.audio_track,
        )
        j.audio_file = flac.name
        j.audio_duration = ffmpeg_tools.probe(flac).duration or info.duration

        # Kapitel berechnen und benennen
        marks = chapmod.compute_chapters(j.audio_duration, s.chapter_minutes, cues, silences)
        j.chapters = []
        for k, (start, name) in enumerate(marks):
            if k == 0:
                # Erstes Kapitel einer Sendung trägt deren Titel (statt Vorspann-Text).
                # Die Folgennummer bei Serien kommt erst beim Kodieren dazu, weil
                # Folgen bis dahin noch umsortiert oder neu gruppiert werden können.
                name = ep.clean_title
            j.chapters.append(ChapterMark(start=start, title=name))

        # Kapitelbilder (Screenshots); das erste Kapitel nutzt bevorzugt das Webseitenbild.
        for k, ch in enumerate(j.chapters):
            self._progress(g, j, "Kapitelbilder", 0.8 + 0.15 * k / max(1, len(j.chapters)))
            img = None
            if k == 0 and j.web_images:
                img = imaging.open_image(d / j.web_images[0])
            else:
                img = self._good_screenshot(video, ch.start, d / f"shot_{k:03d}.png", j.audio_duration)
            if img is not None:
                name = f"chapter_{k:03d}.jpg"
                (d / name).write_bytes(imaging.to_jpeg(imaging.square(img)))
                ch.image = name

        # Cover-Grundlage, falls die Webseite keine Bilder lieferte: Screenshot nach exakt X Sekunden.
        if not j.web_images:
            shot = d / "cover_shot.png"
            if ffmpeg_tools.screenshot(video, min(s.cover_second, max(0.0, j.audio_duration - 1)), shot, self.cancel):
                img = imaging.open_image(shot)
                if imaging.is_mostly_black(img):  # Schwarzbild → etwas später versuchen
                    alt = self._good_screenshot(video, s.cover_second + 5, d / "cover_alt.png", j.audio_duration)
                    if alt is not None:
                        alt.save(shot)
                j.cover_screenshot = shot.name

        # Zusätzliche Videobilder fürs Cover (nur lokal). Die Bildzahl gilt für das
        # ganze Hörbuch; diese Folge bekommt ihren Anteil nach Länge – mit Reserve,
        # damit nach späterem Umgruppieren genug da ist (gekürzt wird beim Kodieren).
        j.cover_frames = []
        quota = self._frame_quota(g, j, s.cover_frame_count)
        if quota > 0:
            j.cover_frames = self._extract_frames(g, j, video, d, j.audio_duration, quota)

        # Heruntergeladenes Video sofort löschen, Zwischenbilder aufräumen. Eigene Videos bleiben
        # unangetastet; gelöscht wird zur Sicherheit ohnehin nur innerhalb des Arbeitsordners.
        if not ep.is_local and safe_fs.is_inside(video, d):
            video.unlink(missing_ok=True)
        for p in d.glob("shot_*.png"):
            p.unlink(missing_ok=True)
        (d / "cover_alt.png").unlink(missing_ok=True)
        j.video_file = ""
        j.state, j.progress, j.attempts, j.retry_after = EpisodeState.READY, 1.0, 0, 0.0
        log.info("Sendung aufbereitet: %s (%d Kapitel)", ep.title, len(j.chapters))
        self._changed(g, j)

    def _frame_quota(self, g: QueueGroup, j: EpisodeJob, total: int) -> int:
        """Anteil dieser Folge an ``total`` Videobildern (inkl. Reserve, höchstens ``total``).

        Für noch nicht aufbereitete Folgen wird die Dauer aus der Mediathek benutzt.
        """
        if total <= 0:
            return 0
        durations = [x.audio_duration or float(x.episode.duration) for x in g.jobs]
        share = allocate_frames(total, durations)[g.jobs.index(j)] if j in g.jobs else total
        return min(total, max(FRAME_MIN_PER_EPISODE, math.ceil(share * FRAME_HEADROOM)))

    def _extract_frames(self, g: QueueGroup, j: EpisodeJob, video: Path, d: Path, duration: float,
                        count: int) -> list[dict]:
        """``count`` Standbilder gleichmäßig über die Sendung verteilt speichern.

        Zeitpunkte: siehe :func:`frame_times` (Anfang/Ende frei, Mindestabstand).
        Ist ein Bild schwarz oder praktisch identisch mit einem bereits behaltenen
        (Bild-Hash-Abstand ≤ ``FRAME_DUPLICATE_DISTANCE``, z. B. Studio-Totale oder
        Einblendetafel), werden Ausweich-Zeitpunkte im *eigenen* Abschnitt probiert
        (``FRAME_RETRY_OFFSETS``). So wird die Zielzahl meist erreicht; bei sehr
        gleichförmigen Sendungen bleiben es ehrlich weniger (Hinweis im Protokoll).
        Die Schwelle ist bewusst streng: Verschiedene Momente mit gleicher
        Kameraeinstellung haben oft Abstand 3–5 und sollen erhalten bleiben.
        Ergebnis: ``frames/f_000.jpg …`` im Arbeitsordner der Sendung; beim
        Erstellen des Hörbuchs wandern sie in den lokalen Cover-Speicher.
        """
        frames_dir = d / "frames"
        safe_fs.remove_tree(frames_dir, d)  # nur unterhalb des Sendungsordners
        frames_dir.mkdir(parents=True, exist_ok=True)
        times, step = frame_times(duration, count)
        kept: list[dict] = []
        hashes: list[int] = []
        tmp = d / "frame_tmp.png"
        replaced = 0
        last = max(0.0, duration - 1)
        for n, t in enumerate(times):
            self._progress(g, j, "Videobilder", 0.95 + 0.05 * n / max(1, len(times)))
            # Kandidaten: Mitte des Abschnitts, dann Ausweichstellen (mind. 2 s entfernt)
            candidates = [t] + [min(last, max(0.0, t + max(2.0, abs(f) * step) * (1 if f > 0 else -1)))
                                for f in FRAME_RETRY_OFFSETS]
            for k, tt in enumerate(candidates):
                if not ffmpeg_tools.screenshot(video, tt, tmp, self.cancel):
                    continue
                img = imaging.open_image(tmp)
                if imaging.is_mostly_black(img):
                    continue
                data = covermod.shrink_jpeg(imaging.to_jpeg(img, quality=90), 1280)
                h = covermod.average_hash(data)
                if h >= 0 and any(bin(h ^ x).count("1") <= FRAME_DUPLICATE_DISTANCE for x in hashes):
                    continue
                if h >= 0:
                    hashes.append(h)
                name = f"frames/f_{len(kept):03d}.jpg"
                (d / name).write_bytes(data)
                kept.append({"file": name, "t": round(tt, 1)})
                replaced += k > 0
                break
        tmp.unlink(missing_ok=True)
        log.info("Videobilder für „%s“: %d von %d gewünscht (%d ersetzt)%s", j.episode.title, len(kept), count,
                 replaced, " – Sendung zu kurz oder zu gleichförmig für mehr" if len(kept) < count else "")
        return kept

    def _good_screenshot(self, video: Path, t: float, out: Path, duration: float):
        """Screenshot bei ``t``; bei Schwarzbild ein paar Sekunden später erneut versuchen."""
        fallback = None  # notfalls auch ein dunkles Bild verwenden
        for offset in (2.0, 8.0, 20.0, 45.0):
            tt = min(t + offset, max(0.0, duration - 1))
            if ffmpeg_tools.screenshot(video, tt, out, self.cancel):
                img = imaging.open_image(out)
                if not imaging.is_mostly_black(img):
                    return img
                fallback = fallback or img
        return fallback

    # .. Schritt 2: Hörbuch erstellen ......................................
    def _encode_group(self, g: QueueGroup) -> None:
        s = self.settings()
        g.state, g.error = GroupState.ENCODING, ""
        self._changed(g)
        gd = self.store.group_dir(g)
        jobs = g.jobs
        first = jobs[0]
        total = sum(j.audio_duration for j in jobs)

        # 1) Audio zusammenfügen und kodieren
        self._progress(g, None, "Audio zusammenfügen", 0.0)
        parts = [self.store.job_dir(j) / j.audio_file for j in jobs]
        for p in parts:
            if not p.exists():
                raise FileNotFoundError(f"Zwischendatei fehlt: {p.name}")
        joined = gd / "joined.flac"
        ffmpeg_tools.concat_audio(parts, joined, self.cancel)
        encoded = gd / "encoded.m4b"
        encoder.encode(joined, encoded, s.codec, s.bitrate_kbps, s.strategy, s.mono, total, self.cancel,
                       lambda f: self._progress(g, None, "Kodieren (HE-AAC)", 0.05 + 0.75 * f))

        # 2) Kapitel inkl. Bilder (Zeiten der Folgen aufaddieren)
        self._progress(g, None, "Kapitel schreiben", 0.85)
        chapter_list: list[mp4chapters.Chapter] = []
        offset = 0.0
        # Bildtexte der Kapitelbilder (siehe chapter_captions): oben „Kapitel Eins: Hörbuchtitel“
        # (durchgehend nummeriert), unten bei Serien der Folgentitel („S1·E2 – Titel“), bei
        # Einzelsendungen der Kapiteltitel. Die Texte werden zusätzlich in der Datei vermerkt,
        # damit der Dialog „Metadaten bearbeiten“ sie anzeigen und ändern kann.
        book_title = self.series_title(g) if g.is_series else first.episode.clean_title
        captions = chapter_captions.CaptionRecord()
        for number, j in enumerate(jobs, start=1):
            jd = self.store.job_dir(j)
            episode = chapter_captions.episode_label(j.episode, number) if g.is_series else None
            for k, ch in enumerate(j.chapters):
                img = (jd / ch.image).read_bytes() if ch.image and (jd / ch.image).exists() else None
                title = ch.title
                if k == 0:
                    # Erstes Kapitel = Sendungstitel. Bei Serien mit der erkannten Folgennummer
                    # („S1·E2 – Titel“), sonst mit der Position im Hörbuch („2. Titel“).
                    if not g.is_series:
                        title = j.episode.clean_title
                    elif series.parse_number(j.episode.title):
                        title = series.chapter_title(j.episode)
                    else:
                        title = f"{number}. {j.episode.clean_title}"
                index = len(chapter_list)
                top = chapter_captions.top_default(index + 1, book_title, s.chapter_image_caption)
                bottom = chapter_captions.bottom_default(index, title, episode, s.chapter_image_caption)
                if img:
                    if not captions.pad:  # Streifenhöhe am noch unbeschrifteten Bild bestimmen
                        captions.pad = covermod.padding_top(imaging.open_image(img))
                    img = covermod.render_strips(img, top, bottom, pad=captions.pad or None, regenerate=False)
                    captions.chapters.append(chapter_captions.ChapterCaption(top, bottom, episode))
                else:  # kein eigenes Bild: write_chapters nimmt das vorherige – dessen Texte sind unbekannt
                    captions.chapters.append(chapter_captions.ChapterCaption(None, None, episode))
                chapter_list.append(mp4chapters.Chapter(offset + ch.start, title, img))
            offset += j.audio_duration
        with_chapters = gd / "chapters.m4b"
        mp4chapters.write_chapters(encoded, with_chapters, chapter_list)

        # 3) Cover + weitere Bilder
        self._progress(g, None, "Cover und Metadaten", 0.9)
        covers, package = self._build_covers(g)
        transcript = "\n\n".join(
            (f"=== {i}. {j.episode.clean_title} ===\n" if g.is_series else "") + j.transcript
            for i, j in enumerate(jobs, start=1) if j.transcript
        )
        tagging.write_tags(with_chapters, g, covers, transcript, album_mode=self.settings().album_field)
        if captions.chapters:
            from mutagen.mp4 import MP4

            m = MP4(with_chapters)
            chapter_captions.write(m.tags, captions)
            m.save()
        if package is not None:  # Texte/Stile der 10 Vorschläge + Kennung des lokalen Cover-Speichers
            from mutagen.mp4 import MP4

            package.cache_id = cover_cache.new_id()
            m = MP4(with_chapters)
            covermod.write_package(m.tags, package)
            m.save()

        # 4) Prüfen: Dauer muss zur Summe der Einzelteile passen.
        from mutagen.mp4 import MP4

        length = MP4(with_chapters).info.length
        if abs(length - total) > 2 + total * 0.005:
            raise ffmpeg_tools.ToolError(f"Prüfung fehlgeschlagen: Dauer {length:.1f}s statt {total:.1f}s")

        # 5) Ins Archiv verschieben
        s.archive_path.mkdir(parents=True, exist_ok=True)
        title = self.series_title(g) if g.is_series else first.episode.title
        out = naming.output_path(s.archive_path, first.episode.topic, title)
        tmp = out.with_suffix(".m4b.tmp")
        shutil.move(str(with_chapters), tmp)
        tmp.replace(out)
        g.output_file = str(out)
        if package is not None:  # Cover-Bilder lokal ablegen (nicht in der Datei)
            try:
                covermod.save_images(cover_cache.cache_root(s.work_path), package, archive_file=out)
            except Exception as e:  # Cover-Daten sind optional – das Hörbuch ist fertig
                log.warning("Cover-Daten konnten nicht gespeichert werden: %s", e)
        g.state = GroupState.DONE
        g.attempts, g.retry_after = 0, 0.0
        log.info("Hörbuch fertig: %s", out)

        # 6) Aufräumen
        safe_fs.remove_tree(gd, self.store.work_dir)
        for j in jobs:
            safe_fs.remove_tree(self.store.work_dir / "jobs" / j.job_id, self.store.work_dir)
        self._changed(g)
        self.sink(Event("finished", g.id, "", str(out), 1.0))

    @staticmethod
    def series_title(g: QueueGroup) -> str:
        """Titel einer Serie für Datei, Tags und Cover.

        Vom Benutzer vergebene Titel bleiben unverändert. Wiederholt der Titel nur
        die Rubrik („Doku & Reportage“, ggf. mit „– Staffel N“), wird stattdessen
        der aus den Folgentiteln abgeleitete Serienname verwendet; gibt es keinen,
        wird der Folgenbereich angehängt („Doku & Reportage – Folgen 1–2“).
        """
        eps = [j.episode for j in g.jobs]
        # Eigene Videos: Der Titel „Serie – Staffel 1“ stammt aus dem Import-Dialog und ist gewollt
        if all(e.is_local for e in eps) or not series.is_generic_title(g.title, eps):
            return g.title
        name = series.series_name(eps)
        if name and not series.is_generic_title(name, eps):
            season = re.search(r"Staffel\s+\d+\s*$", g.title)
            return f"{name} – {season.group(0)}" if season else name
        nums = sorted(n.episode for n in (series.parse_number(e.title) for e in eps) if n)
        rng = f"Folgen {nums[0]}–{nums[-1]}" if len(nums) >= 2 else f"{len(eps)} Folgen"
        return f"{g.title} – {rng}"

    def _cover_content(self, g: QueueGroup) -> covermod.CoverContent:
        """Inhalte des Covers zusammenstellen (Titel, Untertitel, Plakette, Ausgangsbilder).

        * Serie: oben der Serienname, darunter „Staffel 2026 · 5 Folgen“, unten
          der Sender; Plakette mit dem Folgenbereich („E7–E11“, „Teil 1–3“).
        * Einzelsendung: Titel (ohne Thema-Präfix), unten Thema · Sender.
        * Ausgangsbilder: zuerst das **Serienmotiv** (Bild, das bei mehreren Folgen
          vorkommt), dann die übrigen Webseitenbilder (größte zuerst), dann der
          Cover-Screenshot; für die Collage je Folge ein Bild bzw. Kapitelbilder.
        """
        jobs = g.jobs
        first = jobs[0].episode
        channels = ", ".join(dict.fromkeys(
            j.episode.channel for j in jobs if j.episode.channel and j.episode.channel != local_import.DEFAULT_AUTHOR))
        nums = [series.parse_number(j.episode.title) for j in jobs]
        is_ad = any(j.episode.is_audio_description for j in jobs)

        # Bilder je Folge (Webseite, sonst Screenshot)
        per_episode: list[list[bytes]] = []
        for j in jobs:
            jd = self.store.job_dir(j)
            imgs = [(jd / n).read_bytes() for n in j.web_images if (jd / n).exists()]
            if not imgs and j.cover_screenshot and (jd / j.cover_screenshot).exists():
                imgs = [(jd / j.cover_screenshot).read_bytes()]
            per_episode.append(imgs)
        flat = [b for imgs in per_episode for b in imgs]
        motif = covermod.pick_motif(per_episode) if g.is_series else None
        ordered = ([flat[motif]] + [b for i, b in enumerate(flat) if i != motif]) if motif is not None else flat
        if not ordered:  # Notfall: erstes Kapitelbild
            jd = self.store.job_dir(jobs[0])
            ordered = [(jd / c.image).read_bytes() for c in jobs[0].chapters[:1] if c.image and (jd / c.image).exists()]
        sources = [covermod.shrink_jpeg(b, 1600) for b in ordered[:6]]

        collage_raw: list[bytes] = []
        if g.is_series:
            for j, imgs in zip(jobs, per_episode):
                jd = self.store.job_dir(j)
                ch = [(jd / c.image).read_bytes() for c in j.chapters[1:2] if c.image and (jd / c.image).exists()]
                collage_raw += (imgs[:1] or ch)
        else:
            jd = self.store.job_dir(jobs[0])
            collage_raw = per_episode[0] + [(jd / c.image).read_bytes() for c in jobs[0].chapters
                                            if c.image and (jd / c.image).exists()]
        collage = [covermod.shrink_jpeg(b, 700) for b in collage_raw[:9]]

        if g.is_series:
            seasons = {n.season for n in nums if n and n.season is not None}
            subtitle = (f"Staffel {seasons.pop()} · " if len(seasons) == 1 else "") + f"{len(jobs)} Folgen"
            title = self.series_title(g)
            footer = channels if first.topic and first.topic.lower() in title.lower() else \
                " · ".join(x for x in (first.topic, channels) if x)
            numbered = sorted(n.episode for n in nums if n)
            badge = f"{len(jobs)} Folgen"
            if numbered and len(numbered) == len(jobs):
                prefix = "Teil " if any(re.search(r"\bTeil\b", j.episode.title, re.I) for j in jobs) else "E"
                if numbered[0] == numbered[-1]:
                    badge = f"{prefix}{numbered[0]}"
                elif prefix == "E":
                    badge = f"E{numbered[0]}–E{numbered[-1]}"  # „E10–E11“
                else:
                    badge = f"{prefix}{numbered[0]}–{numbered[-1]}"  # „Teil 1–3“
        else:
            subtitle = ""
            title = first.title
            footer = " · ".join(x for x in (first.topic, channels) if x)
            badge = nums[0].label if nums[0] else ""
        return covermod.CoverContent(title=title, topic=first.topic, subtitle=subtitle, footer=footer,
                                     badge=badge, is_ad=is_ad, sources=sources, collage=collage)

    def _collect_frames(self, g: QueueGroup) -> tuple[list[bytes], list[str]]:
        """Videobilder aller Folgen mit Beschriftung („Folge 2 · 10:42“ bzw. „10:42“).

        Die Gesamtzahl wird auf die eingestellte Bildzahl gekürzt und nach Länge
        auf die Folgen verteilt (beim Entnehmen gab es Reserve). Hat eine Folge
        weniger als ihren Anteil, bekommen die anderen deren Rest.
        """
        from .chapters import format_clock

        total = self.settings().cover_frame_count
        available = [[fr for fr in j.cover_frames if (self.store.job_dir(j) / fr["file"]).exists()] for j in g.jobs]
        counts = allocate_frames(total, [j.audio_duration for j in g.jobs])
        # Ungenutzte Plätze (Folge hat zu wenige Bilder) reihum an Folgen mit Überschuss
        spare = sum(max(0, c - len(a)) for c, a in zip(counts, available))
        counts = [min(c, len(a)) for c, a in zip(counts, available)]
        while spare > 0 and any(len(a) > c for c, a in zip(counts, available)):
            for i, a in enumerate(available):
                if spare > 0 and len(a) > counts[i]:
                    counts[i] += 1
                    spare -= 1
        frames, labels = [], []
        for number, (j, avail, c) in enumerate(zip(g.jobs, available, counts), start=1):
            jd = self.store.job_dir(j)
            for fr in pick_evenly(avail, c):
                frames.append((jd / fr["file"]).read_bytes())
                clock = format_clock(fr["t"])
                labels.append(f"Folge {number} · {clock}" if g.is_series else clock)
        return frames, labels

    def _build_covers(self, g: QueueGroup) -> tuple[list[bytes], covermod.CoverPackage | None]:
        """Cover im Standardstil + weitere Webseitenbilder; dazu das Paket für den Cover-Editor."""
        s = self.settings()
        content = self._cover_content(g)
        # Videobilder vorab einbeziehen – die Collage-Vorschläge greifen auf sie zurück
        content.frames, content.frame_labels = self._collect_frames(g)
        default = covermod.CoverStyle.from_json(s.cover_style)
        package = covermod.build_package(content, default, seed=int(g.id[:6], 16) if g.id[:6].isalnum() else 0)
        covers = [covermod.to_jpeg(covermod.render(content, package.style), 90)]
        # Weitere Bilder (ohne Text, quadratisch) – max. 8; das erste Ausgangsbild steckt schon im Cover.
        for data in content.sources[1:9]:
            try:
                covers.append(imaging.to_jpeg(imaging.square(imaging.open_image(data))))
            except Exception as e:
                log.warning("Bild nicht verwendbar: %s", e)
        return covers, package
