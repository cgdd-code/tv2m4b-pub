# Änderungen an tv2m4b

## 0.5.2 – 31.12.2026

### Geändert
- **Suchfeld**: Der Hinweis im leeren Feld nennt jetzt auch die Adresse (URL) einer Sendung oder Serie aus der Mediathek.

### Behoben
- **„Noch keine Suche“ war abgeschnitten**, wenn wenig Platz blieb, etwa bei aufgeklappten Sendern. Der Hinweis wird jetzt kompakter: erst breiterer Text, dann ohne Symbol. Das gilt für alle leeren Listen.

## 0.5.1 – 31.12.2026

### Neu
- **Warnung vor gemischten Fassungen**: Hat nur ein Teil der Folgen eine Hörfassung, fragt „Als ein Hörbuch“ jetzt nach: nur Hörfassungen, nur Normalfassungen, gemischt hinzufügen oder abbrechen. Die passenden Fassungen sucht tv2m4b selbst. Fehlen welche, nennt es die Folgen und fragt, ob sie in der bisherigen Fassung dazukommen oder wegbleiben.

## 0.5.0 – 31.12.2026

### Neu
- **Direkte Suche bei ARD, ZDF, 3sat und ARTE**: tv2m4b fragt die Mediatheken selbst und ist nicht mehr auf MediathekViewWeb angewiesen. Antwortet ein Sender nicht, erscheinen die Treffer der übrigen mit einem Hinweis.
- **Ganze Staffel laden**: Findet die Suche eine Serie, lässt sich eine Staffel wählen und mit einem Klick laden – alle Folgen angehakt, wenn vorhanden als Hörfassung.
- **Als ein Hörbuch**: Angehakte Sendungen kommen auf Wunsch gleich als ein sortiertes Hörbuch in die Warteliste.
- **Mediathek-Adresse einfügen**: Die Adresse einer Sendung, Staffel oder Sammlung im Suchfeld öffnet sie direkt.

### Geändert
- **MediathekViewWeb ist jetzt die zweite Wahl** (Einstellungen → Suche). ORF, SRF und DW gibt es nur dort.
- „✓“ erkennt Sendungen in Warteliste und Archiv auch dann, wenn sie über die andere Suche gefunden wurden.
- Der Knopf „Ausgewählte zur Warteliste hinzufügen“ heißt jetzt „Einzeln zur Warteliste“.
- Der Ordner `tv2m4b/providers/` steht unter der GPL-3.0 (nach oerr-dl und MediathekView), der übrige Quellcode weiter unter MIT.

### Behoben
- **Zweiteiler verloren eine Hälfte**: „Herzschmerzen (1) (S18/E08)“ und „(2) (S18/E08)“ galten beim Zusammenfassen als dieselbe Folge.
- **Mehrere Staffeln in einem Hörbuch** (ohne „Staffeln getrennt“): Folgen mit gleicher Nummer aus verschiedenen Staffeln galten als doppelt und fielen weg.
- **HLS-Downloads** scheiterten an der Zertifikatsprüfung; betroffen waren Sendungen, die es nur als Stream gibt (z. B. bei ARTE).

## Projektseite – 27.12.2026

Nur die Projektseite, die App bleibt bei 0.4.1.

- **Zwei Anleitungen mit Bildern**, je auf Deutsch und Englisch: vierteilige Mediathek-Doku als Hörbuch und eigenes Video als Hörbuch, jeweils bis zum Upload auf WebDAV und Audiobookshelf. Die Bilder zeigen die echte App mit erfundenen Beispielen (`scripts/make_guide_screenshots.py`).
- **Eigene Adressen je Sprache** (Englisch unter `/en/`), damit Suchmaschinen beide Fassungen finden. Die Seiten entstehen jetzt aus gemeinsamen Quellen in `site/` (`scripts/build_site.py`).
- **Suchmaschinen**: Sitemap, Sprachverweise, Vorschaubilder für geteilte Links, strukturierte Daten, Bestätigung für die Bing Webmaster Tools.
- Bilder der Projektseite als WebP – deutlich kleinere Downloads.

## 0.4.1 – 27.12.2026

### Behoben
- **Metadaten bearbeiten: endlose Rückfrage „noch nicht gespeichert“**. Nach „Speichern“ blieb der Dialog oft offen und fragte beim Schließen immer wieder, obwohl die Datei längst gespeichert war. „Speichern“ in der Rückfrage speichert jetzt und schließt den Dialog.
- **Metadaten bearbeiten: falsche Änderungsmarkierung**. Beschreibungen mit geschützten Leerzeichen oder Windows-Zeilenenden sowie Kapiteltitel mit Leerzeichen am Rand galten schon beim Öffnen als geändert.

### Geändert
- Die Rückfrage beim Schließen ist verständlicher formuliert („Vor dem Schließen speichern? …“). Das Fortschrittsfenster erscheint nur noch, wenn das Speichern länger dauert.

## 0.4.0 – 27.12.2026

