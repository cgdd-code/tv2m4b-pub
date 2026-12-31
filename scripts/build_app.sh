#!/bin/zsh
# Baut dist/tv2m4b.app und dist/tv2m4b-<version>.dmg (Apple Silicon).
#
# Voraussetzungen: Python 3.12+ (python.org oder Homebrew), Internet für pip und ffmpeg.
# Ergebnis ist ad hoc signiert und läuft auf dem eigenen Mac. Für die Weitergabe
# ohne Gatekeeper-Warnung: scripts/sign_and_notarize.sh (Apple Developer ID nötig).
set -euo pipefail
cd "$(dirname "$0")/.."

[[ -d .venv ]] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
[[ -x vendor/bin/ffmpeg && -x vendor/bin/ffprobe ]] || scripts/fetch_ffmpeg.sh
[[ -f resources/tv2m4b.icns ]] || .venv/bin/python scripts/make_icon.py

VERSION=$(.venv/bin/python -c "import tv2m4b; print(tv2m4b.__version__)")
echo "→ Baue tv2m4b $VERSION …"
rm -rf build dist
echo "→ Erzeuge PDF-Dokumentation …"   # vor PyInstaller: das Handbuch kommt auch in die App (Hilfe-Menü)
.venv/bin/python scripts/build_docs.py build/docs
.venv/bin/pyinstaller --noconfirm --clean --distpath dist --workpath build packaging/tv2m4b.spec

echo "→ Prüfe Bundle …"
APP=dist/tv2m4b.app
lipo -archs "$APP/Contents/MacOS/tv2m4b"
ls "$APP"/Contents/Resources/bin/ 2>/dev/null || ls "$APP"/Contents/Frameworks/bin/
codesign --verify --deep "$APP" && echo "Signatur (ad hoc) OK"

echo "→ Erzeuge DMG …"
STAGE=build/dmg
rm -rf "$STAGE"; mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
scripts/stage_docs.sh "$STAGE"   # Benutzerhandbuch und Technik als PDF und Markdown
# Quellcode und Lizenz beilegen (seit 0.3.1): Die App enthält GPL-Bestandteile (mutagen, FFmpeg);
# wer die DMG weitergibt, muss den Quellcode mitgeben. „git stash create“ erfasst auch noch nicht
# eingecheckte Änderungen an verfolgten Dateien – das ZIP passt also genau zu diesem Build.
mkdir -p "$STAGE/Quellcode"
SRC_REV=$(git stash create 2>/dev/null || true)
git archive --format=zip --prefix="tv2m4b-$VERSION/" -o "$STAGE/Quellcode/tv2m4b-$VERSION-quellcode.zip" "${SRC_REV:-HEAD}"
cp LICENSE "$STAGE/Quellcode/LICENSE.txt"
cat > "$STAGE/Quellcode/LIES MICH.txt" <<TXT
Quellcode von tv2m4b $VERSION (MIT-Lizenz, siehe LICENSE.txt).
Ausnahme: Der Ordner tv2m4b/providers (Sendersuche, nach oerr-dl und MediathekView) steht unter der
GPL-3.0; der Lizenztext liegt im ZIP in diesem Ordner.

Die App enthält zusätzlich Bestandteile unter der GNU General Public License:
- mutagen (GPL-2.0-or-later): https://github.com/quodlibet/mutagen
- FFmpeg/ffprobe (GPL): Build von https://ffmpeg.martin-riedl.de, Quellcode unter https://ffmpeg.org
Wer diese DMG weitergibt, gibt bitte diesen Ordner mit.
Übersicht aller Bestandteile: Dokumentation/Technik, Abschnitt „Lizenzen der Komponenten“.
TXT
# Fenster mit Pfeil „tv2m4b → Programme“ und Hinweis zur Notarisierung (seit 0.3.5)
scripts/make_dmg.sh "$STAGE" "dist/tv2m4b-$VERSION.dmg"
echo "Fertig: $APP und dist/tv2m4b-$VERSION.dmg"
echo "DMG-Inhalt: $(ls "$STAGE" | tr '\n' ' ')"
