# Start: "C:\MyPrograms\FreeCAD 26.3\bin\FreeCADCmd.exe" tests\test_models.py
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

    # 0 layer height, width or speed would divide by zero in the G-code: default instead; others may be 0
    path = write(d, "p0.json", {"processes": [{
        "name": "Z",
        "quality": {"initial_layer_print_height": 0.0, "line_width": -1},
        "speed": {"outer_wall_speed": 0},
        "others": {"skirt_loops": 0, "brim_width": 0.0},
    }]})
    p = fdm_models.load_processes(path)[0]
    assert p.quality.initial_layer_print_height == 0.2 and p.quality.line_width == 0.46
    assert p.speed.outer_wall_speed == 60.0
    assert p.others.skirt_loops == 0 and p.others.brim_width == 0.0

    # fehlende Datei -> ein Standardprofil statt Absturz
    assert [x.name for x in fdm_models.load_processes(os.path.join(d, "fehlt.json"))] == ["Standard"]

    # Filamente: eine Datei, Liste; ohne Namen wird die Position zum Namen
    path = write(d, "f.json", {"filaments": [{"name": "A", "type": "PLA"}, {"type": "PETG"}]})
    assert [f.name for f in fdm_models.load_filaments(path)] == ["A", "filaments[1]"]

    # Speichern und wieder laden ergibt dieselben Profile, Ganzzahlen bleiben Ganzzahlen
    path = os.path.join(d, "save.json")
    original = fdm_models.load_processes()
    original[0].speed.travel_speed = 123.5
    original[0].strength.wall_loops = 4
    fdm_models.save_processes(original, path)
    again = fdm_models.load_processes(path)
    assert again == original, (again, original)
    with open(path, encoding="utf-8") as f:
        assert '"wall_loops": 4,' in f.read()
    assert not os.path.exists(path + ".tmp")

    # Drucker und Filamente: speichern und wieder laden ergibt dieselben Presets
    printers = fdm_models.load_printers()
    printers[0].dimensions.width = 300.0
    printers[0].nozzles[0].color = "#123456"
    fdm_models.save_printers(printers, path)
    assert fdm_models.load_printers(path) == printers
    assert fdm_models.load_printers(path)[0].nozzles[0].color == "#123456"  # == leaves the color out
    filaments = fdm_models.load_filaments()
    filaments[0].price = 25.5
    fdm_models.save_filaments(filaments, path)
    assert fdm_models.load_filaments(path) == filaments
    assert not os.path.exists(path + ".tmp")

print("test_models: ok")
