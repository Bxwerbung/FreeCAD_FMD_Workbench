# A – Ansichten + Auto/Manuell-Modus (Hauptänderung)

### Kontext
`FDM_Slice`/`FDM_ExportGcode` rechnen immer die ganze Pipeline (`FDMSlicer.slice_process`). `FDMPlate.show_layers` legt alle Wege als eine orange Linie über die Modelle, also eine Mischansicht. Ziel: Die Pipeline wird in Stufen geteilt, jede Stufe hat eine eigene Ansicht, und im manuellen Modus wird Stufe für Stufe gerechnet.

### Stufen und Ansichten
| Stufe | Inhalt | Ansicht |
|---|---|---|
| – | – | Modell (nur die Modelle) |
| `cut` | `slice_plate`, `split_infill`, `find_overhangs` (Umrisse, Voxel/Layer, Überhang, Brücke) | Boolisch-Pattern |
| `paths` | Wände, Füllung, Stützen, Skirt/Brim, Ironing | Sliced |
| `gcode` | `FDMGcode.make_gcode` | G-Code-Vorschau |

Hinweis: `make_walls` muss vor `split_infill` laufen (das braucht `layer.inner`). Beim Aufteilen prüfen und notfalls die Wände in `cut` lassen, aber erst in der Sliced-Ansicht zeigen.

### Schritte
1. **Stufen trennen** (`FDMSlicer.py`): `cut_stage(plate, process)` und `path_stage(layers, process)` anlegen. `slice_process` = beide nacheinander, damit es weiter so funktioniert wie heute. Test in `tests/test_slicer.py`: gleiche Anzahl Layer und Wege wie vorher.
2. **Zwischenspeicher** (neu `FDMPipeline.py`): `STAGES = ["cut", "paths", "gcode"]`, `results[plate.Name][stage]`, dazu `run(plate, upto)`, `next_stage(plate)` und `invalidate(plate)`. `invalidate` wird ausgelöst bei Änderung an der Platte (`FDMPlateViewProvider.updateData`), an den Modellen und an der Panel-Auswahl. shortcut: Ergebnisse nur im RAM, nach dem Neuöffnen wird neu gerechnet. Test `tests/test_pipeline.py`: rechnet nur bis `upto`, kein zweites Rechnen, `invalidate` leert den Speicher.
3. **`;TYPE:<kind>` im G-Code** (`FDMGcode.make_gcode`) vor jeder Weggruppe. Test in `tests/test_gcode.py`.
4. **Röhren-Mesh** (neu in `FDMPlate.py`): `tube_mesh(points, width, height)` baut je Segment einen flachen Achteck-/Ovalquerschnitt (Breite = Linienbreite, Höhe = Layerhöhe) als `SoIndexedFaceSet`. So sieht es aus wie die Vorschau in einem Slicer. Farben kommen aus `KIND_COLORS` (Außenwand, Innenwand, Füllung, Massiv oben/unten, Brücke, Stütze, Skirt/Brim, Ironing, Fahrweg). Pro Farbe ein Mesh-Knoten, damit es schnell bleibt. Test: Anzahl Punkte/Flächen für eine einfache Linie.
5. **Ansichten** (`FDMPlate.py`): `show_layers` wird durch `show_view(name, result)` mit einem `SoSwitch` ersetzt.
   - model: Switch aus, Links sichtbar.
   - cut: Layer-Umrisse als Linien, Bereiche als gefüllte Flächen (Überhang rot, Brücke blau, massiv/sparse). Modelle halbtransparent.
   - sliced: Röhren-Mesh aus `walls`/`paths`/`pre` nach Typ gefärbt. Modelle ausgeblendet.
   - gcode: G-Code einlesen, Extrusionen nach `;TYPE` gefärbt (Röhren-Mesh aus Schritt 4), Fahrwege als dünne graue Linien. Optional ein Layer-Schieberegler, später.
   - Modelle werden über `ViewObject.Visibility`/`Transparency` der Links ein- und ausgeblendet. Beim Wechsel zurück stellt der Code den alten Zustand wieder her.
6. **Werkzeugleiste** (`InitGui.py` und `FDMGui.py`): In `Activated()` kommen zwei `QComboBox` in die Toolbar „FDM“, in `Deactivated()` werden sie wieder entfernt.
   - Ansicht: Modell | Boolisch-Pattern | Sliced | G-Code-Vorschau
   - Modus: Auto | Manuell
   - Beide Werte werden in `ParamGet("User parameter:BaseApp/Preferences/Mod/FDM")` gespeichert, die Texte laufen über `tr`.
7. **Verhalten**:
   - Auto: Slice = `invalidate` + `run("gcode")` und wechselt zur G-Code-Vorschau. Ein Ansichtswechsel zeigt sofort das passende Ergebnis.
   - Manuell: Slice rechnet `next_stage` und wechselt zu deren Ansicht. Ist eine Stufe noch nicht gerechnet, bleibt die Ansicht leer und die Konsole meldet „erst slicen“.
   - Export nutzt `run("gcode")` und damit die schon gerechneten Stufen.

### Prüfung
Tests `test_slicer`, `test_pipeline` und `test_gcode`. Von Hand: Manuell mit 3× Slice ergibt cut → sliced → gcode. Auto mit 1× Slice zeigt die G-Code-Vorschau. Werkbank wechseln: die Combos verschwinden.

## Gemeinsame Regeln für jeden Unteragenten (in jede Datei kopieren):
- Code-Kommentare und Commits auf Englisch, jeder Schritt ein eigener Commit (Endzeile `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`).
- Tests als Dateien in `tests/`, Start mit `"C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe" tests\<datei>.py`.
- Bestehende Helfer nutzen: `FDMJob.get_job/target_plate`, `FDMGui.active_plate/_slice_settings`, `FDMi18n.tr` + `FDM_jsons/lang/`, `FDMOctree.analyse/mask_to_region`, `FDMGcode.wire_points`.
- Am Ende `docs/slicer_pipeline.md` (Status) und `CLAUDE.md` (Dateiliste) nachziehen.
