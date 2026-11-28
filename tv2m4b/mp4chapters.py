"""Kapitel und Kapitelbilder in MP4/M4B-Dateien schreiben und lesen.

Warum ein eigenes Modul?
------------------------
Weder ffmpeg noch mutagen können **Kapitelbilder** schreiben. Apple hat dafür
ein eigenes (inzwischen De-facto-Standard-)Format definiert, das u. a. von
Apples AVFoundation, ffmpeg/ffprobe und darauf aufbauenden Playern (IINA, VLC …)
verstanden wird. Hinweis: Die App Apple Bücher und audiobookshelf zeigen trotzdem
nur das Cover an – das ist eine Einschränkung dieser Apps, nicht der Datei:

* Die Audiospur bekommt eine Track-Referenz ``tref/chap``.
* Diese verweist auf eine **Textspur** (Handler ``text``, QuickTime-Text-
  Samples), deren Samples die Kapitelnamen enthalten. Start und Dauer jedes
  Samples entsprechen Start und Dauer des Kapitels.
* Optional verweist ``tref/chap`` zusätzlich auf eine **Videospur** mit
  JPEG-Standbildern (Sample-Entry ``jpeg``), synchron zur Textspur. Das sind
  die Kapitelbilder.
* Beide Hilfsspuren sind deaktiviert (``tkhd``-Flags = 0), damit Player sie
  nicht als „richtiges“ Video abspielen.

Zusätzlich schreiben wir die **Nero-Kapitelliste** ``moov/udta/chpl``. Die wird
von vielen Nicht-Apple-Playern (und von mutagen) gelesen. ffmpeg/ffprobe – und
damit z. B. audiobookshelf – liest beide Varianten und führt sie zusammen
(gleiche Kapitel-IDs), es entstehen also keine Duplikate.

Vorgehen beim Schreiben
-----------------------
Die Eingabedatei ist die von ``afconvert`` erzeugte M4B-Datei mit genau einer
Audiospur. Wir bauen die Datei komplett neu auf::

    ftyp | moov (neu) | mdat [alte Audiodaten][Kapiteltexte][Kapitelbilder]

``moov`` steht vorne („fast start“). Weil sich dadurch die Position der
Audiodaten verschiebt, werden alle Chunk-Offsets (``stco``/``co64``) der
Audiospur umgerechnet. Die Audiodaten selbst werden unverändert blockweise
kopiert – es gibt also keinerlei Neukodierung und keine hörbaren Effekte.

Die eigentlichen iTunes-Metadaten (Titel, Cover usw.) schreibt danach
``tagging.py`` mit mutagen; mutagen passt die Offsets beim Vergrößern von
``moov`` wiederum korrekt an.
"""

from __future__ import annotations

import io
import shutil
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Iterable

# ---------------------------------------------------------------------------
# Datenklassen
# ---------------------------------------------------------------------------


@dataclass
class Chapter:
    """Ein Kapitel: Startzeit in Sekunden, Titel und optional ein JPEG-Bild."""

    start: float
    title: str
    image: bytes | None = None  # JPEG-Daten (bereits 1000x1000 skaliert)


@dataclass
class Box:
    """Ein MP4-Atom („Box“).

    Container-Boxen haben ``children``, Blatt-Boxen ``data`` (Nutzdaten ohne
    den 8- bzw. 16-Byte-Header).
    """

    type: bytes
    data: bytes = b""
    children: list["Box"] | None = None

    def find(self, typ: bytes) -> "Box | None":
        """Erstes direktes Kind vom Typ ``typ`` (oder ``None``)."""
        for c in self.children or []:
            if c.type == typ:
                return c
        return None

    def find_path(self, *path: bytes) -> "Box | None":
        """Box entlang eines Pfades suchen, z. B. ``find_path(b'mdia', b'hdlr')``."""
        node: Box | None = self
        for p in path:
            if node is None:
                return None
            node = node.find(p)
        return node

    def serialize(self) -> bytes:
        """Box inklusive Header als Bytes erzeugen (rekursiv)."""
        payload = (
            b"".join(c.serialize() for c in self.children)
            if self.children is not None
            else self.data
        )
        return make_box(self.type, payload)


# Boxen, deren Inhalt ausschließlich aus weiteren Boxen besteht. Nur diese
# zerlegen wir rekursiv; alle anderen bleiben als Rohbytes erhalten.
CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl", b"udta", b"edts", b"dinf", b"tref"}

# Zeitbasis der Kapitel-Hilfsspuren (Millisekunden).
CHAPTER_TIMESCALE = 1000

