"""Hörfassung ↔ Normalfassung: gemischte Auswahl erkennen und die jeweils andere Fassung finden.

„Staffel laden“ hakt je Folge die Hörfassung an, wenn es sie gibt. Hat nur ein Teil der Staffel eine,
entstünde mit „Als ein Hörbuch“ ein gemischtes Hörbuch. Der Suchreiter warnt dann und tauscht auf
Wunsch die Fassungen aus – zuerst aus den schon geladenen Treffern (``swap``), danach mit einer
neuen Suche (``find``).
"""

from __future__ import annotations

import logging
import re
from typing import Callable

from .models import Episode
from .mvw_api import SearchParams
from .series import parse_number, strip_numbering

log = logging.getLogger(__name__)

#: So weit dürfen die Laufzeiten zweier Fassungen derselben Folge auseinanderliegen.
DURATION_TOLERANCE = 0.10

#: Weder Hörfassung noch gewöhnliche Normalfassung – nie zum Tauschen anbieten.
_SPECIAL = re.compile(r"originalversion|\bO(V|mU)\b|klare sprache|gebärden|englische fassung", re.I)


def is_mixed(episodes: list[Episode]) -> bool:
    """Enthält die Auswahl sowohl Hörfassungen als auch Normalfassungen?"""
    return len({e.is_audio_description for e in episodes}) > 1


def _number(ep: Episode) -> tuple | None:
    n = parse_number(ep.title)
    return (n.season, n.episode, n.part) if n else None


def _same_episode(a: Episode, b: Episode) -> bool:
    """Dieselbe Folge, unabhängig von der Fassung und davon, über welchen Sender sie gefunden wurde."""
    return (a.topic.strip().casefold() == b.topic.strip().casefold()
            and _number(a) == _number(b)
            and strip_numbering(a.clean_title).casefold() == strip_numbering(b.clean_title).casefold()
            and (not a.duration or not b.duration
                 or abs(a.duration - b.duration) <= DURATION_TOLERANCE * max(a.duration, b.duration)))


def counterpart(ep: Episode, pool: list[Episode], want_ad: bool) -> Episode | None:
    """Die gewünschte Fassung von ``ep`` aus ``pool`` (``None`` = nicht dabei)."""
    fits = [e for e in pool if e.is_audio_description == want_ad and not _SPECIAL.search(e.title)]
    # Direkte Suche: Beide Fassungen stammen aus demselben Eintrag, die Kennung unterscheidet nur „#ad“.
    base = ep.id.removesuffix("#ad")
    for e in fits:
        if e.id.removesuffix("#ad") == base:
            return e
    found = [e for e in fits if _same_episode(ep, e)]
    # Mehrere Treffer: gleicher Sender, dann mit Untertiteln (liefern Kapitelnamen), dann der neueste
    return max(found, key=lambda e: (e.channel == ep.channel, bool(e.url_subtitle), e.timestamp), default=None)


def swap(episodes: list[Episode], pool: list[Episode], want_ad: bool) -> tuple[list[Episode], list[Episode]]:
    """Alle Sendungen auf eine Fassung bringen.

    :return: (Liste in gleicher Reihenfolge – nicht Gefundenes bleibt, wie es war –, Sendungen ohne
              die gewünschte Fassung)
    """
    out: list[Episode] = []
    missing: list[Episode] = []
    for e in episodes:
        new = e if e.is_audio_description == want_ad else counterpart(e, pool, want_ad)
        if new is None:
            missing.append(e)
        out.append(new or e)
    return out, missing


def find(client, missing: list[Episode], want_ad: bool,
         report: Callable[[float, str], None] = lambda _f, _t: None) -> tuple[list[Episode], list[str]]:
    """Fehlende Fassungen suchen: erst je Serie einmal, dann je noch fehlender Folge nach ihrem Titel.

    ``client`` ist ``MediathekClient`` oder ``DirectClient``. Fehler brechen nicht ab, sondern werden
    gemeldet – sonst sähe ein Ausfall aus wie „gibt es nicht“.

    :return: (gefundene Sendungen als ``pool`` für ``swap``, Fehlermeldungen ohne Wiederholung)
    """
    pool: list[Episode] = []
    problems: list[str] = []

    def ask(text: str) -> None:
        try:
            res = client.search(SearchParams(text))
        except Exception as e:  # Netzwerk, geänderte Schnittstelle …
            log.warning("Suche nach anderer Fassung (%r) fehlgeschlagen: %s", text, e)
            new = [str(e) or type(e).__name__]
        else:
            pool.extend(res.episodes)
            new = res.notes
        problems.extend(p for p in new if p not in problems)

    asked = {""}
    for topic in dict.fromkeys(e.topic.strip() for e in missing):
        if topic:
            asked.add(topic.casefold())
            report(0.0, f"Suche nach „{topic}“ …")
            ask(topic)
    for n, e in enumerate(missing):
        title = strip_numbering(e.clean_title)
        if title.casefold() in asked or counterpart(e, pool, want_ad):
            continue
        asked.add(title.casefold())
        report(n / len(missing), f"Andere Fassung suchen: {n + 1} von {len(missing)} …")
        ask(title)
    return pool, problems
