# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

tv2m4b ist eine macOS-App (PySide6, nur Apple-Chip, ab macOS 15), die Sendungen der öffentlich-rechtlichen Mediatheken (direkt bei ARD, ZDF, 3sat, ARTE, wahlweise über MediathekViewWeb) lädt und daraus M4B-Hörbücher mit Kapiteln, Kapitelbildern, Cover und Metadaten erzeugt.

## Regeln für die Weiterentwicklung

* Sprache von Code-Kommentaren, GUI-Texten und Doku: **Deutsch**. Quelltext ausführlich kommentieren.
* Bei **jeder** Änderung beide Dokumente aktuell halten: `docs/BENUTZERHANDBUCH.md` (Nutzersicht) und `docs/TECHNIK.md` (Aufbau, Module, Formate). `tests/test_docs.py` prüft beide (Markdown-Konverter, interne Links) – neue Überschriften/Querverweise müssen GitHub-Sprungmarken entsprechen.
* Änderungen zusätzlich in `CHANGELOG.md` eintragen; Version steht in `tv2m4b/__init__.py` (`__version__`) und im README.
* AAC-Kodierung ausschließlich über `/usr/bin/afconvert` (HE-AAC); ffmpeg nur zum Dekodieren/Standbilder.
* Nie ins `.app`-Bundle schreiben (Code-Signatur, spätere Notarisierung).
* Doku aktuell halten heißt auch: bei Verhaltensänderungen in Doku **und** Code-Kommentaren nach Beschreibungen des alten Verhaltens suchen (z. B. stand der „portable Modus“ noch als Normalfall in TECHNIK und `app_paths.py`, obwohl seit 0.3.1 der Willkommensdialog die Ordner festlegt).
* **Eigene Videodateien des Nutzers** (`Episode.is_local`) werden nur gelesen – nie kopieren, verändern, verschieben oder löschen (`tests/test_local_import.py` prüft das bytegenau).
* **Projektseite**: Quellen liegen in `site/` (zweisprachig, `[[Deutsch||Englisch]]`); `docs/**/index.html` und `docs/sitemap.xml` werden mit `scripts/build_site.py` gebaut – nie von Hand ändern. Nach Änderungen an `site/` **und nach jeder Versionserhöhung** bauen; bei Textänderungen `changed` in `PAGES` anpassen. Ändert sich ein in den Anleitungen beschriebener Ablauf, dort Text und Bilder (`scripts/make_guide_screenshots.py`) nachziehen.
* **Weitere Projekte im Footer**: Vor **jeder** neuen Version der Projektseite `scripts/check_projects.py` ausführen. Meldet es neue öffentliche Projekte auf https://github.com/cgdd-code, den Footer (`site/_fuss.html`) ergänzen (Homepage, GitHub-Link, kurzer Slogan DE/EN); verschwundene entfernen.
* **Rechtliche Texte** stehen in `tv2m4b/legal.py`; README und Benutzerhandbuch geben sie wortgleich wieder (`tests/test_legal.py`) – immer gemeinsam ändern.
* **`tv2m4b/providers/` steht unter GPL-3.0** (abgeleitet aus oerr-dl/MediathekView), alles andere unter MIT: keinen Code von dort in andere Module übernehmen, neue Dateien im Ordner mit SPDX-Kopf versehen.
* PySide6 bleibt auf 6.11.3 gepinnt: 6.12 verlangt macOS 26.

## Befehle