# Markiert QuickTime-Text-Samples als UTF-8 (so macht es auch ffmpeg).
ENCD_UTF8 = struct.pack(">I4sI", 12, b"encd", 0x00000100)


# ---------------------------------------------------------------------------
# Low-Level-Helfer zum Lesen/Schreiben von Boxen
# ---------------------------------------------------------------------------


def make_box(typ: bytes, payload: bytes) -> bytes:
    """Box-Header + Nutzdaten. Wählt bei Bedarf den 64-Bit-„largesize“-Header."""
    size = len(payload) + 8
    if size > 0xFFFFFFFF:
        return struct.pack(">I4sQ", 1, typ, len(payload) + 16) + payload
    return struct.pack(">I4s", size, typ) + payload


def make_full_box(typ: bytes, version: int, flags: int, payload: bytes) -> bytes:
    """„FullBox“: 1 Byte Version + 3 Byte Flags vor den Nutzdaten."""
    return make_box(typ, struct.pack(">I", (version << 24) | flags) + payload)


def parse_boxes(data: bytes) -> list[Box]:
    """Alle Boxen in einem Bytepuffer zerlegen (Container rekursiv)."""
    boxes: list[Box] = []
    pos = 0
    end = len(data)
    while pos + 8 <= end:
        size, typ = struct.unpack(">I4s", data[pos : pos + 8])
        header = 8
        if size == 1:  # 64-Bit-Größe folgt
            size = struct.unpack(">Q", data[pos + 8 : pos + 16])[0]
            header = 16
        elif size == 0:  # Box reicht bis zum Pufferende
            size = end - pos
        if size < header or pos + size > end:
            raise ValueError(f"Defekte MP4-Box {typ!r} bei Offset {pos}")
        payload = data[pos + header : pos + size]
        if typ in CONTAINERS:
            boxes.append(Box(typ, children=parse_boxes(payload)))
        else:
            boxes.append(Box(typ, data=payload))
        pos += size
    return boxes


@dataclass
class TopLevelBox:
    """Position einer Top-Level-Box in der Datei (ohne sie ganz zu laden)."""

    type: bytes
    offset: int  # Beginn des Headers
    header: int  # Headerlänge (8 oder 16)
    size: int  # Gesamtgröße inkl. Header

    @property
    def payload_start(self) -> int:
        return self.offset + self.header

    @property
    def payload_end(self) -> int:
        return self.offset + self.size


def scan_top_level(f: BinaryIO) -> list[TopLevelBox]:
    """Top-Level-Boxen einer Datei auflisten, ohne ``mdat`` zu lesen."""
    f.seek(0, io.SEEK_END)
    file_size = f.tell()
    pos = 0
    result: list[TopLevelBox] = []
    while pos + 8 <= file_size:
        f.seek(pos)
        size, typ = struct.unpack(">I4s", f.read(8))
        header = 8
        if size == 1:
            size = struct.unpack(">Q", f.read(8))[0]
            header = 16
        elif size == 0:
            size = file_size - pos
        if size < header:
            raise ValueError(f"Defekte Top-Level-Box {typ!r} bei Offset {pos}")
        result.append(TopLevelBox(typ, pos, header, size))
        pos += size
    return result


def _read_range(f: BinaryIO, start: int, length: int) -> bytes:
    f.seek(start)
    return f.read(length)


# ---------------------------------------------------------------------------
# Sample-Tabellen lesen (für Audio-Offsets und für den Kapitel-Leser)
# ---------------------------------------------------------------------------


def _full_box_body(box: Box) -> tuple[int, int, bytes]:
    """Version, Flags und Rest einer FullBox."""
    vf = struct.unpack(">I", box.data[:4])[0]
    return vf >> 24, vf & 0xFFFFFF, box.data[4:]


def read_chunk_offsets(stbl: Box) -> tuple[list[int], bool]:
    """Chunk-Offsets aus ``stco`` (32 Bit) oder ``co64`` (64 Bit) lesen."""
    stco = stbl.find(b"stco")
    if stco is not None:
        _, _, body = _full_box_body(stco)
        n = struct.unpack(">I", body[:4])[0]
        return list(struct.unpack(f">{n}I", body[4 : 4 + 4 * n])), False
    co64 = stbl.find(b"co64")
    if co64 is not None:
        _, _, body = _full_box_body(co64)
        n = struct.unpack(">I", body[:4])[0]
        return list(struct.unpack(f">{n}Q", body[4 : 4 + 8 * n])), True
    raise ValueError("Spur ohne stco/co64")


