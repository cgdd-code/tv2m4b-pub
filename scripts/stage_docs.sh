#!/bin/zsh
# Legt die Dokumentation in den DMG-Bereitstellungsordner (Aufruf: scripts/stage_docs.sh <ordner>).
#
# Inhalt im DMG: tv2m4b.app und der Ordner „Dokumentation“ mit
#   Benutzerhandbuch.pdf / .md   – für Anwender (das PDF steckt zusätzlich in der App: Hilfe-Menü)
#   Technik.pdf / .md            – Aufbau, Module, Formate
#
# Die PDFs erzeugt scripts/build_docs.py (Qt WebEngine, nur beim Bauen) nach build/docs.
# Fehlen sie oder sind sie älter als die Markdown-Quellen bzw. die Version, werden sie neu gebaut.
# Wird von build_app.sh und sign_and_notarize.sh benutzt, damit beide DMGs gleich aussehen.
set -euo pipefail
cd "$(dirname "$0")/.."
STAGE="$1/Dokumentation"
mkdir -p "$STAGE"
DOCS=build/docs

if [[ ! -f $DOCS/Benutzerhandbuch.pdf || ! -f $DOCS/Technik.pdf \
      || docs/BENUTZERHANDBUCH.md -nt $DOCS/Benutzerhandbuch.pdf || docs/TECHNIK.md -nt $DOCS/Technik.pdf \
      || tv2m4b/__init__.py -nt $DOCS/Benutzerhandbuch.pdf || scripts/build_docs.py -nt $DOCS/Benutzerhandbuch.pdf ]]; then
  echo "→ Erzeuge PDF-Dokumentation …"
  .venv/bin/python scripts/build_docs.py "$DOCS"
fi

cp "$DOCS/Benutzerhandbuch.pdf" "$DOCS/Technik.pdf" "$STAGE/"
cp docs/BENUTZERHANDBUCH.md "$STAGE/Benutzerhandbuch.md"
cp docs/TECHNIK.md "$STAGE/Technik.md"
# Qt legt PDFs nur für den eigenen Benutzer lesbar an (0600) – im DMG für alle lesbar machen.
chmod 644 "$STAGE"/Benutzerhandbuch.* "$STAGE"/Technik.*
