# E – Layer-Doppelschieber + Düsen-Simulation

### Kontext
In der Boolisch- und der Sliced-Ansicht (ebenso in der G-Code-Vorschau) soll wie in einem Slicer ein Doppelschieber den sichtbaren Layer-Bereich festlegen: Layer unter „von“ und über „bis“ werden ausgeblendet. In der Sliced-Ansicht kommt ein zweiter, einseitiger Schieber dazu. Er fährt den Weg des obersten sichtbaren Layers ab und zeigt an der aktuellen Stelle ein einfaches Düsenmodell.

### Schritte
1. **Szenengraph je Layer** (`FDMPlate.show_view`): Statt eines großen Knotens bekommt jede Ansicht pro Layer einen `SoSwitch` (Liste `_layer_switches`). Die Röhren-Meshes je Farbe werden also pro Layer gebaut. `set_layer_range(lo, hi)` schaltet nur `whichChild` um, es wird nichts neu gebaut.
2. **Doppelschieber-Widget** (neu `FDMSliders.py`): Qt hat keinen Doppelschieber. Daher ein kleines eigenes `QWidget` mit zwei Griffen in `paintEvent`/`mousePressEvent`/`mouseMoveEvent`, senkrecht, mit Labels für Layernummer und Z-Höhe. Eingehängt wird es als Overlay rechts an der 3D-Ansicht (`Gui.getMainWindow().findChild(QMdiArea)` → aktives Unterfenster, Widget als Kind, Position bei `resizeEvent` nachführen). Signal `rangeChanged(lo, hi)` → `FDMPlate.set_layer_range`. Bedienung auch mit den Pfeiltasten (Hoch/Runter bewegt den oberen Griff).
3. **Sichtbarkeit je Ansicht**: Die Ansichtsumschaltung aus A zeigt den Schieber bei cut, sliced und gcode, bei model nicht. Der Bereich wird beim Wechsel auf alle Layer zurückgesetzt, außer die Layerzahl bleibt gleich.
4. **Weg-Schieber** (nur Sliced-Ansicht): ein waagrechter `QSlider` unten in der 3D-Ansicht, 0…Gesamtlänge der Wege im oberen Layer `hi`, in der Druckreihenfolge (`FDMGcode.layer_groups` + `order_group`, damit die Reihenfolge dem G-Code entspricht). Der Layer `hi` wird nur bis zu dieser Weglänge gezeichnet: Die Teilröhre wird für den angebrochenen Weg neu gebaut, die übrigen Wege dieses Layers als ganze Knoten ein- oder ausgeblendet.
4b. Der Weg-Schieber nutzt `path_parts` aus C (Schritt 1b), wenn es schon da ist. Die Düse fährt Bögen auf dem echten Kreis ab (`edge.valueAt`) statt auf Sehnen.
5. **Düsenmodell**: ein `SoSeparator` mit `SoTranslation` + `SoCone` (Spitze unten) + `SoCylinder` (Heizblock), grau und halbtransparent. Die Spitze sitzt auf dem aktuellen Wegpunkt (x, y, z des Layers). `set_nozzle(point)` verschiebt nur die Translation. shortcut: reine Form ohne echte Maße, später Maße aus `printer.json`.
6. **Optional Abspielen**: Knopf ▶ neben dem Weg-Schieber, ein `QTimer` schiebt weiter. Am Layerende geht es mit `hi + 1` weiter.
7. Tests (`tests/test_sliders.py`, ohne GUI-Klicks):
   - `point_at(paths, length)` liefert richtige Punkte auf einer bekannten Strecke (Ecke, Wegwechsel, Ende),
   - `set_layer_range` setzt die richtige Anzahl Switches sichtbar,
   - die Reihenfolge der Wege entspricht der G-Code-Reihenfolge für eine Testplatte.

### Prüfung von Hand
Boolisch-Ansicht: Mit dem oberen Griff runterziehen blendet die oberen Layer aus, mit dem unteren hochziehen die unteren. Sliced-Ansicht: Der Weg-Schieber lässt den obersten Layer wachsen, und die Düse folgt dem Wegende.

## Gemeinsame Regeln für jeden Unteragenten (in jede Datei kopieren):
- Code-Kommentare und Commits auf Englisch, jeder Schritt ein eigener Commit (Endzeile `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`).
- Tests als Dateien in `tests/`, Start mit `"C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe" tests\<datei>.py`.
- Bestehende Helfer nutzen: `FDMJob.get_job/target_plate`, `FDMGui.active_plate/_slice_settings`, `FDMi18n.tr` + `FDM_jsons/lang/`, `FDMOctree.analyse/mask_to_region`, `FDMGcode.wire_points`.
- Am Ende `docs/slicer_pipeline.md` (Status) und `CLAUDE.md` (Dateiliste) nachziehen.