def build_chunk_offset_box(offsets: list[int], use_64bit: bool) -> Box:
    """Neue ``stco``- bzw. ``co64``-Box aus einer Offsetliste erzeugen."""
    if use_64bit:
        body = struct.pack(">II", 0, len(offsets)) + struct.pack(f">{len(offsets)}Q", *offsets)
        return Box(b"co64", data=body)
    body = struct.pack(">II", 0, len(offsets)) + struct.pack(f">{len(offsets)}I", *offsets)
    return Box(b"stco", data=body)


def sample_layout(stbl: Box) -> list[tuple[int, int, int, int]]:
    """Pro Sample (Datei-Offset, Größe, Startzeit, Dauer) in Track-Zeiteinheiten.

    Wertet ``stsz``, ``stsc``, ``stco``/``co64`` und ``stts`` aus. Wird vom
    Kapitel-Leser (Metadaten-Ansicht) verwendet.
    """
    # Samplegrößen
    _, _, body = _full_box_body(stbl.find(b"stsz"))
    fixed, count = struct.unpack(">II", body[:8])
    sizes = [fixed] * count if fixed else list(struct.unpack(f">{count}I", body[8 : 8 + 4 * count]))

    # Sample-zu-Chunk-Zuordnung
    _, _, body = _full_box_body(stbl.find(b"stsc"))
    n = struct.unpack(">I", body[:4])[0]
    stsc = [struct.unpack(">III", body[4 + 12 * i : 16 + 12 * i]) for i in range(n)]
    chunk_offsets, _ = read_chunk_offsets(stbl)

    # Zeiten
    _, _, body = _full_box_body(stbl.find(b"stts"))
    n = struct.unpack(">I", body[:4])[0]
    durations: list[int] = []
    for i in range(n):
        c, d = struct.unpack(">II", body[4 + 8 * i : 12 + 8 * i])
        durations.extend([d] * c)

    result: list[tuple[int, int, int, int]] = []
    sample = 0
    t = 0
    for ci, chunk_off in enumerate(chunk_offsets, start=1):
        # Gültigen stsc-Eintrag für diesen Chunk suchen (letzter mit first_chunk <= ci).
        per_chunk = 0
        for first, spc, _sdi in stsc:
            if first <= ci:
                per_chunk = spc
        off = chunk_off
        for _ in range(per_chunk):
            if sample >= count:
                break
            dur = durations[sample] if sample < len(durations) else 0
            result.append((off, sizes[sample], t, dur))
            off += sizes[sample]
            t += dur
            sample += 1
    return result


def handler_type(trak: Box) -> bytes:
    """Handler-Typ einer Spur (``soun``, ``vide``, ``text`` …)."""
    hdlr = trak.find_path(b"mdia", b"hdlr")
    if hdlr is None:
        return b""
    return hdlr.data[8:12]


def media_timescale(trak: Box) -> int:
    """Zeitbasis aus ``mdhd`` (Einheiten pro Sekunde)."""
    mdhd = trak.find_path(b"mdia", b"mdhd")
    version, _, body = _full_box_body(mdhd)
    return struct.unpack(">I", body[16:20] if version == 1 else body[8:12])[0]


def track_id(trak: Box) -> int:
    """Track-ID aus ``tkhd``."""
    version, _, body = _full_box_body(trak.find(b"tkhd"))
    return struct.unpack(">I", body[16:20] if version == 1 else body[8:12])[0]


def parse_mvhd(mvhd: Box) -> tuple[int, int, int, int]:
    """(Erstellungszeit, Änderungszeit, Zeitbasis, Dauer) aus ``mvhd``."""
    version, _, body = _full_box_body(mvhd)
    if version == 1:
        return struct.unpack(">QQIQ", body[:28])
    return struct.unpack(">IIII", body[:16])


def set_next_track_id(mvhd: Box, next_id: int) -> None:
    """Feld ``next_track_ID`` (letzte 4 Bytes von ``mvhd``) setzen."""
    mvhd.data = mvhd.data[:-4] + struct.pack(">I", next_id)


# ---------------------------------------------------------------------------
# Bausteine der Kapitel-Hilfsspuren
# ---------------------------------------------------------------------------

_IDENTITY_MATRIX = struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)


