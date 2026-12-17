# MeineWerkbank – Projektnotizen

## Arbeitsweise mit Florentin
- Antworten auf Deutsch.
- Kein Code schreiben, solange Florentin nicht ausdrücklich darum bittet. Erst erklären, dann auf Wunsch programmieren.
- Tests als Code-Dateien anlegen, nicht über die FreeCAD-Konsole.

## Projekt
- Eigene FreeCAD-Werkbank "Meine Werkbank" (Mod-Ordner im FreeCAD-Benutzerverzeichnis).
- `InitGui.py`: Werkbank-Registrierung (Klasse `FDM`, Anzeigename "FDM"), `Activated()` / `Deactivated()` sind die Stellen für Ein- und Ausblenden von Oberflächen.
- `FDMGui.py`: Befehle (z. B. `MeineWerkbank_Hallo`).
- `FDMPlate.py`: Raster der Druckplatte als reine Grafik in der 3D-Ansicht, Maße vom im Panel gewählten Drucker; Stufen-Ansichten (`show_view`: Modell, Boolisch-Pattern, Sliced, G-Code) mit Röhren-Mesh (`tube_mesh`). Ansicht als Ankerpunkt-Leiste (Model - Bool - sliced - export, hellblau = gerechnet für die aktive Platte), Modus Auto/Manuell und Farbe Wegart/Düse (`shown_colors`) als Combo, Slicen / Nächste Stufe rechtsbündig, immer auf die aktive Platte (`FDMGui`).
- `FDMJob.py`: Job-Struktur im Dokument: FDM Job -> Druckplatten -> Ordner "Modelle" -> `App::Link` auf die Originale (Originale bleiben unabhängig, Änderungen kommen über den Link an).
- `FDMPaths.py`: Sliced-Ansicht: Weg anklicken (Layer über Höhe, nächster Weg, Wegteil Gerade/Bogen aus `FDMGcode.path_parts`), Markierung nur Start/Ende bzw. der Bogen; Panel ändert Typ/Geschwindigkeit/Fluss/Naht oder löscht; gespeichert als `PathEdits` an der Platte, angewendet in `make_gcode`.
- `FDMRegions.py`: Boolisch-Ansicht: Bereich anklicken, Seitenpanel ändert Typ/Dichte/Muster/Brückenwinkel, beim grauen Wandband die Wandanzahl seiner Insel (`FDMSlicer.set_wall_count`, weniger Wände = frei werdender Streifen massiv); gespeichert als `RegionOverrides` an der Platte (`layer` bis `to`), angewendet in der Stufe `edit` (`FDMSlicer.apply_overrides`). Schicht-Skizzen (Plan F): „Skizze zeichnen“ legt eine Sketcher-Skizze im Ordner „Schicht-Skizzen“ der Platte an (`FDMJob.add_layer_sketch`, Art `RegionKind`, Höhen `ZFrom`/`ZTo`), angewendet in `FDMSlicer.apply_sketches`; `no_wall` schneidet die Wandschleifen auf (`_clip_walls`). Die Ansicht zeichnet jeden Bereich als Scheibe mit Schichthöhe (`FDMPlate.trapezoids`, `_area_node`, `_sides_node`; ohne OCC-Dreiecke); die Inseln des Wandbands entstehen erst beim Klick.
- `FDMSliders.py`: Layer-Doppelschieber rechts an der 3D-Ansicht (Boolisch, Sliced, G-Code) und Weg-Schieber mit Abspielen und Düse (Sliced), Logik in `FDMPlate.set_layer_range` / `set_progress`.
- `FDMPipeline.py`: Slicer-Stufen layers -> pattern -> edit -> walls -> infill -> support -> paths -> gcode mit Zwischenspeicher je Druckplatte (`run`, `next_stage`, `invalidate`); geänderte Einstellungen rechnen nur ab der betroffenen Stufe neu, eine Bereichsänderung nur die betroffenen Schichten (`_before_edit`). `pattern` = Innenfläche, Wandband (bei Bedarf, `FDMSlicer._Lazy`), Haut, Überhänge; `walls` macht die Wandschleifen erst nach `edit`. Checkbox „Voxel Mode“ in der Toolbar: an = Haut/Überhänge auf dem Voxel-Raster, aus = exakt (`FDMPipeline.voxel`).
- `FDMTower.py`: mehrere Düsen auf einer Platte: Reihenfolge je Schicht und Reinigungsturm. Düse je Modell ist die Eigenschaft `Nozzle` am Link, der Slicer trennt über `Layer.parts` (`docs/plans/G_nozzle_per_body.md`). Einzelne Flächen (Befehl `FDM_ColorFace`): `FaceNozzles` / `FaceDepth` am Link, `FDMSlicer.face_body` (`docs/plans/H_color_faces.md`).
- `FDMSlicer.py` / `FDMOctree.py` / `FDMGcode.py`: Slicer (`cut_stage`, `path_stage`), Voxel-Analyse, G-Code (`;TYPE`, `read_gcode`).
- `FDMPanel.py`: Seitenleiste mit Drucker-, Düsen- und Prozessauswahl; `_fields_form` baut Eingabefelder für jede Dataclass.
- `FDMSettings.py`: Einstellungsfenster (Befehl `FDM_Settings`): erst wählen Drucker/Filament, dann Presets bearbeiten, neu, kopieren, löschen; OK schreibt `printer.json` / `filaments.json`, Abbrechen verwirft.
- `fdm_models/`: Datenmodelle, je JSON-Datei ein Modul (`printer.py`, `filament.py`, `process.py`), gemeinsame Prüf-Hilfen in `common.py`. Name `fdm_models` statt `models`, weil alle Mod-Ordner im selben Python-Suchpfad liegen.
- `FDM_jsons/`: alle JSON-Dateien: `printer.json`, `filaments.json` (eine Liste), `process.json` (OrcaSlicer-Profile Ender 3 V3 SE), `lang/` (Übersetzungen).
- Tests in `tests/`, Start mit `freecadcmd.exe tests\<datei>.py`.
- `freecad_docs/`: Kopien wichtiger Dokumente aus dem FreeCAD-Quellcode (Repo-Clone unter `C:\MyPrograms\projects\ProgramingProjects\freeCAD_Coppy\freecad`).

