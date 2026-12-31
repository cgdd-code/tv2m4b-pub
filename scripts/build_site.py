#!/usr/bin/env python3
"""Projektseite bauen: aus den zweisprachigen Quellen in ``site/`` die fertigen Seiten in ``docs/`` (seit 27.12.2026).

Aufruf: ``.venv/bin/python scripts/build_site.py`` (``--check``: nur prüfen, ob ``docs/`` aktuell ist).

**Warum gebaut?** Suchmaschinen brauchen je Sprache eine eigene Adresse. Vorher standen Deutsch und Englisch in
derselben Datei und wurden per JavaScript umgeschaltet – im Index landete nur eine Fassung, je nach Sprache des
Suchroboters. Jetzt liegt Deutsch unter ``/`` und Englisch unter ``/en/``; die Texte stehen weiterhin nebeneinander
in **einer** Quelle, damit sie nicht auseinanderlaufen.

Schreibweisen in ``site/*.html``:

* ``[[Deutsch||Englisch]]`` – Text je Sprache (nicht verschachteln; darf Tags und Zeilenumbrüche enthalten)
* ``{{root}}`` – relativer Weg zum Ordner ``docs/`` (die Seiten funktionieren auch unter einem anderen Pfad)
* ``{{version}}`` – Programmversion
* ``{{seite:index}}`` – relativer Link auf eine Seite in derselben Sprache (Schlüssel aus ``PAGES``)
* ``{{andere}}`` – dieselbe Seite in der anderen Sprache
* ``{{bild:name|Alternativtext|Bildunterschrift}}`` – Bildschirmfoto aus ``docs/assets/guide`` (hell/dunkel, Lightbox)

Aus dem Seiteninhalt entstehen auch die strukturierten Daten (JSON-LD): Fragen aus ``<details>``, Schritte aus
``<section class="guide-step">``. So stehen dort nie andere Angaben als auf der Seite.
"""

from __future__ import annotations

import html
import json
import re
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tv2m4b import __version__  # noqa: E402

SITE, DOCS = ROOT / "site", ROOT / "docs"
BASE = "https://cgdd-code.github.io/tv2m4b-pub/"
REPO = "https://github.com/cgdd-code/tv2m4b-pub"
#: Bestätigung für die Bing Webmaster Tools (steht im <head> jeder Seite)
BING = "FAEB2E672D676FDFBBD193542A453BAC"
LANGS = ("de", "en")
NOTE = ("Platzhalter: Bilder aus Perlin-Rauschen, Titel erfunden – keine Mediathek-Inhalte.",
        "Placeholders: images are Perlin noise, titles are invented – no media-library content.")


@dataclass(frozen=True)
class Page:
    source: str
    path: tuple[str, str]  # Adresse je Sprache, relativ zu BASE
    title: tuple[str, str]  # höchstens ~60 Zeichen, sonst kürzt die Trefferliste
    desc: tuple[str, str]  # höchstens ~160 Zeichen
    changed: str  # letzte inhaltliche Änderung (sitemap.xml) – bei Textänderungen anpassen
    crumb: tuple[str, str] = ("", "")


PAGES: dict[str, Page] = {
    "index": Page(
        "index.html", ("", "en/"),
        ("tv2m4b – Mediathek und Videos als Hörbuch (M4B) für Mac", "tv2m4b – turn TV shows and videos into audiobooks (Mac)"),
        ("Kostenlose Mac-App: macht aus Sendungen von ARD, ZDF, ARTE und aus eigenen Videos Hörbücher (M4B) mit Kapiteln "
         "und Cover. Open Source, ohne Konto.",
         "Free Mac app: turns programmes from ARD, ZDF and ARTE and your own videos into M4B audiobooks with chapters and "
         "a cover. Open source, no account."),
        "2026-12-31"),
    "mediathek": Page(
        "anleitung-mediathek.html", ("mediathek-doku-als-hoerbuch/", "en/german-tv-documentary-to-audiobook/"),
        ("Mediathek-Doku als Hörbuch: Anleitung mit Bildern | tv2m4b", "German TV documentary to audiobook: a guide | tv2m4b"),
        ("Schritt für Schritt mit Bildern: vierteilige Doku in der ZDF-Mediathek finden, als ein M4B-Hörbuch speichern und "
         "auf WebDAV oder Audiobookshelf laden.",
         "Step by step with pictures: find a four-part documentary in a German media library, turn it into one M4B "
         "audiobook and upload it to WebDAV or Audiobookshelf."),
        "2026-12-31", ("Mediathek-Doku als Hörbuch", "TV documentary to audiobook")),
    "video": Page(
        "anleitung-video.html", ("video-in-hoerbuch-umwandeln/", "en/convert-video-to-audiobook/"),
        ("Video in Hörbuch umwandeln (M4B, Mac): Anleitung | tv2m4b", "Convert video to audiobook (M4B) on a Mac | tv2m4b"),
        ("MP4, MKV oder MOV auf dem Mac in ein M4B-Hörbuch mit Kapiteln und Cover umwandeln und auf Audiobookshelf oder "
         "WebDAV laden. Anleitung mit Bildern.",
         "Convert MP4, MKV or MOV files into an M4B audiobook with chapters and a cover on your Mac, then upload it to "
         "Audiobookshelf or WebDAV. With pictures."),
        "2026-12-27", ("Video in Hörbuch umwandeln", "Convert video to audiobook")),
}


