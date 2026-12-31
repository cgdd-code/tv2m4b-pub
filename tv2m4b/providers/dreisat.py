# SPDX-License-Identifier: GPL-3.0-or-later
"""3sat-Mediathek über die ältere Dokument-Schnittstelle des ZDF (nach ``dreisat.rs`` aus oerr-dl).

Staffeln gibt es hier nicht; „alle Folgen“ einer Reihe lädt höchstens die neuesten ``MAX_EPISODES``.
"""

from __future__ import annotations

import re
from urllib.parse import urlencode, urlsplit

from .base import (MAX_EPISODES, NotFound, Page, Provider, ProviderError, Resolved, SeriesLink, dig, filter_relevant,
                   map_concurrent, number)
from .http import Http
from .zdf import DocumentApi, document_to_video

_RELS = "http://zdf.de/rels/"


class Dreisat(Provider):
    name = "3sat"
    hosts = ("3sat.de",)

    def __init__(self, http: Http):
        self.api = DocumentApi(http, "3Sat", "3sat", "https://api.3sat.de", "https://www.3sat.de/suche",
                               re.compile(r"""apiToken["']?\s*:\s*["'](\w+)["']"""),
                               {"Accept": "application/vnd.de.zdf.v1.0+json"})

    def _documents(self, params: dict, page: int) -> tuple[list[dict], int, bool]:
        root = self.api.get(f"{self.api.api}/search/documents?"
                            + urlencode({**params, "hasVideo": "true", "limit": 24, "page": page}))
        docs = [r[_RELS + "target"] for r in dig(root, _RELS + "search/results", default=[]) if r.get(_RELS + "target")]
        return docs, number(root.get("totalResultsCount")), bool(root.get("next"))

    def _items(self, docs: list[dict]) -> list:
        videos = [v for d in docs if d.get("id") and (v := document_to_video(d, d["id"]))]
        return map_concurrent(videos, self.api.item)

    def search(self, query: str, page: str | None = None) -> Page:
        n = int(page or 1)
        docs, total, more = self._documents({"q": query}, n)
        series = [SeriesLink("3sat", dig(d, _RELS + "brand", "title") or d.get("teaserHeadline") or "",
                             d.get(_RELS + "sharing-url") or "") for d in docs if d.get("contentType") == "brand"]
        items = filter_relevant(self._items(docs), query, lambda i: f"{i.topic} {i.title} {i.description} {i.url}")
        return Page(items, str(n + 1) if more else None, total, [s for s in series if s.title and s.url])

    def resolve(self, url: str) -> Resolved:
        parts = [p for p in urlsplit(url).path.split("/") if p]
        if not parts:
            raise ProviderError("Diese 3sat-Adresse führt weder zu einer Sendung noch zu einer Reihe.")
        if parts[-1].endswith(".html"):
            doc_id = parts[-1].removesuffix(".html")
            video = document_to_video(self.api.get(f"{self.api.api}/content/documents/{doc_id}.json"), doc_id)
            item = self.api.item(video) if video else None
            if not item:
                raise NotFound("Unter dieser Adresse gibt es kein abrufbares Video.")
            return Resolved(item.title, [item])
        params = {"q": "*", "paths": "/zdf/" + "/".join(parts), "contentTypes": "episode", "sortBy": "date",
                  "sortOrder": "desc"}
        docs: list[dict] = []
        page, more = 1, True
        while more and len(docs) < MAX_EPISODES:
            found, _, more = self._documents(params, page)
            docs += found
            page, more = page + 1, more and bool(found)
        items = self._items(docs[:MAX_EPISODES])
        if not items:
            raise NotFound("Keine abrufbaren Folgen gefunden.")
        title = dig(docs, 0, _RELS + "brand", "title", default=items[0].topic)
        return Resolved(title, items, SeriesLink("3sat", title, url))
