# C – Wege in der Sliced-Ansicht anpassen

### Kontext
Die Wege sollen in der Sliced-Ansicht nachträglich änderbar sein, bevor G-Code entsteht.

### Schritte
1. **Auswahl eines Weges**: wie in B, nur auf den Röhren-Mesh-Knoten. Gruppiert wird je (Layer, Weg-Index).
1b. **Wegteile statt Punkte markieren**: Ein Weg ist ein `Part.Wire`. Seine Kanten wissen, ob sie eine Gerade (`Part.Line`/`LineSegment`, auch schräge) oder ein Bogen in der Ebene (`Part.Circle`/`ArcOfCircle` aus den Area-Offsets) sind. Diese Kanten werden als Wegteile genutzt, nicht die vielen Punkte aus `discretize`.
   - Neue Hilfsfunktion `path_parts(wire)` (in `FDMPlate.py` oder `FDMGcode.py` neben `wire_points`) liefert `[(kind "line"|"arc", start, end, edge)]`. Direkt aufeinanderfolgende, gleich gerichtete Geraden werden zu einem Teil zusammengefasst.
   - Beim Röhren-Mesh (A Schritt 4) merkt sich jedes Mesh-Dreieck seinen Wegteil-Index. Ein Klick ergibt so den genauen Wegteil.
   - Markierung: **Gerade/Schräge** → nur Start- und Endpunkt als zwei kleine Kugeln (`SoSphere`), die Linie selbst bleibt unmarkiert. **Bogen** → nur genau dieser Bogen wird hervorgehoben (helle Röhre über `edge.discretize`), dazu Start- und Endpunkt. Andere Teile desselben Weges werden nicht markiert.
   - Das Panel zeigt für den Wegteil Typ (Gerade/Bogen), Länge und bei Bögen Radius und Mittelpunkt.
   - Test: Ein Rechteck mit abgerundeten Ecken (Offset) ergibt 4 Geraden + 4 Bögen. Eine schräge Gerade zählt als ein Teil. Zwei kollineare Kanten werden zu einem Teil.
2. **Panel** mit Layer, Typ, Länge, Geschwindigkeit und Fluss. Editierbar:
   - Typ (bestimmt Geschwindigkeit und Farbe),
   - Fluss-Faktor und Geschwindigkeit,
   - Weg löschen,
   - Startpunkt/Naht auf den angeklickten Punkt setzen.
3. **Speichern**: `path_edits` als Property der Platte. `make_gcode` wendet die Edits an. Danach `invalidate(from_stage="gcode")`.
4. shortcut: Punkte verschieben nicht im ersten Wurf. Später als Ziehgriffe (`SoDragger`).
5. Tests: Ein gelöschter Weg fehlt im G-Code, ein geänderter Fluss ändert die E-Werte.

## Gemeinsame Regeln für jeden Unteragenten (in jede Datei kopieren):
- Code-Kommentare und Commits auf Englisch, jeder Schritt ein eigener Commit (Endzeile `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`).
- Tests als Dateien in `tests/`, Start mit `"C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe" tests\<datei>.py`.
- Bestehende Helfer nutzen: `FDMJob.get_job/target_plate`, `FDMGui.active_plate/_slice_settings`, `FDMi18n.tr` + `FDM_jsons/lang/`, `FDMOctree.analyse/mask_to_region`, `FDMGcode.wire_points`.
- Am Ende `docs/slicer_pipeline.md` (Status) und `CLAUDE.md` (Dateiliste) nachziehen.
