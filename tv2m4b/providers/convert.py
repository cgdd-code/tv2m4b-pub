# SPDX-License-Identifier: GPL-3.0-or-later
"""``Item`` eines Senders → ``Episode``-Einträge des Programms.

* Gibt es eine Hörfassung, entstehen **zwei** Einträge: die normale Fassung und „… (Audiodeskription)“
  (Kennung mit ``#ad``) – so wie MediathekViewWeb sie liefert. Hervorhebung, Dublettenfilter,
  „nur Hörfassungen“ und Metadaten arbeiten dadurch unverändert.
* Staffel und Folge stehen im Titel als „(S18/E08)“. Daraus lesen Warteliste, Kapitel, Cover und
  Audiobookshelf-Abgleich die Nummer (``series.parse_number``).
"""

from __future__ import annotations

from ..models import Episode
from ..series import parse_number
from .base import AD, NORMAL, ORIGINAL, Item, Variant


def numbered_title(item: Item) -> str:
    """Titel mit Staffel und Folge, falls der Sender sie kennt und der Titel sie nicht schon nennt."""
    found = parse_number(item.title)
    if not item.episode or (found and found.season):
        return item.title
    if item.season:
        return f"{item.title} (S{item.season:02d}/E{item.episode:02d})"
    return item.title if found else f"{item.title} (Folge {item.episode})"


def smallest(variants: list[Variant]) -> list[str]:
    """Bis zu drei Adressen, kleinste zuerst (es geht nur um den Ton); HLS nur, wenn es keine MP4 gibt."""
    pool = [v for v in variants if not v.hls] or variants[:1]
    return [v.url for v in sorted(pool, key=lambda v: v.height or 540)][:3]


def to_episodes(item: Item) -> list[Episode]:
    title = numbered_title(item)
    german = [v for v in item.variants if v.language.lower().startswith("de")]
    versions = [("", title, [v for v in german if v.kind == NORMAL]),
                ("#ad", f"{title} (Audiodeskription)", [v for v in german if v.kind == AD])]
    if not any(v for _, _, v in versions):  # nur fremdsprachiger Ton: kenntlich machen
        versions = [("", f"{title} (Originalversion)", [v for v in item.variants if v.kind in (ORIGINAL, NORMAL)])]
    out = []
    for suffix, name, variants in versions:
        if not variants:
            continue
        urls = (smallest(variants) + ["", ""])[:3]
        out.append(Episode(
            id=item.id + suffix, channel=item.channel, topic=item.topic, title=name, description=item.description,
            timestamp=item.timestamp, duration=item.duration, url_website=item.url, url_subtitle=item.subtitle,
            url_video_low=urls[0], url_video=urls[1], url_video_hd=urls[2]))
    return out
