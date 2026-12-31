"""Konfiguration: Laden/Speichern der INI-Datei und Passwortverwaltung.

Die INI-Datei ``tv2m4b.ini`` liegt im Basisverzeichnis (siehe ``app_paths``).
Sie ist bewusst schlicht gehalten und darf auch von Hand bearbeitet werden.

Das WebDAV-Passwort und der Audiobookshelf-API-Schlüssel werden – wenn möglich –
im **macOS-Schlüsselbund** gespeichert (Bibliothek ``keyring``). Klappt das nicht
(oder ist es abgeschaltet), landen sie in der INI-Datei.
"""

from __future__ import annotations

import configparser
import logging
from dataclasses import dataclass, field, fields
from pathlib import Path

from . import APP_NAME
from .app_paths import base_dir

log = logging.getLogger(__name__)

INI_NAME = f"{APP_NAME}.ini"

#: Verfügbare Codecs: interner Schlüssel → (afconvert-Datenformat, Anzeigename)
CODECS = {
    "he_aac_v2": ("aacp", "HE-AAC v2 (sehr platzsparend, nur Stereo)"),
    "he_aac": ("aach", "HE-AAC v1 (platzsparend, Mono/Stereo)"),
    "aac_lc": ("aac ", "AAC-LC (höchste Kompatibilität)"),
}

#: Bitraten-Strategien von afconvert (Option -s)
STRATEGIES = {"cbr": 0, "abr": 1, "vbr_constrained": 2, "vbr": 3}


