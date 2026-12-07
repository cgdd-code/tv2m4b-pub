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