## Ziel in Arbeit
- Druckplatte (Slicer-Stil), deren Maße aus einer JSON-Datei kommen.
- Die Funktion nimmt den JSON-Pfad als Parameter, damit Tests eigene Testdateien nutzen können und die echte Benutzerkonfiguration unberührt bleibt.
- Geplant: echte JSON-Datei außerhalb des Mod-Ordners, da Updates den Ordner ersetzen können.

## Offene Punkte
- Alles, was noch fehlt oder bewusst liegen geblieben ist (Geschwindigkeit, Grenzen der Schicht-Skizzen), mit Grund: `docs/open_points.md`. Dort weitermachen und erledigte Punkte streichen.

## Ideen
- Slicer-Pipeline, Mischansatz: exakte Umrisse (`slice()`) für Druckwege, Octree für Analyse (Überhang, Brücke, Decken, Stützen): `docs/slicer_pipeline.md`.

## Umgebung
- FreeCAD 26.3 (arm64, Rechner hat Snapdragon-CPU) unter `C:\MyPrograms\FreeCAD 26.3`, ohne Installer, Kommandozeilen-Programm: `bin\FreeCADCmd.exe`. Die Oberfläche nutzt den Benutzerordner `AppData\Roaming\FreeCAD\v26-3`; dort ist `Mod\MeineWerkbank` eine Junction auf das Git-Projekt in `v1-1\Mod\MeineWerkbank` (nur dort arbeiten).
- FreeCAD 1.1 (x64) liegt noch unter `C:\Program Files\FreeCAD 1.1` als Rückfall.
- Name des Aufgaben-Docks: `Tasks` in 1.1, `Std_TaskView` im Quellcode-Clone (`FDMPanel.add_dock` sucht beide).
- Die Python-Module (`FreeCAD`, `Part`) gibt es nur innerhalb von FreeCAD. Tests müssen darüber laufen.
