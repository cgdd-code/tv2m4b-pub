"""Aufrufe von ffmpeg/ffprobe: Analyse, Audioextraktion, Screenshots, Zusammenfügen.

ffmpeg und ffprobe werden als statische arm64-Binärdateien im App-Bundle
mitgeliefert (siehe ``scripts/fetch_ffmpeg.sh``). Sie werden ausschließlich
zum **Dekodieren** und für Standbilder benutzt – die AAC-Kodierung übernimmt
Apples ``afconvert`` (siehe ``encoder.py``). Damit brauchen wir keinen
lizenzrechtlich problematischen AAC-Encoder in ffmpeg.

Alle Funktionen unterstützen Abbruch über ein ``threading.Event``.
"""

from __future__ import annotations

import os
import json
import logging
import re
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .app_paths import find_tool
from .chapters import Silence

log = logging.getLogger(__name__)


class ToolError(Exception):
    """Ein externes Programm fehlte oder ist fehlgeschlagen."""


class Cancelled(Exception):
    """Vorgang wurde vom Benutzer abgebrochen."""


def tool(name: str) -> str:
    path = find_tool(name)
    if not path:
        raise ToolError(
            f"„{name}“ wurde nicht gefunden. Im fertigen App-Bundle ist es enthalten; "
            f"für die Entwicklung bitte scripts/fetch_ffmpeg.sh ausführen."
        )
    return path


def run(
    args: list[str],
    cancel: threading.Event | None = None,
    on_stderr_line: Callable[[str], None] | None = None,
    on_stdout_line: Callable[[str], None] | None = None,
    env: dict[str, str] | None = None,
) -> tuple[int, str]:
    """Programm ausführen, stdout/stderr zeilenweise auswerten, Abbruch ermöglichen.

    :return: (Exit-Code, die letzten ~200 Zeilen stderr)
    """
    log.debug("Starte: %s", " ".join(args))
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
                            env={**os.environ, **env} if env else None)
    tail: list[str] = []

    def read_err():
        for line in proc.stderr:  # type: ignore[union-attr]
            tail.append(line.rstrip())
            if len(tail) > 200:
                del tail[0]
            if on_stderr_line:
                on_stderr_line(line)

    t = threading.Thread(target=read_err, daemon=True)
    t.start()
    for line in proc.stdout:  # type: ignore[union-attr]
        if on_stdout_line:
            on_stdout_line(line)
        if cancel is not None and cancel.is_set():
            proc.terminate()
            break
    while proc.poll() is None:
        if cancel is not None and cancel.is_set():
            proc.terminate()
        try:
            proc.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            pass
    t.join(timeout=5)
    if cancel is not None and cancel.is_set():
        raise Cancelled()
    return proc.returncode, "\n".join(tail)


# ---------------------------------------------------------------------------
# Analyse
# ---------------------------------------------------------------------------


@dataclass
class Track:
    """Ton- oder Untertitelspur; ``index`` zählt nur Spuren derselben Art (ffmpeg ``0:a:<index>``)."""

    index: int
    codec: str = ""
    language: str = ""  # wie in der Datei, z. B. „ger“, „deu“, „de“ (leer = unbekannt)
    title: str = ""
    channels: int = 0
    default: bool = False
    forced: bool = False
    comment: bool = False
    visual_impaired: bool = False  # vom Ersteller als Audiodeskription gekennzeichnet


@dataclass
class MediaInfo:
    duration: float
    width: int = 0
    height: int = 0
    video_codec: str = ""
    audio_codec: str = ""
    audio_channels: int = 0
    tags: dict | None = None
    audio_tracks: list[Track] = field(default_factory=list)
    subtitle_tracks: list[Track] = field(default_factory=list)
    protected: bool = False  # kopiergeschützt (z. B. gekaufte iTunes-Filme) – wird nicht verarbeitet


#: Kennungen verschlüsselter Spuren in MP4-Dateien (FairPlay bzw. Common Encryption)
_PROTECTED_TAGS = {"drmi", "drms", "encv", "enca"}


