# tv2m4b – Technische Dokumentation

Stand: Version 0.5.2 (Änderungen siehe `CHANGELOG.md`). Dieses Dokument beschreibt den aktuellen Aufbau, die verwendeten Komponenten und Formate. **Es wird bei jeder Änderung am Programm mit aktualisiert**, ebenso wie `BENUTZERHANDBUCH.md`.

---

## 1. Überblick

```
┌──────────── GUI (PySide6/Qt) ─────────────┐
│ Suche │ Warteliste │ Archiv │ Einstellungen│
└───┬───────────┬──────────┬─────────┬──────┘
    │           │          │         │
 providers  pipeline    tagging    config
 mvw_api   (2 Threads)  mp4chapters (INI, Keyring)
    │           │        webdav
    │   ┌───────┴─────────┐
    │   │ Download-Thread │ downloader, webimages, ffmpeg_tools (HLS)
    │   │ Verarb.-Thread  │ ffmpeg_tools, subtitles, chapters, imaging,
    │   │                 │ encoder (afconvert), mp4chapters, tagging, naming
    │   └─────────────────┘
    ▼
 Sender-APIs (ARD, ZDF, 3sat, ARTE) oder MediathekViewWeb  ·  Mediathek-CDNs  ·  WebDAV-Server
```

| Schicht | Technik | Begründung |
|---|---|---|
| Sprache | Python 3.12+ (entwickelt mit 3.14) | Vorgabe; gute Bibliotheken für HTTP, Bilder, MP4-Tags |
| GUI | PySide6 6.11.3 (Qt, LGPL) | Natives macOS-Aussehen, Threads/Signale, ausgereift |
| Bilder | Pillow 13 | Skalieren, Weichzeichnen, Text, JPEG |
| HTTP | httpx 0.28 | Streaming, Range-Requests, WebDAV-Methoden |
| Tags | mutagen 1.48 | iTunes-Atome lesen und schreiben, passt Offsets an |
| Passwort | keyring 25 | Zugriff auf den macOS-Schlüsselbund |
| Dekodieren, Standbilder, HLS | ffmpeg/ffprobe (statisch, arm64, gebündelt) | Universeller Decoder |
| AAC-Kodierung | `afconvert` (Apple Core Audio, Teil von macOS) | Einzige lizenzfreie Möglichkeit für HE-AAC v1/v2 inklusive VBR, schreibt direkt M4B |
| Kapitel und Kapitelbilder | eigenes Modul `mp4chapters.py` | Weder ffmpeg noch mutagen können Kapitelbilder schreiben |
| Paketierung | PyInstaller 6 → `.app` (arm64), `.dmg` | Standalone, ohne Python-Installation |

## 2. Verzeichnisstruktur des Projekts

```
tv2m4b/
├── run_tv2m4b.py              Startskript (auch PyInstaller-Einstieg)
├── requirements.txt           fest gepinnte Abhängigkeiten
├── tv2m4b/                    Programmpaket
│   ├── __init__.py            Version, Namen
│   ├── __main__.py            python -m tv2m4b
│   ├── app_paths.py           Basisordner (INI), iCloud-Erkennung, Ressourcen, Suche nach ffmpeg/afconvert
│   ├── config.py              Settings-Dataclass, INI lesen/schreiben, Passwort (Keyring/INI)
│   ├── logging_setup.py       rotierende Logdatei im Log-Ordner
│   ├── models.py              Episode, EpisodeJob, QueueGroup, Zustände, JSON-(De)Serialisierung
│   ├── mvw_api.py             MediathekViewWeb-Client, Sendergruppen, Dubletten
│   ├── providers/             Direkte Suche bei ARD, ZDF, 3sat, ARTE (GPL-3.0, eigene LICENSE; siehe 4.1a)
│   ├── downloader.py          Video (kleinste Variante, Fortsetzen, HLS mit getrennter Tonspur), Untertitel
│   ├── local_import.py        Eigene Videodateien: finden, Serie/Folge aus Namen, Spuren, Untertitel, Bilder
│   ├── webimages.py           Bilder der Mediathek-Seite finden und die größten laden
│   ├── subtitles.py           TTML/EBU-TT/WebVTT/SRT parsen, Zeitversatz, Sätze, Transkript
│   ├── chapters.py            Kapitelraster, Ausrichtung auf Satzanfang/Pause, Namen
│   ├── imaging.py             quadratisch ohne Verzerrung, Helligkeit, Hilfsfunktionen
│   ├── cover.py               Cover-Stile, Rendering, Zufallsvorschläge, Serienmotiv, Paket (Texte in m4b)
│   ├── cover_cache.py         Lokaler Cover-Speicher (Bilder), Kennung, Aufräumen
│   ├── ffmpeg_tools.py        ffprobe, Audioextraktion (FLAC), Pausen, Standbilder, Concat, HLS
│   ├── encoder.py             afconvert-Aufruf (HE-AAC v2/v1, AAC-LC; VBR/ABR/CBR)
│   ├── mp4chapters.py         MP4-Box-Writer/-Reader: Kapitel-Textspur, JPEG-Bildspur, chpl
│   ├── tagging.py             iTunes-Metadaten schreiben und lesen
│   ├── editing.py             Metadaten/Kapitel fertiger Hörbücher bearbeiten (sicheres Speichern)
│   ├── chapter_captions.py    Bildtexte der Kapitelbilder: Vorbelegung, Feld chapter_captions
│   ├── dns.py                 Alternative Namensauflösung (DNS-over-HTTPS: Cloudflare/Quad9)
│   ├── naming.py              Dateinamenskonvention und _V1/_V2
│   ├── series.py              Folgennummern erkennen, Serien gruppieren, Reihenfolge/Lücken/Duplikate
│   ├── versions.py            Hörfassung ↔ Normalfassung: gemischte Auswahl erkennen, Fassungen tauschen
│   ├── webdav.py              PROPFIND/MKCOL/PUT, Abgleich nach Größe und Änderungszeit
│   ├── release_state.py       Freigaben je Hörbuch und Ziel (Statusdatei im Archivordner)
│   ├── abs_api.py             Audiobookshelf-API: Anmeldung/API-Schlüssel, Zertifikat, Bibliotheken, Upload
│   ├── abs_sync.py            Abgleich mit Audiobookshelf: Plan (neu/ersetzen/aktuell/…) und Ausführung
│   ├── pipeline.py            QueueStore (persistente Warteliste) + Pipeline (Threads)
│   ├── legal.py               Projekt-URL, Lizenz, Haftungsausschluss, Datenschutz, Vibecode-Hinweis, Bestandteile
│   ├── safe_fs.py             Sicheres Löschen: nur Kennungen aus 0–9/a–f, nur unterhalb des Basisordners
│   └── gui/                   app.py, main_window.py, search_tab.py, queue_tab.py,
│                              archive_tab.py, metadata_dialog.py, webdav_tab.py, abs_tab.py,
│                              settings_tab.py,
│                              cover_editor.py, series_dialog.py, widgets.py,
│                              theme.py (Gestaltung: Tokens, Symbole, Stylesheet, Seitenleiste),
│                              welcome_dialog.py (erster Start), about_dialog.py (Über tv2m4b)
├── resources/                 tv2m4b.icns / .png (App-Symbol, erzeugt von scripts/make_icon.py)
│   └── fonts/                 26 freie Schriften (OFL) + Lizenztexte + LIZENZEN.md
├── packaging/                 tv2m4b.spec (PyInstaller), entitlements.plist, dmg_settings.py (DMG-Fenster)
├── .github/ISSUE_TEMPLATE/    fehlerbericht.yml (Vorlage für Fehlerberichte)
├── docs/screenshots/          README-Bilder (erzeugt von scripts/make_screenshots.py)
├── LICENSE                    MIT (eigener Code) + Hinweis auf GPL-Bestandteile der App
├── scripts/                   fetch_ffmpeg.sh, build_app.sh, sign_and_notarize.sh, make_screenshots.py,
│                              make_icon.py, verify_chapters.swift, check_providers.py (Sender live prüfen),
│                              build_docs.py (Doku → PDF), stage_docs.sh (Doku ins DMG),
│                              make_dmg.sh + make_dmg_background.py (DMG mit Fenster)
├── tests/                     pytest-Tests (inkl. Prüfung mit AVFoundation)
├── vendor/bin/                ffmpeg, ffprobe (nicht im Git; per fetch_ffmpeg.sh)
└── docs/                      BENUTZERHANDBUCH.md, TECHNIK.md (PDFs beim Bauen); Projektseite: styles.css, assets/, gebaute index.html/sitemap.xml (Quelle: site/)
```

## 3. Laufzeit-Verzeichnisse

Seit 0.3.1 sind zwei Dinge getrennt: der **Basisordner** (nur für die INI-Datei und als Bezug relativer Pfade) und die drei **Datenordner** (Archiv, Arbeitsordner, Protokolle), die beim ersten Start im Willkommensdialog festgelegt werden. Bis 0.3.0 lag alles im Basisordner („portabler Modus“); das geht weiterhin mit relativen Pfaden, ist aber nicht mehr die Vorgabe.

**Basisordner** – `app_paths.base_dir()`:

1. Umgebungsvariable `TV2M4B_HOME` (für Tests).
2. Gebündelt: der Ordner, der `tv2m4b.app` enthält – nach der Installation aus der DMG also `/Applications`. In der Entwicklung: das Projektverzeichnis.
3. Wird die App von macOS transloziert (Pfad enthält `/AppTranslocation/`) oder ist der Ordner nicht beschreibbar (`_writable`: Probedatei anlegen; z. B. `/Applications` bei einem Standardkonto ohne Administratorrechte), gilt `~/Library/Application Support/tv2m4b`. Bei Translokation zeigen Willkommensdialog und Einstellungen einen Hinweis.

