# SPDX-License-Identifier: GPL-3.0-or-later
"""ZDF-Mediathek: Suche und Staffeln über GraphQL, Videoadressen über PTMD.

Nach ``zdf.rs`` aus oerr-dl; Token, Kopfzeilen und PTMD-Auswertung gehen auf MediathekView 15.0.0
zurück (``ZdfOnlineSearchService.kt``, ``ZdfTokenExtractor.kt``, GPL-3.0). ``DocumentApi`` (Token,
Abruf, Videoadressen) nutzt auch ``dreisat.py``.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections import Counter
from urllib.parse import parse_qs, urlencode, urlsplit

from .base import (AD, NORMAL, ORIGINAL, OTHER, Item, NotFound, Page, Provider, ProviderError, Resolved, SeriesLink,
                   Variant, age_of, age_open, dig, filter_relevant, is_trailer, map_concurrent, number, unix_time)
from .http import Http, Unauthorized, parse_json

PLAYER = "android_native_5"
SEARCH_SIZE = 24
#: Für so viele Serien fragt die Suche die Staffelliste ab (je eine Zusatzanfrage)
MAX_SERIES = 3

_VIDEO = ("canonical title sharingUrl editorialDate episodeInfo{seasonNumber episodeNumber} "
          "availability{fskBlocked vod{visibleTo fsk}} teaser{description} "
          "smartCollection{canonical title collectionType} "
          "currentMedia{nodes{ptmdTemplate ...on VodMedia{duration vodMediaType}}}")
_SEARCH = ("query search($query:String!$first:Int$after:Cursor){searchDocuments(query:$query "
           "mode:ALL_RESULTS_EXCLUDING_TOP_RESULTS first:$first after:$after){pageInfo{hasNextPage endCursor} "
           "results{item{__typename ...on Video{" + _VIDEO + "}}}}}")
_SEASONS = ("query seriesSeasons($canonical:String!){smartCollectionByCanonical(canonical:$canonical){title "
            "...on ISeriesSmartCollection{seasons(first:100){nodes{number}}}}}")
_EPISODES = ("query seasonEpisodes($canonical:String!$seasonIndex:Int!$first:Int$after:Cursor){"
             "smartCollectionByCanonical(canonical:$canonical){...on ISeriesSmartCollection{"
             "seasons(first:1 offset:$seasonIndex){nodes{number episodes(first:$first after:$after){"
             "nodes{" + _VIDEO + "} pageInfo{hasNextPage endCursor}}}}}}}")
_FILM = ("query film($canonical:String!){smartCollectionByCanonical(canonical:$canonical){"
         "...on MovieSmartCollection{video{" + _VIDEO + "}}}}")

_TOKEN = re.compile(r'(?s)\\?"appToken\\?"\s*:\s*\{.*?\\?"apiToken\\?"\s*:\s*\\?"([^\\"]+)\\?"'
                    r'(?:.{0,300}?\\?"expiresAt\\?"\s*:\s*\\?"([^\\"]+))?')


class DocumentApi:
    """Zugang zu ZDF-Technik (ZDF, 3sat): Token von der Website, Abruf und Videoadressen."""

    def __init__(self, http: Http, channel: str, prefix: str, api: str, token_page: str, token_pattern: re.Pattern,
                 headers: dict):
        self.http, self.channel, self.prefix, self.api = http, channel, prefix, api
        self.token_page, self.token_pattern, self.headers = token_page, token_pattern, headers
        self._lock = threading.Lock()
        self._token, self._expires = "", 0

    def _bearer(self, rejected: str = "") -> str:
        """Gültiges Token; ``rejected`` = gerade abgelehntes, das ersetzt werden muss."""
        with self._lock:
            expired = self._expires and self._expires < time.time() + 60
            if not self._token or expired or self._token == rejected:
                m = self.token_pattern.search(self.http.get(self.token_page, fresh=True))
                if not m:
                    raise ProviderError(f"{self.channel}: Zugang nicht gefunden – die Website wurde wohl geändert.")
                self._token = m.group(1)
                self._expires = unix_time(m.group(2)) if m.re.groups > 1 else 0
            return self._token

    def get(self, url: str):
        token = self._bearer()
        try:
            return parse_json(self.http.get(url, {**self.headers, "api-auth": f"Bearer {token}"}), url)
        except Unauthorized:
            token = self._bearer(rejected=token)
            return parse_json(self.http.get(url, {**self.headers, "api-auth": f"Bearer {token}"}), url)

    def item(self, video: dict, season: int = 0) -> Item | None:
        """Sendung aus einem ``Video``-Knoten; ``None``, wenn nichts Abrufbares da ist."""
        title, canonical = (video.get("title") or "").strip(), video.get("canonical") or ""
        if not title or not canonical or is_trailer(title):
            return None
        fsk_blocked = dig(video, "availability", "fskBlocked")
        age = age_of(dig(video, "availability", "vod", "fsk"))
        blocked = bool(fsk_blocked) if fsk_blocked is not None else not age_open(age)
        variants: list[Variant] = []
        subtitle = ""
        nodes = dig(video, "currentMedia", "nodes", default=[])
        for node in [] if blocked else nodes:  # Gesperrtes gar nicht erst abfragen
            if not node.get("ptmdTemplate"):
                continue
            try:
                ptmd = self.get(self.api + node["ptmdTemplate"].replace("{playerId}", PLAYER))
            except (NotFound, Unauthorized):
                continue
            found, sub = parse_ptmd(ptmd, node.get("vodMediaType") or "DEFAULT")
            variants += found
            subtitle = subtitle or sub
        if not variants and not blocked:
            return None
        return Item(
            id=f"{self.prefix}:{canonical}", channel=self.channel,
            topic=(dig(video, "smartCollection", "title") or title).strip(), title=title,
            season=number(dig(video, "episodeInfo", "seasonNumber")) or season,
            episode=number(dig(video, "episodeInfo", "episodeNumber")),
            description=dig(video, "teaser", "description", default=""), url=video.get("sharingUrl") or "",
            timestamp=unix_time(video.get("editorialDate")),
            duration=next((number(n["duration"]) for n in nodes if n.get("duration")), 0),
            variants=variants, subtitle=subtitle, blocked=blocked)


def parse_ptmd(ptmd: dict, media_type: str) -> tuple[list[Variant], str]:
    """Videoadressen und Untertitel; WebM entfällt."""
    base = OTHER if "DGS" in media_type else AD if re.search(r"AD\b|AUDIO_DESC", media_type) else NORMAL
    kinds = {"ad": AD, "ot": ORIGINAL, "ov": ORIGINAL}
    variants: dict[str, Variant] = {}
    for prio in dig(ptmd, "priorityList", default=[]):
        for form in prio.get("formitaeten") or []:
            mime = str(form.get("mimeType") or "").lower()
            if mime != "video/mp4" and "mpegurl" not in mime:
                continue
            for q in form.get("qualities") or []:
                for t in dig(q, "audio", "tracks", default=[]):
                    if t.get("uri"):
                        variants.setdefault(t["uri"], Variant(
                            kinds.get(str(t.get("class")).lower(), base), t.get("language") or "deu",
                            number(q.get("highestVerticalResolution")), t["uri"], "mpegurl" in mime))
    captions = [c["uri"] for c in dig(ptmd, "captions", default=[]) if c.get("uri")
                and str(c.get("language") or "deu").startswith("de")]
    captions.sort(key=lambda u: not u.endswith(".xml"))  # EBU-TT vor WebVTT
    return list(variants.values()), captions[0] if captions else ""


def document_to_video(doc: dict, canonical: str) -> dict | None:
    """Content-Dokument (bzw. Kurzform der 3sat-Suche) in einen ``Video``-Knoten umformen."""
    rels = "http://zdf.de/rels/"
    main = doc.get("mainVideoContent")
    if not main:
        return None
    target = main.get(rels + "target") or main
    template = rels + "streams/ptmd-template"
    nodes = []
    if target.get(template):
        nodes.append({"ptmdTemplate": target[template], "duration": target.get("duration"), "vodMediaType": "DEFAULT"})
    for kind, s in dig(target, "streams", default={}).items():
        if s.get(template) and all(n["ptmdTemplate"] != s[template] for n in nodes):
            nodes.append({"ptmdTemplate": s[template], "vodMediaType": kind.upper()})
    programme = dig(doc, "programmeItem", 0, rels + "target", default={})
    title = " - ".join(t for t in (doc.get("title") or doc.get("teaserHeadline"), doc.get("subtitle")) if t)
    return {
        "canonical": canonical, "title": title, "sharingUrl": doc.get(rels + "sharing-url"),
        "editorialDate": doc.get("editorialDate"),
        "episodeInfo": {"seasonNumber": dig(programme, rels + "cmdm/season", "seasonNumber"),
                        "episodeNumber": programme.get("episodeNumber")},
        "availability": {"vod": {"fsk": programme.get("fsk") or target.get("fsk")}},
        "teaser": {"description": doc.get("leadParagraph") or doc.get("teasertext")},
        "smartCollection": {"title": dig(doc, rels + "brand", "title")},
        "currentMedia": {"nodes": nodes},
    }


class Zdf(Provider):
    name = "ZDF"
    hosts = ("zdf.de",)

    def __init__(self, http: Http):
        self.api = DocumentApi(http, "ZDF", "zdf", "https://api.zdf.de", "https://www.zdf.de/suche", _TOKEN, {
            "zdf-app-id": "ffw-mt-web-036df51e", "Referer": "https://www.zdf.de/", "Origin": "https://www.zdf.de",
            "content-type": "application/json"})  # ohne content-type antwortet der Server mit HTTP 400

    def _graphql(self, operation: str, document: str, /, **variables) -> dict:
        root = self.api.get(f"{self.api.api}/graphql?" + urlencode({
            "operationName": operation, "variables": json.dumps(variables, separators=(",", ":")),
            "query": document}))
        if root.get("errors") and not root.get("data"):
            raise ProviderError(f"ZDF: {dig(root, 'errors', 0, 'message', default='Abfrage abgelehnt')}")
        return root.get("data") or {}

    def search(self, query: str, page: str | None = None) -> Page:
        docs = dig(self._graphql("search", _SEARCH, query=query, first=SEARCH_SIZE, after=page), "searchDocuments",
                   default={})
        videos = [r["item"] for r in dig(docs, "results", default=[]) if dig(r, "item", "__typename") == "Video"]
        items = filter_relevant(map_concurrent(videos, self.api.item), query,
                                lambda i: f"{i.topic} {i.title} {i.description} {i.url}")
        series = []
        if page is None:  # Staffeln der häufigsten Serien – einmal genügt
            names = Counter(dig(v, "smartCollection", "canonical") for v in videos
                            if "SERIES" in dig(v, "smartCollection", "collectionType", default=""))
            try:
                series = [s for s in map_concurrent([c for c, _ in names.most_common(MAX_SERIES)], self._series)
                          if s.seasons]
            except ProviderError:
                pass  # Die Treffer sind wichtiger als die Serienauswahl.
        more = dig(docs, "pageInfo", "hasNextPage")
        return Page(items, dig(docs, "pageInfo", "endCursor") if more else None, None, series)

    def _series(self, canonical: str) -> SeriesLink:
        coll = dig(self._graphql("seriesSeasons", _SEASONS, canonical=canonical), "smartCollectionByCanonical")
        if not coll:
            raise NotFound("Diese Serie gibt es nicht (mehr).")
        # Der Sender zählt absteigend und mit Lücken; der Index wird in ``_season`` neu bestimmt.
        numbers = [number(n.get("number")) for n in dig(coll, "seasons", "nodes", default=[])]
        return SeriesLink("ZDF", (coll.get("title") or canonical).strip(), f"https://www.zdf.de/serien/{canonical}",
                          sorted(numbers))

    def season_url(self, link: SeriesLink, season: int | None) -> str:
        return f"{link.url}?staffel={season}" if season is not None else link.url

    def _season(self, canonical: str, season: int, link: SeriesLink) -> list[Item]:
        if season not in link.seasons:
            raise NotFound(f"Staffel {season} von „{link.title}“ gibt es in der Mediathek nicht.")
        videos, after = [], None
        while True:
            eps = dig(self._graphql("seasonEpisodes", _EPISODES, canonical=canonical, first=50, after=after,
                                    seasonIndex=sorted(link.seasons, reverse=True).index(season)),
                      "smartCollectionByCanonical", "seasons", "nodes", 0, "episodes", default={})
            videos += dig(eps, "nodes", default=[])
            after = dig(eps, "pageInfo", "endCursor")
            if not dig(eps, "pageInfo", "hasNextPage") or not after:
                break
        return map_concurrent(videos, lambda v: self.api.item(v, season))

    def resolve(self, url: str) -> Resolved:
        u = urlsplit(url)
        parts = [p for p in u.path.split("/") if p]
        if not parts:
            raise ProviderError("Diese ZDF-Adresse führt weder zu einer Sendung noch zu einer Serie.")
        canonical = parts[-1].removesuffix(".html")
        if parts[0] != "video" and not parts[-1].endswith(".html"):
            try:
                link = self._series(canonical)
            except NotFound:
                return self._document(canonical)  # Video mit kurzer Adresse
            if not link.seasons:  # Filmseite: Sammlung mit genau einem Video
                video = dig(self._graphql("film", _FILM, canonical=canonical), "smartCollectionByCanonical", "video")
                return self._single(self.api.item(video) if video else None)
            season = number(parse_qs(u.query).get("staffel", ["0"])[0])
            return Resolved(link.title, self._season(canonical, season, link) if season else [], link)
        return self._document(canonical)

    def _document(self, canonical: str) -> Resolved:
        video = document_to_video(self.api.get(f"{self.api.api}/content/documents/{canonical}.json"), canonical)
        return self._single(self.api.item(video) if video else None)

    @staticmethod
    def _single(item: Item | None) -> Resolved:
        if not item:
            raise NotFound("Unter dieser Adresse gibt es kein abrufbares Video.")
        return Resolved(item.title, [item])