def webp_size(path: Path) -> tuple[int, int]:
    """Bildgröße aus dem WebP-Kopf (ohne Pillow) – Breite/Höhe im HTML verhindern Sprünge beim Laden."""
    b = path.read_bytes()[:30]
    if b[12:16] == b"VP8 ":
        w, h = struct.unpack("<HH", b[26:30])
        return w & 0x3FFF, h & 0x3FFF
    if b[12:16] == b"VP8L":
        n = int.from_bytes(b[21:25], "little")
        return (n & 0x3FFF) + 1, (n >> 14 & 0x3FFF) + 1
    return int.from_bytes(b[24:27], "little") + 1, int.from_bytes(b[27:30], "little") + 1


def pick(text: str, li: int) -> str:
    """``[[Deutsch||Englisch]]`` auflösen."""
    return re.sub(r"\[\[(.*?)\|\|(.*?)\]\]", lambda m: m.group(li + 1), text, flags=re.S)


def plain(fragment: str) -> str:
    """HTML-Ausschnitt → einfacher Text (für JSON-LD)."""
    fragment = re.sub(r"<button.*?</button>", "", fragment, flags=re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"</(p|li|pre|h\d)>", " ", fragment))).split())


def figure(m: re.Match, li: int) -> str:
    name, alt, caption = (x.strip() for x in m.group(1).split("|"))
    w, h = webp_size(DOCS / "assets" / "guide" / f"{name}.webp")
    src = f"{{{{root}}}}assets/guide/{name}"
    return f"""<figure class="shot">
        <button type="button" class="zoom">
          <img src="{src}.webp" width="{w}" height="{h}" loading="lazy" decoding="async"
            data-src-light="{src}.webp" data-src-dark="{src}-dunkel.webp"
            alt="{html.escape(alt)}">
        </button>
        <figcaption>{caption} <em>{NOTE[li]}</em></figcaption>
      </figure>"""


def structured_data(key: str, li: int, body: str) -> list[dict]:
    page, lang = PAGES[key], LANGS[li]
    url = BASE + page.path[li]
    author = {"@type": "Organization", "name": "cgdd-code", "url": "https://github.com/cgdd-code"}
    app = {
        "@type": "SoftwareApplication", "@id": BASE + "#app", "name": "tv2m4b", "url": BASE + PAGES["index"].path[li],
        "description": PAGES["index"].desc[li], "applicationCategory": "MultimediaApplication",
        "operatingSystem": "macOS 15+", "softwareVersion": __version__, "downloadUrl": f"{REPO}/releases/latest",
        "license": f"{REPO}/blob/main/LICENSE", "image": f"{BASE}assets/og-{lang}.jpg", "inLanguage": "de",
        "isAccessibleForFree": True, "offers": {"@type": "Offer", "price": "0", "priceCurrency": "EUR"},
        "author": author, "sameAs": REPO}
    out: list[dict] = [app] if key == "index" else []
    if key == "index":
        out.append({"@type": "WebSite", "name": "tv2m4b", "url": url, "inLanguage": lang})
    else:
        steps = []
        for sid, inner in re.findall(r'<section class="guide-step" id="([^"]+)">(.*?)</section>', body, flags=re.S):
            img = re.search(r'assets/guide/([\w-]+\.webp)"', inner)
            text = re.sub(r"<(figure|h2)\b.*?</\1>", "", inner, flags=re.S)
            step = {"@type": "HowToStep", "name": plain(re.search(r"<h2>(.*?)</h2>", inner, flags=re.S).group(1)),
                    "text": plain(text), "url": f"{url}#{sid}"}
            if img:
                step["image"] = f"{BASE}assets/guide/{img.group(1)}"
            steps.append(step)
        out.append({"@type": "HowTo", "name": plain(re.search(r"<h1>(.*?)</h1>", body, flags=re.S).group(1)),
                    "description": page.desc[li], "inLanguage": lang, "image": f"{BASE}assets/og-{lang}.jpg",
                    "tool": {"@type": "HowToTool", "name": "tv2m4b"}, "step": steps})
        out.append({"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "tv2m4b", "item": BASE + PAGES["index"].path[li]},
            {"@type": "ListItem", "position": 2, "name": page.crumb[li], "item": url}]})
    faq = re.findall(r"<details>\s*<summary>(.*?)</summary>(.*?)</details>", body, flags=re.S)
    if faq:
        out.append({"@type": "FAQPage", "inLanguage": lang, "mainEntity": [
            {"@type": "Question", "name": plain(q), "acceptedAnswer": {"@type": "Answer", "text": plain(a)}}
            for q, a in faq]})
    return out


