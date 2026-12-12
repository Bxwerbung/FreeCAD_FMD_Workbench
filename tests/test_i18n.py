# Start: "C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe" tests\test_i18n.py
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FDMi18n

# alle Sprachdateien haben dieselben Schlüssel
keys = {code: set(FDMi18n.load(code)) for code in ("de", "en")}
with open(os.path.join(FDMi18n.LANG_DIR, "de.json"), encoding="utf-8") as f:
    assert set(json.load(f)) == keys["en"], "de.json und en.json haben unterschiedliche Schlüssel"

# fehlender Schlüssel in einer Sprache fällt auf Englisch zurück
with tempfile.TemporaryDirectory() as d:
    for code, data in (("en", {"a": "A-en", "b": "B-en"}), ("xx", {"a": "A-xx"})):
        with open(os.path.join(d, code + ".json"), "w", encoding="utf-8") as f:
            json.dump(data, f)
    texts = FDMi18n.load("xx", d)
    assert texts == {"a": "A-xx", "b": "B-en"}, texts

# Platzhalter werden gefüllt, unbekannte Schlüssel zeigen sich selbst
FDMi18n._texts = FDMi18n.load("de")
assert FDMi18n.tr("panel.nozzle", i=2, name="0.4") == "Düse 2: 0.4"
assert FDMi18n.tr("gibt.es.nicht") == "gibt.es.nicht"

print("test_i18n: ok")
