#!/usr/bin/env python3
"""Direkte Suche von Hand gegen die echten Server prüfen (rund 10 Sekunden).

Die Schnittstellen der Sender sind nicht offiziell. Meldet ein Nutzer „ZDF: unerwartete Antwort“
oder steht eine neue Version an, zeigt dieses Skript, welcher Sender sich geändert hat:

    .venv/bin/python scripts/check_providers.py

Geprüft wird je Sender: Suche, Staffel bzw. Reihe, abrufbare Videoadresse und Untertitel.
Rückgabewert 1, wenn etwas fehlt. Läuft bewusst nicht in der Testsuite (Netz, wechselnde Inhalte).
"""

import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tv2m4b.mvw_api import SearchParams  # noqa: E402
from tv2m4b.providers import DirectClient, ProviderError  # noqa: E402

# Sender, Suchbegriff mit Dauerpräsenz in der Mediathek, hat Staffeln?
CHECKS = (("ARD", "Babylon Berlin", True), ("ZDF", "Der Bergdoktor", True), ("3Sat", "Kulturzeit", False),
          ("ARTE.DE", "Karambolage", False))


def check(client: DirectClient, channel: str, query: str, seasons: bool) -> list[str]:
    bad = []
    r = client.search(SearchParams(text=query, channels=[channel]))
    print(f"  Suche „{query}“: {len(r.episodes)} Einträge, {len(r.series)} Serien {r.notes or ''}")
    if not r.episodes:
        bad.append("keine Treffer")
    link = next((s for s in r.series if bool(s.seasons) == seasons), None)
    episodes = r.episodes
    if not link:
        bad.append("keine ladbare Serie")
    else:
        episodes = client.load_season(link, link.seasons[-1] if link.seasons else None).episodes
        print(f"  {link.title}, {'Staffel ' + str(link.seasons[-1]) if seasons else 'neueste Folgen'}: "
              f"{len(episodes)} Einträge, davon {sum(e.is_audio_description for e in episodes)} Hörfassungen")
    if not episodes:
        return bad + ["Serie ohne abrufbare Folgen"]
    status = httpx.head(episodes[0].url_video_low.partition("#")[0], follow_redirects=True, timeout=15).status_code
    if status != 200:
        bad.append(f"Videoadresse antwortet mit HTTP {status}")
    if channel != "3Sat" and not any(e.url_subtitle for e in episodes):  # Kulturzeit hat oft keine
        bad.append("keine Untertitel")
    return bad


def main() -> int:
    client, failed = DirectClient(), 0
    for channel, query, seasons in CHECKS:
        print(channel)
        start = time.monotonic()
        try:
            bad = check(client, channel, query, seasons)
        except (ProviderError, httpx.HTTPError) as e:
            bad = [str(e)]
        failed += bool(bad)
        print(f"  {'FEHLER: ' + '; '.join(bad) if bad else 'in Ordnung'} ({time.monotonic() - start:.1f} s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
