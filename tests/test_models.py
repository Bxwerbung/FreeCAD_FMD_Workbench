# Start: "C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe" tests\test_models.py
# Nutzt eigene Testdateien; die echten Dateien in FDM_jsons/ werden nur gelesen.
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fdm_models


def write(folder, name, data):
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return path


# die echten Dateien lassen sich laden
assert [p.name for p in fdm_models.load_printers()]
assert [f.name for f in fdm_models.load_filaments()]
processes = fdm_models.load_processes()
assert processes[0].quality.layer_height == 0.2, processes[0]
assert dict(processes[0].sections())["strength"]["wall_loops"] == 2

with tempfile.TemporaryDirectory() as d:
    # Prozess: falscher Typ -> Standard, int bleibt int, fehlender Abschnitt -> Standardwerte
    path = write(d, "p.json", {"processes": [{
        "name": "T",
        "quality": {"layer_height": "dick"},
        "strength": {"wall_loops": 3},
        "support": {"enable_support": 1},
    }]})
    p = fdm_models.load_processes(path)[0]
    assert p.quality.layer_height == 0.2
    assert p.strength.wall_loops == 3 and isinstance(p.strength.wall_loops, int)
    assert p.support.enable_support is False  # 1 ist kein true/false
    assert p.speed.travel_speed == 150.0

    # fehlende Datei -> ein Standardprofil statt Absturz
    assert [x.name for x in fdm_models.load_processes(os.path.join(d, "fehlt.json"))] == ["Standard"]

    # Filamente: eine Datei, Liste; ohne Namen wird die Position zum Namen
    path = write(d, "f.json", {"filaments": [{"name": "A", "type": "PLA"}, {"type": "PETG"}]})
    assert [f.name for f in fdm_models.load_filaments(path)] == ["A", "filaments[1]"]

print("test_models: ok")
