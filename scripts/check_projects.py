#!/usr/bin/env python3
"""Prüft den Footer „Weitere Projekte“ der Projektseite (seit 0.4.0).

Vergleicht ``docs/index.html`` (``<li data-repo="…">``) mit den öffentlichen Repositories von
cgdd-code – ohne Forks, Archiviertes und tv2m4b selbst. Vor jeder neuen Version der Projektseite
ausführen (Regel in CLAUDE.md); ``publish_release.sh`` ruft es zusätzlich als Warnung auf.

Rückgabe: 0 = Footer ist aktuell, 1 = etwas fehlt oder ist verschwunden, 2 = Prüfung nicht möglich
(GitHub-CLI fehlt, keine Verbindung). Slogans schreibt das Skript bewusst nicht selbst.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

OWNER = "cgdd-code"
#: gehören nicht in den Footer: tv2m4b selbst, Profil-/Vorlagen-Repos
IGNORED = {"tv2m4b", "tv2m4b-pub", OWNER, ".github", f"{OWNER}.github.io"}
PAGE = Path(__file__).resolve().parent.parent / "docs" / "index.html"


def footer_projects(html: str) -> set[str]:
    return set(re.findall(r'<li data-repo="([^"]+)"', html))


def public_projects(repos: list[dict]) -> dict[str, dict]:
    """Projekte, die in den Footer gehören (Name → Angaben von GitHub)."""
    return {r["name"]: r for r in repos
            if not r.get("isFork") and not r.get("isArchived") and not r.get("isPrivate") and r["name"] not in IGNORED}


def compare(html: str, repos: list[dict]) -> list[str]:
    """Abweichungen als Textzeilen (leer = Footer ist aktuell)."""
    listed, public = footer_projects(html), public_projects(repos)
    out = []
    for name in sorted(public.keys() - listed, key=str.lower):
        r = public[name]
        out.append(f"NEU, fehlt im Footer: {name} – {r.get('description') or 'ohne Beschreibung'} "
                   f"(Homepage: {r.get('homepageUrl') or 'keine'})")
    out += [f"Nicht mehr öffentlich, aus dem Footer entfernen: {name}"
            for name in sorted(listed - public.keys(), key=str.lower)]
    return out


def load_repos() -> list[dict]:
    gh = shutil.which("gh") or str(Path.home() / ".local/bin/gh")
    res = subprocess.run([gh, "repo", "list", OWNER, "--visibility", "public", "--limit", "500", "--json",
                          "name,description,homepageUrl,isFork,isArchived,isPrivate"],
                         capture_output=True, text=True, timeout=60, check=True)
    return json.loads(res.stdout)


def main() -> int:
    try:
        repos = load_repos()
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        print(f"Projekte konnten nicht abgefragt werden: {getattr(e, 'stderr', '') or e}", file=sys.stderr)
        return 2
    diffs = compare(PAGE.read_text(encoding="utf-8"), repos)
    print("\n".join(diffs) if diffs else f"Footer ist aktuell ({len(public_projects(repos))} Projekte).")
    return 1 if diffs else 0


if __name__ == "__main__":
    sys.exit(main())