Dort liegt `tv2m4b.ini` (`Settings.ini_path`). Fehlt sie, gilt der Start als erster Start (siehe [Erster Start](#erster-start-über-dialog-projekt-link-seit-031)).

**Datenordner** – `[paths]` in der INI (`archive_dir`, `work_dir`, `log_dir`), aufgelöst von `Settings.resolve`: `~` wird expandiert, relative Pfade beziehen sich auf den Basisordner. Vorgaben:

| Ordner | Willkommensdialog (`DEFAULT_DIRS`) | bei „Dokumente“ in iCloud (`ICLOUD_DIRS`) | ohne Dialog (`Settings`, z. B. Tests) |
|---|---|---|---|
| Archiv | `~/Documents/tv2m4b/archiv` | `~/Music/tv2m4b` | `archiv` (relativ) |
| Arbeitsordner | `~/Documents/tv2m4b/arbeit` | `~/Library/Application Support/tv2m4b/arbeit` | `arbeit` |
| Protokolle | `~/Documents/tv2m4b/logs` | `~/Library/Logs/tv2m4b` | `logs` |

Was wo liegt:

| Datei | Ort |
|---|---|
| `tv2m4b.ini` | Basisordner |
| fertige `.m4b`, Freigaben `.tv2m4b-status.json` (`release_state.py`) | Archiv |
| `queue.json`, `jobs/`, `groups/`, Cover-Bilder `cover/` (`cover_cache.cache_root`) | Arbeitsordner |
| `tv2m4b.log` (rotierend), `absturz.log` (`faulthandler`) | Protokolle |
| Passwörter/API-Schlüssel (Dienste `tv2m4b-webdav`, `tv2m4b-abs`, `tv2m4b-abs-upload`) | macOS-Schlüsselbund, ersatzweise Klartext in der INI |
| Benutzerhandbuch-PDF | nur gelesen, im Bundle (`resources/docs`) |

Ins `.app`-Bundle wird nie geschrieben, damit die Code-Signatur intakt bleibt (Voraussetzung für die Notarisierung). Bei einer Installation in `/Applications` liegt die INI-Datei als einzige tv2m4b-Datei neben dem Bundle, nicht darin.

Arbeitsordner:

```
arbeit/
├── queue.json                 Warteliste (nach jeder Statusänderung atomar geschrieben)
├── jobs/<job_id>/             je Sendung; job_id = sha1(ID der Sendung)[:12]
│   ├── video.mp4(.part)       nur bis zur Aufbereitung
│   ├── subtitle.txt           Original-Untertiteldatei
│   ├── web_1.img … web_3.img  die größten Bilder der Mediathek-Seite (absteigend)
│   ├── audio.flac             Ton, normalisiert, 48 kHz, 16 Bit
│   ├── cover_shot.png         nur ohne Bilder der Mediathek-Seite
│   └── chapter_NNN.jpg        Kapitelbilder 1000×1000
└── groups/<group_id>/         joined.flac, encoded.m4b, chapters.m4b (nur während der Kodierung)
```

Sendungsordner sind unabhängig von der Gruppierung. Zusammenführen und Aufteilen verschiebt deshalb keine Dateien.

## 4. Datenfluss im Detail

### 4.1 Suche über MediathekViewWeb (`mvw_api.py`)

Bis 0.4.1 die einzige Suche, seitdem wählbar (`search_source = mvw`). `SearchParams` und `SearchResult` nutzt auch die direkte Suche.

* `POST https://mediathekviewweb.de/api/query`, Body als JSON mit `Content-Type: text/plain`.
* `queries`: Suchtext auf `title`+`topic` (optional `description`). Für jeden Sender ein eigenes Query-Objekt mit Feld `channel`. **Gleiche Felder werden vom Server ODER-verknüpft, verschiedene UND-verknüpft** (empirisch geprüft). Sind alle Sender gewählt, entfällt der Senderfilter.
* Die Sendersuche ist eine Wortsuche: „ARD“ trifft auch „ARD-alpha“. Deshalb wird zusätzlich clientseitig exakt gefiltert.
* `duration_min`/`duration_max` in Sekunden, `size` = 200, `offset` zum Nachladen, Sortierung nach `timestamp desc`.
* Höflichkeit gegenüber dem ehrenamtlichen Dienst: eigener User-Agent ohne persönliche Daten, mindestens 0,5 s Abstand zwischen Anfragen, 2 Wiederholungen mit Pause, keine Suche bei jedem Tastendruck.
* Sendernamen (Stand 11/2026, live geprüft): siehe `CHANNEL_GROUPS`. 3sat und ARTE stehen unter „International“.
* Hörfassungen erkennt `Episode.is_audio_description` per regulärem Ausdruck (`Hörfassung`, `Hoerfassung`, `Audiodeskription`, `(AD)`, `mit AD`).
* Dubletten: Schlüssel = Thema + Titel ohne Fassungszusätze + Dauer (auf 3 min gerundet). Bevorzugt wird Hörfassung > mit Untertiteln > länger > neuer.

### 4.1a Direkte Suche (`providers/`, seit 0.5.0)

Vorgabe (`search_source = direkt`). Python-Fassung der Anbieter aus [oerr-dl](https://github.com/cgdd-code/oerr-dl), die auf MediathekView 15.0.0 zurückgehen. **Der Ordner steht deshalb unter der GPL-3.0.** Die Schnittstellen sind nicht offiziell; `scripts/check_providers.py` prüft sie live.

| Modul | Aufgabe |
|---|---|
| `client.py` | `DirectClient`: `search(SearchParams)` wie `MediathekClient`, dazu `load_season(link, staffel)` und `open_url(adresse)`. Fragt die Sender gleichzeitig; Fehler eines Senders landen in `SearchResult.notes`, nur wenn alle scheitern, gibt es eine Ausnahme. Filtert Sender und Laufzeit selbst, sortiert nach Titelübereinstimmung und Datum. `web_key` siehe unten. |
| `base.py` | `Item`, `Variant`, `SeriesLink`, Fehlerklassen, Helfer (`dig` liest JSON, ohne an fehlenden Feldern zu scheitern; `map_concurrent` mit höchstens 6 Anfragen gleichzeitig) |
| `http.py` | Gemeinsamer Client: Antworten 1 h merken (höchstens 100 MB), `api.zdf.de` auf 100 Anfragen sofort und danach 5/s begrenzen (sonst minutenlange Sperre), bei HTTP 429 höchstens 20 s Geduld |
| `ard.py` | Suche und Staffeln über `api.ardmediathek.de`; Sendernamen → Namen der Senderauswahl |
| `zdf.py` | GraphQL (`api.zdf.de`), Videoadressen über PTMD. Das Token steht im Quelltext der ZDF-Suchseite und wird bei 401/403 einmal erneuert. Ohne `content-type: application/json` antwortet der Server mit 400. Der Staffel-Index zählt absteigend und mit Lücken. |
| `dreisat.py` | ältere Dokument-Schnittstelle des ZDF; keine Staffeln, höchstens 96 neueste Folgen |
| `arte.py` | Suche, Sammlungen (`RC-…`), Player-Konfiguration; nur HLS |
| `convert.py` | `Item` → `Episode`: die drei kleinsten MP4 als `url_video_low/url_video/url_video_hd`; Staffel und Folge als „(S18/E08)“ in den Titel, damit alle Stellen mit `series.parse_number` funktionieren; Hörfassung als **eigener** Eintrag „… (Audiodeskription)“ mit Kennung `zdf:<id>#ad` |

* Weggelassen werden Trailer, Gebärdensprache und derzeit Gesperrtes (die Anzahl steht als Hinweis über der Liste).
* **„✓ schon archiviert“ über beide Suchen**: MediathekViewWeb vergibt eigene IDs. `web_key(url_website)` bildet deshalb aus der Mediathek-Adresse eine gemeinsame Kennung (`web:zdf:bangkok-112`); `tagging.read_known_keys` liest sie aus `source_urls` vorhandener Hörbücher, `QueueStore.queued_web_keys` aus der Warteliste.
* **Suchreiter**: `SearchResult.series` füllt die Serienzeile, `load_season` hakt je Folge eine Fassung an, `series.one_book` ordnet „Als ein Hörbuch“.
* **Gemischte Fassungen** (`versions.py`, seit 0.5.1): `add_as_book` prüft die geordnete Auswahl mit `is_mixed` und fragt nach. `swap` tauscht aus dem Vorrat (`_all` samt ausgeblendeten Dubletten, ausgelassene Doppelte): gleiche Kennung bis auf `#ad`, sonst gleiches Thema, gleicher Titel ohne Zusätze, gleiche Staffel/Folge/Teil und Laufzeit ±10 %. Originalversion, klare Sprache und Gebärdensprache zählen nicht als Normalfassung. Was fehlt, sucht `find` im Hintergrund (einmal je Serie, dann je Folge). Dafür entsteht ein eigener `DirectClient` mit demselben `Http`: „Weitere Treffer laden“ behält seinen Stand, Zwischenspeicher und Drosselung bleiben gemeinsam. Fehler der Suche stehen in der zweiten Rückfrage.

### 4.2 Download (`downloader.py`, `webimages.py`)

* **Videovariante**: HEAD auf `url_video_low`, `url_video` und `url_video_hd`. Die kleinste `Content-Length` gewinnt. HLS (`.m3u8`): In der Master-Playlist wird die Variante mit der geringsten `BANDWIDTH` gewählt und per `ffmpeg -c copy` gespeichert.
* **HLS mit getrennten Spuren** (ARTE, seit 0.5.0): `hls_streams` wertet `EXT-X-MEDIA` aus und gibt Bild und deutschen Ton als zwei Eingaben an ffmpeg. Ein Anhang an der Adresse wählt die Spur: `#ad` = Hörfassung (`describes-video`; fehlt sie, bricht der Download ab), `#ut` = deutsche Untertitel. „Klare Sprache“ wird nie genommen. ffmpeg bekommt die Stammzertifikate von certifi über `SSL_CERT_FILE`, weil das statische Programm keine kennt; bis 0.4.1 scheiterte deshalb jeder HLS-Download über https.
* **Fortsetzen**: `.part`-Datei plus `Range: bytes=n-`. Antwortet der Server mit 200 statt 206, wird neu begonnen.
* **Untertitel**: Die Datei wird roh gespeichert und erst bei der Aufbereitung geparst.
* **Bilder der Mediathek-Seite**: Kandidaten aus `og:image`/`twitter:image`, Bilddiensten (ARD `image-service` mit `{width}`→1920, ZDF `~WxH`/`~original` → größte Variante je Bild, ORF), `srcset` (größter Eintrag), `img src` und sonstigen Bild-URLs. Logos und Icons werden per Name ausgefiltert. Höchstens 15 Kandidaten werden geladen, Bilder unter 300×200 verworfen, die drei größten nach Pixelfläche behalten.

### 4.2a Eigene Videodateien (`local_import.py`, `gui/import_dialog.py`, seit 0.4.0)

* **Modell**: `Episode` mit gesetztem `local_path` (`is_local`); `channel` = Autor/Quelle, `topic` = Serie, Adressen leer. Dazu `audio_track`, `subtitle_track`, `local_subtitle`, `local_images`. Alle Felder haben Vorgaben, ältere `queue.json` bleiben lesbar.
* **Grundsatz: Originale nur lesen.** `pipeline._video_path` liefert für lokale Sendungen den Originalpfad, sonst die Datei im Arbeitsordner. `_process_episode` löscht nur, wenn die Sendung nicht lokal ist **und** das Video im Arbeitsordner liegt. Finder-Drops werden als „Kopieren“ quittiert, damit der Finder nichts verschiebt.
* **Ablauf**: `collect` = `scan` (Endungen `VIDEO_EXTS`; ohne Verstecktes, Pakete, `sample`, Verknüpfungen; natürliche Sortierung) → `identify` → `inspect` (ffprobe, 4 parallel). Der Dialog zeigt `group(…)`; übernommen wird über `QueueStore.add_group`.
* **Namen** (`identify`): `clean_name` entfernt Punkte/Unterstriche und technische Zusätze (Auflösung, Codec, Quelle). Reihenfolge: `S01E02`/`1x02`, dann `series.parse_number`, dann führende Zahl – Letztere nur in Staffelordnern oder wenn mindestens 80 % der Dateien eines Ordners so beginnen („12 Monate“ bleibt ein Film). `1x02` kennt bewusst nur der Importer, nicht `parse_number` (Mediathek-Titel). Der Titel wird als „Titel (S01/E02)“ bzw. „Folge 2: Titel“ gespeichert, damit Sortierung, Kapiteltitel und ABS-Folgennummer unverändert funktionieren.
* **Tonspur** (`pick_audio_track`): deutsche Hörfassung > Deutsch > andere Hörfassung > Standardspur; Kommentarspuren zuletzt. `measure_loudness`/`extract_audio` bekommen `audio_track`.
* **Untertitel**: Begleitdatei (Sprache des Tons bevorzugt, keine „forced“) vor eingebetteter Textspur (`extract_subtitle` → SRT); Bild-Untertitel zählen nicht. `decode_text`: UTF-8, UTF-16, sonst Windows-1252; gespeichert wird UTF-8.
* **Kennung** (`file_id`): `local-` + SHA-1 aus Größe, erstem und letztem MiB. Sie steht wie die MediathekViewWeb-ID in `mvw_ids`. Pfad und Container-Tags des Originals (z. B. Aufnahmeort) landen **nicht** in der m4b.
* **Kopierschutz**: `MediaInfo.protected` (Codec-Kennungen `drmi`, `drms`, `encv`, `enca`) → Datei wird abgelehnt.
* **Fehlt die Datei** bei der Abarbeitung (Laufwerk ab), greifen die normalen Wiederholungen, danach *fehlgeschlagen* mit Hinweis.
* `packaging/tv2m4b.spec` enthält die Begründungstexte (`NS…UsageDescription`) für die macOS-Rückfragen zu Dokumente, Downloads, Schreibtisch, Wechsel- und Netzlaufwerken.

### 4.3 Aufbereitung je Sendung (`pipeline._process_episode`)

1. `ffprobe`: Daten des Originalvideos (Dauer, Auflösung, Codecs, Container-Tags) werden als JSON im Freeform-Tag `original_video` gespeichert.
2. Untertitel parsen (`subtitles.py`): EBU-TT/TTML (Uhrzeit, Frames, Ticks, Offsets), WebVTT, SRT. **Zeitversatz**: ARD-Untertitel beginnen bei `10:00:00`. Liegt der erste Eintrag nach mehr als einer Stunde und hinter der Sendungsdauer, werden volle Stunden abgezogen.
3. Audio → FLAC (48 kHz, 16 Bit) mit Lautheitsanpassung und `silencedetect=noise=-35dB:d=0.6` (Sprechpausen für die Kapitelgrenzen):
   * **Standard (schnell, zwei Durchläufe)**: `ebur128` misst die integrierte Lautheit (`measure_loudness`). Dann folgt `volume=<−18 − I>dB` (begrenzt auf ±20 dB), `alimiter=limit=0.84` (≈ −1,5 dBFS) und `aresample=48000`. Linear, die Dynamik (LRA) bleibt erhalten.
   * **Option „Dynamik zusätzlich angleichen“** (`[processing] loudnorm_dynamic`): `loudnorm=I=-18:TP=-1.5:LRA=11` in einem Durchlauf. Dynamische Regelung, intern mit 192 kHz → langsam.
   * Messung (11-min-Folge, M4 Pro VM): `loudnorm`-Kette 13,2 s, davon `loudnorm` allein 12,1 s; schnelle Variante 1,8 s (Messen 0,7 s + Extrahieren 1,1 s). Ergebnis −18,0 LUFS gegenüber −17,6 LUFS bei `loudnorm`. Dekodieren + FLAC ohne Filter: 1,0 s; WAV statt FLAC: kein Gewinn.
   * Fortschritt: Phase „Lautheit messen“ (0–25 %), danach „Audio extrahieren“.
4. Kapitel (`chapters.py`): Raster alle X Minuten. Jeder Zielpunkt rückt um höchstens ±45 s auf den nächsten **Satzanfang** (Vorgänger endet mit Satzzeichen, oder Lücke > 2 s und Großbuchstabe; minus 0,3 s Vorlauf. Lücken > 1 s gibt es in ZDF-Untertiteln auch mitten im Satz), sonst auf die Mitte einer **Pause**. Mindestlänge eines Kapitels: 60 s. Namen: erster vollständiger Satz, der **ab** dem Kapitelbeginn anfängt (ein kurz vorher begonnener Untertitel gehört zum alten Satz; liegt die Grenze mitten im Satz, wird zum nächsten Satzanfang gesprungen), an der Wortgrenze auf 60 Zeichen gekürzt. Das erste Kapitel trägt den Sendungstitel.
5. Kapitelbilder: `ffmpeg -ss t -i video -frames:v 1` bei Kapitelstart +2 s. Bei Schwarzbild (mittlere Helligkeit < 18 oder Standardabweichung < 6) folgen Versuche bei +8, +20 und +45 s. Das erste Kapitel nutzt das größte Bild der Mediathek-Seite, falls vorhanden.
6. Ohne Bilder der Mediathek-Seite: Cover-Screenshot bei exakt X s (Vorgabe 5 s). Bei Schwarzbild wird etwas später neu versucht.
7. **Heruntergeladenes Video löschen** (eigene Videodateien nie, siehe 4.2a).

### 4.4 Hörbuch erstellen (`pipeline._encode_group`)

1. Bei Serien die FLAC-Dateien aller Folgen per ffmpeg-concat lückenlos zusammenfügen.
2. `afconvert joined.flac -o encoded.m4b -f m4bf -d aacp -b 48000 -s 2 -q 127` (Werte aus den Einstellungen). Gemessene Bitraten bei Ziel 48 kbit/s: CBR 48,0, ABR 48,7, **eingeschränktes VBR 53,3 (Vorgabe)**, freies VBR 70,8. Freies VBR ignoriert `-b` bei HE-AAC völlig, und `-u vbrq` wird abgelehnt. Bei Mono und HE-AAC v2 wird automatisch `aach` verwendet, weil v2 Stereo voraussetzt.
3. `mp4chapters.write_chapters` (siehe Abschnitt 5).
4. Cover und weitere Bilder (`imaging.py`), dann Tags (`tagging.py`).
5. Prüfung: Die Dauer laut mutagen muss der Summe der Teildauern entsprechen (Toleranz 2 s + 0,5 %).
6. Mit Endung `.tmp` ins Archiv verschieben, dann umbenennen (atomar). Danach Arbeitsordner löschen.

### 4.5 Bilder (`imaging.py`)

* **Quadratisch ohne Verzerrung**: Vordergrund = komplettes Bild, proportional eingepasst (LANCZOS, auch hochskaliert). Hintergrund = dasselbe Bild füllend skaliert, mittig beschnitten, Gaußfilter (Radius 40) und Helligkeit ×0,7.
* **Cover**: Titelblock oben (bis 58 % der nutzbaren Höhe, fett), Themenblock unten (bis 26 %). Die Schriftgröße wird je Block per Binärsuche maximiert, mit Wortumbruch. Die Farbe richtet sich nach der mittleren Helligkeit des Hintergrunds **im jeweiligen Textbereich**: > 128 ergibt schwarze Schrift mit weißer Kontur, sonst umgekehrt. Schrift: macOS-Systemschrift Arial Bold bzw. Arial (`/System/Library/Fonts/Supplemental`), Ersatz Helvetica bzw. Pillow-Standard. Liegt eine `resources/fonts/cover-bold.ttf` bei, wird sie bevorzugt.

## 5. MP4/M4B-Struktur mit Kapitelbildern (`mp4chapters.py`)

Ergebnisdatei:

```
ftyp  M4B
moov
 ├─ mvhd                      (next_track_ID angepasst)
 ├─ udta                      (direkt nach mvhd!)
 │   ├─ chpl                  Nero-Kapitel: Version 1, ≤255 Einträge, Start in 100 ns
 │   └─ meta/ilst             iTunes-Tags (von mutagen; inkl. covr, ©lyr)
 ├─ trak #1 Audio (soun)      unverändert von afconvert, außer:
 │   ├─ tkhd
 │   ├─ tref/chap → [2, 3]    Verweis auf Kapitel-Text- und Bildspur
 │   └─ mdia/…/stbl/stco|co64 Offsets auf das neue mdat umgerechnet
 ├─ trak #2 Text (text)       tkhd-Flags 0 (deaktiviert), mdhd 1000/s, gmhd(gmin+text),
 │                            stsd 'text' (QuickTime-Text), 1 Sample pro Kapitel:
 │                            u16 Länge + UTF-8 + 'encd'(0x100 = UTF-8)
 └─ trak #3 Video (vide)      tkhd-Flags 0, 1000×1000, vmhd, stsd 'jpeg',
                              1 JPEG pro Kapitel, gleiche Zeiten wie Textspur
mdat  [Audio-Daten unverändert][Kapiteltexte][Kapitel-JPEGs]
```

* Die Datei wird komplett neu geschrieben (`moov` vorne, „fast start“). Die Größe von `moov` hängt nur von Anzahl und Breite der Offsets ab. Deshalb wird erst die Größe bestimmt, dann mit den endgültigen Offsets gebaut. Über 4 GB werden automatisch `co64` und `largesize` verwendet.
* `udta` steht vor den Spuren. ffmpeg legt für `covr`-Bilder eigene Streams an, und so bleibt das Cover vor den Kapitelbildern. audiobookshelf und andere ffmpeg-basierte Programme erkennen dadurch das richtige Titelbild.
* ffmpeg/ffprobe liest sowohl `chpl` als auch die Textspur. Gleiche Kapitel-IDs werden zusammengeführt, es entstehen keine Duplikate.
* Erneutes Schreiben entfernt vorhandene Kapitelspuren (über `tref/chap`). Seit 0.2.7 (Kapitel im Dialog „Metadaten bearbeiten“) werden dabei auch deren **alte Samples** verworfen: Gibt es genau ein `mdat` und liegen alle Samples der alten Kapitelspuren hinter dem letzten Audio-Sample (`sample_layout` der Audiospur), wird `mdat` nur bis zum Ende der Audiodaten übernommen (`mdat_lens`). Sonst würde die Datei bei jedem Speichern um alle Kapitelbilder wachsen. Ist die Lage nicht eindeutig (fremde Dateien), bleibt wie bisher alles erhalten. Test: dreimal speichern, Größe ± 100 KB.
* Vorhandene `udta`-Inhalte (iTunes-Tags in `meta/ilst`) bleiben beim Neuschreiben erhalten, nur `chpl` wird ersetzt.
* `read_chapters` liest die QuickTime-Kapitel inklusive Bildern, ersatzweise `chpl`. Der Dialog „Metadaten bearbeiten“ nutzt das.
* **Verifikation**: `scripts/verify_chapters.swift` liest eine Datei mit AVFoundation (`loadChapterMetadataGroups` mit `commonKeyArtwork`), also über Apples Systemschnittstelle. **Achtung:** Das beweist nur, dass die Datei korrekt ist. Die Bücher-App selbst zeigt bei Hörbüchern grundsätzlich nur das Cover, keine Kapitelbilder (Benutzertest 14.11.2026, deckt sich mit Herstellerangaben anderer M4B-Werkzeuge). audiobookshelf unterstützt nur ein Bild pro Medium (Issue advplyr/audiobookshelf#3129, Label „backlog / not planned“). IINA (ffmpeg) zeigt die Kapitelbilder. Der Test `test_avfoundation_sees_chapter_images` nutzt das automatisch.

## 5a. Namensauflösung (`dns.py`)

* Einstellung `[network] dns_mode`: `auto` (Vorgabe) | `system` | `cloudflare` | `quad9`. Wird beim Start (`gui/app.py`) und beim Speichern der Einstellungen per `dns.install()` aktiv.
* `install()` ersetzt `socket.getaddrinfo` prozessweit durch eine Hülle. Damit wirkt der Modus auf alle Python-Netzwerkzugriffe (httpx: Suche, Downloads, Bilder, Untertitel, WebDAV). Externe Programme (ffmpeg bei HLS) nutzen weiter den System-DNS.
* Reihenfolge der Quellen: `auto` = System → Cloudflare → Quad9; `cloudflare` = Cloudflare → Quad9 → System; `quad9` = Quad9 → Cloudflare → System. Ergebnisse werden mit TTL zwischengespeichert (30 s bis 1 h).
* **DNS-over-HTTPS nach RFC 8484** (Binärformat, GET mit `?dns=<base64url>`, `accept: application/dns-message`), A- und AAAA-Anfrage, eigener Minimal-Parser (`build_query`/`parse_response`, inkl. Namenskompression). Endpunkte über feste IPs: Cloudflare `1.1.1.1`/`1.0.0.1`, Quad9 `9.9.9.9`/`149.112.112.112`. Die TLS-Zertifikate der Anbieter enthalten diese IPs und werden geprüft.
* **Quad9 verlangt HTTP/2** (bei HTTP/1.1 antwortet es mit 505). Deshalb `httpx` mit `http2=True` und das Paket `h2`, das in der PyInstaller-Spec als Hidden Import eingetragen ist, weil httpx es erst zur Laufzeit lädt. Cloudflare kann zusätzlich JSON, das wird aber nicht genutzt.
* IP-Literale (z. B. `1.1.1.1` für die DoH-Verbindung selbst) beantwortet die Hülle ohne System-Resolver, damit die Ausweich-Auflösung bei komplett gestörtem Resolver funktioniert. Getestet: Suche bei simuliert ausgefallenem System-DNS in allen drei Ausweich-Modi.
* Sicherheit: Es wird nur die IP ermittelt. Die eigentliche Verbindung prüft das Zertifikat gegen den Hostnamen, eine falsche Adresse fiele also auf.
* Diagnose ohne GUI: `tv2m4b.app/Contents/MacOS/tv2m4b --dns-test` (Exit-Code 0 = alle drei Wege OK).

## 5b. Cover-System (`cover.py`, `gui/cover_editor.py`)

* **Begriffe**: `CoverContent` (Texte: Titel, Thema, Untertitel, Fußzeile, Plakette, Hörfassung; Bilder: `sources` ≤ 1600 px, `collage` ≤ 700 px) und `CoverStyle` (Schrift, Farben, Umrandung, Band, Position, Layout, Bildindex, Elemente, Kürzungsregeln, eigener Titel). `render(content, style, size)` erzeugt das Bild; alle Maße skalieren mit `size` (Bezug 1000 px).
* **Inhalt** (`Pipeline._cover_content`): Serie → Titel = Gruppentitel. „Thema – Staffel N“ wird beim Anzeigen auf den Seriennamen gekürzt, weil die Staffel im Untertitel steht. Untertitel „Staffel N · n Folgen“, Fußzeile Sender, Plakette `E{min}–E{max}` bzw. `Teil a–b` bzw. „n Folgen“. Einzelsendung → Titel, Fußzeile „Thema · Sender“, Plakette = eigene Folgennummer.
* **Serienmotiv** (`pick_motif`): 64-Bit-Average-Hash aller Webseitenbilder. Ein Motiv ist ein Bild, das (Hamming-Abstand ≤ 6) bei den meisten verschiedenen Folgen vorkommt, mindestens bei zwei. Fast einfarbige Bilder (Standardabweichung < 8) werden ignoriert.
* **Lesbarkeit** (`readable`/`make_readable`): Kontrast Schrift ↔ effektivem Hintergrund (Bildregion gemischt mit Band) ≥ 4,5 : 1. Ohne bzw. mit schwachem Band ist zusätzlich die Helligkeitsstreuung des Titelbereichs ≤ 38 nötig, oder eine Umrandung ≥ 3. Korrektur: Band an → Deckkraft 75 % → Schwarz/Weiß.
* **Zufallsvorschläge** (`random_styles`, deterministisch per Seed): Die Plätze 2, 4, 6, 8, 10 sind **Collagen** (`collages=5`) mit zufällig gewählten Verweisen auf lokale Bilder (`local_refs`: f:, s:, c:) und leicht variierter Vergrößerung; Collage-Arten nach Bildanzahl (`collage_layouts_for`: 3 Zeilen/Spalten und die sechs Zwei-Bild-Arten ab 2, 2×2 ab 3, 3×3 ab 6). Bei `stack75`/`stack25` setzt `STRIP_TITLE_POSITION` die Titelposition auf die Seite des schmalen Streifens. Schriftreihenfolge per `weighted_font_order`: gewichtetes Mischen (Efraimidis–Spirakis, Schlüssel u^(1/w)), gut lesbare Schriften w = 3, Zierschriften (`FontSpec.decorative`) w = 1 – da die Vorschläge die Schriften vorn aus der Liste nehmen, kommen Zierschriften seltener, aber nicht nie vor. In der Pipeline werden die Videobilder dafür schon vor `build_package` gesammelt. Übrige Regeln: Nr. 1 = Standardstil (`[cover] cover_style` in der INI), danach 9 Vorschläge mit kuratierten Paletten, Schriften (gewichtet, s. o.), Positionen und Layouts. Die Kombination (Schrift, Position, Layout) ist jeweils einzigartig. Collage 2×2 ab 3 Bildern, 3×3 ab 6, Collagen immer mit Band.
* **Speicherung**: In der m4b stehen nur `----:com.tv2m4b:cover_content|cover_style|cover_styles` (JSON) und `cover_cache_id`, zusammen wenige KB (`write_package`). Die **Bilder** liegen im lokalen Cover-Speicher `cover_cache` unter `<arbeit>/cover/<kennung>/` (`sources/`, `collage/`, `frames/`, `variants/`, `meta.json` mit Archivpfad, Archivordner und Bildbeschriftungen; `save_images`). `read_package(path, root)` holt Bilder aus dem Cache, sonst aus eingebetteten Feldern der Vorversion (`cover_variants|cover_sources|collage_sources`, bleiben unangetastet), sonst als Ersatz aus der Datei (`covr[1:]` und Kapitelbild-Kerne). `images_from` = `cache` / `datei` / `ersatz`; der Editor zeigt bei Ersatz einen Hinweis.
* **Lebensdauer** (Variante b): Der Cache bleibt, solange eine Archivdatei mit seiner Kennung existiert. `ArchiveTab._auto_cleanup` löscht bei jedem Aktualisieren verwaiste Einträge, aber nur solche, deren vermerkter Archivordner der aktuelle ist (Schutz beim Ordnerwechsel). „Cover-Daten aufräumen …“ löscht nach Rückfrage alle verwaisten Einträge (`find_orphans`). Der Editor schreibt beim Übernehmen den Cache neu (auch für Dateien ohne Cache) und aktualisiert dabei den Archivpfad.
* **Videobilder** (seit 0.2.3: feste Zahl pro Hörbuch, `[processing] cover_frame_count`, Vorgabe 50, 0 = aus; ersetzt `cover_frame_interval`/`cover_frame_max` – `load_settings` übernimmt den alten Höchstwert, Intervall 0 → 0).
  * **Anteil je Folge** (`allocate_frames`): erst je `FRAME_MIN_PER_EPISODE` (3), Rest nach Dauer mit dem Verfahren der größten Reste – Summe exakt. Beim Aufbereiten (`_frame_quota`) nimmt jede Folge ihren Anteil × `FRAME_HEADROOM` (1,5), mind. 3, max. Gesamtzahl; Dauer noch nicht aufbereiteter Folgen aus der Mediathek. Die Reserve fängt späteres Umgruppieren ab.
  * **Zeitpunkte** (`frame_times`): Bereich ohne je 3 % am Anfang/Ende (`FRAME_EDGE_SKIP`) in gleiche Abschnitte, Bild in der Abschnittsmitte; Anzahl höchstens Bereich / `FRAME_MIN_SPACING` (10 s).
  * **Entnahme** (`_extract_frames`, vor dem Löschen des Videos): Schwarzbilder und praktisch identische (Bild-Hash-Abstand ≤ 2 zu irgendeinem behaltenen Bild) werden verworfen; dann werden Ausweichstellen im eigenen Abschnitt probiert (`FRAME_RETRY_OFFSETS` ±25 %, ±40 % der Abschnittsbreite, mind. 2 s). Protokoll: „x von y gewünscht (z ersetzt)“. Die Hash-Schwelle ist bewusst streng: In einer Studiosendung hatten verschiedene Momente mit gleicher Kameraeinstellung Abstand 2–5.
  * **Kürzen beim Kodieren** (`_collect_frames`): Verteilung erneut mit `allocate_frames` über die aktuellen Folgen; fehlende Bilder einer Folge gehen reihum an Folgen mit Überschuss; Auswahl je Folge gleichmäßig (`pick_evenly`). Bilder (max. 1280 px) liegen zunächst in `jobs/<id>/frames/` und wandern in den Cache (Beschriftung „Folge n · mm:ss“ bzw. „mm:ss“). Verweis im Stil: `f:i`.
* **Editor**: liest das Paket, bei älteren Dateien `package_from_legacy` (aus `covr[1:]` und den Kapitelbildern). Vorschau mit 120 ms Entprellung, 560 px. `apply_to_file` ersetzt nur `covr[0]` und aktualisiert das Paket. „Als Standard“ → Signal → `MainWindow._save_cover_style` → INI.
* **Bildtexte der Kapitelbilder** (seit 0.2.8, `chapter_captions.py`, `cover.render_strips`): Jedes Kapitelbild (`imaging.square`) hat oben und unten einen unscharfen Streifen der Höhe `pad`. Vorbelegung (`top_default`, `bottom_default`): oben „Kapitel <Wort>: <Hörbuchtitel>“ (Titel = `Pipeline.series_title` bzw. `clean_title`, Nummer = Position in der Gesamt-Kapitelliste, `chapter_word`: Wort bis 12); unten bei Serien der Folgentitel (`episode_label`: „S1·E2 – Titel“ über `parse_number`/`strip_numbering`, sonst „Folge n – Titel“) auf allen Bildern der Folge, bei Einzelsendungen der Kapiteltitel, beim ersten Kapitel leer. Einstellung `[processing] chapter_image_caption` aus → beide leer. Die frühere Einblendung `label_overlay` („S1·E2“ unten links, nur erstes Bild je Folge) entfällt in der Pipeline; die Funktion bleibt für Tests/Altbestand.
  * Text einpassen: `_caption_block` → `fit_block` (Lato Black, Breite 92 %, Höhe 80 % des Streifens, max. 2 Zeilen, größte passende Schrift 22–84 px bei 1000 px, sonst wortweise mit „…“ gekürzt). `strip_text_fits` meldet, ob gekürzt würde (Dialog: orange).
  * Pipeline (`_encode_group`): `pad` am ersten noch unbeschrifteten Bild über `padding_top` bestimmen, dann `render_strips(img, top, bottom, pad, regenerate=False)`.
  * Feld `----:com.tv2m4b:chapter_captions` (JSON `{"v": 1, "pad": …, "chapters": [{"top", "bottom", "episode"}]}`): tatsächliche Texte je Kapitel (`null` = unbekannt) und Folgentitel. Grund: Schrift im Bild ist nicht zurücklesbar; der Dialog zeigt so die echten (auch selbst geänderten) Texte und erzeugt nur geänderte Bilder neu. `pad` macht die Randerkennung überflüssig. In „Alle Felder“ ausgeblendet (`tagging._HIDDEN`).
  * Ältere Dateien ohne Feld: Vorbelegung; Folge je Kapitel über `episode_labels_from_file` – Serie = mehrere `mvw_ids`, Folgenbeginn aus den Längen in `original_video`, erstes Kapitel je Folge = Kapitel mit dem nächstgelegenen Start, Folgentitel = dessen Titel („2. Titel“ → „Folge 2 – Titel“). Passt die Zuordnung nicht (weniger Kapitel als Folgen), keine Folgentitel.
* **Randerkennung** (`padding_top`): Kandidaten 16:9 und 4:3; ein Rand gilt als unscharf, wenn die Kantenstärke (`FIND_EDGES`) des oberen Streifens **oder** der rechten Hälfte des unteren Streifens < 35 % des Kerns ist – oder (seit 0.2.8, für Schrift oben **und** unten) die äußeren 3 % links/rechts beider Streifen < 35 % und beide Streifen insgesamt < 80 % des Kerns. Text steht nie in diesen Randspalten (max. 92 % Breite). Wo `chapter_captions.pad` bekannt ist, wird nicht erkannt.
* **Bildauswahl**: `CoverStyle.image_ref` („s:i“ = Ausgangsbild, „c:i“ = Kapitelbild, „f:i“ = Videobild). **Collage-Raster**: vier Arten in `GRIDS` = (Zeilen, Spalten, Achse): `collage4` (2, 2, h), `collage9` (3, 3, h), `rows3` (3, 1, **v**), `cols3` (1, 3, h). Je Art werden getrennt gespeichert: `<art>_refs` (genau n Felder, „“ = leer → `collage_bg`), `<art>_fx` und `<art>_fy` (0…1, beide Richtungen) sowie `<art>_zoom` (1,0…2,5). Zugriff über `grid_for(art)` → (refs, fx, fy, zoom). Das ältere einachsige `<art>_focus` wird beim Laden je nach Achse in fx bzw. fy übernommen. `crop_cell(img, b, h, fx, fy, zoom)` nimmt den größten Ausschnitt im Seitenverhältnis des Feldes, verkleinert ihn um `zoom` und verschiebt ihn um fx/fy, soweit Spielraum besteht. `cell_room()` liefert, ob waagerecht bzw. senkrecht Spielraum ist; danach werden die Regler ausgegraut.
* **Einzelbild** (`compose_single`): `single_zoom` 1…4 relativ zu „Einpassen“. Bei 1 ist es identisch mit `imaging.square` (unscharf aufgefüllt). Darüber wird das Bild skaliert über den unscharfen Hintergrund gelegt; `single_fx`/`single_fy` verschieben, sobald es in der Richtung größer als das Quadrat ist (`single_room`). Bei 16:9 füllt es ab ≈ 1,78.
* **Layout** (`compute_layout` → `Layout`/`Element`): Berechnet zuerst die Kästen von Titel, Untertitel, Fußzeile und Plakettengruppe, `render()` zeichnet danach. Automatisch: wie bisher (Position oben/Mitte/unten, gegenüber Fußzeile links und Plaketten rechts). **Frei** (`free_layout`): Mittelpunkte `<element>_x/_y` (0…1), am Rand gestoppt; `title_align` (left/center/right) und `title_width` (40–100 % der nutzbaren Breite, Schrift per `fit_block`). Bänder: `band_mode` full (volle Breite; automatisch ein Band für den ganzen Titelblock, frei je Element) oder text (abgerundet um den Text). Alle Bänder entstehen als eine Maske (`_union_band`), Überlappungen dunkeln also nicht doppelt ab. Die Lesbarkeitsprüfung nutzt den tatsächlichen Titelkasten (`_title_region`).
* **Freier Modus, Bedienelemente** (0.2.1): Haken je Element (`elem_checks`) sind über `_element_links` mit den Haken unter „Elemente“ gekoppelt, gegenseitig mit `blockSignals`. „Plaketten“ = `show_badge` und `show_ad_badge`; angezeigt als aktiv, wenn mindestens eine an ist. ↺ setzt auf `auto_positions()` zurück: `compute_layout` des automatischen Stils, dabei werden ausgeblendete Elemente vorübergehend eingeblendet bzw. mit Platzhaltertext versehen, damit eine Position existiert. **Freitext**: `free_text_enabled/free_text/free_text_x/_y/free_text_scale/free_text_font`, nur im freien Modus; Element `free_text` in `compute_layout`, gezeichnet und mit Band wie Titel/Untertitel. Vorschau (`PreviewLabel`): Einrasten bei |Position − 0,5| < 0,015 mit Hilfslinie (`guides`), Pfeiltasten (1 %, ⇧ 5 %) für das ausgewählte Element, Auswahlrahmen. Rahmen und Hilfslinien werden nur auf das Vorschaubild gemalt, nicht ins Cover.
* **Editor**: Einzelbild-Regler und „Frei gestalten“ unter „Aufbau“. Beim Einschalten werden die Regler aus `compute_layout` des automatischen Stils vorbelegt, damit nichts springt. `PreviewLabel` prüft per Treffer gegen `last_layout`, welches Element unter der Maus liegt, und verschiebt es beim Ziehen über `move_element` (Regler laufen mit, Vorschau nach 30 ms neu).
* **Raster-Dialog**: `SlotWidget` mit drei Reglern; `GridSlot.wheelEvent` wertet bei Trackpads `pixelDelta` (Wischen in beide Richtungen) aus und bei ⌘ (`ControlModifier`) `angleDelta` als Zoom. Das Raster-Menü hat zusätzlich „Einzelbild“ (ein Feld 426², `compose_single`). `cell_boxes()` liefert die Feldgeometrie, `title_covers()` den Hinweis, welche Felder der Titel überdeckt. Eine leere Liste bedeutet automatisch (`collage_pool`, zyklisch ab `image_index`). Die Fugen haben die Grundfarbe. `grid_cells()` liefert den Inhalt der Felder. Das alte Feld `collage_refs` (Häkchen-Version) wird beim Laden in das Raster der aktuellen Größe übernommen.
* **Bildauswahl-Dialog** (`ImagePickerDialog`): Quellen als `RefList` mit fester `gridSize`, `uniformItemSizes`, einzeiliger gekürzter Beschriftung und Hervorhebung per Hintergrundfarbe statt Fettschrift. Vorher verschoben lange Kapitelnamen bzw. fette Schrift die Kacheln. Ziehen per eigenem MIME-Typ (`application/x-tv2m4b-ref`). Das Raster ist `CollageGrid` aus `SlotWidget`s (Bildfläche `GridSlot` + Regler ↔/↕ und 🔍; Regler-Änderungen aktualisieren nur die Vorschau, ohne die Regler neu zu setzen): Drop setzt bzw. tauscht (MIME `…-slot`); ein Ziehen, das mit `IgnoreAction` endet (außerhalb abgelegt), leert das Feld; Mausrad und Kontextmenü verschieben den Ausschnitt. Beim Umschalten 2×2 ↔ 3×3 werden alte Felder sofort aus dem Layout gelöst (`setParent(None)`), sonst schimmerten sie bis zum verzögerten Löschen durch.
* **Kapitelbilder im Editor**: Kapitelbilder werden **nicht** im Paket gespeichert, sondern im Editor bei Bedarf aus der Kapitel-Bildspur gelesen (`_ensure_chapters`, 7 Bilder ≈ 0,1 s). Der Stil speichert nur die Verweise. Ungültige Verweise fallen auf automatisch zurück.
* **Kapitelbild-Kern** (`chapter_core(data, pad=None)`): Randhöhe aus `chapter_captions` (Cover-Editor `_ensure_chapters`, `_fallback_images`) oder über `padding_top`; dann Kern ausschneiden. Damit fallen die unscharfen Ränder samt Bildtexten weg. Echte quadratische Bilder bleiben unverändert.
* **Größen**: `badge_scale`, `subtitle_scale`, `footer_scale` (50–200 %) skalieren Schriftgröße, Innenabstand und Zeilenhöhe der Plaketten bzw. Untertitel und Fußzeile.
* **Ersatzzeichen** (`has_glyph`/`safe_text`): Ob ein Zeichen in der Schrift existiert, wird geprüft, indem sein Bild mit dem Ersatzzeichen-Bild der Schrift („Tofu“ für U+10FFFD) verglichen wird; ohne zusätzliche Abhängigkeit. Fehlende Satzzeichen (– — … „ “ ‚ ‘ ’ · » « ×) werden durch ASCII-Ersatz getauscht.
* **Schriften**: 26 OFL-Schriften in `resources/fonts` (Übersicht und Herkunft in `LIZENZEN.md`), `FONTS` in `cover.py`: `FontSpec(label „Name – Beschreibung“, title_file, small_file, decorative)`. Geprüft mit fontTools: Umlaute, ß, „“ und – in allen (Test). Reglo wurde verworfen (keine Umlaute, kein ß), Ersatz Dela Gothic One. Geladen über `resource_path`; fehlt eine Schriftdatei, wird die macOS-Systemschrift verwendet.
  * **Nur einfarbige, feste Schnitte** (Test: keine Tabellen COLR/CPAL/SVG/sbix/CBDT/fvar): Pillow färbt den Text selbst ein. Variable Google-Fonts (Smooch Sans, Grenze Gotisch, Edu Hand) → fester Schnitt per fontTools-Instancer (wght 800/700/700); Farbschrift Coral Pixels (COLR v0) → alle sichtbaren Farbebenen zu einer Glyphe vereinigt (`CoralPixels-Mono.ttf`; sonst fehlten Teile von „M“, „1“ …). Werkzeug: `scripts/prepare_fonts.py`; OFL-konform, da keine reservierten Namen.
  * **Entfallen**: Terminal Grotesque (0.2.11). `FONT_REPLACEMENTS` bildet alte Stile beim Laden auf Monoton ab.
  * **Editor**: `font_combo()` – alphabetisch, `FontPreviewDelegate` zeichnet den Namen in der Schrift selbst (bei Qt per `QFontDatabase.addApplicationFont` angemeldet, `qt_font_family`) und die Beschreibung grau dahinter; selbst gezeichnet statt QMacStyle (vgl. Darstellungsfehler unter macOS 27).
* **Zwei-Bild-Collagen** (0.2.11): `stack50/75/25` (übereinander, Anteil des oberen Bildes zuerst) und `side50/75/25` (nebeneinander, Anteil des linken). `GRIDS` hat dafür (2, 1) bzw. (1, 2); die ungleichen Anteile stehen in `GRID_WEIGHTS` (Zeilen- und Spaltengewichte), `grid_weights()` liefert sie für alle Arten (gleich große Felder = lauter Einsen), `split_sizes()` teilt eine Kantenlänge abzüglich Fugen danach auf. `cell_boxes()` und das Raster im Editor (`CollageGrid._build`) nutzen beides – Vorschau und Cover haben dieselben Feldformen. Je Art eigene Felder in `CoverStyle` (`<art>_refs/_fx/_fy/_zoom`), wie bei den älteren Arten.
  * **Titel im Streifen**: `title_strip()` liefert den senkrechten Bereich des schmalen Streifens, wenn der Titel dort liegt (`stack75` + unten, `stack25` + oben, nicht im freien Modus). `compute_layout` passt dann zuerst den Untertitel (1 Zeile, ≤ 30 % der Streifenhöhe), dann den Titel in die Resthöhe ein (Mindestgröße 20 statt 28 px bei 1000 px) und zentriert den Block im Streifen.
  * **Hinweis zur Titellage**: `title_row()` bestimmt die überdeckte Zeile über die Zeilengewichte (Titelmitte oben 12 %, Mitte 50 %, unten 88 %); `title_covers()` formuliert „auf dem großen/kleinen Bild (oben/unten)“ bzw. „quer über beiden Bildern“.
  * **Bilder tauschen**: Rechtsklick auf ein Feld einer Zwei-Bild-Collage → `CollageGrid.swap(0, 1)` (Verweise, Ausschnitt, Zoom).
* **Eigener Titel** (0.2.11): Haken `custom_title_check` + Feld. Aus → Feld deaktiviert, zeigt live `auto_title()` (= `display_title` ohne eigenen Titel); `current_style()` übergibt dann `custom_title=""`. An → Feld vorbelegt mit dem angezeigten Titel. Die Kürzungsregeln (`strip_brackets`, `strip_topic`) wirken nur auf den automatischen Titel und sind bei eigenem Titel deaktiviert. Gespeichert wird wie bisher nur `custom_title` (nicht leer = aktiv).

## 5c. WebDAV-Abgleich (`webdav.py`)

`list_files()` liefert je Datei `RemoteFile(size, mtime)` aus `PROPFIND` (`getcontentlength`, `getlastmodified`, RFC-1123-Datum über `email.utils.parsedate_to_datetime`; fehlt es: `mtime = 0`). `remote_state(datei, remote)` ergibt:

* `fehlt`: Name nicht am Ziel,
* `veraltet`: andere Größe **oder** lokale `st_mtime` > Server-Zeit + 5 s (`MTIME_TOLERANCE`),
* `vorhanden`: sonst. Ohne Server-Zeit zählt nur die Größe.

`pending_uploads` liefert alles, was nicht `vorhanden` ist; der Reiter WebDAV lädt davon nur die **freigegebenen** Hörbücher hoch (siehe 5d). Grund (seit 0.2.4): mutagen schreibt kleine Tag-Änderungen (z. B. Album-Feld) in den vorhandenen Freiraum (`free`-Atom). Die Größe bleibt dann gleich, und ein reiner Größenvergleich hätte die geänderte Datei nie erneut hochgeladen. Ein Server, der beim Hochladen die lokale Änderungszeit übernimmt, ist ebenfalls abgedeckt (gleiche Zeit → „vorhanden“).

## 5d. Freigaben und Reiter WebDAV (`release_state.py`, `gui/webdav_tab.py`, seit 0.2.12)

Abgeglichen wird nur, was der Nutzer für das jeweilige Ziel **freigegeben** hat („geprüft und fertig“, rein manuell). Vorbereitung für das zweite Ziel Audiobookshelf (ABS); dessen Reiter folgt.

* **Statusdatei** `<archiv>/.tv2m4b-status.json` (`ReleaseStore`): `{"version": 1, "files": {"<Dateiname>": {"webdav": {"released": true, "at": "…"}, "abs": {…}}}}`. Bewusst nicht in der m4b: Ein Tag würde die Datei ändern (neue Änderungszeit → erneuter Upload). Im Archivordner statt im Arbeitsordner, damit sie Aufräumen und Umzug übersteht. Schlüssel = Dateiname (bleibt bei Titeländerungen gleich).
  * Schreiben atomar (`.tmp` + `os.replace`); beschädigte Datei → `.defekt` daneben, Start mit leerem Stand (Protokolleintrag).
  * Unbekannte Felder bleiben beim Speichern erhalten (Platz für Abgleichsdaten des ABS-Ziels, z. B. Item-ID).
  * `prune()` entfernt Einträge zu nicht mehr vorhandenen Dateien – wird derzeit nicht automatisch aufgerufen (eine Datei könnte zurückkommen).
  * Jeder Reiter liest die Datei bei Bedarf frisch (`ReleaseStore(archive_path)`); es gibt keinen gemeinsamen Zwischenspeicher, der veralten könnte.
* **Archiv** (`archive_tab`): Spalten `C_WEBDAV`, `C_ABS`, `C_BOTH` mit `CheckBoxDelegate` (selbst gezeichnet, vgl. macOS 27). „Beide“ wird aus den beiden anderen abgeleitet: an = beide, `PartiallyChecked` = eins, aus = keins. Der Delegate schaltet „teilweise“ per Klick auf „an“ (kein `ItemIsUserTristate`) → beide frei. Kontextmenü *Freigeben* / *Freigabe zurücknehmen* je Ziel oder für beide, für die markierten Zeilen. Signal `releases_changed`.
* **Reiter WebDAV** (`webdav_tab.WebDavTab`): Verbindung (aus den Einstellungen umgezogen; *Verbindung speichern* → `settings_saved` → `MainWindow._settings_saved` verteilt an alle Reiter und setzt `settings_tab.settings`, damit „Einstellungen speichern“ keine alten WebDAV-Werte zurückschreibt). Tabelle: alle Archivdateien + Dateien nur auf dem Server; Zustand aus `(freigegeben, remote_state)` → `STATE_TEXT`. `upload()` prüft zuerst, ob überhaupt etwas freigegeben ist (sonst keine Verbindung), und lädt `pending()` = freigegeben ∩ nicht `vorhanden`. Gelöscht wird auf dem Server nie.
* **Kein automatisches Freigeben** vorhandener Uploads (Entscheidung des Nutzers): Nach dem Update ist nichts freigegeben; ein Hinweis im Reiter bleibt, bis das erste Hörbuch freigegeben ist.
* Verdrahtung im Hauptfenster: Archiv `releases_changed`/`archive_changed` → `webdav_tab.refresh`; WebDAV `releases_changed` → `archive_tab.refresh` (keine Schleife, `refresh` des WebDAV-Reiters sendet nichts).

## 5e. Audiobookshelf (`abs_api.py`, `gui/abs_tab.py`, seit 0.2.13)

Grundsatz (Vorgabe des Nutzers): tv2m4b nimmt **nichts** über die Einrichtung des Servers an (Betriebssystem, Container, Speicherorte) und nutzt **nur die HTTP-API**. Geprüft gegen den Quellcode von ABS v2.37.2, v2.39.0 und v3.0.0 (die beiden neueren nur gelesen und nachgebaut, nicht an einem echten Server) und in einem Machbarkeitstest gegen einen echten Server (Phase 0, Testbibliothek danach gelöscht).

**Anmeldung**: `login_and_create_key` → `GET /status` (App = audiobookshelf, `authMethods` enthält `local`) → `POST /login` mit `x-return-tokens: true` (liefert `accessToken` 1 h, `refreshToken` 30 Tage) → `POST /api/api-keys` `{name: "tv2m4b (<Rechner>)", userId, isActive: true}` ohne `expiresIn` (= kein Ablauf; nur für Admins) → `POST /logout` mit `x-refresh-token` (Sitzung beenden). Gespeichert wird nur der Schlüssel: `config.set_abs_key` → Schlüsselbund-Dienst `tv2m4b-abs`, Konto = Server-Adresse; sonst `abs_api_key_ini`. Weitere Aufrufe mit `Authorization: Bearer <Schlüssel>`. *Abmelden* = `DELETE /api/api-keys/:id` + Schlüssel vergessen; *Neu anmelden* löscht den alten Schlüssel auf dem Server. Konten ohne Admin-Rechte werden abgelehnt (Schlüssel, Bibliothek anlegen und später Scan brauchen sie).

**Zertifikate** („Vertrauen beim ersten Kontakt“):

* `probe_certificate` baut eine eigene TLS-Verbindung auf und prüft gegen **certifi** (`trusted_context`). Wichtig: Das Python von python.org und die gebündelte App sehen die Zertifikatsstellen von macOS nicht; mit `ssl.create_default_context()` allein galt beim Test jedes gültige Zertifikat als „nicht anerkannt“ (Regressionstest). Schlägt die Prüfung fehl, wird das Zertifikat ungeprüft geholt → `CertInfo(sha256, pem, trusted=False, error)`.
* `verify_setting(url, pinned)`: anerkannt → `True` (normale httpx-Prüfung); nicht anerkannt ohne Bestätigung → `UntrustedCertificate`; bestätigt, aber anderer Fingerabdruck → `CertificateChanged`; sonst `pinned_context(pem)`: SSL-Kontext mit genau diesem Zertifikat als Vertrauensanker (`VERIFY_X509_PARTIAL_CHAIN`), ohne Namensprüfung (oft IP-Adresse), ohne `VERIFY_X509_STRICT` (seit Python 3.13 Standard, lehnt viele selbstsignierte Zertifikate ab). Gültigkeitsdauer wird weiter geprüft.
* Bestätigter Fingerabdruck in `abs_cert_sha256`; wird das Zertifikat später anerkannt, löscht „Verbindung prüfen“ die Bestätigung.
* `http://`: kein Zertifikat; Rückfrage vor dem Verbinden und rotes Band im Reiter.

**Bibliotheken**: `GET /api/libraries` (nur `mediaType == "book"` wählbar). Anlegen: `POST /api/libraries` `{name, folders: [{fullPath}], mediaType: "book"}` – ABS legt den Ordner an (`fs.ensureDir`). Ordnerwahl über `GET /api/filesystem?path=…&level=0` (Unterordner eines Pfads, nur Admins; ohne Pfad die oberste Ebene, `posix` für die Pfadtrennung). `folder_conflicts` sperrt Ordner, die eine vorhandene Bibliothek enthalten oder in ihr liegen (sonst doppelte Einträge). Angelegt wird **im Dialog** (`CreateLibraryDialog(create=…)`): Scheitert es, bleibt der Dialog offen; „Invalid folder directory“ (= `fs.ensureDir` auf dem Server gescheitert, meist fehlende Schreibrechte) erklärt `explain_library_error` (Rückmeldung des Nutzers: `/tv2m4b` auf oberster Ebene war nicht anlegbar). Gespeichert: `abs_library_id`, `abs_library_name`, `abs_folder_id`, `abs_folder_path` (erster Ordner der Bibliothek = Upload-Ziel).

**Upload-Benutzer und Upload-Adresse** (seit 0.2.17; Anlass: Cloudflare begrenzt Anfragen auf 100 MB bei Free/Pro, 200/500 MB bei Business/Enterprise, auch über Tunnel; ABS kennt keinen stückweisen Upload; Aufteilen der Hörbücher lehnte der Nutzer ab):

* **Cloudflare erkennen**: `AbsClient.status()` setzt `behindCloudflare`, wenn die Antwort `server: cloudflare` oder `cf-ray` trägt. HTTP 413 wird in eine Erklärung übersetzt.
* **Benutzer** (`find_user`, `create_upload_user`, `grant_upload`, `set_password`, `delete_user`): `POST /api/users` mit `type: "user"`, **`isActive: true`** (ABS legt sonst inaktiv an), `UPLOAD_PERMISSIONS` (`upload`, `update`, `delete`; kein `download`, `accessAllLibraries: false`; bis 0.3.5 nur `upload`) und `librariesAccessible` = Zielbibliothek. Kennwort `secrets.token_urlsafe(32)`, nirgends gespeichert. `PATCH /api/users/:id` **ersetzt** `librariesAccessible` → `grant_upload` ergänzt nur (andere Rechner nutzen evtl. andere Bibliotheken).
* **Schlüssel je Rechner**: `create_key_for(user_id, "tv2m4b-upload (<Rechner>)")` – ein Admin darf Schlüssel für andere Benutzer anlegen, ohne deren Kennwort. Gespeichert im Schlüsselbund-Dienst `tv2m4b-abs-upload` (Konto = Hauptadresse) bzw. `abs_upload_key_ini`; ID in `abs_upload_key_id`. *Erneuern* löscht den bisherigen Schlüssel dieses Rechners. `api_keys(user_id)` listet alle Rechner-Schlüssel.
* **Upload-Adresse** (`abs_upload_url`, eigene Zertifikatsbestätigung `abs_upload_cert_sha256`): `check_upload_address` verbindet mit dem Upload-Schlüssel (Zeitlimit 5 s) und verlangt, dass die Zielbibliothek sichtbar ist (= derselbe Server, Upload-Rechte). http erlaubt (Nutzerentscheidung), mit Rückfrage und Warnband.
* **Weg je Abgleich** (`UploadRoute`, bei *Abgleichen*/*Übertragen* im Hintergrund bestimmt): Upload-Adresse erreichbar → alle Uploads darüber, keine Grenze; sonst Hauptadresse (mit Upload-Schlüssel, falls vorhanden) und – nur hinter Cloudflare – Grenze `abs_upload_limit_mb` (Vorgabe 100): größere Dateien werden im Plan `too_big` und warten. `abs_sync.execute(..., upload_client=…)` lädt über diesen Client; Scan, Metadaten, Kapitel, Cover bleiben beim Admin-Client.
* **Anzeige** neben „Upload-User erzeugen …“: grüner Punkt = eingerichtet und Upload-Adresse zuletzt erreichbar; grau = eingerichtet, nicht erreichbar/ungeprüft.
* Neue Hauptadresse setzt auch Upload-Benutzer, -Schlüssel und -Adresse zurück (anderer Server).

**Reiter** (`AbsTab`): Server (Adresse, *Verbindung prüfen*), Anmeldung (mit *Upload-User erzeugen …*), Bibliothek, Freigabe-Tabelle (Ziel `abs`). Formulare über `widgets.form_layout` (Felder wachsen in die Breite, links ausgerichtet – Qts macOS-Stil lässt sie sonst auf Mindestgröße und zentriert), Ergebnistexte über `widgets.info_label` **ohne** automatischen Umbruch (Zeilen setzt der Code selbst, z. B. Fingerabdruck in zwei Zeilen; voller Text im Tooltip): Umbrechende Texte bekamen auf dem Mac nur eine Zeile Höhe und waren abgeschnitten (Rückmeldung zu 0.2.13). Zertifikatsfehler werden im Hintergrund-Thread abgefangen und als Ergebnis zurückgegeben, weil `run_in_background` Fehler nur als Text weiterreicht. Eine neue Adresse setzt Anmeldung, Zertifikat und Bibliothek zurück.

**Abgleich** (`abs_sync.py`, seit 0.2.15). Grundlage (Quellcode + Machbarkeitstest): `POST /api/upload` legt `<Ordner>/<Autor>/<Serie>/<Titel>/` an und **ersetzt** mit `overwrite=true` eine gleichnamige Datei → gleiche Item-ID, Hörfortschritt und Lesezeichen bleiben. ABS übernimmt beim Neueinlesen weder Titel, Kapitel noch Cover aus der Datei → nach jedem Upload `PATCH /api/items/:id/media`, `POST …/chapters`, `POST …/cover`.

* **Metadaten** (`read_meta` → `BookMeta.abs_metadata`): `title` = `©nam`, `authors` = Sender (`©ART`/`tvnn`), `series` = Thema (`©grp`/`tvsh`) mit `sequence` aus dem Titel (`series.parse_number`, Bereich „Folgen a–b“ → „a-b“), `genres` = `©gen`, `publishedYear` = `©day`[:4], `description` = `ldes` bzw. `desc`, `language` = de, `publisher` = Sender, `narrators` leer. Leere Werte werden nicht geschickt.
* **Kapitel** (`abs_chapters`): Stimmt die Anzahl mit den Kapiteln überein, die ABS selbst aus der Datei las, werden dessen Zeiten genommen und nur die Titel gesetzt; sonst eigene Starts, Ende = nächster Start bzw. ABS-Dauer. Leere Titel → „Kapitel n“ (ABS verlangt nicht leere Titel).
* **Ablage**: neue Hörbücher nach `upload_parts` = (Sender, Thema, **Dateiname ohne .m4b**) – der Dateiname ist stabil, der Titel nicht. `sanitize` bildet ABS' `sanitizeFilename` nach (erster Doppelpunkt → „ - “, `/?<>\:*|"` und Steuerzeichen weg, Punkte/Leerzeichen am Ende weg, Leerraum zusammenfassen), um den Pfad vorherzusagen.
* **Wiedererkennung** (`_match`): gespeicherte Item-ID → erwarteter `relPath` → letzter Pfadteil = Dateiname ohne Endung. Abgleichsdaten in der Statusdatei unter `files.<name>.abs.sync` (`ReleaseStore.record/set_record`): `item_id`, `library_id`, `rel_path`, `size`, `mtime`, `server_size`, `synced_at`.
* **Plan** (`build_plan`) je lokaler Datei: `new` (kein Treffer), `update` (Größe/Änderungszeit ≠ gespeichert, gespeicherte ID ≠ Treffer = „wird übernommen“, oder `size` auf dem Server ≠ `server_size` = „auf dem Server verändert“), `current`, `recreate` (Treffer `isFile` oder `relPath` mit mehr als drei Ebenen – dorthin kann `/api/upload` nicht schreiben), `not_released`; dazu `server_only` für nicht zugeordnete Hörbücher der Bibliothek. Ohne Abfrage (`items=None`): `unknown`.
* **Ausführen** (`execute`): `update` → Upload in den **vorhandenen** Ordner (`parts_from_rel_path(relPath)` – auch wenn Sender/Thema inzwischen anders sind), `POST /api/items/:id/scan`, Metadaten. `new` → Upload, dann `wait_for_item`: Bibliothek abfragen; nach 6 s ohne Treffer `POST /api/libraries/:id/scan` (antwortet sofort, Scan läuft weiter), Abbruch nach 90 s mit verständlicher Meldung. `recreate` nur für vom Nutzer angehakte Namen: `DELETE /api/items/:id?hard=1`, dann wie `new`. Fehler je Hörbuch werden gesammelt, die übrigen laufen weiter. Danach Abgleichsdaten speichern.
* **Ersetzen ab ABS v2.39** (seit 0.4.0): Bis v2.38 überschrieb `/api/upload` immer (`fs.rename`) und ignoriert das Feld `overwrite`. Ab v2.39 antwortet ABS ohne `overwrite=true` mit 409 (`code: UPLOAD_PATH_EXISTS`); mit dem Feld verlangt es `update` **und** `delete`, sonst 403. `execute` setzt es nur bei `update`, nie bei neuen Hörbüchern. Vor dem Ersetzen ergänzt `AbsTab._ensure_replace_rights` die Rechte eines älteren Upload-Benutzers über den Admin-Client. Admin-Konten (außer root) haben `delete` standardmäßig nicht; die Fehlermeldung nennt die nötigen Rechte.
* **ABS v3** entfernt den alten Benutzer-Token (`user.token`, „legacy API token“). tv2m4b nutzte ihn nie: Anmeldung über `accessToken`, danach nur API-Schlüssel – auch für den Upload-Benutzer. Der Weg an Cloudflare vorbei ist nicht betroffen.
* **Upload** (`AbsClient.upload`): `multipart/form-data` mit `title`, `author`, `series`, `library`, `folder` und der Datei; gestreamt über `_ProgressReader` (meldet Fortschritt, bricht bei `cancel` mit `UploadCancelled` ab). Lese-Zeitlimit 600 s (der Server antwortet erst nach dem Verschieben).
* **Reiter**: *Abgleichen* (Bibliothek abfragen, Plan zeigen), *Freigegebene übertragen* (frisch abgleichen → `RecreateDialog` für `recreate`, Standard: nicht zulassen → `execute` im Hintergrund mit Fortschritt und *Abbrechen* → Bibliothek neu abfragen). Metadaten der Dateien werden je (Name, Änderungszeit) zwischengespeichert.

## 6. Metadaten (`tagging.py`)

| Atom | Inhalt |
|---|---|
| `©nam` | Titel der Sendung bzw. Gruppentitel |
| `©alb` | Album, je nach Einstellung `album_field` (siehe unten); Vorgabe: Titel |
| `©grp`, `tvsh` | Thema. **Maßgebliche Quelle** für das Thema beim Lesen (`topic_from_tags`) |
| `©ART`, `aART`, `©wrt`, `tvnn` | Sender |
| `©day` | Sendedatum (frühestes bei Serien) |
| `©gen` | „Hörbuch“ |
| `stik` | 2 (Hörbuch) |
| `desc` / `ldes` | Beschreibung kurz (≤ 255) / lang (bei Serien: alle Folgen) |
| `©cmt` | Sender, Thema, je Folge Titel + Sendezeit + Link, Erstellungsdatum, Programmversion |
| `©lyr` | Transkript (bei Serien mit Zwischenüberschriften) |
| `©too` | `tv2m4b <Version>` |
| `covr` | [Cover mit Text, weitere Bilder der Mediathek-Seite quadratisch (max. 8)] |
| `----:com.tv2m4b:mvw_ids` | MediathekViewWeb-IDs (für „✓ schon archiviert“) |
| `----:com.tv2m4b:source_urls`, `video_urls`, `subtitle_urls` | Quellen |
| `----:com.tv2m4b:original_video` | JSON mit ffprobe-Daten der Originalvideos |
| `----:com.tv2m4b:download_date` | Erstellungsdatum |

### Album-Feld (`album_field`, `tagging.album_value`)

Player zeigen `©alb` meist an erster Stelle. Bis 0.2.3 stand dort das Thema, das oft nur eine allgemeine Sendereihe ist. Seit 0.2.4 ist es einstellbar (INI `[metadata] album_field`, GUI: Einstellungen → Metadaten → „Album-Feld enthält“, Liste `tagging.ALBUM_MODES`):

| Schlüssel | GUI-Text | `©alb` = | Sonderfälle |
|---|---|---|---|
| `titel` (Vorgabe) | Titel (empfohlen) | Titel bzw. Serientitel (`Pipeline.series_title`) | ohne Titel: Thema |
| `thema` | Thema / Sendereihe (wie bis Version 0.2.3) | Thema | ohne Thema: Titel |
| `thema_titel` | Thema: Titel | `f"{Thema}: {Titel}"` | Thema leer oder (ohne Groß-/Kleinschreibung) schon im Titel enthalten → nur Titel |

Ungültige INI-Werte werden beim Laden auf `titel` gesetzt; unbekannte Schlüssel behandelt `album_value` wie `titel`.

**Abhängigkeiten** (geprüft, dass nichts anderes `©alb` als Thema liest):

* **Cover**: `Pipeline._cover_content` baut `CoverContent` (Titel, Thema, Fußzeile, Plakette) direkt aus den `Episode`-Daten und speichert es als `----:com.tv2m4b:cover_content`. Der Cover-Editor liest dieses Paket, nicht `©alb`. Nur `cover.package_from_legacy` (Dateien ohne Paket) liest Tags. Es nutzt jetzt `topic_from_tags`: `©grp` → `tvsh` → `©alb` (Letzteres nur für fremde bzw. sehr alte Dateien).
* **Dateiname** (`naming.output_path`), **Serienerkennung** (`series.py`) und **„✓ schon archiviert“** (`mvw_ids`) arbeiten mit `Episode.topic` bzw. IDs und sind unabhängig vom Album-Feld.

**Umstellen vorhandener Dateien** (`tagging.update_album(path, mode)`): alle Hörbücher über Einstellungen → „Auf vorhandene Hörbücher anwenden …“ (`SettingsTab.apply_album_field(str)` → `MainWindow._apply_album_field` → `ArchiveTab.update_album_field(selected_only=False, mode=…)` mit der im Auswahlfeld gewählten, ggf. noch nicht gespeicherten Variante; Fortschritt im Archiv), die markierten über das Kontextmenü im Archiv. Einzelne Dateien von Hand: Metadaten-Dialog, Album → „Vorschlag“ (`tagging.album_value` aus den Feldern Titel/Thema). Titel aus `©nam`, Thema über `topic_from_tags`. Fehlen `©grp` oder `tvsh`, werden sie vorher mit dem Thema ergänzt (`setdefault`), damit das Thema nicht verloren geht, wenn `©alb` überschrieben wird. Ist der neue Wert gleich dem alten, wird die Datei nicht gespeichert. Rückgabe `(alt, neu)`, protokolliert. Läuft über `run_in_background` mit Fortschrittsbalken; Fehler einzelner Dateien werden gesammelt, statt abzubrechen.

**Beispiel** (ARTE, Thema „Geschichte - Das 20. Jahrhundert“, Titel „Durch Mord zur absoluten Macht - Hitler dezimiert die SA (Audiodeskription)“):

| Modus | `©alb` | `©grp` / `tvsh` |
|---|---|---|
| `titel` | Durch Mord zur absoluten Macht - Hitler dezimiert die SA (Audiodeskription) | Geschichte - Das 20. Jahrhundert |
| `thema` | Geschichte - Das 20. Jahrhundert | Geschichte - Das 20. Jahrhundert |
| `thema_titel` | Geschichte - Das 20. Jahrhundert: Durch Mord zur absoluten Macht - Hitler dezimiert die SA (Audiodeskription) | Geschichte - Das 20. Jahrhundert |

Die vollständige Feldbelegung dieses Beispiels mit Begründung je Feld steht im Benutzerhandbuch, Abschnitt „Metadaten im Hörbuch“.

### Reiter „Alle Felder“ (`tagging.read_metadata`)

* **Ausgeblendet** (`_HIDDEN`): die sechs Cover-Paket-Felder (`cover_*`, `collage_sources`), `mvw_ids` (intern weiter in `FileMetadata.mvw_ids`) und `com.apple.iTunes:iTunSMPB`. Ebenso jedes Freiform-Feld, dessen Datentyp nicht UTF-8/16 ist oder das nach Binärdaten aussieht (JPEG/PNG-Signatur oder mehr als 2 % Steuerzeichen). Die Bytes werden dabei **nicht** in Text umgewandelt.
* **Zusammengefasst**: Cover-Paket → „n Vorschläge, n Ausgangsbilder, n Collagebilder (Größe)“; `original_video` (JSON) → eine Zeile pro Folge.
* **Umbenannt**: `source_urls` → Mediathek-Seite, `video_urls` → Video-Quelle, `subtitle_urls` → Untertitel-Quelle, `download_date` → Erstellt am.
* **Begrenzt**: Werte auf 20 000 Zeichen, Transkript auf 500 000 Zeichen (in `FileMetadata.transcript`, nicht in der Tabelle). Die Tabelle zeigt je Feld eine Zeile mit max. 300 Zeichen (`TABLE_CHARS`), ohne Zeilenumbruch und ohne `resizeRowsToContents`. Der volle Wert erscheint im Detailfeld bei Auswahl.
* Hintergrund: In 0.1.0 wurden die Cover-Binärdaten (mehrere MB) als Text in die Tabelle geschrieben → Beachball. Jetzt: Lesen etwa 7 ms, Dialog etwa 0,25 s.
* Qt-Hinweis: In Beschriftungen von Knöpfen, Reitern, Menüs und Gruppen ist `&` ein Tastenkürzel-Zeichen. Deshalb wird „und“ geschrieben.

### Metadaten bearbeiten (`editing.py`, `gui/metadata_dialog.py`, seit 0.2.7)

Der frühere Dialog „Metadaten und Bilder anzeigen“ (`archive_tab.MetadataDialog`) steht jetzt in `gui/metadata_dialog.py` und ist bearbeitbar. `archive_tab` importiert `MetadataDialog`, `ImageViewer` und `TABLE_CHARS` von dort (ältere Importe funktionieren weiter). Reiter: *Metadaten* (Formular), *Alle Felder* (wie oben, nur lesen), *Cover und Bilder*, *Kapitel*, *Transkript*.

**Bearbeitbare Felder** (`editing.EDITABLE_FIELDS`, kuratiert): `©nam` Titel, `©alb` Album, `©ART` Interpret, `aART` Albuminterpret, `©wrt` Komponist/Sprecher, `©grp` Thema, `©day` Datum, `©gen` Genre, `desc` Kurzbeschreibung (seit 0.2.8), `ldes` Beschreibung (mehrzeilig), `©cmt` Kommentar (mehrzeilig). Alles andere – v. a. `----:com.tv2m4b:*` (`mvw_ids`, Cover-Paket, `cover_cache_id`, Original-Video) – ist schreibgeschützt; `apply_tags` lehnt fremde Schlüssel mit `ValueError` ab. Grund: „✓ schon archiviert“, Serienerkennung und Cover-Editor hängen daran.

* **Spiegelungen** (`editing.apply_tags`): `©grp` → auch `tvsh` (beide liest `topic_from_tags`). Leerer Wert = Feld (samt Spiegel) löschen.
* **Kurzbeschreibung** `desc`: wird beim Speichern einzeilig gemacht (`short_description`: Leerraum zusammengefasst). Das MP4-Atom ist **technisch nicht begrenzt**; 255 Zeichen (`DESC_MAX`) sind eine iTunes-Konvention, an die sich v. a. Apple-Player halten. Seit 0.2.9 bildet `auto_short_description` daraus den **vollen** Text der Beschreibung; `shorten_description` kürzt auf Wunsch (`textwrap.shorten(…, 255)`, dieselbe Kürzung wie `tagging.write_tags` beim Erstellen). Ändert sich `ldes` und ist `desc` *nicht* unter den Änderungen, setzt `apply_tags` den vollen Text. Im Dialog geschieht das live: Die Kurzbeschreibung folgt der Beschreibung, bis der Nutzer sie selbst ändert oder kürzt (`_desc_touched`); „Aus Beschreibung“ setzt das zurück. Beim Laden gilt sie als „folgend“, wenn sie dem vollen oder dem auf 255 gekürzten Text entspricht. Zeichenzähler im Feldnamen, orange mit „(Apple zeigt 255)“ darüber; „Auf 255 Zeichen kürzen“ nur dann aktiv.
* **Prüfung** (`editing.validate`): Titel nicht leer; `©day` leer, `JJJJ`, `JJJJ-MM` oder `JJJJ-MM-TT`. Die Länge der Kurzbeschreibung ist seit 0.2.9 kein Fehler mehr, nur ein Hinweis.
* **Dateiname und Cover** bleiben bei Titeländerung unverändert (Entscheidung des Nutzers): Ein neuer Name wäre auf WebDAV eine zweite Datei neben der alten. Den Cover-Text ändert der Cover-Editor.
* **Album „Vorschlag“**: `QPushButton` mit Menü; je Modus aus `tagging.ALBUM_MODES` der Wert `album_value(mode, Thema-Feld, Titel-Feld)`, der Modus der Einstellung ist markiert.
* **Zustand**: Ausgangswerte (`_orig`) sind die Feldinhalte, wie sie **direkt nach dem Laden angezeigt** werden (gefüllt aus `editing.read_fields`), nicht der Rohtext der Datei: `QPlainTextEdit` gibt geschützte Leerzeichen, `\r\n` und U+2028/2029 verändert zurück, sodass solche Beschreibungen bis 0.4.0 schon beim Öffnen als geändert galten. `changed_fields()` vergleicht ohne Rand-Leerraum, Kapiteltitel ebenso; unberührte Felder werden nie neu geschrieben. Geänderte Felder/Reiter tragen „● “ und fetten Text, `setWindowModified` (Fenstertitel `[*]`), „Speichern“/„Änderungen verwerfen“ nur bei Änderungen aktiv. Nach dem Speichern lädt `reload_after_save()` neu; scheitert das, wird der angezeigte, also gespeicherte Stand als Ausgangswert übernommen (Felder und Kapiteltabelle), der Fehler protokolliert und gemeldet – sonst galt das Gespeicherte weiter als „ungespeichert“ und „Speichern“ in der Rückfrage schlug erneut fehl (Rückmeldung zu 0.2.15). `done()` ist überschrieben: bei ungespeicherten Änderungen Rückfrage Speichern/Verwerfen/Abbrechen („Speichern“ speichert und schließt); der Text listet `unsaved_summary()` (Feldnamen, Kapitelnummern), dieselbe Liste geht ins Protokoll (`Schließen mit ungespeicherten Änderungen: …`).
* **Offene Zelleingabe** (seit 0.2.10): Auf macOS nehmen Knöpfe beim Klick keinen Fokus, ein Zelleditor bleibt also offen und hält getippten Text, der noch nicht im `QTableWidgetItem` steht. `commit_open_edit()` übernimmt ihn (`commitData` + `closeEditor` für jeden nicht ausgeblendeten `QLineEdit` im Viewport – `isHidden`, nicht `isVisible`, damit auch ein Editor auf dem verdeckten Reiter zählt). Aufgerufen in `is_dirty`, `save`, `replace_in_titles`, `clear_column`, `restore_defaults`. Vorher ignorierte „Speichern“ solchen Text und verwarf ihn beim Neuladen.
* **Eingabetaste**: alle Knöpfe `autoDefault = False`; `keyPressEvent` schluckt Return/Enter, die ein einzeiliges Feld durchreicht. Sonst wurde das Menü „Vorschlag“ automatisch Standardknopf (bzw. als Standard „Speichern“ beim Ersetzen mit ausgelöst). `returnPressed` von *Suchen* und *Ersetzen durch* → `replace_in_titles`. Speichern zusätzlich per `QKeySequence.Save` (⌘S).
* **Kapitel**: Titelspalte editierbar (`DoubleClicked | EditKeyPressed | SelectedClicked`), Originaltitel in `UserRole`, geänderte fett. „In allen Titeln ersetzen“: `re.escape` + `IGNORECASE`, danach Mehrfach-Leerzeichen zusammengefasst und getrimmt.
* **Kapitel-Reiter** (seit 0.2.8): Spalten Bild | Start | Titel | Bildtext oben | Bildtext unten (`C_IMAGE … C_BOTTOM`), daneben eine Live-Vorschau (`QSplitter`, 320 pt). Je Bildtext-Zelle steht in `UserRole` der Text, der im Bild steht (vermerkt) bzw. bei älteren Dateien die angenommene Vorbelegung, in `KNOWN_ROLE`, ob er vermerkt ist.
  * **Nur geänderte Bilder** (`changed_images`): Zeile mit Bild, deren (oben, unten) von `UserRole` abweicht; bei älteren Dateien mit „Alle Bilder neu beschriften“ (`legacy_btn`) alle. `chapter_edit()` liefert `ChapterEdit(titles, images={Zeile: (oben, unten)}, record)`; `record` (`CaptionRecord`) enthält für neu erzeugte und schon vermerkte Zeilen die Texte, sonst `null`, plus `pad` und Folgentitel.
  * **Folgen** (wie bei der Kurzbeschreibung): Ändert sich der Hörbuchtitel (`©nam`/`©grp` → `editing.caption_title`), werden Bildtexte oben, die der Vorbelegung mit dem alten Titel entsprachen, auf die neue gesetzt (`_last_book_title`). Ändert sich ein Kapiteltitel, folgt unten, wenn er der Vorbelegung mit dem alten Titel entsprach (`PREV_ROLE`); bei Serien ist die Vorbelegung der Folgentitel und ändert sich dadurch nicht.
  * **Live-Vorschau** (`update_image_preview`, entprellt über `QTimer` 150 ms): `render_strips` auf das aktuelle Bild der Zeile, wenn es neu erzeugt würde, sonst das unveränderte Bild; darunter Hinweise (neu beschriftet / unverändert / zu lang / kein Rand).
  * **Markierung** (`_mark_caption`): fett = geändert, orange + Tooltip = `strip_text_fits` falsch.
  * **Suchen und Ersetzen** mit Spaltenwahl (`replace_col`: Titel, oben, unten, alle).
  * **Knöpfe unter der Tabelle** (seit 0.2.9): „Texte aus Metadaten neu generieren“ = `restore_defaults` für alle Zeilen (nur Bildtexte, Kapiteltitel bleiben); „Spalte leeren“ je Spalte (`clear_column`, nur bearbeitbare Zellen), auch per Rechtsklick auf die Spaltenüberschrift (`header_menu`). Ohne Kapitelbilder sind die Bildtext-Knöpfe aus.
  * **Kontextmenü** zusätzlich: Bildtext oben/unten bearbeiten, Bildtexte kopieren, Vorbelegung wiederherstellen (Zeile bzw. alle, `restore_defaults`).
* **Neu erzeugen** (`cover.render_strips(jpeg, top, bottom, pad, regenerate=True)`): Kapitelbilder entstehen mit `imaging.square` (Standbild mittig, oben/unten eine weichgezeichnete, abgedunkelte Vergrößerung desselben Bildes). Aus dem Kern wird mit `imaging.square(kern, size=w)` ein frisches Quadrat gebaut und dessen **beide Streifen** zurückkopiert – alte Schrift und „S1·E2“ verschwinden –, dann `_draw_caption` oben und unten. Der Kern bleibt pixelgleich, eine JPEG-Generation (Qualität 88) kommt hinzu. Nicht quadratische Bilder und Bilder ohne Rand (< 8 %) bleiben unverändert. Gewählt statt „Originale in den Cover-Daten speichern“: funktioniert auch für vorhandene Hörbücher, auf anderen Macs und nach dem Aufräumen, ohne Zusatzspeicher. Test: Streifen nach dem Leeren ≈ unbeschriftetes Bild (mittlere Abweichung < 3), Kern < 2, Randerkennung auch mit Schrift oben und unten.
* **Sicheres Speichern** (`editing.save(path, changes, ChapterEdit, report)`), im Hintergrund (`run_in_background`). `MetadataDialog._run_save` wartet mit einer `QEventLoop` auf das **Ergebnis**; der modale `QProgressDialog` (ohne Abbrechen) erscheint erst nach `PROGRESS_DELAY` = 300 ms und wird nur nach der Schleife geschlossen. **Nicht auf `progress.exec()` zurückbauen**: `QProgressDialog.setValue` verarbeitet selbst Ereignisse; trifft die Fertig-Meldung dabei ein, geht ein `close()`/`quit()` für die äußere Schleife unter macOS verloren und `exec()` kehrt nie zurück – die Datei war gespeichert, der Dialog fragte aber endlos weiter (bis 0.4.0). Die Rückrufe legen den Stand deshalb nur ab; ein 50-ms-Zeitgeber zeigt ihn an und beendet die Schleife. `_saving` sperrt währenddessen erneutes Speichern und Schließen. Ablauf:
  1. Kopie `.<name>.bearbeiten.tmp` im Archivordner: ohne neue Kapiteltitel/-bilder per `cp -c` (APFS-Klon, sofort; Rückfall `shutil.copyfile`), sonst `mp4chapters.write_chapters(Datei → Kopie)` mit gelesenen Startzeiten, neuen Titeln und nur für die Zeilen in `ChapterEdit.images` neu erzeugten Bildern (Bildgröße aus dem ersten Bild).
  2. `shutil.copymode`, dann Tags in der Kopie per mutagen (`apply_tags`, ggf. `chapter_captions.write`).
  3. `os.replace` (atomar), `os.utime` (neue Änderungszeit → WebDAV-Abgleich „geändert“).
  4. `finally`: Kopie löschen. Bei jedem Fehler bleibt die Archivdatei bytegleich (Test).
* **Cover-Button**: `MetadataDialog(edit_cover=…)` erhält `ArchiveTab.edit_cover_for(path, parent)` (gleicher Cover-Editor wie im Archiv, Elternfenster ist der Dialog). Nach dem Speichern im Editor werden nur *Cover und Bilder* und *Alle Felder* neu geladen; ungespeicherte Formulareingaben bleiben. Da `editing.save` immer den aktuellen Dateistand liest und nur geänderte Felder schreibt, gibt es keinen Konflikt mit dem vom Editor geschriebenen `covr`/Cover-Paket.
* Nach dem Schließen lädt das Archiv neu, wenn etwas gespeichert wurde (`saved_any`).

### Kontextmenüs und Zwischenablage (`gui/widgets.py`)

* `copy_text`, `copy_image` (`QImage.fromData` → `clipboard().setImage`), `save_image_as` (Speicherdialog, Vorschlag `~/Downloads/<Name>.jpg|png`, Name über `safe_filename`).
* Menüs: Metadaten-Dialog (`all_fields_menu`, `cover_menu`, `chapter_menu`, Rechtsklick im `ImageViewer`), Archiv (`build_context_menu`: Dateiname/Pfad kopieren, Album-Feld), Suche (Titel / Mediathek-Adresse kopieren), Warteliste (Titel kopieren). Aufbau jeweils getrennt vom Anzeigen (testbar).
* **Deutsche Qt-Texte** (`install_german_translation`, aufgerufen in `gui/app.py`): `QTranslator` lädt `qtbase_de.qm` aus `QLibraryInfo.path(TranslationsPath)`. Dadurch zeigen die eingebauten Kontextmenüs der Textfelder und Standardknöpfe (`QMessageBox`) Deutsch. PyInstaller bündelt die Datei unter `Contents/Resources/PySide6/Qt/translations/` (geprüft); fehlt sie, nur Warnung im Protokoll.

### Fensterbreite (seit 0.2.7)

Qt lässt ein Fenster nie schmaler werden als die breiteste Zeile aller Reiter (`minimumSizeHint`). Bis 0.2.6 waren das im Archiv 7 Knöpfe in einer Zeile → **1592 Punkt**, breiter als ein MacBook Air 13″ (1470, mit „Größerer Text“ 1024). Jetzt:

* Archiv: `QGridLayout` mit zwei Spalten zu je zwei Knöpfen (Metadaten/Finder, Cover gestalten/Cover-Daten aufräumen) und einem Hinweis; die WebDAV-Knöpfe stehen seit 0.2.12 im Reiter WebDAV (eine Zeile: Abgleichen, Hochladen, Abbrechen, Zusammenfassung mit Mindestbreite 1). Der Knopf „Album-Feld aktualisieren …“ entfällt (Einstellungen, Kontextmenü, Dialog).
* Warteliste: Aktionsleiste als zweizeiliges Raster; die Zusammenfassung oben rechts hat Mindestbreite 1 (wird bei sehr schmalem Fenster abgeschnitten, voller Text im Tooltip).
* Suche: Filter (Laufzeit + 4 Optionen) als zweizeiliges Raster.
* Ergebnis (macOS-Stil, macOS 26): Fenster mindestens **809** Punkt (Suche 722, Warteliste 718, Archiv 803). Startgröße 1250 × 850, begrenzt auf den verfügbaren Bildschirm; der Metadaten-Dialog ebenso (`_fit_to_screen`).
* Test `tests/test_layout.py`: jeder Reiter und das Fenster < 1000 Punkt; Archiv-Knöpfe untereinander.
* Seit 0.3.0 kommt links die Seitenleiste (196 Punkt) hinzu; `tests/test_theme.py` prüft mit eingeschaltetem Stylesheet: Seite + Seitenleiste < 1000 Punkt.

### Gestaltung (`gui/theme.py`, seit 0.3.0)

Alle Gestaltungsentscheidungen stehen in einem Modul; die Reiter setzen nur **Rollen**, keine Farben.

* **Tokens** (`Tokens`, `LIGHT`, `DARK`): Fenster-, Karten-, Seitenleisten-Grund, Linien, Text, Nebentext, Erfolg/Warnung/Fehler und getönte Hintergründe für Hinweis-Bänder. `tokens()` wählt nach der Helligkeit des Fenstergrunds der Palette (folgt dem macOS-Erscheinungsbild). Kontrast nach WCAG AA: Nebentext ≥ 4,5 : 1 auf allen Gründen (geprüft in `test_theme.py`); das frühere `color: gray` lag bei ~3,7 : 1. Raster: Abstände 4/8/12/16/24, Radien 6 (Bedienelemente) bzw. 10 (Karten).
* **Akzentfarbe**: `QPalette.ColorRole.Accent` (Systemakzent). *Nicht* `Highlight` – das ist auf dem Mac die blasse Textauswahlfarbe (#A5CDFF). Grafit/ohne Sättigung → macOS-Blau.
* **Stylesheet** (`stylesheet()`, gesetzt von `apply_theme(app)` in `gui/app.py`): Knöpfe flach mit feinem Rand und sichtbarem Fokusrahmen; `role="primary"` bzw. Standardknopf eines Dialogs (`:default`) in Akzentfarbe, `role="destructive"` mit roter Schrift; gesperrte Hauptknöpfe sehen aus wie andere gesperrte Knöpfe (blasses Blau mit Weiß wäre unlesbar). `QGroupBox` als Karte mit fettem Titel darüber. `QLabel[role=hint|count|pageTitle|pageSubtitle|banner]`, Bänder mit `tone=info|warning|danger|success|quiet`. Eingabefelder, Auswahllisten, Zahlenfelder und Häkchen bleiben nativ (macOS-Stil). Ein `_ThemeWatcher` setzt das Stylesheet bei Wechsel Hell/Dunkel neu (`styleHints().colorSchemeChanged` und `ApplicationPaletteChange`).
* **Symbole** (`icon(name, role)`): 32 schlichte Liniensymbole (24 × 24, Strich 1,8), mit `QPainter` gezeichnet über eine eigene `QIconEngine` – Farbe wird erst beim Zeichnen bestimmt (Textfarbe, gedimmt wenn gesperrt, Auswahl-Textfarbe in markierten Zeilen, `on_accent` weiß für Hauptknöpfe). Ersetzt alle Emoji in Navigation und Knöpfen (🔍 📋 📚 ☁️ 🎧 ⚙️ 🎨 🎲 🖼 ▶ ■ ↻ ↶ ⇪); keine SVG-Dateien, kein QtSvg nötig.
* **Navigation** (`PageStack`): `QListWidget` als Seitenleiste mit Abschnitten (nicht anwählbar) + `QStackedWidget`. Einträge zeichnet `SidebarDelegate` selbst (Symbol, Text, Zähler-„Pille“, Auswahl in Akzentfarbe) – gleich auf allen macOS-Versionen (vgl. Häkchen-Delegate). Jede Seite bekommt einen `PageHeader` (Titel + ein Satz). Schnittstelle wie `QTabWidget` (`addTab`, `count`, `widget`, `tabText`, `indexOf`, `currentIndex/Widget`, `setCurrentIndex/Widget`, `currentChanged`); `widget(i)` liefert die Seite selbst, nicht den Rahmen mit Kopf. `set_badge(seite, text, tone, tip)`: Warteliste zeigt offene Hörbücher bzw. rot die Zahl mit Fehlern (`QueueTab.counts_changed`). Menü *Darstellung*: ⌘1 … ⌘6.
* **Leerzustände** (`EmptyState(view, icon, titel, text)`): Kind des Viewports, für Mausklicks durchlässig; blendet sich über die Modellsignale (`rowsInserted/Removed`, `modelReset`, `layoutChanged`) selbst ein und aus. `_fit` passt den Hinweis an die Höhe an (seit 0.5.2): Text bis 460 Punkt breit, sonst volle Breite, dann ohne Symbol, zuletzt nur der Titel. In Suche (nach erfolgloser Suche „Keine Treffer“), Warteliste, Archiv, WebDAV, Audiobookshelf.
* **Zustandstexte** (`status_html(kind, text)`): Form + Farbe (✓ / ✕ / !), nie Farbe allein; ersetzt ✅ ❌ ⚠️ in den Formularen (ABS, Werkzeuge). Tabellen-Zustandstexte aus `abs_sync`/`webdav_tab` bleiben unverändert.
* **Einstellungen**: `SettingsTab` ist jetzt ein `QWidget` mit Scrollbereich (Lesebreite ≤ 900 Punkt) und fester Fußleiste (*Einstellungen speichern* + Anzeige ungespeicherter Änderungen: `is_dirty()` vergleicht `_collect()` mit `settings`; `settings` ist eine Eigenschaft, damit auch Zuweisungen aus dem Hauptfenster die Anzeige nachführen). Alle Formulare über `widgets.form_layout`, Beschriftungen rechtsbündig mit gleicher Spaltenbreite, Zahlenfelder ≤ 150, Auswahllisten ≤ 460 Punkt. Speichern ohne Meldungsfenster (Rückmeldung in der Fußleiste und Statuszeile).
* `tighten(seite)` vereinheitlicht die Innenabstände der Karten (der macOS-Stil gibt Layouts in Gruppen ~20 Punkt Rand).

### Erster Start, Über-Dialog, Projekt-Link (seit 0.3.1)

* **Programmstart** (`gui/app.py`): `QApplication`, Übersetzung, Stylesheet und Symbol werden jetzt **vor** dem Anlegen der Ordner eingerichtet. Fehlt `tv2m4b.ini` im Basisordner (erster Start nach der Installation, gelöschte INI, App in neuen Ordner verschoben), zeigt `welcome_dialog.run_first_start` den Willkommensdialog; danach `ensure_dirs()`, INI schreiben, Protokoll einrichten.
* **Willkommensdialog** (`WelcomeDialog`): `QStackedWidget` mit drei Seiten (Willkommen mit Translocation-Warnung, Ordner, Kurzanleitung + Haftungsausschluss). Vorbelegung `DEFAULT_DIRS` = `~/Documents/tv2m4b/{archiv,arbeit,logs}`; `~` bleibt in der INI stehen und wird von `Settings.resolve` (`expanduser`) aufgelöst. *Überspringen*, *Fertig* und Fenster schließen liefern über `result_settings()` immer gültige Ordner (leere Felder → Vorschlag). `PathEdit._choose` beginnt im eingetragenen Ordner.
* **Über-Dialog** (`gui/about_dialog.py`, ersetzt `QMessageBox.about`): Kopf mit Symbol, Version und Link; Reiter *Über*, *Lizenzen* (Tabelle aus `legal.COMPONENTS`), *Haftungsausschluss*; Knöpfe *Projektseite*, *Fehler melden …* (`legal.ISSUES_URL`), *Diagnose kopieren* (`diagnostics()`: Version, macOS, Qt/PySide/Python, gebündelt/Translocation, Basis- und Archivordner, Werkzeuge, letzte 80 Protokollzeilen). Die `QAction` hat `MenuRole.AboutRole` → im Programm-Menü „tv2m4b“.
* **Einstellungen**: Karte *Über tv2m4b* mit Version, klickbarem Projekt-Link (`legal.PROJECT_URL`), Lizenz und Knopf → Signal `about_requested` → `MainWindow._about`.
* **Fehlervorlage**: `.github/ISSUE_TEMPLATE/fehlerbericht.yml` (GitHub-Issue-Formular: was passiert, Schritte, Bereich, Diagnose, macOS, Bildschirmfotos).

### Cover-Editor: Regler nie im Bild (0.3.1)

Im Bilder-Dialog (`ImagePickerDialog`) stauchte Qt die Rasterfelder (`SlotWidget`: Bild + drei Regler), wenn die Fensterhöhe nicht reichte (z. B. 270 statt 279 Punkt) – der Regler „links ↔ rechts“ rutschte ins Bild. Jetzt: `SlotWidget`-Layout mit `SetFixedSize` (nicht stauchbar) und das Raster in einem `QScrollArea` (bei Platzmangel wird gescrollt). Allgemeiner **Überlappungstest** `tests/layout_check.overlaps(root)`: prüft für jedes sichtbare Widget mit Layout, ob sich zwei verwaltete Geschwister überschneiden (`QStackedLayout` ausgenommen); angewandt auf alle Seiten des Hauptfensters (normal und 1000 × 700), Willkommens- und Über-Dialog, Cover-Editor und den Bilder-Dialog in allen 11 Rasterarten bei 860 und 600 Punkt Höhe. Gegenprobe: Mit dem Stand 0.3.0 schlägt der Test fehl.

### Ausschnitt-Rahmen und bearbeitbare automatische Wahl (`gui/crop_frame.py`, seit 0.3.2)

* **`CropFrame`** ersetzt die drei Mini-Regler je Rasterfeld (`SlotWidget` ist nur noch die Bildfläche) und die Regler ↔/↕ des Einzelbilds im Haupteditor (`single_fx`/`single_fy` bleiben unsichtbar als Wertespeicher, `single_zoom` sichtbar zur Feinjustage). Er zeigt das ganze Bild (`QImage`) und den Ausschnitt in Bildpixeln – Geometrie identisch mit `cover._crop_box`/`crop_cell` (Art `"cell"`, Rahmen immer im Bild) bzw. `compose_single` (Art `"single"`: Quadratseite `max(w, h)/zoom`, bei Spielraum `(Bild − Rahmen) · f`, sonst mittig; der Bereich außerhalb des Bildes ist schraffiert). Bedienung: Rahmen ziehen, Ecke ziehen (Gegenecke fest, Zoom = Grundbreite / neue Breite), Klick daneben (Rahmen dorthin), Rad (Zoom um die Mitte), Doppelklick/0 (zurücksetzen), Pfeile/±. Signal `changed(fx, fy, zoom)` nur bei Bedienung; `set_values` ohne Signal. Zeichnung mit `QPainter` (Abdunkeln per `QPainterPath.subtracted`, Rahmen weiß mit dunkler Kontur, Eckwinkel, Drittel-Linien beim Ziehen, Fokusrahmen in Akzentfarbe).
* **`CollageGrid`**: Klick auf ein Feld (`GridSlot.mouseReleaseEvent` ohne Ziehen) → `select(k)`; das gewählte Feld hat einen Akzentrahmen, rechts davon Rahmen (300 × 300), Zoom-Regler, *Zurücksetzen*, Hinweis. `_sync_crop` versorgt den Rahmen nach jedem `_refresh`.
* **Automatische Wahl sofort bearbeitbar**: `cover.collage_pool_refs` liefert Verweise auf genau die Bilder von `collage_pool` (neue Verweisart **„k:i“** = `content.collage[i]`, aufgelöst von `resolve_ref`). `CollageGrid.current_refs()` = manuelle Belegung oder `auto_refs()`; `filled(k)` gilt für beide. `_manual()` übernimmt beim ersten Bearbeiten (`_store`, `set_slot`, `swap` …) die automatische Wahl statt alle Felder zu leeren. `fill_next` ersetzt ohne freies Feld das gewählte. Ohne Bearbeitung bleibt das Raster automatisch (Ergebnis `*_refs == []`).

### Ordner-Vorschlag bei iCloud (`app_paths.documents_in_icloud`, seit 0.3.2)

„Dokumente“ gilt als synchronisiert, wenn `~/Library/Mobile Documents/com~apple~CloudDocs/Documents` existiert oder `defaults read com.apple.finder FXICloudDriveDesktop` = 1 liefert (Fehler → nein). Dann schlägt `welcome_dialog.default_dirs()` `ICLOUD_DIRS` vor (`~/Music/tv2m4b`, `~/Library/Application Support/tv2m4b/arbeit`, `~/Library/Logs/tv2m4b`) und der Dialog erklärt das in einem Band; sonst `DEFAULT_DIRS` in `~/Documents/tv2m4b`.

### Sicheres Löschen (`safe_fs.py`, seit 0.3.3)

Anlass: Veröffentlichungs-Check, Kriterium A1. Die Cover-Kennung (`----:com.tv2m4b:cover_cache_id`) wurde aus der M4B-Datei gelesen und ungeprüft zum Ordnernamen im Cover-Speicher; `cover_cache.write` löschte darunter `sources/`, `collage/`, `frames/`, `variants/`. Eine präparierte Datei mit Kennung `../../…` hätte so außerhalb löschen können; ebenso eine manipulierte Gruppen-Kennung in `queue.json` (`arbeit/groups/<id>`).

* `is_safe_id`: Kennungen, die zu Ordnernamen werden, nur `[0-9a-f]{8,40}`. Geprüft in `cover_cache.read_cache_id`/`read`/`write` (ungültig → verworfen bzw. `ValueError`), `cover.read_package` (ungültig → leer, beim Speichern neue Kennung) und `models.group_from_dict` (ungültig → neue Kennung).
* `remove_tree(path, base)`: löscht nur, wenn `path` nach `resolve()` (`..` und symbolische Verknüpfungen aufgelöst) echt unterhalb von `base` liegt – nie `base` selbst; sonst Warnung im Protokoll. Alle `rmtree`-Aufrufe in `pipeline.py` und `cover_cache.py` laufen darüber (Basis: Arbeitsordner, Sendungsordner bzw. Cover-Speicher).
* Test `tests/test_safe_fs.py` mit präparierter M4B-Datei, manipulierter Warteliste und symbolischer Verknüpfung.

### Projektseite (GitHub Pages, `site/` → `docs/`)

Statische Seiten für `https://cgdd-code.github.io/tv2m4b-pub/`, gebaut mit **`scripts/build_site.py`** aus den Quellen in `site/`. **Die `index.html`-Dateien und `sitemap.xml` in `docs/` nie von Hand ändern** – sie werden überschrieben. Von Hand gepflegt werden `site/*.html`, `docs/styles.css` und `docs/assets/app.js`. Kein Framework, kein CDN, nur relative Pfade. GitHub Pages: Branch `main`, Ordner `/docs`; `docs/.nojekyll` verhindert, dass Jekyll die Markdown-Doku umbaut.

| Seite | Quelle | Deutsch | Englisch |
|---|---|---|---|
| Startseite | `site/index.html` | `/` | `/en/` |
| Anleitung: vierteilige Mediathek-Doku bis zum Upload | `site/anleitung-mediathek.html` | `/mediathek-doku-als-hoerbuch/` | `/en/german-tv-documentary-to-audiobook/` |
| Anleitung: eigenes Video bis zum Upload | `site/anleitung-video.html` | `/video-in-hoerbuch-umwandeln/` | `/en/convert-video-to-audiobook/` |

Kopf- und Fußzeile stehen in `site/_kopf.html` und `site/_fuss.html`. Beide Sprachen stehen in derselben Quelle nebeneinander: `[[Deutsch||Englisch]]`; die übrigen Platzhalter (`{{root}}`, `{{seite:…}}`, `{{bild:…}}`, `{{version}}`) erklärt der Kopf von `build_site.py`. In Zeilen mit `display: flex` (Installation, Häkchenlisten, Hinweise) muss der Text in einem `<span>` stehen, sonst zerfällt er in Spalten.

**Suchmaschinen**: Bis 0.4.1 standen beide Sprachen unter einer Adresse und wurden per JavaScript umgeschaltet; Suchroboter sahen nur eine davon. Seitdem hat jede Sprache eigene Adressen, verbunden über `canonical` und `hreflang` (`x-default` = Englisch). `app.js` leitet nie automatisch um, sondern zeigt nur einen Hinweis, wenn der Browser die andere Sprache bevorzugt. `build_site.py` erzeugt je Seite Titel und Beschreibung (`PAGES`), Open-Graph-Angaben mit Vorschaubild (`docs/assets/og-*.jpg`), die Bing-Bestätigung (`msvalidate.01`) und JSON-LD (`SoftwareApplication`, `WebSite`, `FAQPage`; Anleitungen `HowTo`, `BreadcrumbList`, `FAQPage`) – Fragen und Schritte werden aus dem Seiteninhalt gelesen. Dazu `docs/sitemap.xml`; bei Textänderungen das Datum `changed` in `PAGES` anpassen.

**robots.txt**: Suchmaschinen lesen sie nur an der Wurzel einer Domain, hier `https://cgdd-code.github.io/robots.txt`. Eine Datei in `docs/` läge unter `/tv2m4b-pub/robots.txt` und bliebe wirkungslos; deshalb gibt es keine. Ohne Datei ist alles erlaubt. Die Sitemap wird stattdessen in den Bing Webmaster Tools bzw. der Google Search Console eingetragen.

Zielgruppe sind Anwender, nicht Entwickler: kurze Sätze, keine Kommandozeilen-Doku. Reihenfolge: Kopf (Beispiel-Cover `assets/screens/cover.jpg` mit nachgebauter Kapitelliste in HTML), drei Schritte, Funktionen, Bildschirmfotos, Sender (direkt bzw. MediathekViewWeb), Installation (Quellcode eingeklappt unter „Für Entwickler“), „Gut zu wissen“, Fragen. Symbole kommen aus einem SVG-Sprite am Anfang von `<body>` (`<symbol id="i-…">`, Einsatz per `<use>`), Texte stehen je Sprache in `[[…||…]]`. Sprache und Farbschema: Die Sprache ergibt sich aus der Adresse, Hell/Dunkel merkt sich `localStorage`, sonst gilt `prefers-color-scheme`.

Die Galerie zeigt echte Screenshots aus `docs/assets/screens/` (`suche`, `warteliste`, `cover-editor`, je mit `-dunkel`), erzeugt mit `scripts/make_screenshots.py --dark --landing` (siehe unten). `app.js` tauscht sie über `data-src-light`/`data-src-dark` passend zu Hell/Dunkel. Alle Bilder darin sind Perlin-Rauschen, alle Titel erfunden; das sagen die Leiste im Bild und jede Bildunterschrift. Alle Bilder der Projektseite sind WebP (gut ein Fünftel der PNG-Größe). `tests/test_landing.py` prüft, ob `docs/` zum Stand von `site/` und zur Version passt, dazu Verweise und Sprungmarken, Sprachverweise, Titellängen, JSON-LD, Sitemap, Senderliste (`mvw_api.ALL_CHANNELS`), die Platzhalter-Hinweise und den Footer.

**Footer „Weitere Projekte“** (seit 0.4.0): `<ul class="projects">` verlinkt je öffentlichem Projekt von cgdd-code die Homepage (`data-repo="<Name>"`), das Repository und einen kurzen Slogan (DE/EN). `scripts/check_projects.py` vergleicht die Liste über `gh repo list` mit GitHub (ohne Forks, Archiviertes und tv2m4b selbst) und endet mit 1, wenn etwas fehlt oder verschwunden ist. **Vor jeder neuen Version der Projektseite ausführen**; `publish_release.sh` ruft es zusätzlich als Warnung auf.

### Bilder der Anleitungen (`scripts/make_guide_screenshots.py`)

Erzeugt `docs/assets/guide/a-*.webp` (Mediathek) und `b-*.webp` (eigenes Video), je hell und `-dunkel`, sowie die Vorschaubilder `og-de.jpg`/`og-en.jpg`. Es ist die echte Oberfläche mit erfundenen Daten: Die Demo-Hörbücher entstehen mit den Bausteinen des Programms (Kapitel, Bildtexte, Tags, Cover-Paket) aus Stille, ein leerer `free`-Block bringt sie auf die übliche Größe. Serverzustände (WebDAV, Audiobookshelf) sind fest eingetragen, es gibt keine Netzwerkzugriffe, der Schlüsselbund bleibt unberührt. `--only a` bzw. `--only b` erzeugt nur eine Anleitung; beide Aufrufe lassen sich gleichzeitig starten (zusammen rund eine Minute). Danach `build_site.py` ausführen, weil die Bildgrößen im HTML stehen.

### Screenshots (`scripts/make_screenshots.py`, seit 0.3.1)

Erzeugt `docs/screenshots/suche.png`, `warteliste.png`, `cover-editor.png` (mit `--dark` zusätzlich `*-dunkel.png`) in einem temporären Basisordner – echte Einstellungen bleiben unberührt. Alle Inhalte sind erfunden; alle Bilder (Cover-Quellen, Collage) sind 2D-Perlin-Rauschen (`make_noise`/`_fbm`, klein gerechnet und mit Pillow hochskaliert, Seeds fest). `stamp_placeholder_note` hängt unter jeden Screenshot eine Leiste „Platzhalter: Bilder aus Perlin-Rauschen, Titel erfunden – keine Mediathek-Inhalte“; die Cover-Fußzeile lautet „Platzhalter“. `--landing` legt zusätzlich auf 1600 px verkleinerte Kopien nach `docs/assets/screens/` (Projektseite) und rendert dort mit `cover.render` das Demo-Cover `cover.jpg` für den Kopf der Seite. Das Demo-Hörbuch entsteht mit `afconvert` aus Stille, Cover-Bilder kommen wie im Programm in den lokalen Cover-Speicher. Hell/Dunkel über `styleHints().setColorScheme`. Öffnet kurz Fenster (Plattform „cocoa“), daher nicht Teil von `build_app.sh`.

## 7. Warteliste, Zustände, Fehlerbehandlung (`pipeline.py`, `models.py`)

**Sendung**: `wartet → lädt → geladen → verarbeitet → bereit` bzw. `fehlgeschlagen`
**Gruppe**: `wartet → kodiert → fertig` bzw. `fehlgeschlagen`

* `QueueStore` hält alle Gruppen (`threading.RLock`) und schreibt nach jeder Änderung `queue.json` (Schreiben in `.tmp`, dann `replace`).
* Beim Laden werden laufende Zustände auf stabile zurückgesetzt: `lädt` → `wartet`, `verarbeitet` → `geladen`, `kodiert` → `wartet`. Damit lässt sich nach Absturz oder Beenden fortsetzen.
* **Download-Thread**: höchstens `MAX_VIDEO_BACKLOG = 2` unverarbeitete Videos auf der Platte.
* **Verarbeitungs-Thread**: bereitet geladene Sendungen auf und kodiert vollständige Gruppen. Er startet den Download-Thread bei Bedarf neu, etwa nach Wartezeiten.
* **Fehler**: `attempts += 1`, Wartezeit 20 s × Versuch, ab `max_retries` → `fehlgeschlagen`. „Wiederholen“ (`QueueStore.retry`) setzt auf den sinnvollsten Zustand zurück: Video vorhanden → `geladen`, Audio vorhanden → `bereit`, sonst `wartet`.
* **Abbruch**: `threading.Event`. Laufende ffmpeg- oder afconvert-Prozesse werden beendet, Downloads brechen zwischen Datenblöcken ab.
* **Kurze Hintergrundaufgaben der GUI** (Suche, WebDAV-Test/-Abgleich/-Upload): `gui/widgets.run_in_background` startet einen `threading.Thread`. Ergebnis, Fehler und Fortschritt gelangen über **ein einziges, dauerhaft lebendes** `_Dispatcher`-QObject (Signal mit QueuedConnection) in den GUI-Thread. Bis 0.1.0 hatte jede Aufgabe ein eigenes, kurzlebiges Signal-Objekt. Das führte zu Abstürzen (`EXC_BAD_ACCESS` in `QObject::event`), wenn das Objekt vor der Zustellung seiner Meldung gelöscht wurde. Regressionstest: `tests/test_gui_background.py`.
* **Modell-Signale der Suchtabelle**: Ändern sich nur Inhalte (✓-Markierung), wird `dataChanged` gemeldet, bei neuen Ergebnissen `beginResetModel`/`endResetModel`. Ein `layoutChanged` ohne vorheriges `layoutAboutToBeChanged` führte in 0.1.0 zum Absturz beim Tab-Wechsel.
* **Absturzdiagnose**: `faulthandler` schreibt bei harten Abstürzen den Python-Aufrufstapel aller Threads nach `<logs>/absturz.log`.
* **Unerwartete Fehler** (seit 0.2.16, `app.install_exception_logging`): `sys.excepthook` und `threading.excepthook` schreiben Fehler mit Aufrufstapel ins normale Protokoll (Logger `tv2m4b.fehler`). Ein Fehler in einem Qt-Slot bricht nur die Aktion ab und landete bisher nur auf stderr – in der gebündelten App unsichtbar.
* **Mehrfachaktionen** (`QueueStore`): `merge_jobs(job_ids, title)` löst Sendungen auch aus verschiedenen Hörbüchern heraus und erzeugt daraus ein neues Hörbuch an der Position des ersten betroffenen. `split_jobs` macht Sendungen aus Serien zu Einzel-Hörbüchern, `remove_jobs` entfernt Sendungen. Alle drei lassen fertige und gerade aktive Hörbücher unangetastet. Die alten `merge_groups`/`split_group` bleiben für Tests und Kompatibilität erhalten.
* **Folgennummer im ersten Kapitel** wird erst in `_encode_group` vergeben, nicht beim Aufbereiten: `series.chapter_title()` → „S1·E2 – Titel“ (Nummer ohne Dubletten im Titel), sonst „n. Titel“ nach Position. So stimmt sie auch nach Umgruppieren bereits aufbereiteter Folgen. Der Kommentar-Tag nennt pro Folge `[S1·E2]`.
* **Serienerkennung** (`series.py`): `parse_number()` arbeitet mit nach Priorität geordneten regulären Ausdrücken (Staffel+Folge, Folge/Gesamt, Folge, römisch, Ordinal-/Kardinalzahlwörter). `analyze()` gruppiert nach Thema. Eine Gruppe entsteht nur bei ≥ 2 nummerierten Folgen oder sehr ähnlichen Titeln (`difflib`, Schwelle 0,72); Unnummerierte kommen nur bei Titelähnlichkeit dazu. Staffeln werden optional getrennt. Doppelte Nummern: die Hörfassung gewinnt, der Rest wird als `duplicates` geführt. Seit 0.5.0 gehört der Teil eines Zweiteilers („(2) (S18/E08)“, `EpisodeNumber.part`) und bei mehreren Staffeln in einem Hörbuch die Staffel zur Nummer; gibt es Teile und Folge am Stück, gelten die vollständigen Teile. Lücken: zwischen min und max, bei bekannter Gesamtzahl 1…n. Der Vorschau-Dialog liegt in `gui/series_dialog.py`; `QueueStore.series_candidates()` liefert nur offene, inaktive Sendungen (gemischte Mehrfolgen-Hörbücher werden nicht zerlegt). `apply_series()` setzt alles als ein Rückgängig-Schritt um.
* **Serienname** (`series.series_name`): gemeinsamer Teil der Folgentitel ohne Nummern und Zusätze. Alle gleich → dieser Titel; sonst gemeinsamer Anfang an einer Wortgrenze (≥ 8 Zeichen); sonst die Rubrik (`topic`). Genutzt für den Titelvorschlag beim Zusammenführen, den Standardtitel von `merge_jobs`, die Vorschläge der Serienerkennung und `Pipeline.series_title()`. Letzteres liefert Dateiname, `©nam` und Cover-Titel: Wiederholt der Gruppentitel nur die Rubrik (`is_generic_title`), wird der Serienname bzw. „Rubrik – Folgen a–b“ verwendet. Hintergrund: Fehlerbericht „Doku-&-Reportage_2026-11-14_tv2m4b.m4b“, weil die Rubrik als Titel vorgeschlagen und vom Dateinamen wieder abgezogen wurde.
* **Verschieben**: `move_group_to`, `move_job_to` (auch in ein anderes Hörbuch), `move_job_to_new_group`. Drag & Drop: `gui/queue_tab.QueueTree.dropEvent` lässt Qt nichts selbst bewegen (`IgnoreAction`). Der Drop wird als (Quelle, Ziel, Position) gemeldet und von `QueueTab.handle_drop` in eine Store-Operation übersetzt. Drops aus anderen Programmen (`event.source()` ist nicht der Baum) verschieben nie etwas: Dateien/Ordner öffnen den Import-Dialog, anderes wird abgelehnt. ⌥↑/⌥↓ per `QShortcut`.
* **Rückgängig**: `QueueStore._snapshot()` legt vor jeder Strukturänderung eine JSON-Momentaufnahme auf einen Stapel (30 Schritte, nur im Speicher). `undo()` stellt die Struktur wieder her, übernimmt aber den **aktuellen** Bearbeitungsstand noch vorhandener Sendungen. Inzwischen entfernte kommen als „wartet“ zurück. Gesperrt ist Rückgängig, solange sich ein aktives Hörbuch dadurch ändern würde.
* **Häkchen zeichnen** (`gui/widgets.CheckBoxDelegate`, seit 0.2.4): Spalte 0 von Suche (`QTableView`), Warteliste (`QueueTree`) und Serien-Dialog nutzt per `setItemDelegateForColumn(0, …)` einen eigenen Delegate. Hintergrund: Unter macOS 27 („Golden Gate“, interner Laptop-Bildschirm) zeichnete Qt 6.11.3s `QMacStyle` das Kästchen nur in der ersten Zeile; unter macOS 26 war es nicht nachstellbar, das leere Kästchen hat dort aber kaum Kontrast (Grau 230 auf Weiß 255). Der Delegate
  * schaltet `HasCheckIndicator` im Stil ab, zeichnet Hintergrund (`PE_PanelItemViewItem`) über die ganze Zelle und den Inhalt (`CE_ItemViewItem`) um `text_offset` nach rechts versetzt,
  * malt das Kästchen mit `QPainter` (Antialiasing, Kante 13–20 px nach Schrifthöhe, Radius 24 %): leer = Rand in Textfarbe (Alpha 150) auf `Base`; an = Akzentfarbe (`Highlight` der aktiven Farbgruppe) mit Haken-Pfad; teilweise = Strich. Auf dunkler Auswahl (Lightness < 160) werden die Farben umgekehrt; im inaktiven Fenster (hellgraue Auswahl) nicht,
  * wertet Klicks selbst aus (`editorEvent`: Drücken/Doppelklick im Kästchen ± 4 px schlucken, Loslassen schaltet um; Leertaste). Umschalten über `model.setData(…, CheckStateRole)`: an ↔ aus, teilweise → an, `ItemIsUserTristate` reihum. `ItemIsAutoTristate` (Hörbuch-Zeilen) gibt das an die Kinder weiter,
  * verschiebt Eingabefelder (`updateEditorGeometry`, Umbenennen im Serien-Dialog) neben das Kästchen.
  * Test `tests/test_checkboxes.py`: jede Zeile (auch markiert, Hörfassung, Warteliste mit Kindern) hat im Kästchen Pixel mit ≥ 50 Helligkeitsabstand zum Zeilenhintergrund; Klick schaltet um, Klick in den Text nicht; dunkle Palette.
* **Häkchen in der GUI**: Suche: `ResultModel.checked` (ID → Episode), Spalte 0 `ItemIsUserCheckable`, bleibt über Suchen erhalten. Änderungen werden per `dataChanged` gemeldet. Warteliste: `QTreeWidget` mit `ItemIsAutoTristate` an den Hörbüchern; die Wahrheit ist die Menge `QueueTab._checked` der `job_id`s, aus der der Baum bei jedem Neuaufbau die Häkchen setzt. Kontextmenüs werden in `build_context_menu()` aufgebaut und in `_context_menu()` angezeigt; die Trennung macht sie testbar (`QMenu.exec` lässt sich unter PySide nicht ersetzen).
* **GUI-Anbindung**: Die Pipeline ruft `sink(Event)` auf. `PipelineBridge` leitet das per Qt-Signal (QueuedConnection) in den GUI-Thread weiter. Fortschrittsmeldungen werden auf 4 pro Sekunde gedrosselt.

## 8. Konfiguration (`config.py`)

`tv2m4b.ini` im Basisordner, Sektionen `[paths]`, `[processing]`, `[metadata]` (`album_field`), `[search]`, `[webdav]`, `[abs]` (Audiobookshelf, siehe 5e), `[network]`, `[cover]`. Alle Schlüssel sind in `config.SECTIONS` aufgeführt. Unbekannte oder ungültige Werte werden protokolliert, dann gilt die Vorgabe.

Das Passwort liegt bei `webdav_use_keyring = true` im macOS-Schlüsselbund (Dienst `tv2m4b-webdav`, Konto = Benutzername). Ist der Schlüsselbund nicht verfügbar oder abgeschaltet, steht es in `webdav_password_ini` (Klartext).

## 9. Build, Signatur, Notarisierung

```zsh
scripts/fetch_ffmpeg.sh      # einmalig: statische arm64-Builds (feste Version 9.1, SHA-256 geprüft) nach vendor/bin
scripts/build_app.sh         # → dist/tv2m4b.app + dist/tv2m4b-<v>.dmg (ad hoc signiert)
.venv/bin/python scripts/build_docs.py build/docs   # nur die PDFs (macht build_app.sh automatisch)
scripts/publish_release.sh   # DMG als GitHub-Release zum Tag vX.Y.Z veröffentlichen
```

* **Veröffentlichen** (`scripts/publish_release.sh`): Ablauf je Version: Version erhöhen → `build_app.sh` → Commit + Tag `vX.Y.Z` → `git push && git push --tags` → Skript. Es prüft, dass DMG und (gepushter) Tag existieren, und legt mit der GitHub-CLI `gh` das Release „tv2m4b X.Y.Z“ an: Text = Abschnitt der Version aus `CHANGELOG.md` + Installationshinweis + SHA-256 der DMG, Anhang = DMG. Gibt es das Release schon, ersetzt es die DMG (`--clobber`) und aktualisiert den Text.
* **Zwei Repositorys** (seit 0.3.4): Entwickelt wird im privaten Repo `cgdd-code/tv2m4b` (volle Historie). Veröffentlicht ist `cgdd-code/tv2m4b-pub`, angelegt mit frischer Historie (ein Commit, anonymer Absender), weil die alten Commits eine private Absenderadresse tragen. Alle Links in App und Doku (`legal.PROJECT_URL`, README, Handbuch) zeigen auf das öffentliche Repo; `publish_release.sh` veröffentlicht dorthin (`RELEASE_REPO`, Tag muss dort existieren). Neue Stände kommen als Commit mit anonymem Absender (noreply) ins öffentliche Repo, nie durch Push der privaten Historie.

* **Reihenfolge in `build_app.sh`**: `build/` leeren → **PDFs erzeugen** (`build/docs`) → PyInstaller → Prüfen → DMG. Die PDFs müssen vor PyInstaller da sein, weil das Benutzerhandbuch in die App kommt; `packaging/tv2m4b.spec` bricht sonst mit Hinweis ab.
* **Handbuch in der App**: Die Spezifikation legt `build/docs/Benutzerhandbuch.pdf` als `resources/docs/Benutzerhandbuch.pdf` ins Bundle (etwa 0,5 MB). **Hilfe → tv2m4b-Benutzerhandbuch** (`MainWindow.open_manual`, Kürzel `QKeySequence.StandardKey.HelpContents` = ⌘?) öffnet es mit `QDesktopServices.openUrl` im Standardprogramm (meist Vorschau). Das Bundle wird dabei nur gelesen (portabler Modus, Notarisierung). Den Pfad liefert `app_paths.manual_path()`: im Bundle über `resource_path`, in der Entwicklung `build/docs/Benutzerhandbuch.pdf` bzw. ersatzweise `docs/BENUTZERHANDBUCH.md`; fehlt alles, erscheint ein Hinweis auf das DMG.
* **DMG-Fenster** (seit 0.3.5, `scripts/make_dmg.sh <ordner> <dmg>`, aufgerufen von `build_app.sh` und `sign_and_notarize.sh`): Statt `hdiutil create` baut **dmgbuild** (1.6.7, MIT, nur Build-Abhängigkeit, nicht in der App) die DMG. Es schreibt das Finder-Layout (`.DS_Store`) direkt, ohne den Finder per AppleScript fernzusteuern – keine Automations-Freigabe, reproduzierbar. Einstellungen: `packaging/dmg_settings.py` (Verknüpfung **`Programme` → `/Applications`**, Symbolpositionen, Symbolgröße 96, keine Leisten, Volume-Symbol = App-Symbol). Hintergrund: `scripts/make_dmg_background.py` zeichnet mit Pillow und Lato Überschrift, Pfeil App → Programme und einen gelben Hinweiskasten zur fehlenden Notarisierung, in 1× und 2× (zu einer TIFF zusammengefasst mit `tiffutil -cathidpicheck`). Bild und Einstellungen teilen sich `LAYOUT`, `WIDTH`/`HEIGHT` und `ICON_SIZE`. Der Finder speichert die Fenstergröße **mit Titelleiste** (gemessen: `window_rect` 660×500 ergab ein Finder-Fenster von insgesamt 660×500 einschließlich Titelleiste); deshalb ist `window_rect` um `TITLEBAR` = 28 pt höher als der Inhaltsbereich, und das Bild hat unten 40 pt Reserve in Hintergrundfarbe. Test: `tests/test_dmg.py`. dmgbuild 2.0.0 (11/2026) bewusst noch nicht gepinnt.
* **DMG-Inhalt**: `tv2m4b.app`, die Verknüpfung `Programme` und der Ordner **`Dokumentation/`** mit `Benutzerhandbuch.pdf`/`.md` und `Technik.pdf`/`.md`. Zusammengestellt von `scripts/stage_docs.sh <dmg-ordner>`, das `build_app.sh` **und** `sign_and_notarize.sh` aufrufen; so bleiben beide DMGs gleich. Die PDFs werden nicht ins Git eingecheckt; `stage_docs.sh` erzeugt sie neu, wenn sie fehlen oder eine Quelle (`docs/*.md`, Version, `build_docs.py`) neuer ist. `build_docs.py` setzt die Rechte auf 0644 (Qt schreibt 0600; sonst könnten andere Benutzer des Macs sie nicht lesen).
* **PDF-Erzeugung** (`scripts/build_docs.py`), ohne zusätzliche Abhängigkeit:
  * **Markdown → HTML** mit einem eigenen kleinen Konverter (`markdown_to_html`). Er deckt genau die Elemente der Doku ab: Überschriften, Absätze, verschachtelte Listen (2er-Einzug wie GitHub), Tabellen (`|` in `Code` trennt nicht), Code-Blöcke, Zitate, Trennlinien, fett/kursiv/Code/Links. Sprungmarken wie bei GitHub (`slugify`: „8. Probleme lösen“ → `8-probleme-lösen`), damit die Querverweise der Markdown-Dateien auch im PDF funktionieren. Qt's eigenes `QTextDocument.setMarkdown` wurde verworfen: Es liefert keine Tabellenköpfe (`<th>`) und keine Sprungmarken. python-markdown wäre eine zusätzliche Build-Abhängigkeit.
  * **Aufbau**: Titelseite (Name, Untertitel, Version aus `tv2m4b.__version__`, Datum; der Text vor dem ersten Kapitel steht darunter), verlinktes Inhaltsverzeichnis (Kapitel und Unterkapitel), jedes Kapitel (H2) auf neuer Seite, Seitenzahlen „n / m“ im Fuß (CSS `@page { @bottom-center }`, ab der zweiten Seite).
  * **HTML → PDF** mit **Qt WebEngine** (`QWebEnginePage.printToPdf`, Chromium aus PySide6-Addons): A4, Ränder 18/18/18/20 mm über `QPageLayout`. Ränder aus CSS `@page` ignoriert Qt; deshalb stehen sie dort. WebEngine wird **nur beim Bauen** genutzt; `packaging/tv2m4b.spec` schließt es weiterhin aus der App aus (die App bleibt gleich groß). Braucht eine angemeldete macOS-Sitzung (kein reiner SSH-Build).
  * Kontrolle: Neben den PDFs liegt das erzeugte HTML (`build/docs/*.html`). Seiten lassen sich mit `PySide6.QtPdf.QPdfDocument.render` als Bild prüfen.

* PyInstaller-Spezifikation `packaging/tv2m4b.spec`: `target_arch="arm64"`, ffmpeg/ffprobe als Binaries nach `bin/`, `resources/` als Daten, unnötige Qt-Module ausgeschlossen, `LSMinimumSystemVersion` 15.0, Bundle-ID `de.tv2m4b.app`.
* **Mindestversion macOS 15**, bestimmt durch die Binärdateien von PySide6/shiboken6 6.11.3 (`minos 15.0`). PySide6 6.12.0 verlangt `minos 26.0` und ist deshalb **nicht** gepinnt. Prüfen: `vtool -show-build <datei> | grep minos` über alle `.so`/`.dylib` im Bundle. ffmpeg/ffprobe: `minos 12.0`, nur Systembibliotheken (`otool -L`).
* `app_paths.find_tool` sucht zuerst im Bundle (`_MEIPASS/bin` = `Contents/Frameworks/bin`, ersatzweise `Contents/Resources/bin`), dann in `vendor/bin`, dann im System. `afconvert` ist immer `/usr/bin/afconvert`.
* **Für später vorbereitet**: `scripts/sign_and_notarize.sh` signiert alle Mach-O-Dateien von innen nach außen mit Hardened Runtime und `packaging/entitlements.plist` (`allow-unsigned-executable-memory`, `disable-library-validation`, `network.client`). Danach folgen `notarytool submit --wait`, `stapler staple` für App und DMG und eine abschließende Prüfung mit `spctl`. Benötigt werden eine Developer ID Application und ein `notarytool`-Keychain-Profil (Anleitung im Skriptkopf).

## 10. Tests

```zsh
.venv/bin/python -m pytest -q
```

| Datei | Prüft |
|---|---|
| `test_providers.py` (0.5.0) | Direkte Suche mit aufgezeichneten Antworten (`fixtures/sender.zip`): Suche, Staffeln, Adressen je Sender, Token-Erneuerung, Ausfall eines Senders, HTTP 429, Hörfassung als eigener Eintrag, Jugendschutz, HLS-Tonspuren und Untertitel; Suchreiter: Staffel laden, als ein Hörbuch, Quelle umschalten |
| `test_versions.py` (0.5.1) | Gemischte Fassungen: Zuordnung über Kennung und Titel, Zweiteiler, Sonderfassungen, Suche samt Ausfall; Suchreiter: alle Knöpfe beider Rückfragen, Abbruch behält Häkchen, Sperre während der Suche |
| `test_mp4chapters.py` | Kapitel und Bilder schreiben/lesen, mutagen-Kompatibilität nach Tag-Änderung, Neuschreiben, **AVFoundation erkennt Kapitelbilder** |
| `test_subtitles_chapters.py` | EBU-TT mit 10-h-Versatz, ORF-Sekunden, WebVTT, Zeitformate, Sätze, Raster, Ausrichtung, Namen, Regression „Satzrest vor Kapitelgrenze“ |
| `test_misc.py` | Dateinamen und `_V1`, API-Query, Hörfassungen und Dubletten, INI-Roundtrip, Warteliste und Fortsetzen, Cover/Quadrat, Bildkandidaten |
| `test_local_import.py` (0.4.0) | Eigene Videos: Namen/Staffelordner, Spurwahl, Begleitdateien und Kodierungen, kopiergeschützt/defekt, alte `queue.json`; mit per ffmpeg erzeugter Staffel bis zur fertigen m4b – **Originale danach bytegleich**, auch nach Abbruch, Entfernen, Rückgängig; fehlende Datei; gewählte Tonspur (Frequenzmessung); keine Pfade in der m4b |
| `test_import_dialog.py` (0.4.0) | Vorschlag, Titel/Serie/Reihenfolge/Tonspur ändern, Schließen während der Prüfung, Layout; Finder-Drop, Knopf, ⌘O; fremder Text-Drop verschiebt nichts |
| `test_abs_upload_user.py` (0.2.17) | Nachgebauter Server mit Benutzern/Schlüsseln (ABS-Verhalten: inaktiv ohne `isActive`, `librariesAccessible` wird ersetzt): Upload-Benutzer mit Rechten nur zum Hochladen/Ersetzen und Zufallskennwort, Umstellung älterer Benutzer (0.4.0), Bibliotheken ergänzt, Schlüssel für anderen Benutzer, eingeschränkte Sicht; HTTP 413 erklärt Cloudflare; Grenze im Plan (`too_big`); Dialog mit zwei Rechnern A/B (B findet Benutzer, eigener Schlüssel ohne Kennwort, Erneuern ersetzt nur den eigenen, Kennwort ändern nicht gespeichert, Abmelden, Benutzer löschen mit Warnung), http-Warnung, grüne/graue Anzeige; Upload groß über Upload-Adresse, klein über Cloudflare |
| `test_abs_sync.py` (0.2.15) | Läuft gegen beide Regeln, v2.37 und ab v2.39 (`overwrite`, 409). Nachgebauter ABS mit Upload (Ersetzen am selben Pfad, neues Hörbuch erst nach Bibliotheks-Scan), Item-Scan, Metadaten, Kapitel, Cover, Löschen: `sanitize`/Pfade wie ABS, Folgennummer, Metadaten und Kapitel aus echter m4b; alle Plan-Fälle; neu → aktuell → lokal geändert → an Ort und Stelle ersetzt (gleiche ID, Fortschritt bleibt, kein Löschen); Löschen und neu Anlegen nur nach Freigabe; Fehler (nie eingelesen) und Abbrechen; Upload-Fortschritt; Reiter: Abgleichen, Übertragen mit Rückfrage |
| `test_abs.py` (0.2.13, 0.2.14) | Nachgebauter ABS-Server (`httpx.MockTransport`): Anmeldung legt Schlüssel an und beendet die Sitzung, falsches Passwort, Konto ohne Admin-Rechte, Bibliotheken/Ordner/Anlegen, ungültiger Schlüssel, „kein ABS-Server“; echter lokaler TLS-Server mit selbstsigniertem Zertifikat: nicht anerkannt → Bestätigung → Verbindung, anderes Zertifikat → `CertificateChanged`; certifi-Prüfspeicher; INI-Roundtrip `[abs]` mit Schlüssel; Reiter: http-Warnung, Prüfen, Anmelden (Passwort nie in der INI), Bibliothek wählen/anlegen, Freigabe, Abmelden; Ordnerdialog: Navigation und Sperre bei Überschneidung; Dialog bleibt bei „Invalid folder directory“ offen und erklärt; Formulare wachsen in die Breite, Ergebnistexte vollständig sichtbar |
| `test_release.py` (0.2.12) | Statusdatei: Speichern/Lesen, unbekannte Felder bleiben, `prune`, beschädigte Datei wird beiseitegelegt; Archiv: drei Freigabe-Spalten mit Delegate, „Beide“ halb/an/aus, Kontextmenü für Mehrfachauswahl; Reiter WebDAV: Zustände, nur freigegebene werden hochgeladen (Schein-Client), ohne Freigaben keine Verbindung; „Verbindung speichern“ erreicht den Einstellungs-Reiter |
| `test_gui_background.py` | 300 Hintergrundaufgaben ohne Absturz; WebDAV-Testknopf (Reiter WebDAV) gegen nicht erreichbaren Server; Suchtabelle übersteht ✓-Aktualisierung bei Sortierung und Auswahl (offscreen) |
| `test_selection.py` | `merge_jobs`/`split_jobs`/`remove_jobs` inkl. Schutz aktiver/fertiger Hörbücher; Häkchen der Suche über mehrere Suchen, Hinzufügen und Leeren; Hörbuch-Häkchen setzt Sendungen; Kontextmenü-Einträge beider Seiten |
| `test_misc.py` (DNS) | DNS-Nachricht bauen/parsen, Einstellung `dns_mode`, Ausweich-Auflösung bei ausgefallenem System-DNS, IP-Literale ohne Resolver |
| `test_series.py` | 16 Schreibweisen von Folgennummern, Gruppierung (Tatort nicht, Lesch ja), Staffeln, Duplikate/Lücken/Unnummerierte, `apply_series` + Rückgängig, Fortschritt bleibt bei Rückgängig erhalten, Sperre bei aktiven Hörbüchern, Verschiebe-Operationen, Drop-Logik der Warteliste, Vorschau-Dialog |
| `test_cover.py` (Cache) | Texte in Datei, Bilder lokal (Datei wächst < 30 KB), Ersatzbilder ohne Cache, verwaiste Einträge mit Schutz anderer Archivordner |
| `test_audio.py` (Videobilder) | Mandelbrot (3 Bilder), Standbild (nur 1), Schwarzbild (0), Obergrenze |
| `test_audio.py` (0.2.3) | Videobilder: gleichmäßige Zeiten, Mindestabstand, Verteilung auf Folgen, Kürzen auf Gesamtzahl |
| `test_cover.py` (0.2.3) | Übernahme der alten Videobild-Einstellung |
| `test_cover.py` (0.2.2) | Beschriftung nur im unscharfen Rand, Kern-Erkennung trotz Beschriftung und Einblendung, quadratische Bilder unbeschriftet, Zahlwörter, Einstellung |
| `test_cover.py` (0.2.1) | Freitext (nur frei und aktiviert, Zeilenumbruch, Größe); Editor: Haken ↔ „Elemente“, Plaketten-Kopplung, Ausgrauen, ↺ je Element und „Alle zurücksetzen“, Freitext-Zurücksetzen, Pfeiltasten, Einrasten mit Hilfslinie, kein waagerechter Rollbalken |
| `test_cover.py` (Ausschnitt, frei) | zweiachsiger Ausschnitt, `cell_room`, Einzelbild-Zoom und -Spielraum, freie Platzierung (Mittelpunkt, Breite, Randstopp), Band nur hinter dem Text, Editor: Vorbelegung beim Einschalten, Ziehen in der Vorschau, ausgegraute Regler, Übernahme alter `_focus`-Werte |
| `test_cover.py` | Schriften und Lizenztexte vorhanden, Umlaute/ß/„“/– in allen 26 Titelschriften, nur einfarbige feste Schnitte, Zierschriften-Liste, Terminal → Monoton, Ersatzzeichen, Zwei-Bild-Collagen (Feldgrößen, Rendering, Titelhinweis, Titel im Streifen bei Zufall), gewichtete Schriftwahl, Editor (Reihenfolge der Kästen, Schriftvorschau, eigener Titel, Raster 75:25, Bilder tauschen), Größenregler wirken, Kapitelbild-Kern (mit Einblendung), Bildverweise, Bildauswahl-Dialog; alle Kombinationen aus Schrift × Position × Layout (26 × 3 × 11); Titelregeln und Kürzung; 10 Vorschläge unterschiedlich und lesbar, deterministisch; unruhiger Hintergrund ohne Band wird erkannt; Serienmotiv (einfarbige ignoriert); Kapitel-Einblendung; Paket speichern/lesen/anwenden (weitere Bilder bleiben); Altdateien; Editor-Dialog |
| `test_checkboxes.py` (0.2.4) | Eigener Häkchen-Delegate: sichtbares Kästchen in jeder Zeile von Suche und Warteliste (auch markiert, Hörfassung, teilweise), Klick schaltet um, Klick in den Text nicht, Hörbuch teilweise → an hakt alle Folgen an, alle Zustände mit dunkler Palette |
| `test_docs.py` (0.2.5) | PDF-Doku: GitHub-Sprungmarken, Formatierung im Text, verschachtelte Listen und Tabellen; an den echten Dokumenten keine Markdown-Reste, jeder interne Link (auch im Inhaltsverzeichnis) hat ein Ziel, jede Tabellenzeile hat so viele Zellen wie der Kopf |
| `test_docs.py` (0.2.6) | `manual_path` in Entwicklung und Bundle; Hilfe-Menü: Eintrag, Kürzel ⌘?, öffnet eine lokale Datei, ohne Handbuch Hinweis statt Fehler |
| `test_album.py` (0.2.4) | `album_value` in allen Modi und Sonderfällen, `topic_from_tags`, INI-Roundtrip und ungültiger Wert, `write_tags` je Modus (Thema bleibt in `©grp`/`tvsh`), `update_album` (Umstellen, kein Schreiben ohne Änderung, Rettung des Themas aus `©alb`), Alt-Cover liest Thema aus `©grp`, WebDAV-Zustand nach Größe/Änderungszeit, HTTP-Datum |
| `test_editing.py` (0.2.8) | Kurzbeschreibung: Prüfung 255 Zeichen, eigener Text gewinnt gegen die Spiegelung, Löschen; Bildtexte: nur geänderte Bilder neu, Feld `chapter_captions` (pad, unbekannte Zeilen `null`), dreimal ohne Wachstum; `render_strips` leert/beschriftet beide Streifen, Kern unverändert, Randerkennung mit Schrift oben und unten; `strip_text_fits` |
| `test_metadata_dialog.py` (0.4.1) | Geschützte Leerzeichen, Windows-Zeilenenden und Rand-Leerraum gelten nicht als Änderung; „Speichern“ in der Rückfrage speichert und schließt, schnell wie langsam, auch wenn die Fertig-Meldung eintrifft, während das Fortschrittsfenster Ereignisse verarbeitet |
| `test_metadata_dialog.py` (0.2.8) | Kurzbeschreibung folgt der Beschreibung bis zur eigenen Änderung (Zähler); Bildtexte folgen Hörbuch- und Kapiteltitel, Ersetzen nur in einer Spalte, nur geänderte Bilder, Vorschau, „zu lang“, Vorbelegung wiederherstellen, Wiederöffnen zeigt vermerkte Texte; ältere Serie: Folgentitel aus Folgenlängen, „Alle Bilder neu beschriften“ |
| `test_pipeline_encode.py` (0.2.8) | Feld `chapter_captions` mit Vorbelegung (oben „Kapitel X: …“, unten Kapiteltitel, erstes leer), in „Alle Felder“ ausgeblendet |
| `test_editing.py` (0.2.7) | Felder lesen/prüfen, `caption_title`, Speichern nur Tags mit Spiegelung `©grp`→`tvsh` und `ldes`→`desc`, Löschen leerer Felder, technische Felder abgelehnt, Kapiteltitel + Neubeschriftung dreimal ohne Dateiwachstum (Tags und Ton bleiben, `afinfo`), Neubeschriftung ersetzt nur den oberen Streifen, Datei bei Fehler bytegleich, keine Temp-Reste |
| `test_metadata_dialog.py` (0.2.7) | Dialog: „●“-Markierung, Vorschau, automatische Neubeschriftung bei Titeländerung (Nutzerwahl bleibt), Speichern; ungültiges Datum; Album-Vorschläge; Suchen/Ersetzen und Kapitel speichern; Kontextmenüs (Alle Felder, Kapitel, Cover) mit Zwischenablage; Cover-Button lädt Bilder neu und erhält Eingaben; Rückfrage beim Schließen (mit Aufzählung); offene Zelleingabe wird übernommen (auch auf verdecktem Reiter, vor Ersetzen); Eingabetaste löst keinen Knopf aus; deutsche Qt-Übersetzung |
| `test_safe_fs.py` (0.3.3) | Sicheres Löschen: Ausbruch per `..` und symbolischer Verknüpfung verweigert, Basisordner nie gelöscht; gültige/ungültige Kennungen; präparierte M4B-Datei mit Cover-Kennung `../../opfer` löscht nichts außerhalb (neue Kennung beim Speichern); manipulierte Gruppen-Kennung in der Warteliste wird ersetzt, Entfernen der Gruppe lässt fremde Ordner stehen |
| `test_crop_frame.py` (0.3.2) | Ausschnitt-Rahmen: Geometrie gleich `cover._crop_box`/`compose_single` (Feld und Einzelbild, Spielraum), Ziehen bis zum Rand, Ecke ziehen ändert den Zoom, Tastatur (Pfeile, +, 0), Klick daneben setzt den Rahmen, ohne Bild gesperrt |
| `test_overlap.py` (0.3.1) | Keine sich überdeckenden Bedienelemente: alle Seiten (normal und 1000 × 700), Willkommen (3 Schritte), Über, Cover-Editor, Bilder-Dialog in allen 11 Rasterarten bei 860 und 600 Punkt Höhe; Regler liegen unter dem Bild |
| `test_legal.py` (0.3.1) | Willkommensdialog: Vorschlag `~/Documents/tv2m4b`, Überspringen, Schritte, eigene Ordner, leere Felder, Translocation-Hinweis; erster Start nur ohne INI; Über-Dialog: Reiter, Link, Lizenztabelle, Haftungsausschluss, Diagnose (Version, letzte 80 Zeilen, Zwischenablage); Projekt-Link und Über-Knopf in den Einstellungen; LICENSE, README (Haftungsausschluss und Vibecode wortgleich, Screenshots vorhanden, Installation), Handbuch, Fehlervorlage |
| `test_theme.py` (0.3.0) | Kontrast der Tokens (WCAG AA, hell und dunkel); alle Symbole zeichnen sichtbare Pixel (normal/gesperrt/markiert); Navigation wie QTabWidget (Reihenfolge, Abschnitte nicht anwählbar, Klick, ⌘1…⌘6); Zähler der Warteliste (offen, rot bei Fehlern, Tooltip); Leerzustände ein/aus, „Keine Treffer“ und nichts abgeschnitten bei niedriger Liste; höchstens zwei Hauptaktionen je Bereich, keine Emoji auf Knöpfen; Fensterbreite mit Stylesheet + Seitenleiste; Einstellungen: Anzeige ungespeichert/gespeichert, kein Meldungsfenster; `status_html` mit Kennzeichen |
| `test_layout.py` (0.2.7) | Mindestbreite jedes Reiters und des Fensters < 1000 Punkt; Archiv-Knöpfe im Raster untereinander, kein Album-Knopf; Einstellungen-Knopf „Auf vorhandene Hörbücher anwenden“ ruft das Archiv mit der gewählten Variante |
| `test_metadata_view.py` | Binär-/technische Felder ausgeblendet, Cover-Zusammenfassung, Original-Video lesbar, deutsche Bezeichnungen, Längenbegrenzung, Tabelle einzeilig ≤ 300 Zeichen mit Detailfeld |
| `test_audio.py` | Auswertung der `ebur128`-Ausgabe, Verstärkung begrenzt, Extraktion schnell und dynamisch erreicht −18 LUFS ± 1, Pausen werden erkannt, ohne Normalisierung bleibt der Pegel, Mono (benötigt ffmpeg, sonst übersprungen) |
| `test_pipeline_encode.py` | Kompletter Hörbuch-Bau aus Zwischendateien (afconvert, Kapitel, Cover, Tags, Archiv, Aufräumen) |

**Ende-zu-Ende-Läufe** (manuell, 14.11.2026, mit gebündeltem ffmpeg 9.0.2):

| Fall | Ergebnis |
|---|---|
| KiKA-Hörfassung, 6:48 min, Untertitel und Mediathek-Seite nicht erreichbar (404) | Ersatzweg: Screenshot-Cover, Kapitel „Kapitel n (Zeit)“, 15 s Laufzeit |
| ZDF „Terra X Lesch & Co“, Serie aus 2 Folgen (19:30 min), Untertitel + Seitenbilder | 7 Kapitel mit Bildern und Satznamen, Cover mit Text, 5 Zusatzbilder, Transkript, 35 s Laufzeit |

Geprüft wurden die Dateien mit ffprobe (keine doppelten Kapitel, Cover-Stream vor den Kapitelbildern, HE-AACv2 Stereo 48 kHz) und mit AVFoundation (alle Kapitel mit Bild). Die gebündelte App wurde in einem leeren Ordner gestartet: Sie findet `Contents/Frameworks/bin/ffmpeg` und legt INI, `archiv/`, `arbeit/` und `logs/` daneben an.

## 11. Lizenzen der Komponenten

**Eigener Code: MIT-Lizenz** (Datei `LICENSE`, seit 0.3.1) – die freieste Lizenz, die mit allen Bestandteilen verträglich ist. **Ausnahme: `tv2m4b/providers/` steht unter der GPL-3.0** (abgeleitet aus oerr-dl und MediathekView, Lizenztext im Ordner und in der App). Weil die App **mutagen** (GPL-2.0-or-later) importiert und **FFmpeg** (GPL) mitliefert, gelten für die Weitergabe der fertigen App (DMG) als Ganzes die GPL-Bedingungen: Quellcode mitgeben. `scripts/build_app.sh` legt deshalb den Ordner **Quellcode** in die DMG (`git archive` von `git stash create` bzw. `HEAD`, also passend zum Build, plus `LICENSE.txt` und „LIES MICH.txt“ mit den Quellen von mutagen und FFmpeg). Die Texte für Über-Dialog, README und Handbuch stehen in `tv2m4b/legal.py` (`COMPONENTS`, `LICENSE_SUMMARY`, `DISCLAIMER`, `VIBECODE`); `tests/test_legal.py` prüft, dass README und Handbuch sie wortgleich enthalten. Keine Rechtsberatung.

| Komponente | Lizenz | Hinweis |
|---|---|---|
| PySide6 / Qt | LGPL v3 | dynamisch gelinkt (PyInstaller-Onedir), austauschbar |
| `tv2m4b/providers/` (nach oerr-dl, MediathekView) | GPL v3 | eigener Ordner mit `LICENSE` |
| Pillow | MIT-CMU | |
| mutagen | GPL v2+ | Bei Weitergabe der App: Quellcode von tv2m4b mitliefern bzw. anbieten |
| httpx | BSD | |
| keyring | MIT | |
| ffmpeg/ffprobe 9.1 (martin-riedl.de) | GPL (enthält GPL-Komponenten) | Als eigenständige Programme gebündelt; bei Weitergabe auf den FFmpeg-Quellcode verweisen. `fetch_ffmpeg.sh` lädt seit 0.3.3 eine feste Version und prüft die SHA-256 (fest im Skript); Update = Version, Pfad und Prüfsummen bewusst ändern |
| afconvert | Teil von macOS | nicht gebündelt |
| 26 Schriften (Lato, Bebas Neue, Abril Fatface, Courier Prime, Kalam, Bluu Next, Young Serif, Dela Gothic One, UnifrakturCook, Patrick Hand, Sekuya, Exile, Montserrat Alternates, Russo One, Smooch Sans, Delius, Metal Mania, Black Ops One, Rammetto One, Grenze Gotisch, Protest Guerrilla, Monoton, Edu AU VIC WA NT Hand, Bruno Ace SC, Coral Pixels, Caesar Dressing) | SIL Open Font License 1.1 (vier davon als abgeleitete feste/einfarbige Schnitte) | gebündelt in `resources/fonts`, Lizenztexte daneben, Übersicht in `LIZENZEN.md`, Hinweis im Über-Dialog |
| h2 / hpack / hyperframe | MIT | HTTP/2 für DNS-over-HTTPS |

## 12. Bekannte Grenzen und offene Punkte

* **HLS-Downloads** sind mit ARTE Ende zu Ende geprüft (31.12.2026), mit ORF und SRF noch nicht.
* **HE-AAC und VBR**: Freies VBR ignoriert bei Apples Encoder die Zielbitrate (siehe 4.4). Vorgabe ist deshalb eingeschränktes VBR (48 → ca. 53 kbit/s).
* Geogesperrte ORF- und SRF-Inhalte schlagen außerhalb von AT bzw. CH mit HTTP 403 fehl. Das ist kein Programmfehler.
* `chpl` fasst höchstens 255 Kapitel (bei 10 min also etwa 42 h). Die QuickTime-Kapitelspur hat keine Grenze.
* afconvert meldet keinen Fortschritt. Der Fortschritt wird anhand der Dateigröße geschätzt.
* Webseitenbilder: Die Mediathek-Seiten ändern sich gelegentlich. Fehlen Bilder, greift der Screenshot-Ersatz.
