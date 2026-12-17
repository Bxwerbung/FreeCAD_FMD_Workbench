# G – Düse je Körper (mehrfarbig drucken)

Status: Schritte 1 und 2 umgesetzt, 3 bis 5 offen. Stand 2026-12-17.

## Umgesetzt
- **Schritt 1:** Filament und Farbe im Panel schreiben in `printer.json`. Die Filamente aller Düsen reicht
  `_slice_settings` erst ab Schritt 4 weiter, vorher braucht sie niemand.
- **Schritt 2:** Eigenschaft `Nozzle` am Link, Befehl „Düse zuweisen“ (`FDM_Nozzle`: Toolbar, Menü, Rechtsklick).
  Die Farbe ist ein überschreibendes Material im Szenenknoten des Links (`FDMPlate.color_models`), weil
  `ShapeAppearance` am Link bei Netzen nicht wirkt. Sie gilt nur, solange die Werkbank aktiv ist.
- Mehrere zugleich hinzugefügte, importierte oder zentrierte Modelle behalten ihre Lage zueinander.
- **Export gesperrt**, sobald ein Modell nicht Düse 1 hat (`FDMGui._nozzle_problem`). Die Sperre fällt mit Schritt 4.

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
- Je Schicht die Wege nach Düse bündeln. Die zuletzt benutzte Düse beginnt, das spart je Schicht einen Wechsel.
- Filamentdurchmesser, Volumenstrom und Rückzug je Düse in `_Writer`.
- Neues Druckerfeld `toolchange_gcode` mit den Platzhaltern `{tool}` und `{nozzle}`, bearbeitbar im Einstellungsfenster.
- Start-Code: nur die benutzten Düsen heizen und spülen. Das fest eingetragene `T0` wird durch die erste benutzte Düse
  ersetzt. Eine Düse nach ihrem letzten Einsatz abschalten.
- Betttemperatur: die höchste der benutzten Filamente, mit Warnung, wenn sie sich unterscheiden.
- Reinigungsturm nach `enable_prime_tower` / `prime_tower_width`: entsteht in der Stufe `paths`, damit die
  Sliced-Ansicht ihn zeigt. Er wächst in jeder Schicht bis zum letzten Wechsel mit, sonst stünde er in der Luft. Platz
  neben den Modellen suchen, bei Platzmangel melden.

Fertig, wenn ein Test die Folge der `T`-Befehle, die Temperaturen und den Fluss je Düse prüft und der G-Code für eine
Düse gleich bleibt wie vorher.

### 5. Ansicht nach Düse
- Umschalter „Farbe: Wegart / Düse“ für Sliced und G-Code, dazu die Wandbänder der Boolisch-Ansicht in Düsenfarbe.
- `read_gcode` liest dafür die `T`-Befehle mit.

## Vor Schritt 4 klären
Diese Punkte nicht raten, ein falscher Wechselbefehl kann den Drucker beschädigen. Grundlage ist eine in OrcaSlicer
geslicte **zweifarbige Datei** für den Creator 5 Pro:
1. Reicht `T1` oder gehört mehr dazu (Z anheben, Parkposition, Wartebefehl)?
2. Welche Temperatur hat eine wartende Düse und wann wird vorgeheizt?
3. Gleicht die Firmware die Versätze zwischen den Köpfen selbst aus?
4. Welche Plattenbereiche sind beim Wechsel gesperrt?
5. Braucht der Drucker einen Kopf mit der Liste der benutzten Düsen?

Die Schritte 1 bis 3 hängen nicht davon ab.

## Risiken
- **Berührende Körper:** Konturen aus zwei Netzen liegen nie exakt aufeinander. Kleine Spalte oder Überlappungen dürfen
  keine Splitterflächen ergeben. Deshalb zuerst mit zwei Würfeln testen, dann mit runder Trennfläche.
- **Dünne Farbteile:** Ein Körper schmaler als zwei Linienbreiten bekommt womöglich keine Wand und verschwindet. Mindestens
  eine Warnung ausgeben.
- **Rechenzeit:** Innenfläche und Wände rechnen je Düse. Vor und nach Schritt 3 am Benchy messen.
- **Hinzufügen zentriert:** `add_model` setzt jeden Körper in die Plattenmitte. Zusammengehörige Teile verlieren dadurch ihre
  Lage zueinander. Für mehrere zugleich gewählte Körper muss die gemeinsame Box zentriert werden (Teil von Schritt 2).

## Tests
Wie bisher Dateien unter `tests/`, Start mit `freecadcmd.exe`:
- `test_settings.py`: Düsenwahl speichern und laden (mit eigener JSON-Datei)
- `test_job.py`: `Nozzle` anlegen, alte Datei ohne die Eigenschaft, gemeinsames Zentrieren
- `test_nozzles.py` (neu): zwei Würfel nebeneinander, übereinander und überlappend
- `test_gcode.py`: Düsenwechsel, dazu der Vergleich „eine Düse = wie vorher“
- zum Schluss ein kleiner zweifarbiger Würfel am Drucker, beaufsichtigt

## Reihenfolge
1 → 2 → 3 → 4 → 5. Nach jedem Schritt bleibt die Werkbank benutzbar. Bis Schritt 4 fertig ist, muss der
G-Code-Export bei mehreren benutzten Düsen gesperrt sein, sonst käme still ein einfarbiger Druck heraus.