### Neu
- **Eigene Videos importieren**: Aus eigenen Videodateien und ganzen Staffeln (MP4, MKV, MOV, AVI, TS …) werden Hörbücher. Dateien oder Ordner in die Warteliste ziehen, *Eigene Videos …* klicken oder ⌘O. tv2m4b erkennt Serie, Staffel und Folge am Namen, schlägt je Staffel ein Hörbuch vor, wählt die passende Tonspur (Hörfassung, dann Deutsch) und nutzt Untertitel und Bilder neben dem Video. Die Originale werden nur gelesen, nie kopiert, verändert oder gelöscht. Kopiergeschützte Dateien werden nicht verarbeitet.

### Behoben
- **Audiobookshelf ab 2.39 und 3.x: Ersetzen vorhandener Hörbücher** scheiterte (HTTP 409 bzw. 403), weil der Server dafür jetzt eine ausdrückliche Angabe und die Rechte *Ändern* und *Löschen* verlangt. Der Upload-Benutzer bekommt diese Rechte – weiterhin nur in der tv2m4b-Bibliothek; vorhandene Upload-Benutzer stellt tv2m4b beim nächsten Ersetzen selbst um. Neue Hörbücher waren nicht betroffen. Das in Version 3 entfernte „legacy API token“ hat tv2m4b nie benutzt.
- Dateinamen: Aus „Serie – Staffel 1“ wird `Serie_Staffel-1` statt `Serie_–-Staffel-1` (gilt für neue Hörbücher).
- Text aus anderen Programmen auf die Warteliste gezogen verschiebt nichts mehr.

### Dokumentation
- **Projektseite**: eigene Videos und Staffeln; in der Fußzeile dezent die weiteren Projekte von cgdd-code. `scripts/check_projects.py` prüft, ob dort Projekte fehlen.
- **Projektseite** für GitHub Pages in `docs/` (`index.html`, `styles.css`, `assets/`). Deutsch und Englisch, Hell/Dunkel, ohne externe Skripte. Die Galerie zeigt echte Screenshots der App (hell/dunkel), darin nur erfundene Titel und Perlin-Rauschen als Bilder – deutlich als Platzhalter gekennzeichnet. Veröffentlichen: Settings → Pages → Branch `main`, Ordner `/docs` → https://cgdd-code.github.io/tv2m4b-pub/
- **Projektseite überarbeitet**: für Anwender geschrieben (kürzere Texte, drei Schritte, Funktionen mit Symbolen, Beispiel-Cover mit Kapitelliste im Kopf), Quellcode-Start nur noch eingeklappt „Für Entwickler“.
- **Screenshots** (`scripts/make_screenshots.py`): Bilder sind jetzt Perlin-Rauschen statt gezeichneter Landschaften; unter jedem Bild steht eine Platzhalter-Leiste. Neu `--landing` für die Kopien der Projektseite (`docs/assets/screens/`).

## 0.3.5 – 28.11.2026

### Neu
- **Installationsfenster im DMG**: Beim Öffnen der DMG erscheint ein Fenster „tv2m4b installieren“ – die App einfach dem Pfeil nach auf den Ordner **Programme** ziehen. Darunter liegen Dokumentation und Quellcode; ein gelber Kasten erklärt kurz, was beim ersten Öffnen wegen der fehlenden Notarisierung zu tun ist.

### Geändert
- **Dokumentation der Speicherorte**: Handbuch („Wo liegen meine Dateien?“) und Technik-Beschreibung erklären jetzt den Normalfall seit 0.3.1 – Einstellungsdatei neben der App (meist im Ordner Programme), Hörbücher, Zwischendateien und Protokolle in den beim ersten Start gewählten Ordnern – mit einer Übersicht, was wo liegt. Der portable Betrieb (alles in einem Ordner) ist nur noch als Sonderfall beschrieben.
- Einstellungen: Die Ordner-Gruppe heißt „Ordner (relative Angaben beziehen sich auf den Basisordner)“ statt „relativ = neben der App“.

## 0.3.4 – 28.11.2026

### Geändert
- **Öffentliches Repository**: tv2m4b ist jetzt öffentlich unter https://github.com/cgdd-code/tv2m4b-pub. Projektseite, Fehlerberichte und Releases (in der App, im README und im Handbuch) führen dorthin.

## 0.3.3 – 22.11.2026

Ergebnis des ersten Veröffentlichungs-Checks.

### Sicherheit
- **Löschen nur noch im eigenen Arbeitsbereich**: Eine präparierte Hörbuchdatei (Cover-Kennung wie `../../…`) oder eine manipulierte Warteliste konnte tv2m4b dazu bringen, Ordner außerhalb des Arbeitsordners zu löschen. Kennungen werden jetzt geprüft, und jedes Löschen von Ordnern ist auf den Arbeits- bzw. Cover-Ordner begrenzt.
- **h2 4.4.1** (vorher 4.3.0) – behebt eine bekannte Sicherheitslücke (PYSEC-2026-3628).
- **ffmpeg** wird beim Bauen in einer festen Version (**9.1**, vorher 9.0.2) geladen und gegen eine fest hinterlegte Prüfsumme geprüft; die bisherige „neueste Version“-Adresse funktionierte zudem nicht mehr.

