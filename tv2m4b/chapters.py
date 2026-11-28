"""Kapitel berechnen: Raster alle X Minuten, an Satzanfänge/Pausen ausgerichtet, benannt.

Ablauf pro Sendung:

1. **Raster**: Zielzeitpunkte ``X, 2X, 3X …`` Minuten.
2. **Ausrichten** („snapping“): Jeder Zielzeitpunkt wird auf den nächsten
   geeigneten Schnittpunkt innerhalb eines Fensters (±45 s) verschoben:

   * bevorzugt der Beginn eines Untertitels, der einen neuen Satz beginnt
     (vorheriger Untertitel endet mit Satzzeichen oder es gibt eine Lücke),
   * sonst die Mitte einer erkannten Sprechpause (ffmpeg ``silencedetect``),
   * sonst bleibt der Zeitpunkt unverändert.

   Weil Kapitel in M4B nur Markierungen sind, wird das Audio dabei **nicht**
   geschnitten – die Ausrichtung sorgt nur dafür, dass ein Sprung zum Kapitel
   nicht mitten im Wort landet.
3. **Benennen**: erster vollständiger Satz ab Kapitelbeginn (max. 60 Zeichen),
   ohne Untertitel „Kapitel n (mm:ss)“.
"""

from __future__ import annotations

from dataclasses import dataclass

from .subtitles import Cue, sentence_at

SNAP_WINDOW = 45.0  # Sekunden um den Zielzeitpunkt
MIN_CHAPTER = 60.0  # kürzeste erlaubte Kapitellänge
LEAD_IN = 0.3  # Kapitel beginnt kurz vor dem ersten Wort


@dataclass
class Silence:
    start: float
    end: float

    @property
    def middle(self) -> float:
        return (self.start + self.end) / 2


def format_clock(seconds: float) -> str:
    seconds = int(round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def sentence_starts(cues: list[Cue]) -> list[float]:
    """Zeitpunkte, an denen ein neuer Satz beginnt."""
    starts: list[float] = []
    prev: Cue | None = None
    for c in cues:
        if not c.is_speech:
            prev = c
            continue
        # Neuer Satz, wenn der vorherige gesprochene Untertitel mit Satzzeichen
        # endet – oder nach einer langen Pause (> 2 s) mit Großbuchstaben.
        # (Kurze Lücken > 1 s kommen in ZDF-Untertiteln auch mitten im Satz vor.)
        new_sentence = (
            prev is None
            or prev.text.rstrip().endswith((".", "!", "?", "…", '"', "»", "“", ":"))
            or (c.start - prev.end > 2.0 and c.text.lstrip("-–— ")[:1].isupper())
            or (not prev.is_speech and c.start - prev.end > 1.0)
        )
        if new_sentence:
            starts.append(max(0.0, c.start - LEAD_IN))
        prev = c
    return starts


def grid_targets(duration: float, minutes: float) -> list[float]:
    """Rasterzeitpunkte (ohne 0) – das letzte Kapitel muss mindestens MIN_CHAPTER lang sein."""
    step = max(1.0, minutes) * 60
    out = []
    t = step
    while t < duration - MIN_CHAPTER:
        out.append(t)
        t += step
    return out


def snap(target: float, sentence_points: list[float], silences: list[Silence], window: float = SNAP_WINDOW) -> float:
    """Zielzeitpunkt auf den nächsten Satzanfang bzw. die nächste Pause verschieben."""
    best = None
    for p in sentence_points:
        if abs(p - target) <= window and (best is None or abs(p - target) < abs(best - target)):
            best = p
    if best is not None:
        return best
    for s in silences:
        m = s.middle
        if abs(m - target) <= window and (best is None or abs(m - target) < abs(best - target)):
            best = m
    return best if best is not None else target


def compute_chapters(
    duration: float,
    minutes: float,
    cues: list[Cue],
    silences: list[Silence],
) -> list[tuple[float, str]]:
    """Kapitel (Start, Name) für eine einzelne Sendung berechnen.

    Das erste Kapitel beginnt immer bei 0.
    """
    points = sentence_starts(cues)
    starts = [0.0]
    for target in grid_targets(duration, minutes):
        t = snap(target, points, silences)
        # Mindestabstand zum vorherigen Kapitel und zum Ende einhalten.
        if t - starts[-1] >= MIN_CHAPTER and duration - t >= MIN_CHAPTER / 2:
            starts.append(t)
    result: list[tuple[float, str]] = []
    for i, s in enumerate(starts, start=1):
        name = sentence_at(cues, s) if cues else None
        result.append((s, name or f"Kapitel {i} ({format_clock(s)})"))
    return result
