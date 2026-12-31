"""Download der Videodatei (kleinste Variante), der Untertitel und der Webseitenbilder.

Auswahl der Videovariante:
    Die Suche liefert bis zu drei URLs (``url_video_low``, ``url_video``,
    ``url_video_hd``). Gesucht ist die **kleinste Datei**. Dazu fragen wir per
    HEAD-Anfrage die Dateigröße jeder MP4-Variante ab und nehmen die kleinste.
    Ist keine Größe ermittelbar, gilt die Reihenfolge low → normal → hd.
    HLS-Streams (``.m3u8``) werden über ffmpeg geladen; bei einer
    Master-Playlist wählen wir die Variante mit der geringsten Bandbreite.

HLS mit getrennten Spuren (ARTE, seit 0.5.0):
    Bild, Ton und Untertitel liegen in eigenen Playlists, für alle Sprachen in **einer**
    Master-Playlist. ``hls_streams`` sucht zum Bild die deutsche Tonspur. Ein Anhang an der
    Adresse wählt die Spur: ``#ad`` = Hörfassung, ``#ut`` = deutsche Untertitel.

Fortsetzen:
    Direkte MP4-Downloads werden in ``<name>.part`` geschrieben und bei einem
    erneuten Versuch per HTTP-``Range`` fortgesetzt.
"""

from __future__ import annotations

import logging
import re
import threading
from pathlib import Path
from typing import Callable
from urllib.parse import urldefrag, urljoin

import httpx

from .ffmpeg_tools import Cancelled, download_hls
from .models import Episode
from .mvw_api import USER_AGENT

log = logging.getLogger(__name__)

CHUNK = 1024 * 256


class DownloadError(Exception):
    pass


def _client(timeout: float = 30.0) -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(timeout, read=60.0), headers={"User-Agent": USER_AGENT},
                        follow_redirects=True)


def is_hls(url: str) -> bool:
    return ".m3u8" in url.lower()


def choose_video_url(ep: Episode) -> str:
    """URL der kleinsten verfügbaren Videovariante bestimmen."""
    urls = [u for u in (ep.url_video_low, ep.url_video, ep.url_video_hd) if u]
    if not urls:
        raise DownloadError("Keine Video-URL vorhanden")
    mp4 = [u for u in urls if not is_hls(u)]
    if not mp4:
        return urls[0]
    sizes: dict[str, int] = {}
    with _client(15) as c:
        for u in dict.fromkeys(mp4):  # Reihenfolge erhalten, Duplikate entfernen
            try:
                r = c.head(u)
                if r.status_code < 400:
                    sizes[u] = int(r.headers.get("content-length") or 0)
            except (httpx.HTTPError, ValueError):
                continue
    known = {u: s for u, s in sizes.items() if s > 0}
    if known:
        return min(known, key=known.get)
    reachable = [u for u in mp4 if u in sizes]
    return (reachable or mp4)[0]


def _playlist(url: str) -> str:
    """Text einer Playlist (leer bei Fehlern)."""
    try:
        with _client(15) as c:
            r = c.get(url)
            r.raise_for_status()
            return r.text
    except httpx.HTTPError:
        return ""