### Neu
- **Datenschutzhinweis** in README, Handbuch und *Über tv2m4b*: keine Telemetrie; welche Dienste wann kontaktiert werden.
- **SECURITY.md**: Sicherheitslücken vertraulich über GitHub melden.

## 0.3.2 – 22.11.2026

### Neu
- **Cover-Editor: Ausschnitt-Rahmen** statt kleiner Regler. Feld anklicken – rechts erscheint das ganze Bild mit einem hellen Rahmen für den sichtbaren Teil: **Rahmen ziehen** verschiebt, **an einer Ecke ziehen** vergrößert, **Scrollen** zoomt, **Doppelklick** setzt zurück; auch per Tastatur. Ein Zoom-Regler bleibt für die Feinjustage. Gilt für alle Raster und das Einzelbild (auch im Haupteditor).
- **Automatisch gewählte Bilder sind sofort bearbeitbar**: Ein noch nicht bearbeitetes Raster zeigt die Bilder, die tv2m4b fürs Cover nimmt – Zoomen und Verschieben funktionieren jetzt direkt; die übrigen Bilder bleiben dabei stehen. Doppelklick auf ein Quellbild ersetzt das gewählte Feld, wenn keins frei ist.
- **Willkommensdialog**: Wird „Dokumente“ mit iCloud Drive synchronisiert, schlägt tv2m4b die Ordner *Musik/tv2m4b* (Hörbücher) und die Library (Zwischendateien, Protokolle) vor – damit keine großen Videodateien in die Cloud wandern.

## 0.3.1 – 22.11.2026

### Neu
- **Willkommensdialog** beim ersten Start – und immer, wenn die Einstellungsdatei fehlt: Ordner für Hörbücher, Zwischendateien und Protokolle wählen (Vorschlag *Dokumente/tv2m4b*), Kurzanleitung, Haftungsausschluss. **Überspringen** übernimmt die Vorschläge. Startet macOS die App aus einem geschützten Ordner, erklärt der Dialog, wie man sie verschiebt.
- **Über tv2m4b** neu: Version, Projektseite, Lizenzen aller Bestandteile, Haftungsausschluss, Hinweis zur Entstehung (Vibe Coding), **Diagnose kopieren** für Fehlerberichte und **Fehler melden …**. Zu finden im Programm-Menü *tv2m4b* und in den Einstellungen.
- **Einstellungen**: Karte *Über tv2m4b* mit Version, Link zur Projektseite und Lizenz.
- **Lizenz**: tv2m4b steht unter der MIT-Lizenz. Die DMG enthält den Quellcode (Ordner *Quellcode*), weil die App GPL-Bestandteile (mutagen, FFmpeg) mitbringt.
- **README** mit Beschreibung, drei Screenshots, Installationsanleitung für Einsteiger, Vibecode-Hinweis und Haftungsausschluss; Benutzerhandbuch entsprechend ergänzt.
- Vorlage für **Fehlerberichte** auf GitHub.

### Behoben
- **Cover-Editor, Bilder auswählen**: Bei knapper Fensterhöhe ragte der Regler „links ↔ rechts“ ins Bild. Die Rasterfelder werden nicht mehr gestaucht; fehlt Platz, lässt sich das Raster scrollen.

### Intern
- Überlappungstest für alle Seiten und Dialoge; Skript für reproduzierbare Screenshots (`scripts/make_screenshots.py`).

## 0.3.0 – 22.11.2026

### Neu gestaltet – modern, nüchtern, gleiche Bedienung
- **Seitenleiste statt Reiterleiste**: Bereiche nach Arbeitsschritten geordnet (*Hörbücher erstellen*: Suche → Warteliste → Archiv; *Veröffentlichen*: WebDAV, Audiobookshelf; *Programm*: Einstellungen). Wechsel auch mit **⌘1 … ⌘6** (Menü *Darstellung*).
- Jeder Bereich hat eine **Überschrift mit einem erklärenden Satz**.
- **Zähler neben „Warteliste“**: offene Hörbücher, rot bei Fehlern.
- **Klare Knopf-Hierarchie**: je Bereich eine blaue Hauptaktion (*Suchen*, *Zur Warteliste hinzufügen*, *Abarbeitung starten*, *Freigegebene hochladen/übertragen*, *Einstellungen speichern*, im Dialog *Speichern*); *Entfernen* rot.
- **Schlichte Symbole statt Emoji** auf Knöpfen und in der Navigation – gleich auf allen macOS-Versionen, passend zu Hell- und Dunkelmodus, Akzentfarbe aus den Systemeinstellungen.
- **Leere Listen erklären den nächsten Schritt** (z. B. „Die Warteliste ist leer – in der Suche Sendungen anhaken …“; nach erfolgloser Suche „Keine Treffer“ mit Tipp).
- **Einstellungen**: einheitlich ausgerichtete Formulare, begrenzte Lesebreite; *Einstellungen speichern* steht in einer festen Leiste unten und zeigt **ungespeicherte Änderungen** an. Kein Bestätigungsfenster mehr nach dem Speichern.
- Hinweise als **getönte Bänder** (Info blau, Warnung orange, Gefahr rot) statt fester Farben; Hinweistexte mit ausreichendem Kontrast (WCAG AA).
- Zustände (✓ / ✕ / !) immer mit Zeichen **und** Farbe statt Emoji.
- Suche: Lupe und Löschen-Knopf im Suchfeld, Senderauswahl kompakter (Zusammenfassung in derselben Zeile), Trefferzahl links unten, Hörfassungen dezenter hinterlegt.
- Warteliste: Hörbücher mit Buch-Symbol statt 📚 (auch „Titel kopieren“ liefert jetzt den Titel ohne Emoji).

