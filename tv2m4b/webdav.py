"""Minimaler WebDAV-Client: Verbindung testen, Ordner anlegen, Dateien auflisten und hochladen.

Verwendete WebDAV-Methoden:

* ``PROPFIND`` (Depth 1): Inhalt des Zielordners inkl. Dateigrößen und Änderungszeit.
* ``MKCOL``: Zielordner (rekursiv) anlegen.
* ``PUT``: Datei hochladen (gestreamt, mit Fortschritt).

„Bereits vorhanden“ heißt: gleicher Dateiname, gleiche Größe **und** die
lokale Datei ist nicht neuer als die am Ziel. Eine Datei mit anderer Größe
(z. B. abgebrochener Upload) oder eine lokal später geänderte Datei (neues
Cover, „Album-Feld aktualisieren“ – dabei bleibt die Größe oft gleich, weil
mutagen freien Platz in der Datei nutzt) wird erneut hochgeladen.

Hinweis Koofr: Für WebDAV muss in den Koofr-Einstellungen ein
**App-Passwort** erzeugt werden; das normale Login-Passwort funktioniert nicht.
"""

from __future__ import annotations

import logging
import threading
import xml.etree.ElementTree as ET
from pathlib import Path
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Callable
from urllib.parse import quote, unquote, urlparse

import httpx

from .mvw_api import USER_AGENT

log = logging.getLogger(__name__)

_PROPFIND_BODY = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<d:propfind xmlns:d="DAV:"><d:prop><d:getcontentlength/><d:getlastmodified/><d:resourcetype/>'
    '</d:prop></d:propfind>'
)

#: Toleranz beim Zeitvergleich (Uhren von Mac und Server, Rundung auf Sekunden)
MTIME_TOLERANCE = 5.0


@dataclass(frozen=True)
class RemoteFile:
    """Eine Datei am WebDAV-Ziel: Größe in Bytes, Änderungszeit (Unix-Zeit, 0 = unbekannt)."""

    size: int
    mtime: float = 0.0


def _parse_http_date(text: str) -> float:
    """``getlastmodified`` (RFC 1123, z. B. „Sat, 14 Nov 2026 10:00:00 GMT“) → Unix-Zeit; 0 bei Fehlern."""
    try:
        return parsedate_to_datetime(text).timestamp() if text else 0.0
    except (TypeError, ValueError):
        return 0.0


class WebDavError(Exception):
    pass


class WebDavClient:
    def __init__(self, url: str, user: str, password: str, target_dir: str, timeout: float = 60.0):
        self.base = url.rstrip("/")
        self.target = "/".join(quote(p) for p in target_dir.strip("/").split("/") if p)
        self._client = httpx.Client(
            auth=(user, password) if user else None,
            timeout=httpx.Timeout(timeout, write=300.0),
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ------------------------------------------------------------------
    def _url(self, *parts: str) -> str:
        segs = [self.base] + ([self.target] if self.target else []) + [quote(p) for p in parts]
        return "/".join(segs)

    def _check(self, r: httpx.Response, what: str) -> None:
        if r.status_code == 401:
            raise WebDavError("Anmeldung fehlgeschlagen (Benutzername/Passwort prüfen; bei Koofr ein App-Passwort verwenden)")
        if r.status_code >= 400:
            raise WebDavError(f"{what}: HTTP {r.status_code}")

    def test(self) -> str:
        """Verbindung prüfen; liefert eine kurze Erfolgsmeldung oder wirft ``WebDavError``."""
        try:
            r = self._client.request("PROPFIND", self.base + "/", headers={"Depth": "0"}, content=_PROPFIND_BODY)
        except httpx.HTTPError as e:
            raise WebDavError(f"Server nicht erreichbar: {e}") from e
        self._check(r, "Verbindungstest")
        self.ensure_dir()
        files = self.list_files()
        return f"Verbindung OK – Zielordner enthält {len(files)} Datei(en)."

    def ensure_dir(self) -> None:
        """Zielordner Ebene für Ebene anlegen (MKCOL auf vorhandene Ordner ist harmlos)."""
        if not self.target:
            return
        path = self.base
        for part in self.target.split("/"):
            path = f"{path}/{part}"
            r = self._client.request("PROPFIND", path + "/", headers={"Depth": "0"}, content=_PROPFIND_BODY)
            if r.status_code == 404:
                r = self._client.request("MKCOL", path + "/")
                if r.status_code not in (201, 405):  # 405 = existiert bereits
                    self._check(r, f"Ordner {unquote(part)} anlegen")
            else:
                self._check(r, "Ordner prüfen")

    def list_files(self) -> dict[str, RemoteFile]:
        """Dateien im Zielordner: Name → ``RemoteFile`` (Größe, Änderungszeit)."""
        r = self._client.request("PROPFIND", self._url() + "/", headers={"Depth": "1"}, content=_PROPFIND_BODY)
        if r.status_code == 404:
            return {}
        self._check(r, "Ordner auflisten")
        result: dict[str, RemoteFile] = {}
        root = ET.fromstring(r.content)
        own = urlparse(self._url() + "/").path.rstrip("/")
        for resp in root.iter("{DAV:}response"):
            href = resp.findtext("{DAV:}href") or ""
            path = urlparse(href).path.rstrip("/")
            if unquote(path) == unquote(own):
                continue
            if resp.find(".//{DAV:}resourcetype/{DAV:}collection") is not None:
                continue
            size_txt = resp.findtext(".//{DAV:}getcontentlength") or "0"
            mtime = _parse_http_date(resp.findtext(".//{DAV:}getlastmodified") or "")
            result[unquote(path.rsplit("/", 1)[-1])] = RemoteFile(int(size_txt or 0), mtime)
        return result

    def upload(self, file: Path, cancel: threading.Event | None = None,
               progress: Callable[[float], None] | None = None) -> None:
        """Datei per PUT hochladen (gestreamt)."""
        total = file.stat().st_size

        def body():
            sent = 0
            with open(file, "rb") as fh:
                while True:
                    if cancel is not None and cancel.is_set():
                        raise WebDavError("Upload abgebrochen")
                    chunk = fh.read(1024 * 512)
                    if not chunk:
                        break
                    sent += len(chunk)
                    if progress:
                        progress(sent / total if total else 1.0)
                    yield chunk

        r = self._client.put(self._url(file.name), content=body(),
                             headers={"Content-Length": str(total), "Content-Type": "audio/mp4"})
        self._check(r, f"Hochladen von {file.name}")


def remote_state(local: Path, remote: dict[str, RemoteFile]) -> str:
    """Zustand einer lokalen Datei gegenüber dem Ziel: ``vorhanden``, ``fehlt`` oder ``veraltet``.

    ``veraltet``: andere Größe, oder die lokale Datei wurde nach dem Hochladen
    geändert (lokale Änderungszeit später als die am Ziel). Kennt der Server
    keine Änderungszeit, zählt nur die Größe.
    """
    r = remote.get(local.name)
    if r is None:
        return "fehlt"
    st = local.stat()
    if r.size != st.st_size:
        return "veraltet"
    if r.mtime and st.st_mtime > r.mtime + MTIME_TOLERANCE:
        return "veraltet"
    return "vorhanden"


def pending_uploads(local_files: list[Path], remote: dict[str, RemoteFile]) -> list[Path]:
    """Lokale Dateien, die am Ziel fehlen oder veraltet sind (siehe ``remote_state``)."""
    return [f for f in local_files if remote_state(f, remote) != "vorhanden"]