@dataclass
class Settings:
    """Alle einstellbaren Werte mit Vorbelegung.

    Die Feldnamen entsprechen den Schlüsseln in der INI-Datei; die Sektion
    ergibt sich aus ``SECTIONS``.
    """

    # [paths] – relativ zum Basisverzeichnis oder absolut
    archive_dir: str = "archiv"
    work_dir: str = "arbeit"
    log_dir: str = "logs"

    # [processing]
    chapter_minutes: int = 10
    cover_second: float = 5.0
    codec: str = "he_aac_v2"
    bitrate_kbps: int = 48
    # Vorgabe „eingeschränktes VBR“: Bei HE-AAC ignoriert Apples freies VBR die
    # Zielbitrate (gemessen: ~71 kbit/s unabhängig von -b). Eingeschränktes VBR
    # verteilt die Bits variabel, bleibt aber nahe am Ziel (48 → ~53 kbit/s).
    strategy: str = "vbr_constrained"
    mono: bool = False
    loudnorm: bool = True  # Lautheit auf -18 LUFS bringen (schnell: messen + linear anpassen)
    loudnorm_dynamic: bool = False  # zusätzlich Dynamik angleichen (ffmpeg loudnorm, langsamer)
    max_retries: int = 3
    # Zahl der zusätzlichen Videobilder fürs Cover – für das GANZE Hörbuch, unabhängig
    # von der Länge (0 = aus). Gleichmäßig verteilt, bei Serien nach Länge der Folgen.
    cover_frame_count: int = 50
    chapter_image_caption: bool = True  # Bildtexte der Kapitelbilder (oben „Kapitel Eins: Titel“, unten Folgen-/Kapiteltitel)
    keep_failed_files: bool = True

    # [metadata] – Belegung des Album-Felds ©alb: titel | thema | thema_titel
    # (siehe tagging.album_value; Vorgabe „titel“, weil Player das Album zuerst zeigen)
    album_field: str = "titel"

    # [search] – Quelle: direkt (ARD, ZDF, 3sat, ARTE selbst fragen, siehe providers/) | mvw (MediathekViewWeb)
    search_source: str = "direkt"
    channels: str = ""  # kommagetrennt; leer = alle
    duration_min: int = 0  # Minuten; 0 = keine Untergrenze
    duration_max: int = 0  # Minuten; 0 = keine Obergrenze
    search_description: bool = False
    hide_duplicates: bool = True
    auto_add_unique: bool = True
    page_size: int = 200

    # [webdav]
    webdav_url: str = "https://app.koofr.net/dav/Koofr"
    webdav_user: str = ""
    webdav_target: str = "tv2m4b"
    webdav_use_keyring: bool = True
    webdav_password_ini: str = ""  # nur genutzt, wenn Schlüsselbund nicht verfügbar/aus

    # [abs] – Audiobookshelf (seit 0.2.13, siehe abs_api.py)
    abs_url: str = ""
    abs_user: str = ""  # nur zur Anzeige („angemeldet als …“)
    abs_use_keyring: bool = True
    abs_api_key_ini: str = ""  # nur genutzt, wenn Schlüsselbund nicht verfügbar/aus
    abs_api_key_id: str = ""  # ID des Schlüssels in ABS (zum Löschen beim Abmelden)
    abs_cert_sha256: str = ""  # bestätigtes, nicht anerkanntes Zertifikat (leer = normale Prüfung)
    abs_library_id: str = ""
    abs_library_name: str = ""
    abs_folder_id: str = ""
    abs_folder_path: str = ""
    # Upload-Benutzer und Upload-Adresse (seit 0.2.17): eingeschränkter Benutzer auf dem Server, je
    # Rechner ein eigener API-Schlüssel; Upload-Adresse z. B. am Cloudflare-Tunnel vorbei (IP im Heimnetz)
    abs_upload_user: str = ""  # Benutzername in ABS (z. B. tv2m4b-upload)
    abs_upload_user_id: str = ""
    abs_upload_key_id: str = ""  # Schlüssel *dieses* Rechners für den Upload-Benutzer
    abs_upload_key_ini: str = ""  # nur genutzt, wenn Schlüsselbund nicht verfügbar/aus
    abs_upload_url: str = ""  # leer = Uploads über die Hauptadresse
    abs_upload_cert_sha256: str = ""
    abs_upload_limit_mb: int = 100  # Upload-Grenze des Weges über die Hauptadresse, wenn Cloudflare davor ist

    # [cover] – Standardstil für neue Hörbücher (JSON, leer = eingebauter Standard)
    cover_style: str = ""

    # [network] – Namensauflösung: auto | system | cloudflare | quad9 (siehe dns.py)
    dns_mode: str = "auto"

    # interne Werte (nicht in INI)
    base: Path = field(default_factory=base_dir, repr=False)

    # ------------------------------------------------------------------
    def resolve(self, value: str) -> Path:
        """Pfadwert aus der INI in einen absoluten Pfad umwandeln."""
        p = Path(value).expanduser()
        return p if p.is_absolute() else (self.base / p)

    @property
    def archive_path(self) -> Path:
        return self.resolve(self.archive_dir)

    @property
    def work_path(self) -> Path:
        return self.resolve(self.work_dir)

    @property
    def log_path(self) -> Path:
        return self.resolve(self.log_dir)

    @property
    def ini_path(self) -> Path:
        return self.base / INI_NAME

    def ensure_dirs(self) -> None:
        for p in (self.archive_path, self.work_path, self.log_path):
            p.mkdir(parents=True, exist_ok=True)

    def channel_list(self) -> list[str]:
        return [c.strip() for c in self.channels.split(",") if c.strip()]


SECTIONS = {
    "paths": ["archive_dir", "work_dir", "log_dir"],
    "processing": [
        "chapter_minutes", "cover_second", "codec", "bitrate_kbps", "strategy",
        "mono", "loudnorm", "loudnorm_dynamic", "max_retries", "keep_failed_files",
        "cover_frame_count", "chapter_image_caption",
    ],
    "search": [
        "search_source", "channels", "duration_min", "duration_max", "search_description",
        "hide_duplicates", "auto_add_unique", "page_size",
    ],
    "webdav": ["webdav_url", "webdav_user", "webdav_target", "webdav_use_keyring", "webdav_password_ini"],
    "abs": ["abs_url", "abs_user", "abs_use_keyring", "abs_api_key_ini", "abs_api_key_id", "abs_cert_sha256",
            "abs_library_id", "abs_library_name", "abs_folder_id", "abs_folder_path", "abs_upload_user",
            "abs_upload_user_id", "abs_upload_key_id", "abs_upload_key_ini", "abs_upload_url",
            "abs_upload_cert_sha256", "abs_upload_limit_mb"],
    "metadata": ["album_field"],
    "network": ["dns_mode"],
    "cover": ["cover_style"],
}


