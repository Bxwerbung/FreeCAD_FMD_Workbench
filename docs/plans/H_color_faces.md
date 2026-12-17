# Plan H: Einzelne Flächen einfärben

Status: Schritte 1 und 2 umgesetzt, 3 offen. Stand 2026-12-17. Baut auf Plan G auf (`G_nozzle_per_body.md`).

## Umgesetzt
- **Schritt 1:** `FDMJob.set_face_nozzle` / `face_nozzles` / `nozzles_used`, `FDMSlicer.face_body`, `_face_bodies`,
  `_face_region`. Tests in `tests/test_faces.py`. Abweichend vom Plan:
  - Farbstreifen unter 0,5 mm (`FACE_MIN`) bleiben beim Modell. Sonst würden sie abgezogen, aber nicht gedruckt, und es
    bliebe ein Hohlraum. Flächen derselben Düse werden vorher verbunden. Bleibt von einer Fläche nichts übrig, kommt eine
    Meldung.
  - Die Vorgabe für `FaceDepth` ist fest 0,92 mm (zwei Bahnen von 0,46 mm) und folgt nicht der Linienbreite.
- **Schritt 2:** Befehl `FDM_ColorFace` (`FDMGui.pick_faces`, `_face_picked`), Klick über `FDMSelection.on_pick`, Anzeige
  in `FDMPlate._color_faces`. Test mit echten Mausereignissen in `tests/test_color_faces.py` (braucht die Oberfläche).
  - In einer Baugruppe (`App::Part`) enthält `face` den Pfad zum Einzelteil (`Teil.Face6`).
  - Die Flächenfarben am Link gehören ganz der Werkbank: Von Hand am Link gesetzte gehen beim Einfärben verloren.
    Am Original bleibt alles, wie es ist.
- **Fehler aus Plan G behoben:** Bei überlappenden Körpern mit Kanten genau aufeinander blieb in einzelnen Schichten die
  Fläche doppelt, sie wäre zweimal gedruckt worden (`_boxes_meet`, `CUT_OVER`).

## Ziel
Fläche am Modell anklicken, Düse wählen, fertig. Die Fläche wird bis zu einer einstellbaren Tiefe mit dieser Düse
gedruckt, der Rest des Körpers mit seiner eigenen.

Nicht in diesem Plan:
- Teile einer Fläche bemalen (Pinsel). Für Schrift oder Logos bleibt der Weg über einen eigenen Körper.
- Netze (STL, 3MF). Sie haben keine Flächen, nur Dreiecke. Ausweg: in der Part-Werkbank in einen Körper umwandeln.

## Grundidee
Die Farbe ist eine **Eigenschaft am Modell-Link**. Der dünne Farbkörper entsteht erst beim Slicen und taucht im
Dokument nicht auf.

Verworfen: ein Befehl, der den dünnen Körper als eigenes Objekt auf die Platte legt. Er müsste beim Verschieben und
Drehen mitwandern, Auto-Drop würde ihn auf die Platte fallen lassen, und er müsste im Ordner „Modelle“ immer hinter
seinem Modell stehen.

Der Slicer kann den Rest schon: Wo sich zwei Körper überlappen, bekommt der spätere die Fläche
(`FDMSlicer._layer_of_parts`). Wände, Infill, Düsenwechsel, Turm und die Ansicht nach Düsenfarbe folgen daraus.

## Daten
Am Link, angelegt wie `Nozzle`:
- `FaceNozzles` (JSON, versteckt): Liste aus `{"face": "Face6", "nozzle": 2, "point": [x, y, z]}`. Der Punkt liegt auf
  der Fläche, in Koordinaten des Modells ohne Platzierung.
- `FaceDepth` (Länge): Tiefe für alle Flächen dieses Modells, im Eigenschaften-Editor änderbar. Vorgabe ist
  0,92 mm.

**Geändertes Original:** FreeCAD nummeriert Flächen dann oft neu, aus `Face6` wird `Face8`. Deshalb der Punkt: Liegt er
nicht mehr auf der genannten Fläche, gilt die Fläche, auf der er jetzt liegt. Gibt es keine, wird die Einfärbung
nicht gedruckt und es kommt eine Warnung. Sie darf nie still auf eine falsche Fläche springen.

## Schritte

### 1. Slicer
- `FDMSlicer.face_body(face, depth)`: Die Fläche in Dreiecke zerlegen, jeden Punkt entlang seiner Normalen
  um `depth` nach innen und um 0,1 mm nach außen schieben, am Rand schließen. Ergebnis ist ein geschlossenes Netz wie bei
  den Modellen. Die 0,1 mm außen verhindern schmale Reste der Grundfarbe an der Oberfläche.