```zsh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
scripts/fetch_ffmpeg.sh                         # ffmpeg/ffprobe (arm64, feste Version) nach vendor/bin – nicht im Git
.venv/bin/python run_tv2m4b.py                  # App starten (Basisordner = Projektverzeichnis)
.venv/bin/python -m pytest -q                   # alle Tests (inkl. AVFoundation-Prüfung via scripts/verify_chapters.swift)
ls tests/test_*.py | xargs -n 2 -P 4 .venv/bin/python -m pytest -q -p no:cacheprovider   # alle Tests parallel (rund 30 statt 85 s)
.venv/bin/python -m pytest -q tests/test_series.py::test_parse_number   # einzelner Test
.venv/bin/python scripts/make_screenshots.py    # README-Screenshots (--dark: auch dunkel)
scripts/build_site.py                           # Projektseite aus site/ nach docs/ bauen (--check: nur prüfen)
scripts/make_guide_screenshots.py               # Bilder der beiden Anleitungen (--only a|b)
scripts/check_projects.py                       # Footer der Projektseite mit den öffentlichen Projekten vergleichen
scripts/check_providers.py                      # direkte Suche live gegen alle vier Sender prüfen (~10 s; vor jeder Version)
scripts/build_app.sh                            # PDFs → PyInstaller → dist/tv2m4b.app + DMG
scripts/publish_release.sh                      # DMG als Release im öffentlichen Repo (Tag muss dort existieren)
```

* GUI-Tests laufen offscreen (`QT_QPA_PLATFORM=offscreen` wird in den Testdateien gesetzt). Einige Tests brauchen macOS-Werkzeuge (`afconvert`, `swift`) und werden sonst übersprungen; `conftest.py` erzeugt Test-M4Bs mit afconvert wie das Programm.
* `TV2M4B_HOME` setzt den Basisordner (für Tests). In der Entwicklung ist der Basisordner das Projektverzeichnis (`tv2m4b.ini` dort, Datenordner laut INI).
* `build_app.sh` löscht `build/` und `dist/` und legt den Quellcode als ZIP in die DMG (GPL-Pflicht). Das ZIP enthält nur von Git verfolgte Dateien: neue Dateien vor dem Bauen mit `git add` vormerken.
* Release-Ablauf: Version erhöhen → `build_site.py`, `check_projects.py`, `check_providers.py` → neue Dateien `git add` → `build_app.sh` → Commit + Tag `vX.Y.Z` → `git push && git push --tags` → neuen Stand als Commit mit noreply-Absender + Tag ins öffentliche Repo → `publish_release.sh`.
* **Zwei Repos**: privat `cgdd-code/tv2m4b` (Entwicklung, `origin`, alte Commits mit privater Absenderadresse) und öffentlich `cgdd-code/tv2m4b-pub` (frische Historie). Die private Historie nie ins öffentliche Repo pushen. Vor jedem Push mit `git remote -v` prüfen, in welchem Klon man arbeitet: Im Klon `tv2m4b-pub` zeigt `origin` auf das **öffentliche** Repo – dort ist jeder Push sofort sichtbar, Commits nur mit noreply-Absender.

## Architektur (Überblick – Details in `docs/TECHNIK.md`)

* **Schichten**: `tv2m4b/gui/` (PySide6) ist die einzige Qt-abhängige Schicht; alle übrigen Module in `tv2m4b/` sind GUI-unabhängig und einzeln testbar.
* **Suche**: `providers/` (`DirectClient`, Vorgabe) und `mvw_api.py` (`MediathekClient`) liefern dasselbe `SearchResult`; `search_source` in der INI wählt die Quelle. Die Sender-Schnittstellen sind inoffiziell: Antworten nur mit `base.dig` lesen, ZDF-Drosselung in `http.py` nicht umgehen. Staffel/Folge gelangen als „(S18/E08)“ in den Titel, Hörfassungen sind eigene Einträge (`#ad`). Tests nutzen Aufzeichnungen (`tests/fixtures/sender.zip`).
* **Pipeline** (`pipeline.py`): `QueueStore` hält die Warteliste (Gruppen = Hörbücher aus `EpisodeJob`s, Modelle in `models.py`), schreibt nach jeder Änderung atomar `arbeit/queue.json` und setzt beim Laden laufende Zustände auf stabile zurück (Fortsetzen nach Absturz). Strukturänderungen legen vorher eine Momentaufnahme für Rückgängig an. Zwei Threads:
  * Download-Thread: `downloader`, `webimages`, `ffmpeg_tools` (HLS); höchstens 2 unverarbeitete Videos auf der Platte.
  * Verarbeitungs-Thread: je Sendung `_process_episode` (Ton → FLAC normalisiert, `subtitles` → `chapters`, Kapitelbilder via `imaging`), je vollständiger Gruppe `_encode_group` (Concat → `encoder`/afconvert → `mp4chapters` → `tagging`, Dateiname via `naming`). Folgennummern im Kapiteltitel werden erst beim Kodieren vergeben.
  * Zustände Sendung: `wartet → lädt → geladen → verarbeitet → bereit`; Gruppe: `wartet → kodiert → fertig` (jeweils `fehlgeschlagen` mit Wiederholungen).
  * Eigene Videos (`local_import.py`, `gui/import_dialog.py`): gleiche Schritte ohne Download; `_video_path` liefert den Originalpfad.
