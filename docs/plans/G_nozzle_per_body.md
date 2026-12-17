# G – Düse je Körper (mehrfarbig drucken)

Status: Alle 5 Schritte umgesetzt. Am Drucker noch nicht getestet. Stand 2026-12-17.

**Schritt 4 ist durchgeplant**, die Fragen zum Wechselbefehl sind geklärt (siehe „Wechselablauf des Creator 5 Pro“).

## Umgesetzt
- **Schritt 1:** Filament und Farbe im Panel schreiben in `printer.json`. Die Filamente aller Düsen reicht
  `_slice_settings` erst ab Schritt 4 weiter, vorher braucht sie niemand.
- **Schritt 2:** Eigenschaft `Nozzle` am Link, Befehl „Düse zuweisen“ (`FDM_Nozzle`: Toolbar, Menü, Rechtsklick).
  Die Farbe ist ein überschreibendes Material im Szenenknoten des Links (`FDMPlate.color_models`), weil
  `ShapeAppearance` am Link bei Netzen nicht wirkt. Sie gilt nur, solange die Werkbank aktiv ist.
- Mehrere zugleich hinzugefügte, importierte oder zentrierte Modelle behalten ihre Lage zueinander.
- **Schritt 3:** `Layer.parts` hält je Düse die eigenen Konturen, `Layer.wires` / `rings` die gemeinsame Kontur (für Haut,
  Überhang, Stütze). Innenfläche und Wände entstehen je Düse. Spalte bis 0,05 mm zwischen zwei Farben gelten als
  Berührung (`PART_GAP`). Welche Düse einen Weg druckt, sagt `FDMSlicer.nozzle_of`. Mit einer Düse ist `parts` leer und
  der G-Code unverändert. Ist eine Farbe irgendwo schmaler als eine Wand, kommt eine Warnung (`Layer.thin`).
- **Schritt 4:** `FDMTower.py` legt die Düsenreihenfolge je Schicht (`Layer.tools`) und den Reinigungsturm
  (`Layer.tower`) in der Stufe `paths` fest. `FDMGcode._Writer.change` schreibt den Wechsel, `plan_heat` die
  Heizbefehle, `_header` den Dateikopf. Der Start-Code kennt den Platzhalter `{tool}`.
  - Der Turm hat je nach Höhe eine Mindesttiefe (`MIN_DEPTH`, geschätzt), damit er nicht kippt.
  - Vor dem Wechsel fährt die alte Düse schon über den Turm, damit austretendes Filament dort landet.
  - Passt der Turm nicht auf die Platte, bricht Slicen mit Meldung ab (`FDMSlicer.SliceError`).
  - Beim Export warnt die Oberfläche, wenn sich die Betttemperaturen um mehr als 10 °C unterscheiden.
- Die Exportsperre ist weg.
- **Schritt 5:** Auswahl „Farbe: Wegart / Düse“ in der Toolbar (`FDMGui.view_colors`, `FDMPlate.shown_colors`) für
  Boolisch (nur Wandbänder), Sliced, G-Code und den Weg-Schieber. Umschalten und neue Düsenfarben zeichnen nur neu,
  sie rechnen nichts.

## Ziel
Jeder Körper auf der Druckplatte bekommt eine Düse. Daraus folgen Filament und Farbe. Der G-Code wechselt die Düse
selbst. Zieldrucker ist der Flashforge Creator 5 Pro mit vier Druckköpfen (`T0` bis `T3`).

Entschieden: **eine Farbe je Körper**. Soll ein Teil zwei Farben haben, wird es in FreeCAD in zwei Körper geteilt.

Nicht in diesem Plan:
- einzelne Flächen bemalen
- verschiedene Düsendurchmesser in einem Druck (die Linienbreite kommt aus dem Prozess)
- eigene Düse für Infill oder Stütze

## Ausgangslage
- `printer.json` kennt je Düse Durchmesser, Filament und Farbe, der Creator 5 Pro ist angelegt.
- Filament und Farbe im Panel (`FDMPanel._nozzle_grid`) sind nur Anzeige. `FDMGui._slice_settings` nimmt immer das
  Filament der ersten Düse.
- `FDMSlicer.slice_plate` fasst alle Modelle zu einem Netz zusammen, danach ist die Herkunft verloren.
- `FDMGcode.make_gcode` kennt ein Filament und keinen Düsenwechsel. Der Start-Code heizt und spült nur `T0`.
- `enable_prime_tower` und `prime_tower_width` stehen im Prozess, werden aber nicht benutzt.