def _pack_language(lang: str) -> int:
    """ISO-639-2-Sprachcode (z. B. ``deu``) in das 15-Bit-Format von ``mdhd``."""
    lang = (lang or "und").lower()[:3].ljust(3, "d")
    return ((ord(lang[0]) - 0x60) << 10) | ((ord(lang[1]) - 0x60) << 5) | (ord(lang[2]) - 0x60)


def _tkhd(tid: int, ctime: int, mtime: int, duration: int, width: int, height: int) -> bytes:
    """Track-Header (Version 1 = 64-Bit-Zeiten), Flags 0 = deaktivierte Spur."""
    body = struct.pack(">QQIIQ", ctime, mtime, tid, 0, duration)
    body += struct.pack(">II", 0, 0)  # reserviert
    body += struct.pack(">hhhH", 0, 0, 0, 0)  # layer, alternate_group, volume, reserviert
    body += _IDENTITY_MATRIX
    body += struct.pack(">II", width << 16, height << 16)
    return make_full_box(b"tkhd", 1, 0, body)


def _mdhd(ctime: int, mtime: int, timescale: int, duration: int, lang: str) -> bytes:
    body = struct.pack(">QQIQ", ctime, mtime, timescale, duration)
    body += struct.pack(">HH", _pack_language(lang), 0)
    return make_full_box(b"mdhd", 1, 0, body)


def _hdlr(handler: bytes, name: str) -> bytes:
    body = struct.pack(">I4s", 0, handler) + b"\0" * 12 + name.encode("utf-8") + b"\0"
    return make_full_box(b"hdlr", 0, 0, body)


def _dinf() -> bytes:
    """Datenreferenz „die Daten liegen in dieser Datei“ (url-Flag 1)."""
    url = make_full_box(b"url ", 0, 1, b"")
    dref = make_full_box(b"dref", 0, 0, struct.pack(">I", 1) + url)
    return make_box(b"dinf", dref)


def _text_sample_entry() -> bytes:
    """QuickTime-Text-Sample-Description (``text``), wie sie Apple erwartet."""
    body = b"\0" * 6 + struct.pack(">H", 1)  # reserviert + data_reference_index
    body += struct.pack(">Ii", 0, 1)  # displayFlags, textJustification
    body += b"\0" * 6  # Hintergrundfarbe (RGB, je 16 Bit)
    body += b"\0" * 8  # defaultTextBox
    body += b"\0" * 8  # reserviert
    body += struct.pack(">HHBH", 0, 0, 0, 0)  # fontNumber, fontFace, reserviert, reserviert
    body += b"\0" * 6  # Vordergrundfarbe
    body += b"\0"  # leerer Pascal-String (Fontname)
    return make_box(b"text", body)


def _jpeg_sample_entry(width: int, height: int) -> bytes:
    """VisualSampleEntry für JPEG-Standbilder (``jpeg``)."""
    body = b"\0" * 6 + struct.pack(">H", 1)
    body += struct.pack(">HH", 0, 0) + b"\0" * 12
    body += struct.pack(">HH", width, height)
    body += struct.pack(">II", 0x00480000, 0x00480000)  # 72 dpi
    body += struct.pack(">IH", 0, 1)  # reserviert, frame_count
    name = b"Photo - JPEG"
    body += bytes([len(name)]) + name + b"\0" * (31 - len(name))  # compressorname (32 Byte)
    body += struct.pack(">Hh", 0x18, -1)  # depth, pre_defined
    return make_box(b"jpeg", body)


def _stbl(sample_entry: bytes, sizes: list[int], durations: list[int], offsets: list[int], use_64bit: bool) -> bytes:
    """Sample-Tabelle: jedes Sample liegt in einem eigenen Chunk."""
    stsd = make_full_box(b"stsd", 0, 0, struct.pack(">I", 1) + sample_entry)
    stts = make_full_box(
        b"stts", 0, 0, struct.pack(">I", len(durations)) + b"".join(struct.pack(">II", 1, d) for d in durations)
    )
    stsc = make_full_box(b"stsc", 0, 0, struct.pack(">IIII", 1, 1, 1, 1))
    stsz = make_full_box(b"stsz", 0, 0, struct.pack(">II", 0, len(sizes)) + struct.pack(f">{len(sizes)}I", *sizes))
    stco = build_chunk_offset_box(offsets, use_64bit).serialize()
    return make_box(b"stbl", stsd + stts + stsc + stsz + stco)