def load_settings(base: Path | None = None) -> Settings:
    """INI-Datei lesen; fehlende Werte erhalten die Vorbelegung."""
    s = Settings(base=base or base_dir())
    cp = configparser.ConfigParser(interpolation=None)
    if s.ini_path.exists():
        try:
            cp.read(s.ini_path, encoding="utf-8")
        except configparser.Error as e:
            log.error("INI-Datei fehlerhaft, verwende Vorgaben: %s", e)
    types = {f.name: f.type for f in fields(Settings)}
    for section, keys in SECTIONS.items():
        if not cp.has_section(section):
            continue
        for key in keys:
            if not cp.has_option(section, key):
                continue
            raw = cp.get(section, key)
            default = getattr(s, key)
            try:
                if isinstance(default, bool):
                    value = cp.getboolean(section, key)
                elif isinstance(default, int):
                    value = int(raw)
                elif isinstance(default, float):
                    value = float(raw.replace(",", "."))
                else:
                    value = raw
                setattr(s, key, value)
            except ValueError:
                log.warning("Ungültiger Wert %s=%r in [%s] (Typ %s) – Vorgabe bleibt", key, raw, section, types[key])
    # Übernahme aus Versionen bis 0.2.2 („alle N Sekunden, höchstens M pro Folge“):
    # Der alte Höchstwert wird zur neuen Bildzahl, Intervall 0 („aus“) zu 0.
    if cp.has_section("processing") and not cp.has_option("processing", "cover_frame_count"):
        try:
            if cp.has_option("processing", "cover_frame_max"):
                s.cover_frame_count = cp.getint("processing", "cover_frame_max")
            if cp.has_option("processing", "cover_frame_interval") and cp.getint("processing", "cover_frame_interval") <= 0:
                s.cover_frame_count = 0
        except ValueError:
            pass
    s.cover_frame_count = max(0, min(200, s.cover_frame_count))
    if s.codec not in CODECS:
        s.codec = "he_aac_v2"
    if s.dns_mode not in ("auto", "system", "cloudflare", "quad9"):
        s.dns_mode = "auto"
    if s.search_source not in ("direkt", "mvw"):
        s.search_source = "direkt"
    if s.album_field not in ("titel", "thema", "thema_titel"):
        s.album_field = "titel"
    if s.strategy not in STRATEGIES:
        s.strategy = "vbr_constrained"
    return s


def save_settings(s: Settings) -> None:
    """Alle Werte in die INI-Datei schreiben (mit erklärenden Kommentaren)."""
    cp = configparser.ConfigParser(interpolation=None)
    for section, keys in SECTIONS.items():
        cp.add_section(section)
        for key in keys:
            v = getattr(s, key)
            cp.set(section, key, ("true" if v else "false") if isinstance(v, bool) else str(v))
    s.ini_path.parent.mkdir(parents=True, exist_ok=True)
    with open(s.ini_path, "w", encoding="utf-8") as fh:
        fh.write(
            "# Konfiguration von tv2m4b – wird von der Anwendung geschrieben.\n"
            "# Relative Pfade beziehen sich auf den Ordner dieser Datei.\n"
            "# codec: he_aac_v2 | he_aac | aac_lc ; strategy: vbr | vbr_constrained | abr | cbr\n"
            "# search_source: direkt (ARD, ZDF, 3sat, ARTE) | mvw (MediathekViewWeb, auch ORF, SRF, DW)\n"
            "# dns_mode: auto | system | cloudflare | quad9\n"
            "# album_field: titel | thema | thema_titel (Inhalt des Album-Felds)\n\n"
        )
        cp.write(fh)


# ---------------------------------------------------------------------------
# Passwort (Schlüsselbund mit INI-Fallback)
# ---------------------------------------------------------------------------

_KEYRING_SERVICE = f"{APP_NAME}-webdav"


def _keyring():
    """``keyring``-Modul laden – oder ``None``, falls nicht nutzbar."""
    try:
        import keyring  # noqa: WPS433 (bewusst lokal: optional)

        keyring.get_keyring()
        return keyring
    except Exception as e:  # pragma: no cover - abhängig vom System
        log.warning("Schlüsselbund nicht verfügbar: %s", e)
        return None


