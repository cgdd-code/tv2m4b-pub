# Einstellungen für dmgbuild – Aussehen des DMG-Fensters (seit 0.3.5).
#
# Aufruf über scripts/make_dmg.sh:
#   dmgbuild -s packaging/dmg_settings.py -D stage=<ordner> -D background=<tiff> -D icon=<icns> \
#            "<Volumename>" <ziel.dmg>
#
# dmgbuild schreibt das Fensterlayout (.DS_Store) direkt in die DMG, ohne den Finder per
# AppleScript fernzusteuern – das funktioniert ohne Automations-Freigabe und liefert bei
# jedem Build dasselbe Ergebnis.
#
# Inhalt des Fensters:
#   tv2m4b.app  →  Programme (Verknüpfung auf /Applications)
#   Dokumentation, Quellcode (falls im Bereitstellungsordner vorhanden)
# Positionen und Fenstergröße stammen aus scripts/make_dmg_background.py, damit Pfeil und
# Hinweiskasten im Hintergrundbild genau zu den Symbolen passen.
#
# ``defines`` stellt dmgbuild bereit (Werte aus den -D-Optionen).

import importlib.util
import os.path

# Projektordner: dmgbuild setzt kein __file__; make_dmg.sh ruft aus dem Projektordner auf,
# Tests geben ihn mit -D root=… bzw. defines["root"] an.
_root = os.path.abspath(defines.get("root", "."))  # noqa: F821
_spec = importlib.util.spec_from_file_location(
    "make_dmg_background", os.path.join(_root, "scripts", "make_dmg_background.py"))
_bg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_bg)

_stage = defines["stage"]  # noqa: F821

# Komprimiertes, schreibgeschütztes Abbild wie bisher (hdiutil -format UDZO)
format = "UDZO"

# Dateien aus dem Bereitstellungsordner – Reihenfolge egal, Positionen siehe unten
files = [os.path.join(_stage, name) for name in ("tv2m4b.app", "Dokumentation", "Quellcode")
         if os.path.exists(os.path.join(_stage, name))]

# Ziel zum Hineinziehen. Der deutsche Name passt zur Anleitung im Bild; der Finder
# lokalisiert Verknüpfungen nicht selbst.
symlinks = {"Programme": "/Applications"}

# Volume-Symbol (Laufwerk auf dem Schreibtisch) = App-Symbol
if defines.get("icon"):  # noqa: F821
    icon = defines["icon"]  # noqa: F821

# Fenster: Hintergrundbild, feste Größe, keine Leisten – nur die Symbole
background = defines["background"]  # noqa: F821
# Fenstergröße einschließlich Titelleiste (so speichert sie der Finder)
window_rect = ((200, 120), (_bg.WIDTH, _bg.HEIGHT + _bg.TITLEBAR))
default_view = "icon-view"
show_status_bar = False
show_tab_view = False
show_toolbar = False
show_pathbar = False
show_sidebar = False
arrange_by = None
icon_size = _bg.ICON_SIZE
text_size = 13
hide_extensions = ["tv2m4b.app"]
icon_locations = _bg.layout()
