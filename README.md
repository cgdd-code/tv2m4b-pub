# tv2m4b

**Fernsehen zum Zuhören.** tv2m4b macht aus Sendungen der öffentlich-rechtlichen Mediatheken Hörbücher für unterwegs – besonders gut aus **Hörfassungen** (Audiodeskription), in denen eine Stimme beschreibt, was im Bild passiert.

Version 0.5.2 · macOS 15 oder neuer, Mac mit Apple-Chip · Änderungen: [CHANGELOG.md](CHANGELOG.md)

Projektseite: https://cgdd-code.github.io/tv2m4b-pub/ ([English](https://cgdd-code.github.io/tv2m4b-pub/en/))

Anleitungen mit Bildern: [Mediathek-Doku als Hörbuch speichern](https://cgdd-code.github.io/tv2m4b-pub/mediathek-doku-als-hoerbuch/) · [Video in ein Hörbuch umwandeln](https://cgdd-code.github.io/tv2m4b-pub/video-in-hoerbuch-umwandeln/)

![Suche: Treffer aus den Mediatheken, Hörfassungen hervorgehoben](docs/screenshots/suche.png)

## Was tv2m4b macht

Du suchst eine Sendung, setzt ein Häkchen und startest die Umwandlung. Den Rest erledigt tv2m4b:

* **Suchen** direkt in den Mediatheken von ARD (mit den Dritten, KiKA, funk, phoenix), ZDF, 3sat und ARTE. Hörfassungen werden hervorgehoben, doppelte Treffer ausgeblendet. Auf Wunsch sucht tv2m4b über [MediathekViewWeb](https://mediathekviewweb.de), dann auch bei ORF, SRF und DW.
* **Ganze Staffeln laden**: Serie suchen, Staffel wählen, als ein Hörbuch in die Warteliste legen.
* **Eigene Videos** und ganze Staffeln importieren (MP4, MKV, MOV, AVI, TS …): Dateien oder Ordner in die Warteliste ziehen. Die Originale werden nur gelesen.
* **Laden** in der kleinsten verfügbaren Videoqualität – es geht ja nur um den Ton.
* **Aufbereiten**: Lautstärke angleichen, Kapitel mit Namen aus den Untertiteln, Kapitelbilder aus dem Video, ein Cover und vollständige Metadaten.
* **Serien** erkennen und mehrere Folgen zu einem Hörbuch zusammenfassen – in der richtigen Reihenfolge.
* **Ergebnis**: eine einzige M4B-Datei, bei Standardeinstellung etwa 24 MB pro Stunde. Sie läuft in Apple Bücher, in Hörbuch-Apps und in [Audiobookshelf](https://www.audiobookshelf.org).
* **Weitergeben an die eigenen Geräte**: fertige Hörbücher auf Wunsch per WebDAV (z. B. Koofr) hochladen oder mit einem Audiobookshelf-Server abgleichen.

Was tv2m4b **nicht** kann: Sendungen aufnehmen, die nicht (mehr) in der Mediathek stehen, Kopierschutz umgehen oder Inhalte privater Sender laden. Die Qualität der Kapitelnamen hängt davon ab, ob die Sendung bzw. das Video Untertitel hat.

| Warteliste – Serie in Arbeit | Cover-Editor |
|---|---|
| ![Warteliste mit einer Serie in Arbeit](docs/screenshots/warteliste.png) | ![Cover-Editor mit zehn Vorschlägen und Vorschau](docs/screenshots/cover-editor.png) |

*Alle Titel und Bilder in den Screenshots sind erfunden (`scripts/make_screenshots.py`).*

## Installation

tv2m4b ist nicht bei Apple registriert („notarisiert“). macOS fragt deshalb beim **ersten** Öffnen einmal nach. So geht's:

1. **DMG öffnen**: Doppelklick auf die Datei `tv2m4b-<Version>.dmg`. Es öffnet sich ein Fenster mit **tv2m4b**, einem Pfeil und dem Ordner **Programme**, darunter *Dokumentation* und *Quellcode*.
2. **App kopieren**: Ziehe **tv2m4b** im DMG-Fenster auf den Ordner **Programme**. Starte die App *nicht* direkt aus dem DMG-Fenster.
3. **Erstes Öffnen**: Doppelklick auf tv2m4b im Ordner Programme. macOS meldet, dass die App nicht überprüft werden konnte. Klicke auf **Fertig** – *nicht* auf „In den Papierkorb legen“.
4. **Freigeben**: Öffne **Systemeinstellungen → Datenschutz & Sicherheit** und scrolle ganz nach unten. Dort steht „tv2m4b wurde blockiert …“. Klicke auf **Dennoch öffnen** und bestätige mit deinem Passwort oder Touch ID. Im nächsten Fenster noch einmal **Dennoch öffnen**.
5. **Willkommen**: tv2m4b startet und schlägt vor, die Hörbücher im Ordner *Dokumente/tv2m4b* zu speichern. Übernimm den Vorschlag mit **Weiter** oder **Überspringen** – ändern lässt sich das jederzeit in den Einstellungen.

Ab jetzt startet tv2m4b ganz normal per Doppelklick. Python, ffmpeg oder andere Programme musst du **nicht** installieren – alles ist in der App enthalten.

Ausführliche Anleitung: [Benutzerhandbuch](docs/BENUTZERHANDBUCH.md) (auch in der App unter *Hilfe → tv2m4b-Benutzerhandbuch*, ⌘?).

## Vibe Coding

tv2m4b ist ein Vibe-Coding-Projekt: Der Programmcode entstand im Dialog mit einer KI (Claude Code von Anthropic). Der Projektinhaber hat die Anforderungen vorgegeben, die Ergebnisse ausprobiert und abgenommen – den Code aber nicht Zeile für Zeile selbst geschrieben oder durchgesehen. Über tausend automatische Tests sichern die Funktionen ab.

## Datenschutz

tv2m4b sammelt keine Nutzungsdaten und sendet nichts an den Entwickler – es gibt keine Telemetrie. Verbindungen entstehen nur für die eigentliche Arbeit: Suchanfragen gehen an die Mediatheken von ARD, ZDF, 3sat und ARTE – oder, wenn du das in den Einstellungen wählst, an MediathekViewWeb (mediathekviewweb.de) –, Downloads an die Server der Sender. Eigene Videos, die du importierst, bleiben auf deinem Mac und werden nur gelesen. Ist in den Einstellungen eine andere Namensauflösung gewählt, fragt tv2m4b bei Cloudflare (1.1.1.1) bzw. Quad9 (9.9.9.9) nach den Adressen der Server. Nur wenn du es einrichtest, verbindet sich tv2m4b mit deinem eigenen WebDAV- oder Audiobookshelf-Server; Passwörter und Schlüssel liegen im macOS-Schlüsselbund (oder auf Wunsch in der Einstellungsdatei). Protokolle bleiben auf deinem Mac.

## Haftungsausschluss

tv2m4b wird kostenlos und ohne jede Gewährleistung bereitgestellt. Die Nutzung erfolgt auf eigene Verantwortung. Soweit gesetzlich zulässig, haften die Urheber nicht für Schäden, Datenverluste oder sonstige Folgen der Nutzung; ausgenommen sind Vorsatz, grobe Fahrlässigkeit und Schäden aus der Verletzung von Leben, Körper oder Gesundheit.

tv2m4b ist ein privates Hobbyprojekt und steht in keiner Verbindung zu den Rundfunkanstalten (z. B. ARD, ZDF, ORF, SRF, ARTE, 3sat), zu MediathekView, MediathekViewWeb, Audiobookshelf oder Apple.

Die Inhalte der Mediatheken und meist auch eigene Filmdateien sind urheberrechtlich geschützt. Die erzeugten Hörbücher sind nur für den privaten Gebrauch bestimmt und dürfen nicht weitergegeben oder veröffentlicht werden. Für die Einhaltung der geltenden Gesetze ist jede Nutzerin und jeder Nutzer selbst verantwortlich.

## Lizenz

Der Quellcode von tv2m4b steht unter der MIT-Lizenz (Datei LICENSE), ausgenommen die direkte Sendersuche im Ordner tv2m4b/providers: Sie beruht auf oerr-dl und MediathekView und steht unter der GPL-3.0. Die fertige App enthält zusätzlich Bestandteile unter der GPL (mutagen, FFmpeg). Wer die App weitergibt, muss deshalb den Quellcode mitgeben – er liegt in der DMG im Ordner „Quellcode“. Die Lizenzen aller Bestandteile stehen im Programm unter *tv2m4b → Über tv2m4b → Lizenzen* (Menü mit dem Programmnamen, ganz links neben dem Apfel) und in [docs/TECHNIK.md](docs/TECHNIK.md#11-lizenzen-der-komponenten).

## Sicherheitslücken melden

Bitte nicht öffentlich als Fehlerbericht, sondern vertraulich – siehe [SECURITY.md](SECURITY.md).

## Fehler melden

Im Programm *tv2m4b → Über tv2m4b* (oder *Einstellungen → Über tv2m4b …*) auf **Diagnose kopieren** klicken und den Text in einen [Fehlerbericht](https://github.com/cgdd-code/tv2m4b-pub/issues/new/choose) einfügen (Vorlage „Fehlerbericht“).

## Entwicklung

* Technische Dokumentation: [docs/TECHNIK.md](docs/TECHNIK.md)

```zsh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
scripts/fetch_ffmpeg.sh                       # ffmpeg/ffprobe (arm64) nach vendor/bin
.venv/bin/python run_tv2m4b.py                # App starten
.venv/bin/python -m pytest -q                 # Tests
.venv/bin/python scripts/make_screenshots.py  # Screenshots für dieses README (--dark: auch dunkel)
scripts/build_app.sh                          # dist/tv2m4b.app + .dmg (mit Dokumentation und Quellcode)
scripts/publish_release.sh                    # DMG als GitHub-Release zum Versions-Tag veröffentlichen
```

Fertige DMGs zum Herunterladen: [Releases](https://github.com/cgdd-code/tv2m4b-pub/releases).
