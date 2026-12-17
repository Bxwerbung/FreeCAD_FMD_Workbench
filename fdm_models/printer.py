"""Drucker, Düsen und Plattenmaße aus FDM_jsons/printer.json."""
import os
from dataclasses import asdict, dataclass, field

from .common import JSON_DIR, check_keys, defaults, get_list, get_num, get_str, read_json, warn, write_json

PRINTER_JSON = os.path.join(JSON_DIR, "printer.json")
# {bed} and {nozzle} become the first-layer temperatures of the filament, {max_e_feed} its max feed in mm/min, {tool} the
# number of the first nozzle used, from 0 (FDMGcode.make_gcode)
START_GCODE = """M140 S{bed}
M104 S{nozzle}
G28 ; home
M190 S{bed}
M109 S{nozzle}
G92 E0"""
END_GCODE = """G91
G1 Z5 F600 ; lift
G90
M104 S0
M140 S0
M107
M84 ; motors off"""


def _is_hex_color(value):
    return len(value) == 7 and value[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in value[1:])


@dataclass
class Nozzle:
    name: str = "0.4"
    diameter: float = 0.4
    loaded_filament: str = ""
    # Hex "#RRGGBB"; Standard = Grundfarbe Grün aus Qts Farbauswahl; compare=False: nur Anzeige, eine andere
    # Farbe rechnet nichts neu (FDMPipeline.first_changed)
    color: str = field(default="#00FF00", compare=False)

    @classmethod
    def from_dict(cls, data, where):
        d = defaults(cls)
        check_keys(data, cls, where)
        color = get_str(data, "color", d["color"], where, optional=True)
        if not _is_hex_color(color):
            warn(f"{where}.color {color!r} ist kein '#RRGGBB', Standard {d['color']!r} wird genutzt")
            color = d["color"]
        return cls(
            name=get_str(data, "name", d["name"], where),
            diameter=get_num(data, "diameter", d["diameter"], where),
            loaded_filament=get_str(
                data, "loaded_filament", d["loaded_filament"], where,
                allow_empty=True, optional=True,
            ),
            color=color,
        )


@dataclass
class Dimensions:
    width: float = 256.0
    depth: float = 256.0
    height: float = 256.0

    @classmethod
    def from_dict(cls, data, where):
        d = defaults(cls)
        check_keys(data, cls, where)
        return cls(**{k: get_num(data, k, d[k], where) for k in ("width", "depth", "height")})


def _load_nozzles(data, where):
    raw = data.get("nozzles") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        warn(f"{where}.nozzles: muss eine Liste sein, Standard wird genutzt")
        raw = []
    nozzles = []
    for i, entry in enumerate(raw):
        if not isinstance(entry, dict):
            warn(f"{where}.nozzles[{i}]: kein Objekt, wird übersprungen")
            continue
        nozzles.append(Nozzle.from_dict(entry, f"{where}.nozzles[{i}]"))
    if not nozzles:
        warn(f"{where}.nozzles: keine gültige Düse, Standard wird genutzt")
        nozzles = [Nozzle()]
    return nozzles


@dataclass
class Printer:
    name: str = "Unbekannter Drucker"
    company: str = ""
    unit: str = "mm"
    origin: str = "center"
    default_nozzle: str = "0.4"
    default_filament: str = ""
    nozzles: list[Nozzle] = field(default_factory=lambda: [Nozzle()])
    dimensions: Dimensions = field(default_factory=Dimensions)
    start_gcode: str = field(default=START_GCODE, metadata={"multiline": True})
    end_gcode: str = field(default=END_GCODE, metadata={"multiline": True})

    @classmethod
    def from_dict(cls, data, where="printer"):
        d = defaults(cls)
        check_keys(data, cls, where)
        nozzles = _load_nozzles(data, where)
        names = [n.name for n in nozzles]
        default_nozzle = get_str(data, "default_nozzle", names[0], where)
        if default_nozzle not in names:
            warn(f"{where}.default_nozzle {default_nozzle!r} gibt es nicht, {names[0]!r} wird genutzt")
            default_nozzle = names[0]
        dims_raw = data.get("dimensions") if isinstance(data, dict) else None
        if not isinstance(dims_raw, dict):
            warn(f"{where}.dimensions: fehlt oder ist kein Objekt, Standardwerte werden genutzt")
            dims_raw = {}
        return cls(
            name=get_str(data, "name", d["name"], where),
            company=get_str(data, "company", d["company"], where, allow_empty=True),
            unit=get_str(data, "unit", d["unit"], where),
            origin=get_str(data, "origin", d["origin"], where),
            default_nozzle=default_nozzle,
            default_filament=get_str(
                data, "default_filament", d["default_filament"], where,
                allow_empty=True, optional=True,
            ),
            nozzles=nozzles,
            dimensions=Dimensions.from_dict(dims_raw, f"{where}.dimensions"),
            start_gcode=get_str(data, "start_gcode", d["start_gcode"], where, allow_empty=True, optional=True),
            end_gcode=get_str(data, "end_gcode", d["end_gcode"], where, allow_empty=True, optional=True),
        )


def load_printers(json_path=PRINTER_JSON) -> list[Printer]:
    items = get_list(read_json(json_path), "printers", "printer.json")
    if not items:
        warn("printer.json: Standarddrucker wird genutzt")
        items = [{}]
    return [Printer.from_dict(p, f"printers[{i}]") for i, p in enumerate(items)]


def save_printers(printers, json_path=PRINTER_JSON):
    write_json(json_path, {"printers": [asdict(p) for p in printers]})
