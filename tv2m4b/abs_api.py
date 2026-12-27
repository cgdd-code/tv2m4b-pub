"""Schnittstelle zu einem Audiobookshelf-Server (ABS) – nur über dessen HTTP-API.

tv2m4b nimmt nichts über die Einrichtung des Servers an (Betriebssystem, Container,
Speicherorte): Es kennt nur die Adresse und nutzt die dokumentierte bzw. im Quellcode
von ABS (geprüft mit v2.37.2, v2.39.0 und v3.0.0) vorhandene API. Der in v3 entfernte
alte Benutzer-Token (``user.token``) wurde hier nie benutzt.

Anmeldung
---------
Einmalig mit Benutzername und Passwort (``POST /login``). Damit legt tv2m4b einen
eigenen **API-Schlüssel** an (``POST /api/api-keys``, nur für Admins, ohne Ablaufdatum)
und meldet die Sitzung sofort wieder ab. Gespeichert wird nur der Schlüssel (macOS-
Schlüsselbund, sonst INI) – nie das Passwort. In ABS lässt er sich jederzeit sperren
(Einstellungen → API-Schlüssel); „Abmelden“ in tv2m4b löscht ihn auf dem Server.

Verschlüsselung
---------------
* ``https`` mit gültigem Zertifikat: normale Prüfung.
* ``https`` mit **selbstsigniertem** (oder sonst nicht anerkanntem) Zertifikat: Beim
  ersten Kontakt meldet ``probe_certificate`` den SHA-256-Fingerabdruck; bestätigt der
  Nutzer ihn, wird er gespeichert („Vertrauen beim ersten Kontakt“). Danach akzeptiert
  tv2m4b **nur genau dieses** Zertifikat (``pinned_context``). Ändert es sich, bricht die
  Verbindung mit ``CertificateChanged`` ab – Schutz gegen untergeschobene Server, den ein
  bloßes Abschalten der Prüfung nicht böte.
* ``http`` (unverschlüsselt): möglich, die Oberfläche warnt deutlich (Schlüssel und
  Hörbücher gehen im Klartext über das Netz).
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import ntpath
import posixpath
import socket
import ssl
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

log = logging.getLogger(__name__)

#: Name des API-Schlüssels, den tv2m4b in ABS anlegt (Rechnername wird angehängt)
API_KEY_NAME = "tv2m4b"
#: Vorgabe für den eingeschränkten Upload-Benutzer (seit 0.2.17)
UPLOAD_USER_DEFAULT = "tv2m4b-upload"
#: Rechte des Upload-Benutzers, nur in den freigegebenen Bibliotheken: hochladen, ändern, löschen.
#: Ändern + Löschen verlangt ABS seit v2.39, um eine vorhandene Datei zu ersetzen (seit 0.4.0;
#: vorher durfte der Benutzer nur hochladen). Herunterladen und andere Bibliotheken bleiben gesperrt.
UPLOAD_PERMISSIONS = {"download": False, "update": True, "delete": True, "upload": True, "createEreader": False,
                      "accessAllLibraries": False, "accessAllTags": True, "accessExplicitContent": True}


def host_label() -> str:
    """Kurzer Rechnername für Schlüsselnamen („tv2m4b (MacBook-Air)“)."""
    return socket.gethostname().split(".")[0] or "Mac"


def upload_key_name() -> str:
    return f"{UPLOAD_USER_DEFAULT} ({host_label()})"
TIMEOUT = 30.0


class AbsError(Exception):
    """Fehler im Umgang mit dem Server – Text ist für die Anzeige gedacht."""


class AbsForbidden(AbsError):
    """HTTP 401/403 – Schlüssel ungültig oder Rechte fehlen."""


class UntrustedCertificate(AbsError):
    """Zertifikat ist nicht anerkannt und (noch) nicht bestätigt – ``info`` enthält den Fingerabdruck."""

    def __init__(self, info: "CertInfo"):
        super().__init__(f"Das Zertifikat des Servers ist nicht von einer anerkannten Stelle bestätigt "
                         f"(SHA-256 {info.sha256}).")
        self.info = info


class CertificateChanged(AbsError):
    """Bestätigtes Zertifikat hat sich geändert – Verbindung wird verweigert."""

    def __init__(self, expected: str, info: "CertInfo"):
        super().__init__(
            "Das Zertifikat des Servers hat sich geändert!\n\n"
            f"Bestätigt: {expected}\nJetzt:      {info.sha256}\n\n"
            "Das kann ein neues Zertifikat sein – oder ein fremder Server dazwischen. tv2m4b verbindet sich "
            "nicht. Wenn du die Änderung kennst, prüfe die Verbindung erneut und bestätige das neue Zertifikat.")
        self.expected, self.info = expected, info


# ---------------------------------------------------------------------------
# Adresse und Zertifikat
# ---------------------------------------------------------------------------

def normalize_url(url: str) -> str:
    """Eingabe → Basis-URL: ohne Leerraum und Schrägstrich am Ende, ohne Schema → ``https://``."""
    url = (url or "").strip().rstrip("/")
    if url and "://" not in url:
        url = "https://" + url
    return url