## Grundidee im Slicer
Nur trennen, was getrennt sein muss:

| Teil | Rechnet auf | Grund |
|---|---|---|
| Innenfläche, Wandband, Wandschleifen | Körper **je Düse** | jede Farbe braucht eigene, geschlossene Wände |
| Haut, Überhang, Brücken | **gemeinsame** Schicht | ein Körper auf einem anderen ist gestützt und braucht dort keine Haut |
| Stütze, Skirt, Brim | **gemeinsame** Schicht | sie gehen außen um alles herum |
| Infill-Wege | Bereiche, nach Düse aufgeteilt | zwischen zwei Farben liegen immer Wände, die Bereiche berühren sich nicht |

`Layer` bekommt dafür die Konturen je Düse, dazu die Düse an jedem Weg. Körper mit derselben Düse bleiben wie heute
zusammengefasst. Wird nur eine Düse benutzt, läuft der heutige Weg unverändert.

**Überlappen sich zwei Körper**, gilt die Reihenfolge im Ordner „Modelle“: Der spätere Körper bekommt die Fläche, sie wird
beim früheren abgezogen. So wird nichts doppelt gedruckt.

## Schritte

### 1. Düsenwahl im Panel speichern
- Filament und Farbe in den Düsen-Boxen schreiben in `printer.json`, wie es die Prozessfelder schon tun.
- `_slice_settings` liefert die Filamente aller Düsen statt nur eines. `FDMPipeline.first_changed` vergleicht sie.
- Eine geänderte Farbe rechnet nichts neu, sie färbt nur die Ansicht um. Ein anderes Filament rechnet ab `gcode`.

Fertig, wenn die Auswahl nach einem Neustart noch da ist und im G-Code ankommt.

### 2. Düse je Körper
- Neue Eigenschaft `Nozzle` (1 bis n) am `App::Link`, angelegt wie `AutoDrop`. Fehlt sie (alte Dateien), gilt Düse 1.
- Befehl „Düse zuweisen“ für die gewählten Modelle, jede Düse mit ihrer Farbe.
- Das Modell erscheint auf der Platte in der Düsenfarbe, das Original behält seine Farbe.
- Gibt es die Düse beim gewählten Drucker nicht (z. B. Ender 3 mit einer Düse), kommt eine Meldung und Slicen bricht ab.

Beim Umstellen verwirft `_ModelObserver` schon heute die Ergebnisse der Platte, dort ist nichts zu tun.

Fertig, wenn zwei Würfel verschiedene Farben zeigen und die Zuweisung in der FCStd bleibt.

### 3. Slicer nach Düse trennen
- `slice_plate`: ein Netz je Düse, alle mit denselben Schichthöhen. Dazu die gemeinsame Kontur.
- `cut_inner`, `cut_walls`, `set_wall_count`, `set_no_wall`: je Düse. Die Nummer einer Insel (`wall_counts`) muss sich
  auf die nach Düse getrennten Inseln beziehen.
- `path_infill`: Wege bekommen die Düse ihres Bereichs. Stütze, Skirt und Brim nehmen die erste benutzte Düse.
- Abkürzung für gleiche Schichten (`Layer.same`): nur, wenn die Konturen **jeder** Düse gleich sind.
- `FDMGcode.layer_kinds` behält seine Zählung, weil `PathEdits` die Wege über Art und Nummer finden.

Fertig, wenn zwei aneinanderliegende Würfel je geschlossene Wände haben, an der Berührfläche keine Haut entsteht und
Platten mit einer Düse dieselben Wege liefern wie vorher.

### 4. G-Code mit Düsenwechsel
Grundlage ist die Referenzdatei unten („Wechselablauf des Creator 5 Pro“).

**4a. Reihenfolge und Wechsel** (`FDMGcode`)
- Neue Funktion `tool_order(layers)`: je Schicht die benutzten Düsen, beginnend mit der zuletzt benutzten. Bei zwei
  Farben ergibt das einen Wechsel je Schicht. Turm und G-Code nutzen dieselbe Funktion.
