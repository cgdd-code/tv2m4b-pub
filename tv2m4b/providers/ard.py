# SPDX-License-Identifier: GPL-3.0-or-later
"""ARD-Mediathek: Suche, Einzelsendung und Staffeln (auch die Dritten, KiKA, funk, phoenix …).

Nach ``ard.rs`` aus oerr-dl; Such-Adresse, Blättern und Abruf der Sendungen gehen auf
MediathekView 15.0.0 zurück (``ArdOnlineSearchService.kt``, GPL-3.0).
"""

from __future__ import annotations

import base64
import re
from urllib.parse import urlencode, urlsplit

from .base import (AD, MAX_EPISODES, NORMAL, ORIGINAL, OTHER, Item, NotFound, Page, Provider, ProviderError, Resolved,
                   SeriesLink, Variant, age_of, age_open, dig, is_trailer, map_concurrent, number, unix_time)
from .http import Http

API = "https://api.ardmediathek.de"
SEARCH_SIZE = 20
WIDGET_SIZE = 48

#: Eigene Einträge für Fassungen, die schon in der Hauptsendung stecken
_DUPLICATE = re.compile(r"\((?:Audiodeskription|mit Gebärdensprache|Gebärdensprache|Hörfassung|Klare Sprache)\)", re.I)
_AUDIO = {"standard": NORMAL, "audio-description": AD, "original": ORIGINAL, "ov": ORIGINAL}

#: Sendernamen der ARD → Schreibweise der Senderauswahl
_CHANNELS = {
    "das erste": "ARD", "sportschau": "ARD", "ard alpha": "ARD-alpha", "ard-alpha": "ARD-alpha", "hr": "HR",
    "kika": "KiKA", "one": "ONE", "phoenix": "PHOENIX", "radio bremen": "Radio Bremen TV", "rbb": "RBB",
    "funk": "Funk.net", "3sat": "3Sat", "arte": "ARTE.DE", "zdfneo": "ZDFneo", "zdfinfo": "ZDFinfo",
}


def channel_name(service: str) -> str:
    """„SWR BW“ → „SWR“, „ARD alpha“ → „ARD-alpha“ …"""
    name = service.strip() or "ARD"
    if name.lower() in _CHANNELS:
        return _CHANNELS[name.lower()]
    first = name.split()[0]
    return first if first in ("SWR", "WDR", "NDR", "MDR", "BR", "SR") else name


def encode_id(show_id: str) -> str:
    """Die Suche nennt Kennungen im Klartext (``crid://…``), Adressen enthalten sie kodiert."""
    if ":" in show_id:
        return base64.urlsafe_b64encode(show_id.encode()).decode().rstrip("=")
    return show_id


def _is_show_id(text: str) -> bool:
    return bool(re.fullmatch(r"(Y3JpZDovL|dXJu)[\w-]+", text))


class Ard(Provider):
    name = "ARD"
    hosts = ("ardmediathek.de",)

    def __init__(self, http: Http):
        self.http = http

    def search(self, query: str, page: str | None = None) -> Page:
        n = int(page or 0)
        root = self.http.json(f"{API}/search-system/search/vods/ard?" + urlencode({
            "query": query, "pageNumber": n, "pageSize": SEARCH_SIZE, "audioDes": "false", "signLang": "false",
            "subtitle": "false", "childCont": "false", "sortingCriteria": "SCORE_DESC", "platform": "MEDIA_THEK"}))
        teasers = dig(root, "teasers", default=[])
        total = number(dig(root, "pagination", "totalElements"))
        items = map_concurrent([t["id"] for t in teasers if t.get("id")], self._item)
        return Page(items, str(n + 1) if (n + 1) * SEARCH_SIZE < total else None, total, _shows(teasers))

    def resolve(self, url: str) -> Resolved:
        parts = [p for p in urlsplit(url).path.split("/") if p]
        if parts and parts[0] in ("video", "player"):
            item = self._item(next((p for p in reversed(parts) if _is_show_id(p)), parts[-1]))
            if not item:
                raise NotFound("Dieses Video gibt es nicht (mehr).")
            return Resolved(item.title, [item])
        show = next((p for p in parts if _is_show_id(p)), None)
        if not show or parts[0] not in ("serie", "sendung"):
            raise ProviderError("Diese ARD-Adresse führt weder zu einer Sendung noch zu einer Serie.")
        season = next((int(p[8:]) for p in parts if re.fullmatch(r"staffel-\d+", p)), None)
        return self._show(show, season)

    def season_url(self, link: SeriesLink, season: int | None) -> str:
        return f"{link.url}/staffel-{season}" if season is not None else link.url

    # -- Einzelheiten -----------------------------------------------------------
    def _show(self, show: str, season: int | None) -> Resolved:
        ids: list[str] = []
        title, link, n = "", None, 0
        while True:
            root = self.http.json(f"{API}/page-gateway/widgets/ard/asset/{show}?" + urlencode({
                "pageNumber": n, "pageSize": WIDGET_SIZE, "embedded": "true",
                "seasoned": "true" if season is not None else "false",
                "seasonNumber": "" if season is None else season, "withAudiodescription": "false"}))
            teasers = dig(root, "teasers", default=[])
            title = title or dig(root, "title", default="")
            link = link or next((s for s in _shows(teasers) if s.url.endswith(show)), None)
            if season is None and link and link.seasons:
                return Resolved(link.title, [], link)  # erst Staffel wählen lassen
            for t in teasers:
                if not _DUPLICATE.search(t.get("longTitle") or t.get("mediumTitle") or "") and t.get("id") not in ids:
                    ids.append(t["id"])
            n += 1
            if not teasers or n * WIDGET_SIZE >= number(dig(root, "pagination", "totalElements")):
                break
            if season is None and len(ids) >= MAX_EPISODES:
                break
        items = map_concurrent(ids if season is not None else ids[:MAX_EPISODES], lambda i: self._item(i, season or 0))
        if not items:
            raise NotFound("Keine abrufbaren Folgen gefunden.")
        return Resolved(link.title if link else title or items[0].topic, items, link)

    def _item(self, item_id: str, season: int = 0) -> Item | None:
        try:
            root = self.http.json(f"{API}/page-gateway/pages/ard/item/{item_id}")
        except NotFound:
            return None
        return build_item(item_id, dig(root, "widgets", 0, default={}), season)


