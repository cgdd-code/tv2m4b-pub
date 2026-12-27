"""Projektseite in docs/ (gebaut aus site/): Verweise, beide Sprachen, Suchmaschinen-Angaben, Sender aus dem Code."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tv2m4b import __version__
from tv2m4b.mvw_api import ALL_CHANNELS

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
PAGE = (DOCS / "index.html").read_text(encoding="utf-8")
PAGE_EN = (DOCS / "en" / "index.html").read_text(encoding="utf-8")


def _script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = sys.modules[name] = importlib.util.module_from_spec(spec)  # für @dataclass nötig
    spec.loader.exec_module(mod)
    return mod


SITE = _script("build_site")
PAGES = sorted(DOCS.rglob("index.html"))


def test_version_matches_package():
    assert __version__ in PAGE


def test_channels_match_mediathekviewweb_client():
    blocks = re.findall(r'<ul class="channels">(.*?)</ul>', PAGE, flags=re.S)
    names = re.findall(r"<li>([^<]+)</li>", "\n".join(blocks))
    assert names == ALL_CHANNELS


def test_generated_pages_are_current():
    """docs/ stammt aus site/ – nach jeder Änderung (auch der Version) ``scripts/build_site.py`` ausführen."""
    for path, text in SITE.build().items():
        assert path.is_file() and path.read_text(encoding="utf-8") == text, f"veraltet: {path.relative_to(ROOT)}"


@pytest.mark.parametrize("path", PAGES, ids=lambda p: str(p.relative_to(DOCS)))
def test_local_references_exist_and_are_relative(path):
    page = path.read_text(encoding="utf-8")
    refs = re.findall(r'(?:src|href|data-src-light|data-src-dark)="(\.{1,2}/[^"#]*)(?:#([^"]*))?"', page)
    assert refs
    for ref, anchor in refs:
        target = (path.parent / ref).resolve()
        target = target / "index.html" if ref.endswith("/") else target
        assert target.is_file() and DOCS in target.parents, ref
        if anchor:
            assert f'id="{anchor}"' in target.read_text(encoding="utf-8"), f"{ref}#{anchor}"
    for anchor in re.findall(r'(?:href|xlink:href)="#([^"]+)"', page):
        assert f'id="{anchor}"' in page, anchor
    assert not re.search(r'<script[^>]+src="https?:', page) and "cdn." not in page.lower()
    assert "docs/screenshots" not in page


@pytest.mark.parametrize("path", PAGES, ids=lambda p: str(p.relative_to(DOCS)))
def test_search_engine_data(path):
    """Je Seite: eigene Adresse, wechselseitige Sprachverweise, passende Längen, gültige strukturierte Daten."""
    page = path.read_text(encoding="utf-8")
    head = page[:page.index("</head>")]
    url = SITE.BASE + path.parent.relative_to(DOCS).as_posix().strip(".") + ("/" if path.parent != DOCS else "")
    lang = "en" if "/en/" in url else "de"
    assert f'<html lang="{lang}">' in head and f'<link rel="canonical" href="{url}">' in head
    alt = dict(re.findall(r'hreflang="([^"]+)" href="([^"]+)"', head))
    assert alt[lang] == url and alt["x-default"] == alt["en"] and set(alt) == {"de", "en", "x-default"}
    other = DOCS / alt["en" if lang == "de" else "de"].removeprefix(SITE.BASE) / "index.html"
    assert f'hreflang="{lang}" href="{url}"' in other.read_text(encoding="utf-8")  # Rückverweis
    assert '<meta name="msvalidate.01" content="FAEB2E672D676FDFBBD193542A453BAC" />' in head
    title, desc = re.search("<title>(.*?)</title>", head).group(1), re.search('name="description" content="(.*?)"', head).group(1)
    assert 30 <= len(title) <= 62 and 110 <= len(desc) <= 160
    assert len(re.findall(r"<h1[ >]", page)) == 1
    for img in re.findall(r"<img [^>]*>", page[:page.index('id="lightbox"')]):
        assert " alt=" in img and " width=" in img and " height=" in img, img
    image = re.search(r'og:image" content="([^"]+)"', head).group(1)
    assert (DOCS / image.removeprefix(SITE.BASE)).is_file()
    graph = json.loads(re.search(r'ld\+json">(.*?)</script>', head, flags=re.S).group(1))["@graph"]
    kinds = {g["@type"] for g in graph}
    assert "FAQPage" in kinds and ({"SoftwareApplication", "WebSite"} <= kinds or {"HowTo", "BreadcrumbList"} <= kinds)
    assert "[[" not in page and "{{" not in page


def test_sitemap_lists_every_page():
    text = (DOCS / "sitemap.xml").read_text(encoding="utf-8")
    ET.fromstring(text)
    assert sorted(re.findall("<loc>(.*?)</loc>", text)) == sorted(
        re.search('rel="canonical" href="(.*?)"', p.read_text(encoding="utf-8")).group(1) for p in PAGES)


def test_guides_have_pictures_in_both_languages():
    for key in ("mediathek", "video"):
        for li in (0, 1):
            page = (DOCS / SITE.PAGES[key].path[li] / "index.html").read_text(encoding="utf-8")
            steps = re.findall(r'<section class="guide-step" id="[^"]+">(.*?)</section>', page, flags=re.S)
            assert len(steps) >= 7
            for step in steps:
                assert 'class="shot"' in step and SITE.NOTE[li] in step
                dark = re.search(r'data-src-dark="([^"]+)"', step).group(1)
                assert (DOCS / dark.lstrip("./")).is_file() and "-dunkel.webp" in dark
            assert SITE.PAGES[key].path[0] in PAGE  # von der Startseite verlinkt


def test_flex_rows_keep_their_text_in_one_element():
    """In Zeilen mit ``display: flex`` würde loser Text mit <strong>/<a> in Spalten zerfallen (Seite läuft über)."""
    install = PAGE[PAGE.index('<ol class="install">'):]
    for li in re.findall(r"<li>(.*?)</li>", install[:install.index("</ol>")], flags=re.S):
        assert li.strip().startswith("<span>") and li.strip().endswith("</span>")
    for row in re.findall(r'<use href="#i-(?:check|info)"/></svg>\s*(\S+)', PAGE):
        assert row.startswith("<span>")


def test_gallery_uses_real_screenshots_marked_as_placeholders():
    """Galerie: echte Screenshots (hell + dunkel), jede Bildunterschrift nennt die Platzhalter."""
    for li, page in enumerate((PAGE, PAGE_EN)):
        gallery = page[page.index('<ul class="gallery">'):]
        figures = re.findall(r"<figure>.*?</figure>", gallery[:gallery.index("</ul>")], flags=re.S)
        assert len(figures) >= 3
        for fig in figures:
            assert re.search(r'data-src-light="[./]+assets/screens/[^"]+\.webp"', fig)
            assert re.search(r'data-src-dark="[./]+assets/screens/[^"]+-dunkel\.webp"', fig)
            assert SITE.NOTE[li] in fig


def test_public_repo_not_the_private_one():
    assert "https://github.com/cgdd-code/tv2m4b-pub" in PAGE
    assert "https://github.com/cgdd-code/tv2m4b\"" not in PAGE
    assert "https://github.com/cgdd-code/tv2m4b/" not in PAGE


def test_footer_projects_have_links_and_slogans():
    for page in (PAGE, PAGE_EN):
        block = re.search(r'<ul class="projects">(.*?)</ul>', page, flags=re.S).group(1)
        items = re.findall(r'<li data-repo="([^"]+)">(.*?)</li>', block, flags=re.S)
        assert len(items) >= 4 and page.index('class="projects"') > page.index('class="site-footer"')
        for name, body in items:
            assert f'href="https://cgdd-code.github.io/{name}/"' in body
            assert f'href="https://github.com/cgdd-code/{name}"' in body
            assert 10 < len(re.search(r"<span>([^<]+)</span>", body).group(1)) < 90


def test_check_projects_reports_new_and_missing():
    cp = _script("check_projects")
    repos = [{"name": n} for n in cp.footer_projects(PAGE)] + [
        {"name": "tv2m4b-pub"}, {"name": "geforkt", "isFork": True}, {"name": "alt", "isArchived": True}]
    assert cp.compare(PAGE, repos) == []
    new = cp.compare(PAGE, repos + [{"name": "Neues", "description": "Etwas", "homepageUrl": ""}])
    assert len(new) == 1 and new[0].startswith("NEU") and "Neues – Etwas" in new[0]
    assert cp.compare(PAGE, repos[1:]) == [f"Nicht mehr öffentlich, aus dem Footer entfernen: {repos[0]['name']}"]


def test_own_videos_described_in_both_languages():
    assert "Eigene Videos und Staffeln" in PAGE and "Your own videos and seasons" in PAGE_EN