def get_password(s: Settings) -> str:
    """WebDAV-Passwort holen (Schlüsselbund bevorzugt)."""
    if s.webdav_use_keyring and s.webdav_user:
        kr = _keyring()
        if kr is not None:
            try:
                pw = kr.get_password(_KEYRING_SERVICE, s.webdav_user)
                if pw is not None:
                    return pw
            except Exception as e:  # pragma: no cover
                log.warning("Passwort konnte nicht aus dem Schlüsselbund gelesen werden: %s", e)
    return s.webdav_password_ini


def set_password(s: Settings, password: str) -> str:
    """Passwort speichern. Rückgabe: ``"keyring"`` oder ``"ini"`` (Speicherort).

    Die INI-Datei wird danach vom Aufrufer gespeichert.
    """
    if s.webdav_use_keyring and s.webdav_user:
        kr = _keyring()
        if kr is not None:
            try:
                kr.set_password(_KEYRING_SERVICE, s.webdav_user, password)
                s.webdav_password_ini = ""
                return "keyring"
            except Exception as e:  # pragma: no cover
                log.warning("Passwort konnte nicht im Schlüsselbund gespeichert werden: %s", e)
    s.webdav_password_ini = password
    return "ini"


# ---------------------------------------------------------------------------
# Audiobookshelf-API-Schlüssel (Schlüsselbund mit INI-Fallback, seit 0.2.13)
# ---------------------------------------------------------------------------

_ABS_KEYRING_SERVICE = f"{APP_NAME}-abs"
_ABS_UPLOAD_KEYRING_SERVICE = f"{APP_NAME}-abs-upload"  # Schlüssel des Upload-Benutzers (seit 0.2.17)


def _get_key(s: Settings, service: str, ini_field: str) -> str:
    if s.abs_use_keyring and s.abs_url:
        kr = _keyring()
        if kr is not None:
            try:
                key = kr.get_password(service, s.abs_url)
                if key is not None:
                    return key
            except Exception as e:  # pragma: no cover
                log.warning("API-Schlüssel konnte nicht aus dem Schlüsselbund gelesen werden: %s", e)
    return getattr(s, ini_field)


def _set_key(s: Settings, key: str, service: str, ini_field: str) -> str:
    kr = _keyring() if s.abs_use_keyring and s.abs_url else None
    if kr is not None:
        try:
            if key:
                kr.set_password(service, s.abs_url, key)
            else:
                try:
                    kr.delete_password(service, s.abs_url)
                except Exception:  # nicht vorhanden – egal
                    pass
            setattr(s, ini_field, "")
            return "keyring"
        except Exception as e:  # pragma: no cover
            log.warning("API-Schlüssel konnte nicht im Schlüsselbund gespeichert werden: %s", e)
    setattr(s, ini_field, key)
    return "ini"


def get_abs_key(s: Settings) -> str:
    """Admin-API-Schlüssel für ``s.abs_url`` holen (Konto im Schlüsselbund = Server-Adresse)."""
    return _get_key(s, _ABS_KEYRING_SERVICE, "abs_api_key_ini")


def set_abs_key(s: Settings, key: str) -> str:
    """Admin-API-Schlüssel speichern (leer = löschen). Rückgabe: ``"keyring"`` oder ``"ini"``.

    Die INI-Datei speichert der Aufrufer danach.
    """
    return _set_key(s, key, _ABS_KEYRING_SERVICE, "abs_api_key_ini")


def get_abs_upload_key(s: Settings) -> str:
    """Schlüssel des Upload-Benutzers für diesen Rechner (leer = keiner)."""
    return _get_key(s, _ABS_UPLOAD_KEYRING_SERVICE, "abs_upload_key_ini")


def set_abs_upload_key(s: Settings, key: str) -> str:
    """Schlüssel des Upload-Benutzers speichern (leer = löschen). Rückgabe: ``"keyring"`` oder ``"ini"``."""
    return _set_key(s, key, _ABS_UPLOAD_KEYRING_SERVICE, "abs_upload_key_ini")
