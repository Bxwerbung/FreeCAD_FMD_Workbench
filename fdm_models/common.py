"""Gemeinsame Hilfen der Modelle.

Der Code legt fest, welche Schlüssel die JSON-Dateien haben müssen und welche
Typen sie haben. Passt eine Datei nicht, wird der Standardwert genommen und
eine Warnung ins Report-Fenster geschrieben. Unbekannte Schlüssel werden
gemeldet und ignoriert.
"""
import json
import os
from dataclasses import fields

import FreeCAD

JSON_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "FDM_jsons")


def warn(message):
    FreeCAD.Console.PrintWarning("FDM: " + message + "\n")


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def defaults(cls):
    return {f.name: f.default for f in fields(cls)}


def check_keys(data, cls, where):
    if not isinstance(data, dict):
        return
    known = {f.name for f in fields(cls)}
    for key in data:
        if key not in known:
            warn(f"{where}.{key}: unbekannter Schlüssel, wird ignoriert")


def get_str(data, key, default, where, allow_empty=False, optional=False):
    if isinstance(data, dict) and key not in data and optional:
        return default
    value = data.get(key) if isinstance(data, dict) else None
    if isinstance(value, str) and (value or allow_empty):
        return value
    warn(f"{where}.{key}: fehlt oder ungültig, Standard {default!r} wird genutzt")
    return default


def get_num(data, key, default, where, positive=True):
    value = data.get(key) if isinstance(data, dict) else None
    if is_number(value) and (value > 0 or not positive):
        return float(value)
    warn(f"{where}.{key}: fehlt oder ungültig, Standard {default!r} wird genutzt")
    return default


def get_bool(data, key, default, where):
    value = data.get(key) if isinstance(data, dict) else None
    if isinstance(value, bool):
        return value
    warn(f"{where}.{key}: fehlt oder kein true/false, Standard {default!r} wird genutzt")
    return default


def get_list(data, key, where):
    """Liste unter key; fehlt sie oder ist leer, Warnung und leere Liste."""
    items = data.get(key) if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        warn(f"{where}: Liste '{key}' fehlt oder ist leer")
        return []
    return items


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        warn(f"{os.path.basename(path)} nicht lesbar ({e})")
        return None


def write_json(path, data):
    """Erst in eine Nebendatei schreiben, dann austauschen: ein Absturz mittendrin lässt die alte Datei heil."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)