- `slice_plate`: Die Farbkörper kommen direkt hinter ihr Modell in die Liste. In jeder Schicht werden sie auf die
  Fläche ihres Modells beschnitten. So ragt nichts heraus, auch die 0,1 mm nicht.
- Flächen mit derselben Düse wie ihr Modell überspringen.
- Die Höhe der Platte kommt weiter nur aus den Modellen, sonst entstünde oben eine leere Schicht.
- `FDMJob.nozzles_used(link)` liefert die Düse des Modells und die seiner Flächen. `_nozzle_problem`, `_bed_warning` und
  `slice_plate` fragen heute nur nach der Düse des Modells und müssen umgestellt werden.

Fertig, wenn bei einem Würfel mit eingefärbter Deckfläche nur die obersten Schichten Düse 2 benutzen, bei einer
eingefärbten Seitenfläche jede Schicht einen Streifen der richtigen Breite hat und der G-Code ohne eingefärbte Flächen
bleibt wie vorher.

### 2. Bedienung und Anzeige
- Befehl „Fläche einfärben“ (Toolbar, Menü) als Schalter, weil ein Klick in dieser Werkbank sonst immer das ganze
  Modell wählt (`FDMSelection`). Solange er an ist, bleibt die angeklickte Fläche gewählt und am Mauszeiger öffnet sich
  das Düsenmenü aus Plan G, ergänzt um „Wie das Modell“ zum Zurücknehmen. Esc oder ein zweiter Klick auf den Befehl
  beendet ihn.
- Klick auf ein Netz: Hinweis, dass es keine Flächen hat.
- Der Befehl gilt nur in der Modell-Ansicht.
- Anzeige mit `link.ViewObject.setElementColors` in `FDMPlate.color_models`. Beim Verlassen der Werkbank kommen die
  alten Farben zurück, wie beim Modell selbst.

Fertig, wenn Einfärben, Zurücknehmen, Verschieben, Speichern und erneutes Öffnen in der Oberfläche stimmen.

### 3. Geändertes Original
- Suche über den gespeicherten Punkt und Warnung, wie unter „Daten“ beschrieben.

Fertig, wenn nach einer neuen Bohrung im Original dieselbe Fläche farbig bleibt und nach dem Löschen der Fläche die
Warnung kommt.

Reihenfolge 1 → 2 → 3. Vor Schritt 3 sollte der Befehl nicht ernsthaft benutzt werden, weil die Farbe nach einer
Änderung am Modell falsch sitzen kann.

## Vorab geprüft (FreeCAD 26.3)
- **Farbkörper:** An Zylinder, Kugel, Würfel mit Bohrung und rundum verrundetem Würfel (Radius 2 mm) ergab jede Fläche
  ein geschlossenes Netz. An Kugel und Zylinder stimmt die Schnittfläche mit der Rechnung überein (38,1 statt 38,2 mm²).
- **Nicht geeignet** ist `makeOffsetShape` von FreeCAD: Es scheitert an Kugelflächen, also an jeder verrundeten Ecke.
- **Anzeige:** `setElementColors` am Link wirkt auch über der Düsenfarbe des Modells.

## Grenzen und Risiken
- **Senkrechte Flächen kosten viele Wechsel.** Eine eingefärbte Seitenfläche braucht in jeder ihrer Schichten die zweite Düse,
  also Wechsel, Zeit und Turm über die ganze Höhe. Deck- und Bodenflächen brauchen nur wenige Schichten.
- **Kanten:** Die Farbe ist an der Nachbarfläche als Streifen in Breite der Tiefe zu sehen.
- **Oben und unten rundet die Tiefe auf ganze Schichten.** 0,92 mm sind bei 0,2 mm Schichthöhe 5 Schichten. Bei hellem
  Filament auf dunklem kann das durchscheinen, dann `FaceDepth` erhöhen.
- **Zu schmal:** Ist der Streifen breiter als 0,5 mm, aber schmaler als eine Bahn (große Düse), greift die vorhandene
  Warnung (`_warn_thin`).
- **Enge Innenrundungen:** Außen trägt die Fläche 0,1 mm auf. Bei Radien unter 0,1 mm überschneidet sich das Netz.
  Dünne Wände unter der Tiefe werden ganz durchgefärbt.
- **Rechenzeit:** Jeder Farbkörper wird einzeln geschnitten. Bei vielen Flächen messen.