def is_plain_http(url: str) -> bool:
    return normalize_url(url).lower().startswith("http://")


def fingerprint(der: bytes) -> str:
    """SHA-256 eines Zertifikats als „AB:CD:…“ (wie im Browser bzw. bei ``openssl x509 -fingerprint``)."""
    digest = hashlib.sha256(der).hexdigest().upper()
    return ":".join(digest[i:i + 2] for i in range(0, len(digest), 2))


@dataclass
class CertInfo:
    sha256: str  # Fingerabdruck „AB:CD:…“
    pem: str  # das Zertifikat selbst (für ``pinned_context``)
    trusted: bool  # von einer anerkannten Stelle bestätigt und passend zum Namen?
    error: str = ""  # Grund, falls nicht anerkannt


def trusted_context() -> ssl.SSLContext:
    """Prüfung gegen die anerkannten Stellen aus **certifi** – wie httpx selbst.

    Wichtig: Das Python von python.org und damit auch die gebündelte App haben keinen
    Zugriff auf die Zertifikatsstellen von macOS; ``ssl.create_default_context()`` allein
    hielte deshalb jedes gültige Zertifikat für „nicht anerkannt“ (gefunden beim Test
    gegen einen echten Server mit Let's-Encrypt-/Google-Zertifikat).
    """
    import certifi

    return ssl.create_default_context(cafile=certifi.where())


def _host_port(url: str) -> tuple[str, int]:
    parts = urlsplit(normalize_url(url))
    if not parts.hostname:
        raise AbsError(f"Ungültige Server-Adresse: {url!r}")
    return parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)


def probe_certificate(url: str, timeout: float = 10.0) -> CertInfo | None:
    """Zertifikat des Servers holen und prüfen (``None`` bei ``http``)."""
    if is_plain_http(url):
        return None
    host, port = _host_port(url)

    def handshake(ctx: ssl.SSLContext) -> bytes:
        with socket.create_connection((host, port), timeout=timeout) as raw:
            with ctx.wrap_socket(raw, server_hostname=host) as tls:
                return tls.getpeercert(binary_form=True)

    try:
        der = handshake(trusted_context())
        return CertInfo(fingerprint(der), ssl.DER_cert_to_PEM_cert(der), True)
    except ssl.SSLCertVerificationError as e:
        reason = e.verify_message or str(e)
    except (OSError, ssl.SSLError) as e:
        raise AbsError(f"Server {host}:{port} nicht erreichbar: {e}") from e
    unverified = ssl.create_default_context()
    unverified.check_hostname = False
    unverified.verify_mode = ssl.CERT_NONE
    try:
        der = handshake(unverified)
    except (OSError, ssl.SSLError) as e:
        raise AbsError(f"Server {host}:{port} nicht erreichbar: {e}") from e
    return CertInfo(fingerprint(der), ssl.DER_cert_to_PEM_cert(der), False, reason)


def pinned_context(pem: str) -> ssl.SSLContext:
    """SSL-Kontext, der **nur** diesem einen Zertifikat vertraut.

    ``VERIFY_X509_PARTIAL_CHAIN`` erlaubt ein Serverzertifikat als eigenen Vertrauensanker
    (auch wenn es von einer privaten Stelle stammt); der Name wird nicht geprüft (oft IP-
    Adresse), die Gültigkeitsdauer schon. ``VERIFY_X509_STRICT`` (Standard seit Python 3.13)
    wird abgeschaltet, weil selbstsignierte Zertifikate die strengen Regeln selten erfüllen.
    """
    ctx = ssl.create_default_context(cadata=pem)
    ctx.check_hostname = False
    ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    ctx.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)
    return ctx


