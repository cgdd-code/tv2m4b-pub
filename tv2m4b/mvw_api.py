"""Client für die Such-API von MediathekViewWeb (https://mediathekviewweb.de).

API-Kurzbeschreibung (siehe github.com/mediathekview/mediathekviewweb):

* ``POST https://mediathekviewweb.de/api/query``
* Body: JSON, Content-Type ``text/plain`` (so verlangt es die API)::

      {"queries": [{"fields": ["title", "topic"], "query": "tatort"},
                   {"fields": ["channel"], "query": "ard"}],
       "sortBy": "timestamp", "sortOrder": "desc", "future": false,
       "offset": 0, "size": 200, "duration_min": 600, "duration_max": 7200}

* Mehrere Query-Objekte mit **unterschiedlichen** Feldern werden UND-verknüpft,
  Query-Objekte mit **gleichen** Feldern ODER-verknüpft (empirisch geprüft).
  Damit lässt sich eine Senderauswahl als ODER-Liste abbilden.
* Die Sendersuche ist eine Wortsuche („ard“ trifft auch „ARD-alpha“) – daher
  filtern wir zusätzlich exakt auf Clientseite.

Die API ist ein ehrenamtlich betriebener Dienst. Wir senden einen eindeutigen
User-Agent, fragen seitenweise ab und vermeiden Anfragen bei jedem Tastendruck.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import httpx

from . import __version__
from .models import Episode

log = logging.getLogger(__name__)

API_URL = "https://mediathekviewweb.de/api/query"
USER_AGENT = f"tv2m4b/{__version__} (Desktop-App; +https://github.com/mediathekview/mediathekviewweb)"

# ---------------------------------------------------------------------------
# Sender und Sendergruppen
# ---------------------------------------------------------------------------

#: Sendernamen exakt so, wie MediathekViewWeb sie liefert.
CHANNEL_GROUPS: dict[str, list[str]] = {
    "Deutschland": [
        "ARD", "ARD-alpha", "BR", "DW", "Funk.net", "HR", "KiKA", "MDR", "NDR", "ONE",
        "PHOENIX", "Radio Bremen TV", "RBB", "SR", "SWR", "tagesschau24", "WDR",
        "ZDF", "ZDF-tivi", "ZDFinfo", "ZDFneo",
    ],
    "Österreich": ["ORF"],
    "Schweiz": ["SRF"],
    # Gemeinschaftsprogramme, die keinem Land eindeutig zuzuordnen sind
    "International": ["3Sat", "ARTE.DE", "ARTE.FR", "ARTE.EN"],
}

ALL_CHANNELS: list[str] = [c for group in CHANNEL_GROUPS.values() for c in group]


@dataclass
class SearchParams:
    """Parameter einer Suche (entsprechen den Filtern in der GUI)."""

    text: str
    channels: list[str] = field(default_factory=list)  # leer = alle Sender
    duration_min: int = 0  # Minuten
    duration_max: int = 0  # Minuten
    search_description: bool = False
    offset: int = 0
    size: int = 200


@dataclass
class SearchResult:
    episodes: list[Episode]
    total: int  # Gesamtzahl laut API (vor Client-Filter, max. 10000)
    offset: int
    raw_count: int  # Anzahl der von der API gelieferten Einträge dieser Seite
    # -- nur direkte Suche (``providers``, seit 0.5.0) --
    series: list = field(default_factory=list)  # ladbare Serien (``providers.SeriesLink``)
    notes: list[str] = field(default_factory=list)  # Hinweise, z. B. „ZDF: … nicht erreichbar“
    more: bool | None = None  # weitere Treffer? (None = aus offset/raw_count/total ableiten)

    @property
    def has_more(self) -> bool:
        if self.more is not None:
            return self.more
        return self.offset + self.raw_count < self.total and self.raw_count > 0


class MvwError(Exception):
    """Fehler bei der Kommunikation mit MediathekViewWeb."""


def build_query(p: SearchParams) -> dict:
    """Request-Body für die API aus den Suchparametern bauen."""
    queries: list[dict] = []
    fields = ["title", "topic"] + (["description"] if p.search_description else [])
    if p.text.strip():
        queries.append({"fields": fields, "query": p.text.strip()})
    # Senderfilter nur, wenn nicht alle Sender gewählt sind (spart Rechenzeit auf dem Server).
    chosen = [c for c in p.channels if c in ALL_CHANNELS] or list(p.channels)
    if chosen and set(chosen) != set(ALL_CHANNELS):
        for ch in chosen:
            queries.append({"fields": ["channel"], "query": ch})
    body: dict = {
        "queries": queries,
        "sortBy": "timestamp",
        "sortOrder": "desc",
        "future": False,
        "offset": p.offset,
        "size": p.size,
    }
    if p.duration_min > 0:
        body["duration_min"] = p.duration_min * 60
    if p.duration_max > 0:
        body["duration_max"] = p.duration_max * 60
    return body


class MediathekClient:
    """Dünne Hülle um die HTTP-Anfragen inkl. einfacher Drosselung und Wiederholung."""

    MIN_INTERVAL = 0.5  # Sekunden zwischen zwei Anfragen

    def __init__(self, timeout: float = 30.0):
        self._client = httpx.Client(timeout=timeout, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
        self._last_request = 0.0

    def close(self) -> None:
        self._client.close()

    def search(self, p: SearchParams, retries: int = 2) -> SearchResult:
        """Suche ausführen. Wirft ``MvwError`` bei Netzwerk-/API-Fehlern."""
        import json

        body = build_query(p)
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            wait = self.MIN_INTERVAL - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.monotonic()
            try:
                r = self._client.post(API_URL, content=json.dumps(body), headers={"Content-Type": "text/plain"})
                if r.status_code == 429 or r.status_code >= 500:
                    raise MvwError(f"Server antwortet mit HTTP {r.status_code}")
                r.raise_for_status()
                data = r.json()
                if data.get("err"):
                    raise MvwError(f"API-Fehler: {data['err']}")
                res = data["result"]
                raw = res.get("results", [])
                episodes = [Episode.from_api(x) for x in raw]
                if p.channels:
                    wanted = set(p.channels)
                    episodes = [e for e in episodes if e.channel in wanted]
                total = int(res.get("queryInfo", {}).get("totalResults", len(raw)))
                log.info("Suche %r: %d Treffer (Seite %d, %d nach Filter)", p.text, total, p.offset, len(episodes))
                return SearchResult(episodes, total, p.offset, len(raw))
            except (httpx.HTTPError, ValueError, KeyError, MvwError) as e:
                last_exc = e
                log.warning("Suche fehlgeschlagen (Versuch %d): %s", attempt + 1, e)
                time.sleep(1.5 * (attempt + 1))
        raise MvwError(explain_network_error(last_exc, "mediathekviewweb.de"))


def explain_network_error(exc: Exception | None, host: str) -> str:
    """Netzwerkfehler in eine verständliche deutsche Meldung übersetzen."""
    text = str(exc or "")
    low = text.lower()
    if "nodename nor servname" in low or "name or service not known" in low or "errno 8" in low \
            or "temporary failure in name resolution" in low or "getaddrinfo" in low:
        return (f"Der Server {host} konnte nicht gefunden werden (Namensauflösung/DNS fehlgeschlagen).\n\n"
                "Meist ist das eine kurze Störung der Internetverbindung oder des DNS-Servers "
                "(Router, VPN, Werbeblocker). Bitte Verbindung prüfen und in einer Minute erneut versuchen – oder in den "
                "Einstellungen unter „Netzwerk“ Cloudflare bzw. Quad9 für die Namensauflösung wählen.\n\n"
                f"Technische Meldung: {text}")
    if isinstance(exc, httpx.TimeoutException) or "timed out" in low:
        return f"{host} antwortet nicht rechtzeitig. Bitte später erneut versuchen.\n\nTechnische Meldung: {text}"
    if isinstance(exc, httpx.ConnectError):
        return f"Keine Verbindung zu {host}. Bitte Internetverbindung prüfen.\n\nTechnische Meldung: {text}"
    return f"MediathekViewWeb nicht erreichbar: {text}"


def dedupe(episodes: list[Episode]) -> tuple[list[Episode], dict[str, list[Episode]]]:
    """Dubletten zusammenfassen.

    Pro ``dupe_key`` bleibt eine Sendung übrig – bevorzugt die Hörfassung,
    dann die mit Untertiteln, dann die längste, dann die neueste.

    :return: (bereinigte Liste in Originalreihenfolge, Schlüssel → alle Varianten)
    """
    groups: dict[str, list[Episode]] = {}
    for e in episodes:
        groups.setdefault(e.dupe_key, []).append(e)

    def rank(e: Episode):
        return (e.is_audio_description, bool(e.url_subtitle), e.duration, e.timestamp)

    best_ids = {max(g, key=rank).id for g in groups.values()}
    return [e for e in episodes if e.id in best_ids], groups


def sort_for_display(episodes: list[Episode], ad_first: bool = True) -> list[Episode]:
    """Hörfassungen nach oben, sonst Reihenfolge der API (neueste zuerst) beibehalten."""
    if not ad_first:
        return list(episodes)
    return sorted(episodes, key=lambda e: not e.is_audio_description)
