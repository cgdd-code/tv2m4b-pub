"""DMG-Fenster (seit 0.3.5): Hintergrundbild und dmgbuild-Einstellungen passen zusammen.

Geprüft wird ohne echtes Bauen der DMG (das braucht die fertige App):
  * das Hintergrundbild hat 1×/2×-Größe inkl. Reserve und enthält Pfeil und Hinweiskasten,
  * die Einstellungsdatei liefert Verknüpfung „Programme“ → /Applications, Positionen für
    alle Einträge und eine Fensterhöhe mit Titelleiste,
  * alles Wichtige liegt im sichtbaren Inhaltsbereich (nicht unter der Titelleiste).
"""

import importlib.util
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("make_dmg_background", ROOT / "scripts" / "make_dmg_background.py")
bg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bg)


def _settings(stage: Path) -> dict:
    """packaging/dmg_settings.py so ausführen, wie dmgbuild es tut (exec mit ``defines``)."""
    ns = {"defines": {"stage": str(stage), "background": "bg.tiff", "icon": "x.icns", "root": str(ROOT)}}
    code = (ROOT / "packaging" / "dmg_settings.py").read_text(encoding="utf-8")
    exec(compile(code, "dmg_settings.py", "exec"), ns, ns)
    return ns


def test_background_sizes_and_content():
    for scale in (1, 2):
        img = bg.render(scale)
        assert img.size == (bg.WIDTH * scale, (bg.HEIGHT + bg.RESERVE) * scale)
        # Pfeil: Mitte zwischen App und Programme hat die Pfeilfarbe
        (ax, ay), (bx, _) = bg.LAYOUT["tv2m4b.app"], bg.LAYOUT["Programme"]
        assert img.getpixel(((ax + bx) // 2 * scale, ay * scale)) == bg.ARROW
        # Hinweiskasten unten, vollständig im Inhaltsbereich
        assert img.getpixel((40 * scale, (bg.HEIGHT - 30) * scale)) == bg.HINT_BG
        # Reserve unter dem Inhaltsbereich in Hintergrundfarbe
        assert img.getpixel((5 * scale, (bg.HEIGHT + bg.RESERVE - 2) * scale)) == bg.BG


def test_hint_text_fits_in_box():
    """Der Hinweistext darf nicht über den Kasten hinauslaufen (Umbruch + Zeilenzahl)."""
    from PIL import ImageDraw, ImageFont
    img = bg.render(1)
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype(str(bg.FONTS / "Lato-Regular.ttf"), 12)
    lines = bg._wrap(d, bg.HINT_TEXT, font, bg.WIDTH - 48 - 32)
    # Kasten 384…HEIGHT-16, Titel 14+21, je Zeile 17 Punkt
    assert 384 + 14 + 21 + 17 * len(lines) <= bg.HEIGHT - 16
    assert "notarisiert" in bg.HINT_TITLE and "Dennoch öffnen" in bg.HINT_TEXT


def test_settings_layout(tmp_path):
    for name in ("tv2m4b.app", "Dokumentation", "Quellcode"):
        (tmp_path / name).mkdir()
    s = _settings(tmp_path)
    assert s["symlinks"] == {"Programme": "/Applications"}
    assert sorted(Path(f).name for f in s["files"]) == ["Dokumentation", "Quellcode", "tv2m4b.app"]
    # jeder Eintrag im Fenster hat eine feste Position
    assert set(s["icon_locations"]) == {"tv2m4b.app", "Dokumentation", "Quellcode", "Programme"}
    # Fenster = Inhaltsbereich + Titelleiste, ohne Leisten
    assert s["window_rect"][1] == (bg.WIDTH, bg.HEIGHT + bg.TITLEBAR)
    assert not (s["show_toolbar"] or s["show_sidebar"] or s["show_status_bar"] or s["show_pathbar"])
    assert s["icon"] == "x.icns" and s["format"] == "UDZO"
    # Symbole (inkl. Beschriftung) liegen oberhalb des Hinweiskastens
    for x, y in s["icon_locations"].values():
        assert bg.ICON_SIZE / 2 <= x <= bg.WIDTH - bg.ICON_SIZE / 2
        assert y + bg.ICON_SIZE / 2 + 30 < 384


def test_settings_without_optional_folders(tmp_path):
    """sign_and_notarize.sh legt ggf. keinen Quellcode-Ordner an – dann fehlt er einfach."""
    (tmp_path / "tv2m4b.app").mkdir()
    s = _settings(tmp_path)
    assert [Path(f).name for f in s["files"]] == ["tv2m4b.app"]


@pytest.mark.skipif(not shutil.which("tiffutil"), reason="tiffutil nur unter macOS")
def test_background_tiff(tmp_path):
    out = tmp_path / "background.tiff"
    bg.main(out)
    assert out.exists() and (tmp_path / "background.png").exists() and (tmp_path / "background@2x.png").exists()
