# Offene Punkte

Stand 2026-12-17. Was fertig ist, steht in der Git-Historie. Hier steht nur, was noch fehlt oder bewusst
liegen geblieben ist, mit dem Grund dafür.

## Plan F (`docs/plans/F_pattern_first_layer_sketches.md`)

Schritt 1 ist fertig und in der Oberfläche angesehen:
- neue Stufenfolge `layers → pattern → edit → walls → …`
- graues Wandband
- Wandanzahl je Insel
- Scheiben-Ansicht

Commits: c3bd994, d4ff56f, 3b859df, 7823389, 6ad0223.

Offen:
1. **Schritt 2: Wände aus dem Wandbereich.**
   - Heute gilt eine Wandanzahl immer für eine ganze Insel, damit die Schleifen geschlossen bleiben.
   - Teile eines Bandes (z. B. nur eine Seite ohne Wand) erzeugen offene Wandstücke.
   - Dafür müssen `FDMGcode.order_group` und `_seam_index` offene Stücke können; heute erwarten sie geschlossene Schleifen.
2. **Schritt 3: Schicht-Skizzen.** Sketcher je Schicht und Art anlegen, bearbeiten und zurückwandeln, gültig „von–bis“; siehe Plan.
3. **Wandanzahl über mehrere Schichten.**
   - Heute gilt sie nur für die angeklickte Schicht, wie alle Bereichsänderungen.
   - Geplant war „von–bis“ zusammen mit den Skizzen.
4. **Offene Fragen aus dem Plan:**
   - Ein Sketch je Art, oder die Art im Panel zuweisen?
   - Skizzen relativ zum Modell oder zur Platte speichern?

## Bool-Ansicht

1. **Erster Aufbau langsamer als vor Plan F.** Benchy: ~18 s statt ~7 s; nach einer Bereichsänderung nur 0,05 s.
   - Der Rest steckt in der Inselfläche (`region(wires)`, ~6,6 s) und deren Dreiecken (`tessellate`, ~8,7 s).
   - Idee: das Band direkt aus den Konturpunkten (`layer.rings`) als Streifen nach innen zeichnen (numpy, ohne OCC). Die Inselfläche bräuchte man dann nur noch beim Anklicken.
   - Risiko: An dünnen Stellen ragt ein Streifen fester Breite über das Modell hinaus. Die Breite müsste je Punkt begrenzt werden.
2. **„Leer“-Bereiche zeigen grau.** Unter den Infill-Scheiben liegt die dünnere Inselscheibe (`FDMPlate.WALL_INSET`), sie scheint dort durch. Erledigt sich mit Punkt 1, wenn nur noch das Band gezeichnet wird.
3. **Fehlende Dreiecke.** `FDMPlate._faces_node` verwirft Dreiecke, die die Ebene der Fläche verlassen. Grund ist ein OCC-Fehler: ein Streuknoten bei (0, 0, 0), Testfall `tests/data/tessellate_origin_face.brep`. An dieser Stelle fehlt dann ein kleines Dreieck in der Anzeige.

## Geschwindigkeit (Analyse vom 2026-12-17, Punkte 1–7)

Punkte 1–5 und 7 sind eingebaut.

1. **Punkt 6, G-Code-Ausgabe mit numpy: bewusst übersprungen.**
   - `make_gcode` braucht beim Benchy nur ~1,5 s, davon 0,6 s in FreeCADs `discretize`.
   - numpy spart realistisch 0,3–0,5 s, weil die Punkte als einzelne FreeCAD-Vektoren kommen.
   - Erst angehen, wenn die G-Code-Stufe spürbar wird.
2. **Voxel-Vorfilter im exakten Modus (Punkt 5): bringt nur ~10 %.**
   - Bekannte Grenze: Das Konturraster tastet in halben Zellen ab. Ein Nachbarumriss, der eine Zellecke um < 0,05 mm anschneidet, kann übersehen werden.
   - Das liegt unter `SAME_CONTOUR`. Falls es stört, die Abtastung verfeinern oder den Filter wieder entfernen.
3. **Zeiten sind Richtwerte.** Auf dem Snapdragon schwanken Läufe um bis zu 40 %. Vergleiche immer abwechselnd alt/neu messen oder Aufrufe im Profil zählen.

## Sonstiges

- `tests/data/tessellate_origin_face.brep` ist eine Textdatei. Git meldet LF → CRLF. Falls sie nach einem Checkout nicht mehr lesbar ist, eine `.gitattributes` mit `*.brep -text` anlegen.
- `FDM_jsons/printer.json` und `filaments.json` werden auch von der Oberfläche geschrieben (Einstellungsfenster). Vor einem Commit prüfen, ob die Änderungen gewollt sind.