## 0.2.17 – 17.11.2026

### Neu
- Audiobookshelf hinter **Cloudflare** (höchstens 100 MB je Upload): **Upload-User erzeugen …** im Bereich *Anmeldung* richtet einen eingeschränkten **Upload-Benutzer** (darf nur hochladen, nur in die tv2m4b-Bibliothek) und eine **Upload-Adresse am Cloudflare vorbei** ein (z. B. IP im Heimnetz oder per VPN). Grüner Punkt daneben = eingerichtet und in Benutzung.
  - Prüft, ob der Benutzer schon existiert; Kennwort zufällig und nicht gespeichert, *Kennwort ändern* möglich.
  - **Mehrere Rechner**: jeder bekommt einen eigenen Schlüssel für denselben Upload-Benutzer (*Schlüssel für diesen Rechner erneuern* – ohne Kennwort); Übersicht und Löschen einzelner Rechner-Schlüssel.
  - Upload-Adresse wird geprüft (derselbe Server?); http möglich, mit deutlicher Warnung.
  - Beim Übertragen: Upload-Adresse erreichbar → alle Uploads darüber; sonst kleine Hörbücher über Cloudflare, größere warten (*⏸ zu groß für den Weg über Cloudflare*).
- Cloudflare wird erkannt; die Meldung „HTTP 413“ wird verständlich erklärt.

## 0.2.16 – 17.11.2026

### Behoben
- Metadaten bearbeiten: Nach dem Speichern meldete der Dialog teils weiter „Die Änderungen wurden noch nicht gespeichert“ (obwohl gespeichert war) und ließ sich nur mit „Nicht speichern“ schließen. Ursache: Das Neuladen nach dem Speichern scheiterte. Jetzt gilt das Gespeicherte trotzdem als gespeichert, und es erscheint ein Hinweis.

### Neu
- Unerwartete Programmfehler werden mit allen Details ins Protokoll geschrieben (*Ablage → Protokoll anzeigen*) – bisher gingen sie in der fertigen App verloren.

## 0.2.15 – 17.11.2026

### Neu
- **Abgleich mit Audiobookshelf** im Reiter 🎧 Audiobookshelf:
  - **Abgleichen** zeigt je Hörbuch: neu, geändert, aktuell, nur durch Löschen und neu Anlegen, nicht freigegeben, nur auf dem Server.
  - **⇪ Freigegebene übertragen** lädt neue Hörbücher hoch und **ersetzt geänderte an Ort und Stelle** – Hörfortschritt und Lesezeichen bleiben. Danach setzt tv2m4b Titel, Autor (Sender), Serie (Thema) mit Folgennummer, Genre, Jahr, Beschreibung, Kapitel und Cover aus der Datei. Mit Fortschrittsbalken und *Abbrechen*.
  - Hörbücher, die sich nur durch **Löschen und neu Anlegen** ersetzen lassen, werden gesammelt und einzeln zur Freigabe vorgelegt – mit Warnung, dass Hörfortschritt und Lesezeichen verloren gehen.
  - tv2m4b merkt sich die Kennung jedes Hörbuchs in Audiobookshelf und erkennt es wieder, auch wenn Sender oder Thema später geändert werden.
  - In Audiobookshelf wird sonst nie etwas gelöscht.

## 0.2.14 – 17.11.2026

### Behoben
- Reiter **Audiobookshelf**: Die Ergebnisse von *Verbindung prüfen* (Server, Zertifikat) waren auf dem Mac abgeschnitten, das Adressfeld zu schmal. Felder nutzen jetzt die volle Breite, Texte stehen vollständig da (Fingerabdruck in zwei Zeilen). Gleiches Formular-Verhalten im Reiter WebDAV.
- **Bibliothek anlegen**: Kann der Server den Ordner nicht anlegen („Invalid folder directory“, meist keine Schreibrechte an dieser Stelle), bleibt der Dialog offen und erklärt, was zu tun ist – man kann gleich einen anderen Ordner wählen.

## 0.2.13 – 17.11.2026

