"""Google-Fonts-Schriften für das Cover-Rendering aufbereiten (einmalig beim Einbau, nicht zur Laufzeit).

Das Cover-Rendering (Pillow) färbt Text selbst ein (Schriftfarbe, Umrandung) und braucht daher
**einfarbige, feste** Schnitte. Zwei Arten von Google-Fonts passen so nicht:

* **Variable Schriften** (Achse „wght“): Pillow nähme den Standardschnitt, oft „Thin“ bzw. „Regular“
  → mit dem fontTools-Instancer einen festen, kräftigen Schnitt erzeugen.
* **Farbschriften** (COLR v0, z. B. Coral Pixels): Die eigentlichen Formen liegen in Farbebenen, die
  Basisglyphe ist nur ein Bruchstück → alle sichtbaren Ebenen (Deckkraft > 0) zu einer einfarbigen
  Glyphe vereinigen, COLR/CPAL entfernen.

Beides sind „Modified Versions“ im Sinne der SIL OFL 1.1. Erlaubt, solange die Schrift keinen
reservierten Namen (Reserved Font Name) hat – bei den hier bearbeiteten ist das so (siehe
``resources/fonts/LIZENZEN.md``).

Aufruf (Quelldateien aus github.com/google/fonts, Ordner ``ofl/<name>/``)::

    .venv/bin/python scripts/prepare_fonts.py <quellordner> resources/fonts
"""

from __future__ import annotations

import sys
from pathlib import Path

from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

#: Variable Schrift → (Strichstärke, Zieldatei)
INSTANCES = {
    "SmoochSans[wght].ttf": (800, "SmoochSans-ExtraBold.ttf"),
    "GrenzeGotisch[wght].ttf": (700, "GrenzeGotisch-Bold.ttf"),
    "EduAUVICWANTHand[wght].ttf": (700, "EduAUVICWANTHand-Bold.ttf"),
}

#: Farbschrift → Zieldatei (einfarbig)
FLATTEN = {"CoralPixels-Regular.ttf": "CoralPixels-Mono.ttf"}


def instantiate(src: Path, weight: int, dst: Path) -> None:
    """Festen Schnitt mit Strichstärke ``weight`` aus einer variablen Schrift erzeugen."""
    font = instancer.instantiateVariableFont(TTFont(src), {"wght": weight}, updateFontNames=True)
    font.save(dst)


def flatten_colr(src: Path, dst: Path, min_alpha: int = 1) -> None:
    """COLR-v0-Farbschrift einfarbig machen: Basisglyphe = Vereinigung aller sichtbaren Farbebenen.

    TrueType füllt nach der Nonzero-Regel; die Ebenen eines Pixel-Fonts sind gleich orientierte
    Rechtecke, ihre Überlagerung ergibt daher die Silhouette. Ebenen mit voll transparenter
    Palettenfarbe (Deckkraft 0) bleiben weg; 0xFFFF = „Textfarbe“ zählt immer.
    """
    font = TTFont(src)
    palette = font["CPAL"].palettes[0]
    glyphs = font.getGlyphSet()
    merged = {}
    for base, layers in font["COLR"].ColorLayers.items():
        pen = TTGlyphPen(glyphs)
        for layer in layers:
            if layer.colorID == 0xFFFF or palette[layer.colorID].alpha >= min_alpha:
                glyphs[layer.name].draw(pen)
        merged[base] = pen.glyph()
    for base, glyph in merged.items():  # erst nach dem Lesen aller Ebenen ersetzen
        font["glyf"][base] = glyph
    del font["COLR"], font["CPAL"]
    font.save(dst)


def main(src_dir: str, dst_dir: str) -> None:
    src, dst = Path(src_dir), Path(dst_dir)
    for name, (weight, out) in INSTANCES.items():
        instantiate(src / name, weight, dst / out)
        print(f"{name} → {out} (wght {weight})")
    for name, out in FLATTEN.items():
        flatten_colr(src / name, dst / out)
        print(f"{name} → {out} (einfarbig)")


if __name__ == "__main__":
    main(*sys.argv[1:3])
