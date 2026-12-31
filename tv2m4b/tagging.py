"""iTunes-Metadaten der M4B-Datei schreiben und lesen (Bibliothek ``mutagen``).

Belegung der Felder (siehe auch docs/TECHNIK.md):

=========  =====================================================
Atom       Inhalt
=========  =====================================================
©nam       Titel (Einzelsendung) bzw. Gruppenname (Serie)
©alb       Album – je nach Einstellung „Album-Feld“: Titel (Vorgabe),
           Thema oder „Thema: Titel“ (siehe ``album_value``)
©ART/aART  Sender
©wrt       Sender (manche Hörbuch-Player zeigen „Komponist“ als Sprecher)
©day       Sendedatum (YYYY-MM-DD)
©gen       „Hörbuch“
desc       Kurzbeschreibung (≤ 255 Zeichen)
ldes       vollständige Beschreibung
©cmt       Quelle: Sender, Mediathek-URL, Sendedatum, Download-Datum
©lyr       vollständiges Transkript aus den Untertiteln
©grp       Thema (Gruppierung) – maßgebliche Quelle für das Thema
tvnn/tvsh  Sender / Thema (TV-Felder)
stik       2 = Hörbuch
©too       tv2m4b + Version
covr       [Cover mit Text, weitere Webseitenbilder (quadratisch)]
----:com.tv2m4b:*  maschinenlesbare Zusatzinfos (IDs, URLs, Original-Videodaten)
=========  =====================================================
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm

from . import APP_NAME, __version__
from .models import QueueGroup
from .subtitles import shorten

FREEFORM_NS = "----:com.tv2m4b:"


def _ff(value: str) -> list[MP4FreeForm]:
    return [MP4FreeForm(value.encode("utf-8"))]


#: Belegung des Album-Felds ``©alb`` (Einstellung „Album-Feld“, INI-Schlüssel ``album_field``):
#: interner Schlüssel → Anzeigename in den Einstellungen.
ALBUM_MODES = {
    "titel": "Titel (empfohlen)",
    "thema": "Thema / Sendereihe (wie bis Version 0.2.3)",
    "thema_titel": "Thema: Titel",
}


def album_value(mode: str, topic: str, title: str) -> str:
    """Inhalt des Album-Felds ``©alb`` bestimmen.

    Viele Hörbuch-Player (Apple Bücher, audiobookshelf, Smart AudioBook Player …)
    zeigen das Album an erster Stelle. Das Thema der Mediathek ist oft nur eine
    allgemeine Sendereihe („Geschichte - Das 20. Jahrhundert“), deshalb ist die
    Vorgabe der Titel.

    * ``titel``       → der Titel (Einzelsendung) bzw. Serientitel
    * ``thema``       → das Thema; ohne Thema der Titel (bisheriges Verhalten)
    * ``thema_titel`` → „Thema: Titel“; enthält der Titel das Thema schon
      (z. B. „Tatort: Borowski …“ mit Thema „Tatort“) oder fehlt das Thema,
      bleibt es beim Titel – so entsteht nie „Tatort: Tatort: …“.
    """
    topic, title = (topic or "").strip(), (title or "").strip()
    if mode == "thema":
        return topic or title
    if mode == "thema_titel":
        if not topic or topic.casefold() in title.casefold():
            return title
        return f"{topic}: {title}"
    return title or topic  # „titel“ und unbekannte Werte


def write_tags(path: Path, group: QueueGroup, cover_jpegs: list[bytes], transcript: str,
               album_mode: str = "titel") -> None:
    """Alle Metadaten einer fertigen Gruppe in die M4B-Datei schreiben.

    ``album_mode`` bestimmt das Album-Feld (siehe ``album_value``). Das Thema
    steht unabhängig davon immer in ``©grp`` und ``tvsh`` – daraus lesen das
    Cover (ältere Dateien) und „Album-Feld aktualisieren“ im Archiv.
    """
    jobs = group.jobs
    first = jobs[0].episode
    channels = list(dict.fromkeys(j.episode.channel for j in jobs if j.episode.channel))
    channel = ", ".join(channels)
    dates = [j.episode.broadcast_date for j in jobs if j.episode.broadcast_date]
    day = min(dates).date().isoformat() if dates else ""

    if group.is_series:
        from .pipeline import Pipeline

        title = Pipeline.series_title(group)
        long_desc = "\n\n".join(
            f"{i}. {j.episode.clean_title}"
            + (f" ({j.episode.broadcast_date:%d.%m.%Y})" if j.episode.broadcast_date else "")
            + (f"\n{j.episode.description}" if j.episode.description else "")
            for i, j in enumerate(jobs, start=1)
        )
    else:
        title = first.title
        long_desc = first.description

    local = [j.episode.is_local for j in jobs]
    if all(local):  # eigene Videodateien (seit 0.4.0)
        comment_lines = [f"Autor/Quelle: {channel}"] + ([f"Serie: {first.topic}"] if first.topic else [])
        source = "aus eigenen Videodateien" if len(jobs) > 1 else "aus einer eigenen Videodatei"
    else:
        comment_lines = [f"Sender: {channel}", f"Thema: {first.topic}"]
        direct = [j.episode.id.partition(":")[0] in ("ard", "zdf", "3sat", "arte") for j in jobs]
        source = ("aus Daten der Mediatheken" if any(direct) else "aus MediathekViewWeb-Daten") + (" und eigenen Videodateien" if any(local) else "")
    from .series import parse_number

    for j in jobs:
        ep = j.episode
        num = parse_number(ep.title)
        line = (f"[{num.label}] " if num and group.is_series else "") + f"{ep.title}"
        if ep.broadcast_date:
            line += f" – gesendet {ep.broadcast_date:%d.%m.%Y %H:%M}"
        if ep.url_website:
            line += f" – {ep.url_website}"
        comment_lines.append(line)
    comment_lines.append(f"Erstellt am {date.today():%d.%m.%Y} mit {APP_NAME} {__version__} {source}")

    m = MP4(path)
    if m.tags is None:
        m.add_tags()
    t = m.tags
    t["©nam"] = [title]
    t["©alb"] = [album_value(album_mode, first.topic, title)]
    t["©ART"] = [channel]
    t["aART"] = [channel]
    t["©wrt"] = [channel]
    if day:
        t["©day"] = [day]
    t["©gen"] = ["Hörbuch"]
    t["©grp"] = [first.topic]
    t["tvnn"] = [channel]
    t["tvsh"] = [first.topic]
    if long_desc:
        t["desc"] = [shorten(long_desc.replace("\n", " "), 255)]
        t["ldes"] = [long_desc]
    t["©cmt"] = ["\n".join(comment_lines)]
    t["©too"] = [f"{APP_NAME} {__version__}"]
    t["stik"] = [2]
    if transcript:
        t["©lyr"] = [transcript]
    if cover_jpegs:
        t["covr"] = [MP4Cover(img, imageformat=MP4Cover.FORMAT_JPEG) for img in cover_jpegs]

    # Maschinenlesbare Zusatzinfos (u. a. für die Erkennung „schon archiviert“).
    t[FREEFORM_NS + "mvw_ids"] = _ff(",".join(j.episode.id for j in jobs))
    t[FREEFORM_NS + "source_urls"] = _ff("\n".join(j.episode.url_website for j in jobs if j.episode.url_website))
    t[FREEFORM_NS + "video_urls"] = _ff("\n".join(j.video_url_used for j in jobs if j.video_url_used))
    t[FREEFORM_NS + "subtitle_urls"] = _ff("\n".join(j.episode.url_subtitle for j in jobs if j.episode.url_subtitle))
    t[FREEFORM_NS + "original_video"] = _ff(json.dumps([j.video_info for j in jobs], ensure_ascii=False))
    t[FREEFORM_NS + "download_date"] = _ff(date.today().isoformat())
    m.save()


def topic_from_tags(tags) -> str:
    """Thema aus vorhandenen Tags lesen: ``©grp``, dann ``tvsh``.

    Erst wenn beide fehlen (fremde Dateien), dient ``©alb`` als Ersatz – bis
    Version 0.2.3 stand dort immer das Thema. Sind **beide** Felder vorhanden, aber leer
    (eigene Videos ohne Serie), gibt es kein Thema – nicht den Titel dafür nehmen.
    """
    for key in ("©grp", "tvsh", "©alb"):
        values = tags.get(key) if tags is not None else None
        if values and str(values[0]).strip():
            return str(values[0]).strip()
        if key == "tvsh" and tags is not None and "©grp" in tags and "tvsh" in tags:
            return ""
    return ""


def update_album(path: Path, mode: str) -> tuple[str, str]:
    """Album-Feld einer fertigen Datei nach ``mode`` neu setzen (ohne neu zu kodieren).

    Titel aus ``©nam``, Thema über ``topic_from_tags``. Fehlen ``©grp``/``tvsh``,
    werden sie mit dem Thema ergänzt, damit es nach dem Umschreiben von
    ``©alb`` nicht verloren geht. Rückgabe: (alter Wert, neuer Wert); bei
    gleichem Wert wird die Datei nicht angefasst.
    """
    m = MP4(path)
    if m.tags is None:
        m.add_tags()
    t = m.tags
    title = str((t.get("©nam") or [path.stem])[0])
    topic = topic_from_tags(t)
    old = str((t.get("©alb") or [""])[0])
    new = album_value(mode, topic, title)
    missing_topic = topic and not (t.get("©grp") and t.get("tvsh"))
    if new == old and not missing_topic:
        return old, new
    t["©alb"] = [new]
    if missing_topic:
        t.setdefault("©grp", [topic])
        t.setdefault("tvsh", [topic])
    m.save()
    return old, new


# ---------------------------------------------------------------------------
# Lesen (Metadaten-Ansicht, Archiv)
# ---------------------------------------------------------------------------

_LABELS = {
    "©nam": "Titel", "©alb": "Album", "©ART": "Interpret/Sender", "aART": "Album-Interpret",
    "©wrt": "Komponist", "©day": "Datum", "©gen": "Genre", "©grp": "Gruppierung", "desc": "Kurzbeschreibung",
    "ldes": "Beschreibung", "©cmt": "Kommentar", "©too": "Kodiert mit", "stik": "Medienart",
    "tvnn": "TV-Sender", "tvsh": "TV-Sendung (Thema)", "©lyr": "Transkript",
}

#: Freiform-Felder mit lesbarem Inhalt → deutsche Bezeichnung
_FREEFORM_LABELS = {
    "source_urls": "Mediathek-Seite",
    "video_urls": "Video-Quelle",
    "subtitle_urls": "Untertitel-Quelle",
    "download_date": "Erstellt am",
}

#: Felder, die in der Metadaten-Ansicht nicht erscheinen (Binärdaten bzw. nur maschinenlesbar).
#: Die Cover-Felder werden stattdessen in einer Zusammenfassungszeile beschrieben.
_COVER_KEYS = ("cover_variants", "cover_sources", "collage_sources", "cover_content", "cover_style", "cover_styles")
_HIDDEN = {FREEFORM_NS + k for k in _COVER_KEYS} | {
    FREEFORM_NS + "mvw_ids", FREEFORM_NS + "cover_cache_id", "----:com.apple.iTunes:iTunSMPB",
    FREEFORM_NS + "chapter_captions"}  # Bildtexte (JSON) – lesbar im Reiter „Kapitel“

#: Höchstlängen beim Einlesen (schützt die Oberfläche vor riesigen Werten)
MAX_TEXT = 20_000
MAX_TRANSCRIPT = 500_000


@dataclass
class FileMetadata:
    tags: list[tuple[str, str]] = field(default_factory=list)  # (Bezeichnung, vollständiger Wert)
    covers: list[bytes] = field(default_factory=list)
    duration: float = 0.0
    bitrate: int = 0
    codec: str = ""
    channels: int = 0
    sample_rate: int = 0
    mvw_ids: list[str] = field(default_factory=list)
    transcript: str = ""


def _cap(text: str, limit: int = MAX_TEXT) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n… (gekürzt, insgesamt {len(text):,} Zeichen)".replace(",", ".")


def _looks_binary(raw: bytes) -> bool:
    """Binärdaten? (Bilder, Steuerzeichen) – solche Felder werden nie als Text angezeigt."""
    if raw[:3] == b"\xff\xd8\xff" or raw[:8] == b"\x89PNG\r\n\x1a\n":
        return True
    sample = raw[:2000]
    bad = sum(1 for b in sample if b < 9 or 13 < b < 32)
    return bad > len(sample) * 0.02


def _freeform_text(values) -> str | None:
    """Freiform-Werte als Text – ``None`` bei Binärdaten (ohne die Bytes erst zu dekodieren)."""
    from mutagen.mp4 import AtomDataType

    parts = []
    for v in values:
        if getattr(v, "dataformat", AtomDataType.UTF8) not in (AtomDataType.UTF8, AtomDataType.UTF16):
            return None
        raw = bytes(v)
        if _looks_binary(raw):
            return None
        parts.append(raw[: MAX_TEXT * 4].decode("utf-8", "replace"))
    return "\n".join(parts)


def _size(n: int) -> str:
    return f"{n / 1_000_000:.1f} MB".replace(".", ",") if n >= 100_000 else f"{n / 1000:.0f} KB"


def _cover_summary(tags) -> str | None:
    """Eine Zeile statt der Cover-Felder: Anzahl Bilder und Größe."""
    count = {k: len(tags.get(FREEFORM_NS + k, [])) for k in ("cover_variants", "cover_sources", "collage_sources")}
    total = sum(len(bytes(v)) for k in _COVER_KEYS for v in tags.get(FREEFORM_NS + k, []))
    if not total:
        return None
    if count["cover_sources"] or count["cover_variants"]:  # Dateien früherer Versionen mit eingebetteten Bildern
        return (f"{count['cover_variants']} Vorschläge, {count['cover_sources']} Ausgangsbilder, "
                f"{count['collage_sources']} Collagebilder in der Datei ({_size(total)})")
    try:
        n = len(json.loads(bytes(tags[FREEFORM_NS + "cover_styles"][0]).decode("utf-8")))
    except (KeyError, ValueError, IndexError):
        n = 0
    local = " · Bilder lokal gespeichert" if FREEFORM_NS + "cover_cache_id" in tags else ""
    return f"Texte und {n} Vorschläge in der Datei ({_size(total)}){local}"


def _original_video(text: str) -> str:
    """JSON mit ffprobe-Daten → eine lesbare Zeile pro Folge."""
    try:
        items = json.loads(text)
    except ValueError:
        return _cap(text, 500)
    codecs = {"h264": "H.264", "hevc": "H.265", "aac": "AAC", "mp3": "MP3", "ac3": "AC-3", "vp9": "VP9"}
    lines = []
    for i, v in enumerate(items if isinstance(items, list) else [items], start=1):
        if not isinstance(v, dict):
            continue
        dur = int(v.get("duration") or 0)
        parts = []
        if v.get("width"):
            parts.append(f"{v['width']}×{v.get('height', 0)}")
        cod = "/".join(codecs.get(c, c.upper()) for c in (v.get("video_codec"), v.get("audio_codec")) if c)
        if cod:
            parts.append(cod)
        if dur:
            parts.append(f"{dur // 60}:{dur % 60:02d} min")
        if v.get("size"):
            parts.append(_size(int(v["size"])))
        prefix = f"Folge {i}: " if len(items) > 1 else ""
        lines.append(prefix + ", ".join(parts))
    return "\n".join(lines)


def read_metadata(path: Path) -> FileMetadata:
    """Metadaten für die Anzeige lesen – ohne Binärdaten, lange Werte begrenzt."""
    m = MP4(path)
    md = FileMetadata()
    info = m.info
    md.duration = float(getattr(info, "length", 0) or 0)
    md.bitrate = int(getattr(info, "bitrate", 0) or 0)
    md.codec = str(getattr(info, "codec_description", "") or getattr(info, "codec", ""))
    md.channels = int(getattr(info, "channels", 0) or 0)
    md.sample_rate = int(getattr(info, "sample_rate", 0) or 0)
    tags = m.tags or {}
    for key, value in tags.items():
        if key == "covr":
            md.covers = [bytes(c) for c in value]
            continue
        if key == FREEFORM_NS + "mvw_ids":
            md.mvw_ids = [x for x in bytes(value[0]).decode("utf-8", "replace").split(",") if x]
        if key in _HIDDEN:
            continue
        if key.startswith("----"):
            name = key.rsplit(":", 1)[-1]
            text = _freeform_text(value)
            if text is None:  # Binärdaten → nicht anzeigen
                continue
            if name == "original_video":
                md.tags.append(("Original-Video", _original_video(text)))
            else:
                md.tags.append((_FREEFORM_LABELS.get(name, name), _cap(text)))
            continue
        if key == "©lyr":
            md.transcript = _cap("\n".join(str(v) for v in value), MAX_TRANSCRIPT)
            md.tags.append(("Transkript", f"{len(md.transcript):,} Zeichen – siehe Reiter „Transkript“".replace(",", ".")))
            continue
        label = _LABELS.get(key, key)
        if key == "stik":
            text = {1: "Musik", 2: "Hörbuch", 6: "Musikvideo", 10: "TV-Sendung"}.get(value[0], str(value[0]))
        else:
            text = "; ".join(str(v) for v in value)
        md.tags.append((label, _cap(text)))
    summary = _cover_summary(tags)
    if summary:
        md.tags.append(("Cover-Daten für den Editor", summary))
    return md


def read_known_keys(path: Path) -> list[str]:
    """Kennungen für „✓ schon archiviert“: IDs der Sendungen und Kennungen aus ihren Mediathek-Adressen.

    Über die Adresse (``providers.web_key``) werden Hörbücher auch dann erkannt, wenn sie mit der
    anderen Suche gefunden wurden – MediathekViewWeb vergibt eigene IDs.
    """
    from .providers import web_key

    try:
        v = (MP4(path).tags or {}).get(FREEFORM_NS + "source_urls")
        urls = bytes(v[0]).decode("utf-8").split("\n") if v else []
    except Exception:
        urls = []
    return read_mvw_ids(path) + [k for k in map(web_key, urls) if k]


def read_mvw_ids(path: Path) -> list[str]:
    """Nur die IDs der Sendungen lesen (MediathekViewWeb, Sender wie „zdf:…“ oder eigene Videos)."""
    try:
        m = MP4(path)
        v = (m.tags or {}).get(FREEFORM_NS + "mvw_ids")
        return bytes(v[0]).decode("utf-8").split(",") if v else []
    except Exception:
        return []
