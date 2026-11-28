#!/bin/zsh
# VORBEREITET für später: Signatur mit Developer ID + Notarisierung durch Apple.
#
# Benötigt (einmalig):
#   1. Apple-Developer-Konto, Zertifikat "Developer ID Application" im Schlüsselbund
#   2. Zugangsdaten für notarytool im Schlüsselbund speichern:
#        xcrun notarytool store-credentials tv2m4b-notary \
#          --apple-id "<Apple-ID>" --team-id "<TEAMID>" --password "<app-spezifisches Passwort>"
#
# Aufruf:
#   SIGN_ID="Developer ID Application: Name (TEAMID)" scripts/sign_and_notarize.sh
set -euo pipefail
cd "$(dirname "$0")/.."
: "${SIGN_ID:?Bitte SIGN_ID setzen (siehe Kopfkommentar)}"
PROFILE="${NOTARY_PROFILE:-tv2m4b-notary}"
APP=dist/tv2m4b.app
VERSION=$(.venv/bin/python -c "import tv2m4b; print(tv2m4b.__version__)")
ENT=packaging/entitlements.plist

echo "→ Signiere alle eingebetteten Binärdateien (innen nach außen) …"
# Mitgelieferte Programme (ffmpeg/ffprobe), Bibliotheken und Python-Erweiterungen
find "$APP/Contents" -type f \( -name "*.dylib" -o -name "*.so" -o -perm -111 \) ! -path "*/MacOS/tv2m4b" -print0 |
  while IFS= read -r -d '' f; do
    if file "$f" | grep -q "Mach-O"; then
      codesign --force --timestamp --options runtime --entitlements "$ENT" --sign "$SIGN_ID" "$f"
    fi
  done
# Frameworks (Qt)
find "$APP/Contents" -name "*.framework" -type d -prune -print0 |
  while IFS= read -r -d '' f; do codesign --force --timestamp --options runtime --sign "$SIGN_ID" "$f"; done
codesign --force --timestamp --options runtime --entitlements "$ENT" --sign "$SIGN_ID" "$APP"
codesign --verify --deep --strict --verbose=2 "$APP"

echo "→ Notarisierung …"
ZIP=build/tv2m4b-notarize.zip
ditto -c -k --keepParent "$APP" "$ZIP"
xcrun notarytool submit "$ZIP" --keychain-profile "$PROFILE" --wait
xcrun stapler staple "$APP"
spctl --assess --type execute --verbose "$APP"

echo "→ DMG neu erzeugen, signieren, notarisieren …"
STAGE=build/dmg; rm -rf "$STAGE"; mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"; scripts/stage_docs.sh "$STAGE"   # Dokumentation (PDF + Markdown)
DMG="dist/tv2m4b-$VERSION.dmg"
hdiutil create -volname "tv2m4b $VERSION" -srcfolder "$STAGE" -ov -format UDZO "$DMG" >/dev/null
codesign --force --timestamp --sign "$SIGN_ID" "$DMG"
xcrun notarytool submit "$DMG" --keychain-profile "$PROFILE" --wait
xcrun stapler staple "$DMG"
echo "Fertig: $DMG (signiert und notarisiert)"