- `_Writer` bekommt die Filamente aller Düsen und merkt sich je Düse, wie weit ihr Filament zurückgezogen ist.
- Wechsel: 2 mm zurückziehen, Z um 0,4 mm anheben, alte Düse absenken, `Tn`, `M109 S… Tn`, zum Turm, Filament
  wieder vorschieben, spülen. Erst danach das Modell.
- **`Tn` steht allein in der Zeile, ohne Kommentar und Leerzeichen.** Die Firmware erkennt nur die genaue Zeile.
- Jede Temperaturzeile nennt ihre Düse (`M104 S210 T0`). Ohne `T` heizt die Firmware womöglich die falsche.
- Start-Code: Platzhalter `{tool}` statt des festen `T0`, für die erste benutzte Düse. Die anderen Düsen spülen beim
  ersten Einsatz am Turm. Betttemperatur ist die höchste der benutzten Filamente, mit Warnung bei Unterschieden.
- Ein eigenes Feld `toolchange_gcode` entfällt: Das Profil von Flashforge hat dort auch nichts stehen.

**4b. Temperatur wartender Düsen**
- Wartende Düse 100 °C kälter, 20 s vor ihrem Einsatz wieder heizen (Werte aus dem Flashforge-Profil).
- `_Writer` zählt dafür die geschätzte Druckzeit mit (Weg durch Geschwindigkeit, 7 s je Wechsel). Die Heizbefehle werden
  am Ende an der passenden Stelle eingefügt. Ist die Pause zu kurz, bleibt die Düse heiß.
- Nach ihrem letzten Einsatz wird eine Düse ganz abgeschaltet.

**4c. Reinigungsturm** (`FDMSlicer`, Stufe `paths`, damit die Sliced-Ansicht ihn zeigt)
- Je Wechsel 30 mm³ spülen. Bei 35 mm Breite und 0,2 mm Schicht sind das rund 4,3 mm Tiefe je Wechsel.
- Die Grundfläche richtet sich nach der Schicht mit den meisten Wechseln. Der Turm wächst in jeder Schicht bis zum letzten
  Wechsel mit. Schichten mit weniger Wechseln füllen den Rest als Gitter.
- Rand um die erste Schicht, damit er hält. Platz suchen: hinten anfangen, Abstand zu Modellen, Stützen und Brim halten.
  Passt er nirgends, bricht Slicen mit Meldung ab.
- Breite und Ein/Aus kommen aus `prime_tower_width` / `enable_prime_tower`. Unsere Prozesse stehen auf 60 mm, Flashforge
  nimmt 35 mm.

**4d. Dateikopf und Freigabe**
- Kopf wie in der Referenz: Schichtzahl, Filamentliste (`; filament: 1,2`), je Düse Art, Farbe und Verbrauch. Ob die
  Firmware ihn braucht, ist unbekannt. Er schadet nicht und kann der Anzeige am Drucker helfen.
- Die Exportsperre fällt erst, wenn 4a bis 4c fertig und getestet sind.

Fertig, wenn ein Test diese Punkte prüft:
- Folge der `T`-Zeilen und ihre genaue Schreibweise
- jede Düse hat vor dem Drucken ihre Temperatur, keine Temperaturzeile ohne `T`
- Fluss je Filament, Rückzug je Düse ausgeglichen
- Turm in jeder Schicht bis zum letzten Wechsel, ohne Überschneidung mit Modellen
- mit einer Düse bleiben die Druckwege gleich wie vorher

### 5. Ansicht nach Düse
- Umschalter „Farbe: Wegart / Düse“ für Sliced und G-Code, dazu die Wandbänder der Boolisch-Ansicht in Düsenfarbe.
- `read_gcode` liest dafür die `T`-Befehle mit.

## Wechselablauf des Creator 5 Pro
Quelle: zwei Würfel (PLA auf `T0`, PETG auf `T1`), am 2026-12-17 mit Flashforges eigenem Slicer (Flash Studio 1.7.23,
Profil „Flashforge Creator 5 Pro 0.4 nozzle“) über die Kommandozeile gesliced. Gekürzter Wechsel:

```
; Nozzle change start ... end        Rest der alten Düse auf den Turm
G1 E-2 F1800                         2 mm zurückziehen, danach abwischen und Z anheben
M104 S105 T0                         alte Düse 100 °C kälter
T1                                   Wechsel, allein in der Zeile
M109 S235 T1                         warten, bis die neue Düse heiß ist
G1 X170.962 Y237.771 Z1.05           zum Turm
G1 E2 F1800                          wieder vorschieben
; CP TOOLCHANGE WIPE                 auf dem Turm spülen
```

