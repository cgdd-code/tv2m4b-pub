"""Ermittlung aller Pfade der Anwendung.

Zwei Arten von Orten (seit 0.3.1):

* **Basisordner** (:func:`base_dir`) – der Ordner, in dem die Anwendung liegt; nach der
  Installation aus der DMG also ``/Applications``. Dort steht nur die Konfiguration
  ``tv2m4b.ini``; außerdem beziehen sich relative Pfade aus der INI auf ihn.
* **Datenordner** – Archiv, Arbeitsordner und Protokolle. Sie legt der Willkommensdialog
  beim ersten Start fest (Vorschlag ``~/Documents/tv2m4b/…``, bei iCloud-synchronisierten
  Dokumenten ``~/Music`` bzw. ``~/Library``, siehe :func:`documents_in_icloud`) und
  ``config.Settings`` löst sie auf.

Typisch nach der Installation::

    /Applications/
    ├── tv2m4b.app          ← die Anwendung (wird nie beschrieben)
    └── tv2m4b.ini          ← Konfiguration
    ~/Documents/tv2m4b/
    ├── archiv/             ← fertige .m4b-Dateien
    ├── arbeit/             ← temporäre Dateien, Warteliste (queue.json), Cover-Bilder
    └── logs/               ← Logdateien

Mit relativen Datenordnern (``archiv``, ``arbeit``, ``logs``) liegt weiterhin alles neben
der App – der „portable“ Betrieb, z. B. auf einem USB-Stick (bis 0.3.0 die Vorgabe).

Warum nicht *im* .app-Bundle? Schreiben ins Bundle zerstört die Code-Signatur
(wichtig für die spätere Notarisierung) und ist unter /Applications ohnehin
nicht erlaubt.

Sonderfälle für den Basisordner: Startet man eine heruntergeladene, noch unter
Quarantäne stehende App direkt aus dem Download-Ordner, führt macOS sie aus
einem zufälligen, schreibgeschützten Pfad aus („App Translocation“). Das erkennen
wir und weichen dann auf ``~/Library/Application Support/tv2m4b`` aus (die GUI
zeigt einen Hinweis, wie man das behebt). Dasselbe gilt, wenn der Ordner der App
nicht beschreibbar ist (z. B. ``/Applications`` bei einem Standardkonto).
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from . import APP_NAME


def is_frozen() -> bool:
    """True, wenn wir als gebündelte App (PyInstaller) laufen."""
    return bool(getattr(sys, "frozen", False))


def project_root() -> Path:
    """Wurzelverzeichnis des Quellcodes (nur im Entwicklungsmodus sinnvoll)."""
    return Path(__file__).resolve().parent.parent


def app_location() -> Path:
    """Verzeichnis, in dem die Anwendung „liegt“.

    * Gebündelt: der Ordner, der ``tv2m4b.app`` enthält.
    * Entwicklung: das Projektverzeichnis.
    """
    if is_frozen():
        exe = Path(sys.executable).resolve()
        for parent in exe.parents:
            if parent.suffix == ".app":
                return parent.parent
        return exe.parent
    return project_root()


def is_translocated() -> bool:
    """Läuft die App aus einem von macOS „translozierten“ Pfad?"""
    return "/AppTranslocation/" in str(Path(sys.executable).resolve())


def documents_in_icloud() -> bool:
    """Wird der Ordner „Dokumente“ mit iCloud Drive synchronisiert? (seit 0.3.2)

    macOS-Einstellung „Schreibtisch & Dokumente“ (Systemeinstellungen → Apple-Account →
    iCloud → iCloud Drive). Zwei Anzeichen, eines genügt:

    * Finder-Einstellung ``FXICloudDriveDesktop`` = 1 (``defaults read com.apple.finder``),
    * der Ordner ``~/Library/Mobile Documents/com~apple~CloudDocs/Documents`` existiert.

    Fehler beim Abfragen gelten als „nein“ – im Zweifel bleibt der Vorschlag „Dokumente“.
    """
    import subprocess

    home = Path.home()
    if (home / "Library" / "Mobile Documents" / "com~apple~CloudDocs" / "Documents").is_dir():
        return True
    try:
        out = subprocess.run(["defaults", "read", "com.apple.finder", "FXICloudDriveDesktop"],
                             capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0 and out.stdout.strip() in ("1", "true", "YES")


def _writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".tv2m4b_write_test"
        probe.write_text("ok")
        probe.unlink()
        return True
    except OSError:
        return False


def base_dir() -> Path:
    """Basisverzeichnis: Ort der ``tv2m4b.ini`` und Bezug für relative Pfade.

    Die Datenordner liegen normalerweise woanders (absolute Pfade aus dem
    Willkommensdialog). Nur relative Angaben in der INI werden relativ zu diesem
    Verzeichnis aufgelöst – so bleibt im portablen Betrieb der ganze Ordner
    verschiebbar (z. B. auf einen USB-Stick).
    """
    override = os.environ.get("TV2M4B_HOME")  # für Tests und Sonderfälle
    if override:
        return Path(override).expanduser().resolve()
    loc = app_location()
    if not is_translocated() and _writable(loc):
        return loc
    fallback = Path.home() / "Library" / "Application Support" / APP_NAME
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def resource_path(relative: str) -> Path:
    """Pfad zu einer mitgelieferten Ressource (``resources/…``)."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "resources" / relative
    return project_root() / "resources" / relative


def manual_path() -> Path | None:
    """Benutzerhandbuch für „Hilfe → tv2m4b-Benutzerhandbuch“ finden.

    * Gebündelte App: ``resources/docs/Benutzerhandbuch.pdf`` im Bundle (legt
      packaging/tv2m4b.spec hinein; nur gelesen, nie beschrieben).
    * Entwicklung: das zuletzt gebaute PDF unter ``build/docs``, ersatzweise die
      Markdown-Quelle ``docs/BENUTZERHANDBUCH.md``.

    ``None``, wenn nichts davon existiert.
    """
    if is_frozen():
        candidates = [resource_path("docs/Benutzerhandbuch.pdf")]
    else:
        root = project_root()
        candidates = [root / "build" / "docs" / "Benutzerhandbuch.pdf", root / "docs" / "BENUTZERHANDBUCH.md"]
    return next((c for c in candidates if c.is_file()), None)


def find_tool(name: str) -> str | None:
    """Externes Programm (ffmpeg, ffprobe, afconvert) finden.

    Suchreihenfolge:
    1. im App-Bundle mitgeliefert (``Contents/Resources/bin`` bzw. ``_MEIPASS/bin``)
    2. im Projekt unter ``vendor/bin`` (Entwicklung, via scripts/fetch_ffmpeg.sh)
    3. typische Systempfade (Homebrew, /usr/bin) und ``PATH``
    """
    candidates: list[Path] = []
    if is_frozen():
        meipass = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        candidates += [meipass / "bin" / name, Path(sys.executable).parent.parent / "Resources" / "bin" / name]
    candidates += [project_root() / "vendor" / "bin" / name]
    candidates += [Path("/opt/homebrew/bin") / name, Path("/usr/local/bin") / name, Path("/usr/bin") / name]
    for c in candidates:
        if c.is_file() and os.access(c, os.X_OK):
            return str(c)
    return shutil.which(name)