def _media_tracks(text: str, kind: str) -> list[dict[str, str]]:
    """Getrennte Spuren (``EXT-X-MEDIA``) einer Master-Playlist: ``kind`` = AUDIO oder SUBTITLES."""
    out = []
    for ln in text.splitlines():
        if ln.startswith("#EXT-X-MEDIA:"):
            attrs = {k: v.strip('"') for k, v in re.findall(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)', ln[13:])}
            if attrs.get("TYPE") == kind and attrs.get("URI"):
                out.append(attrs)
    return out


def _german(track: dict[str, str]) -> bool:
    return track.get("LANGUAGE", "").lower().startswith("de")


def hls_streams(url: str) -> tuple[str, str]:
    """Bild- und Ton-Adresse für ffmpeg; der Ton ist leer, wenn er im Bild-Stream steckt."""
    url, wish = urldefrag(url)
    text = _playlist(url)
    video = _lowest_variant(url, text)
    # Nur Tonspuren der gewählten Variante: Andere Gruppen können ein anderes Format haben.
    lines = text.splitlines()
    group = ""
    for i, ln in enumerate(lines[:-1]):
        if ln.startswith("#EXT-X-STREAM-INF") and urljoin(url, lines[i + 1].strip()) == video:
            m = re.search(r'AUDIO="([^"]*)"', ln)
            group = m.group(1) if m else ""
    tracks = [t for t in _media_tracks(text, "AUDIO") if group and t.get("GROUP-ID") == group]
    if wish == "ad":
        described = [t for t in tracks if "describes-video" in t.get("CHARACTERISTICS", "") and _german(t)]
        if not described:  # lieber abbrechen als still die falsche Fassung laden
            raise DownloadError("Die Hörfassung ist in diesem Stream nicht (mehr) enthalten")
        return video, urljoin(url, described[0]["URI"])
    # Normalfassung: ohne Hörfassung und „Klare Sprache“; Deutsch zuerst, dann die Vorgabe des Senders
    plain = [t for t in tracks if "accessibility" not in t.get("CHARACTERISTICS", "")] or tracks
    plain.sort(key=lambda t: (not _german(t), t.get("DEFAULT") != "YES"))
    return video, urljoin(url, plain[0]["URI"]) if plain else ""


def _hls_subtitle(url: str) -> bytes | None:
    """Deutsche Untertitel (WebVTT) aus einer Master-Playlist zusammensetzen."""
    url, _ = urldefrag(url)
    tracks = [t for t in _media_tracks(_playlist(url), "SUBTITLES") if _german(t) and t.get("FORCED") != "YES"]
    # Untertitel für Gehörlose enthalten den ganzen Dialog, andere evtl. nur fremdsprachige Stellen.
    tracks.sort(key=lambda t: "transcribes-spoken-dialog" not in t.get("CHARACTERISTICS", ""))
    if not tracks:
        return None
    playlist = urljoin(url, tracks[0]["URI"])
    parts = [urljoin(playlist, ln.strip()) for ln in _playlist(playlist).splitlines()
             if ln.strip() and not ln.startswith("#")]
    texts = []
    with _client(20) as c:
        for p in dict.fromkeys(parts):
            r = c.get(p)
            r.raise_for_status()
            texts.append(r.text)
    return "\n\n".join(texts).encode("utf-8") or None


def _lowest_variant(url: str, text: str) -> str:
    """Bei einer HLS-Master-Playlist (``text``) die Variante mit der geringsten Bandbreite wählen."""
    best_bw, best_url = None, url
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith("#EXT-X-STREAM-INF"):
            m = re.search(r"BANDWIDTH=(\d+)", ln)
            nxt = next((x for x in lines[i + 1 :] if x and not x.startswith("#")), None)
            if m and nxt and (best_bw is None or int(m.group(1)) < best_bw):
                best_bw, best_url = int(m.group(1)), urljoin(url, nxt.strip())
    return best_url


def download_video(
    ep: Episode,
    target: Path,
    cancel: threading.Event,
    progress: Callable[[float], None],
    url: str | None = None,
) -> str:
    """Video herunterladen (mit Fortsetzen). Rückgabe: verwendete URL."""
    url = url or choose_video_url(ep)
    log.info("Lade %s → %s", url, target.name)
    if is_hls(url):
        tmp = target.with_suffix(".hls.mp4")
        video, audio = hls_streams(url)
        download_hls(video, tmp, cancel, progress, ep.duration, audio)
        tmp.replace(target)
        return url

    part = target.with_suffix(target.suffix + ".part")
    done = part.stat().st_size if part.exists() else 0
    headers = {"Range": f"bytes={done}-"} if done else {}
    with _client() as c, c.stream("GET", url, headers=headers) as r:
        if r.status_code == 416:  # schon vollständig
            part.replace(target)
            return url
        if r.status_code not in (200, 206):
            raise DownloadError(f"HTTP {r.status_code} beim Laden von {url}")
        if r.status_code == 200 and done:
            log.info("Server unterstützt kein Fortsetzen – starte neu")
            done = 0
        total = done + int(r.headers.get("content-length") or 0)
        mode = "ab" if r.status_code == 206 else "wb"
        with open(part, mode) as fh:
            received = done
            for chunk in r.iter_bytes(CHUNK):
                if cancel.is_set():
                    raise Cancelled()
                fh.write(chunk)
                received += len(chunk)
                if total:
                    progress(received / total)
    if total and part.stat().st_size < total:
        raise DownloadError("Download unvollständig – wird beim nächsten Versuch fortgesetzt")
    part.replace(target)
    return url


def download_subtitle(url: str) -> bytes | None:
    """Untertiteldatei laden (``None`` bei Fehler – Untertitel sind optional)."""
    if not url:
        return None
    try:
        if is_hls(url):
            return _hls_subtitle(url)
        with _client(20) as c:
            r = c.get(url)
            r.raise_for_status()
            return r.content if r.content.strip() else None
    except httpx.HTTPError as e:
        log.warning("Untertitel nicht ladbar (%s): %s", url, e)
        return None
