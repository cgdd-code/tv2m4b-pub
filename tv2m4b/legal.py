"""Rechtliche Texte und Projektangaben an einem Ort (seit 0.3.1).

Verwendet vom Über-Dialog, vom Willkommensdialog und von den Einstellungen; README und
Benutzerhandbuch geben dieselben Texte wieder (``tests/test_legal.py`` prüft, dass sie
übereinstimmen). GUI-unabhängig, damit testbar.

Lizenzentscheidung: Der eigene Quellcode steht unter der **MIT-Lizenz** – der freiesten
Lizenz, die mit allen Bestandteilen verträglich ist. Ausnahme seit 0.5.0: ``tv2m4b/providers/``
ist aus oerr-dl bzw. MediathekView abgeleitet und steht unter der **GPL-3.0**. Weil die fertige App aber
**mutagen** (GPL-2.0-or-later) einbindet und **ffmpeg** (GPL) mitliefert, gelten für die
Weitergabe der App (DMG) als Ganzes die Bedingungen der GPL: Wer sie weitergibt, muss den
Quellcode mitgeben bzw. anbieten. ``scripts/build_app.sh`` legt ihn deshalb als ZIP in die
DMG (Ordner „Quellcode“). Das ist keine Rechtsberatung.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Projektseite (öffentliches Repository; die Entwicklung läuft in einem privaten Repo)
PROJECT_URL = "https://github.com/cgdd-code/tv2m4b-pub"
#: Fehler melden (Vorlage „Fehlerbericht“ in .github/ISSUE_TEMPLATE)
ISSUES_URL = PROJECT_URL + "/issues/new/choose"

#: Lizenz des eigenen Quellcodes
LICENSE_NAME = "MIT-Lizenz"
COPYRIGHT = "Copyright © 2026 cgdd-code"

#: Hinweis auf die Entstehung des Projekts („Vibe Coding“)
VIBECODE = (
    "tv2m4b ist ein Vibe-Coding-Projekt: Der Programmcode entstand im Dialog mit einer KI "
    "(Claude Code von Anthropic). Der Projektinhaber hat die Anforderungen vorgegeben, die "
    "Ergebnisse ausprobiert und abgenommen – den Code aber nicht Zeile für Zeile selbst geschrieben "
    "oder durchgesehen. Über tausend automatische Tests sichern die Funktionen ab."
)

#: Haftungsausschluss (Absätze)
DISCLAIMER = (
    "tv2m4b wird kostenlos und ohne jede Gewährleistung bereitgestellt. Die Nutzung erfolgt auf "
    "eigene Verantwortung. Soweit gesetzlich zulässig, haften die Urheber nicht für Schäden, "
    "Datenverluste oder sonstige Folgen der Nutzung; ausgenommen sind Vorsatz, grobe "
    "Fahrlässigkeit und Schäden aus der Verletzung von Leben, Körper oder Gesundheit.",
    "tv2m4b ist ein privates Hobbyprojekt und steht in keiner Verbindung zu den Rundfunkanstalten "
    "(z. B. ARD, ZDF, ORF, SRF, ARTE, 3sat), zu MediathekView, MediathekViewWeb, Audiobookshelf oder Apple.",
    "Die Inhalte der Mediatheken und meist auch eigene Filmdateien sind urheberrechtlich geschützt. "
    "Die erzeugten Hörbücher sind nur für den privaten Gebrauch bestimmt und dürfen nicht weitergegeben oder veröffentlicht werden. "
    "Für die Einhaltung der geltenden Gesetze ist jede Nutzerin und jeder Nutzer selbst verantwortlich.",
)


#: Datenschutzhinweis (seit 0.3.3): welche Daten gehen an wen
PRIVACY = (
    "tv2m4b sammelt keine Nutzungsdaten und sendet nichts an den Entwickler – es gibt keine Telemetrie. "
    "Verbindungen entstehen nur für die eigentliche Arbeit: Suchanfragen gehen an die Mediatheken von "
    "ARD, ZDF, 3sat und ARTE – oder, wenn du das in den Einstellungen wählst, an MediathekViewWeb "
    "(mediathekviewweb.de) –, Downloads an die Server der Sender. Eigene Videos, die du importierst, "
    "bleiben auf deinem Mac und werden nur gelesen. Ist in den Einstellungen eine andere "
    "Namensauflösung gewählt, fragt tv2m4b bei Cloudflare (1.1.1.1) bzw. Quad9 (9.9.9.9) nach den "
    "Adressen der Server. Nur wenn du es einrichtest, verbindet sich tv2m4b mit deinem eigenen "
    "WebDAV- oder Audiobookshelf-Server; Passwörter und Schlüssel liegen im macOS-Schlüsselbund "
    "(oder auf Wunsch in der Einstellungsdatei). Protokolle bleiben auf deinem Mac."
)


@dataclass(frozen=True)
class Component:
    """Mitgelieferter Bestandteil und seine Lizenz."""

    name: str
    license: str
    note: str = ""


#: Bestandteile der fertigen App (Reihenfolge wie im Über-Dialog)
COMPONENTS: tuple[Component, ...] = (
    Component("Qt for Python (PySide6) / Qt", "LGPL-3.0", "dynamisch eingebunden, austauschbar"),
    Component("mutagen", "GPL-2.0-or-later", "Metadaten lesen und schreiben"),
    Component("FFmpeg / ffprobe", "GPL", "eigenständige Programme (Build von ffmpeg.martin-riedl.de); "
                                         "Quellcode: ffmpeg.org"),
    Component("Sendersuche (oerr-dl, MediathekView)", "GPL-3.0", "tv2m4b/providers, Lizenztext liegt dort"),
    Component("Pillow", "MIT-CMU", "Bildbearbeitung"),
    Component("httpx, httpcore, idna", "BSD-3-Clause", "Netzwerk"),
    Component("h2, hpack, hyperframe, anyio", "MIT", "HTTP/2, DNS-over-HTTPS"),
    Component("certifi", "MPL-2.0", "Stammzertifikate"),
    Component("keyring und jaraco.*", "MIT", "macOS-Schlüsselbund"),
    Component("26 Schriften (z. B. Lato, Bebas Neue)", "SIL Open Font License 1.1",
              "Lizenztexte in resources/fonts"),
    Component("afconvert", "Teil von macOS", "nicht mitgeliefert"),
)

#: Kurzfassung der Lizenzlage für Über-Dialog, README und Handbuch
LICENSE_SUMMARY = (
    "Der Quellcode von tv2m4b steht unter der MIT-Lizenz (Datei LICENSE), ausgenommen die direkte "
    "Sendersuche im Ordner tv2m4b/providers: Sie beruht auf oerr-dl und MediathekView und steht unter der "
    "GPL-3.0. Die fertige App enthält zusätzlich Bestandteile unter der GPL (mutagen, FFmpeg). Wer die App weitergibt, muss deshalb "
    "den Quellcode mitgeben – er liegt in der DMG im Ordner „Quellcode“."
)


def disclaimer_text(sep: str = "\n\n") -> str:
    """Haftungsausschluss als ein Text (Absätze mit ``sep`` getrennt)."""
    return sep.join(DISCLAIMER)