def verify_setting(url: str, pinned_sha256: str = "", timeout: float = 10.0):
    """``verify``-Wert für httpx: ``True`` (normal), bestätigtes Zertifikat oder Ausnahme.

    :raises UntrustedCertificate: nicht anerkannt und nicht bestätigt
    :raises CertificateChanged: bestätigt, aber jetzt ein anderes
    """
    info = probe_certificate(url, timeout)
    if info is None or info.trusted:
        return True
    if not pinned_sha256:
        raise UntrustedCertificate(info)
    if info.sha256 != pinned_sha256:
        raise CertificateChanged(pinned_sha256, info)
    return pinned_context(info.pem)


# ---------------------------------------------------------------------------
# Bibliotheken und Ordner
# ---------------------------------------------------------------------------

@dataclass
class Folder:
    id: str
    path: str


@dataclass
class Library:
    id: str
    name: str
    media_type: str  # book | podcast
    folders: list[Folder]

    @classmethod
    def from_json(cls, d: dict) -> "Library":
        return cls(d["id"], d.get("name", ""), d.get("mediaType", "book"),
                   [Folder(f["id"], f.get("fullPath") or f.get("path", "")) for f in d.get("folders", [])])


def _pathmod(posix: bool):
    return posixpath if posix else ntpath


def same_or_inside(a: str, b: str, posix: bool = True) -> bool:
    """Ist Pfad ``a`` gleich ``b`` oder liegt er darin?"""
    pm = _pathmod(posix)
    a, b = pm.normpath(a), pm.normpath(b)
    if not posix:
        a, b = a.lower(), b.lower()
    return a == b or a.startswith(b.rstrip(pm.sep) + pm.sep)


def folder_conflicts(path: str, libraries: list[Library], posix: bool = True) -> list[str]:
    """Bibliotheken, deren Ordner ``path`` enthalten oder darin liegen.

    Überschneiden sich zwei Bibliotheken, liest ABS dieselben Hörbücher in beide ein –
    sie erschienen doppelt. Rückgabe: „Name (Ordner)“ je Konflikt.
    """
    out = []
    for lib in libraries:
        for f in lib.folders:
            if same_or_inside(path, f.path, posix) or same_or_inside(f.path, path, posix):
                out.append(f"{lib.name} ({f.path})")
    return out


def explain_library_error(message: str, folder_path: str) -> str:
    """Fehlermeldung von ``POST /api/libraries`` verständlich machen.

    „Invalid folder directory“ heißt im ABS-Quellcode: ``fs.ensureDir`` ist gescheitert –
    der Server darf (oder kann) den Ordner dort nicht anlegen, meist fehlende Schreibrechte.
    Wo er schreiben darf, hängt von seiner Einrichtung ab; tv2m4b kann das nicht erkennen.
    """
    if "Invalid folder directory" in message:
        return (f"Der Server konnte den Ordner „{folder_path}“ nicht anlegen – vermutlich darf Audiobookshelf an "
                "dieser Stelle nicht schreiben.\n\nBitte einen Ort wählen, an dem der Server schreiben darf "
                "(z. B. neben oder unter dem Ordner, in dem er seine Hörbücher speichert – aber nicht innerhalb "
                "einer anderen Bibliothek). Oder den Ordner auf dem Server selbst anlegen und ihn dann hier "
                "ohne „Neuen Unterordner“ auswählen.\n\nMeldung des Servers: " + message)
    return message


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------

