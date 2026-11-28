"""Bilder von der Mediathek-Seite einer Sendung laden (die drei pixelmäßig größten).

Die Mediathek-Seiten sind überwiegend JavaScript-Anwendungen; „klassische“
``<img>``-Tags gibt es kaum. Deshalb werten wir mehrere Quellen aus:

* ``og:image`` / ``twitter:image`` / ``link rel=image_src``
* JSON-LD (``"image"``, ``"thumbnailUrl"``)
* ``src`` / ``srcset`` / ``data-src`` von ``img``/``source``
* alle im HTML/Inline-JSON vorkommenden Bild-URLs der Sender-Bilddienste

Sender-spezifische Optimierungen:

* **ARD** (``api.ardmediathek.de/image-service``): Platzhalter ``{width}``
  bzw. ``w=…`` → wir fordern 1920 Pixel Breite an.
* **ZDF** (``www.zdf.de/assets/…~WxH``): pro Bild nur die größte Variante.
* Logos/Icons/Sprites werden anhand des Namens und der Größe aussortiert.
"""

from __future__ import annotations

import html
import logging
import re
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlparse, urlunparse

import httpx

from .imaging import pixel_area
from .mvw_api import USER_AGENT

log = logging.getLogger(__name__)

MAX_CANDIDATES = 15  # so viele Bilder höchstens herunterladen
MIN_PIXELS = 300 * 200  # kleinere Bilder ignorieren
_SKIP = re.compile(r"logo|icon|sprite|favicon|placeholder|avatar|badge|button|\.svg", re.IGNORECASE)
_IMG_URL = re.compile(r"""https?://[^\s"'<>()\\]+?\.(?:jpe?g|png|webp)(?:\?[^\s"'<>\\]*)?""", re.IGNORECASE)
_ARD_URL = re.compile(r"""https?://api\.ardmediathek\.de/image-service/images/[^\s"'<>\\]+""")
_ZDF_URL = re.compile(r"""https?://www\.zdf\.de/assets/[^\s"'<>\\?]+(?:\?[^\s"'<>\\]*)?""")
_ORF_URL = re.compile(r"""https?://api-tvthek\.orf\.at/assets/[^\s"'<>\\]+""")


def _norm_ard(url: str) -> str:
    """ARD-Bilddienst: Breite auf 1920 setzen."""
    url = url.replace("{width}", "1920").replace("%7Bwidth%7D", "1920")
    p = urlparse(url)
    q = dict(parse_qsl(p.query))
    q["w"] = "1920"
    return urlunparse(p._replace(query=urlencode(q)))


def _unwrap_proxy(url: str) -> str:
    """ARD liefert manchmal ``/img?imwidth=…&url=<eigentliche URL>``."""
    p = urlparse(url)
    q = dict(parse_qsl(p.query))
    if p.path.endswith("/img") and "url" in q:
        return unquote(q["url"])
    return url


def extract_candidates(page_html: str, base_url: str) -> list[str]:
    """Alle plausiblen Bild-URLs aus einer HTML-Seite (größte Varianten zuerst)."""
    text = html.unescape(page_html).replace("\\u002F", "/").replace("\\/", "/")
    found: list[str] = []
    zdf_best: dict[str, str] = {}  # ZDF: Basisname → URL der größten Variante

    def add(u: str) -> None:
        u = u.strip().rstrip(",;")
        if not u or u.startswith("data:"):
            return
        u = urljoin(base_url, u)
        u = _unwrap_proxy(u)
        if "api.ardmediathek.de/image-service" in u:
            u = _norm_ard(u)
        if _SKIP.search(urlparse(u).path):
            return
        if "www.zdf.de/assets/" in u:
            base = u.split("?")[0].partition("~")[0]
            if base in zdf_best and zdf_best[base] != u:
                return  # kleinere Variante eines bereits erfassten ZDF-Bildes
        if u not in found:
            found.append(u)

    # 1) Meta-Tags zuerst (meist das redaktionelle Hauptbild)
    for m in re.finditer(r"""<meta[^>]+(?:property|name)=["'](?:og:image|twitter:image)(?::src)?["'][^>]*>""", text, re.I):
        c = re.search(r"""content=["']([^"']+)""", m.group(0))
        if c:
            add(c.group(1))
    for m in re.finditer(r"""<link[^>]+rel=["']image_src["'][^>]*href=["']([^"']+)""", text, re.I):
        add(m.group(1))
    # 2) Bilddienste der Sender
    for rx in (_ARD_URL, _ORF_URL):
        for m in rx.finditer(text):
            add(m.group(0))
    zdf: dict[str, tuple[int, str]] = {}
    for m in _ZDF_URL.finditer(text):
        url = m.group(0)
        base, _, variant = url.split("?")[0].partition("~")
        if variant == "original":
            score = 10**9
        else:
            dims = re.match(r"(\d+)x(\d+)", variant)
            score = int(dims.group(1)) * int(dims.group(2)) if dims else 0
        if base not in zdf or score > zdf[base][0]:
            zdf[base] = (score, url)
    for base, (_, url) in zdf.items():
        zdf_best[base] = url
    for _, url in sorted(zdf.values(), reverse=True):
        add(url)
    # 3) srcset/src: pro srcset nur den größten Eintrag
    for m in re.finditer(r"""srcset=["']([^"']+)""", text, re.I):
        best, best_w = None, -1
        for part in m.group(1).split(","):
            bits = part.strip().split()
            if not bits:
                continue
            w = int(re.sub(r"\D", "", bits[1]) or 0) if len(bits) > 1 else 0
            if w > best_w:
                best, best_w = bits[0], w
        if best:
            add(best)
    for m in re.finditer(r"""<img[^>]+(?:data-src|src)=["']([^"']+)""", text, re.I):
        add(m.group(1))
    # 4) alles andere, was nach Bild-URL aussieht
    for m in _IMG_URL.finditer(text):
        add(m.group(0))
    return found


def fetch_largest_images(page_url: str, count: int = 3, timeout: float = 20.0) -> list[bytes]:
    """Webseite laden und die ``count`` pixelmäßig größten Bilder (als Bytes) liefern.

    Fehler führen nie zum Abbruch – im schlimmsten Fall kommt eine leere Liste
    zurück und es wird ein Screenshot als Cover verwendet.
    """
    if not page_url:
        return []
    try:
        with httpx.Client(timeout=timeout, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
            r = client.get(page_url)
            r.raise_for_status()
            candidates = extract_candidates(r.text, str(r.url))[:MAX_CANDIDATES]
            log.info("Webseite %s: %d Bildkandidaten", page_url, len(candidates))
            images: list[tuple[int, bytes]] = []
            seen_sizes: set[tuple[int, int]] = set()
            for url in candidates:
                try:
                    ir = client.get(url)
                    if ir.status_code != 200 or len(ir.content) < 2000:
                        continue
                    if not ir.headers.get("content-type", "image").startswith("image"):
                        continue
                    area = pixel_area(ir.content)
                    if area < MIN_PIXELS:
                        continue
                    key = (area, len(ir.content) // 1024)  # grobe Dublettenerkennung
                    if key in seen_sizes:
                        continue
                    seen_sizes.add(key)
                    images.append((area, ir.content))
                except httpx.HTTPError as e:
                    log.debug("Bild %s nicht ladbar: %s", url, e)
            images.sort(key=lambda x: x[0], reverse=True)
            return [data for _, data in images[:count]]
    except httpx.HTTPError as e:
        log.warning("Webseite %s nicht ladbar: %s", page_url, e)
        return []
