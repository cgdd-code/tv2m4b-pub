"""Freigaben der Hörbücher für die Abgleichsziele (WebDAV, Audiobookshelf) – Statusdatei im Archivordner.

Hörbücher werden nur abgeglichen, wenn sie für das jeweilige Ziel **freigegeben** sind.
Freigeben ist eine bewusste, manuelle Entscheidung („geprüft und fertig“) und wird
deshalb nicht in der m4b-Datei gespeichert (das würde die Datei ändern und einen
erneuten Upload auslösen), sondern in einer kleinen JSON-Datei im Archivordner:

    <archiv>/.tv2m4b-status.json

Sie liegt im Archiv (nicht im Arbeitsordner), damit sie beim Aufräumen nicht verloren
geht und mit dem Archiv umzieht. Der Punkt am Anfang versteckt sie im Finder; der
Abgleich überträgt ohnehin nur ``*.m4b``.

Aufbau (Version 1)::

    {
      "version": 1,
      "files": {
        "<Dateiname>.m4b": {
          "webdav": {"released": true, "at": "2026-11-17T18:30:00"},
          "abs":    {"released": true, "at": "…",
                     "sync": {"item_id": "…", "rel_path": "…", "size": 123, "mtime": 1.7e9, …}}
        }
      }
    }

Schlüssel ist der **Dateiname**: Er ist im Archiv eindeutig und bleibt auch bei
Titeländerungen gleich (siehe ``editing``). Einträge zu Dateien, die nicht mehr im
Archiv liegen, bleiben erhalten (die Datei könnte zurückkommen); ``prune`` entfernt sie
bei Bedarf. Unbekannte Felder (z. B. Abgleichsdaten späterer Versionen) werden beim
Speichern unverändert mitgeschrieben.

Geschrieben wird sicher: erst eine temporäre Datei, dann ``os.replace``. Ist die Datei
beschädigt, wird sie als ``.defekt`` beiseitegelegt und mit leerem Stand begonnen.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

STATUS_FILE = ".tv2m4b-status.json"
VERSION = 1

#: Abgleichsziele (Schlüssel in der Datei → Anzeigename)
TARGETS = {"webdav": "WebDAV", "abs": "Audiobookshelf"}


class ReleaseStore:
    """Freigaben aller Hörbücher eines Archivordners lesen und ändern."""

    def __init__(self, archive_dir: Path):
        self.archive_dir = Path(archive_dir)
        self.path = self.archive_dir / STATUS_FILE
        self._data: dict = {"version": VERSION, "files": {}}
        self.load()

    # -- Datei -------------------------------------------------------------
    def load(self) -> None:
        """Stand von der Platte lesen (fehlt die Datei: leer)."""
        self._data = {"version": VERSION, "files": {}}
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
                raise ValueError("unerwarteter Aufbau")
            self._data = data
        except (OSError, ValueError) as e:
            broken = self.path.with_name(self.path.name + ".defekt")
            log.error("Statusdatei %s nicht lesbar (%s) – beiseitegelegt als %s", self.path, e, broken.name)
            try:
                os.replace(self.path, broken)
            except OSError:
                pass

    def save(self) -> None:
        """Sicher schreiben (temporäre Datei + Umbenennen)."""
        self.archive_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.path)

    # -- Freigaben ---------------------------------------------------------
    def is_released(self, name: str, target: str) -> bool:
        return bool(self._data["files"].get(name, {}).get(target, {}).get("released"))

    def released(self, target: str) -> set[str]:
        """Dateinamen, die für ``target`` freigegeben sind."""
        return {n for n, e in self._data["files"].items() if e.get(target, {}).get("released")}

    def set_released(self, names, target: str, on: bool, save: bool = True) -> int:
        """Freigabe für ``target`` setzen bzw. zurücknehmen. Rückgabe: Anzahl tatsächlich geänderter Einträge."""
        if target not in TARGETS:
            raise ValueError(f"Unbekanntes Ziel: {target}")
        changed = 0
        now = datetime.now().isoformat(timespec="seconds")
        for name in names:
            entry = self._data["files"].setdefault(name, {})
            tgt = entry.setdefault(target, {})
            if bool(tgt.get("released")) != on:
                tgt["released"] = on
                tgt["at"] = now
                changed += 1
        if changed:
            log.info("Freigabe %s %s: %d Hörbuch/Hörbücher", TARGETS[target], "erteilt" if on else "zurückgenommen",
                     changed)
            if save:
                self.save()
        return changed

    # -- Abgleichsdaten je Ziel (z. B. ABS: Item-ID, Pfad, Größe beim Hochladen) -------------
    def record(self, name: str, target: str) -> dict:
        """Abgleichsdaten (ohne ``released``/``at``) – leer, wenn noch nie abgeglichen."""
        entry = self._data["files"].get(name, {}).get(target, {})
        return {k: v for k, v in entry.get("sync", {}).items()}

    def set_record(self, name: str, target: str, data: dict | None, save: bool = True) -> None:
        """Abgleichsdaten setzen (``None`` = löschen); die Freigabe bleibt unberührt."""
        tgt = self._data["files"].setdefault(name, {}).setdefault(target, {})
        if data:
            tgt["sync"] = dict(data)
        else:
            tgt.pop("sync", None)
        if save:
            self.save()

    def prune(self, existing: set[str]) -> int:
        """Einträge zu Dateien entfernen, die nicht in ``existing`` vorkommen."""
        gone = [n for n in self._data["files"] if n not in existing]
        for n in gone:
            del self._data["files"][n]
        if gone:
            self.save()
        return len(gone)
