"""Eigene Videodateien importieren: finden, benennen, prüfen, gruppieren (seit 0.4.0).

Aus Dateien oder ganzen Ordnern (Filme, Staffeln) entstehen ``Episode``-Objekte, die dieselbe
Pipeline durchlaufen wie Mediathek-Sendungen. Dieses Modul kennt keine Oberfläche; der Dialog
dazu ist ``gui/import_dialog.py``.

Ablauf
------
1. ``scan``     – Videodateien in Dateien/Ordnern finden (natürlich sortiert).
2. ``identify`` – Serie, Staffel, Folge und Titel aus Datei- und Ordnernamen ableiten.
3. ``inspect``  – Datei mit ffprobe prüfen: Dauer, Tonspuren, Untertitel, Bilder, Kennung.
4. ``group``    – je Staffel ein Hörbuch (oder jede Datei einzeln).
5. ``Candidate.to_episode`` – fertige ``Episode`` für die Warteliste.

Grundsätze
----------
* Die Originale werden **nur gelesen**.
* Kopiergeschützte Dateien werden abgelehnt; es wird kein Schutz umgangen.
* Der Pfad der Datei steht nur in der lokalen Warteliste, nie im fertigen Hörbuch. Die Kennung
  (``file_id``) beruht auf dem Inhalt – so wird eine Datei auch nach dem Umbenennen erkannt.
"""

from __future__ import annotations

import codecs
import hashlib
import logging
import os
import re
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import ffmpeg_tools, imaging, series
from .ffmpeg_tools import Track
from .models import Episode

log = logging.getLogger(__name__)

#: Unterstützte Endungen (dekodiert wird mit ffmpeg)
VIDEO_EXTS = {".mp4", ".m4v", ".mkv", ".mov", ".avi", ".ts", ".m2ts", ".mts", ".webm", ".mpg", ".mpeg", ".wmv",
              ".flv", ".ogv", ".3gp", ".vob"}
SUBTITLE_EXTS = (".srt", ".vtt", ".ttml", ".xml")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
#: Untertitel-Codecs mit Text; Bild-Untertitel (PGS, VobSub, DVB) lassen sich nicht lesen
TEXT_SUBTITLES = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text", "ttml"}
#: Vorgabe für „Autor/Quelle“ (Interpret im Hörbuch, Autor in Audiobookshelf)
DEFAULT_AUTHOR = "Eigene Videos"

_BUNDLES = (".app", ".photoslibrary", ".imovielibrary", ".fcpbundle", ".tvlibrary")  # Pakete nie durchsuchen
_GERMAN = {"de", "ger", "deu", "de-de", "de-at", "de-ch"}
_AD = re.compile(r"audiodeskription|h(?:ö|oe)rfassung|h(?:ö|oe)rfilm|audio[ -]?desc|descriptive|\bAD\b", re.I)
_COMMENTARY = re.compile(r"kommentar|commentary", re.I)
_CHUNK = 1024 * 1024


def _nfc(text: str) -> str:
    """macOS liefert Umlaute in Dateinamen teils zerlegt („u“ + Punkte) – vereinheitlichen."""
    return unicodedata.normalize("NFC", text)


def missing_text(path: Path) -> str:
    return (f"Videodatei nicht gefunden: {path}. Ist das Laufwerk angeschlossen? Wurde die Datei verschoben oder "
            "umbenannt, bitte neu importieren.")


# ---------------------------------------------------------------------------
# Finden
# ---------------------------------------------------------------------------

def natural_key(path: Path) -> list:
    """Sortierschlüssel, bei dem „Folge 2“ vor „Folge 10“ steht."""
    parts = re.split(r"(\d+)", _nfc(str(path)).casefold())
    return [(0, int(p), "") if p.isdecimal() else (1, 0, p) for p in parts]


