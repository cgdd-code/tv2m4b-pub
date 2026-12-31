# SPDX-License-Identifier: GPL-3.0-or-later
"""``DirectClient``: Suche über alle Sender, Staffeln laden, Mediathek-Adressen öffnen."""

from __future__ import annotations

import base64
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from urllib.parse import urlsplit

from ..mvw_api import ALL_CHANNELS, SearchParams, SearchResult
from .ard import Ard
from .arte import Arte
from .base import UNRELATED, Item, Provider, ProviderError, Resolved, SeriesLink, filter_relevant, title_rank
from .convert import to_episodes
from .dreisat import Dreisat
from .http import Http
from .zdf import Zdf

log = logging.getLogger(__name__)

#: Sender der Auswahl, die es nur bei MediathekViewWeb gibt
UNSUPPORTED = ("ORF", "SRF", "DW", "ARTE.FR", "ARTE.EN")
#: ZDFneo, ZDFinfo und ZDF-tivi führt die ZDF-Mediathek ohne eigene Kennzeichnung.
_ZDF_FAMILY = {"ZDF", "ZDF-tivi", "ZDFinfo", "ZDFneo"}
#: Diese Wörter stehen nicht in den Titeln der Sender, sondern wählen die Fassung.
_AD_WORDS = re.compile(r"\b(h(ö|oe)rfassung(en)?|audiodeskription(en)?)\b", re.I)
MAX_SERIES = 12


def is_url(text: str) -> bool:
    return bool(re.match(r"https?://", text.strip(), re.I))


@lru_cache(maxsize=20000)
def web_key(url: str) -> str:
    """Kennung einer Sendung aus ihrer Mediathek-Adresse – gleich für beide Suchen (leer = keine).

    Damit gilt „✓ bereits in Warteliste oder Archiv“ auch, wenn das Hörbuch aus einem Treffer von
    MediathekViewWeb entstand, dessen eigene Kennungen die Sender nicht kennen.
    """
    u = urlsplit(url)
    host, parts = (u.hostname or "").lower(), [p for p in u.path.split("/") if p]
    if not parts:
        return ""
    last = parts[-1].removesuffix(".html")
    if host.endswith("ardmediathek.de"):
        try:  # Fassungen haben eigene Kennungen: „crid://…/audiodeskription“
            plain = base64.urlsafe_b64decode(last + "=" * (-len(last) % 4)).decode()
            last = re.sub(r"/(audiodeskription|gebaerdensprache|klare-?sprache)$", "", plain)
        except ValueError:
            pass
        return f"web:ard:{last}"
    if host.endswith("zdf.de"):
        return f"web:zdf:{last}"
    if host.endswith("3sat.de"):
        return f"web:3sat:{last}"
    if host.endswith("arte.tv"):
        found = next((p for p in parts if re.fullmatch(r"\d{6}-\d{3}-[A-Z]", p)), "")
        return f"web:arte:{found}" if found else ""
    return ""