* **Serien** (`series.py`): liest Folgennummern aus Titeln, gruppiert Folgen und schlägt die Reihenfolge vor.
* **GUI-Anbindung**: Pipeline meldet über `sink(Event)`, `PipelineBridge` leitet per QueuedConnection in den GUI-Thread. Kurze Hintergrundaufgaben nur über `gui/widgets.run_in_background` (ein einziger langlebiger `_Dispatcher` – kurzlebige Signal-Objekte führten zu `EXC_BAD_ACCESS`).
* **`mp4chapters.py`**: eigener MP4-Box-Writer/-Reader für Kapitel-Textspur, JPEG-Bildspur und `chpl`, weil weder ffmpeg noch mutagen Kapitelbilder schreiben. Ergebnis muss mit AVFoundation (Apple Bücher) und mutagen kompatibel bleiben.
* **Fertige Hörbücher bearbeiten** (`editing.py`, `gui/metadata_dialog.py`): nur die Textfelder aus `EDITABLE_FIELDS`; einige werden gespiegelt (`©grp` → `tvsh`, `ldes` → `desc`). Technische Felder bleiben schreibgeschützt, weil Archiv-, Serienerkennung und Cover-Editor davon abhängen. Bildtexte der Kapitelbilder: `chapter_captions.py`.
* **Cover** (`cover.py`, `cover_cache.py`, `gui/cover_editor.py`, `gui/crop_frame.py`): Stile/Layouts/26 OFL-Schriften aus `resources/fonts/`; das Cover-Paket (Texte/Einstellungen) liegt in der m4b, Bilder im lokalen Cache.
* **Weitergabe**: `webdav.py` + `release_state.py` (Freigaben je Hörbuch/Ziel), Audiobookshelf über `abs_api.py`/`abs_sync.py` (Plan → Ausführung, Ersetzen am selben Pfad). Tests nutzen nachgebaute Server (`httpx.MockTransport`).
* **Pfade** (`app_paths.py`, `config.py`, `gui/welcome_dialog.py`): Basisordner = Ordner, der `tv2m4b.app` enthält (installiert: `/Applications`; Entwicklung: Projektverzeichnis), Ausweichen nach `~/Library/Application Support/tv2m4b` bei Translokation/Schreibschutz – dort liegt nur `tv2m4b.ini`. Archiv/Arbeitsordner/Protokolle legt beim ersten Start (INI fehlt) der Willkommensdialog fest (`~/Documents/tv2m4b/…`, bei iCloud-„Dokumente“ `~/Music` + `~/Library`); relative Pfade beziehen sich auf den Basisordner (portabler Betrieb). `find_tool` sucht ffmpeg im Bundle, dann `vendor/bin`, dann im System. Löschen von Ordnern nur über `safe_fs.py` (Kennungen prüfen, nur unterhalb des Basisordners).
* **Konfiguration** (`config.py`): `tv2m4b.ini`, alle Schlüssel in `config.SECTIONS`; Passwörter/Schlüssel im macOS-Schlüsselbund (`keyring`).
* **Gestaltung** (`gui/theme.py`): Tokens, Symbole, Stylesheet. Bestimmte Elemente (z. B. Häkchen über `gui/widgets.CheckBoxDelegate`) werden selbst gezeichnet, weil Qts `QMacStyle` unter macOS 27 fehlerhaft rendert – nicht auf native Darstellung zurückbauen.
