"""Projektseite in docs/: relative Pfade, beide Sprachen, Sender aus dem Code."""

from __future__ import annotations

import re
from pathlib import Path

from tv2m4b import __version__
from tv2m4b.mvw_api import ALL_CHANNELS

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
PAGE = (DOCS / "index.html").read_text(encoding="utf-8")


def test_version_matches_package():
    assert __version__ in PAGE


def test_channels_match_mediathekviewweb_client():
    blocks = re.findall(r'<ul class="channels">(.*?)</ul>', PAGE, flags=re.S)
    names = re.findall(r"<li>([^<]+)</li>", "\n".join(blocks))
    assert names == ALL_CHANNELS


def test_local_assets_exist_and_are_relative():
    assert 'href="./styles.css"' in PAGE
    assert 'src="./assets/app.js"' in PAGE
    refs = re.findall(r'(?:src|href|data-src-light|data-src-dark)="(\./[^"]+)"', PAGE)
    assert refs
    for ref in refs:
        assert (DOCS / ref[2:]).is_file(), ref
    assert not re.search(r'<script[^>]+src="https?:', PAGE)
    assert "cdn." not in PAGE.lower()
    assert "docs/screenshots" not in PAGE


def test_both_languages():
    assert 'class="lang-de"' in PAGE and 'class="lang-en"' in PAGE
    assert (DOCS / ".nojekyll").is_file()


def test_gallery_uses_real_screenshots_marked_as_placeholders():
    """Galerie: echte Screenshots (hell + dunkel), jede Bildunterschrift nennt die Platzhalter."""
    gallery = PAGE[PAGE.index('<ul class="gallery">'):]
    gallery = gallery[:gallery.index("</ul>")]
    figures = re.findall(r"<figure>.*?</figure>", gallery, flags=re.S)
    assert len(figures) >= 3
    for fig in figures:
        light = re.search(r'data-src-light="\./(assets/screens/[^"]+\.png)"', fig)
        dark = re.search(r'data-src-dark="\./(assets/screens/[^"]+-dunkel\.png)"', fig)
        assert light and dark, fig
        assert (DOCS / light.group(1)).is_file() and (DOCS / dark.group(1)).is_file()
        assert "Platzhalter: Bilder aus Perlin-Rauschen, Titel erfunden – keine Mediathek-Inhalte." in fig
        assert "Placeholders: images are Perlin noise, titles are invented – no media-library content." in fig


def test_public_repo_not_the_private_one():
    assert "https://github.com/cgdd-code/tv2m4b-pub" in PAGE
    assert "https://github.com/cgdd-code/tv2m4b\"" not in PAGE
    assert "https://github.com/cgdd-code/tv2m4b/" not in PAGE


def _check_projects():
    import importlib.util

    spec = importlib.util.spec_from_file_location("check_projects", ROOT / "scripts" / "check_projects.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_footer_projects_have_links_and_slogans():
    block = re.search(r'<ul class="projects">(.*?)</ul>', PAGE, flags=re.S).group(1)
    items = re.findall(r'<li data-repo="([^"]+)">(.*?)</li>', block, flags=re.S)
    assert len(items) >= 4 and PAGE.index('class="projects"') > PAGE.index('class="site-footer"')
    for name, body in items:
        assert f'href="https://cgdd-code.github.io/{name}/"' in body
        assert f'href="https://github.com/cgdd-code/{name}"' in body
        for lang in ("de", "en"):
            slogan = re.search(rf'<span class="lang-{lang}">([^<]+)</span>', body).group(1)
            assert 10 < len(slogan) < 90


def test_check_projects_reports_new_and_missing():
    cp = _check_projects()
    repos = [{"name": n} for n in cp.footer_projects(PAGE)] + [
        {"name": "tv2m4b-pub"}, {"name": "geforkt", "isFork": True}, {"name": "alt", "isArchived": True}]
    assert cp.compare(PAGE, repos) == []
    new = cp.compare(PAGE, repos + [{"name": "Neues", "description": "Etwas", "homepageUrl": ""}])
    assert len(new) == 1 and new[0].startswith("NEU") and "Neues – Etwas" in new[0]
    assert cp.compare(PAGE, repos[1:]) == [f"Nicht mehr öffentlich, aus dem Footer entfernen: {repos[0]['name']}"]


def test_own_videos_described_in_both_languages():
    assert "Eigene Videos und Staffeln" in PAGE and "Your own videos and seasons" in PAGE
