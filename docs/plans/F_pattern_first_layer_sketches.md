# F – Muster zuerst, Schicht-Skizzen

Status: umgesetzt (Schritte 1 bis 3). Der Text ab „Kontext“ ist der ursprüngliche Plan.

### Umgesetzt
Bedienung: In der Boolisch-Ansicht einen Bereich anklicken, „Von Schicht / Bis Schicht“ wählen, dann „Übernehmen“
(ganzer Bereich) oder „Skizze zeichnen“ bzw. beim Wandband „Skizze: keine Wand“ (eigene Form). Nach dem Schließen
der Skizze wird sie sofort angewendet. Nachträglich ändern: Doppelklick im Baum, Art und Höhen im Eigenschaften-Editor.

Entscheidungen zu den offenen Fragen:
- **Art:** eine Skizze hat eine Art (`RegionKind`), die sich jederzeit umstellen lässt.
- **Lage:** Plattenkoordinaten, weil eine Platte mehrere Modelle tragen kann.
- **Gültigkeit:** als Höhen `ZFrom` / `ZTo` gespeichert, passt also auch nach einer anderen Schichthöhe. Es zählt die
  Schichtmitte. Bereichsänderungen speichern dagegen Schichtnummern (`layer` bis `to`).
- **Wand:** Wandanzahl je Insel, „keine Wand“ per Skizze. Der freie Streifen wird massiv.
- **Reihenfolge:** erst Bereichsänderungen, dann `no_wall`-Skizzen, dann die übrigen. Infill-Arten wirken nur innerhalb
  der Wände.

Offene Wandstücke brauchten keine Änderung am G-Code: `order_group` konnte offene Wege schon.

### Kontext
Die Boolisch-Ansicht (`FDMPlate._cut_layer`) zeigt heute je Schicht nur die Kontur als Linie und die Bereiche
`sparse`, `solid`, `bridge`, `overhang` als flache Flächen ohne Dicke. Der Wandstreifen zwischen Kontur und
`layer.inner` wird nicht gezeichnet. Die Wände entstehen als fertige Wege in der Stufe `walls` vor `cut`, sind also
kein Bereich und lassen sich im Muster nicht steuern.

Ziel: Das Muster einer Schicht legt fest, wo Wand, Infill, obere/untere Füllung, Brücke und Überhang sind.
Erst danach werden die Wege erzeugt. Die Ansicht zeigt jede Schicht als Scheibe mit echter Höhe.

### Referenzbilder

Schichten als Scheiben mit Höhe, außen grauer Wandstreifen, innen der Füllbereich:

![Modell-Schichten](F_images/schichten.svg)

Eine Schicht von oben: grauer Wandstreifen (Breite = Wandstärke), innen Infill:

![Infill und Wand](F_images/infill_wand.svg)

Eine obere Schicht: innen obere Füllung (solid/top) statt Infill:

![Obere Füllung und Wand](F_images/oben_wand.svg)

### Neue Stufenfolge
Heute: `layers → walls → cut → edit → infill → support → paths → gcode`

Neu: `layers → pattern → edit → walls → infill → support → paths → gcode`

| Stufe | Inhalt |
|---|---|
| `pattern` | Schicht vollständig in Bereiche aufteilen: `wall` (Schichtfläche minus innerer Versatz `wall_loops × line_width`), `sparse`, `solid`/`top`, `bridge`, `overhang` |
| `edit` | Klick-Änderungen (`RegionOverrides`) und Schicht-Skizzen auf die Bereiche anwenden, neu auch für `wall` |
| `walls` | Wandschleifen im (ggf. geänderten) Wandbereich: Kontur-Versätze, am Wandbereich zugeschnitten |
| `infill` … | wie heute, aus den Bereichen |

`FIELD_STAGE`: `wall_loops` wirkt dann ab `pattern`.

### Boolisch-Ansicht
- Jede Schicht als Scheibe der Höhe `layer.height`: Deckfläche und Boden aus `face.tessellate`, Seitenwände
  entlang der Randkanten (kein OCC-`extrude`).
- Farben: Wand grau, sparse hellblau, solid/top lila, Brücke blau, Überhang rot.
- Jeder Bereich bleibt ein eigenes benanntes Node (Klicken über `FDMRegions`), neu auch `wall`.

### Schicht-Skizzen
Eigene Bereiche je Schicht im normalen Sketcher zeichnen, z. B. eine eigene Brückenfläche oder die Umwandlung
eines Bereichs in einen anderen.

- Ein `Sketcher::SketchObject` je bearbeiteter Schicht und Art, nur bei Bedarf angelegt, Placement auf
  Schichthöhe, geöffnet mit `setEdit`. Ablage unter der Druckplatte in einem Ordner „Schicht-Skizzen“, gespeichert mit der FCStd.
- Im Sketch nur die eigenen Profile. Die berechneten Bereiche bleiben die Coin-Ansicht darunter.
- Modellkontur als Hilfsgeometrie ohne Bedingungen zum Fangen.
- Zurückwandeln: `sketch.Shape` (Hilfsgeometrie ist nicht enthalten) → Path.Area-Flächen → Bereich der Art
  plus Profil, alle anderen Bereiche minus Profil, alles auf die Schichtfläche zugeschnitten.