### Neu
- Reiter **🎧 Audiobookshelf** (Verbindung einrichten; Hochladen folgt in der nächsten Version):
  - **Server**: Adresse und *Verbindung prüfen* (Version, Zertifikat). Nicht anerkannte (z. B. selbst erstellte) Zertifikate werden mit Fingerabdruck zur Bestätigung gezeigt; danach gilt nur noch genau dieses, eine Änderung wird gemeldet. Unverschlüsseltes `http://` nur nach Rückfrage und mit rotem Warnband.
  - **Anmeldung** mit Benutzername und Passwort (nicht gespeichert): tv2m4b legt einen eigenen **API-Schlüssel** an und speichert nur diesen (Schlüsselbund). *Abmelden* löscht ihn auf dem Server.
  - **Bibliothek** wählen oder **anlegen** – mit Ordnerwahl über den Dateibrowser des Servers; Ordner, die sich mit einer vorhandenen Bibliothek überschneiden, sind gesperrt.
  - Tabelle der Hörbücher mit Freigabe-Haken (wie Spalte *ABS* im Archiv).

## 0.2.12 – 17.11.2026

### Neu
- **Freigaben**: Im Archiv drei neue Spalten mit Haken – **WebDAV**, **ABS** (Audiobookshelf, Reiter folgt) und **Beide** (halb gefüllt, wenn nur eins freigegeben ist). Für mehrere Hörbücher per Rechtsklick → *Freigeben* / *Freigabe zurücknehmen*. Gespeichert in `.tv2m4b-status.json` im Archivordner; die Hörbücher selbst ändern sich dadurch nicht.
- Eigener Reiter **☁️ WebDAV**: Verbindung (aus den Einstellungen umgezogen), Tabelle mit Freigabe und Zustand je Hörbuch (neu, geändert, aktuell, nicht freigegeben, nur auf dem Server), **WebDAV abgleichen**, **⇪ Freigegebene hochladen**, **Abbrechen**.

### Geändert
- WebDAV lädt **nur noch freigegebene** Hörbücher hoch. Nach dem Update ist nichts freigegeben – bitte die gewünschten Hörbücher einmal freigeben.
- Archiv: Die WebDAV-Knöpfe und die Spalte „WebDAV“ (Zustand) sind in den neuen Reiter gewandert; die Archiv-Spalte „WebDAV“ ist jetzt der Freigabe-Haken.
- Auf dem Server wird weiterhin nie etwas gelöscht.

## 0.2.11 – 17.11.2026

### Neu
- Cover-Editor: **sechs Collagen mit zwei Bildern** – übereinander 50:50, 75:25 und 25:75 sowie nebeneinander 50:50, 75:25 und 25:75. Sie erscheinen auch in den Zufallsvorschlägen.
  - Liegt der Titel auf der Seite des schmalen Streifens (75:25 mit Titel unten, 25:75 mit Titel oben), werden Titel und Untertitel in den Streifen eingepasst; in den Zufallsvorschlägen ist das immer so.
  - Rechtsklick auf ein Feld: **Bilder tauschen**. Der Hinweis unter dem Raster nennt, auf welchem Bild der Titel liegt.
- **16 neue Schriften**: Sekuya, Exile, Montserrat Alternates, Russo One, Smooch Sans, Delius, Metal Mania, Black Ops One, Rammetto One, Grenze Gotisch, Protest Guerrilla, Monoton, Edu AU VIC WA NT Hand, Bruno Ace SC, Coral Pixels, Caesar Dressing – alle mit Umlauten, ß, „“ und –.
- Schriftauswahl alphabetisch, **jeder Name in seiner eigenen Schrift** mit kurzer Beschreibung.
- Zufallsvorschläge: Zierschriften (Monoton, Coral Pixels, Metal Mania, Caesar Dressing, Grenze Gotisch, Edu Hand, UnifrakturCook) kommen seltener vor als gut lesbare.
- **Eigener Titel** mit Haken: ohne Haken ausgegraut mit dem automatischen Titel, mit Haken bearbeitbar und mit dem angezeigten Titel vorbelegt.

### Geändert
- Der Kasten **Texte und Kürzung** steht direkt unter **Schrift und Farben**.
- **Terminal Grotesque** entfällt; ältere Cover-Einstellungen mit dieser Schrift bekommen beim Bearbeiten **Monoton**.
## 0.2.10 – 17.11.2026

### Behoben
- Dialog „Metadaten bearbeiten“: Text, der in eine Kapitelzelle getippt, aber noch nicht mit der Eingabetaste bestätigt war, wurde von **Speichern** übergangen und ging verloren – bzw. wurde erst nach dem Speichern übernommen, sodass beim Schließen die Rückfrage „noch nicht gespeichert“ erschien. Speichern, Schließen, Alle ersetzen, Spalte leeren und Texte neu generieren übernehmen eine offene Zelle jetzt zuerst, auch vom verdeckten Reiter.
- Die Eingabetaste in einem Feld des Dialogs öffnete das Menü „Vorschlag“ (Album). Sie löst jetzt keinen Knopf mehr aus; in *Suchen* und *Ersetzen durch* führt sie „Alle ersetzen“ aus.