class AbsClient:
    """Dünne Hülle um die ABS-API. Mit ``api_key`` = angemeldet; ohne = nur ``status``/``login``."""

    #: Für Tests: httpx-Transport (z. B. ``httpx.MockTransport``) für alle neuen Clients
    transport: httpx.BaseTransport | None = None

    def __init__(self, url: str, api_key: str = "", verify=True, timeout: float = TIMEOUT):
        self.url = normalize_url(url)
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        kw = {"transport": self.transport} if self.transport is not None else {}
        self._client = httpx.Client(base_url=self.url, headers=headers, verify=verify, timeout=timeout, **kw)

    @classmethod
    def connect(cls, url: str, api_key: str = "", pinned_sha256: str = "", timeout: float = TIMEOUT) -> "AbsClient":
        """Client mit passender Zertifikatsprüfung (siehe ``verify_setting``)."""
        return cls(url, api_key, verify_setting(url, pinned_sha256), timeout)

    def close(self) -> None:
        self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- Hilfen ------------------------------------------------------------
    def _request(self, method: str, path: str, what: str, **kw) -> httpx.Response:
        try:
            r = self._client.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise AbsError(f"{what}: Server nicht erreichbar ({e})") from e
        if r.status_code == 413:
            raise AbsError(f"{what}: zu groß für den Weg über {self.url} (HTTP 413). Läuft der Server hinter "
                           "Cloudflare, lässt Cloudflare höchstens 100 MB je Upload durch. Abhilfe: im Reiter "
                           "Audiobookshelf „Upload-User erzeugen …“ mit einer Upload-Adresse am Cloudflare vorbei.")
        if r.status_code == 409:
            # seit ABS v2.39: {"code": "UPLOAD_PATH_EXISTS", "error": "File already exists", …}
            try:
                body = r.json()
            except ValueError:
                body = {}
            body = body if isinstance(body, dict) else {}
            if body.get("code") == "UPLOAD_LIBRARY_ITEM_EXISTS":
                raise AbsError(f"{what}: Der Zielordner liegt innerhalb eines anderen Hörbuchs "
                               f"(„{body.get('libraryItemTitle', '')}“) – dorthin lädt Audiobookshelf nichts hoch.")
            raise AbsError(f"{what}: Auf dem Server liegt dort schon eine Datei (HTTP 409). Bitte in Audiobookshelf "
                           "die Bibliothek einlesen lassen und danach hier neu abgleichen.")
        if r.status_code in (401, 403):
            raise AbsForbidden(f"{what}: keine Berechtigung (HTTP {r.status_code}) – Anmeldung abgelaufen, Schlüssel "
                               "gesperrt oder Konto ohne Admin-Rechte?")
        if r.status_code >= 400:
            detail = r.text.strip()[:200] if r.headers.get("content-type", "").startswith("text") else ""
            raise AbsError(f"{what}: HTTP {r.status_code}{' – ' + detail if detail else ''}")
        return r

    def _json(self, method: str, path: str, what: str, **kw):
        r = self._request(method, path, what, **kw)
        try:
            return r.json()
        except ValueError as e:
            raise AbsError(f"{what}: unerwartete Antwort (kein JSON) – ist das ein Audiobookshelf-Server?") from e

    # -- ohne Anmeldung ------------------------------------------------------
    def status(self) -> dict:
        """``GET /status``: App, Version, eingerichtet?, Anmeldearten – dazu ``behindCloudflare``."""
        r = self._request("GET", "/status", "Server prüfen")
        try:
            d = r.json()
        except ValueError as e:
            raise AbsError("Server prüfen: unerwartete Antwort (kein JSON) – ist das ein Audiobookshelf-Server?") from e
        if d.get("app") != "audiobookshelf":
            raise AbsError("Unter dieser Adresse antwortet kein Audiobookshelf-Server.")
        # Cloudflare setzt „server: cloudflare“ und „cf-ray“ – dann gilt dessen Upload-Grenze (100 MB bei Free/Pro)
        d["behindCloudflare"] = (r.headers.get("server", "").lower() == "cloudflare" or "cf-ray" in r.headers)
        return d

    def login(self, username: str, password: str) -> dict:
        """Anmelden (``POST /login`` mit ``x-return-tokens``) → Benutzerobjekt mit ``accessToken``/``refreshToken``."""
        try:
            r = self._client.post("/login", json={"username": username, "password": password},
                                  headers={"x-return-tokens": "true"})
        except httpx.HTTPError as e:
            raise AbsError(f"Anmelden: Server nicht erreichbar ({e})") from e
        if r.status_code == 401:
            raise AbsError("Anmeldung fehlgeschlagen: Benutzername oder Passwort falsch.")
        if r.status_code == 429:
            raise AbsError("Zu viele Anmeldeversuche – bitte etwas warten.")
        if r.status_code >= 400:
            raise AbsError(f"Anmeldung fehlgeschlagen: HTTP {r.status_code}")
        return r.json()["user"]

    # -- Upload-Benutzer (seit 0.2.17) ------------------------------------------------
    def find_user(self, username: str) -> dict | None:
        """Benutzer nach Namen (Groß/Klein egal) – ``None``, wenn es ihn nicht gibt. Nur für Admins."""
        users = self._json("GET", "/api/users", "Benutzer abfragen").get("users", [])
        return next((u for u in users if u.get("username", "").casefold() == username.casefold()), None)

    @staticmethod
    def libraries_of(user: dict) -> list[str]:
        return list(user.get("librariesAccessible") or user.get("permissions", {}).get("librariesAccessible") or [])

    def create_upload_user(self, username: str, library_ids: list[str]) -> dict:
        """Eingeschränkten Upload-Benutzer anlegen: nur diese Bibliotheken, aktiv
        (Rechte siehe ``UPLOAD_PERMISSIONS``).

        Das Kennwort ist zufällig und wird nirgends gespeichert – hochgeladen wird mit API-Schlüsseln,
        die ein Admin für den Benutzer anlegt (``create_key_for``). ``isActive`` muss ausdrücklich
        gesetzt werden (ABS legt Benutzer sonst inaktiv an).
        """
        d = self._json("POST", "/api/users", "Upload-Benutzer anlegen", json={
            "username": username, "password": secrets.token_urlsafe(32), "type": "user", "isActive": True,
            "permissions": dict(UPLOAD_PERMISSIONS), "librariesAccessible": list(library_ids)})
        return d["user"]

    def grant_upload(self, user: dict, library_ids: list[str]) -> dict:
        """Rechte des Upload-Benutzers sicherstellen; Bibliotheken werden **ergänzt**, nie entfernt
        (andere Rechner laden vielleicht in eine andere Bibliothek)."""
        have = self.libraries_of(user)
        libs = have + [x for x in library_ids if x not in have]
        perms = user.get("permissions", {})
        need = {k: v for k, v in UPLOAD_PERMISSIONS.items() if perms.get(k) != v}
        if libs == have and not need and user.get("isActive"):
            return user
        d = self._json("PATCH", f"/api/users/{user['id']}", "Rechte des Upload-Benutzers setzen", json={
            "isActive": True, "permissions": dict(UPLOAD_PERMISSIONS), "librariesAccessible": libs})
        return d.get("user", {**user, "librariesAccessible": libs, "isActive": True})

    def set_password(self, user_id: str, password: str) -> None:
        self._request("PATCH", f"/api/users/{user_id}", "Kennwort ändern", json={"password": password})

    def delete_user(self, user_id: str) -> None:
        self._request("DELETE", f"/api/users/{user_id}", "Benutzer löschen")

    def create_key_for(self, user_id: str, name: str) -> tuple[str, str]:
        """API-Schlüssel (ohne Ablauf) für einen **anderen** Benutzer anlegen – als Admin, ohne dessen Kennwort."""
        d = self._json("POST", "/api/api-keys", "API-Schlüssel anlegen",
                       json={"name": name, "userId": user_id, "isActive": True})
        return d["apiKey"]["apiKey"], d["apiKey"]["id"]

    def api_keys(self, user_id: str | None = None) -> list[dict]:
        """API-Schlüssel (ohne den Schlüssel selbst), optional nur eines Benutzers."""
        keys = self._json("GET", "/api/api-keys", "API-Schlüssel abfragen").get("apiKeys", [])
        return [k for k in keys if user_id is None or k.get("userId") == user_id]

    def create_api_key(self, user: dict, name: str) -> tuple[str, str]:
        """Mit der frischen Anmeldung einen API-Schlüssel ohne Ablauf anlegen. Rückgabe: (Schlüssel, Schlüssel-ID)."""
        if user.get("type") not in ("admin", "root"):
            raise AbsError(f"Das Konto „{user.get('username')}“ hat keine Admin-Rechte. tv2m4b braucht sie, um einen "
                           "API-Schlüssel und eine Bibliothek anzulegen und Hörbücher einlesen zu lassen.")
        d = self._json("POST", "/api/api-keys", "API-Schlüssel anlegen",
                       headers={"Authorization": f"Bearer {user['accessToken']}"},
                       json={"name": name, "userId": user["id"], "isActive": True})
        return d["apiKey"]["apiKey"], d["apiKey"]["id"]

    def logout_session(self, user: dict) -> None:
        """Die Anmelde-Sitzung beenden (Erneuerungs-Token ungültig machen) – der API-Schlüssel bleibt."""
        if user.get("refreshToken"):
            try:
                self._client.post("/logout", headers={"x-refresh-token": user["refreshToken"]})
            except httpx.HTTPError as e:  # nicht schlimm: läuft nach 30 Tagen ab
                log.warning("Abmelden der Sitzung fehlgeschlagen: %s", e)

    # -- angemeldet ----------------------------------------------------------
    def me(self) -> dict:
        return self._json("GET", "/api/me", "Benutzer abfragen")

    def delete_api_key(self, key_id: str) -> None:
        self._request("DELETE", f"/api/api-keys/{key_id}", "API-Schlüssel löschen")

    def libraries(self) -> list[Library]:
        return [Library.from_json(d) for d in self._json("GET", "/api/libraries", "Bibliotheken abfragen")["libraries"]]

    def directories(self, path: str = "") -> tuple[list[str], bool]:
        """Unterordner von ``path`` auf dem Server (leer = oberste Ebene). Rückgabe: (Pfade, POSIX?)."""
        params = {"path": path, "level": 0} if path else {}
        d = self._json("GET", "/api/filesystem", "Ordner auf dem Server abfragen", params=params)
        return sorted((x["path"] for x in d.get("directories", [])), key=str.casefold), bool(d.get("posix", True))

    def create_library(self, name: str, folder_path: str) -> Library:
        """Hörbuch-Bibliothek anlegen; ABS legt den Ordner an, falls er fehlt."""
        d = self._json("POST", "/api/libraries", "Bibliothek anlegen",
                       json={"name": name, "folders": [{"fullPath": folder_path}], "mediaType": "book"})
        return Library.from_json(d)


    # -- Hörbücher (Abgleich, seit 0.2.15) -------------------------------------------
    def library_items(self, library_id: str) -> list[dict]:
        """Alle Hörbücher einer Bibliothek (Kurzform: ``id``, ``relPath``, ``isFile``, ``size``, ``media.metadata``)."""
        d = self._json("GET", f"/api/libraries/{library_id}/items", "Hörbücher der Bibliothek abfragen",
                       params={"limit": 0}, timeout=120)
        return d.get("results", [])

    def item(self, item_id: str) -> dict | None:
        """Ein Hörbuch mit Dateien und Kapiteln (``None``, wenn es nicht mehr existiert)."""
        try:
            r = self._client.get(f"/api/items/{item_id}", params={"expanded": 1})
        except httpx.HTTPError as e:
            raise AbsError(f"Hörbuch abfragen: Server nicht erreichbar ({e})") from e
        if r.status_code == 404:
            return None
        if r.status_code >= 400:
            raise AbsError(f"Hörbuch abfragen: HTTP {r.status_code}")
        return r.json()

    def upload(self, library_id: str, folder_id: str, file, author: str | None, series: str | None, title: str,
               progress=None, cancel=None, overwrite: bool = False) -> None:
        """Datei hochladen (``POST /api/upload``) nach ``<Ordner>/<Autor>/<Serie>/<Titel>/<Dateiname>``.

        ``overwrite=True`` **ersetzt** eine dort liegende gleichnamige Datei – das Hörbuch behält
        seine ID, Hörfortschritt und Lesezeichen bleiben. ABS bis v2.38 ersetzte immer und
        ignoriert das Feld; ab v2.39 ist es nötig, und der Benutzer braucht die Rechte „Ändern“
        und „Löschen“ (sonst HTTP 403; ohne ``overwrite`` HTTP 409).
        ``progress(anteil)`` meldet den Fortschritt; ``cancel`` (``threading.Event``) bricht ab.
        """
        from pathlib import Path

        path = Path(file)
        data = {"title": title, "library": library_id, "folder": folder_id}
        if author:
            data["author"] = author
        if series:
            data["series"] = series
        if overwrite:
            data["overwrite"] = "true"
        with path.open("rb") as fh:
            reader = _ProgressReader(fh, path.stat().st_size, progress, cancel)
            try:
                self._request("POST", "/api/upload", f"Hochladen von {path.name}", data=data,
                              files={"0": (path.name, reader, "audio/mp4")},
                              timeout=httpx.Timeout(60.0, read=600.0))
            except AbsForbidden as e:
                if not overwrite:
                    raise
                raise AbsForbidden(f"Ersetzen von {path.name}: keine Berechtigung (HTTP 403). Audiobookshelf verlangt "
                                   "dafür seit Version 2.39 die Rechte „Ändern“ und „Löschen“ – bitte in Audiobookshelf "
                                   "unter Einstellungen → Benutzer für das verwendete Konto einschalten.") from e

    def scan_item(self, item_id: str) -> str:
        """Hörbuch neu einlesen (nach dem Ersetzen der Datei). Rückgabe z. B. ``UPDATED``/``UPTODATE``."""
        return self._json("POST", f"/api/items/{item_id}/scan", "Hörbuch einlesen",
                          timeout=httpx.Timeout(60.0, read=600.0)).get("result", "")

    def scan_library(self, library_id: str) -> None:
        """Bibliothek einlesen lassen (antwortet sofort, der Scan läuft auf dem Server weiter)."""
        self._request("POST", f"/api/libraries/{library_id}/scan", "Bibliothek einlesen")

    def update_metadata(self, item_id: str, metadata: dict) -> None:
        self._request("PATCH", f"/api/items/{item_id}/media", "Metadaten setzen", json={"metadata": metadata})

    def set_chapters(self, item_id: str, chapters: list[dict]) -> None:
        self._request("POST", f"/api/items/{item_id}/chapters", "Kapitel setzen", json={"chapters": chapters})

    def upload_cover(self, item_id: str, jpeg: bytes) -> None:
        self._request("POST", f"/api/items/{item_id}/cover", "Cover hochladen",
                      files={"cover": ("cover.jpg", jpeg, "image/jpeg")})

    def delete_item(self, item_id: str) -> None:
        """Hörbuch **samt Dateien** löschen (``?hard=1``) – Hörfortschritt und Lesezeichen gehen verloren."""
        self._request("DELETE", f"/api/items/{item_id}", "Hörbuch löschen", params={"hard": 1})


