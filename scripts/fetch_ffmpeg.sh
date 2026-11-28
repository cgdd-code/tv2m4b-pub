#!/bin/zsh
# Lädt statische ffmpeg- und ffprobe-Binärdateien für Apple Silicon (arm64) nach vendor/bin.
# Diese werden beim Build in das App-Bundle kopiert.
#
# Quelle: https://ffmpeg.martin-riedl.de (statische macOS-Builds). Seit 0.3.3 mit **fester
# Version** und **fester SHA-256-Prüfsumme** (Veröffentlichungs-Check, Kriterium A5): Stimmt die
# geladene Datei nicht exakt, bricht das Skript ab. Für ein Update Version, Pfad und beide
# Prüfsummen bewusst anpassen (Werte stehen auf der Download-Seite als *.zip.sha256).
#
# Lizenz: Diese Builds sind GPL-lizenziert. Bei Weitergabe der App muss auf den Quellcode
# von FFmpeg verwiesen werden (siehe docs/TECHNIK.md, Abschnitt Lizenzen).
set -euo pipefail
cd "$(dirname "$0")/.."

FFMPEG_VERSION=9.1
BASE="https://ffmpeg.martin-riedl.de/download/macos/arm64/1795207104_${FFMPEG_VERSION}"
typeset -A SHA256=(
  ffmpeg  1f66e9a690a7f1c9e60b012379f8869c11818d1797f45b21dbb2f2564ba61ae1
  ffprobe 6ef2df5f575042923a28537ab37adf936f28bf3e7b85de23a1447ed447ec1dbd
)

mkdir -p vendor/bin vendor/download
for tool in ffmpeg ffprobe; do
  echo "→ Lade $tool $FFMPEG_VERSION …"
  zip="vendor/download/$tool.zip"
  curl -fL --proto '=https' --progress-bar -o "$zip" "$BASE/$tool.zip"
  have=$(shasum -a 256 "$zip" | cut -d' ' -f1)
  if [[ "$have" != "${SHA256[$tool]}" ]]; then
    echo "FEHLER: Prüfsumme von $tool.zip stimmt nicht."
    echo "  erwartet: ${SHA256[$tool]}"
    echo "  erhalten: $have"
    rm -f "$zip"
    exit 1
  fi
  echo "  Prüfsumme ok"
  rm -rf "vendor/download/$tool"
  unzip -q -o "$zip" -d "vendor/download/$tool"
  install -m 755 "vendor/download/$tool/$tool" "vendor/bin/$tool"
  xattr -c "vendor/bin/$tool" 2>/dev/null || true
done
echo
file vendor/bin/ffmpeg vendor/bin/ffprobe
vendor/bin/ffmpeg -hide_banner -version | head -1
echo "Fertig. ffmpeg/ffprobe $FFMPEG_VERSION liegen in vendor/bin."
