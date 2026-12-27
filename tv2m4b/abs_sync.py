"""Abgleich freigegebener Hörbücher mit einer Audiobookshelf-Bibliothek (seit 0.2.15).

Ablauf: ``build_plan`` vergleicht Archiv, Freigaben, gespeicherte Abgleichsdaten und
die Hörbücher der Bibliothek und ordnet jedes Hörbuch genau einer Aktion zu;
``execute`` führt die Aktionen aus. tv2m4b ist führend: Metadaten, Kapitel und Cover
auf dem Server werden bei jedem Übertragen aus der Datei gesetzt.

Wiedererkennung eines Hörbuchs auf dem Server (in dieser Reihenfolge):

1. gespeicherte Item-ID aus der Statusdatei,
2. erwarteter Pfad ``Autor/Serie/<Dateiname ohne .m4b>`` (so lädt tv2m4b hoch),
3. letzter Pfadteil = Dateiname ohne Endung (z. B. Autor/Thema später geändert).

Der Ordner auf dem Server ist nur Ablage: Ändern sich Sender oder Thema, wird weiter in
den **bisherigen** Ordner hochgeladen (aus ``relPath`` des Hörbuchs) und nur die
Anzeige per API geändert. So bleibt das Hörbuch erhalten.

Aktionen
--------
* ``new``      – noch nicht auf dem Server → hochladen, warten bis ABS es kennt, Metadaten setzen.
* ``update``   – lokal geändert (oder auf dem Server verändert) → an Ort und Stelle ersetzen
  (``/api/upload`` mit ``overwrite=true`` ersetzt die Datei; ID, Hörfortschritt, Lesezeichen bleiben),
  neu einlesen, Metadaten/Kapitel/Cover setzen.
* ``current``  – nichts zu tun.
* ``recreate`` – vorhanden, aber nicht an Ort und Stelle ersetzbar (liegt als einzelne Datei
  oder tiefer als ``Autor/Serie/Titel``): nur durch Löschen und neu Anlegen – dabei gehen
  **Hörfortschritt und Lesezeichen verloren**. Nur nach Einzelfreigabe durch den Nutzer.
* ``too_big``  – größer als die Upload-Grenze des Weges über Cloudflare (100 MB) und keine Upload-
  Adresse am Cloudflare vorbei erreichbar: wartet, bis sie es ist (seit 0.2.17).
* ``not_released`` / ``server_only`` – nur Anzeige; auf dem Server wird nie ungefragt gelöscht.

Upload-Wege (seit 0.2.17): ``execute(..., upload_client=…)`` lädt über einen eigenen Client hoch –
den Upload-Benutzer an der Upload-Adresse (z. B. IP im Heimnetz, ohne Grenze) bzw. an der
Hauptadresse. Einlesen, Metadaten, Kapitel und Cover laufen immer über den Admin-Client.
"""

from __future__ import annotations

import logging
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .abs_api import AbsClient, AbsError

log = logging.getLogger(__name__)

TARGET = "abs"
MTIME_TOLERANCE = 2.0  # Sekunden

ACTION_TEXT = {
    "new": "neu – wird hochgeladen",
    "update": "geändert – wird ersetzt",
    "current": "✓ aktuell",
    "recreate": "⚠️ nur durch Löschen und neu Anlegen",
    "too_big": "⏸ zu groß für den Weg über Cloudflare",
    "not_released": "nicht freigegeben",
    "server_only": "nur auf dem Server",
    "unknown": "freigegeben – noch nicht abgeglichen",
}


# ---------------------------------------------------------------------------
# Metadaten aus der Datei
# ---------------------------------------------------------------------------

@dataclass
class BookMeta:
    title: str
    author: str  # Sender
    series: str  # Thema
    sequence: str  # Folge(n), z. B. "2" oder "1-3"
    genres: list[str]
    year: str
    description: str
    duration: float
    chapters: list[tuple[float, str]] = field(default_factory=list)  # (Start, Titel)
    cover: bytes | None = None

    def abs_metadata(self) -> dict:
        """Metadaten für ``PATCH /api/items/:id/media`` (tv2m4b ist führend)."""
        series = {"name": self.series}
        if self.sequence:
            series["sequence"] = self.sequence
        md = {
            "title": self.title, "authors": [{"name": self.author}] if self.author else [], "narrators": [],
            "series": [series] if self.series else [], "genres": self.genres, "publishedYear": self.year,
            "description": self.description, "language": "de", "publisher": self.author,
        }
        return {k: v for k, v in md.items() if v is not None and v != ""}  # Leeres nicht schicken