class UploadCancelled(AbsError):
    def __init__(self):
        super().__init__("Abgebrochen.")


class _ProgressReader:
    """Datei-Hülle für httpx: meldet gelesene Bytes und bricht bei ``cancel`` ab.

    httpx liest Dateien für ``multipart/form-data`` stückweise (``read(n)``) – der Upload
    läuft also gestreamt, ohne die Datei ganz in den Speicher zu laden.
    """

    def __init__(self, fh, total: int, progress=None, cancel=None):
        self._fh, self._total, self._progress, self._cancel = fh, total, progress, cancel
        self._done = 0

    def read(self, n: int = -1) -> bytes:
        if self._cancel is not None and self._cancel.is_set():
            raise UploadCancelled()
        chunk = self._fh.read(n)
        self._done += len(chunk)
        if self._progress and self._total:
            self._progress(min(1.0, self._done / self._total))
        return chunk

    # httpx ermittelt die Länge über seek/tell bzw. fileno
    def seek(self, *a):
        return self._fh.seek(*a)

    def tell(self):
        return self._fh.tell()

    def fileno(self):
        return self._fh.fileno()


def login_and_create_key(url: str, username: str, password: str, pinned_sha256: str = "") -> dict:
    """Anmelden, API-Schlüssel anlegen, Sitzung beenden. Rückgabe: ``{key, key_id, username, version}``.

    Das Passwort wird nur für ``POST /login`` benutzt und nirgends gespeichert.
    """
    with AbsClient.connect(url, pinned_sha256=pinned_sha256) as c:
        st = c.status()
        if "local" not in st.get("authMethods", ["local"]):
            raise AbsError("Auf diesem Server ist die Anmeldung mit Benutzername und Passwort abgeschaltet "
                           "(nur OpenID). Bitte in ABS einen API-Schlüssel anlegen – das unterstützt tv2m4b noch nicht.")
        user = c.login(username, password)
        try:
            key, key_id = c.create_api_key(user, f"{API_KEY_NAME} ({socket.gethostname().split('.')[0]})")
        finally:
            c.logout_session(user)
    log.info("ABS: angemeldet als %s, API-Schlüssel %s angelegt", user.get("username"), key_id)
    return {"key": key, "key_id": key_id, "username": user.get("username", username),
            "version": st.get("serverVersion", "")}
