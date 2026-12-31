# SPDX-License-Identifier: GPL-3.0-or-later
"""ARTE (deutsches Angebot): Suche, Sammlungen/Serien, Videoadressen aus der Player-Konfiguration.

Nach ``arte.rs`` aus oerr-dl; Endpunkte und Sammlungen gehen auf MediathekView 15.0.0 zurück
(``ArteOnlineSearchService.kt``, GPL-3.0).

ARTE liefert nur HLS: **eine** Liste je Sendung mit getrennten Ton- und Untertitelspuren aller
Sprachen. Welche Tonspur gemeint ist, steht deshalb als Anhang an der Adresse: ``…m3u8#ad``
(Hörfassung), ``#ut`` (deutsche Untertitel). ``downloader.py`` wertet das aus.
"""

from __future__ import annotations

import re
import threading
from html import unescape
from urllib.parse import urlencode, urlsplit

from .base import (AD, MAX_EPISODES, NORMAL, ORIGINAL, Item, NotFound, Page, Provider, ProviderError, Resolved,
                   SeriesLink, Variant, age_of, age_open, dig, is_trailer, map_concurrent, number, unix_time)
from .http import Http

_ZONES = "https://api.arte.tv/api/emac/v4/de/web/zones/f75e7b54-a37b-4f8f-b01b-dbefa877c041/content?"
_COLLECTION = "https://api-cdn.arte.tv/api/emac/v4/de/web/zones/8fbf35e4-324d-4d3e-a194-28f7d288789b/content?"
_CONFIG = "https://api.arte.tv/api/player/v2/config/de/"
_ID = re.compile(r"\d{6}-\d{3}-[A-Z]|RC-\d{6}")
_SUB_ID = re.compile(r"subCollectionId(?:=|\\u003d)(RC-\d{6})")


class Arte(Provider):
    name = "ARTE"
    hosts = ("arte.tv",)

    def __init__(self, http: Http):
        self.http = http
        self._turn = threading.Lock()  # ARTE bremst schnell: eine Anfrage nach der anderen

    def _json(self, url: str):
        with self._turn:
            return self.http.json(url)

    def search(self, query: str, page: str | None = None) -> Page:
        n = int(page or 1)
        root = self._json(_ZONES + urlencode({"page": n, "query": query}))
        entries = dig(root, "data", default=[])
        series = [SeriesLink("ARTE", e["title"], e["url"]) for e in entries
                  if dig(e, "kind", "isCollection") and e.get("title") and e.get("url")]
        videos = [e for e in entries if not dig(e, "kind", "isCollection") and e.get("programId")
                  and dig(e, "availability", "hasVideoStreams", default=True)]
        items = map_concurrent(videos, lambda e: self._item(e["programId"], e))
        more = n < number(dig(root, "pagination", "pages"))
        return Page(items, str(n + 1) if more else None, number(dig(root, "pagination", "totalCount")), series)

    def resolve(self, url: str) -> Resolved:
        found = next((p for p in urlsplit(url).path.split("/") if _ID.fullmatch(p)), None)
        if not found:
            raise ProviderError("Diese ARTE-Adresse führt weder zu einer Sendung noch zu einer Sammlung.")
        if found.startswith("RC-"):
            return self._collection(found, url)
        item = self._item(found)
        if not item:
            raise NotFound("Unter dieser Adresse gibt es kein abrufbares Video.")
        return Resolved(item.title, [item])

    def _collection(self, coll_id: str, url: str) -> Resolved:
        with self._turn:
            html = self.http.get(url)
        subs = [s for s in dict.fromkeys(_SUB_ID.findall(html)) if s != coll_id] or [coll_id]
        entries: dict[str, dict] = {}
        for sub in subs:
            page = 1
            while len(entries) < MAX_EPISODES:
                root = self._json(_COLLECTION + urlencode({"collectionId": coll_id, "page": page,
                                                           "pageId": "collection", "subCollectionId": sub,
                                                           "type": "collection"}))
                for e in dig(root, "data", default=[]):
                    if e.get("programId") and dig(e, "availability", "hasVideoStreams", default=True):
                        entries.setdefault(e["programId"], e)
                if page >= number(dig(root, "pagination", "pages")):
                    break
                page += 1
        from ..series import strip_numbering

        # Serienname: gemeinsamer Folgentitel („Serie (1/6)“), sonst der Titel der Seite
        m = re.search(r"<title>(.*?)(?: - [^<|]*)?(?: \| ARTE.*?)?</title>", html, re.S)
        names = {strip_numbering(e.get("title") or "") for e in entries.values()}
        title = names.pop() if len(names) == 1 else ""
        title = title or (unescape(m.group(1)).strip() if m else coll_id)
        items = map_concurrent(list(entries.values())[:MAX_EPISODES],
                               lambda e: self._item(e["programId"], e, title))
        if not items:
            raise NotFound("Keine abrufbaren Folgen gefunden.")
        return Resolved(title, items, SeriesLink("ARTE", title, url))

    def _item(self, program: str, entry: dict | None = None, collection: str = "") -> Item | None:
        try:
            config = self._json(_CONFIG + program)
        except NotFound:
            return None
        return build_item(program, dig(config, "data", "attributes", default={}), entry or {}, collection)


def build_item(program: str, attrs: dict, entry: dict, collection: str = "") -> Item | None:
    from ..series import strip_numbering

    meta = attrs.get("metadata") or {}
    main = (meta.get("title") or entry.get("title") or "").strip()
    sub = (meta.get("subtitle") or entry.get("subtitle") or "").strip()
    if not main or dig(entry, "kind", "code") == "TRAILER" or is_trailer(main):
        return None
    variants, subtitle = [], ""
    for s in attrs.get("streams") or []:
        if not s.get("url"):
            continue
        codes = [str(dig(v, "eStat", "ml5", default="")).upper() for v in s.get("versions") or []]
        height = number(re.sub(r"\D", "", str(dig(s, "mainQuality", "label", default=""))))
        # VA… = deutscher Ton, VOA = deutsches Original, VAAUD = deutsche Hörfassung
        german = any(re.match(r"VO?A(?!UD)", c) and c != "VAAUD" for c in codes)
        if german or not codes:
            variants.append(Variant(NORMAL, "deu", height, s["url"], True))
        elif codes:
            variants.append(Variant(ORIGINAL, "orig", height, s["url"], True))
        if "VAAUD" in codes:
            variants.append(Variant(AD, "deu", height, s["url"] + "#ad", True))
        if any("STMA" in c for c in codes):
            subtitle = subtitle or s["url"] + "#ut"
    blocked = bool(dig(attrs, "restriction", "geoblocking", "restrictedArea")) \
        or not age_open(age_of(entry.get("ageRating")))
    if not variants and not blocked:
        return None
    topic = collection or (strip_numbering(main) if sub else "") or dig(entry, "genre", "label") or "ARTE"
    return Item(
        id=f"arte:{program}", channel="ARTE.DE", topic=topic, title=f"{main} - {sub}" if sub else main,
        season=number(dig(entry, "episodeInfo", "season")), episode=number(dig(entry, "episodeInfo", "episode")),
        description=meta.get("description") or "",
        url=entry.get("url") or dig(meta, "link", "url") or f"https://www.arte.tv/de/videos/{program}/",
        timestamp=unix_time(dig(attrs, "rights", "begin")), duration=number(dig(meta, "duration", "seconds")),
        variants=variants, subtitle=subtitle, blocked=blocked)
