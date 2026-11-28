#!/bin/zsh
# Erzeugt die DMG aus einem Bereitstellungsordner (seit 0.3.5).
#
#   scripts/make_dmg.sh <bereitstellungsordner> <ziel.dmg>
#
# Das DMG-Fenster zeigt tv2m4b.app, einen Pfeil und die Verknüpfung „Programme“
# (→ /Applications) zum Hineinziehen, darunter Dokumentation und Quellcode sowie einen
# Hinweis zur fehlenden Notarisierung. Aussehen: packaging/dmg_settings.py, Hintergrundbild:
# scripts/make_dmg_background.py. Wird von build_app.sh und sign_and_notarize.sh benutzt,
# damit beide DMGs gleich aussehen.
set -euo pipefail
cd "$(dirname "$0")/.."
STAGE="$1"
DMG="$2"
VERSION=$(.venv/bin/python -c "import tv2m4b; print(tv2m4b.__version__)")
BG=build/dmg-background/background.tiff

.venv/bin/python scripts/make_dmg_background.py "$BG"
rm -f "$DMG"
.venv/bin/dmgbuild -s packaging/dmg_settings.py \
  -D stage="$STAGE" -D background="$BG" -D icon=resources/tv2m4b.icns \
  "tv2m4b $VERSION" "$DMG" >/dev/null