def _is_video(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_EXTS and not path.name.startswith(".")


def scan(paths: list[Path], cancel: threading.Event | None = None) -> list[Path]:
    """Videodateien finden. Ordner werden durchsucht (ohne Verstecktes, Pakete, Verknüpfungen, „sample“)."""
    found: dict[Path, None] = {}
    for p in paths:
        p = Path(p)
        if p.is_file():
            if _is_video(p):
                found[p.resolve()] = None
            continue
        for root, dirs, files in os.walk(p, onerror=lambda e: log.warning("Ordner nicht lesbar: %s", e)):
            if cancel is not None and cancel.is_set():
                return []
            dirs[:] = [d for d in dirs if not d.startswith(".") and not d.lower().endswith(_BUNDLES)
                       and d.lower() not in ("sample", "samples")]
            for name in files:
                f = Path(root) / name
                if _is_video(f) and not f.is_symlink() and not re.search(r"(?:^|[ ._-])sample$", f.stem, re.I):
                    found[f.resolve()] = None
    return sorted(found, key=natural_key)


# ---------------------------------------------------------------------------
# Namen
# ---------------------------------------------------------------------------

_JUNK = re.compile(
    r"\b(?:2160p|1080[pi]|720p|576[pi]|480p|uhd|web[ -]?dl|web[ -]?rip|webhd|blu[ -]?ray|bdrip|brrip|dvdrip|hdtv(?:rip)?|"
    r"x26[45]|h ?26[45]|hevc|xvid|divx|dts|e?ac3|dd5|remux|repack)\b.*$", re.I)
_JUNK_LANG = re.compile(r"(?:[ ._-]+(?:german|deutsch|english|dl|ml|dubbed|proper|uncut|web))+$", re.I)
_SE = re.compile(r"\bS(\d{1,4})[ ._-]*E(\d{1,4})(?:[ ._-]*E\d{1,4})*(?!\d)", re.I)  # auch S01E01E02 (→ 1)
_NXM = re.compile(r"(?<!\d)(\d{1,2})x(\d{2,3})(?!\d)", re.I)
_LEADING = re.compile(r"^(\d{1,3})(?:\s*[.\-–_)]\s*|\s+)(?=\D|$)")
_SEASON_DIR = re.compile(r"^(?P<name>.*?)[ ._\-–(]*\b(?:Staffel|Season|S)[ ._-]*(?P<n>\d{1,4})\)?$", re.I)
#: Ordnernamen, die nichts über den Inhalt sagen
_GENERIC_DIRS = {"", "downloads", "desktop", "schreibtisch", "documents", "dokumente", "movies", "filme", "videos",
                 "video", "serien", "series", "tv shows", "tv", "media", "volumes", "users"}


def clean_name(stem: str) -> str:
    """Dateiname → lesbarer Text: Punkte/Unterstriche als Leerzeichen, technische Zusätze weg."""
    t = _nfc(stem)
    if " " not in t:
        t = re.sub(r"[._]+", " ", t)
    t = t.replace("_", " ")
    cut = _JUNK.sub("", t)
    if cut != t and cut.strip(" -–[("):
        t = _JUNK_LANG.sub("", cut.rstrip(" -–[(."))
    return re.sub(r"\s+", " ", t).strip(" -–.")


def _tidy(text: str) -> str:
    return re.sub(r"\(\s*\)|\[\s*\]", "", text).strip(" -–—_:.,|")


def _dir_name(path: Path) -> str:
    name = clean_name(path.name)
    return "" if name.casefold() in _GENERIC_DIRS or path == Path.home() else name


@dataclass
class Candidate:
    """Eine gefundene Videodatei mit allem, was der Import-Dialog zeigt und ändern kann."""

    path: Path
    series: str = ""  # leer = Einzelvideo (Film)
    season: int | None = None
    number: int | None = None
    title: str = ""  # Folgentitel bzw. Filmtitel (leer = nur Nummer bekannt)
    # aus ``inspect``
    id: str = ""
    duration: float = 0.0
    size: int = 0
    audio_tracks: list[Track] = field(default_factory=list)
    subtitle_tracks: list[Track] = field(default_factory=list)
    audio_track: int = 0
    subtitle_track: int = -1
    subtitle_file: str = ""
    images: list[str] = field(default_factory=list)
    error: str = ""  # nicht verwendbar (Grund)

    @property
    def number_label(self) -> str:
        if self.number is None:
            return ""
        return f"S{self.season}·E{self.number}" if self.season is not None else f"Folge {self.number}"

    @property
    def display_title(self) -> str:
        return self.title or (f"Folge {self.number}" if self.number is not None else clean_name(self.path.stem))

    @property
    def has_subtitles(self) -> bool:
        return bool(self.subtitle_file) or self.subtitle_track >= 0

    def choose_audio(self, index: int) -> None:
        """Tonspur wählen; die Untertitel werden passend zur Sprache neu bestimmt."""
        self.audio_track = index
        lang = next((t.language for t in self.audio_tracks if t.index == index), "")
        self.subtitle_file = find_subtitle(self.path, lang)
        self.subtitle_track = -1 if self.subtitle_file else pick_subtitle_track(self.subtitle_tracks, lang)

    def episode_title(self) -> str:
        """Titel im Format der Warteliste, sodass ``series.parse_number`` die Nummer wiederfindet.

        „Titel (S01/E02)“ bzw. ohne Staffel „Folge 2: Titel“. Folgen ohne eigenen Titel
        bekommen den Seriennamen davor („Serie – Folge 2 (S01/E02)“).
        """
        title = self.display_title
        if not self.title and self.number is not None and self.series:
            title = f"{self.series} – {title}"
        track = next((t for t in self.audio_tracks if t.index == self.audio_track), None)
        if track is not None and is_audio_description(track) and not _AD.search(title):
            title += " (Hörfassung)"
        if self.number is None:
            return title
        found = series.parse_number(title)
        if self.season is not None:
            if found and (found.season, found.episode) == (self.season, self.number):
                return title
            return f"{title} (S{self.season:02d}/E{self.number:02d})"
        return title if found and found.episode == self.number else f"Folge {self.number}: {title}"

    def to_episode(self, author: str = DEFAULT_AUTHOR) -> Episode:
        return Episode(id=self.id, channel=author.strip() or DEFAULT_AUTHOR, topic=self.series,
                       title=self.episode_title(), duration=int(round(self.duration)), size=self.size,
                       local_path=str(self.path), audio_track=self.audio_track, subtitle_track=self.subtitle_track,
                       local_subtitle=self.subtitle_file, local_images=list(self.images))


def _identify_one(path: Path, leading: bool) -> tuple[Candidate, str]:
    """Angaben aus einem Dateinamen; dazu der Text vor der Nummer (für ``identify``)."""
    name = clean_name(path.stem)
    parent = path.parent
    folder_season, folder_series = None, _dir_name(parent)
    m = _SEASON_DIR.match(clean_name(parent.name))
    if m:
        folder_season = int(m.group("n"))
        folder_series = _tidy(m.group("name")) or _dir_name(parent.parent)

    c = Candidate(path, season=folder_season)
    before, after = "", ""
    m = _SE.search(name) or _NXM.search(name)
    lead = _LEADING.match(name) if leading or folder_season is not None else None
    if m:
        c.season, c.number = int(m.group(1)), int(m.group(2))
        before, after = _tidy(name[:m.start()]), _tidy(name[m.end():])
    elif n := series.parse_number(name):
        c.number = n.episode
        c.season = n.season if n.season is not None else folder_season
        spot = next(x for x in (rx.search(name) for rx in series._STRIP) if x)
        before, after = _tidy(name[:spot.start()]), _tidy(series.strip_numbering(name[spot.end():]))
    elif lead:
        c.number, after = int(lead.group(1)), _tidy(name[lead.end():])
    else:
        after = name
    if folder_season is not None:
        c.series = folder_series or before
    elif c.number is not None:
        c.series = before or folder_series
    c.title = after
    # „Serie/Staffel 1/Serie - Titel“: Serienname nicht im Folgentitel wiederholen
    if c.series and c.title.casefold().startswith(c.series.casefold()):
        c.title = _tidy(c.title[len(c.series):])
    return c, before


def identify(paths: list[Path]) -> list[Candidate]:
    """Serie, Staffel, Folge und Titel für alle Dateien bestimmen (Nachbardateien helfen dabei)."""
    by_dir: dict[Path, list[Path]] = {}
    for p in paths:
        by_dir.setdefault(p.parent, []).append(p)
    result: dict[Path, Candidate] = {}
    for files in by_dir.values():
        # „01 Titel“, „02 Titel“ gilt nur als Nummer, wenn (fast) alle Dateien des Ordners so beginnen
        n_lead = sum(bool(_LEADING.match(clean_name(p.stem))) for p in files)
        leading = len(files) >= 2 and n_lead >= max(2, 0.8 * len(files))
        pairs = [_identify_one(p, leading) for p in files]
        # „Titel A (1/3)“, „Titel B (2/3)“: Text vor der Nummer ist der Folgentitel, die Serie der Ordner
        loose = [(c, b) for c, b in pairs if c.number is not None and b and not c.title and c.series == b]
        folder = _dir_name(files[0].parent)
        if len(loose) >= 2 and folder and len({b.casefold() for _, b in loose}) == len(loose):
            for c, b in loose:
                c.series, c.title = folder, b
        for c, _ in pairs:
            result[c.path] = c
    return [result[p] for p in paths]


# ---------------------------------------------------------------------------
# Prüfen
# ---------------------------------------------------------------------------

def file_id(path: Path) -> str:
    """Kennung aus Größe, Anfang und Ende der Datei (schnell auch bei großen Dateien)."""
    size = path.stat().st_size
    h = hashlib.sha1(str(size).encode())
    with path.open("rb") as fh:
        h.update(fh.read(_CHUNK))
        if size > _CHUNK:
            fh.seek(max(_CHUNK, size - _CHUNK))
            h.update(fh.read(_CHUNK))
    return f"local-{h.hexdigest()}"


def is_audio_description(t: Track) -> bool:
    return t.visual_impaired or bool(_AD.search(_nfc(t.title)))


def pick_audio_track(tracks: list[Track]) -> int:
    """Vorgabe: deutsche Hörfassung, dann Deutsch, dann andere Hörfassung, dann die Standardspur."""
    if not tracks:
        return 0

    def score(t: Track):
        german, ad = t.language in _GERMAN, is_audio_description(t)
        commentary = t.comment or bool(_COMMENTARY.search(t.title))
        return not commentary, ad and (german or not t.language), german, ad, t.default, -t.index

    return max(tracks, key=score).index


def _same_language(a: str, b: str) -> bool:
    return a == b or (a in _GERMAN and b in _GERMAN) or bool(a and b and a[:2] == b[:2])


def pick_subtitle_track(tracks: list[Track], language: str = "") -> int:
    """Textspur in der Sprache des Tons (-1 = keine). „Erzwungene“ Spuren enthalten nur Einzelsätze."""
    usable = [t for t in tracks if t.codec in TEXT_SUBTITLES and not t.forced
              and not re.search(r"forced|erzwungen", t.title, re.I)]
    wanted = language or "de"
    for test in (lambda t: _same_language(t.language, wanted), lambda t: not t.language,
                 lambda t: not language):  # Sprache des Tons unbekannt → notfalls irgendeine
        hit = next((t for t in usable if test(t)), None)
        if hit is not None:
            return hit.index
    return -1


def find_subtitle(video: Path, language: str = "") -> str:
    """Untertiteldatei neben dem Video: ``Film.srt`` oder ``Film.de.srt`` (Sprache des Tons bevorzugt)."""
    stem = _nfc(video.stem).casefold()
    best: tuple[int, str] | None = None
    try:
        entries = sorted(video.parent.iterdir(), key=lambda p: p.name)
    except OSError:
        return ""
    for p in entries:
        name = _nfc(p.stem).casefold()
        if p.suffix.lower() not in SUBTITLE_EXTS or p.name.startswith(".") or not p.is_file():
            continue
        if name != stem and not name.startswith(stem + "."):
            continue
        marks = [x for x in name[len(stem):].split(".") if x]
        if "forced" in marks:
            continue
        lang = next((x for x in marks if re.fullmatch(r"[a-z]{2,3}(-[a-z]{2})?", x) and x not in ("sdh", "cc", "hi")),
                    "")
        lang = {"german": "de", "deutsch": "de", "english": "en"}.get(marks[0] if marks else "", lang)
        if lang and language and not _same_language(lang, language):
            continue
        rank = 0 if lang and _same_language(lang, language or "de") else (1 if not lang else 2)
        if best is None or rank < best[0]:
            best = (rank, str(p))
    return best[1] if best else ""


def find_images(video: Path) -> list[str]:
    """Bilder neben dem Video als Cover-Grundlage: eigenes Bild der Datei, dann poster/folder/cover."""
    stem = _nfc(video.stem).casefold()
    dirs = [video.parent]
    if _SEASON_DIR.match(clean_name(video.parent.name)):
        dirs.append(video.parent.parent)  # „Serie/poster.jpg“ gilt auch für „Serie/Staffel 1/…“
    wanted = [stem, f"{stem}-poster", f"{stem}-thumb", "poster", "cover", "folder"]
    hits: list[str] = []
    for d in dirs:
        try:
            images = {_nfc(p.stem).casefold(): p for p in sorted(d.iterdir())
                      if p.suffix.lower() in IMAGE_EXTS and not p.name.startswith(".") and p.is_file()}
        except OSError:
            continue
        hits += [str(images[w]) for w in wanted if w in images]
    return hits[:3]


def inspect(c: Candidate) -> Candidate:
    """Datei prüfen und technische Angaben ergänzen; Probleme stehen danach in ``c.error``."""
    try:
        c.size = c.path.stat().st_size
        info = ffmpeg_tools.probe(c.path)
        c.duration, c.audio_tracks, c.subtitle_tracks = info.duration, info.audio_tracks, info.subtitle_tracks
        if info.protected:
            c.error = "kopiergeschützt (z. B. gekaufter iTunes-Film) – kann nicht verarbeitet werden"
        elif not info.audio_tracks:
            c.error = "keine Tonspur"
        elif info.duration <= 0:
            c.error = "Laufzeit nicht erkennbar – Datei unvollständig?"
        else:
            c.id = file_id(c.path)
            c.choose_audio(pick_audio_track(info.audio_tracks))
            c.images = find_images(c.path)
    except (OSError, ffmpeg_tools.ToolError, ValueError) as e:
        log.warning("Eigenes Video nicht lesbar: %s – %s", c.path, e)
        c.error = "nicht lesbar (beschädigt, unbekanntes Format oder kein Zugriff)"
    return c


def collect(paths: list[Path], report: Callable[[float, str], None] | None = None,
            cancel: threading.Event | None = None) -> list[Candidate]:
    """``scan`` + ``identify`` + ``inspect`` für den Dialog (im Hintergrund aufrufen)."""
    candidates = identify(scan(paths, cancel))
    with ThreadPoolExecutor(max_workers=4) as pool:
        def work(c: Candidate) -> Candidate:
            return c if cancel is not None and cancel.is_set() else inspect(c)

        for n, c in enumerate(pool.map(work, candidates), start=1):
            if report:
                report(n / len(candidates), c.path.name)
    # Dieselbe Datei zweimal (Kopie): nur einmal verwenden – die Kennung wäre identisch
    seen: dict[str, Candidate] = {}
    for c in candidates:
        if c.id and c.id in seen:
            c.error = f"Kopie von „{seen[c.id].path.name}“"
        elif c.id:
            seen[c.id] = c
    return candidates


# ---------------------------------------------------------------------------
# Gruppieren
# ---------------------------------------------------------------------------

def group(candidates: list[Candidate], per_season: bool = True) -> list[tuple[str, list[Candidate]]]:
    """Hörbücher vorschlagen: (Titel, Folgen in Reihenfolge).

    ``per_season=True``: je Serie und Staffel ein Hörbuch, Folgen ohne Nummer am Ende. Videos
    ohne Serie (Filme) bleiben immer einzeln.
    """
    books: dict[tuple, list[Candidate]] = {}
    for n, c in enumerate(candidates):
        key = (c.series.casefold(), c.season) if per_season and c.series else (n,)
        books.setdefault(key, []).append(c)
    out = []
    for items in books.values():
        if len(items) == 1:
            out.append((items[0].episode_title(), items))  # mit Nummer, wie bei Mediathek-Sendungen
            continue
        items.sort(key=lambda c: (c.number is None, c.number or 0))
        first = items[0]
        out.append((f"{first.series} – Staffel {first.season}" if first.season is not None else first.series, items))
    return out


# ---------------------------------------------------------------------------
# Laden (aus der Pipeline)
# ---------------------------------------------------------------------------

def decode_text(data: bytes) -> str:
    """Untertitel-Text dekodieren: UTF-8, UTF-16 (mit Kennung), sonst Windows-/Latin-1 (alte SRT-Dateien)."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def load_subtitle(ep: Episode, work_dir: Path, cancel: threading.Event | None = None) -> bytes | None:
    """Untertitel als UTF-8 (Begleitdatei oder eingebettete Spur); ``None``, wenn es keine gibt.

    Untertitel sind optional: Fehler werden protokolliert, das Hörbuch entsteht trotzdem.
    """
    try:
        if ep.local_subtitle:
            data = Path(ep.local_subtitle).read_bytes()
        elif ep.subtitle_track >= 0:
            tmp = work_dir / "subtitle_tmp.srt"
            if not ffmpeg_tools.extract_subtitle(Path(ep.local_path), ep.subtitle_track, tmp, cancel):
                log.warning("Eingebettete Untertitel nicht lesbar: %s", ep.title)
                return None
            data = tmp.read_bytes()
            tmp.unlink(missing_ok=True)
        else:
            return None
    except OSError as e:
        log.warning("Untertitel von „%s“ nicht lesbar: %s", ep.title, e)
        return None
    text = decode_text(data)
    # Die Datei wird als UTF-8 gespeichert – eine andere Angabe im XML-Kopf wäre dann falsch
    text = re.sub(r"(<\?xml[^>]*?)\s+encoding=[\"'][^\"']*[\"']", r"\1", text, count=1)
    return text.encode("utf-8") if text.strip() else None


def load_images(ep: Episode) -> list[bytes]:
    """Bilder neben dem Video lesen; Unlesbares wird übergangen (dann dient ein Standbild als Cover)."""
    out = []
    for name in ep.local_images:
        try:
            data = Path(name).read_bytes()
            imaging.open_image(data).load()
            out.append(data)
        except Exception as e:  # defektes Bild, fehlende Datei – beides unkritisch
            log.warning("Bild %s nicht verwendbar: %s", name, e)
    return out