### Neu
- Die Rückfrage beim Schließen zählt auf, was ungespeichert ist (Felder, Kapiteltitel, neu zu beschriftende Kapitelbilder); dasselbe steht im Protokoll.
- **⌘S** speichert im Dialog.

## 0.2.9 – 16.11.2026

### Neu
- Reiter **Kapitel**: Knopf **Texte aus Metadaten neu generieren** (Bildtexte oben und unten aller Kapitel aus den aktuellen Metadaten) und **Spalte leeren** für Titel, Bildtext oben und Bildtext unten (auch per Rechtsklick auf die Spaltenüberschrift).
- **Kurzbeschreibung**: wird aus der Beschreibung jetzt mit **vollem Text** übernommen. Neuer Knopf **Auf 255 Zeichen kürzen** und **Aus Beschreibung** (vollen Text wieder übernehmen).

### Geändert
- Die 255 Zeichen der Kurzbeschreibung sind keine Grenze mehr, sondern ein Hinweis: Technisch ist das Feld nicht begrenzt; manche Player (v. a. von Apple) zeigen nur 255 Zeichen.

## 0.2.8 – 16.11.2026

### Neu
- **Kapitelbilder oben und unten beschriftet**: oben wie bisher „Kapitel Eins: Hörbuchtitel“, unten bei Serien der Folgentitel („S1·E2 – Die Welle“, auf allen Bildern der Folge; ersetzt die kleine Einblendung unten links), bei Einzelsendungen der Kapiteltitel (erstes Kapitel unten frei). Beide Texte werden in ihren Rand eingepasst.
- Dialog „Metadaten bearbeiten“, Reiter **Kapitel**: Spalten **Bildtext oben** und **Bildtext unten**, mit Vorbelegung, frei änderbar.
  - **Live-Vorschau** des gewählten Kapitelbilds, so wie es nach dem Speichern aussieht; zu lange Texte werden orange markiert.
  - Bildtexte **folgen** Hörbuchtitel bzw. Kapiteltitel, solange sie nicht von Hand geändert wurden.
  - **Suchen und Ersetzen** mit Wahl der Spalte (Titel, Bildtext oben/unten, alle).
  - Rechtsklick: **Vorbelegung wiederherstellen** für eine Zeile oder alle Kapitel.
  - **Nur geänderte Bilder** werden neu erzeugt; die Texte werden in der Datei vermerkt und beim nächsten Öffnen angezeigt.
  - Ältere Hörbücher: Hinweis und Knopf **Alle Bilder neu beschriften**; bei Serien wird die Folge je Kapitel aus den gespeicherten Folgenlängen ermittelt.
- **Kurzbeschreibung** als eigenes, bearbeitbares Feld (max. 255 Zeichen, mit Zähler). Sie folgt der Beschreibung, bis man sie selbst ändert.

### Geändert
- Mehr Abstand zwischen den übereinanderliegenden Knöpfen in Archiv und Warteliste.

## 0.2.7 – 16.11.2026

### Neu
- **Metadaten bearbeiten** (Archiv, ersetzt „Metadaten und Bilder anzeigen“): Titel, Album, Interpret, Albuminterpret, Komponist/Sprecher, Thema, Datum, Genre, Beschreibung und Kommentar direkt ändern. Gespeichert wird erst mit „Speichern“, sicher über eine Kopie und ohne neu zu kodieren. Geänderte Felder sind mit ● markiert, beim Schließen fragt der Dialog nach. Dateiname und Cover bleiben unverändert; technische Felder bleiben schreibgeschützt.
  - Beim Album bietet **Vorschlag** die drei Varianten der Einstellung „Album-Feld“ an; eine Vorschau zeigt, wie ein Player Titel, Album und Interpret darstellt.
  - Reiter **Kapitel**: Kapiteltitel per Doppelklick bearbeiten, **Suchen und Ersetzen** in allen Titeln (z. B. „ (Audiodeskription)“ entfernen).
  - **Kapitelbilder neu beschriften**: Nach einer Titeländerung wird „Kapitel Eins: Titel“ im oberen Rand neu geschrieben. Der Rand wird dafür aus dem Bild selbst neu erzeugt – funktioniert auch bei allen vorhandenen Hörbüchern, ohne zusätzlich gespeicherte Bilder.
  - Reiter **Cover und Bilder** mit Knopf **🎨 Cover gestalten …** (wie im Archiv).
  - Neuer Reiter **Alle Felder** mit allen Feldern der Datei zum Nachlesen.
