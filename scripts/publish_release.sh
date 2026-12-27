#!/bin/zsh
# Veröffentlicht die gebaute DMG als GitHub-Release zum Versions-Tag (seit 0.3.1).
#
# Ablauf je Version: Version erhöhen → scripts/build_app.sh → Commit + Tag vX.Y.Z →
# git push && git push --tags → dieses Skript.
#
# Das Release bekommt als Text den Abschnitt der Version aus CHANGELOG.md, einen kurzen
# Installationshinweis und die SHA-256-Prüfsumme der DMG. Gibt es das Release schon, wird
# die DMG ersetzt (--clobber) und der Text aktualisiert.
# Voraussetzung: GitHub-CLI „gh“ (angemeldet), im PATH oder unter ~/.local/bin/gh.
#
# Ziel ist seit 0.3.4 das öffentliche Repository (RELEASE_REPO, Vorgabe cgdd-code/tv2m4b-pub),
# nicht das private Entwicklungs-Repo (origin). Der Tag muss dort bereits existieren.
set -euo pipefail
cd "$(dirname "$0")/.."

GH=$(command -v gh || echo "$HOME/.local/bin/gh")
[[ -x "$GH" ]] || { echo "GitHub-CLI gh nicht gefunden"; exit 1; }
VERSION=$(.venv/bin/python -c "import tv2m4b; print(tv2m4b.__version__)")
TAG="v$VERSION"
DMG="dist/tv2m4b-$VERSION.dmg"
[[ -f "$DMG" ]] || { echo "$DMG fehlt – erst scripts/build_app.sh ausführen"; exit 1; }
git rev-parse -q --verify "refs/tags/$TAG" >/dev/null || { echo "Tag $TAG fehlt"; exit 1; }
# Öffentliches Repo, in dem das Release erscheint (alle gh-Aufrufe mit -R)
RELEASE_REPO=${RELEASE_REPO:-cgdd-code/tv2m4b-pub}
"$GH" api "repos/$RELEASE_REPO/git/ref/tags/$TAG" >/dev/null 2>&1 \
  || { echo "Tag $TAG fehlt im Repo $RELEASE_REPO"; exit 1; }

# Projektseite: fehlen im Footer neue Projekte? Nur ein Hinweis, das Release läuft weiter.
.venv/bin/python scripts/check_projects.py || echo "Hinweis: Footer „Weitere Projekte“ in site/_fuss.html prüfen."
.venv/bin/python scripts/build_site.py --check || echo "Hinweis: Projektseite mit scripts/build_site.py neu bauen."

SHA=$(shasum -a 256 "$DMG" | cut -d' ' -f1)
NOTES=$(mktemp)
{
  # Abschnitt „## X.Y.Z …“ bis zum nächsten „## “ aus dem Changelog (ohne die Überschrift)
  awk -v v="$VERSION" '/^## /{ if (found) exit; if (index($0, "## " v " ") == 1) { found=1; next } } found' CHANGELOG.md
  echo
  echo "### Installation"
  echo "DMG laden, **tv2m4b.app** in den Ordner *Programme* ziehen. Beim ersten Öffnen meldet macOS, dass die App"
  echo "nicht überprüft werden konnte: **Fertig** klicken, dann *Systemeinstellungen → Datenschutz & Sicherheit →"
  echo "Dennoch öffnen*. Ausführlich im [README](https://github.com/cgdd-code/tv2m4b-pub#installation)."
  echo
  echo "Die DMG enthält auch die Dokumentation (PDF) und den Quellcode (Ordner *Quellcode*, wegen GPL-Bestandteilen)."
  echo
  echo "SHA-256 \`$(basename "$DMG")\`: \`$SHA\`"
} > "$NOTES"

if "$GH" release view "$TAG" -R "$RELEASE_REPO" >/dev/null 2>&1; then
  "$GH" release upload "$TAG" -R "$RELEASE_REPO" "$DMG" --clobber
  "$GH" release edit "$TAG" -R "$RELEASE_REPO" --title "tv2m4b $VERSION" --notes-file "$NOTES"
else
  "$GH" release create "$TAG" -R "$RELEASE_REPO" "$DMG" --title "tv2m4b $VERSION" --notes-file "$NOTES" --verify-tag
fi
rm -f "$NOTES"
echo "Veröffentlicht: $("$GH" release view "$TAG" -R "$RELEASE_REPO" --json url --jq .url)"
