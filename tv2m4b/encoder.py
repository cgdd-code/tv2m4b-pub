"""AAC-Kodierung mit Apples ``afconvert`` (Teil jedes macOS, Pfad ``/usr/bin/afconvert``).

Warum afconvert statt ffmpeg?
    * ffmpegs eingebauter AAC-Encoder kann kein HE-AAC (v1/v2).
    * ``libfdk_aac`` darf lizenzrechtlich nicht mit ffmpeg weitergegeben werden.
    * Apples Encoder (Core Audio) ist hochwertig, kann HE-AAC v1/v2 inklusive
      VBR und schreibt direkt das M4B-Format (``-f m4bf``) mit korrekten
      Gapless-Informationen. Er ist auf jedem Mac vorhanden – nichts zu bündeln.

Datenformate: ``aacp`` = HE-AAC v2 (SBR + Parametric Stereo, nur Stereo),
``aach`` = HE-AAC v1 (SBR), ``aac `` = AAC-LC.
Strategien (``-s``): 0 = CBR, 1 = ABR, 2 = eingeschränktes VBR, 3 = VBR.

Gemessen an echtem Sendungston (HE-AAC v2, ``-b 48000``):
CBR 48,0 · ABR 48,7 · eingeschränktes VBR 53,3 · freies VBR 70,8 kbit/s.
Freies VBR ignoriert die Zielbitrate bei HE-AAC vollständig (gleiches Ergebnis
bei ``-b 32000``); eine VBR-Qualitätsstufe (``-u vbrq``) lehnt der Encoder ab.
Vorgabe ist daher eingeschränktes VBR.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Callable

from .app_paths import find_tool
from .config import CODECS, STRATEGIES
from .ffmpeg_tools import Cancelled, ToolError

log = logging.getLogger(__name__)


def afconvert_args(src: Path, dst: Path, codec: str, bitrate_kbps: int, strategy: str, mono: bool) -> list[str]:
    """Kommandozeile für afconvert bauen (mit automatischer Korrektur unmöglicher Kombinationen)."""
    exe = find_tool("afconvert")
    if not exe:
        raise ToolError("afconvert nicht gefunden (sollte unter /usr/bin/afconvert vorhanden sein)")
    fmt = CODECS.get(codec, CODECS["he_aac_v2"])[0]
    if mono and fmt == "aacp":
        # HE-AAC v2 benötigt Stereo (Parametric Stereo) – bei Mono auf v1 ausweichen.
        log.info("Mono gewählt: HE-AAC v2 nicht möglich, verwende HE-AAC v1")
        fmt = "aach"
    args = [exe, str(src), "-o", str(dst), "-f", "m4bf", "-d", fmt,
            "-b", str(int(bitrate_kbps) * 1000), "-s", str(STRATEGIES.get(strategy, 3)), "-q", "127"]
    if mono:
        args += ["-c", "1"]
    return args


def encode(
    src: Path,
    dst: Path,
    codec: str,
    bitrate_kbps: int,
    strategy: str,
    mono: bool,
    duration: float,
    cancel: threading.Event | None = None,
    progress: Callable[[float], None] | None = None,
) -> None:
    """Audiodatei nach M4B kodieren.

    afconvert meldet keinen Fortschritt; wir schätzen ihn anhand der wachsenden
    Ausgabedatei und der erwarteten Endgröße (Bitrate × Dauer).
    """
    import subprocess

    args = afconvert_args(src, dst, codec, bitrate_kbps, strategy, mono)
    log.info("Kodierung: %s", " ".join(args))
    expected = max(1.0, bitrate_kbps * 1000 / 8 * duration)
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    while proc.poll() is None:
        if cancel is not None and cancel.is_set():
            proc.terminate()
            proc.wait()
            dst.unlink(missing_ok=True)
            raise Cancelled()
        if progress and dst.exists():
            progress(min(0.99, dst.stat().st_size / expected))
        time.sleep(0.5)
    output = proc.stdout.read() if proc.stdout else ""
    if proc.returncode != 0 or not dst.exists() or dst.stat().st_size == 0:
        raise ToolError(f"afconvert fehlgeschlagen (Code {proc.returncode}): {output[-1000:]}")
    if progress:
        progress(1.0)