| Frage | Antwort | Beleg |
|---|---|---|
| Reicht `T1`? | Ja. Der Slicer fährt weder zur Parkposition, noch gibt er Wartebefehle dafür aus | Referenzdatei, `change_filament_gcode` ist leer |
| Temperatur wartender Düsen | −100 °C, 20 s vorher heizen | Referenzdatei, Profil |
| Versatz zwischen den Köpfen | macht die Firmware, im Profil steht 0 | Profil; laut [creator5-toolchange](https://github.com/Monstrofil/creator5-toolchange) bei jedem Greifen |
| Gesperrte Plattenbereiche | keine eingetragen, die Halter liegen rechts neben der Platte | Profil (`bed_exclude_area`) |
| Betttemperatur | die höchste, hier 85 °C | Profil (`by_highest_temp`), Referenzdatei |
| Dateikopf nötig? | unbekannt | wird mitgeschrieben |

Das Projekt creator5-toolchange beschreibt die Originalfirmware aus einer Analyse, nicht aus Herstellerangaben. Von dort
stammt auch, dass nur eine `T`-Zeile ohne Zusatz erkannt wird. Die Referenzdatei schreibt sie genau so.
Das dort beschriebene `T1 ; ff-toolchange` gilt **nur für umgebaute Drucker**, nicht verwenden.

Vorsicht bei den `E`-Werten der Referenzdatei: Beim Zusammenbauen der Profile fehlte der Filamentdurchmesser (2,85 statt
1,75 mm). Ablauf und Temperaturen sind davon nicht betroffen.

Noch offen: Unsere Filamente kennen nur die Temperatur der ersten Schicht. Flashforge druckt PLA danach 5 °C heißer.
Das ist ein eigener, kleiner Schritt und für den Wechsel nicht nötig.

## Risiken
- **Berührende Körper:** Konturen aus zwei Netzen liegen nie exakt aufeinander. Kleine Spalte oder Überlappungen dürfen
  keine Splitterflächen ergeben. Deshalb zuerst mit zwei Würfeln testen, dann mit runder Trennfläche.
- **Dünne Farbteile:** Ein Körper schmaler als zwei Linienbreiten bekommt womöglich keine Wand und verschwindet. Mindestens
  eine Warnung ausgeben.
- **Rechenzeit:** Innenfläche und Wände rechnen je Düse. Vor und nach Schritt 3 am Benchy messen.
- **Falscher Druckstart:** Laut derselben Analyse stellt die App am Drucker vor dem Druck den Z-Versatz ein. Dateien deshalb
  immer am Display oder über Flashforges Software starten.
- **PLA und PETG zusammen:** Das Bett richtet sich nach dem heißeren Filament. PLA kann dann weich werden, daher die Warnung.
- **Hinzufügen zentriert (erledigt):** `add_model` setzt jeden Körper in die Plattenmitte. Zusammengehörige Teile verlieren dadurch ihre
  Lage zueinander. Für mehrere zugleich gewählte Körper muss die gemeinsame Box zentriert werden (Teil von Schritt 2).

## Tests
Wie bisher Dateien unter `tests/`, Start mit `freecadcmd.exe`:
- `test_settings.py`: Düsenwahl speichern und laden (mit eigener JSON-Datei)
- `test_job.py`: `Nozzle` anlegen, alte Datei ohne die Eigenschaft, gemeinsames Zentrieren
- `test_nozzles.py` (neu): zwei Würfel nebeneinander, übereinander und überlappend
- `test_gcode.py`: Düsenwechsel, dazu der Vergleich „eine Düse = wie vorher“
- unser G-Code neben der Referenzdatei: gleiche Reihenfolge der Befehle beim Wechsel
- erster Druck beaufsichtigt, Hand am Stopp: zwei kleine Würfel, zweimal dasselbe PLA in verschiedenen Farben. Erst danach
  verschiedene Materialien

## Reihenfolge
1 → 2 → 3 → 4 → 5. Nach jedem Schritt bleibt die Werkbank benutzbar. Bis Schritt 4 fertig ist, muss der
G-Code-Export bei mehreren benutzten Düsen gesperrt sein, sonst käme still ein einfarbiger Druck heraus.