def _track(s: dict, index: int) -> Track:
    tags = {k.lower(): str(v) for k, v in (s.get("tags") or {}).items()}
    disp = s.get("disposition") or {}
    language = tags.get("language", "").lower()
    return Track(index, s.get("codec_name", ""), "" if language == "und" else language,
                 tags.get("title", "") or tags.get("name", ""), int(s.get("channels") or 0), bool(disp.get("default")),
                 bool(disp.get("forced")), bool(disp.get("comment")), bool(disp.get("visual_impaired")))


def probe(path: Path | str) -> MediaInfo:
    """Dauer, Auflösung, Codecs und Container-Tags per ffprobe ermitteln."""
    out = subprocess.run(
        [tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, errors="replace",
    )
    if out.returncode != 0:
        raise ToolError(f"ffprobe fehlgeschlagen: {out.stderr.strip()[-500:]}")
    data = json.loads(out.stdout or "{}")
    fmt = data.get("format", {})
    info = MediaInfo(duration=float(fmt.get("duration") or 0), tags=fmt.get("tags") or {})
    for s in data.get("streams", []):
        if s.get("codec_tag_string", "").lower() in _PROTECTED_TAGS:
            info.protected = True
        if s.get("codec_type") == "audio":
            info.audio_tracks.append(_track(s, len(info.audio_tracks)))
        elif s.get("codec_type") == "subtitle":
            info.subtitle_tracks.append(_track(s, len(info.subtitle_tracks)))
        if s.get("codec_type") == "video" and not info.video_codec and not s.get("disposition", {}).get("attached_pic"):
            info.video_codec = s.get("codec_name", "")
            info.width, info.height = int(s.get("width") or 0), int(s.get("height") or 0)
        elif s.get("codec_type") == "audio" and not info.audio_codec:
            info.audio_codec = s.get("codec_name", "")
            info.audio_channels = int(s.get("channels") or 0)
            if not info.duration:
                info.duration = float(s.get("duration") or 0)
    return info


# ---------------------------------------------------------------------------
# Audio
# ---------------------------------------------------------------------------

_SIL_START = re.compile(r"silence_start:\s*(-?[\d.]+)")
_SIL_END = re.compile(r"silence_end:\s*([\d.]+)")


TARGET_LUFS = -18.0  # Ziel-Lautheit (angenehm für Sprache, Podcasts/Hörbücher)
LIMIT = 0.84  # Begrenzer-Schwelle ≈ -1,5 dBFS
_LOUDNESS_I = re.compile(r"^\s*I:\s*(-?[\d.]+)\s*LUFS", re.M)


def _progress_reader(progress: Callable[[float], None] | None, duration: float):
    def on_out(line: str):
        if progress and duration > 0 and line.startswith("out_time_us="):
            try:
                progress(min(1.0, int(line.split("=")[1]) / 1e6 / duration))
            except ValueError:
                pass

    return on_out


def parse_integrated_loudness(stderr_text: str) -> float | None:
    """Integrierte Lautheit (LUFS) aus der Zusammenfassung des ffmpeg-Filters ``ebur128``."""
    summary = stderr_text[stderr_text.rfind("Summary:"):] if "Summary:" in stderr_text else stderr_text
    m = _LOUDNESS_I.search(summary)
    return float(m.group(1)) if m else None


def measure_loudness(
    path: Path,
    duration: float,
    cancel: threading.Event | None = None,
    progress: Callable[[float], None] | None = None,
    audio_track: int = 0,
) -> float | None:
    """Integrierte Lautheit nach EBU R128 messen (``ebur128``, ohne Hochrechnung → schnell).

    :return: LUFS oder ``None`` (z. B. bei Stille oder Fehler)
    """
    args = [tool("ffmpeg"), "-hide_banner", "-nostdin", "-i", str(path), "-vn", "-sn", "-dn", "-map", f"0:a:{audio_track}",
            "-af", "ebur128=framelog=quiet", "-progress", "pipe:1", "-nostats", "-f", "null", "-"]
    lines: list[str] = []
    code, _tail = run(args, cancel, lines.append, _progress_reader(progress, duration))
    if code != 0:
        return None
    value = parse_integrated_loudness("".join(lines))
    return value if value is not None and value > -70 else None  # -70 LUFS = Stille


def gain_for(measured: float | None, target: float = TARGET_LUFS) -> float:
    """Verstärkung in dB für die lineare Anpassung (auf ±20 dB begrenzt)."""
    if measured is None:
        return 0.0
    return max(-20.0, min(20.0, round(target - measured, 2)))


def extract_audio(
    video: Path,
    out_flac: Path,
    duration: float,
    loudnorm: bool,
    mono: bool,
    cancel: threading.Event | None = None,
    progress: Callable[[float, str], None] | None = None,
    dynamic: bool = False,
    audio_track: int = 0,
) -> list[Silence]:
    """Audio dekodieren → lautheitsnormalisiert → FLAC; dabei Sprechpausen erkennen.

    Lautheit (wenn ``loudnorm``):

    * **schnell (Standard)**: 1. Durchlauf misst die Gesamtlautheit (``ebur128``),
      2. Durchlauf hebt alles *linear* um die Differenz zu -18 LUFS an; ein
      Begrenzer (``alimiter``) verhindert Übersteuerung. Die Dynamik bleibt
      unverändert. Etwa 7× schneller als ``loudnorm``.
    * **dynamisch** (``dynamic=True``): ffmpegs ``loudnorm`` regelt zusätzlich die
      Lautstärke innerhalb der Sendung nach (leise Dialoge ↔ laute Musik).
      Langsam, weil der Filter intern auf 192 kHz hochrechnet.

    FLAC ist verlustfrei und etwa halb so groß wie WAV; ``afconvert`` liest es
    direkt. ``silencedetect`` liefert die Pausen für die Kapitelgrenzen.

    :param progress: ``progress(anteil 0..1, phasentext)``
    :param audio_track: Nummer der Tonspur (eigene Videos haben oft mehrere)
    """
    report = progress or (lambda f, t: None)
    filters = []
    if loudnorm and dynamic:
        filters.append(f"loudnorm=I={TARGET_LUFS:g}:TP=-1.5:LRA=11")
        phase, share, offset = "Audio extrahieren (Dynamik angleichen)", 1.0, 0.0
    elif loudnorm:
        measured = measure_loudness(video, duration, cancel, lambda f: report(0.25 * f, "Lautheit messen"),
                                    audio_track)
        gain = gain_for(measured)
        log.info("Lautheit %s LUFS → Verstärkung %+.2f dB", measured, gain)
        if gain:
            filters.append(f"volume={gain}dB")
        filters.append(f"alimiter=limit={LIMIT}:level=disabled")
        phase, share, offset = "Audio extrahieren", 0.75, 0.25
    else:
        phase, share, offset = "Audio extrahieren", 1.0, 0.0
    filters.append("aresample=48000")
    filters.append("silencedetect=noise=-35dB:d=0.6")
    args = [
        tool("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-i", str(video),
        "-vn", "-sn", "-dn", "-map", f"0:a:{audio_track}",
        "-af", ",".join(filters),
        "-ac", "1" if mono else "2", "-c:a", "flac", "-sample_fmt", "s16",
        "-progress", "pipe:1", "-nostats", str(out_flac),
    ]
    silences: list[Silence] = []
    pending_start: list[float] = []

    def on_err(line: str):
        m = _SIL_START.search(line)
        if m:
            pending_start.append(max(0.0, float(m.group(1))))
        m = _SIL_END.search(line)
        if m and pending_start:
            silences.append(Silence(pending_start.pop(), float(m.group(1))))

    code, tail = run(args, cancel, on_err, _progress_reader(lambda f: report(offset + share * f, phase), duration))
    if code != 0 or not out_flac.exists():
        raise ToolError(f"Audioextraktion fehlgeschlagen:\n{tail[-1500:]}")
    return silences


def concat_audio(parts: list[Path], out_flac: Path, cancel: threading.Event | None = None) -> None:
    """Mehrere FLAC-Dateien lückenlos zu einer zusammenfügen (für Serien)."""
    import shutil

    if len(parts) == 1:
        if parts[0] != out_flac:
            shutil.copyfile(parts[0], out_flac)
        return

    def quote(p: Path) -> str:
        # Escaping der concat-Listen: ' wird zu '\''
        return "'" + str(p).replace("'", "'\\''") + "'"

    list_file = out_flac.with_suffix(".txt")
    list_file.write_text("".join(f"file {quote(p)}\n" for p in parts), encoding="utf-8")
    args = [tool("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", str(list_file),
            "-c:a", "flac", str(out_flac)]
    code, tail = run(args, cancel)
    list_file.unlink(missing_ok=True)
    if code != 0:
        raise ToolError(f"Zusammenfügen fehlgeschlagen:\n{tail[-1500:]}")


# ---------------------------------------------------------------------------
# Bilder
# ---------------------------------------------------------------------------


def screenshot(video: Path, t: float, out_png: Path, cancel: threading.Event | None = None) -> bool:
    """Einzelbild zum Zeitpunkt ``t`` (Sekunden) als PNG speichern.

    ``-ss`` vor ``-i`` = schnelle Suche über Keyframes, danach exakte Dekodierung
    bis zum gewünschten Zeitpunkt (ffmpeg ≥ 2.1 ist dabei bildgenau).
    """
    args = [tool("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-ss", f"{max(0.0, t):.3f}", "-i", str(video),
            "-frames:v", "1", "-an", "-sn", str(out_png)]
    code, _ = run(args, cancel)
    return code == 0 and out_png.exists() and out_png.stat().st_size > 0


def extract_subtitle(video: Path, track: int, out_srt: Path, cancel: threading.Event | None = None) -> bool:
    """Eingebettete Untertitelspur mit Text als SRT speichern (nur für eigene Videodateien)."""
    args = [tool("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-i", str(video), "-map", f"0:s:{track}",
            "-c:s", "srt", str(out_srt)]
    code, _ = run(args, cancel)
    return code == 0 and out_srt.exists() and out_srt.stat().st_size > 0


def download_hls(url: str, out_file: Path, cancel: threading.Event | None = None,
                 progress: Callable[[float], None] | None = None, duration: float = 0, audio_url: str = "") -> None:
    """HLS-Stream (``.m3u8``) ohne Neukodierung in eine MP4-Datei kopieren.

    :param audio_url: eigene Playlist der Tonspur, falls sie nicht im Bild-Stream steckt (ARTE)
    """
    inputs = ["-i", url] + (["-i", audio_url] if audio_url else [])
    args = [tool("ffmpeg"), "-hide_banner", "-nostdin", "-y", *inputs, "-map", "0:v:0?",
            "-map", "1:a:0" if audio_url else "0:a:0",
            "-c", "copy", "-bsf:a", "aac_adtstoasc", "-progress", "pipe:1", "-nostats", "-f", "mp4", str(out_file)]

    def on_out(line: str):
        if progress and duration > 0 and line.startswith("out_time_us="):
            try:
                progress(min(1.0, int(line.split("=")[1]) / 1e6 / duration))
            except ValueError:
                pass

    # Das statische ffmpeg prüft Zertifikate, kennt aber keine Stammzertifikate – ohne diese Angabe
    # scheitert jeder Abruf über https. Die Option -ca_file reicht nicht: Sie gilt nur für die Playlist,
    # nicht für die Segmente.
    import certifi

    code, tail = run(args, cancel, None, on_out, env={"SSL_CERT_FILE": certifi.where()})
    if code != 0:
        raise ToolError(f"HLS-Download fehlgeschlagen:\n{tail[-1500:]}")
