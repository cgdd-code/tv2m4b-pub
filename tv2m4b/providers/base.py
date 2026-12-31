# SPDX-License-Identifier: GPL-3.0-or-later
"""Datentypen, Fehler und Helfer der Sender-Module (nach ``oerr-core`` und ``util.rs`` aus oerr-dl)."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

#: Gleichzeitige Detailabfragen je Sender
CONCURRENCY = 6
#: So viele Folgen einer Reihe **ohne** Staffeln werden höchstens geladen („Kulturzeit“ hat über 1500)
MAX_EPISODES = 96

# Fassungen einer Sendung
NORMAL, AD, ORIGINAL, OTHER = "normal", "ad", "original", "andere"


class ProviderError(Exception):
    """Fehler eines Senders (Meldung ist für die Anzeige gedacht)."""


class NotFound(ProviderError):
    """Seite oder Video gibt es nicht (mehr)."""


class Busy(ProviderError):
    """Der Sender nimmt vorübergehend keine Anfragen an."""


@dataclass
class Variant:
    """Eine abrufbare Fassung: Art, Sprache, Bildhöhe und Adresse."""

    kind: str
    language: str
    height: int  # 0 = unbekannt
    url: str
    hls: bool = False


@dataclass
class Item:
    """Eine Sendung mit allen Fassungen."""

    id: str  # „zdf:bangkok-112“
    channel: str  # Schreibweise wie in ``mvw_api.CHANNEL_GROUPS``
    topic: str
    title: str
    season: int = 0
    episode: int = 0
    description: str = ""
    url: str = ""
    timestamp: int = 0
    duration: int = 0
    variants: list[Variant] = field(default_factory=list)
    subtitle: str = ""
    blocked: bool = False  # Jugendschutz oder Ländersperre: gerade nicht abrufbar


@dataclass
class SeriesLink:
    """Serie, die sich vollständig laden lässt."""

    provider: str  # Anzeigename, z. B. „ZDF“
    title: str
    url: str
    seasons: list[int] = field(default_factory=list)  # aufsteigend; leer = keine Staffeln, nur „alle Folgen“


@dataclass
class Page:
    """Eine Seite Suchergebnisse."""

    items: list[Item]
    next_page: str | None = None
    total: int | None = None
    series: list[SeriesLink] = field(default_factory=list)


@dataclass
class Resolved:
    """Inhalt einer Mediathek-Adresse. Ohne ``items`` muss erst eine Staffel gewählt werden."""

    title: str
    items: list[Item]
    series: SeriesLink | None = None


class Provider:
    """Gemeinsame Schnittstelle der Sender."""

    name = ""
    hosts: tuple[str, ...] = ()

    def search(self, query: str, page: str | None = None) -> Page:
        raise NotImplementedError

    def resolve(self, url: str) -> Resolved:
        """Adresse einer Sendung, Serie oder Sammlung auflösen."""
        raise NotImplementedError

    def season_url(self, link: SeriesLink, season: int | None) -> str:
        """Adresse einer Staffel (``None`` = alle Folgen einer Serie ohne Staffeln)."""
        return link.url


# ---------------------------------------------------------------------------
# Helfer
# ---------------------------------------------------------------------------

def dig(value, *keys, default=None):
    """Verschachtelten JSON-Wert lesen, ohne an fehlenden Feldern oder ``null`` zu scheitern."""
    for k in keys:
        if isinstance(value, dict):
            value = value.get(k)
        elif isinstance(value, list) and isinstance(k, int) and -len(value) <= k < len(value):
            value = value[k]
        else:
            return default
    return default if value is None else value


def number(value) -> int:
    """Ganzzahl aus Zahl oder Text, sonst 0."""
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def unix_time(text: str | None) -> int:
    """RFC-3339-Zeitangabe als Unix-Zeit (0 = unbekannt)."""
    try:
        d = datetime.fromisoformat(text or "")
    except ValueError:
        return 0
    return int((d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp())


def age_open(age: int, now: datetime | None = None) -> bool:
    """Darf eine Sendung mit dieser Altersfreigabe jetzt laufen (ab 16: 22–6 Uhr, ab 18: 23–6 Uhr)?"""
    if age < 16:
        return True
    hour = (now or datetime.now(ZoneInfo("Europe/Berlin"))).hour
    return hour < 6 or hour >= (23 if age >= 18 else 22)


def age_of(text) -> int:
    """Altersfreigabe aus „FSK12“, „fsk16“, „6“ oder „none“."""
    m = re.search(r"\d+", str(text or ""))
    return int(m.group()) if m and int(m.group()) <= 18 else 0


_TRAILER = re.compile(r"\b(trailer|vorschau|teaser|sneak peek)\b", re.I)


def is_trailer(title: str) -> bool:
    return bool(_TRAILER.search(title))


def search_terms(text: str) -> list[str]:
    """Wörter in Kleinbuchstaben ohne Satzzeichen, für den Vergleich mit Suchbegriffen."""
    return re.sub(r"[\W_]+", " ", text.lower()).split()


def filter_relevant(items: list, query: str, text) -> list:
    """Bei mehreren Suchwörtern nur Treffer behalten, die alle enthalten – gibt es keine, alle.

    Vorlage: ``ZdfOnlineSearchService.filterRelevantTo`` (MediathekView).
    """
    terms = [t for t in search_terms(query) if len(t) > 1 or t.isdigit()]
    if len(terms) < 2:
        return items
    kept = [i for i in items if all(t in " ".join(search_terms(text(i))) for t in terms)]
    return kept or items


UNRELATED = 3


def title_rank(query: str, title: str) -> int:
    """Wie gut passt ein Titel? 0 gleich, 1 enthält den Suchbegriff am Stück, 2 alle Wörter, sonst 3."""
    q, t = " ".join(search_terms(query)), " ".join(search_terms(title))
    if not q:
        return UNRELATED
    if q == t:
        return 0
    if f" {q} " in f" {t} ":
        return 1
    return 2 if all(w in t for w in q.split()) else UNRELATED


def map_concurrent(items: list, func) -> list:
    """``func`` für alle Elemente gleichzeitig ausführen; Reihenfolge bleibt, ``None`` entfällt.

    Lehnt der Sender Anfragen ab (``Busy``), bricht das Ganze ab – sonst fehlten Folgen ohne
    Hinweis. Andere Fehler einzelner Folgen stören nur, wenn **alle** scheitern.
    """
    if not items:
        return []

    def guarded(item):
        try:
            return func(item), None
        except ProviderError as e:
            return None, e

    with ThreadPoolExecutor(CONCURRENCY) as pool:
        results = list(pool.map(guarded, items))
    errors = [e for _, e in results if e]
    busy = next((e for e in errors if isinstance(e, Busy)), None)
    if busy or len(errors) == len(items):
        raise busy or errors[0]
    return [r for r, _ in results if r is not None]