def _shows(teasers: list) -> list[SeriesLink]:
    """Sendungen der Teaser (je einmal) mit ihren Staffeln."""
    out: dict[str, SeriesLink] = {}
    for show in (t.get("show") or {} for t in teasers):
        show_id, title = encode_id(show.get("id") or ""), (show.get("title") or "").strip()
        if not title or not _is_show_id(show_id):
            continue
        seasons = sorted({int(s) for s in show.get("availableSeasons") or [] if str(s).isdigit()})
        link = out.setdefault(show_id, SeriesLink("ARD", title, f"https://www.ardmediathek.de/serie/-/{show_id}"))
        link.seasons = link.seasons or seasons
    return list(out.values())


def parse_media(embedded: dict) -> tuple[list[Variant], str]:
    """Fassungen und Untertitel-Adresse aus ``mediaCollection.embedded``."""
    variants: dict[str, Variant] = {}
    for stream in dig(embedded, "streams", default=[]):
        sign = re.search("sign|dgs", str(stream.get("kind") or "main").lower())
        for m in stream.get("media") or []:
            url, mime = m.get("url"), str(m.get("mimeType") or "").lower()
            if not url:
                continue
            kind = OTHER if sign else _AUDIO.get(dig(m, "audios", 0, "kind", default="standard"), OTHER)
            variants.setdefault(url, Variant(kind, dig(m, "audios", 0, "languageCode", default="deu"),
                                             number(m.get("maxVResolutionPx")), url,
                                             "mpegurl" in mime or ".m3u8" in url))
    sources = [s for sub in dig(embedded, "subtitles", default=[]) for s in sub.get("sources") or [] if s.get("url")]
    # EBU-TT zuerst: Damit kommen die Kapitelnamen am zuverlässigsten zustande.
    sources.sort(key=lambda s: "ebutt" not in str(s.get("kind")).lower())
    return list(variants.values()), sources[0]["url"] if sources else ""


def build_item(item_id: str, w: dict, season: int = 0) -> Item | None:
    title = (w.get("title") or "").strip()
    if not title or is_trailer(title):
        return None
    embedded = dig(w, "mediaCollection", "embedded", default={})
    variants, subtitle = parse_media(embedded)
    age = age_of(w.get("maturityContentRating"))
    blocked = bool(w.get("blockedByFsk") or w.get("geoblocked")) or (not variants and not age_open(age))
    if not variants and not blocked:
        return None
    # „Folge 1 · Staffel 1 | Babylon Berlin (S01/E01)“ – die Nummer steht am Ende noch einmal
    title = re.sub(r"^Folge \d+ · Staffel \d+ \| (?=.*\(S\d+/E\d+\))", "", title)
    return Item(
        id=f"ard:{item_id}", channel=channel_name(dig(w, "publicationService", "name", default="ARD")),
        topic=(dig(w, "show", "title") or dig(embedded, "meta", "seriesTitle") or title).strip(),
        title=re.sub(r"\s+", " ", title), season=season, description=w.get("synopsis") or "",
        url=f"https://www.ardmediathek.de/video/{item_id}", timestamp=unix_time(w.get("broadcastedOn")),
        duration=number(dig(embedded, "meta", "durationSeconds")) or number(embedded.get("_duration")),
        variants=variants, subtitle=subtitle, blocked=blocked)