_RANGE = re.compile(r"\bFolgen?\s+(\d+)\s*[–-]\s*(\d+)", re.I)


def sequence_of(title: str) -> str:
    """Folgennummer für ABS aus dem Titel: „(S01/E02)“ → „2“, „Folgen 1–3“ → „1-3“, sonst leer."""
    from .series import parse_number

    m = _RANGE.search(title)
    if m:
        return f"{int(m.group(1))}-{int(m.group(2))}"
    n = parse_number(title)
    return str(n.episode) if n else ""


def read_meta(path: Path) -> BookMeta:
    """Metadaten, Kapitel und Cover einer tv2m4b-Datei lesen."""
    from mutagen.mp4 import MP4

    from .mp4chapters import read_chapters

    m = MP4(path)
    t = m.tags or {}

    def first(key: str) -> str:
        v = t.get(key)
        return str(v[0]).strip() if v else ""

    title = first("©nam") or path.stem
    cover = bytes(t["covr"][0]) if t.get("covr") else None
    try:
        chapters = [(c.start, c.title) for c in read_chapters(path).chapters]
    except Exception as e:  # ohne Kapitel geht es auch
        log.warning("Kapitel von %s nicht lesbar: %s", path.name, e)
        chapters = []
    return BookMeta(title=title, author=first("©ART") or first("tvnn"), series=first("©grp") or first("tvsh"),
                    sequence=sequence_of(title), genres=[g for g in [first("©gen")] if g], year=first("©day")[:4],
                    description=first("ldes") or first("desc"), duration=float(m.info.length or 0.0),
                    chapters=chapters, cover=cover)


def abs_chapters(meta: BookMeta, server_chapters: list[dict], server_duration: float) -> list[dict]:
    """Kapitel für ``POST /api/items/:id/chapters``.

    Stimmt die Anzahl mit den Kapiteln überein, die ABS selbst aus der Datei gelesen hat,
    werden dessen Zeiten genommen und nur die Titel gesetzt (exakt passend zur Datei).
    Sonst: eigene Startzeiten, Ende = nächster Start bzw. Gesamtdauer laut ABS.
    """
    titles = [t or f"Kapitel {i + 1}" for i, (_, t) in enumerate(meta.chapters)]
    if server_chapters and len(server_chapters) == len(titles):
        return [{"id": i, "start": c["start"], "end": c["end"], "title": titles[i]}
                for i, c in enumerate(server_chapters)]
    end_total = server_duration or meta.duration
    starts = [s for s, _ in meta.chapters]
    return [{"id": i, "start": float(s), "end": float(starts[i + 1] if i + 1 < len(starts) else end_total),
             "title": titles[i]} for i, s in enumerate(starts)]


# ---------------------------------------------------------------------------
# Pfade wie ABS
# ---------------------------------------------------------------------------