- Gültigkeit „von Schicht / bis Schicht“, damit eine Fläche für viele gleiche Schichten nur einmal gezeichnet wird.
- Eine Änderung am Sketch verwirft die Ergebnisse ab `edit` (`FDMPipeline._ModelObserver`).

#### Neu slicen nach einer Skizzen-Änderung
Eine geänderte Skizze macht die Folgeschichten ungültig, sie müssen neu gesliced werden:
- Die Schichten der Skizze (von–bis) ab Stufe `edit`: Bereiche, Wände, Infill, Wege.
- Die Schichten **darunter** ab `support`, wenn sich Überhang oder Brücke ändert: Stütze wächst von oben nach unten.
- G-Code der ganzen Platte, weil er ein Text für alle Schichten ist.
- Wiederverwendete Schichten (`Layer.same`, `path_infill`): Eine Schicht mit Skizze darf nicht mehr kopiert
  werden, und Schichten, die sie als Quelle nutzen, müssen neu rechnen.
- Heute verwirft der Zwischenspeicher immer **alle** Schichten ab einer Stufe. Nur die betroffenen Schichten
  neu zu rechnen, braucht Ungültig-Markierungen je Schicht in `FDMPipeline` (eigener Schritt, spart Zeit beim Bearbeiten).
- Im Auto-Modus wird danach sofort neu gerechnet, im manuellen Modus erst mit Slicen / Nächste Stufe.

### Messungen (FreeCADCmd 26.3, ohne Oberfläche)
Kontur aus Linien, jede Ecke mit Coincident-Bedingung:

| Linien | Aufbauen + lösen | Punkt ziehen |
|---|---|---|
| 100 | 0,15 s | 0,16 s |
| 600 | 0,49 s | 0,48 s |
| 3000 | 37,5 s | 35,1 s |

Kontur als Hilfslinien ohne Bedingungen, dazu ein eigenes Rechteck (4 Linien, 4 Bedingungen):

| Hilfslinien | Anlegen | Rechteck hinzufügen | Ecke ziehen |
|---|---|---|---|
| 600 | 0,02 s | 0,15 s | 0,15 s |
| 1500 | 0,05 s | 0,86 s | 0,85 s |
| 3000 | 0,10 s | 3,2 s | 3,2 s |

Folgerung: Hilfslinien rechnet der Solver mit (etwa quadratisch). Eine Benchy-Schicht hat bis zu 600 Konturpunkte,
das bleibt flüssig. Wandschleifen und berechnete Bereiche gehören nicht in den Sketch.

### Möglich / nicht möglich
Möglich:
- Sketch je Schicht und Art mit eigenen Profilen, berechnete Bereiche als Hintergrund.
- Fangen an der Modellkontur (bis ca. 600 Punkte flüssig).
- Speichern im Dokument, Gültigkeit über mehrere Schichten.

Nicht oder nur eingeschränkt möglich:
- Berechnete Bereiche direkt als Sketcher-Geometrie bearbeiten: zu langsam (siehe Messung).
- Art pro Profil: Der Sketcher kennt nur normal/Hilfslinie. Entweder ein Sketch je Art oder die Art im Panel zuweisen.
- Modell geändert oder verschoben: Skizzen haben feste Koordinaten. Relativ zur Link-Platzierung gespeichert,
  wandern sie mit einer Verschiebung mit, nicht mit einer Formänderung.
- Schichthöhe geändert: Skizzen über ihre Höhe z der nächsten Schicht zuordnen (robust, nicht exakt).
- Eigene Brücke braucht einen Druckwinkel (Panel oder Richtungslinie im Sketch).
- Viele Schichten gleichzeitig bearbeiten: nur über „von–bis“, nicht frei.

### Risiken
- Am Wandbereich zugeschnittene Wandschleifen werden zu offenen Stücken. G-Code und Naht-Logik
  (`FDMGcode.order_group`, `_seam_index`) gehen heute von geschlossenen Schleifen aus.
- Die Leistungsarbeit in einer anderen Sitzung ändert ebenfalls `make_walls`; abstimmen.
- Nicht geprüft: Sketcher-Bearbeitungsmodus über der eigenen Coin-Ansicht und das Fangen an Hilfslinien in der Oberfläche.

### Reihenfolge
1. Stufe `pattern` mit Wandbereich, neue Stufenfolge, Scheiben-Ansicht.
2. Wände aus dem Wandbereich (offene Schleifen in G-Code und Naht).
3. Schicht-Skizzen (Anlegen, Bearbeiten, Zurückwandeln, von–bis).

### Offene Fragen
- Ein Sketch je Art oder Art im Panel zuweisen?
- Skizzen relativ zum Modell oder zur Platte speichern?
- Wie wird eine Wandänderung bedient (Wandanzahl je Bereich oder nur „Wand / keine Wand“)?