class DirectClient:
    """Sucht gleichzeitig bei den Sendern. Fällt einer aus, liefern die übrigen trotzdem."""

    def __init__(self, http: Http | None = None):
        self.http = http or Http()
        self.providers: list[Provider] = [Ard(self.http), Zdf(self.http), Dreisat(self.http), Arte(self.http)]
        self._next: dict[str, str] = {}  # Sender → nächste Seite

    def close(self) -> None:
        self.http.close()

    # -- Suche --------------------------------------------------------------
    def _selected(self, channels: set[str]) -> list[Provider]:
        """Sender, die für die Auswahl gefragt werden müssen (leer = alle)."""
        if not channels:
            return self.providers
        special = {"ZDF": _ZDF_FAMILY, "3sat": {"3Sat"}, "ARTE": {"ARTE.DE"}}
        ard = channels - set(UNSUPPORTED) - _ZDF_FAMILY - {"3Sat", "ARTE.DE"}
        return [p for p in self.providers if (ard if p.name == "ARD" else channels & special[p.name])]

    def search(self, p: SearchParams) -> SearchResult:
        """Suche bzw. (``p.offset`` > 0) die nächsten Seiten derselben Suche."""
        if is_url(p.text):
            return self.open_url(p.text.strip())
        query = " ".join(_AD_WORDS.sub(" ", p.text).split())
        ad_only = bool(_AD_WORDS.search(p.text))
        query = query or p.text.strip()
        if not query:
            raise ProviderError("Bitte einen Suchbegriff eingeben. Ganze Sender auflisten kann nur die Suche über "
                                "MediathekViewWeb (Einstellungen → Suche).")
        channels = set(p.channels)
        if channels >= set(ALL_CHANNELS) - set(UNSUPPORTED):
            channels = set()  # alle gewählt = kein Filter
        chosen = self._selected(channels)
        if not chosen:
            raise ProviderError(f"Die gewählten Sender ({', '.join(p.channels)}) gibt es nur bei MediathekViewWeb. "
                                "Die Quelle lässt sich in den Einstellungen unter „Suche“ umstellen.")
        if p.offset == 0:
            pages = dict.fromkeys((x.name for x in chosen), None)
        else:
            pages = {x.name: self._next[x.name] for x in chosen if x.name in self._next}
        self._next = {}

        def ask(provider: Provider):
            try:
                return provider.search(query, pages[provider.name]), ""
            except ProviderError as e:
                log.warning("Suche bei %s fehlgeschlagen: %s", provider.name, e)
                return None, f"{provider.name}: {e}"
            except Exception as e:  # geänderte Schnittstelle: die anderen Sender nicht mitreißen
                log.exception("Suche bei %s: unerwartete Antwort", provider.name)
                return None, f"{provider.name}: unerwartete Antwort ({type(e).__name__})"

        asked = [x for x in chosen if x.name in pages]
        with ThreadPoolExecutor(max(1, len(asked))) as pool:
            answers = list(pool.map(ask, asked))
        errors = [e for _, e in answers if e]
        if asked and len(errors) == len(asked):
            raise ProviderError("\n\n".join(errors))
        items: list[Item] = []
        series: list[SeriesLink] = []
        for provider, (page, _) in zip(asked, answers):
            if page:
                items += page.items
                series += page.series
                if page.next_page:
                    self._next[provider.name] = page.next_page
        if not p.search_description:
            items = filter_relevant(items, query, lambda i: f"{i.topic} {i.title} {i.channel}")
        items.sort(key=lambda i: (min(title_rank(query, i.topic), title_rank(query, i.title)), -i.timestamp))
        result = self._result(items, errors, p, channels)
        if ad_only:
            result.episodes = [e for e in result.episodes if e.is_audio_description]
        result.series = _rank_series(query, series) if p.offset == 0 else []
        result.offset = p.offset
        log.info("Direkte Suche %r: %d Einträge, %d Serien, Fehler: %s", query, len(result.episodes),
                 len(result.series), errors or "keine")
        return result

    def _result(self, items: list[Item], errors: list[str], p: SearchParams | None = None,
                channels: set[str] = frozenset()) -> SearchResult:
        blocked = sum(i.blocked for i in items)
        notes = list(errors)
        if blocked:
            notes.append(f"{blocked} Sendung(en) derzeit gesperrt (Jugendschutz: nur nachts, oder nicht in deinem Land)")
        episodes = [e for i in items if not i.blocked for e in to_episodes(i)]
        if p:
            wanted = set(channels)
            if wanted & _ZDF_FAMILY:
                wanted |= {"ZDF"}
            episodes = [e for e in episodes if (not wanted or e.channel in wanted)
                        and (not p.duration_min or e.duration >= p.duration_min * 60)
                        and (not p.duration_max or e.duration <= p.duration_max * 60)]
        return SearchResult(episodes, len(episodes), 0, len(items), notes=notes, more=bool(self._next))

    # -- Staffeln und Adressen ------------------------------------------------
    def _for_url(self, url: str) -> Provider:
        host = (urlsplit(url).hostname or "").lower()
        for p in self.providers:
            if any(host == h or host.endswith("." + h) for h in p.hosts):
                return p
        raise ProviderError("Diese Adresse wird nicht unterstützt. Möglich sind Adressen aus den Mediatheken von "
                            "ARD, ZDF, 3sat und ARTE.")

    def open_url(self, url: str) -> SearchResult:
        """Sendung, Staffel oder Sammlung öffnen. Nur ``series`` gesetzt = erst Staffel wählen."""
        return self._resolved(self._for_url(url), url)

    def load_season(self, link: SeriesLink, season: int | None) -> SearchResult:
        """Alle Folgen einer Staffel (``None``: einer Serie ohne Staffeln)."""
        provider = self._for_url(link.url)
        return self._resolved(provider, provider.season_url(link, season))

    def _resolved(self, provider: Provider, url: str) -> SearchResult:
        self._next = {}
        try:
            r: Resolved = provider.resolve(url)
        except ProviderError:
            raise
        except Exception as e:
            log.exception("%s: unerwartete Antwort für %s", provider.name, url)
            raise ProviderError(f"{provider.name} hat unerwartet geantwortet ({type(e).__name__}). Vielleicht wurde "
                                "die Mediathek geändert – die Suche über MediathekViewWeb geht weiterhin.") from e
        result = self._result(sorted(r.items, key=lambda i: (i.season, i.episode, i.timestamp)), [])
        result.series = [r.series] if r.series else []
        return result


def _rank_series(query: str, series: list[SeriesLink]) -> list[SeriesLink]:
    """Passende Serien zuerst; Unpassendes nur, wenn es nichts Besseres gibt."""
    ranked = sorted(((title_rank(query, s.title), not s.seasons, n, s) for n, s in enumerate(series)),
                    key=lambda x: x[:3])
    related = [s for rank, _, _, s in ranked if rank < UNRELATED]
    unique: dict[tuple[str, str], SeriesLink] = {}
    for s in related:
        unique.setdefault((s.provider, s.title.casefold()), s)
    return list(unique.values())[:MAX_SERIES]
