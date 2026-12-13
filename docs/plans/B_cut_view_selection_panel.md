# B – Boolisch-Ansicht: Bereiche auswählen + Seitenpanel

### Kontext
In der Boolisch-Pattern-Ansicht sollen einzelne Bereiche (Überhang, Brücke, Massiv, Sparse, Stütze) anklickbar sein. Ein Seitenpanel zeigt deren Bestimmung an und macht sie editierbar.

### Schritte
1. **Bereiche als Objekte**: In `cut_stage` bekommt jeder Bereich je Layer einen Datensatz `Region(layer_index, kind, face, settings)`, gespeichert in `layer.regions`. Beim Zeichnen bekommt jeder Bereich einen eigenen `SoSeparator` mit Namen `region_<i>`.
2. **Auswahl**: Ein `SoEventCallback` (Mausklick) bzw. `view.getObjectInfo` und `SoRayPickAction` findet den Knoten zum Klick. Der Bereich wird hervorgehoben (Farbe heller). Vorbild für die Klicklogik ist die vorhandene Auswahl in `FDMSelection.py`.
3. **Seitenpanel** (neu, Muster wie `FDMPanel.py`): zeigt Layer, Typ und Fläche des Bereichs. Editierbar sind:
   - der Typ (z. B. Überhang → keine Stütze, Sparse → Massiv),
   - die Infill-Dichte/das Muster für diesen Bereich,
   - der Brückenwinkel.
4. **Überschreibungen speichern**: Die Änderungen werden als Liste `overrides` je Platte abgelegt, als Property am Plate-Objekt (JSON-String). So bleiben sie im Dokument erhalten. Der Schlüssel ist (Layer, Bereichsmittelpunkt). shortcut: Wenn sich die Geometrie ändert, greift eine Überschreibung nur noch, wenn ihr Punkt in einem neuen Bereich liegt.
5. **Anwenden**: `path_stage` liest die `overrides` und richtet sich danach. Danach `FDMPipeline.invalidate(plate, from_stage="paths")`, `cut` bleibt also erhalten.
6. Tests: Eine Überschreibung „Sparse → Massiv“ ergibt eine Massivfüllung in diesem Layer. Die Überschreibung überlebt Speichern und Laden des Dokuments.

## Gemeinsame Regeln für jeden Unteragenten (in jede Datei kopieren):
- Code-Kommentare und Commits auf Englisch, jeder Schritt ein eigener Commit (Endzeile `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`).
- Tests als Dateien in `tests/`, Start mit `"C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe" tests\<datei>.py`.
- Bestehende Helfer nutzen: `FDMJob.get_job/target_plate`, `FDMGui.active_plate/_slice_settings`, `FDMi18n.tr` + `FDM_jsons/lang/`, `FDMOctree.analyse/mask_to_region`, `FDMGcode.wire_points`.
- Am Ende `docs/slicer_pipeline.md` (Status) und `CLAUDE.md` (Dateiliste) nachziehen.
