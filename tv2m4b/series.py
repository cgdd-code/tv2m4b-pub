"""Serienerkennung: Folgennummern aus Titeln lesen, Serien gruppieren, Reihenfolge vorschlagen.

Folgennummern
-------------
``parse_number`` erkennt u. a.::

    S01E02 · S1 E2 · S01.E02 · (S2026/E11)        → Staffel + Folge
    Staffel 1, Folge 2 · Staffel 1 Episode 2       → Staffel + Folge
    (2/6) · Folge 2 von 6 · Teil 2/3                → Folge + Gesamtzahl
    Folge 2 · Teil 2 · Episode 2 · Ep. 2 · 2. Teil  → Folge
    Teil II · Folge IV                              → römische Zahl
    Zweiter Teil · Teil zwei                        → Zahlwort
    Herzschmerzen (2) (S18/E08)                     → Staffel + Folge + Teil

Der **Teil** (seit 0.5.0) zählt nur zusammen mit Staffel und Folge: Sender zerlegen lange
Folgen in zwei Hälften, die beide dieselbe Folgennummer tragen.

Gruppierung (``analyze``)
-------------------------
Kandidaten für eine Serie haben **dasselbe Thema** (MediathekView-Feld
„topic“). Damit z. B. einzelne Tatort-Filme (gleiches Thema, keine Nummern,
verschiedene Titel) *nicht* zu einem Hörbuch werden, gilt zusätzlich:

* mindestens zwei Sendungen tragen eine Folgennummer, **oder**
* die Titel ohne Nummern sind sehr ähnlich (z. B. „Der Fall – Teil 1/2/3“).

Sendungen ohne Nummer kommen nur dazu, wenn ihr Titel einer nummerierten
Folge ähnelt; sie werden nach Sendedatum hinten angestellt und mit „?“
markiert. Staffeln werden auf Wunsch getrennt (je Staffel ein Hörbuch).
Doppelte Folgennummern (z. B. Normalfassung + Hörfassung) → Warnung, die
Hörfassung wird bevorzugt, die andere bleibt einzeln stehen. Die Teile einer
Folge sind keine Doppelten; gibt es sie alle und zusätzlich die Folge am Stück
(„… - Bergkino“), werden die Teile verwendet.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from .models import Episode, _VARIANT_PATTERN

# ---------------------------------------------------------------------------
# Folgennummern
# ---------------------------------------------------------------------------

_WORDS = {
    "erste": 1, "zweite": 2, "dritte": 3, "vierte": 4, "fünfte": 5, "fuenfte": 5, "sechste": 6,
    "siebte": 7, "siebente": 7, "achte": 8, "neunte": 9, "zehnte": 10, "elfte": 11, "zwölfte": 12,
}
_CARDINALS = {
    "eins": 1, "zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "fuenf": 5, "sechs": 6, "sieben": 7,
    "acht": 8, "neun": 9, "zehn": 10, "elf": 11, "zwölf": 12,
}
_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
_KIND = r"(?:Folge|Teil|Episode|Ep\.?|Kapitel)"

# Reihenfolge = Priorität (spezifische Muster zuerst)
_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("se", re.compile(r"\bS(?:taffel)?\s*(\d{1,4})\s*[/.\-,]?\s*E(?:pisode)?\s*(\d{1,3})\b", re.I)),
    ("se", re.compile(r"\bStaffel\s*(\d{1,4})\s*[,:\-–]?\s*" + _KIND + r"\s*(\d{1,3})\b", re.I)),
    ("et", re.compile(r"\(\s*(\d{1,3})\s*/\s*(\d{1,3})\s*\)")),
    ("et", re.compile(_KIND + r"\s*(\d{1,3})\s*(?:/|von|of)\s*(\d{1,3})\b", re.I)),
    ("e", re.compile(_KIND + r"\s*(\d{1,3})\b", re.I)),
    ("e", re.compile(r"\b(\d{1,3})\.\s*" + _KIND, re.I)),
    ("roman", re.compile(_KIND + r"\s+([IVXLC]{1,6})\b")),
    ("word", re.compile(r"\b(" + "|".join(_WORDS) + r")r?\s+" + _KIND, re.I)),
    ("card", re.compile(_KIND + r"\s+(" + "|".join(_CARDINALS) + r")\b", re.I)),
]


#: „(1)“ oder „(Teil 1)“ im Titel – nur neben Staffel und Folge als Teil einer Folge gedeutet
_PART = re.compile(r"\(\s*(?:Teil\s*)?([1-9])\s*\)", re.I)


@dataclass(frozen=True)
class EpisodeNumber:
    """Erkannte Nummerierung einer Folge."""

    episode: int
    season: int | None = None
    total: int | None = None
    part: int | None = None  # Teil einer zerlegten Folge („Herzschmerzen (2) (S18/E08)“)

    @property
    def label(self) -> str:
        """Kurzform für Anzeige und Kapitelnamen, z. B. ``S1·E2``, ``Folge 2/6``."""
        if self.season is not None:
            return f"S{self.season}·E{self.episode}" + (f" ({self.part})" if self.part else "")
        if self.total:
            return f"Folge {self.episode}/{self.total}"
        return f"Folge {self.episode}"


def _roman(s: str) -> int | None:
    total, prev = 0, 0
    for ch in reversed(s.upper()):
        v = _ROMAN.get(ch)
        if v is None:
            return None
        total = total - v if v < prev else total + v
        prev = max(prev, v)
    return total or None


def parse_number(text: str) -> EpisodeNumber | None:
    """Folgennummer aus einem Titel lesen (``None``, wenn keine erkennbar)."""
    for kind, rx in _PATTERNS:
        m = rx.search(text)
        if not m:
            continue
        if kind == "se":
            part = _PART.search(text)
            return EpisodeNumber(episode=int(m.group(2)), season=int(m.group(1)),
                                 part=int(part.group(1)) if part else None)
        if kind == "et":
            ep, tot = int(m.group(1)), int(m.group(2))
            if 0 < ep <= tot:
                return EpisodeNumber(episode=ep, total=tot)
            continue
        if kind == "e":
            n = int(m.group(1))
            if 0 < n < 1000:
                return EpisodeNumber(episode=n)
            continue
        if kind == "roman":
            n = _roman(m.group(1))
            if n:
                return EpisodeNumber(episode=n)
            continue
        if kind == "word":
            return EpisodeNumber(episode=_WORDS[m.group(1).lower()])
        if kind == "card":
            return EpisodeNumber(episode=_CARDINALS[m.group(1).lower()])
    return None


_STRIP = [rx for _, rx in _PATTERNS]


def strip_numbering(title: str) -> str:
    """Titel ohne Folgennummer und Fassungszusätze (für Ähnlichkeitsvergleich und Kapitelnamen)."""
    t = title
    for rx in _STRIP:
        t = rx.sub(" ", t)
    if (n := parse_number(title)) and n.part:  # der Teil steht schon in der Nummer
        t = _PART.sub(" ", t)
    t = _VARIANT_PATTERN.sub(" ", t)
    t = re.sub(r"\(\s*\)", " ", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip(" -–—:|,.")


def _stem(ep: Episode) -> str:
    return strip_numbering(ep.clean_title).lower()


def similar(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


# ---------------------------------------------------------------------------
# Analyse
# ---------------------------------------------------------------------------

SIMILARITY = 0.72  # ab hier gelten Titel (ohne Nummer) als „gleiche Reihe“


@dataclass
class SeriesItem:
    job_id: str
    episode: Episode
    number: EpisodeNumber | None


@dataclass
class SeriesProposal:
    """Vorschlag: diese Sendungen in dieser Reihenfolge zu einem Hörbuch machen."""

    title: str
    topic: str
    season: int | None
    items: list[SeriesItem]  # in vorgeschlagener Reihenfolge
    duplicates: list[SeriesItem] = field(default_factory=list)  # bleiben einzeln stehen
    missing: list[int] = field(default_factory=list)  # fehlende Folgennummern
    warnings: list[str] = field(default_factory=list)

    @property
    def job_ids(self) -> list[str]:
        return [i.job_id for i in self.items]


def _sort_key(item: SeriesItem):
    n = item.number
    return (n is None, (n.season or 0) if n else 0, n.episode if n else 0, (n.part or 0) if n else 0,
            item.episode.timestamp)


def analyze(candidates: list[tuple[str, Episode]], split_seasons: bool = True) -> list[SeriesProposal]:
    """Serienvorschläge für (job_id, Episode)-Paare berechnen.

    :param candidates: Sendungen, die (um)gruppiert werden dürfen
    :param split_seasons: True = je Staffel ein Hörbuch
    """
    by_topic: dict[str, list[SeriesItem]] = {}
    for jid, ep in candidates:
        key = (ep.topic or strip_numbering(ep.clean_title)).strip().lower()
        by_topic.setdefault(key, []).append(SeriesItem(jid, ep, parse_number(ep.title)))

    proposals: list[SeriesProposal] = []
    for items in by_topic.values():
        if len(items) < 2:
            continue
        numbered = [i for i in items if i.number]
        unnumbered = [i for i in items if not i.number]
        if len(numbered) >= 2:
            ref_stems = [_stem(i.episode) for i in numbered]
            # Unnummerierte nur bei Titelähnlichkeit mit einer nummerierten Folge
            extra = [i for i in unnumbered if any(similar(_stem(i.episode), s) >= SIMILARITY for s in ref_stems)]
            members = numbered + extra
        else:
            # Keine/kaum Nummern: nur sehr ähnliche Titel bilden eine Reihe (größte Ähnlichkeitsgruppe)
            members = _similar_cluster(items)
            if len(members) < 2:
                continue

        # Staffeln trennen
        buckets: dict[int | None, list[SeriesItem]] = {}
        for i in members:
            season = i.number.season if (split_seasons and i.number) else None
            buckets.setdefault(season, []).append(i)
        if split_seasons and None in buckets and len(buckets) > 1:
            # Folgen ohne Staffelangabe der (einzigen bzw. ersten) Staffel zuordnen
            first = min(k for k in buckets if k is not None)
            buckets[first].extend(buckets.pop(None))
        for season, group in sorted(buckets.items(), key=lambda kv: (kv[0] is None, kv[0] or 0)):
            if len(group) < 2:
                continue
            proposals.append(_build(group, season))
    return proposals


def one_book(episodes: list[Episode]) -> tuple[str, list[Episode], list[Episode]]:
    """Ausgewählte Sendungen zu **einem** Hörbuch ordnen: (Titel, Folgen in Reihenfolge, ausgelassene Doppelte)."""
    cands = [(e.id, e) for e in episodes]
    for split in (True, False):  # eine Staffel → „… – Staffel 18“; mehrere → nur der Serienname
        found = analyze(cands, split_seasons=split)
        if len(found) == 1 and len(found[0].items) + len(found[0].duplicates) == len(episodes):
            p = found[0]
            return p.title, [i.episode for i in p.items], [i.episode for i in p.duplicates]
    # Keine erkennbare Serie: alles übernehmen, nach Nummer bzw. Sendedatum
    items = sorted((SeriesItem(e.id, e, parse_number(e.title)) for e in episodes), key=_sort_key)
    return series_name([i.episode for i in items]), [i.episode for i in items], []


def _similar_cluster(items: list[SeriesItem]) -> list[SeriesItem]:
    """Größte Gruppe paarweise ähnlicher Titel."""
    best: list[SeriesItem] = []
    for i in items:
        s = _stem(i.episode)
        cluster = [j for j in items if similar(s, _stem(j.episode)) >= SIMILARITY]
        if len(cluster) > len(best):
            best = cluster
    return best


def _build(group: list[SeriesItem], season: int | None) -> SeriesProposal:
    # Nur bei mehreren Staffeln in einem Hörbuch gehört die Staffel zur Nummer (S1·E1 ≠ S2·E1); sonst
    # sollen „Folge 2“ und „S1·E2“ als dieselbe Folge gelten.
    several = len({i.number.season for i in group if i.number and i.number.season is not None}) > 1
    group = sorted(group, key=lambda i: _sort_key(i) if several else _sort_key(i)[:1] + _sort_key(i)[2:])
    # Doppelte Nummern: Hörfassung bevorzugen, Rest als Duplikat ausweisen.
    kept: list[SeriesItem] = []
    dups: list[SeriesItem] = []
    warnings: list[str] = []
    # (Staffel, Folge) → Teil (0 = am Stück) → Fassungen
    by_num: dict[tuple[int, int], dict[int, list[SeriesItem]]] = {}
    for i in group:
        if i.number:
            key = ((i.number.season or 0) if several else 0, i.number.episode)
            by_num.setdefault(key, {}).setdefault(i.number.part or 0, []).append(i)
    chosen: set[str] = set()
    for (s, e), parts in sorted(by_num.items()):
        n = f"S{s}·E{e}" if several else str(e)
        halves = sorted(p for p in parts if p)
        # Lückenlose Teile ab 1 (mindestens zwei) ersetzen die Folge am Stück, sonst umgekehrt.
        complete = len(halves) >= 2 and halves == list(range(1, len(halves) + 1))
        use = halves if complete or 0 not in parts else [0]
        if halves and not complete and 0 not in parts:
            have = ", ".join(map(str, halves))
            warnings.append(f"Folge {n} ist geteilt, vorhanden ist nur Teil {have}.")
        for p in use:
            v = parts[p]
            chosen.add(max(v, key=lambda x: (x.episode.is_audio_description, x.episode.timestamp)).job_id)
            if len(v) > 1:
                name = f"Folge {n}" + (f", Teil {p}," if p else "")
                warnings.append(f"{name} ist {len(v)}-mal vorhanden – verwendet wird "
                                f"{'die Hörfassung' if any(x.episode.is_audio_description for x in v) else 'die neueste Fassung'}.")
        if len(parts) > len(use):
            warnings.append(f"Folge {n} gibt es am Stück und in Teilen – verwendet "
                            f"{'werden die Teile' if use != [0] else 'wird die Folge am Stück'}.")
    for i in group:
        (kept if not i.number or i.job_id in chosen else dups).append(i)
    # Lücken: nur *zwischen* vorhandenen Folgen – bei bekannter Gesamtzahl („2/6“)
    # zusätzlich von 1 bis zum Ende. (Ohne Gesamtzahl wäre „Folge 1–9 fehlt“ bei
    # bewusst ausgewählten Einzelfolgen, z. B. ZDF-Jahresstaffeln, nur Rauschen.)
    nums = sorted(e for _, e in by_num)
    totals = [i.number.total for i in kept if i.number and i.number.total]
    if not nums or several:  # Lücken nur innerhalb einer Staffel sinnvoll
        missing = []
    elif totals:
        missing = [n for n in range(1, max(totals) + 1) if n not in nums]
    else:
        missing = [n for n in range(nums[0], nums[-1] + 1) if n not in nums]
    if missing:
        warnings.append("Es fehlen Folge(n) " + ", ".join(map(str, missing))
                        + (f" von {max(totals)}." if totals else " (zwischen den vorhandenen)."))
    if any(i.number is None for i in kept):
        warnings.append("Folgen ohne erkennbare Nummer (?) stehen nach Sendedatum am Ende.")
    topic = kept[0].episode.topic or strip_numbering(kept[0].episode.clean_title)
    name = series_name([i.episode for i in kept])
    title = f"{name} – Staffel {season}" if season is not None else name
    return SeriesProposal(title=title, topic=topic, season=season, items=kept, duplicates=dups,
                          missing=missing, warnings=warnings)


def series_name(episodes: list[Episode]) -> str:
    """Seriennamen aus den Folgentiteln ableiten – nicht aus der MediathekView-Rubrik.

    Viele Sender ordnen Mehrteiler einer allgemeinen Rubrik zu (z. B. „Doku &
    Reportage“), der eigentliche Name steht in den Titeln: „Pornokönig – Aufstieg
    und Fall des Ron Jeremy. Folge 1/2“. Vorgehen:

    1. Folgentitel ohne Nummern/Fassungszusätze vergleichen.
    2. Alle gleich → dieser Titel.
    3. Sonst gemeinsamer Anfang (an Wortgrenze, mind. 8 Zeichen).
    4. Sonst die Rubrik (``topic``) bzw. der erste Titel.
    """
    if not episodes:
        return ""
    stems = [strip_numbering(e.clean_title) for e in episodes]
    stems = [s for s in stems if s]
    topic = episodes[0].topic.strip()
    if not stems:
        return topic or episodes[0].title
    if all(s.casefold() == stems[0].casefold() for s in stems):
        return stems[0]
    import os

    common = os.path.commonprefix([s.casefold() for s in stems])
    if len(common) < len(stems[0]) and not stems[0][len(common):len(common) + 1].isspace():
        common = common[: common.rfind(" ")] if " " in common else ""  # nur ganze Wörter
    name = stems[0][: len(common)].strip(" -–—:|,.")
    if len(name) >= 8:
        return name
    return topic or stems[0]


def is_generic_title(title: str, episodes: list[Episode]) -> bool:
    """True, wenn ``title`` nur die Rubrik wiederholt (z. B. „Doku & Reportage“)."""
    topic = (episodes[0].topic if episodes else "").strip().casefold()
    t = re.sub(r"\s*[–—-]\s*Staffel\s+\d+\s*$", "", title.strip()).casefold()
    return not t or t == topic


def chapter_title(ep: Episode) -> str:
    """Titel für das erste Kapitel einer Folge in einer Serie: ``S1·E2 – Titel``."""
    n = parse_number(ep.title)
    base = strip_numbering(ep.clean_title)
    if n and not base:  # Folge ohne eigenen Titel (eigene Videos): nur die Nummer
        return n.label
    base = base or ep.clean_title
    return f"{n.label} – {base}" if n else base