- **Kontextmenüs** überall, wo man etwas auswählen kann: Wert/Feld/alle Felder kopieren, Kapiteltitel/Startzeit/Kapitelliste kopieren, Bild anzeigen/kopieren/sichern unter …; im Archiv Dateiname/Pfad kopieren, in Suche und Warteliste Titel (und Mediathek-Adresse) kopieren.
- Qt-eigene Texte auf **Deutsch** (z. B. Rechtsklick in Textfeldern: „Kopieren“ statt „Copy“, Knöpfe in Rückfragen).
- **Album-Feld für vorhandene Hörbücher**: alle über Einstellungen → Metadaten → „Auf vorhandene Hörbücher anwenden …“, markierte per Rechtsklick im Archiv. Der Knopf im Archiv entfällt.

### Behoben
- **Fenster zu breit für ein 13″-MacBook**: Das Fenster ließ sich nicht schmaler als 1592 Punkt machen. Die Knöpfe in Archiv, Warteliste und Suche stehen jetzt in zwei Zeilen, Zusammengehöriges untereinander (z. B. „WebDAV abgleichen“ über „Neue und geänderte hochladen“). Mindestbreite jetzt etwa 810 Punkt; Hauptfenster und Metadaten-Dialog öffnen nie größer als der Bildschirm.
- Erneutes Schreiben von Kapiteln lässt die alten Kapiteldaten nicht mehr in der Datei zurück.

## 0.2.6 – 15.11.2026

### Neu
- **Hilfe → tv2m4b-Benutzerhandbuch** (⌘?): öffnet das Benutzerhandbuch als PDF. Es steckt jetzt in der App selbst und ist damit auch ohne das DMG verfügbar.
- DMG aufgeräumt: neben `tv2m4b.app` nur noch der Ordner **Dokumentation** (Benutzerhandbuch und Technik, je als PDF und Markdown).

## 0.2.5 – 15.11.2026

### Neu
- **Dokumentation als PDF**: Benutzerhandbuch und technische Dokumentation liegen im DMG jetzt als PDF *und* als Markdown. Die PDFs haben eine Titelseite mit Version und Datum, ein verlinktes Inhaltsverzeichnis, anklickbare Querverweise und Seitenzahlen. Sie werden bei jedem Build automatisch aus den Markdown-Dateien erzeugt (`scripts/build_docs.py`, ohne zusätzliche Abhängigkeit).

### Behoben
- Technische Dokumentation: Versionsangabe im Kopf war veraltet.

## 0.2.4 – 15.11.2026

### Neu
- **Einstellung „Album-Feld enthält“** (Einstellungen → Metadaten): **Titel** (neue Vorgabe), **Thema / Sendereihe** (bisheriges Verhalten) oder **Thema: Titel** (ohne Dopplung, wenn der Titel das Thema schon enthält). Viele Player zeigen das Album an erster Stelle; statt der allgemeinen Sendereihe („Geschichte - Das 20. Jahrhundert“) steht dort jetzt der Titel. Mit Vorschau am Beispiel.
- Das Thema bleibt immer in *Gruppierung* und *TV-Sendung* erhalten. Das Cover ist unabhängig vom Album-Feld.
- **Album-Feld aktualisieren …** im Archiv (alle Hörbücher, per Rechtsklick nur die markierten): stellt vorhandene Dateien um, ohne neu zu kodieren.
- Benutzerhandbuch: Abschnitt „Metadaten im Hörbuch“ mit vollständigem Beispiel, welches Feld woraus und warum entsteht.

### Behoben
- **Häkchen-Kästchen fehlten** in Suche und Warteliste ab der zweiten Zeile (beobachtet unter macOS 27). tv2m4b zeichnet die Kästchen jetzt selbst: in jeder Zeile sichtbar, mit deutlichem Rand, unabhängig von macOS-Version und Skalierung, im Hell- und Dunkelmodus. Gilt auch für den Serien-Dialog. Leertaste schaltet das Häkchen der aktuellen Zeile.
- **WebDAV**: Lokal geänderte Dateien (neues Cover, Album-Feld) werden auch dann erneut hochgeladen, wenn ihre Größe gleich geblieben ist (Vergleich zusätzlich nach Änderungszeit). Die Spalte *WebDAV* zeigt dafür „geändert – neu hochladen“.

## 0.2.3 – 14.11.2026

### Geändert
- **Videobilder fürs Cover: feste Zahl statt Intervall.** Eingestellt wird nur noch die Zahl (Vorgabe 50, 0 = aus) – sie gilt für das **ganze Hörbuch**, unabhängig von der Länge. Bei Serien wird sie nach Länge auf die Folgen verteilt (je mindestens 3). Ersetzt „alle … s, höchstens … pro Folge“; ein alter Höchstwert wird übernommen.
- Die Bilder sind gleichmäßig verteilt, Anfang und Ende (je 3 %: Logo, Vorspann, Abspann) bleiben frei; Mindestabstand 10 s.
- Schwarze oder fast gleiche Bilder werden durch Bilder aus der Nähe ersetzt statt einfach verworfen – die Zahl wird so meist erreicht.

## 0.2.2 – 14.11.2026