def sanitize(part: str) -> str:
    """Wie ``sanitizeFilename`` in ABS (fileUtils.js): so heißen die Ordner auf dem Server."""
    s = unicodedata.normalize("NFC", part).replace(":", " - ", 1)
    s = re.sub(r'[/?<>\\:*|"]', "", s)
    s = re.sub(r"[\x00-\x1f\x80-\x9f]", "", s)
    s = re.sub(r"^\.+$", "", s)
    s = re.sub(r"[\n\r]", "", s)
    s = re.sub(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?$", "", s, flags=re.I)
    s = re.sub(r"[. ]+$", "", s)
    return re.sub(r"\s+", " ", s)


def upload_parts(meta: BookMeta, path: Path) -> tuple[str | None, str | None, str]:
    """(Autor, Serie, Titelordner) für ein **neues** Hörbuch. Titelordner = Dateiname (stabil)."""
    return meta.author or None, meta.series or None, path.stem


def rel_path(parts: tuple[str | None, str | None, str]) -> str:
    return "/".join(sanitize(p) for p in parts if p)


def parts_from_rel_path(rel: str) -> tuple[str | None, str | None, str] | None:
    """Upload-Ziel aus dem Pfad eines vorhandenen Hörbuchs – ``None``, wenn nicht erreichbar.

    ``/api/upload`` legt höchstens ``Autor/Serie/Titel`` an: ein, zwei oder drei Ebenen.
    """
    parts = [p for p in rel.replace("\\", "/").split("/") if p]
    if len(parts) == 1:
        return None, None, parts[0]
    if len(parts) == 2:
        return parts[0], None, parts[1]
    if len(parts) == 3:
        return parts[0], parts[1], parts[2]
    return None


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------

@dataclass
class PlanItem:
    name: str  # Dateiname (lokal) bzw. Pfad auf dem Server (server_only)
    action: str
    path: Path | None = None
    item: dict | None = None  # Hörbuch auf dem Server (Kurzform aus der Bibliotheksliste)
    reason: str = ""
    size: int = 0

    @property
    def text(self) -> str:
        return ACTION_TEXT[self.action] + (f" ({self.reason})" if self.reason else "")


def _match(name: str, path: Path, record: dict, items: list[dict], expected: str, used: set[str]) -> dict | None:
    by_id = {i["id"]: i for i in items}
    if record.get("item_id") in by_id and record["item_id"] not in used:
        return by_id[record["item_id"]]
    for it in items:
        if it["id"] not in used and it.get("relPath", "").replace("\\", "/") == expected:
            return it
    stem = sanitize(path.stem)
    for it in items:
        if it["id"] not in used and it.get("relPath", "").replace("\\", "/").rstrip("/").split("/")[-1] == stem:
            return it
    return None


def build_plan(files: list[Path], released: set[str], records: dict[str, dict], items: list[dict] | None,
               metas: dict[str, BookMeta] | None = None, limit_mb: int | None = None) -> list[PlanItem]:
    """Aktion je Hörbuch bestimmen. ``items`` = Hörbücher der Zielbibliothek (``None`` = nicht abgefragt).

    ``limit_mb``: Upload-Grenze des verfügbaren Weges (Cloudflare ohne erreichbare Upload-Adresse);
    größere Dateien, die übertragen werden müssten, werden ``too_big``.
    """
    plan = _build_plan(files, released, records, items, metas)
    if limit_mb:
        for p in plan:
            if p.action in ("new", "update", "recreate") and p.size > limit_mb * 1_000_000:
                p.reason = (f"{p.size / 1e6:.0f} MB, Grenze {limit_mb} MB – wird übertragen, sobald die Upload-Adresse "
                            "erreichbar ist").replace(".", ",")
                p.action = "too_big"
    return plan


def _build_plan(files: list[Path], released: set[str], records: dict[str, dict], items: list[dict] | None,
                metas: dict[str, BookMeta] | None = None) -> list[PlanItem]:
    metas = metas or {}
    plan: list[PlanItem] = []
    used: set[str] = set()
    for f in files:
        st = f.stat()
        on = f.name in released
        if items is None:
            plan.append(PlanItem(f.name, "unknown" if on else "not_released", f, size=st.st_size))
            continue
        rec = records.get(f.name, {})
        meta = metas.get(f.name)
        expected = rel_path(upload_parts(meta, f)) if meta else ""
        it = _match(f.name, f, rec, items, expected, used)
        if it is not None:
            used.add(it["id"])
        if not on:
            plan.append(PlanItem(f.name, "not_released", f, it, "liegt auf dem Server" if it else "", st.st_size))
            continue
        if it is None:
            plan.append(PlanItem(f.name, "new", f, size=st.st_size))
            continue
        if it.get("isFile") or parts_from_rel_path(it.get("relPath", "")) is None:
            why = "liegt als einzelne Datei" if it.get("isFile") else "liegt tiefer als Autor/Serie/Titel"
            plan.append(PlanItem(f.name, "recreate", f, it, why, st.st_size))
            continue
        unchanged = (rec.get("item_id") == it["id"] and rec.get("size") == st.st_size
                     and abs(float(rec.get("mtime", 0)) - st.st_mtime) <= MTIME_TOLERANCE
                     and (not rec.get("server_size") or rec.get("server_size") == it.get("size")))
        if unchanged:
            plan.append(PlanItem(f.name, "current", f, it, size=st.st_size))
        else:
            reason = ("" if rec.get("item_id") == it["id"] else "schon vorhanden, wird übernommen")
            if rec.get("item_id") == it["id"] and rec.get("size") == st.st_size and rec.get("server_size") \
                    and rec.get("server_size") != it.get("size"):
                reason = "auf dem Server verändert"
            plan.append(PlanItem(f.name, "update", f, it, reason, st.st_size))
    for it in items or []:
        if it["id"] not in used:
            plan.append(PlanItem(it.get("relPath", it["id"]), "server_only", None, it, size=int(it.get("size") or 0)))
    return plan


# ---------------------------------------------------------------------------
# Ausführen
# ---------------------------------------------------------------------------

def push_metadata(client: AbsClient, item_id: str, meta: BookMeta) -> None:
    """Metadaten, Kapitel und Cover aus der Datei setzen (ABS übernimmt sie beim Einlesen nicht)."""
    client.update_metadata(item_id, meta.abs_metadata())
    full = client.item(item_id) or {}
    media = full.get("media", {})
    if meta.chapters:
        client.set_chapters(item_id, abs_chapters(meta, media.get("chapters") or [], float(media.get("duration") or 0)))
    if meta.cover:
        client.upload_cover(item_id, meta.cover)


def wait_for_item(client: AbsClient, library_id: str, path: Path, expected: str, timeout: float = 90.0,
                  sleep=time.sleep) -> dict:
    """Nach dem Hochladen eines **neuen** Hörbuchs warten, bis ABS es kennt (sonst Bibliothek einlesen)."""
    stem = sanitize(path.stem)

    def find():
        for it in client.library_items(library_id):
            rel = it.get("relPath", "").replace("\\", "/")
            if rel == expected or rel.rstrip("/").split("/")[-1] == stem:
                return it
        return None

    end, scanned, waited = time.monotonic() + timeout, False, 0.0
    while True:
        it = find()
        if it:
            return it
        if not scanned and waited >= 6:  # der Ordner-Watcher war nicht schneller → selbst anstoßen
            client.scan_library(library_id)
            scanned = True
        if time.monotonic() > end:
            raise AbsError(f"{path.name}: hochgeladen, aber Audiobookshelf hat das Hörbuch nach {int(timeout)} s noch "
                           "nicht eingelesen. Beim nächsten Abgleich wird es wiedererkannt.")
        sleep(2)
        waited += 2


@dataclass
class Result:
    done: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def execute(client: AbsClient, library_id: str, folder_id: str, plan: list[PlanItem], store, approved: set[str],
            report=None, cancel=None, sleep=time.sleep, upload_client: AbsClient | None = None) -> Result:
    """Plan ausführen. ``recreate`` nur für Dateinamen in ``approved``. ``store`` = ``ReleaseStore``.

    ``upload_client``: Client nur für ``/api/upload`` (Upload-Benutzer, ggf. an der Upload-Adresse);
    ohne ihn lädt der Admin-Client hoch.
    """
    uploader = upload_client or client
    todo = [p for p in plan if p.action in ("new", "update") or (p.action == "recreate" and p.name in approved)]
    res = Result()
    total = sum(p.size for p in todo) or 1
    done_bytes = 0
    for p in todo:
        if cancel is not None and cancel.is_set():
            break

        def prog(frac, p=p, base=done_bytes):
            if report:
                report((base + frac * p.size) / total, p.name)

        try:
            meta = read_meta(p.path)
            if p.action == "recreate":
                log.warning("ABS: %s wird gelöscht und neu angelegt (Hörfortschritt geht verloren)", p.name)
                client.delete_item(p.item["id"])
            if p.action == "update":
                parts = parts_from_rel_path(p.item.get("relPath", ""))
                uploader.upload(library_id, folder_id, p.path, *parts, progress=prog, cancel=cancel, overwrite=True)
                item_id = p.item["id"]
                client.scan_item(item_id)
            else:  # neu (oder nach dem Löschen)
                parts = upload_parts(meta, p.path)
                uploader.upload(library_id, folder_id, p.path, *parts, progress=prog, cancel=cancel)
                if report:
                    report((done_bytes + p.size) / total, f"{p.name} – warte auf Audiobookshelf …")
                item_id = wait_for_item(client, library_id, p.path, rel_path(parts), sleep=sleep)["id"]
            push_metadata(client, item_id, meta)
            full = client.item(item_id) or {}
            st = p.path.stat()
            store.set_record(p.name, TARGET, {
                "item_id": item_id, "library_id": library_id, "rel_path": full.get("relPath", ""),
                "size": st.st_size, "mtime": st.st_mtime, "server_size": full.get("size"),
                "synced_at": datetime.now().isoformat(timespec="seconds")})
            res.done.append(p.name)
            log.info("ABS: %s übertragen (%s)", p.name, p.action)
        except AbsError as e:
            if cancel is not None and cancel.is_set():
                break
            log.error("ABS: %s – %s", p.name, e)
            res.errors.append(f"{p.name}: {e}")
        done_bytes += p.size
    return res