def _gmhd_text() -> bytes:
    """Base-Media-Header für Textspuren (QuickTime ``gmhd`` mit ``gmin`` + ``text``)."""
    gmin = make_full_box(b"gmin", 0, 0, struct.pack(">HHHHhH", 0x40, 0x8000, 0x8000, 0x8000, 0, 0))
    # 36-Byte-Struktur exakt wie von ffmpeg geschrieben (Matrix-Platzhalter).
    text = make_box(b"text", struct.pack(">H8IH", 1, 0, 0, 0, 1, 0, 0, 0, 0x4000, 0))
    return make_box(b"gmhd", gmin + text)


def _vmhd() -> bytes:
    return make_full_box(b"vmhd", 0, 1, struct.pack(">HHHH", 0, 0, 0, 0))


def _build_trak(
    tid: int,
    handler: bytes,
    name: str,
    media_header: bytes,
    sample_entry: bytes,
    sizes: list[int],
    durations: list[int],
    offsets: list[int],
    use_64bit: bool,
    ctime: int,
    mtime: int,
    movie_timescale: int,
    lang: str,
    width: int,
    height: int,
) -> bytes:
    """Komplette Kapitel-Hilfsspur (``trak``) zusammensetzen."""
    total_media = sum(durations)
    movie_duration = round(total_media * movie_timescale / CHAPTER_TIMESCALE)
    stbl = _stbl(sample_entry, sizes, durations, offsets, use_64bit)
    minf = make_box(b"minf", media_header + _dinf() + stbl)
    mdia = make_box(b"mdia", _mdhd(ctime, mtime, CHAPTER_TIMESCALE, total_media, lang) + _hdlr(handler, name) + minf)
    return make_box(b"trak", _tkhd(tid, ctime, mtime, movie_duration, width, height) + mdia)


def build_chpl(chapters: list[Chapter]) -> Box:
    """Nero-Kapitelliste ``chpl`` (max. 255 Kapitel, Zeiten in 100-ns-Einheiten)."""
    body = struct.pack(">IIB", 0x01000000, 0, min(len(chapters), 255))
    for ch in chapters[:255]:
        title = _truncate_utf8(ch.title, 255)
        body += struct.pack(">QB", int(round(ch.start * 10_000_000)), len(title)) + title
    return Box(b"chpl", data=body)


def _truncate_utf8(text: str, max_bytes: int) -> bytes:
    """Text auf ``max_bytes`` UTF-8-Bytes kürzen, ohne ein Zeichen zu zerschneiden."""
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return raw
    return raw[:max_bytes].decode("utf-8", errors="ignore").encode("utf-8")


def _text_sample(title: str) -> bytes:
    raw = _truncate_utf8(title, 1000)
    return struct.pack(">H", len(raw)) + raw + ENCD_UTF8


# ---------------------------------------------------------------------------
# Öffentliche Funktion: Kapitel schreiben
# ---------------------------------------------------------------------------


