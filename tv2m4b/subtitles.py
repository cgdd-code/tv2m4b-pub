"""Untertitel lesen (TTML/EBU-TT, WebVTT, SRT) und für Kapitelnamen/Transkript aufbereiten.

In den Mediatheken kommen vor allem diese Formate vor:

* **ARD (EBU-TT-D)**: TTML mit ``tt:``-Präfix. Zeiten beginnen oft bei
  ``10:00:00.000`` (Sendezeitcode) – das wird automatisch korrigiert.
* **ZDF**: TTML (``.xml``) bzw. WebVTT.
* **ORF**: TTML mit Sekunden-Zeitangaben (``begin="12.3s"``) und teils
  maskiertem ``&lt;br/&gt;`` im Text.
* **SRF**: TTML mit ``HH:MM:SS.mmm`` bzw. Frame-Angaben.
* **KiKA**: WebVTT mit ``<c.textWhite>``-Tags.
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass


@dataclass
class Cue:
    """Ein Untertitel-Eintrag (Zeiten in Sekunden)."""

    start: float
    end: float
    text: str

    @property
    def is_speech(self) -> bool:
        """Gesprochener Text? (keine Geräusch-/Musikbeschreibung, kein Vorspann-Hinweis)"""
        t = self.text.strip()
        if not t or len(t) < 2:
            return False
        if t[0] in "*♪#(" or t.startswith("[") or t.endswith("*"):
            return False
        low = t.lower()
        if low.startswith(("untertitel", "ut:", "mit untertiteln", "copyright", "©")):
            return False
        return any(ch.isalpha() for ch in t)


# ---------------------------------------------------------------------------
# Zeitformate
# ---------------------------------------------------------------------------

_CLOCK = re.compile(r"^(\d+):(\d{1,2}):(\d{1,2})(?:[.,](\d+))?(?::(\d+))?$")
_OFFSET = re.compile(r"^([\d.]+)(h|m|s|ms|f|t)$")


def parse_ttml_time(value: str, frame_rate: float = 25.0, tick_rate: float = 10_000_000.0) -> float:
    """TTML-Zeitangabe in Sekunden umrechnen (Uhrzeit-, Offset-, Frame- und Tick-Format)."""
    v = value.strip()
    m = _CLOCK.match(v)
    if m:
        h, mi, s, frac, frames = m.groups()
        t = int(h) * 3600 + int(mi) * 60 + int(s)
        if frac:
            t += float("0." + frac)
        if frames:
            t += int(frames) / frame_rate
        return t
    m = _OFFSET.match(v)
    if m:
        num, unit = float(m.group(1)), m.group(2)
        return {
            "h": num * 3600, "m": num * 60, "s": num, "ms": num / 1000,
            "f": num / frame_rate, "t": num / tick_rate,
        }[unit]
    raise ValueError(f"Unbekanntes Zeitformat: {value!r}")


def parse_vtt_time(value: str) -> float:
    parts = value.strip().replace(",", ".").split(":")
    secs = float(parts[-1])
    mins = int(parts[-2]) if len(parts) >= 2 else 0
    hrs = int(parts[-3]) if len(parts) >= 3 else 0
    return hrs * 3600 + mins * 60 + secs


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


def _clean(text: str) -> str:
    text = html.unescape(text)
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)  # restliche Tags (VTT <c.x>, <i> …)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_ttml(data: str) -> list[Cue]:
    """TTML/EBU-TT/DFXP parsen."""
    root = ET.fromstring(data.encode("utf-8") if isinstance(data, str) else data)
    frame_rate = 25.0
    tick_rate = 10_000_000.0
    for k, v in root.attrib.items():
        if _local(k) == "frameRate":
            frame_rate = float(v)
        elif _local(k) == "tickRate":
            tick_rate = float(v)

    cues: list[Cue] = []

    def text_of(el: ET.Element) -> str:
        parts: list[str] = []

        def walk(e: ET.Element):
            if e.text:
                parts.append(e.text)
            for c in e:
                if _local(c.tag) == "br":
                    parts.append(" ")
                else:
                    walk(c)
                if c.tail:
                    parts.append(c.tail)

        walk(el)
        return _clean("".join(parts))

    for el in root.iter():
        if _local(el.tag) != "p":
            continue
        attrs = {_local(k): v for k, v in el.attrib.items()}
        if "begin" not in attrs:
            continue
        try:
            start = parse_ttml_time(attrs["begin"], frame_rate, tick_rate)
            if "end" in attrs:
                end = parse_ttml_time(attrs["end"], frame_rate, tick_rate)
            elif "dur" in attrs:
                end = start + parse_ttml_time(attrs["dur"], frame_rate, tick_rate)
            else:
                end = start + 2
        except ValueError:
            continue
        txt = text_of(el)
        if txt:
            cues.append(Cue(start, end, txt))
    return cues


def parse_vtt_or_srt(data: str) -> list[Cue]:
    """WebVTT oder SRT parsen (beide nutzen ``-->``-Zeilen)."""
    cues: list[Cue] = []
    blocks = re.split(r"\r?\n\s*\r?\n", data.replace("﻿", ""))
    for block in blocks:
        lines = [ln for ln in block.strip().splitlines() if ln.strip()]
        for i, ln in enumerate(lines):
            if "-->" in ln:
                a, b = ln.split("-->", 1)
                try:
                    start = parse_vtt_time(a)
                    end = parse_vtt_time(b.strip().split()[0])
                except (ValueError, IndexError):
                    break
                txt = _clean(" ".join(lines[i + 1 :]))
                if txt:
                    cues.append(Cue(start, end, txt))
                break
    return cues


def parse_subtitles(data: str | bytes, media_duration: float | None = None) -> list[Cue]:
    """Format erkennen, parsen, sortieren und Zeitversatz korrigieren."""
    if isinstance(data, bytes):
        data = data.decode("utf-8", errors="replace")
    head = data.lstrip("﻿ \r\n\t")[:200]
    if head.startswith("WEBVTT") or ("-->" in data[:2000] and "<tt" not in head):
        cues = parse_vtt_or_srt(data)
    else:
        try:
            cues = parse_ttml(data)
        except ET.ParseError:
            cues = parse_vtt_or_srt(data)
    cues.sort(key=lambda c: c.start)
    return fix_offset(cues, media_duration)


def fix_offset(cues: list[Cue], media_duration: float | None) -> list[Cue]:
    """Zeitversatz entfernen (z. B. ARD-Untertitel, die bei 10:00:00 beginnen).

    Liegt der erste Eintrag weiter als eine Stunde vom Beginn entfernt und ist
    (falls bekannt) später als die Sendungsdauer, werden volle Stunden abgezogen.
    """
    if not cues:
        return cues
    first = cues[0].start
    if first < 3600:
        return cues
    if media_duration and first < media_duration:
        return cues
    shift = int(first // 3600) * 3600
    return [Cue(c.start - shift, c.end - shift, c.text) for c in cues]


def transcript(cues: list[Cue]) -> str:
    """Komplettes Transkript (für den Lyrics-Tag ``©lyr``): ein Absatz pro Untertitel, Dubletten entfernt."""
    lines: list[str] = []
    for c in cues:
        if not lines or lines[-1] != c.text:
            lines.append(c.text)
    return "\n".join(lines)


_SENTENCE_END = re.compile(r"[.!?…](?:[\"'»“”)]*)$")


def sentence_at(cues: list[Cue], t: float, max_len: int = 60, look_ahead: float = 90.0) -> str | None:
    """Ersten vollständigen Satz ab Zeitpunkt ``t`` ermitteln (für Kapitelnamen).

    Berücksichtigt werden nur Untertitel, die **ab** ``t`` beginnen – ein
    Untertitel, der kurz vor ``t`` begann, ist das Ende des vorherigen Satzes.
    Beginnt der erste Untertitel mitten im Satz (Kapitelgrenze ließ sich nicht
    auf einen Satzanfang legen), wird zum nächsten Satzanfang innerhalb von
    ``look_ahead`` Sekunden gesprungen. Gesammelt wird bis zum Satzende; das
    Ergebnis wird an einer Wortgrenze auf ``max_len`` Zeichen gekürzt.
    """
    following = [c for c in cues if c.start >= t - 0.1 and c.start <= t + look_ahead]
    speech = [c for c in following if c.is_speech]
    if not speech:
        return None
    # Ersten Satzanfang suchen: Vorgänger (gesprochen, irgendwo davor) endet mit Satzzeichen.
    first_idx = 0
    prev_text = next((c.text for c in reversed(cues) if c.start < speech[0].start and c.is_speech), "")
    for i, c in enumerate(speech):
        before = prev_text if i == 0 else speech[i - 1].text
        if not before or _SENTENCE_END.search(before.rstrip()):
            first_idx = i
            break
    parts: list[str] = []
    for c in speech[first_idx:]:
        text = c.text.lstrip("-–— ").strip()
        parts.append(text)
        if _SENTENCE_END.search(text) or len(" ".join(parts)) > max_len * 2:
            break
    if not parts:
        return None
    sentence = re.sub(r"\s+", " ", " ".join(parts)).strip()
    # Nur den ersten Satz behalten.
    m = re.search(r"^(.+?[.!?…])(\s|$)", sentence)
    if m:
        sentence = m.group(1)
    return shorten(sentence, max_len)


def shorten(text: str, max_len: int) -> str:
    """An Wortgrenze kürzen und „…“ anhängen."""
    text = text.strip()
    if len(text) <= max_len:
        return text
    cut = text[: max_len - 1]
    if " " in cut[max_len // 2 :]:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,;:-–") + "…"