def head(key: str, li: int, body: str) -> str:
    page, lang = PAGES[key], LANGS[li]
    url, title, desc = BASE + page.path[li], html.escape(page.title[li]), html.escape(page.desc[li])
    data = json.dumps({"@context": "https://schema.org", "@graph": structured_data(key, li, body)},
                      ensure_ascii=False, indent=1).replace("</", "<\\/")
    locale = ("de_DE", "en_GB")
    return f"""<!DOCTYPE html>
<!-- Erzeugt von scripts/build_site.py aus site/{page.source} – dort ändern, nicht hier. -->
<html lang="{lang}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <meta name="description" content="{desc}">
  <meta name="robots" content="index, follow, max-image-preview:large">
  <meta name="msvalidate.01" content="{BING}" />
  <link rel="canonical" href="{url}">
  <link rel="alternate" hreflang="de" href="{BASE}{page.path[0]}">
  <link rel="alternate" hreflang="en" href="{BASE}{page.path[1]}">
  <link rel="alternate" hreflang="x-default" href="{BASE}{page.path[1]}">
  <meta property="og:type" content="{'website' if key == 'index' else 'article'}">
  <meta property="og:site_name" content="tv2m4b">
  <meta property="og:title" content="{title}">
  <meta property="og:description" content="{desc}">
  <meta property="og:url" content="{url}">
  <meta property="og:image" content="{BASE}assets/og-{lang}.jpg">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta property="og:locale" content="{locale[li]}">
  <meta property="og:locale:alternate" content="{locale[1 - li]}">
  <meta name="twitter:card" content="summary_large_image">
  <link rel="icon" href="{{{{root}}}}assets/icon.png" type="image/png">
  <link rel="stylesheet" href="{{{{root}}}}styles.css">
  <script>
    /* Gespeicherte Darstellung (hell/dunkel) setzen, bevor die Seite gezeichnet wird. */
    try {{
      var t = localStorage.getItem("tv2m4b-theme");
      if (t === "light" || t === "dark") {{ document.documentElement.setAttribute("data-theme", t); }}
    }} catch (error) {{ /* privater Modus: Systemeinstellung gilt */ }}
  </script>
  <script type="application/ld+json">
{data}
  </script>
</head>
<body>
"""


def build_page(key: str, li: int) -> str:
    page = PAGES[key]
    read = lambda name: (SITE / name).read_text(encoding="utf-8")  # noqa: E731
    body = pick(read(page.source), li)
    body = re.sub(r"\{\{bild:(.*?)\}\}", lambda m: figure(m, li), body, flags=re.S)
    full = head(key, li, body) + pick(read("_kopf.html"), li) + "\n" + body + "\n" + pick(read("_fuss.html"), li) \
        + "</body>\n</html>\n"
    root = "../" * page.path[li].count("/") or "./"
    full = full.replace("{{root}}", root).replace("{{version}}", __version__)
    full = re.sub(r"\{\{seite:(\w+)\}\}", lambda m: root + PAGES[m.group(1)].path[li], full)
    full = full.replace("{{andere}}", root + page.path[1 - li])
    for i, lang in enumerate(LANGS):  # aktive Sprache im Umschalter kennzeichnen
        full = full.replace(f"{{{{aktiv:{lang}}}}}", ' aria-current="page"' if i == li else "")
    full = full.replace("{{de}}", root + page.path[0]).replace("{{en}}", root + page.path[1])
    visible = re.sub(r"<script.*?</script>", "", full, flags=re.S)  # „||“ ist in JavaScript erlaubt
    if left := re.search(r"\{\{[^}]*\}\}|\[\[|\]\]|\|\|", visible):
        raise ValueError(f"{page.source} ({LANGS[li]}): nicht aufgelöst: {left.group(0)}")
    return full


def sitemap() -> str:
    rows = []
    for page in PAGES.values():
        links = "".join(f'\n    <xhtml:link rel="alternate" hreflang="{lang}" href="{BASE}{path}"/>'
                        for lang, path in (*zip(LANGS, page.path), ("x-default", page.path[1])))
        rows += [f"  <url>\n    <loc>{BASE}{p}</loc>\n    <lastmod>{page.changed}</lastmod>{links}\n  </url>" for p in page.path]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
            'xmlns:xhtml="http://www.w3.org/1999/xhtml">\n' + "\n".join(rows) + "\n</urlset>\n")


def build() -> dict[Path, str]:
    """Alle erzeugten Dateien (Pfad → Inhalt)."""
    out = {DOCS / page.path[li] / "index.html": build_page(key, li) for key, page in PAGES.items() for li in (0, 1)}
    out[DOCS / "sitemap.xml"] = sitemap()
    return out


def main() -> int:
    stale = [p for p, text in build().items() if not p.is_file() or p.read_text(encoding="utf-8") != text]
    if "--check" in sys.argv:
        print("\n".join(f"Veraltet: {p.relative_to(ROOT)}" for p in stale) or "Projektseite ist aktuell.")
        return bool(stale)
    files = build()
    for p in stale:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(files[p], encoding="utf-8")
        print("→", p.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