def write_chapters(
    src: Path,
    dst: Path,
    chapters: list[Chapter],
    language: str = "deu",
    image_size: tuple[int, int] = (1000, 1000),
) -> None:
    """Kapitel (Text + Bilder + Nero-Liste) in eine M4B-Datei schreiben.

    :param src: Eingabedatei mit genau einer Audiospur (z. B. von afconvert).
    :param dst: Ausgabedatei (darf nicht gleich ``src`` sein).
    :param chapters: Kapitel, aufsteigend nach Startzeit. Das erste Kapitel
        sollte bei 0 beginnen; sonst wird ein Kapitel bei 0 ergänzt.
    :param image_size: Pixelgröße der Kapitelbilder (für die Spur-Header).
    """
    if not chapters:
        raise ValueError("Keine Kapitel übergeben")
    chapters = sorted(chapters, key=lambda c: c.start)
    if chapters[0].start > 0.0005:
        chapters.insert(0, Chapter(0.0, chapters[0].title, chapters[0].image))
    else:
        chapters[0].start = 0.0

    # Fehlende Bilder mit dem vorherigen (bzw. ersten vorhandenen) Bild auffüllen,
    # damit die Bildspur lückenlos ist.
    has_images = any(c.image for c in chapters)
    if has_images:
        first_img = next(c.image for c in chapters if c.image)
        last = first_img
        for c in chapters:
            if c.image:
                last = c.image
            else:
                c.image = last

    with open(src, "rb") as f:
        tops = scan_top_level(f)
        moov_tl = next((t for t in tops if t.type == b"moov"), None)
        ftyp_tl = next((t for t in tops if t.type == b"ftyp"), None)
        mdats = [t for t in tops if t.type == b"mdat"]
        if moov_tl is None or ftyp_tl is None or not mdats:
            raise ValueError("Keine gültige MP4-Datei (ftyp/moov/mdat fehlt)")
        ftyp_bytes = _read_range(f, ftyp_tl.offset, ftyp_tl.size)
        moov = Box(b"moov", children=parse_boxes(_read_range(f, moov_tl.payload_start, moov_tl.size - moov_tl.header)))

    # --- vorhandene Struktur analysieren ------------------------------------
    mvhd = moov.find(b"mvhd")
    ctime, mtime, movie_ts, movie_dur = parse_mvhd(mvhd)
    traks = [c for c in moov.children if c.type == b"trak"]
    audio = next((t for t in traks if handler_type(t) == b"soun"), None)
    if audio is None:
        raise ValueError("Keine Audiospur gefunden")
    # Alte Kapitel-Hilfsspuren (falls die Datei schon bearbeitet wurde) entfernen.
    old_tref = audio.find(b"tref")
    old_chap_ids: set[int] = set()
    if old_tref is not None:
        chap = old_tref.find(b"chap")
        if chap is not None:
            n = len(chap.data) // 4
            old_chap_ids = set(struct.unpack(f">{n}I", chap.data))
        audio.children.remove(old_tref)
    old_chap_traks = [c for c in moov.children if c.type == b"trak" and track_id(c) in old_chap_ids]
    moov.children = [c for c in moov.children if not (c.type == b"trak" and track_id(c) in old_chap_ids)]

    # Nutzdatenlänge je mdat, die übernommen wird. Beim erneuten Schreiben (Kapitel im
    # Metadaten-Dialog bearbeitet) liegen die alten Kapiteltexte/-bilder hinter den
    # Audiodaten. Sie werden abgeschnitten, sonst würde die Datei bei jeder Änderung
    # um die Kapitelbilder wachsen. Nur wenn das eindeutig ist (ein mdat, alle alten
    # Kapitel-Samples hinter dem letzten Audio-Sample) – sonst bleibt alles erhalten.
    mdat_lens = [m.size - m.header for m in mdats]
    if old_chap_traks and len(mdats) == 1:
        audio_samples = sample_layout(audio.find_path(b"mdia", b"minf", b"stbl"))
        audio_end = max((o + n for o, n, _t, _d in audio_samples), default=0)
        chap_offsets = [o for t in old_chap_traks
                        for o, _n, _t, _d in sample_layout(t.find_path(b"mdia", b"minf", b"stbl"))]
        m = mdats[0]
        if chap_offsets and min(chap_offsets) >= audio_end and m.payload_start <= audio_end <= m.payload_end:
            mdat_lens[0] = audio_end - m.payload_start

    total_seconds = movie_dur / movie_ts if movie_ts else 0
    if total_seconds <= 0:
        raise ValueError("Audiodauer unbekannt")
    total_ms = int(round(total_seconds * 1000))

    # Kapitel, die nach dem Ende beginnen würden, verwerfen.
    chapters = [c for c in chapters if c.start * 1000 < total_ms - 1] or chapters[:1]

    # --- Samples der Kapitelspuren vorbereiten ------------------------------
    starts_ms = [int(round(c.start * 1000)) for c in chapters]
    durations = [max(1, b - a) for a, b in zip(starts_ms, starts_ms[1:] + [total_ms])]
    text_samples = [_text_sample(c.title) for c in chapters]
    image_samples = [c.image for c in chapters] if has_images else []

    # --- neue Offsets berechnen ---------------------------------------------
    stbl = audio.find_path(b"mdia", b"minf", b"stbl")
    old_offsets, _ = read_chunk_offsets(stbl)
    mdat_payload_len = sum(mdat_lens)
    extra_len = sum(map(len, text_samples)) + sum(map(len, image_samples))
    total_estimate = len(ftyp_bytes) + moov_tl.size + 1_000_000 + mdat_payload_len + extra_len
    use_64 = total_estimate > 0xFFFFFFF0  # > 4 GB → 64-Bit-Offsets

    existing_ids = [track_id(t) for t in moov.children if t.type == b"trak"]
    text_id = max(existing_ids) + 1
    image_id = text_id + 1

    def build_moov(mdat_payload_start: int) -> bytes:
        """``moov`` für eine gegebene Startposition der mdat-Nutzdaten bauen."""
        # 1) Audio-Offsets abbilden: alte mdat-Bereiche liegen hintereinander.
        new_offsets: list[int] = []
        for off in old_offsets:
            base = mdat_payload_start
            for m, keep in zip(mdats, mdat_lens):
                if m.payload_start <= off < m.payload_start + keep:
                    new_offsets.append(base + (off - m.payload_start))
                    break
                base += keep
            else:
                raise ValueError(f"Chunk-Offset {off} liegt außerhalb von mdat")
        # stco/co64 der Audiospur ersetzen.
        stbl.children = [c for c in stbl.children if c.type not in (b"stco", b"co64")] + [
            build_chunk_offset_box(new_offsets, use_64)
        ]
        # 2) tref/chap an der Audiospur.
        ids = [text_id] + ([image_id] if has_images else [])
        tref = Box(b"tref", children=[Box(b"chap", data=struct.pack(f">{len(ids)}I", *ids))])
        audio.children = [c for c in audio.children if c.type != b"tref"]
        # tref muss direkt nach tkhd stehen (Konvention von Apple/ffmpeg).
        idx = next(i for i, c in enumerate(audio.children) if c.type == b"tkhd") + 1
        audio.children.insert(idx, tref)

        # 3) Positionen der Kapitel-Samples hinter den Audiodaten.
        pos = mdat_payload_start + mdat_payload_len
        text_offsets = []
        for s in text_samples:
            text_offsets.append(pos)
            pos += len(s)
        image_offsets = []
        for s in image_samples:
            image_offsets.append(pos)
            pos += len(s)

        text_trak = _build_trak(
            text_id, b"text", "Chapters", _gmhd_text(), _text_sample_entry(),
            [len(s) for s in text_samples], durations, text_offsets, use_64,
            ctime, mtime, movie_ts, language, 0, 0,
        )
        image_trak = b""
        if has_images:
            image_trak = _build_trak(
                image_id, b"vide", "Chapter Images", _vmhd(), _jpeg_sample_entry(*image_size),
                [len(s) for s in image_samples], durations, image_offsets, use_64,
                ctime, mtime, movie_ts, language, image_size[0], image_size[1],
            )
        set_next_track_id(mvhd, (image_id if has_images else text_id) + 1)

        # 4) udta (mit Nero-Kapitelliste) direkt hinter mvhd platzieren.
        #    Grund: ffmpeg legt für Cover-Bilder aus udta eigene Streams an –
        #    stehen sie vor den Kapitelbild-Spuren, bleibt das Cover „Stream 1“
        #    und wird z. B. von audiobookshelf als Titelbild erkannt.
        udta = moov.find(b"udta") or Box(b"udta", children=[])
        udta.children = [c for c in udta.children if c.type != b"chpl"]
        udta.children.insert(0, build_chpl(chapters))
        others = [c for c in moov.children if c.type not in (b"mvhd", b"udta")]
        parts = [mvhd.serialize(), udta.serialize()] + [c.serialize() for c in others]
        return make_box(b"moov", b"".join(parts) + text_trak + image_trak)

    # Zwei Durchläufe: Die Größe von moov hängt nicht von den Offset-Werten ab,
    # nur von deren Anzahl/Breite. Erst Größe bestimmen, dann final bauen.
    mdat_header = 16 if use_64 else 8
    probe = build_moov(0)
    mdat_payload_start = len(ftyp_bytes) + len(probe) + mdat_header
    moov_bytes = build_moov(mdat_payload_start)
    assert len(moov_bytes) == len(probe)

    mdat_total = mdat_payload_len + extra_len
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        fout.write(ftyp_bytes)
        fout.write(moov_bytes)
        if use_64:
            fout.write(struct.pack(">I4sQ", 1, b"mdat", mdat_total + 16))
        else:
            fout.write(struct.pack(">I4s", mdat_total + 8, b"mdat"))
        for m, keep in zip(mdats, mdat_lens):  # Audiodaten unverändert blockweise kopieren
            fin.seek(m.payload_start)
            _copy_exact(fin, fout, keep)
        for s in text_samples:
            fout.write(s)
        for s in image_samples:
            fout.write(s)


