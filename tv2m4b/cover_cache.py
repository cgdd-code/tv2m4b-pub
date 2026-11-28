"""Lokaler Speicher für Cover-Bilder („Cover-Daten“) – außerhalb der M4B-Datei.

Warum lokal?
------------
Ausgangsbilder, Collagebilder und Videobilder sind mehrere MB groß. In der
Hörbuchdatei würden sie Speicherplatz auf Abspielgeräten und beim WebDAV-
Upload kosten. In der Datei bleiben nur die *Texte und Stile* des Covers
(wenige KB) sowie eine **Kennung**, über die der Cover-Editor die lokalen
Bilder wiederfindet – auch wenn die Datei umbenannt wurde.

Aufbau
------
::

    <arbeit>/cover/<kennung>/
    ├── meta.json        Archivdatei (Pfad/Name), Archivordner, Erstellungsdatum, Bildbeschriftungen
    ├── sources/000.jpg  Ausgangsbilder (Webseitenbilder, max. 1600 px)
    ├── collage/000.jpg  Bilder für die automatische Collage (max. 700 px)
    ├── frames/000.jpg   Videobilder (alle N Sekunden, max. 1280 px)
    └── variants/000.jpg Vorschaubilder der 10 Vorschläge (nur zur Beschleunigung)

Lebensdauer
-----------
Die Daten bleiben erhalten, solange die zugehörige Hörbuchdatei im Archiv
existiert. Verschwindet sie, werden die Daten beim nächsten Aktualisieren des
Archivs gelöscht – aber nur, wenn der in ``meta.json`` vermerkte Archivordner
der aktuelle ist (so gehen beim Wechsel des Archivordners keine Daten
verloren). Zusätzlich gibt es im Archiv „Cover-Daten aufräumen“.

Ohne lokale Daten (anderer Mac, aufgeräumt) funktioniert der Editor weiter:
Er nutzt dann die Bilder aus der Datei (Cover, Zusatzbilder, Kapitelbilder).
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .safe_fs import is_safe_id, remove_tree

log = logging.getLogger(__name__)

TAG_KEY = "----:com.tv2m4b:cover_cache_id"
KINDS = ("sources", "collage", "frames", "variants")


def cache_root(work_dir: Path) -> Path:
    return work_dir / "cover"


def new_id() -> str:
    return uuid.uuid4().hex[:16]


@dataclass
class CacheEntry:
    """Inhalt eines Cache-Ordners."""

    cache_id: str
    path: Path
    sources: list[bytes] = field(default_factory=list)
    collage: list[bytes] = field(default_factory=list)
    frames: list[bytes] = field(default_factory=list)
    frame_labels: list[str] = field(default_factory=list)
    variants: list[bytes] = field(default_factory=list)
    meta: dict = field(default_factory=dict)


def write(root: Path, cache_id: str, *, sources=(), collage=(), frames=(), frame_labels=(), variants=(),
          archive_file: Path | None = None) -> Path:
    """Cache-Ordner (neu) schreiben. Vorhandene Bilder einer Art werden ersetzt."""
    if not is_safe_id(cache_id):  # Kennung stammt evtl. aus einer fremden Datei
        raise ValueError(f"Ungültige Cover-Kennung: {cache_id!r}")
    d = root / cache_id
    for kind, images in (("sources", sources), ("collage", collage), ("frames", frames), ("variants", variants)):
        if not images:
            continue
        kd = d / kind
        remove_tree(kd, root)
        kd.mkdir(parents=True, exist_ok=True)
        for i, data in enumerate(images):
            (kd / f"{i:03d}.jpg").write_bytes(data)
    meta = read_meta(d)
    meta.setdefault("created", datetime.now().isoformat(timespec="seconds"))
    if frame_labels:
        meta["frame_labels"] = list(frame_labels)
    if archive_file is not None:
        meta["archive_file"] = str(archive_file)
        meta["archive_dir"] = str(archive_file.parent)
    d.mkdir(parents=True, exist_ok=True)
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return d


def read_meta(d: Path) -> dict:
    try:
        return json.loads((d / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def read(root: Path, cache_id: str) -> CacheEntry | None:
    """Cache lesen (``None``, wenn nicht vorhanden)."""
    if not is_safe_id(cache_id):
        return None
    d = root / cache_id
    if not d.is_dir():
        return None
    entry = CacheEntry(cache_id, d, meta=read_meta(d))
    for kind in KINDS:
        kd = d / kind
        if kd.is_dir():
            setattr(entry, kind, [p.read_bytes() for p in sorted(kd.glob("*.jpg"))])
    entry.frame_labels = list(entry.meta.get("frame_labels", []))
    return entry


def size_of(d: Path) -> int:
    return sum(p.stat().st_size for p in d.rglob("*") if p.is_file())


def read_cache_id(path: Path) -> str:
    """Kennung des lokalen Cover-Speichers aus einer M4B-Datei lesen ('' wenn keine)."""
    try:
        from mutagen.mp4 import MP4

        v = (MP4(path).tags or {}).get(TAG_KEY)
        value = bytes(v[0]).decode("utf-8") if v else ""
        return value if is_safe_id(value) else ""
    except Exception:
        return ""


@dataclass
class CleanupReport:
    orphans: list[Path] = field(default_factory=list)  # gehören zu keiner Archivdatei mehr
    kept: int = 0
    orphan_bytes: int = 0
    total_bytes: int = 0


def find_orphans(root: Path, archive_files: list[Path], only_archive_dir: Path | None = None) -> CleanupReport:
    """Cache-Ordner ohne zugehörige Archivdatei ermitteln.

    :param only_archive_dir: nur Einträge berücksichtigen, deren vermerkter
        Archivordner dieser ist (Schutz beim Wechsel des Archivordners)
    """
    rep = CleanupReport()
    if not root.is_dir():
        return rep
    referenced = {cid for cid in (read_cache_id(f) for f in archive_files) if cid}
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        size = size_of(d)
        rep.total_bytes += size
        if d.name in referenced:
            rep.kept += 1
            continue
        if only_archive_dir is not None:
            meta_dir = read_meta(d).get("archive_dir")
            if not meta_dir or Path(meta_dir).resolve() != only_archive_dir.resolve():
                rep.kept += 1
                continue
        rep.orphans.append(d)
        rep.orphan_bytes += size
    return rep


def delete(paths: list[Path]) -> None:
    for d in paths:
        if not remove_tree(d, d.parent):  # nur Unterordner des Cover-Speichers
            continue
        log.info("Cover-Daten gelöscht: %s", d.name)
