# Offene Punkte

Stand 2026-12-17. Was fertig ist, steht in der Git-Historie. Hier steht nur, was noch fehlt oder bewusst
liegen geblieben ist, mit dem Grund dafür.

## Plan F (`docs/plans/F_pattern_first_layer_sketches.md`)

Alle drei Schritte sind fertig. Entscheidungen und Bedienung stehen im Plan unter „Umgesetzt“.

Bewusst nicht gebaut:
1. **Mehr Wände nur in einem Teil einer Insel.** Skizzen können Wände nur weglassen (`no_wall`). Mehr Wände gehen
   je Insel über die Wandanzahl; örtlich verstärken geht mit einer Skizze der Art `solid`.
2. **Skizzen wandern nicht mit dem Modell.** Sie liegen in Plattenkoordinaten. Nach dem Verschieben eines Modells
   die `Placement` der Skizze anpassen.
3. **Muster je Skizze.** Die Art `sparse` hat eine eigene Dichte, nimmt aber das Muster aus dem Prozess.

Noch nicht geprüft: Zeichnen am Benchy mit der Hand (Fangen an vielen Hilfslinien, Tempo). In der Oberfläche
getestet ist der Ablauf an einem Würfel.

## Plan G (`docs/plans/G_nozzle_per_body.md`)

Düse und Farbe je Körper, G-Code mit Düsenwechsel. Alle 5 Schritte sind fertig. Der Wechselablauf
des Creator 5 Pro ist geklärt und steht im Plan.

Vor dem ersten echten Einsatz:
1. **Am Drucker testen.** Beaufsichtigt, zwei kleine Würfel, zweimal dasselbe PLA in verschiedenen Farben.
2. **Passendes Prozessprofil wählen.** Für den Creator 5 Pro sind es die mit `@FF C5`. Das Panel wählt beim
   Druckerwechsel kein passendes aus und warnt auch nicht (`compatible_printers` wird nicht benutzt).
3. **Temperatur ab der zweiten Schicht.** Filamente kennen nur die der ersten Schicht, Flashforge druckt PLA danach
   5 °C heißer.

## Plan H (`docs/plans/H_color_faces.md`)

Einzelne Flächen einfärben. Alle Schritte sind fertig. Noch nicht geprüft: Druck und Rechenzeit beim Slicen mit
vielen eingefärbten Flächen.

## Bool-Ansicht

Die drei alten Punkte (langsamer Aufbau, „Leer“ grau, fehlende Dreiecke) sind erledigt: Alle Flächen zeichnet
`FDMPlate.trapezoids` (numpy) statt OCC. Benchy auf dem x64-Rechner: 5,5 s → 1,6 s; auf dem Snapdragon noch nicht gemessen.

Bekannte Grenze: Bereiche, die eine Schicht-Skizze erzeugt hat, lassen sich im Panel nicht weiter ändern
(Skizzen gelten nach den Bereichsänderungen). Dafür die Skizze selbst ändern.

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

## Kühlung und Beschleunigung (Vergleich mit OrcaSlicer, 2026-12-17)

Mindestzeit je Schicht, Lüfter, Beschleunigung, Linienabstand und massive kleine Flächen sind drin (`FDMGcode`, `FDMSlicer.line_spacing`).
Bewusst fest, noch nicht je Filament oder Drucker:

1. **Werte für Kühlung.** 8 s je Schicht, mindestens 10 mm/s (Orcas PETG-Wert, PLA wären 20 mm/s), Lüfter immer 100 %. Gehören ins Filament.
2. **Lüfterstart nach Filamenttyp.** `FAN_OFF_LAYERS` kennt nur PETG/PCTG (ab Schicht 4), sonst ab Schicht 2. Bei mehreren Düsen zählt das Filament der ersten.
3. **Beschleunigung nur zweistufig.** 500 mm/s² in Schicht 1, danach `default_acceleration`, mit `M204`. Orca setzt je Linientyp eigene Werte (`SET_VELOCITY_LIMIT`).
4. **Kleine Flächen massiv nur im G-Code.** Die Boolisch-Ansicht zeigt sie weiter als Füllung, gedruckt werden sie massiv.
5. **Innenwände so breit wie die Außenwand.** Orca nimmt 0,45 statt 0,42 mm; dadurch bleibt rund 5 % weniger Filament als bei Orca.

## Sonstiges

- Der G-Code ist bei manchen Modellen (Brücke, Kugel) nicht bei jedem Lauf gleich, er wechselt zwischen zwei Fassungen. Das war
  schon vor Plan G so. Beim Vergleichen alt/neu deshalb mehrmals rechnen.
- `tests/data/tessellate_origin_face.brep` ist eine Textdatei. Git meldet LF → CRLF. Falls sie nach einem Checkout nicht mehr lesbar ist, eine `.gitattributes` mit `*.brep -text` anlegen.
- `FDM_jsons/printer.json` und `filaments.json` werden auch von der Oberfläche geschrieben (Einstellungsfenster). Vor einem Commit prüfen, ob die Änderungen gewollt sind.
