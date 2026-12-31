# tv2m4b – Benutzerhandbuch

**Hörbuchgenerator aus Fernsehsendungen des öffentlich-rechtlichen Rundfunks**

tv2m4b sucht Sendungen in den Mediatheken von ARD, ZDF, ORF, SRF, 3sat, ARTE und vielen weiteren Sendern und macht daraus kompakte Hörbücher im Format **M4B**. Die Hörbücher enthalten Kapitel mit Namen und Bildern, ein Cover und ausführliche Metadaten. Besonders geeignet sind **Hörfassungen** (Audiodeskription): Dort beschreibt eine Sprecherin oder ein Sprecher zusätzlich das Bildgeschehen. Auch [eigene Videodateien](#eigene-videos-importieren) und ganze Staffeln lassen sich umwandeln.

> Die Inhalte der Mediatheken sind urheberrechtlich geschützt. Die Hörbücher sind nur für den privaten Gebrauch bestimmt.

Zwei durchgehende Beispiele mit Bildern stehen auf der Projektseite: [Mediathek-Doku als Hörbuch speichern](https://cgdd-code.github.io/tv2m4b-pub/mediathek-doku-als-hoerbuch/) und [Video in ein Hörbuch umwandeln](https://cgdd-code.github.io/tv2m4b-pub/video-in-hoerbuch-umwandeln/).

---

## 1. Installation

Voraussetzungen: ein Mac mit Apple-Chip (M1 oder neuer) und **macOS 15 (Sequoia) oder neuer**. Python, ffmpeg usw. musst du **nicht** installieren, alles ist in der App enthalten. `afconvert` gehört zu jedem macOS.

tv2m4b ist nicht bei Apple registriert („notarisiert“). macOS fragt deshalb beim **ersten** Öffnen einmal nach. Schritt für Schritt:

1. **DMG öffnen**: Doppelklick auf `tv2m4b-<version>.dmg`. Es öffnet sich ein Fenster „tv2m4b installieren“: oben **tv2m4b**, ein Pfeil und der Ordner **Programme**, darunter die Ordner **Dokumentation** (dieses Handbuch und die Technik-Beschreibung als PDF und Markdown) und **Quellcode**. Ein gelber Kasten weist auf die fehlende Notarisierung hin (Schritte 3 und 4).
2. **App kopieren**: Ziehe **tv2m4b** im DMG-Fenster auf den Ordner **Programme** (dem Pfeil nach). Alternativ geht auch ein eigener Ordner. Starte die App *nicht* direkt aus dem DMG-Fenster – sonst führt macOS sie aus einem geschützten Ordner aus (siehe Hinweis unten).
3. **Erstes Öffnen**: Doppelklick auf tv2m4b. macOS meldet, dass die App nicht überprüft werden konnte. Klicke auf **Fertig** – *nicht* auf „In den Papierkorb legen“.
4. **Freigeben**: Öffne **Systemeinstellungen → Datenschutz & Sicherheit** und scrolle ganz nach unten. Dort steht „tv2m4b wurde blockiert …“. Klicke auf **Dennoch öffnen** und bestätige mit deinem Passwort oder Touch ID. Im nächsten Fenster noch einmal **Dennoch öffnen**.
   Alternativ im Terminal: `xattr -dr com.apple.quarantine /Applications/tv2m4b.app` (Pfad ggf. anpassen).
   Wird die App per USB-Stick kopiert, entfällt dieser Schritt meist; nach Download, AirDrop oder Mail ist er nötig.
5. **Willkommen**: tv2m4b startet mit dem [Willkommensdialog](#willkommensdialog-beim-ersten-start).

Ab jetzt startet tv2m4b ganz normal per Doppelklick. Das Benutzerhandbuch steckt auch in der App: **Hilfe → tv2m4b-Benutzerhandbuch** (⌘?) öffnet es jederzeit, auch wenn das DMG längst gelöscht ist.

### Willkommensdialog beim ersten Start

Beim ersten Start – und immer dann, wenn die Einstellungsdatei `tv2m4b.ini` fehlt – begrüßt dich ein kurzer Dialog in drei Schritten:

1. **Willkommen**: was tv2m4b macht. Startet macOS die App aus einem geschützten Ordner (direkt aus dem DMG oder dem Download-Ordner), steht hier ein Hinweis, die App erst zu verschieben.
2. **Ordner**: wo fertige Hörbücher (*Archiv*), Zwischendateien (*Arbeitsordner*) und *Protokolle* liegen sollen. Vorgeschlagen ist `Dokumente/tv2m4b/archiv`, `…/arbeit` und `…/logs`; mit **Wählen …** suchst du andere Ordner aus.
   Wird dein Ordner **Dokumente mit iCloud Drive synchronisiert** (Systemeinstellung „Schreibtisch & Dokumente“), erkennt tv2m4b das und schlägt stattdessen vor: Hörbücher in **Musik/tv2m4b**, Zwischendateien in `~/Library/Application Support/tv2m4b/arbeit` und Protokolle in `~/Library/Logs/tv2m4b` – so wandern keine großen Videodateien in die Cloud.
3. **So geht's**: Kurzanleitung und Haftungsausschluss.

**Überspringen** übernimmt die Vorschläge (bzw. was du schon eingetragen hast) und startet sofort. Alles lässt sich später in den [Einstellungen](#9-einstellungen) ändern.

### Wo liegen meine Dateien?

tv2m4b speichert an zwei Arten von Orten:

* Die **Einstellungsdatei** `tv2m4b.ini` liegt immer im **Basisordner**: dem Ordner, in dem die App liegt. Nach der normalen Installation ist das der Ordner **Programme**, die Datei heißt dann `/Programme/tv2m4b.ini` (im Terminal `/Applications/tv2m4b.ini`). Die Datei ist eine Textdatei und darf auch von Hand geändert werden. Ausnahme: Darf dein Benutzerkonto dort nicht schreiben (Standardkonto ohne Administratorrechte) oder startet macOS die App aus einem geschützten Ordner (siehe Hinweis unten), liegt sie in `~/Library/Application Support/tv2m4b`.
* **Hörbücher, Zwischendateien und Protokolle** liegen in den Ordnern, die du im [Willkommensdialog](#willkommensdialog-beim-ersten-start) festlegst. Die Vorschläge:

| Was | Vorschlag | Vorschlag, wenn „Dokumente“ in iCloud liegt |
|---|---|---|
| Fertige Hörbücher (*Archiv*) | `Dokumente/tv2m4b/archiv` | `Musik/tv2m4b` |
| Zwischendateien und Warteliste (*Arbeitsordner*) | `Dokumente/tv2m4b/arbeit` | `~/Library/Application Support/tv2m4b/arbeit` |
| Protokolle | `Dokumente/tv2m4b/logs` | `~/Library/Logs/tv2m4b` |

Im Normalfall sieht das so aus:

```
Programme/
├── tv2m4b.app     ← die App (wird nie verändert)
└── tv2m4b.ini     ← Einstellungen

Dokumente/tv2m4b/
├── archiv/        ← die fertigen Hörbücher (.m4b) und die Freigaben (.tv2m4b-status.json)
├── arbeit/        ← Zwischendateien, gespeicherte Warteliste, Cover-Bilder (cover/)
└── logs/          ← Protokolle für die Fehlersuche (tv2m4b.log, absturz.log)
```

In der INI steht `~/Documents/tv2m4b/…` – das passt für jeden Benutzer des Macs. Alle drei Ordner lassen sich jederzeit in den [Einstellungen](#9-einstellungen) ändern; dort stehen auch Basisordner und Pfad der Einstellungsdatei. **Passwörter und Schlüssel** (WebDAV, Audiobookshelf) liegen im macOS-Schlüsselbund, sofern du das nicht abschaltest.

**Sonderfall: alles in einem Ordner** (z. B. auf einem USB-Stick). Liegt die App in einem eigenen, beschreibbaren Ordner und trägst du in den Einstellungen **relative** Ordner ein (`archiv`, `arbeit`, `logs`), legt tv2m4b sie neben der App an. Dann lässt sich der ganze Ordner samt App, Einstellungen und Hörbüchern verschieben oder kopieren („portabler Betrieb“). Bis Version 0.3.0 war das die Vorgabe.

> **Hinweis:** Startest du die App direkt aus dem DMG oder dem Download-Ordner, ohne sie vorher zu verschieben, führt macOS sie aus einem schreibgeschützten Ordner aus („App Translocation“). Willkommensdialog und Einstellungen zeigen dann einen Hinweis; die Einstellungsdatei liegt so lange in `~/Library/Application Support/tv2m4b`.

> **Neuer Mac oder App verschoben?** Fehlt im neuen Basisordner die `tv2m4b.ini`, erscheint der Willkommensdialog erneut. Trage dort die bisherigen Ordner ein (oder kopiere die alte `tv2m4b.ini` neben die App) – Hörbücher und Warteliste sind dann wieder da.

### Das Programmfenster

Links steht die **Seitenleiste** mit allen Bereichen, nach Arbeitsschritten geordnet:

| Abschnitt | Bereiche |
|---|---|
| **Hörbücher erstellen** | **Suche** → **Warteliste** → **Archiv** |
| **Veröffentlichen** | **WebDAV**, **Audiobookshelf** |
| **Programm** | **Einstellungen** |

* Mit **⌘1 … ⌘6** (Menü *Darstellung*) springst du direkt zu einem Bereich, in der Reihenfolge der Seitenleiste.
* Jeder Bereich beginnt mit einer Überschrift und einem Satz, wofür er da ist.
* Neben **Warteliste** zeigt eine Zahl, wie viele Hörbücher noch offen sind. Ist sie **rot**, sind so viele Hörbücher fehlgeschlagen; der Tooltip erklärt die Zahl.
* Pro Bereich ist die **Hauptaktion blau** hervorgehoben (z. B. *Suchen*, *Abarbeitung starten*, *Freigegebene hochladen*). Aktionen, die etwas entfernen, sind **rot** beschriftet.
* Leere Listen sagen, was als Nächstes zu tun ist (z. B. „Die Warteliste ist leer – in der Suche Sendungen anhaken …“).
* Hell- und Dunkelmodus folgen den macOS-Systemeinstellungen, die Akzentfarbe der Systemeinstellung *Erscheinungsbild → Farbakzent*.
* Zustände werden nie nur über Farbe angezeigt, sondern immer zusätzlich mit Zeichen und Text: **✓** in Ordnung, **✕** Fehler, **!** Warnung.

---

## 2. Suchen

Bereich **Suche**:

1. Suchbegriff eingeben, z. B. `Tatort` oder `Terra X`, und **Enter** drücken (oder **Suchen**). Das **×** im Suchfeld leert es.
   Gesucht wird in Titel und Thema, auf Wunsch auch in der Beschreibung. Mit `Tatort Hörfassung` erscheinen nur Hörfassungen.
   Du kannst auch die **Adresse** einer Sendung oder Serie aus der Mediathek von ARD, ZDF, 3sat oder ARTE einfügen.
2. **Filter**:
   * **Sender**: Mit den Kästchen *Deutschland*, *Österreich*, *Schweiz* und *International* wählst du alle Sender eines Landes auf einmal. Über **Einzelne Sender ▸** stellst du beliebige Kombinationen zusammen. Ist nichts gewählt, wird in allen Sendern gesucht. Ausgegraute Sender (ORF, SRF, DW, ARTE auf Französisch und Englisch) gibt es nur über MediathekViewWeb, siehe [Wo gesucht wird](#wo-gesucht-wird).
   * **Laufzeit von … bis …** in Minuten, z. B. *80 bis beliebig* für Spielfilme.
   * **Dubletten ausblenden**: Dieselbe Sendung erscheint oft mehrfach (verschiedene Sender oder Fassungen). Angezeigt wird dann nur eine Version, bevorzugt die Hörfassung.
   * **Hörfassungen zuerst** und **nur Hörfassungen**.
3. **Hörfassungen** (Titel mit „Hörfassung“ oder „Audiodeskription“) sind **dezent gelb hinterlegt, fett und mit ★ markiert**.
4. Sendungen mit **✓** in der ersten Spalte liegen schon in der Warteliste oder im Archiv.
5. Ein Klick auf eine Zeile zeigt die Beschreibung und einen Link zur Mediathek-Seite.
6. **Weitere Treffer laden** holt die nächsten Ergebnisse. Links daneben steht die Zahl der Treffer.
7. Ein gelber Hinweis über der Liste sagt, wenn ein Sender gerade nicht antwortet oder Sendungen gesperrt sind (Jugendschutz: ab 16 erst ab 22 Uhr, ab 18 ab 23 Uhr, jeweils bis 6 Uhr). Die Treffer der übrigen Sender erscheinen trotzdem.

Ergibt eine Suche genau **einen** Treffer (und keine Serie), wandert er automatisch in die Warteliste. Das lässt sich in den Einstellungen abschalten.

### Ganze Staffel laden

Findet die Suche eine Serie, erscheint über der Liste die Zeile **Serie**:

1. Serie und **Staffel** wählen. Die neueste Staffel steht oben. Dieselbe Serie kann bei ARD und ZDF auftauchen; nimm den Sender, von dem sie stammt.
2. **Staffel laden** klicken. Alle verfügbaren Folgen stehen dann in der Liste und sind angehakt, wenn vorhanden als Hörfassung. Folgen, die schon in der Warteliste oder im Archiv liegen, bleiben ohne Häkchen.
3. **Als ein Hörbuch** legt die Staffel fertig sortiert in die Warteliste. Gibt es nur einen Teil der Folgen als Hörfassung, fragt tv2m4b vorher nach (siehe [Gemischte Fassungen](#gemischte-fassungen)).

Reihen ohne Staffeln, z. B. Magazine, bieten stattdessen **Folgen laden** mit den neuesten Folgen (höchstens 96). Die ZDF-Mediathek hat manchmal Lücken: Staffeln, die dort fehlen, stehen nicht zur Auswahl.

### Wo gesucht wird

Seit Version 0.5.0 fragt tv2m4b die Mediatheken von ARD (mit den Dritten, ARD-alpha, ONE, KiKA, funk, phoenix), ZDF, 3sat und ARTE **direkt**. ZDFneo, ZDFinfo und ZDFtivi laufen dort unter „ZDF“.

In den [Einstellungen](#9-einstellungen) unter **Suche** kannst du stattdessen **MediathekViewWeb** wählen. Das lohnt sich, wenn du Sendungen von ORF, SRF oder DW suchst, ganze Sender ohne Suchbegriff auflisten willst oder eine Mediathek gerade nicht antwortet. Ganze Staffeln und eingefügte Adressen gibt es dort nicht.

## 3. Zur Warteliste hinzufügen

1. In der Ergebnisliste vor jeder Sendung, die du haben möchtest, das **Häkchen** setzen: Klick auf das Kästchen, **Doppelklick** auf die Zeile oder **Leertaste**. Die Kästchen zeichnet tv2m4b selbst, damit sie auf jeder macOS-Version und Bildschirmskalierung in jeder Zeile sichtbar sind (siehe [Probleme lösen](#10-probleme-lösen)).
2. Die Häkchen **bleiben bei einer neuen Suche erhalten**. So sammelst du Sendungen aus mehreren Suchen. Unten steht, wie viele ausgewählt sind, z. B. „5 ausgewählt (davon 2 aus früheren Suchen)“.
3. **Einzeln zur Warteliste** macht aus jeder angehakten Sendung ein eigenes Hörbuch, in der Reihenfolge ihres Sendedatums. Danach sind die Häkchen gelöscht.
4. **Als ein Hörbuch** fasst alle angehakten Sendungen zu einem Hörbuch zusammen. Serien werden nach Staffel und Folge sortiert; ist eine Folge doppelt angehakt, bleibt eine Fassung übrig (bevorzugt die Hörfassung), und ein Hinweis nennt die ausgelassene.
5. **Auswahl leeren** entfernt alle Häkchen, auch die aus früheren Suchen.

Auch einzeln hinzugefügte Folgen lassen sich später in der Warteliste zu einem Hörbuch zusammenfassen (Abschnitt 4).

### Gemischte Fassungen

Enthält die Auswahl Hörfassungen und Normalfassungen, warnt **Als ein Hörbuch**, bevor etwas in die Warteliste kommt:

* **Nur Hörfassungen** tauscht die Normalfassungen gegen Hörfassungen.
* **Nur Normalfassungen** tauscht die Hörfassungen gegen Normalfassungen.
* **Gemischt hinzufügen** übernimmt die Auswahl unverändert.
* **Abbrechen** ändert nichts, die Häkchen bleiben.

Zum Tauschen nimmt tv2m4b zuerst Fassungen aus den geladenen Treffern und sucht den Rest in den Mediatheken. Viele Folgen gibt es gar nicht als Hörfassung. Dann zeigt eine zweite Frage, welche fehlen:

* **Trotzdem hinzufügen** nimmt die fehlenden Folgen in der bisherigen Fassung.
* **Nur die gefundenen** lässt sie weg.
* **Abbrechen** ändert nichts.

Beim Zusammenführen in der Warteliste (Abschnitt 4) gibt es diese Warnung nicht.

### Kontextmenü der Trefferliste

**Rechtsklick** auf eine oder mehrere markierte Zeilen bietet: *Anhaken*, *Häkchen entfernen*, *Sofort zur Warteliste hinzufügen*, *Seite in der Mediathek öffnen*, *Titel kopieren*, *Mediathek-Adresse kopieren*, *Alle angezeigten anhaken* und *Auswahl leeren*.

Die Filter unter der Senderauswahl stehen in zwei Zeilen: Laufzeit, *auch in Beschreibung suchen*, *Dubletten ausblenden*, *Hörfassungen zuerst* und *nur Hörfassungen*.

### Eigene Videos importieren

Auch eigene Videodateien – einzelne Filme oder ganze Staffeln – werden zu Hörbüchern. So geht's:

1. Dateien oder Ordner aus dem Finder auf die **Warteliste ziehen**. Oder dort **Eigene Videos …** klicken (auch *Ablage → Eigene Videos importieren …*, ⌘O) und **Dateien wählen …** bzw. **Ordner wählen …**. Ordner werden mit allen Unterordnern durchsucht.
2. tv2m4b prüft die Dateien und zeigt einen **Vorschlag**: oben jeweils das Hörbuch, darunter seine Folgen.
3. Vorschlag ansehen, bei Bedarf ändern und **Zur Warteliste hinzufügen**. Danach läuft alles wie bei Sendungen aus den Mediatheken ([Abschnitt 4](#4-warteliste-und-abarbeitung)).

> **Deine Videos bleiben unangetastet.** tv2m4b liest sie nur an ihrem Ort – sie werden nicht kopiert, verändert oder gelöscht, auch nicht beim Entfernen aus der Warteliste. Lass externe Laufwerke deshalb angeschlossen, bis die Hörbücher fertig sind.

**Formate**: MP4, M4V, MKV, MOV, AVI, TS, M2TS, WebM, MPG, WMV und einige mehr. **Kopiergeschützte** Dateien (z. B. im iTunes Store gekaufte Filme) kann tv2m4b nicht verarbeiten; sie stehen mit Dateien ohne Tonspur unter *Nicht verwendbar*.

**Im Vorschlag ändern:**

* **Häkchen**: Nur Angehaktes wird übernommen. Was schon im Archiv liegt, ist abgewählt; was schon in der Warteliste steht, ist gesperrt. Eine Datei wird am Inhalt erkannt, auch wenn sie inzwischen anders heißt.
* **Titel** von Hörbuch und Folgen sowie die **Serie** (in der Hörbuch-Zeile): Doppelklick.
* **Reihenfolge** der Folgen: **Nach oben / Nach unten** oder ⌥↑/⌥↓.
* **Je Staffel ein Hörbuch** (Vorgabe) fasst die Folgen einer Staffel zusammen. Ohne Häkchen wird jede Datei ein eigenes Hörbuch. Filme bleiben immer einzeln.
* **Tonspur**: Hat ein Video mehrere, nimmt tv2m4b die deutsche Hörfassung (Audiodeskription), sonst Deutsch, sonst die Standardspur. Du kannst je Datei eine andere wählen.
* **Autor/Quelle** (Vorgabe „Eigene Videos“): steht im Hörbuch als Interpret und in Audiobookshelf als Autor, z. B. der Sender oder das Studio.

**So erkennt tv2m4b Serie, Staffel und Folge** – am Namen der Datei und des Ordners:

| Beispiel | Ergebnis |
|---|---|
| `Die Küste/Staffel 1/02 - Der Sturm.mkv` | Serie „Die Küste“, Staffel 1, Folge 2, „Der Sturm“ |
| `Die.Küste.S01E02.Der.Sturm.1080p.mkv` | ebenso; technische Zusätze entfallen |
| `Die Küste - 1x02 - Der Sturm.mp4` | ebenso |
| `Ein Sommer (2019).mkv` | einzelner Film „Ein Sommer (2019)“ |

**Kapitelnamen und Cover**: Liegt neben dem Video eine Untertiteldatei mit demselben Namen (`Film.srt`, `Film.de.srt`, auch `.vtt`, `.ttml`, `.xml`), nutzt tv2m4b sie für die Kapitelnamen, sonst eingebettete Untertitel. Untertitel, die nur als Bilder gespeichert sind (DVD, Blu-ray), lassen sich nicht auswerten. Als Cover-Grundlage dient ein Bild neben dem Video (`Film.jpg`, `poster.jpg`, `cover.jpg` oder `folder.jpg`), sonst ein Standbild. Kapitelmarken aus dem Video werden nicht übernommen.

## 4. Warteliste und Abarbeitung

Bereich **Warteliste**: Fett gedruckt und mit einem Buch-Symbol sind die Hörbücher, darunter stehen jeweils ihre Sendungen. **Aus allen Sendungen eines Hörbuchs entsteht eine m4b-Datei.**

Oben:

| Knopf | Wirkung |
|---|---|
| **Abarbeitung starten / fortsetzen** (blau) | Arbeitet die Liste von oben nach unten ab |
| **Anhalten** | Bricht den aktuellen Schritt ab. Fortsetzen ist jederzeit möglich, auch nach einem Neustart der App |
| **Fehlgeschlagene wiederholen** | Setzt alle fehlgeschlagenen Einträge zurück und startet erneut |

### Häkchen und Mehrfachaktionen

Jede Zeile hat ein Häkchen (Klick auf das Kästchen oder Leertaste). Das Häkchen eines **Hörbuchs** hakt alle seine Sendungen mit an. Sind nur einige angehakt, zeigt es einen Zwischenzustand. Die Leiste unten wirkt auf **alle angehakten Sendungen**:

| Knopf | Wirkung |
|---|---|
| **Zu einem Hörbuch zusammenführen** | Die angehakten Sendungen werden zu **einem neuen Hörbuch**, auch wenn sie aus verschiedenen Hörbüchern stammen. Du vergibst einen Titel. Nicht angehakte Folgen bleiben in ihren bisherigen Hörbüchern. Leer gewordene Hörbücher verschwinden. |
| **Entfernen** (rot) | Angehakte Sendungen aus der Warteliste löschen (fertige Hörbücher bleiben im Archiv, eigene Videodateien an ihrem Ort) |
| **Wiederholen** | Fehlgeschlagene Einträge der betroffenen Hörbücher neu versuchen |
| **Alle anhaken / Keine** | Alle Häkchen setzen bzw. entfernen |

**Beispiel Serie:** In der Suche fünf Folgen anhaken und hinzufügen. Sie erscheinen als fünf einzelne Hörbücher. In der Warteliste die fünf anhaken, dann *Zu einem Hörbuch zusammenführen* wählen und als Titel z. B. „Terra X – Staffel 2026“ eingeben. Schneller geht es mit **Serien erkennen …** (siehe unten).

| Knopf | Wirkung |
|---|---|
| **Serien erkennen …** | Findet Folgen derselben Serie und schlägt Hörbücher in der richtigen Reihenfolge vor (Vorschau, siehe unten) |
| **Rückgängig** (⌘Z) | Nimmt die letzte Änderung der Warteliste zurück (Zusammenführen, Verschieben, Entfernen, Serien …), auch mehrfach hintereinander |
| **Eigene Videos …** (⌘O) | Eigene Videodateien oder ganze Staffeln hinzufügen, siehe [Eigene Videos importieren](#eigene-videos-importieren) |

### Reihenfolge ändern (Ziehen mit der Maus)

Eine Zeile mit der linken Maustaste anklicken, festhalten und an die neue Stelle ziehen. Eine Linie zeigt, wo sie landet.

* **Folge innerhalb eines Hörbuchs** an eine andere Stelle ziehen: ändert die Reihenfolge der Folgen und damit der Kapitel.
* **Folge auf ein anderes Hörbuch** (auf die fett gedruckte Zeile) oder zwischen dessen Folgen ziehen: Die Folge wechselt in dieses Hörbuch.
* **Folge zwischen zwei Hörbücher** oder ganz ans Ende ziehen: Sie wird ein eigenes Hörbuch.
* **Ganzes Hörbuch** ziehen: ändert die Reihenfolge der Abarbeitung.
* Per Tastatur: Zeile anklicken, dann **⌥↑** bzw. **⌥↓**.

Hörbücher, die gerade bearbeitet werden oder fertig sind, lassen sich nicht verändern.

### Serien automatisch erkennen

**Serien erkennen …** untersucht die angehakten Sendungen oder, wenn nichts angehakt ist, alle offenen. Erkannt werden Folgennummern wie `S01E02`, `S1 E2`, `(S2026/E11)` (ZDF), `Staffel 1, Folge 2`, `Folge 2`, `Teil 2`, `Episode 2`, `(2/6)`, `Folge 2 von 6`, `2. Teil`, `Teil II` und `Zweiter Teil`. Die erkannte Nummer steht in der Warteliste in der Spalte **Folge**.

Als eine Serie gelten Sendungen mit **gleichem Thema**, von denen mindestens zwei eine Folgennummer tragen oder deren Titel sehr ähnlich sind. Einzelne Spielfilme einer Reihe, z. B. Tatort-Filme ohne Nummer, werden deshalb nicht zusammengefasst.

Die **Vorschau** zeigt je Serie die vorgeschlagene Reihenfolge, bevor etwas verändert wird:

* Häkchen = Vorschlag übernehmen. Den Titel änderst du per Doppelklick. Vorgabe: „Thema – Staffel n“.
* **Staffeln getrennt**: je Staffel ein eigenes Hörbuch (Vorgabe). Ohne Häkchen wird alles ein Hörbuch.
* Folgen ohne erkennbare Nummer (**?**) werden nach Sendedatum ans Ende gestellt.
* **Doppelte Folgen**, z. B. normal und als Hörfassung: Die Hörfassung wird verwendet, die andere Fassung bleibt als einzelnes Hörbuch stehen (grau markiert).
* **Zweiteiler** mit gleicher Folgennummer, z. B. „Herzschmerzen (1) (S18/E08)“ und „(2) (S18/E08)“, bleiben beide erhalten und stehen hintereinander.
* **Lücken** werden gemeldet, z. B. „Es fehlen Folge(n) 3“. **Nach fehlenden Folgen suchen** startet eine Suche nach dem Thema.
* **Übernehmen** setzt alle angehakten Vorschläge um. Mit ⌘Z lässt sich alles in einem Schritt zurücknehmen.

### Rechtsklick (Kontextmenü)

Ein Rechtsklick wirkt auf die **angehakten** Sendungen. Ist nichts angehakt, wirkt er auf die Zeile unter der Maus; bei einem Hörbuch auf alle seine Sendungen.

* Zu einem Hörbuch zusammenführen · In Einzel-Hörbücher aufteilen · Wiederholen · Entfernen
* Eigene Videos importieren … · Serien erkennen … · Rückgängig
* Umbenennen … (bei einem Hörbuch) · Nach oben / Nach unten (Hörbücher oder Folgen innerhalb eines Hörbuchs)
* Fertige Datei im Finder zeigen (bei fertigen Hörbüchern) · Anhaken · Titel kopieren
* Alle anhaken · Keine anhaken · Fertige ausblenden

Hörbücher, die gerade geladen oder kodiert werden, und fertige Hörbücher lassen sich nicht umgruppieren.

**Was passiert bei der Abarbeitung?** Für jede Sendung:

1. **Download**: Untertitel (falls vorhanden), die drei größten Bilder der Mediathek-Seite und das Video in der **kleinsten verfügbaren Qualität**. Bei eigenen Videos entfällt der Download; nur Untertitel und Bilder werden übernommen.
2. **Aufbereitung**: Der Ton wird ausgelesen und in der Lautstärke angeglichen. Danach werden Kapitel berechnet und Kapitelbilder aus dem Video geschnitten. **Das heruntergeladene Video wird sofort gelöscht** (eigene Videos nie).
3. **Hörbuch erstellen**, sobald alle Folgen eines Hörbuchs aufbereitet sind: Kodierung als HE-AAC, Kapitel mit Bildern, Cover, Metadaten. Danach landet die Datei im Archiv.

Während eine Sendung lädt, wird die vorherige schon verarbeitet.

**Fehler** (z. B. ein Netzwerkabbruch) werden automatisch bis zu dreimal mit wachsender Pause wiederholt. Abgebrochene Downloads werden dabei fortgesetzt, nicht neu begonnen. Danach steht der Eintrag rot auf *fehlgeschlagen*, und die Spalte *Hinweis* nennt den Grund. Mit **Fehlgeschlagene wiederholen** oder *Wiederholen* für angehakte Einträge startest du einen neuen Versuch.

**Programm beendet oder abgestürzt?** Beim nächsten Start ist die Warteliste wieder da. Ein Klick auf **Abarbeitung starten / fortsetzen** setzt die Arbeit dort fort, wo sie stand.

## 5. Das fertige Hörbuch

**Dateiname**: `<Thema>_<Titel>_<Datum>_tv2m4b.m4b`. Bei Serien ist *Titel* der Serienname. Viele Mehrteiler stehen in MediathekView unter einer allgemeinen Rubrik wie „Doku & Reportage“; der eigentliche Name steht in den Folgentiteln. tv2m4b leitet ihn daraus ab, z. B. `Doku-&-Reportage_Pornokönig-Aufstieg-und-Fall-des-Ron-Jeremy_2026-11-14_tv2m4b.m4b`. Lässt du beim Zusammenführen die vorgeschlagene Rubrik als Titel stehen, ersetzt tv2m4b sie automatisch durch den Seriennamen. Einen selbst vergebenen Titel übernimmt es unverändert. Gibt es keinen gemeinsamen Titel, wird der Folgenbereich angehängt („– Folgen 1–2“).

Beispiel für eine Einzelsendung: `Tatort_Die-ewige-Welle-(Hörfassung)_2026-11-14_tv2m4b.m4b`. Das Datum ist der Tag der Erstellung. Gibt es den Namen schon, wird `_V1`, `_V2` usw. angehängt.

**Kapitel**: Alle 10 Minuten beginnt ein Kapitel (einstellbar). Die Kapitelgrenze wird auf den nächsten Satzanfang bzw. eine Sprechpause verschoben, damit ein Sprung nie mitten im Wort landet. Das Audio wird dabei nicht geschnitten, es gibt keine hörbaren Unterbrechungen.

* **Kapitelname**: der erste vollständige Satz des Kapitels aus den Untertiteln (max. 60 Zeichen). Ohne Untertitel lautet er z. B. „Kapitel 3 (20:00)“. Das erste Kapitel trägt den Titel der Sendung. Bei Serien steht die erkannte Folgennummer davor, z. B. „S1·E2 – Folgentitel“. Ohne erkennbare Nummer steht die Position im Hörbuch davor, z. B. „2. Folgentitel“; sie stimmt auch nach Umsortieren oder Zusammenführen.
* **Kapitelbild**: ein Standbild vom Kapitelanfang. Schwarzbilder werden übersprungen.

**Cover** (1000 × 1000 Pixel, das Bild wird nie verzerrt):

* **Einzelsendung**: oben groß der Titel, ohne Thema-Präfix und Klammerzusätze. Unten links „Thema · Sender“, unten rechts ggf. die Marke **Hörfassung**.
* **Serie**: oben groß der **Serienname**, darunter „Staffel 2026 · 5 Folgen“, unten links der Sender. Unten rechts eine **Plakette** mit dem Folgenbereich („E7–E11“, „Teil 1–3“) und ggf. „Hörfassung“.
* **Bild**: bei Serien das **Serienmotiv**, also das Bild, das auf den Mediathek-Seiten mehrerer Folgen vorkommt. Sonst das größte Bild der Mediathek-Seite, notfalls ein Standbild nach 5 Sekunden.
* Der Text liegt auf einem **halbtransparenten Band** und ist auf jedem Hintergrund lesbar.
* Weitere Bilder der Mediathek-Seiten sind als zusätzliche Bilder enthalten.
* **Bildtexte** (seit 0.2.8): Jedes Kapitelbild hat oben und unten einen unscharfen Rand. Dort steht:
  * **oben** z. B. **„Kapitel Eins: Pornokönig - Aufstieg und Fall des Ron Jeremy“**. Die Nummer zählt durchgehend durch das ganze Hörbuch, als Wort bis „Zwölf“, danach als Ziffer („Kapitel 27“).
  * **unten** bei einer **Serie** (zusammengeführte Folgen) der Folgentitel, z. B. **„S1·E2 – Die Welle“** (ohne erkennbare Nummer „Folge 2 – Die Welle“), auf allen Bildern der Folge. Bei einer **Einzelsendung** der **Kapiteltitel**; beim ersten Kapitel bleibt unten frei, weil dessen Titel der Sendungstitel ist und schon oben steht.
  * Beide Texte werden **in ihren Rand eingepasst**: so groß wie möglich, auf höchstens zwei Zeilen. Kurze Texte erscheinen deshalb größer als lange. Passt ein Text selbst in kleinster Schrift nicht, wird er mit „…“ gekürzt. Bei 4:3-Videos ist der Rand schmaler.
  * Bilder ohne unscharfen Rand bleiben unbeschriftet. Abschaltbar unter Einstellungen → „Kapitelbilder beschriften“.
  * Beide Texte lassen sich später im Dialog [Metadaten bearbeiten](#metadaten-bearbeiten) ändern.

**Cover-Daten für spätere Gestaltung** (siehe Abschnitt 6):

* In der Datei stehen nur die Texte und Einstellungen der **10 Cover-Vorschläge**, wenige Kilobyte und unsichtbar für Player.
* Die dazugehörigen **Bilder** liegen **lokal** im Arbeitsordner unter `arbeit/cover/` und machen die Hörbuchdatei nicht größer: Webseitenbilder, Collagebilder und zusätzlich **Videobilder**, die beim Aufbereiten aus dem Video entnommen werden. Du stellst **die Zahl** ein (Vorgabe **50 pro Hörbuch**), egal wie lang die Sendung ist:
  * Die Bilder sind **gleichmäßig** über die Sendung verteilt; die ersten und letzten 3 % (Senderlogo, Vorspann, Abspann) werden ausgelassen.
  * Bei **Serien** gilt die Zahl für das **ganze Hörbuch** und wird nach Länge auf die Folgen verteilt (jede Folge bekommt mindestens 3).
  * Schwarzbilder und fast gleiche Bilder werden durch ein Bild **aus der Nähe ersetzt**, damit die Zahl möglichst erreicht wird.
  * Zwischen zwei Bildern liegen mindestens 10 Sekunden. Sehr kurze oder sehr gleichförmige Sendungen (z. B. eine feste Studio-Einstellung) liefern deshalb ehrlich weniger Bilder.
* Die lokalen Bilder bleiben erhalten, **solange die Hörbuchdatei im Archiv liegt**. Löschst du eine Datei aus dem Archivordner, verschwinden ihre Cover-Daten beim nächsten Aktualisieren des Archivs.
* Ohne lokale Daten, etwa auf einem anderen Mac oder nach dem Aufräumen, funktioniert der Cover-Editor trotzdem. Er nutzt dann die Bilder aus der Datei (Zusatzbilder und Kapitelbilder).

### Metadaten im Hörbuch

tv2m4b schreibt Titel, Album, Thema, Sender, Sendedatum, Beschreibung, Quelle und Link zur Mediathek, Genre „Hörbuch“ sowie das **komplette Transkript** aus den Untertiteln ins Liedtext-Feld (`©lyr`).

**Album-Feld**: Viele Hörbuch-Player (Apple Bücher, audiobookshelf, Smart AudioBook Player u. a.) zeigen das **Album** an erster Stelle, oft größer als den Titel. Was dort steht, legst du unter **Einstellungen → Metadaten → „Album-Feld enthält“** fest:

| Einstellung | Album-Feld | Wann sinnvoll |
|---|---|---|
| **Titel** (Vorgabe, empfohlen) | der Titel der Sendung, bei Serien der Serientitel | Fast immer: Der Player zeigt, *was* du hörst. |
| **Thema / Sendereihe** | das Thema der Mediathek, z. B. „Geschichte - Das 20. Jahrhundert“ (ohne Thema: der Titel) | Wenn du im Player nach Sendereihen sortieren möchtest. So war es bis Version 0.2.3. |
| **Thema: Titel** | „Thema: Titel“ | Beides auf einen Blick. Steckt das Thema schon im Titel (z. B. „Tatort: Borowski …“ mit Thema „Tatort“), bleibt es beim Titel, damit nichts doppelt erscheint. |

Das **Thema geht in keinem Fall verloren**: Es steht immer zusätzlich in den Feldern *Gruppierung* und *TV-Sendung* und im Kommentar. Das Cover nutzt die Einstellung nicht, es baut Titel, Fußzeile und Plaketten direkt aus den Daten der Sendung.

Die Einstellung gilt für **neu erstellte** Hörbücher. Vorhandene Hörbücher stellst du so um:

* **alle**: Einstellungen → Metadaten → **Auf vorhandene Hörbücher anwenden …**
* **markierte**: im Archiv Rechtsklick → **Album-Feld nach Einstellung aktualisieren …**
* **eins, von Hand**: im Dialog [Metadaten bearbeiten](#metadaten-bearbeiten) beim Album der Knopf **Vorschlag**.

#### Beispiel: Wie die Metadaten zusammengesetzt werden

Die ARTE-Sendung „Durch Mord zur absoluten Macht - Hitler dezimiert die SA (Audiodeskription)“ liefert MediathekViewWeb so:

| Angabe in der Mediathek | Wert |
|---|---|
| Sender | ARTE.DE |
| Thema | Geschichte - Das 20. Jahrhundert |
| Titel | Durch Mord zur absoluten Macht - Hitler dezimiert die SA (Audiodeskription) |
| Sendezeit | 25.08.2020, 20:15 Uhr |
| Dauer | 88:38 min |
| Beschreibung | „Im Juni 1934 beschließt Hitler, die mächtige Führungsriege der SA auszuschalten. …“ |
| Untertitel | keine |

Daraus entstehen diese Metadaten (Album-Feld auf **Titel**):

| Feld (Player-Anzeige) | Inhalt | Überlegung |
|---|---|---|
| Titel (`©nam`) | Durch Mord zur absoluten Macht - Hitler dezimiert die SA (Audiodeskription) | Der Titel der Sendung, unverändert. Der Zusatz „(Audiodeskription)“ bleibt, damit du die Hörfassung erkennst. |
| **Album** (`©alb`) | Durch Mord zur absoluten Macht - Hitler dezimiert die SA (Audiodeskription) | Einstellung „Titel“: Die meisten Player zeigen das Album zuerst. Das Thema „Geschichte - Das 20. Jahrhundert“ ist eine Sendereihe mit vielen Folgen und würde allein nicht verraten, welche Folge das ist. |
| Gruppierung (`©grp`), TV-Sendung (`tvsh`) | Geschichte - Das 20. Jahrhundert | Hier bleibt das Thema erhalten, unabhängig vom Album-Feld. Daraus liest tv2m4b es auch für das Umstellen des Album-Felds und für das Cover älterer Dateien. |
| Interpret, Album-Interpret, Komponist (`©ART`, `aART`, `©wrt`), TV-Sender (`tvnn`) | ARTE.DE | Es gibt keinen Autor oder Sprecher in den Mediathek-Daten. Viele Player zeigen Interpret bzw. Komponist als „Autor“ bzw. „Sprecher“. Dort steht dann der Sender. |
| Datum (`©day`) | 2020-08-25 | Sendedatum; bei Serien das früheste. |
| Genre (`©gen`), Medienart (`stik`) | Hörbuch / 2 = Hörbuch | Damit Apple Bücher und andere Player die Datei als Hörbuch einordnen. |
| Beschreibung (`desc`, `ldes`) | „Im Juni 1934 beschließt Hitler …“ | Kurz (bis 255 Zeichen) für Listenansichten und vollständig für die Detailansicht. |
| Kommentar (`©cmt`) | Sender, Thema, Titel mit Sendezeit und Link zur Mediathek, Erstellungsdatum | Die Herkunft lässt sich so jederzeit nachvollziehen. |
| Transkript (`©lyr`) | – | Diese Sendung hat keine Untertitel. Die Kapitel heißen daher „Kapitel n (Zeit)“. |
| Dateiname | `Geschichte-Das-20.-Jahrhundert_Durch-Mord-zur-absoluten-Macht-Hitler-dezimiert-die-SA-(Audiodeskription)_2020-08-25_tv2m4b.m4b` | Thema vorn, damit Folgen einer Reihe im Finder beieinander stehen. Der Dateiname hängt nicht vom Album-Feld ab. |
| Cover | Titel ohne Klammerzusatz, Fußzeile „Geschichte - Das 20. Jahrhundert · ARTE.DE“, Plakette „Hörfassung“ | Das Cover liest nicht das Album-Feld, sondern die Sendungsdaten selbst. Der Klammerzusatz wird durch die Plakette ersetzt (im Cover-Editor abschaltbar). |

Mit den anderen Einstellungen ändert sich **nur** das Album-Feld:

* **Thema / Sendereihe** → „Geschichte - Das 20. Jahrhundert“
* **Thema: Titel** → „Geschichte - Das 20. Jahrhundert: Durch Mord zur absoluten Macht - Hitler dezimiert die SA (Audiodeskription)“

Bei einer **Serie** (mehrere Folgen in einem Hörbuch) tritt der Serientitel an die Stelle des Titels, z. B. „Terra X – Staffel 2026“.

### Welche Player zeigen was?

| Player | Kapitel | Kapitelbilder | Cover |
|---|---|---|---|
| IINA (macOS) | ✅ | ✅ getestet | ✅ |
| VLC und andere ffmpeg-basierte Player | ✅ | meist ✅ | ✅ |
| Apple Bücher (macOS/iOS) | ✅ | ❌ zeigt grundsätzlich nur das Buch-Cover | ✅ |
| audiobookshelf (Server, Web, Apps) | ✅ | ❌ unterstützt nur ein Bild pro Hörbuch | ✅ |
| Android-Player (z. B. Smart AudioBook Player) | ✅ | meist ❌ | ✅ |

**Wichtig:** Die Kapitelbilder stecken korrekt in jeder Datei. Ob ein Player sie zeigt, entscheidet allein der Player:

* **Apple Bücher** zeigt bei Hörbüchern nur das Cover an, auch wenn Kapitelbilder vorhanden sind. Apples eigene Programmierschnittstelle (AVFoundation) liefert die Bilder zwar aus, die Bücher-App nutzt sie aber nicht.
* **audiobookshelf** kennt nur ein Bild pro Hörbuch. Unterstützung für Kapitelbilder ist dort als Wunsch erfasst (GitHub-Issue #3129), aber nicht eingeplant.

Wer die Kapitelbilder sehen möchte, nutzt am Mac z. B. **IINA** oder **VLC**.

Das **Transkript** siehst du in tv2m4b (Dialog „Metadaten bearbeiten“) und in jedem Programm, das das Liedtext-Feld anzeigt.

## 6. Archiv, Metadaten und Freigaben

Bereich **Archiv**: Hier stehen alle fertigen Hörbücher. Oben steht der Archivordner, rechts daneben **Aktualisieren**.

Unter der Liste stehen die Knöpfe in zwei Zeilen, Zusammengehöriges untereinander:

| | |
|---|---|
| **Metadaten bearbeiten …** | **Cover gestalten …** |
| **Im Finder zeigen** | **Cover-Daten aufräumen …** |

* **Metadaten bearbeiten …** (oder Doppelklick auf die Datei) öffnet den gleichnamigen Dialog, siehe [unten](#metadaten-bearbeiten).
* **Cover gestalten …** öffnet den Cover-Editor, siehe [Cover gestalten](#cover-gestalten). Derselbe Knopf steht im Dialog „Metadaten bearbeiten“ unter *Cover und Bilder*.
* **Im Finder zeigen**.
* **Cover-Daten aufräumen …** löscht lokal gespeicherte Cover-Bilder aller Hörbücher, die nicht (mehr) im aktuellen Archiv liegen, z. B. nach einem Wechsel des Archivordners. Vorher wird angezeigt, wie viel Platz frei wird. Der Tooltip des Knopfs zeigt die aktuelle Größe der Cover-Daten.

### Freigaben

Ein Hörbuch wird nur dann auf einen Server übertragen, wenn du es dafür **freigibst**, also bestätigst: geprüft und fertig (Metadaten, Cover, Kapitelbilder). Rechts in der Liste stehen dafür drei Spalten mit Haken:

* **WebDAV**: freigegeben für den WebDAV-Server (Bereich [WebDAV](#7-webdav)).
* **ABS**: freigegeben für Audiobookshelf (Bereich [Audiobookshelf](#8-audiobookshelf)).
* **Beide**: setzt oder entfernt beide Freigaben auf einmal. Ist nur eine der beiden gesetzt, ist der Haken **halb gefüllt** (–); ein Klick darauf gibt dann beide frei.

Für **mehrere Hörbücher** auf einmal: markieren, Rechtsklick → **Freigeben** bzw. **Freigabe zurücknehmen** → *für WebDAV*, *für Audiobookshelf* oder *für beide*.

* Freigaben sind reine Entscheidungen von dir; tv2m4b setzt sie nie automatisch.
* Änderst du ein freigegebenes Hörbuch später (Metadaten, Cover, Album-Feld), **bleibt es freigegeben** und wird beim nächsten Abgleich aktualisiert.
* Eine zurückgenommene Freigabe löscht nichts auf dem Server, das Hörbuch wird nur nicht mehr abgeglichen.
* Gespeichert werden die Freigaben in der versteckten Datei `.tv2m4b-status.json` im Archivordner. Sie zieht also mit dem Archiv um. Die Hörbuchdateien selbst ändern sich durch eine Freigabe nicht.

**Rechtsklick** auf eine oder mehrere markierte Dateien (Mehrfachauswahl mit ⌘ oder ⇧): *Metadaten bearbeiten …*, *Cover gestalten …*, *Im Finder zeigen*, *Dateiname kopieren*, *Pfad kopieren*, **Freigeben** / **Freigabe zurücknehmen** und **Album-Feld nach Einstellung aktualisieren …**. Letzteres setzt das Album-Feld der markierten Hörbücher nach der Einstellung „Album-Feld enthält“ (siehe [Metadaten im Hörbuch](#metadaten-im-hörbuch)); für alle Hörbücher auf einmal gibt es in den Einstellungen **Auf vorhandene Hörbücher anwenden …**. Nur das Album-Feld wird geändert. Ton, Kapitel und Cover bleiben, wie sie sind, und es wird nichts neu kodiert. Fehlen in einer älteren Datei *Gruppierung* und *TV-Sendung*, trägt tv2m4b dort vorher das bisherige Thema ein, damit es nicht verloren geht. Unveränderte Dateien werden nicht angefasst.

### Metadaten bearbeiten

Der Dialog hat fünf Reiter. Änderungen werden **erst mit „Speichern“** in die Datei geschrieben. Bis dahin sind geänderte Felder und Reiter mit **●** markiert; **Änderungen verwerfen** stellt den Stand der Datei wieder her. Schließt du den Dialog mit ungespeicherten Änderungen, fragt tv2m4b nach (*Speichern*, *Verwerfen*, *Abbrechen*) und zählt auf, **was** noch ungespeichert ist (z. B. „Genre“, „Kapiteltitel (Kapitel 2, 5)“, „Kapitelbilder neu beschriften (Kapitel 1–15)“).

* **Speichern** per Klick oder mit **⌘S**. Die Eingabetaste löst im Dialog keinen Knopf aus – im Feld *Suchen* bzw. *Ersetzen durch* führt sie „Alle ersetzen“ aus, in einer Tabellenzelle bestätigt sie die Eingabe.
* Eine Tabellenzelle, in die du gerade tippst, musst du nicht erst bestätigen: *Speichern*, *Alle ersetzen*, *Spalte leeren*, *Texte aus Metadaten neu generieren* und *Schließen* übernehmen sie automatisch – auch wenn du inzwischen auf einen anderen Reiter gewechselt hast.

**Metadaten** – die Felder, die Hörbuch-Player anzeigen:

| Feld | Bedeutung bei tv2m4b |
|---|---|
| Titel | Name des Hörbuchs; darf nicht leer sein |
| Album | zeigen viele Player zuerst. Der Knopf **Vorschlag** bietet die drei Varianten der Einstellung „Album-Feld“ an – *Titel*, *Thema*, *Thema: Titel* –, gebildet aus den Feldern Titel und Thema; die Variante der Einstellung ist mit „(Einstellung)“ markiert |
| Interpret, Albuminterpret | der Sender |
| Komponist / Sprecher | der Sender (manche Player zeigen den Komponisten als Sprecher) |
| Thema (Gruppierung) | Sendereihe bzw. Thema; wird automatisch auch als *TV-Sendung* gespeichert und vom Cover verwendet |
| Datum | Sendedatum als JJJJ-MM-TT (z. B. 2020-08-25) oder nur JJJJ |
| Genre | „Hörbuch“ |
| Kurzbeschreibung | Text, den viele Player in Listen zeigen. Änderst du die Beschreibung, übernimmt tv2m4b sie hier **mit vollem Text** (einzeilig) – bis du die Kurzbeschreibung selbst änderst; ab dann bleibt dein Text stehen. **Aus Beschreibung** holt den vollen Text wieder und lässt ihn wieder folgen. **Auf 255 Zeichen kürzen** kürzt an einer Wortgrenze (Ende „ [...]“). Technisch ist das Feld **nicht begrenzt**; 255 Zeichen sind eine Konvention aus iTunes, manche Player (v. a. von Apple) zeigen nur so viel. Der Zähler unter der Beschriftung wird darüber orange. Zeilenumbrüche werden zu Leerzeichen |
| Beschreibung | ausführlicher Text, mehrzeilig |
| Kommentar | mehrzeilig; Quelle der Sendung |

Darunter zeigt **So zeigt es ein Player** Titel, Album und Interpret so, wie sie in einem Hörbuch-Player erscheinen. Ein geleertes Feld wird aus der Datei entfernt.

**Dateiname und Cover bleiben beim Speichern unverändert**, auch wenn du den Titel änderst. So bleibt die Datei auf dem Server dieselbe und wird beim Abgleich nur ersetzt. Den Cover-Text änderst du mit *Cover gestalten*.

**Schließen mit ungespeicherten Änderungen**: tv2m4b nennt die geänderten Felder und fragt nach. *Speichern* schreibt sie in die Datei und schließt den Dialog, *Nicht speichern* verwirft sie, *Abbrechen* kehrt zum Bearbeiten zurück. Hast du nichts geändert, kommt keine Rückfrage.

Technische Felder (Mediathek-Kennungen, Angaben zum Originalvideo, Kennung der Cover-Daten) sind **nicht** bearbeitbar: Davon hängen die Erkennung „schon im Archiv“, die Serienerkennung und der Cover-Editor ab.

**Alle Felder** – sämtliche Felder der Datei, nur zum Lesen:

* Pro Feld eine Zeile mit höchstens 300 Zeichen; klickst du eine Zeile an, erscheint der **vollständige Wert** im Feld darunter.
* Nicht angezeigt werden die Bilddaten des Cover-Editors (stattdessen eine Zeile „Cover-Daten für den Editor: 10 Vorschläge, …“), interne MediathekViewWeb-Kennungen und Apples Gapless-Angaben.
* Die Angaben zum Originalvideo erscheinen lesbar, z. B. „640×360, H.264/AAC, 10:57 min, 55,1 MB“.
* Rechtsklick: *Wert kopieren*, *Feld und Wert kopieren*, *Alle Felder kopieren*.

**Cover und Bilder** – Cover und Zusatzbilder. Doppelklick vergrößert ein Bild. Der Knopf **Cover gestalten …** öffnet den Cover-Editor; danach zeigt der Reiter sofort das neue Cover (noch nicht gespeicherte Eingaben in den anderen Reitern bleiben erhalten). Rechtsklick: *Bild anzeigen*, *Bild kopieren*, *Bild sichern unter …*, *Cover gestalten …*.

**Kapitel** – je Kapitel Bild, Startzeit, **Titel**, **Bildtext oben** und **Bildtext unten**; rechts eine **Vorschau**:

* **Bearbeiten**: Doppelklick auf Titel oder Bildtext (oder Rechtsklick → *… bearbeiten*). Geänderte Einträge erscheinen fett. Ein leerer Titel wird beim Speichern zu „Kapitel n“; ein leerer Bildtext lässt den Rand ohne Schrift.
* **Vorbelegung** der Bildtexte wie beim Erstellen (siehe [Das fertige Hörbuch](#5-das-fertige-hörbuch)): oben „Kapitel Eins: *Hörbuchtitel*“, unten Folgentitel (Serie) bzw. Kapiteltitel (Einzelsendung). Ist die Einstellung „Kapitelbilder beschriften“ aus, ist die Vorbelegung leer.
* **Bildtexte folgen automatisch**, solange du sie nicht selbst geändert hast:
  * Änderst du im Reiter *Metadaten* den **Titel** (oder das Thema), passt sich „Kapitel X: …“ oben an. Wie beim Erstellen fehlt dabei ein vorangestelltes Thema („Tatort: Die Welle“ → „Die Welle“).
  * Änderst du bei einer **Einzelsendung** einen **Kapiteltitel**, passt sich der Bildtext unten an.
* **Texte aus Metadaten neu generieren** (Knopf unter der Tabelle): setzt Bildtext oben und unten **aller** Kapitel auf die Vorbelegung aus den aktuellen Metadaten (Hörbuchtitel, Folgen- bzw. Kapiteltitel). Die Kapiteltitel selbst bleiben unverändert.
* **Spalte leeren** (Knöpfe *Titel*, *Bildtext oben*, *Bildtext unten* unter der Tabelle oder Rechtsklick auf die Spaltenüberschrift): leert alle Einträge der Spalte. Leere Titel werden beim Speichern zu „Kapitel n“, leere Bildtexte lassen den Rand ohne Schrift. Rückgängig mit **Änderungen verwerfen**.
* **Vorschau**: zeigt das gewählte Kapitelbild so, wie es nach dem Speichern aussieht, und darunter, ob es neu beschriftet wird. Sie folgt jeder Eingabe.
* **Zu lange Bildtexte** erscheinen orange; der Tooltip und die Vorschau sagen, dass der Text im Bild mit „…“ gekürzt würde.
* **Suchen und Ersetzen**: Suchtext, Ersatz und Spalte wählen (*in Titeln*, *im Bildtext oben*, *im Bildtext unten*, *in allen Spalten*), dann **Alle ersetzen**. Groß-/Kleinschreibung spielt keine Rolle, doppelte Leerzeichen werden bereinigt. Beispiel: Suchen „ (Audiodeskription)“, Ersetzen leer lassen, *in allen Spalten* – entfernt den Zusatz überall.
* **Nur geänderte Bilder werden neu erzeugt.** Ändern sich nur Kapiteltitel, bleiben alle Bilder, wie sie sind.
* So funktioniert das Neubeschriften: Die Ränder sind weichgezeichnete Vergrößerungen des Bildes selbst. tv2m4b erzeugt beide aus dem scharfen Bildteil neu – damit sind alte Schrift und die frühere Einblendung „S1·E2“ weg – und beschriftet sie. Das klappt bei **allen** Hörbüchern, auch älteren, ohne zusätzlich gespeicherte Bilder. Der scharfe Bildteil bleibt unverändert; ein Qualitätsverlust durch das erneute Speichern ist praktisch nicht sichtbar.
* tv2m4b **merkt sich die Bildtexte** in der Datei (unsichtbares Feld). Beim nächsten Öffnen siehst du deshalb genau die Texte, die im Bild stehen – auch selbst geänderte.
* **Hörbücher von vor Version 0.2.8**: Ein Hinweis über der Tabelle sagt, dass die Bildtexte noch nicht vermerkt sind. Die Spalten zeigen dann die Vorbelegung, die Bilder selbst noch die alte Beschriftung (oben „Kapitel …“, bei Serien unten links „S1·E2“). Neu beschriftet werden die Zeilen, die du änderst – oder mit **Alle Bilder neu beschriften** alle. Bei älteren Serien ermittelt tv2m4b anhand der gespeicherten Folgenlängen, welches Kapitel zu welcher Folge gehört.
* Rechtsklick: *Titel bearbeiten*, *Titel kopieren*, *Startzeit kopieren*, *Ursprünglichen Titel wiederherstellen*, *Bildtext oben / unten bearbeiten*, *Bildtexte kopieren*, **Bildtexte: Vorbelegung wiederherstellen** (diese Zeile), *Bild anzeigen / kopieren / sichern unter …*, **Bildtexte aller Kapitel: Vorbelegung wiederherstellen**, *Kapitelliste kopieren* (alle Startzeiten und Titel als Text).

**Transkript** – der vollständige Text aus den Untertiteln, nur zum Lesen.

**Rechtsklick in Textfeldern** (alle Eingabefelder, Transkript, Detailfeld) bietet die üblichen Befehle *Rückgängig*, *Ausschneiden*, *Kopieren*, *Einsetzen*, *Alles auswählen* – auf Deutsch. Die Dateiangaben oben im Dialog lassen sich markieren und kopieren.

**Was passiert beim Speichern?**

1. tv2m4b legt neben der Datei eine Kopie an (auf APFS sofort und ohne zusätzlichen Platz).
2. Sind Kapitel geändert, wird die Kopie mit den neuen Kapiteln neu geschrieben. Der Ton wird dabei **unverändert übernommen, nichts wird neu kodiert**. Das dauert bei einem 90-Minuten-Hörbuch wenige Sekunden.
3. Die Felder werden in der Kopie geändert.
4. Erst dann ersetzt die Kopie die Datei. Geht unterwegs etwas schief (z. B. volle Festplatte), bleibt die Datei **unverändert**.

Danach gilt die Datei beim nächsten Abgleich als „geändert“ und wird – sofern freigegeben – erneut übertragen.

### Cover gestalten

Der Cover-Editor zeigt links die **10 Vorschläge** (Nr. 1 = Standardstil). Ein Klick übernimmt einen Vorschlag zum Feintuning, **Neue Vorschläge** würfelt neu. In der Mitte siehst du die **Live-Vorschau**, rechts die Einstellungen:

* **Schrift und Farben**: 26 Schriftarten, alle mit Umlauten, ß, „“ und –; dazu Schriftfarbe, Umrandungsfarbe und -stärke, Farbe der Plaketten. Die Liste ist alphabetisch, jeder Name steht **in seiner eigenen Schrift**, dahinter eine kurze Beschreibung.
  * *Abril Fatface*: elegante Serife · *Bebas Neue*: Plakat, schmal · *Black Ops One*: Militär, Schablone · *Bluu Next*: kantige Serife · *Bruno Ace SC*: Science-Fiction, Kapitälchen
  * *Caesar Dressing*: antik, römisch · *Coral Pixels*: Pixel, Retro-Spiel · *Courier Prime*: Schreibmaschine · *Dela Gothic One*: kräftig und breit · *Delius*: weich, freundlich
  * *Edu AU VIC WA NT Hand*: Schulschrift · *Exile*: Endzeit, verwittert · *Grenze Gotisch*: moderne Gotik · *Kalam*: handschriftlich · *Lato*: klar und modern
  * *Metal Mania*: Heavy Metal · *Monoton*: Retro-Neon, Linien · *Montserrat Alternates*: geometrisch, verspielt · *Patrick Hand*: gut lesbare Handschrift · *Protest Guerrilla*: Protestplakat, Pinsel
  * *Rammetto One*: fett, rund, Comic · *Russo One*: sportlich, technisch · *Sekuya*: futuristisch, kantig · *Smooch Sans*: sehr schmal, modern · *UnifrakturCook*: Fraktur · *Young Serif*: runde Serife
  * *Terminal Grotesque* gibt es seit Version 0.2.11 nicht mehr. Ein Cover, das sie benutzt hat, bleibt unverändert; bearbeitest du es neu, wird stattdessen die ähnliche *Monoton* gewählt.
  * Kapitälchenschriften (*Bruno Ace SC*) und *Metal Mania* schreiben „ß“ als „SS“ – so sind die Schriften gestaltet.
  * Fehlt einer Schrift ein Satzzeichen, ersetzt tv2m4b es automatisch durch ein ähnliches (z. B. „–“ durch „-“).
* **Texte und Kürzung** (direkt unter „Schrift und Farben“):
  * **Eigener Titel**: Ohne Haken ist das Feld ausgegraut und zeigt den Titel, wie er gerade auf dem Cover steht (aus den Metadaten, nach den Kürzungsregeln). Setzt du den Haken, wird das Feld bearbeitbar und enthält diesen Titel schon – du korrigierst also nur, was du siehst. Haken wieder weg = automatischer Titel.
  * **Max. Titelzeilen** (1–4, darüber wird mit „…“ gekürzt), **Klammerzusätze und Folgennummern entfernen**, **Thema vor dem Titel entfernen**. Die beiden Kürzungsregeln gelten nur für den automatischen Titel und sind bei eigenem Titel ausgegraut.
  * **Untertitel**, **Fußzeile** und **Plakette** frei ändern.
* **Hintergrundband**: an/aus, Farbe, Deckkraft und Art: **volle Breite** oder **nur hinter dem Text** (abgerundete Fläche). Überlappende Bänder dunkeln nicht doppelt ab.
* **Aufbau**: Titel oben, in der Mitte oder unten (automatische Anordnung, Standard); Einzelbild oder **Collage**: 2×2, 3×3, **3 Zeilen** (drei breite Streifen untereinander), **3 Spalten** (drei hohe Streifen nebeneinander) oder **2 Bilder** (seit 0.2.11):
  * **übereinander** 50:50, 75:25 (großes Bild oben) oder 25:75 (großes Bild unten),
  * **nebeneinander** 50:50, 75:25 (großes Bild links) oder 25:75 (großes Bild rechts).
  * Liegt der Titel auf der Seite des **schmalen Streifens** (75:25 mit Titel unten, 25:75 mit Titel oben), werden Titel und Untertitel **in den Streifen eingepasst**: Er wirkt wie ein Textband, das große Bild bleibt frei. Fußzeile und Plaketten wandern dann auf die andere Seite.
  * Ein 25-%-Streifen nebeneinander ist sehr schmal (ein Viertel der Breite); von einem 16:9-Bild bleibt dort nur ein schmaler Hochkant-Ausschnitt. Gut geeignet für ein Gesicht oder ein ruhiges Detail – im Ausschnitt-Rahmen einstellen.
  * **Einzelbild – Ausschnitt** und **Vergrößerung** (nur bei „Einzelbild“, seit 0.3.2 mit Ausschnitt-Rahmen statt der Regler ↔/↕): Der Rahmen zeigt das quadratische Cover über dem ganzen Bild. Bei 100 % ist das Quadrat größer als ein 16:9-Bild – der schraffierte Teil wird im Cover unscharf aufgefüllt. Mit zunehmendem Zoom (Ecke ziehen, Scrollen oder Regler) wird der Rahmen kleiner; ab etwa 178 % liegt er ganz im Bild, bis 400 % geht es weiter. Verschieben lässt er sich, sobald das Bild in der jeweiligen Richtung größer als der Rahmen ist. Bedienung wie unten bei „Bilder auswählen“.
  * **Frei gestalten**: Ist der Schalter an, lassen sich **Titel, Untertitel, Fußzeile und Plaketten** einzeln mit je zwei Reglern (←→, ↑↓) verschieben, oder du ziehst sie **direkt in der Vorschau** mit der Maus (die Regler laufen mit). Beim Einschalten springt nichts: Die Regler übernehmen die aktuelle Anordnung. Elemente stoppen am Bildrand. Die Positionswahl oben/Mitte/unten ist dann ausgeschaltet. Überlappungen verhindert die App im freien Modus bewusst nicht.
    * **Haken** vor jedem Element blenden es ein oder aus. Sie sind mit dem Bereich „Elemente“ verbunden; der Haken „Plaketten“ schaltet Folgen-Plakette und Hörfassung gemeinsam, unten bleiben beide einzeln schaltbar. Ausgeblendete Elemente haben graue Regler.
    * **↺** setzt ein Element auf seine automatische Position zurück. Auch **Ausrichtung** des Titels (links, zentriert, rechts) und **Breite Titel** (40–100 %, die Schrift passt sich an) haben ein ↺. **↺ Alle zurücksetzen** stellt alles auf die automatische Anordnung.
    * **Freitext**: anfangs aus. Mit dem Haken aktivieren, Text eingeben (Zeilenumbrüche bleiben erhalten), mit ←→/↑↓ oder per Ziehen platzieren, **Größe** (50–300 %) und **Schrift** (wie Titel bzw. wie Untertitel) wählen. Farben, Umrandung und Band gelten wie für den Titel.
    * **In der Vorschau**: Ein angeklicktes Element bekommt einen gestrichelten Rahmen. Die **Pfeiltasten** verschieben es um 1 %, mit ⇧ um 5 %. Beim Ziehen **rastet** es an der waagerechten und senkrechten Bildmitte ein; eine Hilfslinie zeigt das an.
* **Bilder auswählen …** (reicht die Fensterhöhe nicht, lässt sich das Raster rechts scrollen): Links stehen alle Webseitenbilder, **Kapitelbilder** (mit Zeit und Kapitelname) und **Videobilder** (mit Zeit, bei Serien mit Folge) in gleich großen Kacheln. Lange Namen werden gekürzt; der volle Name erscheint beim Darüberfahren. Rechts siehst du das **Collage-Raster**.
  * Ein **Klick** links wählt das Bild für das Einzelbild-Cover (blau hinterlegt).
  * **Raster** umschalten: 2×2, 3×3, 3 Zeilen, 3 Spalten oder eine der sechs Zwei-Bild-Anordnungen. Die Felder haben im Raster dieselben Größenverhältnisse wie auf dem Cover. Jede Anordnung wird getrennt gespeichert, Umschalten verliert also nichts.
  * Bild von links auf ein Feld **ziehen** setzt es dort ein. **Doppelklick** füllt das nächste freie Feld – gibt es keins, ersetzt es das gewählte Feld.
  * Ein noch nicht bearbeitetes Raster zeigt die **automatische Wahl** (gestrichelter Rand) – genau die Bilder, die tv2m4b fürs Cover nimmt. Sie lassen sich **sofort bearbeiten**: Sobald du ein Feld zoomst, verschiebst oder ein Bild hineinziehst, gilt das Raster als „von Hand“ belegt; die übrigen Bilder bleiben stehen.
  * Feld auf ein anderes Feld ziehen **tauscht** die beiden. Feld aus dem Raster ziehen oder Rechtsklick → *Feld leeren*.
  * **Leere Felder** und die schmalen Fugen erscheinen in der **Grundfarbe** (Vorgabe Schwarz, rechts oben wählbar). So lässt sich z. B. bewusst Platz für den Titel schaffen.
  * **Einzelbild** ist als erste Option im Raster-Menü wählbar: ein großes Feld mit Ausschnitt-Rahmen wie im Editor (Zoom bis 400 %).
  * **Bildausschnitt und Vergrößerung** (seit 0.3.2): Jedes Feld zeigt genau den Ausschnitt, der später zu sehen ist. **Feld anklicken** (blauer Rand) – rechts daneben erscheint der **Ausschnitt-Rahmen**: das ganze Bild, darauf ein heller Rahmen für den sichtbaren Teil, außerhalb abgedunkelt.
    * **Rahmen ziehen** verschiebt den Ausschnitt; **neben den Rahmen klicken** setzt ihn dorthin.
    * **An einer Ecke ziehen** vergrößert bzw. verkleinert den Ausschnitt (= Zoom, 100–250 %); die gegenüberliegende Ecke bleibt stehen.
    * **Scrollen** bzw. Zwei-Finger-Wischen im Rahmen zoomt, **Doppelklick** oder **Zurücksetzen** stellt Mitte und 100 % wieder her.
    * **Tastatur** (nach Klick in den Rahmen): Pfeiltasten verschieben (mit ⇧ in großen Schritten), **+ / −** zoomen, **0** setzt zurück.
    * Der **Zoom-Regler** unter dem Rahmen dient der Feinjustage.
    * Der Rahmen bleibt immer im Bild. Ein 16:9-Bild im breiten Streifen lässt sich bei 100 % z. B. nur nach oben und unten schieben; erst vergrößern, dann geht beides.
    * **Trackpad im Feld** selbst: Zwei-Finger-Wischen verschiebt, **⌘ + Wischen** zoomt.
    * **Rechtsklick**: *Ausschnitt zurücksetzen* (Mitte, 100 %), *Ausschnitt links/rechts/oben/unten*, *Feld leeren*; bei zwei Bildern zusätzlich **Bilder tauschen** (beide Felder samt Ausschnitt und Zoom).
  * Ein **Hinweis** unter dem Raster zeigt, welche Felder der Titel überdeckt (z. B. „Der Titel (in der Mitte) liegt auf Zeile 2.“ oder „Der Titel (unten) liegt auf dem kleinen Bild (unten).“). So kannst du dort ein ruhiges Bild wählen oder das Feld leer lassen.
  * **Automatisch füllen** belegt das Raster mit Kapitel- und Videobildern (danach frei änderbar). **Alle leeren** leert es. **Automatisch (alles zurücksetzen)** stellt Einzelbild und Collage wieder auf automatische Wahl.
  * Kapitelbilder werden automatisch ohne unscharfen Rand und damit ohne Bildtexte verwendet.
* **Größen**: Plaketten, Untertitel und Fußzeile jeweils von 50 % bis 200 %.
* **Elemente**: Titel, Untertitel, Fußzeile, Folgen-Plakette und Hörfassung-Marke einzeln ein- oder ausblenden.

**Übernehmen** schreibt das neue Cover in die Datei; alle anderen Bilder, Kapitel und Metadaten bleiben unverändert. Da sich die Datei ändert, wird sie – sofern freigegeben – beim nächsten Abgleich erneut übertragen. **Als Standard für neue Hörbücher** speichert den Stil (ohne eigenen Titel und Bildauswahl) als Vorgabe für alle künftigen Hörbücher.

**Fünf der zehn Vorschläge sind Collagen** (Plätze 2, 4, 6, 8, 10). Sie wählen zufällig aus den lokal gespeicherten Video-, Webseiten- und Kapitelbildern und nutzen alle Collage-Arten (3 Zeilen, 3 Spalten und die sechs Zwei-Bild-Anordnungen ab 2 Bildern, 2×2 ab 3, 3×3 ab 6). Bei 75:25 und 25:75 übereinander liegt der Titel in den Vorschlägen immer auf dem schmalen Streifen. Gibt es zu wenige Bilder, werden es entsprechend weniger. Alle 26 Schriften kommen vor; **Zierschriften** (Monoton, Coral Pixels, Metal Mania, Caesar Dressing, Grenze Gotisch, Edu Hand, UnifrakturCook) seltener als die gut lesbaren, weil sie auf kleinen Player-Covers schwerer zu lesen sind. Sie sind zufällig, aber immer **lesbar**: Kontrast nach WCAG mindestens 4,5 : 1, und über unruhigen Bildern liegt der Text immer auf einem Band. Hörbücher aus älteren Versionen ohne gespeicherte Vorschläge lassen sich ebenfalls gestalten; dann dienen die vorhandenen Bilder und Kapitelbilder als Ausgangsmaterial.

## 7. WebDAV

Bereich **WebDAV**: Abgleich der freigegebenen Hörbücher mit einem WebDAV-Server (z. B. Koofr). Bis Version 0.2.11 stand das im Archiv und in den Einstellungen.

**Verbindung** (oben):

| Einstellung | Vorgabe |
|---|---|
| Server-URL | `https://app.koofr.net/dav/Koofr` |
| Benutzername, Passwort | – |
| Zielordner | `tv2m4b` (wird bei Bedarf angelegt) |
| Passwort im Schlüsselbund | an (sonst in der INI-Datei) |

**Verbindung testen** prüft die eingegebenen Daten, **Verbindung speichern** übernimmt sie (in `tv2m4b.ini`, Passwort im Schlüsselbund).

**Koofr**: In den Koofr-Einstellungen unter *Passwörter* ein **App-Passwort** anlegen und hier eintragen. Das normale Login-Passwort funktioniert für WebDAV nicht.

**Abgleich** (darunter): Die Tabelle zeigt alle Hörbücher des Archivs mit dem Haken **Freigabe** (derselbe wie im Archiv, Spalte *WebDAV*) und dem **Zustand**:

| Zustand | Bedeutung |
|---|---|
| neu – wird hochgeladen | freigegeben, fehlt auf dem Server |
| geändert – wird hochgeladen | freigegeben, auf dem Server veraltet: andere Größe (z. B. abgebrochener Upload) oder lokal geändert, nachdem die Datei hochgeladen wurde |
| ✓ aktuell | freigegeben und auf dem Server aktuell |
| freigegeben – noch nicht abgeglichen | erst **WebDAV abgleichen** klicken |
| nicht freigegeben | wird nicht übertragen |
| auf dem Server (nicht freigegeben) | liegt auf dem Server, ist aber nicht (mehr) freigegeben; bleibt dort unverändert |
| nur auf dem Server | auf dem Server, aber nicht (mehr) im Archiv |

* **WebDAV abgleichen** fragt den Server ab und füllt die Spalte *Zustand*.
* **Freigegebene hochladen** (blau) überträgt alle freigegebenen Hörbücher, die neu oder geändert sind. Während des Uploads gibt es **Abbrechen**. Bei Netzwerkfehlern wird jede Datei bis zu dreimal versucht.
* Auf dem Server wird **nie etwas gelöscht**.
* Nach dem Update auf Version 0.2.12 ist zunächst **nichts freigegeben**, auch Hörbücher, die schon auf dem Server liegen, nicht. Ein blau hinterlegter Hinweis über der Tabelle weist darauf hin, bis du das erste Hörbuch freigibst.

## 8. Audiobookshelf

Bereich **Audiobookshelf**: Verbindung zu einem [Audiobookshelf](https://www.audiobookshelf.org)-Server (ABS), einem Hörbuch-Server mit Apps für iPhone und Android. tv2m4b braucht nur die **Adresse** des Servers und ein Konto mit **Admin-Rechten**; wie und wo der Server eingerichtet ist, spielt keine Rolle. Hier richtest du die Verbindung ein und überträgst die freigegebenen Hörbücher.

**Server**

* **Adresse** eintragen, z. B. `https://abs.example.org` oder `http://192.168.1.10:13378` (ohne `http://`/`https://` nimmt tv2m4b `https://`), dann **Verbindung prüfen**. Angezeigt werden die Version des Servers und der Zustand des Zertifikats.
* **Zertifikat gültig** (von einer anerkannten Stelle, z. B. Let's Encrypt): Alles in Ordnung.
* **Zertifikat nicht anerkannt** (z. B. selbst erstellt): tv2m4b zeigt seinen **Fingerabdruck (SHA-256)** und fragt, ob du ihm vertraust. Vergleiche ihn mit dem Fingerabdruck auf dem Server. Bestätigst du, akzeptiert tv2m4b ab jetzt **genau dieses** Zertifikat. Ändert es sich später, verbindet tv2m4b nicht und warnt dich (es könnte ein fremder Server dazwischen sein). Kennst du die Änderung (neues Zertifikat), bestätigst du das neue.
* **Unverschlüsselt (`http://`)**: möglich, aber tv2m4b fragt vorher nach und zeigt ein **rotes Warnband**. API-Schlüssel und Hörbücher gehen dann im Klartext über das Netz. Vertretbar höchstens im eigenen Heimnetz.

**Anmeldung**

* **Anmelden …** prüft zuerst die Verbindung und fragt dann **Benutzername und Passwort** ab. Das Passwort wird **nur für diese Anmeldung** benutzt und **nicht gespeichert**.
* tv2m4b legt damit in Audiobookshelf einen eigenen **API-Schlüssel** an („tv2m4b (Rechnername)“, ohne Ablaufdatum) und speichert nur diesen – im macOS-Schlüsselbund, sonst in der INI-Datei (Haken darunter). In Audiobookshelf siehst und sperrst du ihn unter *Einstellungen → API-Schlüssel*.
* **Abmelden** löscht den Schlüssel auf dem Server und in tv2m4b. Freigaben und die gewählte Bibliothek bleiben.
* Änderst du die Adresse, gilt die alte Anmeldung nicht mehr; bitte neu anmelden.

**Upload-User und Upload-Adresse (für Hörbücher über 100 MB hinter Cloudflare)**

Läuft der Server hinter **Cloudflare** (z. B. über einen Cloudflare-Tunnel), lässt Cloudflare höchstens **100 MB je Upload** durch (Tarife Free/Pro; Business 200 MB, Enterprise 500 MB). Hörbücher ab etwa 4 Stunden kämen nicht an. tv2m4b erkennt Cloudflare automatisch. Abhilfe ohne Aufteilen der Hörbücher: Uploads über eine **zweite Adresse am Cloudflare vorbei** – etwa die IP des Servers im Heimnetz oder per VPN – mit einem eigenen **Upload-Benutzer**, der nur in der tv2m4b-Bibliothek Hörbücher **hochladen und ersetzen** darf.

* **Upload-User erzeugen …** (unter *Anmeldung*) öffnet die Einrichtung. Daneben zeigt ein **grüner Punkt**: Upload-Benutzer eingerichtet, Upload-Adresse erreichbar, Uploads laufen darüber. **Grau**: eingerichtet, aber die Upload-Adresse ist gerade nicht erreichbar oder noch nicht geprüft. Kein Punkt: nicht eingerichtet.
* **Upload-Benutzer auf dem Server** (Vorgabe „tv2m4b-upload“): **Prüfen** zeigt, ob es ihn schon gibt und welche Rechte er hat. **Anlegen** legt ihn an – Rechte: hochladen, ändern und löschen, aber nur in der tv2m4b-Bibliothek; herunterladen darf er nichts. *Ändern* und *Löschen* verlangt Audiobookshelf seit Version 2.39, um ein vorhandenes Hörbuch zu ersetzen. Einen Upload-Benutzer aus tv2m4b 0.3.5 oder älter stellt tv2m4b beim nächsten Ersetzen automatisch um. Sein Kennwort ist zufällig und wird nirgends gespeichert; tv2m4b braucht es nicht. **Kennwort ändern …** brauchst du nur, wenn du dich selbst als dieser Benutzer anmelden möchtest.
* **Mehrere Rechner**: Der Upload-Benutzer liegt auf dem Server und wird geteilt; jeder Rechner bekommt einen **eigenen Schlüssel** („tv2m4b-upload (Rechnername)“). Auf einem weiteren Rechner (dort mit deinem Admin-Konto angemeldet) wählst du **Schlüssel für diesen Rechner erneuern** – der vorhandene Benutzer wird gefunden, ein Kennwort ist nicht nötig. *Erneuern* ersetzt nur den Schlüssel des eigenen Rechners. Die Liste **Schlüssel der Rechner** zeigt alle Schlüssel des Upload-Benutzers; **Ausgewählten Schlüssel löschen** sperrt z. B. einen alten Rechner aus.
* **Upload-Benutzer auf dem Server löschen …** betrifft **alle** Rechner (deutliche Rückfrage); **Diesen Rechner abmelden** löscht nur den eigenen Schlüssel. Hörbücher bleiben in beiden Fällen erhalten.
* **Upload-Adresse** (je Rechner eigene, z. B. `http://192.168.1.10:13378`), dann **Prüfen und speichern**: tv2m4b prüft, ob dort **derselbe Server** antwortet und der Upload-Benutzer die Zielbibliothek sieht. Leer = Uploads über die Hauptadresse.
* **http** ist möglich, aber mit Rückfrage und rotem Warnband: Der Schlüssel des Upload-Benutzers geht bei jedem Upload im Klartext mit. Nur im Heimnetz oder per VPN verwenden. Wird er mitgelesen, lassen sich damit Hörbücher in der tv2m4b-Bibliothek hochladen, ändern und löschen – die übrigen Bibliotheken sind geschützt, und deine Originale liegen im Archiv auf dem Mac. Bei **https** mit eigenem Zertifikat wird – wie bei der Hauptadresse – der Fingerabdruck bestätigt.
* **Beim Übertragen**: Ist die Upload-Adresse erreichbar, laufen **alle Uploads** darüber. Ist sie nicht erreichbar (z. B. unterwegs), gehen Hörbücher bis zur **Upload-Grenze** (einstellbar, Vorgabe 100 MB) über die Hauptadresse – ebenfalls mit dem Upload-Benutzer –, größere zeigen *⏸ zu groß für den Weg über Cloudflare* und werden beim nächsten Mal übertragen, wenn die Upload-Adresse erreichbar ist. Einlesen, Metadaten, Kapitel und Cover laufen immer über die Hauptadresse.
* Wechselst du die Zielbibliothek, bekommt der Upload-Benutzer dort automatisch zusätzlich Upload-Rechte (Rechte anderer Rechner bleiben).

**Bibliothek**

* Die Liste zeigt die Hörbuch-Bibliotheken des Servers (Podcast-Bibliotheken nicht). Die gewählte ist das Ziel für tv2m4b; darunter steht ihr Ordner auf dem Server.
* **Empfehlung**: eine **eigene Bibliothek** für tv2m4b. Gibt es noch keine (Name enthält „tv2m4b“), weist der Bereich darauf hin.
* **Bibliothek anlegen …**: Name (Vorgabe „tv2m4b“) und Ordner. Den Ordner wählst du im **Dateibrowser des Servers** (Doppelklick öffnet einen Ordner, **⬆** geht eine Ebene höher), dazu optional einen **neuen Unterordner** (Vorgabe „tv2m4b“), den Audiobookshelf anlegt. Wähle einen Ort, an dem der Server Hörbücher dauerhaft speichert.
* Liegt der gewählte Ordner **in einer vorhandenen Bibliothek** (oder umgekehrt), ist „Bibliothek anlegen“ gesperrt: Audiobookshelf würde die Hörbücher sonst in beiden Bibliotheken zeigen.
* Kann der Server den Ordner nicht anlegen (Meldung „Invalid folder directory“, meist **keine Schreibrechte** an dieser Stelle, z. B. auf der obersten Ebene `/`), bleibt der Dialog offen und erklärt den Grund. Wähle dann einen Ort, an dem Audiobookshelf schreiben darf – etwa neben oder unter dem Ordner, in dem es seine Hörbücher speichert, aber nicht innerhalb einer anderen Bibliothek –, oder lege den Ordner auf dem Server selbst an und wähle ihn ohne „Neuen Unterordner“.
* Gibt es die gewählte Bibliothek auf dem Server nicht mehr, meldet tv2m4b das beim nächsten Laden.

**Abgleich**: Die Tabelle zeigt alle Hörbücher des Archivs mit dem Haken **Freigabe** (derselbe wie im Archiv in der Spalte *ABS*) und dem **Zustand**, dazu Hörbücher, die nur in der Bibliothek liegen.

| Zustand | Bedeutung |
|---|---|
| neu – wird hochgeladen | freigegeben, noch nicht in der Bibliothek |
| geändert – wird ersetzt | freigegeben und lokal geändert (Metadaten, Cover, Kapitel …) bzw. auf dem Server verändert; wird **an Ort und Stelle ersetzt** – Hörfortschritt und Lesezeichen bleiben |
| geändert – wird ersetzt (schon vorhanden, wird übernommen) | lag schon in der Bibliothek (z. B. früher von Hand hochgeladen); tv2m4b übernimmt es und gleicht es an |
| ✓ aktuell | nichts zu tun |
| ⚠️ nur durch Löschen und neu Anlegen | liegt so auf dem Server, dass es sich nicht ersetzen lässt (als einzelne Datei oder tiefer als *Autor/Serie/Titel*); siehe unten |
| nicht freigegeben | wird nicht übertragen (ggf. mit Hinweis „liegt auf dem Server“) |
| nur auf dem Server | in der Bibliothek, aber nicht (mehr) im Archiv; bleibt unverändert |

* **Abgleichen** fragt die Bibliothek ab und füllt die Spalte *Zustand*.
* **Freigegebene übertragen** (blau) gleicht vorher noch einmal ab und überträgt dann alle neuen und geänderten Hörbücher, mit Fortschrittsbalken und **Abbrechen**. Anschließend setzt tv2m4b in Audiobookshelf **Titel, Autor (Sender), Serie (Thema) mit Folgennummer, Genre, Jahr, Beschreibung, Kapitel und Cover** aus der Datei – tv2m4b ist führend; Änderungen, die du in Audiobookshelf an diesen Feldern machst, werden beim nächsten Übertragen überschrieben.
* **Wiedererkennung**: tv2m4b merkt sich zu jedem Hörbuch die Kennung in Audiobookshelf (in der Statusdatei im Archiv). Änderst du später Sender oder Thema, bleibt das Hörbuch im bisherigen Ordner auf dem Server; nur die Anzeige in Audiobookshelf ändert sich. So geht nichts verloren.
* **Löschen und neu anlegen**: Lässt sich ein Hörbuch nicht ersetzen, fragt tv2m4b beim Übertragen in einer Liste nach – mit der Warnung, dass **Hörfortschritt, Lesezeichen und Hördaten verloren gehen**. Nur angehakte Hörbücher werden gelöscht und neu angelegt; die anderen bleiben, wie sie sind.
* Sonst wird in Audiobookshelf **nie etwas gelöscht** – auch nicht, wenn du eine Freigabe zurücknimmst oder ein Hörbuch aus dem Archiv löschst.
* Ablage auf dem Server: `<Bibliotheksordner>/<Sender>/<Thema>/<Dateiname ohne .m4b>/<Datei>.m4b`.
* Neue Hörbücher erscheinen in Audiobookshelf nach dem Hochladen meist sofort; sonst stößt tv2m4b das Einlesen der Bibliothek an und wartet bis zu 90 Sekunden. Klappt das nicht, wird das Hörbuch beim nächsten Abgleich wiedererkannt.
* Die Folgennummer stammt aus dem Titel, z. B. „(S01/E02)“ → 2 oder „Folgen 1–3“ → 1-3.

## 9. Einstellungen

Bereich **Einstellungen**. Änderungen gelten nach **Einstellungen speichern** und landen in `tv2m4b.ini`. Der Knopf steht in einer festen Leiste unten und bleibt beim Scrollen sichtbar; links daneben steht, ob es **ungespeicherte Änderungen** gibt („! Ungespeicherte Änderungen“ bzw. „✓ Gespeichert.“). Die WebDAV-Verbindung steht seit 0.2.12 im Bereich [WebDAV](#7-webdav), die Audiobookshelf-Verbindung im Bereich [Audiobookshelf](#8-audiobookshelf).

| Bereich | Einstellung | Vorgabe |
|---|---|---|
| Ordner | Archiv, Arbeitsordner, Protokolle | Vorschlag beim ersten Start: `~/Documents/tv2m4b/archiv`, `…/arbeit`, `…/logs` (bei iCloud: Musik/Library); relative Angaben beziehen sich auf den Basisordner. Darunter stehen Basisordner und Pfad der Einstellungsdatei – siehe [Wo liegen meine Dateien?](#wo-liegen-meine-dateien) |
| Verarbeitung | Kapitel und Kapitelbild alle | 10 min |
| | Cover-Screenshot bei | 5 s (nur ohne Bild der Mediathek-Seite) |
| | Versuche pro Schritt | 3 |
| | Zusätzliche Videobilder fürs Cover (pro Hörbuch) | 50 Bilder (0 = aus) |
| | Kapitelbilder beschriften | an |
| Suche | Suchen über | Direkt bei ARD, ZDF, 3sat und ARTE (Alternative: MediathekViewWeb) – siehe [Wo gesucht wird](#wo-gesucht-wird) |
| | Eindeutigen Treffer automatisch hinzufügen | an |
| Audio | Codec | HE-AAC v2 |
| | Bitrate | 48 kbit/s |
| | Bitratenmodus | VBR, an Zielbitrate gebunden (ergibt ca. 53 kbit/s) |
| | Mono | aus (bei Mono wird HE-AAC v2 automatisch zu v1) |
| | Lautheit angleichen | an (−18 LUFS; schnell: messen und gleichmäßig anheben) |
| | Dynamik zusätzlich angleichen | aus (langsamer; gleicht leise und laute Stellen an, z. B. für Spielfilme) |
| Metadaten | Album-Feld enthält | Titel (Alternativen: Thema / Sendereihe, Thema: Titel) |
| Netzwerk | Server-Namen auflösen über | Automatisch: System-DNS, bei Störung Cloudflare, dann Quad9 |

**Lautheit**: Standardmäßig misst tv2m4b die Gesamtlautheit einer Sendung und hebt sie gleichmäßig auf −18 LUFS an; ein Begrenzer verhindert Übersteuerung. Das ist schnell (eine 90-Minuten-Sendung in etwa 15 Sekunden) und lässt die Dynamik unverändert. Mit **Dynamik zusätzlich angleichen** werden leise Dialoge und laute Musik einander angenähert. Das ist angenehm bei Spielfilmen im Auto, dauert aber etwa 7-mal so lange.

**Platzbedarf**: Bei 48 kbit/s (gebundenes VBR, real ca. 53 kbit/s) braucht eine Stunde etwa 24 MB.

**Warum nicht „freies“ VBR?** Apples HE-AAC-Encoder ignoriert im freien VBR-Modus die eingestellte Bitrate und liefert immer etwa 70 kbit/s. Der empfohlene Modus verteilt die Bits ebenfalls variabel, bleibt aber nahe an der Zielbitrate. Mit Mono und HE-AAC v1 bei 32 kbit/s sind es etwa 14 MB pro Stunde, für reine Sprache meist völlig ausreichend.

**Metadaten – Album-Feld enthält**: legt fest, was im Album-Feld steht, das viele Player an erster Stelle zeigen:

* **Titel (empfohlen)**: Titel der Sendung bzw. Serientitel.
* **Thema / Sendereihe (wie bis Version 0.2.3)**: das Thema der Mediathek.
* **Thema: Titel**: beides, ohne Dopplung, wenn der Titel das Thema schon enthält.

Unter der Auswahl zeigt eine **Vorschau** das Ergebnis am Beispiel der Sendung „Durch Mord zur absoluten Macht …“. Die Einstellung gilt für neue Hörbücher. **Auf vorhandene Hörbücher anwenden …** stellt alle Hörbücher im Archiv auf die gewählte Variante um (auch wenn du sie noch nicht gespeichert hast); tv2m4b wechselt dafür in den Bereich Archiv und zeigt dort den Fortschritt. Ausführliche Erklärung mit Beispiel: [Metadaten im Hörbuch](#metadaten-im-hörbuch).

**Netzwerk – Namensauflösung (DNS)**: Damit legst du fest, wie Server-Namen wie `api.zdf.de` in Adressen übersetzt werden.

* **Automatisch** (empfohlen): Zuerst wird der DNS deines Macs bzw. Routers gefragt. Schlägt das fehl, fragt die App verschlüsselt bei Cloudflare und danach bei Quad9 nach.
* **Nur System-DNS**: Verhalten wie bei anderen Programmen.
* **Immer Cloudflare / Immer Quad9**: Der gewählte Anbieter wird zuerst gefragt, der andere und der System-DNS dienen als Ersatz.

Cloudflare und Quad9 werden per DNS-over-HTTPS über ihre festen IP-Adressen angefragt; ein gestörter Router-DNS spielt dann keine Rolle. Die Verbindung zur Mediathek bleibt durch ihr Zertifikat abgesichert. Gilt für Suche, Downloads, Webseitenbilder und WebDAV. Nur HLS-Streams, die über ffmpeg geladen werden, nutzen immer den System-DNS. **DNS testen** zeigt, welche Wege gerade funktionieren.

**Passwort**: Ist „im Schlüsselbund speichern“ aktiv, legt tv2m4b das Passwort im macOS-Schlüsselbund ab (Eintrag „tv2m4b-webdav“). Andernfalls steht es im Klartext in `tv2m4b.ini`.

### Über tv2m4b

Im Programm-Menü **tv2m4b → Über tv2m4b** (ganz links neben dem Apfel) oder in den Einstellungen unter **Über tv2m4b …**:

* **Über**: was tv2m4b macht, Hinweis zur Entstehung (Vibe Coding), verwendete Dienste und Schriften.
* **Lizenzen**: Lizenz von tv2m4b (MIT) und aller mitgelieferten Bestandteile.
* **Haftungsausschluss** (siehe unten).
* **Projektseite** öffnet https://github.com/cgdd-code/tv2m4b-pub. Eine kurze Webseite zum Projekt liegt zusätzlich als `docs/index.html` im Repository (deutsch und englisch) und wird über GitHub Pages aus dem Ordner `docs` ausgeliefert: https://cgdd-code.github.io/tv2m4b-pub/. Der Knopf im Programm öffnet weiterhin das Repository, nicht diese Seite.
* **Fehler melden …** öffnet die Vorlage für einen Fehlerbericht auf GitHub.
* **Diagnose kopieren** legt Programm- und macOS-Version, Pfade, gefundene Werkzeuge und die letzten 80 Protokollzeilen in die Zwischenablage – zum Einfügen in einen Fehlerbericht. Vor dem Absenden auf persönliche Angaben (z. B. Ordnernamen) durchsehen.

Die Einstellungen zeigen außerdem Version, Projektseite und Lizenz in der Karte **Über tv2m4b**.

### Datenschutz

tv2m4b sammelt keine Nutzungsdaten und sendet nichts an den Entwickler – es gibt keine Telemetrie. Verbindungen entstehen nur für die eigentliche Arbeit: Suchanfragen gehen an die Mediatheken von ARD, ZDF, 3sat und ARTE – oder, wenn du das in den Einstellungen wählst, an MediathekViewWeb (mediathekviewweb.de) –, Downloads an die Server der Sender. Eigene Videos, die du importierst, bleiben auf deinem Mac und werden nur gelesen. Ist in den Einstellungen eine andere Namensauflösung gewählt, fragt tv2m4b bei Cloudflare (1.1.1.1) bzw. Quad9 (9.9.9.9) nach den Adressen der Server. Nur wenn du es einrichtest, verbindet sich tv2m4b mit deinem eigenen WebDAV- oder Audiobookshelf-Server; Passwörter und Schlüssel liegen im macOS-Schlüsselbund (oder auf Wunsch in der Einstellungsdatei). Protokolle bleiben auf deinem Mac.

### Haftungsausschluss

tv2m4b wird kostenlos und ohne jede Gewährleistung bereitgestellt. Die Nutzung erfolgt auf eigene Verantwortung. Soweit gesetzlich zulässig, haften die Urheber nicht für Schäden, Datenverluste oder sonstige Folgen der Nutzung; ausgenommen sind Vorsatz, grobe Fahrlässigkeit und Schäden aus der Verletzung von Leben, Körper oder Gesundheit.

tv2m4b ist ein privates Hobbyprojekt und steht in keiner Verbindung zu den Rundfunkanstalten (z. B. ARD, ZDF, ORF, SRF, ARTE, 3sat), zu MediathekView, MediathekViewWeb, Audiobookshelf oder Apple.

Die Inhalte der Mediatheken und meist auch eigene Filmdateien sind urheberrechtlich geschützt. Die erzeugten Hörbücher sind nur für den privaten Gebrauch bestimmt und dürfen nicht weitergegeben oder veröffentlicht werden. Für die Einhaltung der geltenden Gesetze ist jede Nutzerin und jeder Nutzer selbst verantwortlich.

### Vibe Coding

tv2m4b ist ein Vibe-Coding-Projekt: Der Programmcode entstand im Dialog mit einer KI (Claude Code von Anthropic). Der Projektinhaber hat die Anforderungen vorgegeben, die Ergebnisse ausprobiert und abgenommen – den Code aber nicht Zeile für Zeile selbst geschrieben oder durchgesehen. Über tausend automatische Tests sichern die Funktionen ab.

### Lizenz

Der Quellcode von tv2m4b steht unter der MIT-Lizenz (Datei LICENSE), ausgenommen die direkte Sendersuche im Ordner tv2m4b/providers: Sie beruht auf oerr-dl und MediathekView und steht unter der GPL-3.0. Die fertige App enthält zusätzlich Bestandteile unter der GPL (mutagen, FFmpeg). Wer die App weitergibt, muss deshalb den Quellcode mitgeben – er liegt in der DMG im Ordner „Quellcode“.

## 10. Probleme lösen

| Problem | Lösung |
|---|---|
| „Werkzeuge fehlen“ beim Start | Nur in der Entwicklungsumgebung möglich: `scripts/fetch_ffmpeg.sh` ausführen |
| Suche meldet „ZDF: unerwartete Antwort“ (oder ein anderer Sender) | Der Sender hat vermutlich seine Mediathek geändert. Bis zu einer neuen Version in den Einstellungen unter **Suche** auf MediathekViewWeb umstellen. |
| „… nimmt gerade keine Anfragen an“ | Der Sender bremst zu viele Anfragen. Einige Minuten warten. |
| ORF- oder SRF-Sendung schlägt fehl (HTTP 403) | Geosperre: Die Sendung ist nur in Österreich bzw. der Schweiz abrufbar |
| Keine Kapitelnamen | Die Sendung bzw. das Video hat keine (lesbaren) Untertitel. Kapitel heißen dann „Kapitel n (Zeit)“ |
| Cover zeigt ein Standbild | Die Mediathek-Seite lieferte keine verwertbaren Bilder |
| WebDAV: Anmeldung fehlgeschlagen | Benutzername bzw. App-Passwort prüfen |
| Audiobookshelf: „keine Admin-Rechte“ | tv2m4b braucht ein Konto mit Admin-Rechten (API-Schlüssel, Bibliothek anlegen). In Audiobookshelf unter *Einstellungen → Benutzer* prüfen. |
| Audiobookshelf: „keine Berechtigung (HTTP 401)“ | API-Schlüssel in Audiobookshelf gesperrt oder gelöscht → im Bereich Audiobookshelf neu anmelden. |
| Audiobookshelf: Bibliothek anlegen – „Invalid folder directory“ | Der Server darf dort keinen Ordner anlegen. Anderen Ort wählen (siehe [Audiobookshelf](#8-audiobookshelf), Bibliothek). |
| Audiobookshelf: „zu groß … (HTTP 413)“ bzw. *⏸ zu groß für den Weg über Cloudflare* | Cloudflare lässt höchstens 100 MB je Upload durch. **Upload-User erzeugen …** mit einer Upload-Adresse am Cloudflare vorbei einrichten (siehe [Audiobookshelf](#8-audiobookshelf)). |
| Audiobookshelf: „Ersetzen von …: keine Berechtigung (HTTP 403)“ | Audiobookshelf verlangt seit Version 2.39 zum Ersetzen die Rechte **Ändern** und **Löschen**. In Audiobookshelf unter *Einstellungen → Benutzer* für das verwendete Konto einschalten (Admin-Konten haben *Löschen* oft nicht). |
| Audiobookshelf: „liegt dort schon eine Datei (HTTP 409)“ | Auf dem Server liegt eine Datei, die Audiobookshelf noch nicht eingelesen hat. Dort die Bibliothek einlesen lassen, dann hier **Abgleichen**. |
| Eigenes Video: „Videodatei nicht gefunden“ | Laufwerk wieder anschließen und **Wiederholen**. Wurde die Datei verschoben oder umbenannt, den Eintrag entfernen und neu importieren. |
| Eigenes Video steht unter *Nicht verwendbar* | Kopiergeschützt, beschädigt, ohne Tonspur oder Kopie einer anderen Datei – der Grund steht in der Spalte *Hinweis*. |
| Audiobookshelf: „hochgeladen, aber … noch nicht eingelesen“ | Audiobookshelf hat das neue Hörbuch nicht innerhalb von 90 Sekunden übernommen (großer Bibliotheks-Scan). Später **Abgleichen** – es wird wiedererkannt. |
| Audiobookshelf: „Zertifikat hat sich geändert“ | Hat der Server ein neues Zertifikat bekommen, **Verbindung prüfen** und das neue bestätigen. Sonst nicht verbinden und den Server prüfen. |
| Player zeigt nur die Sendereihe (z. B. „Geschichte - Das 20. Jahrhundert“) statt des Titels | Der Player zeigt das Album-Feld. Einstellungen → Metadaten → „Album-Feld enthält: Titel“ (Vorgabe ab 0.2.4), danach **Auf vorhandene Hörbücher anwenden …** und im Archiv neu hochladen. Einzelne Hörbücher: Dialog „Metadaten bearbeiten“ → Album → **Vorschlag** |
| Fenster lässt sich nicht schmal genug machen, rechter Teil ragt über den Bildschirm (bis 0.2.6, z. B. MacBook Air 13″) | Ab Version 0.2.7 behoben: Die Knöpfe in Archiv, Warteliste und Suche stehen in zwei Zeilen; das Fenster braucht höchstens etwa 810 Punkt Breite und öffnet nie größer als der Bildschirm |
| Kapitelbild zeigt nach einer Änderung noch den alten Text | Im Dialog „Metadaten bearbeiten“ → Kapitel den Bildtext oben bzw. unten prüfen (die Vorschau zeigt das Ergebnis) und speichern. Bei Hörbüchern von vor 0.2.8: **Alle Bilder neu beschriften** |
| Rechtsklick-Menü in Textfeldern auf Englisch („Copy“, „Paste“) | Ab Version 0.2.7 auf Deutsch |
| Häkchen-Kästchen nur in der ersten Zeile sichtbar (bis 0.2.3, z. B. unter macOS 27) | Ab Version 0.2.4 behoben: tv2m4b zeichnet die Kästchen selbst statt über den macOS-Stil |
| „Server … konnte nicht gefunden werden (DNS)“ | Störung der Namensauflösung im eigenen Netz (Router, VPN, Werbeblocker, virtuelle Maschine), nicht in der App. In den Einstellungen unter **Netzwerk** „Automatisch“ (Vorgabe), „Immer Cloudflare“ oder „Immer Quad9“ wählen und mit **DNS testen** prüfen. Im Terminal: `tv2m4b.app/Contents/MacOS/tv2m4b --dns-test` |
| Programm stürzt ab | Den macOS-Absturzbericht und, falls vorhanden, `logs/absturz.log` an den Entwickler schicken |
| Sonstiges | **Ablage → Protokoll anzeigen** (⌘L) oder die Dateien im Ordner `logs/`. Diese Anleitung öffnet **Hilfe → tv2m4b-Benutzerhandbuch** (⌘?). |
