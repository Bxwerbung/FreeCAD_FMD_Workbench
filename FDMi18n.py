"""Übersetzte Oberflächentexte aus lang/<sprache>.json, Aufruf: tr("panel.nozzle", i=1, name="0.4")."""
import json
import os

import FreeCAD

LANG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "FDM_jsons", "lang")
# shortcut: nur Deutsch und Englisch zugeordnet, weitere Sprachen hier und in lang/ ergänzen
_CODES = {"German": "de", "English": "en"}
FALLBACK = "en"

_texts = None


def current_language():
    name = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/General").GetString("Language")
    return _CODES.get(name, FALLBACK)


def load(lang, lang_dir=LANG_DIR):
    """Texte der Sprache, fehlende Schlüssel aus der Fallback-Sprache."""
    texts = {}
    for code in (FALLBACK, lang):
        path = os.path.join(lang_dir, code + ".json")
        try:
            with open(path, encoding="utf-8") as f:
                texts.update(json.load(f))
        except (OSError, ValueError) as e:
            FreeCAD.Console.PrintWarning(f"FDM: {os.path.basename(path)} nicht lesbar ({e})\n")
    return texts


def reset():
    """Beim nächsten tr() die in FreeCAD eingestellte Sprache neu lesen."""
    global _texts
    _texts = None


def tr(key, **values):
    global _texts
    if _texts is None:
        _texts = load(current_language())
    # fehlender Schlüssel: den Schlüssel selbst zeigen, damit die Lücke in der Oberfläche auffällt
    return _texts.get(key, key).format(**values)