def _copy_exact(fin: BinaryIO, fout: BinaryIO, length: int, block: int = 4 * 1024 * 1024) -> None:
    remaining = length
    while remaining > 0:
        chunk = fin.read(min(block, remaining))
        if not chunk:
            raise IOError("Unerwartetes Dateiende beim Kopieren der Audiodaten")
        fout.write(chunk)
        remaining -= len(chunk)


# ---------------------------------------------------------------------------
# Öffentliche Funktion: Kapitel lesen (für die Metadaten-Ansicht)
# ---------------------------------------------------------------------------


@dataclass
class ChapterInfo:
    """Gelesenes Kapitel inkl. Dauer und ggf. Bild."""

    start: float
    duration: float
    title: str
    image: bytes | None = None


@dataclass
class ChapterReadResult:
    chapters: list[ChapterInfo] = field(default_factory=list)
    source: str = ""  # "quicktime", "nero" oder ""
    has_images: bool = False


def read_chapters(path: Path) -> ChapterReadResult:
    """Kapitel aus einer MP4/M4B-Datei lesen (QuickTime-Kapitelspur bevorzugt)."""
    with open(path, "rb") as f:
        tops = scan_top_level(f)
        moov_tl = next((t for t in tops if t.type == b"moov"), None)
        if moov_tl is None:
            return ChapterReadResult()
        moov = Box(b"moov", children=parse_boxes(_read_range(f, moov_tl.payload_start, moov_tl.size - moov_tl.header)))
        traks = {track_id(t): t for t in moov.children if t.type == b"trak"}
        audio = next((t for t in traks.values() if handler_type(t) == b"soun"), None)
        chap = audio.find_path(b"tref", b"chap") if audio else None
        if chap is not None:
            ids = struct.unpack(f">{len(chap.data) // 4}I", chap.data)
            text_trak = next((traks[i] for i in ids if i in traks and handler_type(traks[i]) == b"text"), None)
            image_trak = next((traks[i] for i in ids if i in traks and handler_type(traks[i]) == b"vide"), None)
            if text_trak is not None:
                ts = media_timescale(text_trak)
                result = ChapterReadResult(source="quicktime")
                for off, size, t, d in sample_layout(text_trak.find_path(b"mdia", b"minf", b"stbl")):
                    raw = _read_range(f, off, size)
                    n = struct.unpack(">H", raw[:2])[0] if len(raw) >= 2 else 0
                    title = raw[2 : 2 + n].decode("utf-8", errors="replace")
                    result.chapters.append(ChapterInfo(t / ts, d / ts, title))
                if image_trak is not None:
                    its = media_timescale(image_trak)
                    imgs = sample_layout(image_trak.find_path(b"mdia", b"minf", b"stbl"))
                    for ch in result.chapters:
                        # Bild, das zum Kapitelstart sichtbar ist.
                        for off, size, t, d in imgs:
                            if t / its <= ch.start + 0.001 < (t + d) / its or (t / its <= ch.start + 0.001 and d == 0):
                                ch.image = _read_range(f, off, size)
                                break
                    result.has_images = any(c.image for c in result.chapters)
                return result
        # Fallback: Nero-Kapitel
        chpl = moov.find_path(b"udta", b"chpl")
        if chpl is not None:
            return ChapterReadResult(chapters=_parse_chpl(chpl.data, _movie_seconds(moov)), source="nero")
    return ChapterReadResult()