### Neu
- **Beschriftete Kapitelbilder**: Im oberen unscharfen Rand jedes Kapitelbilds steht „Kapitel Eins: Hörbuchtitel“ (Nummer durchgehend im ganzen Hörbuch, als Wort bis Zwölf, danach als Ziffer). Die Schrift passt sich dem verfügbaren Platz an (16:9 ≈ 22 %, 4:3 ≈ 12 % der Höhe); Bilder ohne unscharfen Rand bleiben unbeschriftet. Abschaltbar unter Einstellungen → Verarbeitung („Kapitelbilder beschriften“, Standard an). Gilt für neu erstellte Hörbücher.

### Verbessert
- Der Cover-Editor erkennt den scharfen Kern von Kapitelbildern auch mit Beschriftung oben und Folgen-Einblendung unten zuverlässig.

## 0.2.1 – 14.11.2026

### Neu (Cover-Editor, „Frei gestalten“)
- Je Element (Titel, Untertitel, Fußzeile, Plaketten) ein **Haken** zum Ein-/Ausblenden – gekoppelt mit dem Bereich „Elemente“ (der Plaketten-Haken schaltet beide Plaketten) – und ein **↺** zurück auf die automatische Position; ↺ auch für Ausrichtung und Breite, dazu **„Alle zurücksetzen“**.
- **Freitext**: anfangs aus, mehrzeilig, mit Position, Größe (50–300 %) und Schrift wie Titel bzw. Untertitel; in der Vorschau ziehbar.
- Vorschau: **Einrasten an der Bildmitte** mit Hilfslinie, **Pfeiltasten** verschieben das angeklickte Element (1 %, mit ⇧ 5 %), Auswahlrahmen.

### Behoben
- Einstellungsspalte etwas breiter, kein waagerechter Rollbalken mehr (mit Regressionstest).

## 0.2.0 – 14.11.2026

### Neu
- **Cover-System**: Serien-Cover mit Seriennamen, „Staffel · Folgen“ und Plakette („E7–E11“, „Hörfassung“), Serienmotiv aus mehreren Folgen, halbtransparentes Band; Einblendung „S1·E2“ auf dem ersten Kapitelbild jeder Folge.
- **Cover-Editor** im Archiv mit Live-Vorschau und **10 Vorschlägen**, davon **5 Collagen** aus den lokal gespeicherten Bildern; 11 freie Schriften (OFL); Farben, Umrandung, Band (volle Breite oder nur hinter dem Text), Größenregler, Kürzungsregeln, eigene Texte.
- **Bildauswahl**: Webseiten-, Kapitel- und Videobilder; Einzelbild und **Collage-Raster** (2×2, 3×3, 3 Zeilen, 3 Spalten) per Drag & Drop, leere Felder in Grundfarbe, Ausschnitt in beide Richtungen und Vergrößerung pro Feld (Regler, Trackpad), Einzelbild-Zoom bis 400 %.
- **Frei gestalten**: Titel, Untertitel, Fußzeile und Plaketten per Regler oder Ziehen in der Vorschau platzieren; Ausrichtung und Breite des Titelblocks.
- **Lokaler Cover-Speicher**: Cover-Bilder und Videobilder (alle 321 s, max. 50 je Folge) liegen lokal statt in der Hörbuchdatei; automatisches Aufräumen, wenn das Hörbuch aus dem Archiv verschwindet.
- **Warteliste**: Häkchen-Auswahl, Kontextmenüs, Zusammenführen über Hörbuch-Grenzen, Drag & Drop, **Serienerkennung** mit Vorschau (Folgennummern, Staffeln, Duplikate, Lücken), Rückgängig (⌘Z).
- **Suche**: Häkchen über mehrere Suchen hinweg, „Ausgewählte zur Warteliste hinzufügen“.
- **Netzwerk**: Namensauflösung wahlweise über Cloudflare oder Quad9 (DNS-over-HTTPS), Standard „Automatisch“; verständliche Fehlermeldungen; Diagnose `tv2m4b --dns-test`.

### Verbessert
- Audioextraktion etwa **7× schneller** (Lautheit messen und linear anpassen; dynamische Angleichung als Option).
- Seriennamen werden aus den Folgentiteln abgeleitet (nicht aus Rubriken wie „Doku & Reportage“).
- Metadaten-Ansicht ohne Beachball: Binärdaten ausgeblendet, lange Werte gekürzt, Detailfeld.
- Spaltenbreiten in Warteliste und Serien-Dialog frei verstellbar.

### Behoben
- Lauffähig ab macOS 15 (vorher nur macOS 26).
- Abstürze bei Hintergrundaufgaben (z. B. WebDAV-Test) und beim Tab-Wechsel.
- Doku: Kapitelbilder werden von Apple Bücher und audiobookshelf nicht angezeigt (Einschränkung dieser Apps).

## 0.1.0 – 14.11.2026
- Erste Version: Suche über MediathekViewWeb, Warteliste mit Gruppen, Download in kleinster Qualität, HE-AAC-v2-Kodierung über afconvert, Kapitel mit Namen aus Untertiteln und Kapitelbildern, Cover, Metadaten, Archiv, WebDAV-Upload, portabler Modus.
