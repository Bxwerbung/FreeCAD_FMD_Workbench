# D – Feinere Stufen

### Kontext
Der manuelle Modus soll später in kleineren Schritten slicen können.

### Schritte
1. `STAGES` in `FDMPipeline.py` erweitern: `cut` → `analyse` (Octree) → `walls` → `infill` → `support` → `extras` (Skirt/Brim/Ironing) → `gcode`. Jede Stufe ist eine Funktion, die die Layer der vorigen Stufe übernimmt und ergänzt.
2. Die Ansicht-Combo bekommt für Zwischenstufen keine eigenen Einträge. Die Sliced-Ansicht zeigt einfach alles bis zur letzten gerechneten Stufe.
3. Im manuellen Modus kommt neben „Slice“ ein „Nächste Stufe“ dazu, und die Statuszeile zeigt die aktuelle Stufe.
4. `invalidate(plate, from_stage)` verwirft nur die Stufen ab der geänderten. Welche Prozess-Einstellung welche Stufe betrifft, steht in einer Tabelle (z. B. `wall_loops` → `walls`).
5. Tests: Eine geänderte Infill-Dichte rechnet `cut`/`walls` nicht neu.

## Gemeinsame Regeln für jeden Unteragenten (in jede Datei kopieren):
- Code-Kommentare und Commits auf Englisch, jeder Schritt ein eigener Commit (Endzeile `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`).
- Tests als Dateien in `tests/`, Start mit `"C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe" tests\<datei>.py`.
- Bestehende Helfer nutzen: `FDMJob.get_job/target_plate`, `FDMGui.active_plate/_slice_settings`, `FDMi18n.tr` + `FDM_jsons/lang/`, `FDMOctree.analyse/mask_to_region`, `FDMGcode.wire_points`.
- Am Ende `docs/slicer_pipeline.md` (Status) und `CLAUDE.md` (Dateiliste) nachziehen.