def _movie_seconds(moov: Box) -> float:
    _, _, ts, dur = parse_mvhd(moov.find(b"mvhd"))
    return dur / ts if ts else 0.0


def _parse_chpl(data: bytes, total: float) -> list[ChapterInfo]:
    version = data[0]
    pos = 4 + (4 if version else 0)
    n = data[pos]
    pos += 1
    items = []
    for _ in range(n):
        start, ln = struct.unpack(">QB", data[pos : pos + 9])
        pos += 9
        items.append((start / 10_000_000, data[pos : pos + ln].decode("utf-8", errors="replace")))
        pos += ln
    out = []
    for i, (s, t) in enumerate(items):
        end = items[i + 1][0] if i + 1 < len(items) else total
        out.append(ChapterInfo(s, max(0.0, end - s), t))
    return out


def iter_box_tree(path: Path) -> Iterable[tuple[int, bytes, int]]:
    """(Tiefe, Typ, Größe) aller Boxen in ``moov`` – Hilfsfunktion für Tests/Debugging."""
    with open(path, "rb") as f:
        tops = scan_top_level(f)
        for t in tops:
            yield 0, t.type, t.size
            if t.type == b"moov":
                moov = parse_boxes(_read_range(f, t.payload_start, t.size - t.header))
                stack = [(1, b) for b in reversed(moov)]
                while stack:
                    depth, b = stack.pop()
                    yield depth, b.type, len(b.serialize())
                    for c in reversed(b.children or []):
                        stack.append((depth + 1, c))


def copy_file(src: Path, dst: Path) -> None:
    """Kleine Hilfsfunktion (für Tests): Datei kopieren."""
    shutil.copyfile(src, dst)
