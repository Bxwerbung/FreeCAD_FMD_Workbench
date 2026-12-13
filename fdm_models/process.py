"""Prozess-Profile (Qualität, Festigkeit, Geschwindigkeit …) aus FDM_jsons/process.json.

Schlüsselnamen wie in OrcaSlicer; Standardwerte = OrcaSlicer "0.20mm Standard @Creality Ender3V3SE 0.4".
"""
import os
from dataclasses import asdict, dataclass, field, fields

from .common import JSON_DIR, check_keys, defaults, get_bool, get_list, get_num, get_str, read_json, warn, write_json

PROCESS_JSON = os.path.join(JSON_DIR, "process.json")


class _Section:
    """Abschnitt, dessen Felder nach dem Typ ihres Standardwerts geprüft werden."""
    POSITIVE = ()  # numbers that must be > 0 (a 0 layer height or width divides by zero in the G-code)

    @classmethod
    def from_dict(cls, data, where):
        d = defaults(cls)
        check_keys(data, cls, where)
        values = {}
        for key, default in d.items():
            if isinstance(default, bool):
                values[key] = get_bool(data, key, default, where)
            elif isinstance(default, (int, float)):
                value = get_num(data, key, default, where, positive=key in cls.POSITIVE)
                values[key] = int(value) if isinstance(default, int) else value
            else:
                values[key] = get_str(data, key, default, where)
        return cls(**values)


@dataclass
class Quality(_Section):
    POSITIVE = ("layer_height", "initial_layer_print_height", "line_width", "initial_layer_line_width")
    layer_height: float = 0.2
    initial_layer_print_height: float = 0.2
    line_width: float = 0.46
    initial_layer_line_width: float = 0.46
    seam_position: str = "aligned"
    ironing_type: str = "no ironing"


@dataclass
class Strength(_Section):
    wall_loops: int = 2
    top_shell_layers: int = 4
    bottom_shell_layers: int = 4
    sparse_infill_density: float = 15.0  # Prozent
    sparse_infill_pattern: str = "crosshatch"


@dataclass
class Speed(_Section):
    POSITIVE = ("initial_layer_speed", "outer_wall_speed", "inner_wall_speed", "sparse_infill_speed",
                "travel_speed", "default_acceleration")
    initial_layer_speed: float = 30.0  # mm/s
    outer_wall_speed: float = 60.0
    inner_wall_speed: float = 90.0
    sparse_infill_speed: float = 180.0
    travel_speed: float = 150.0
    default_acceleration: float = 2500.0  # mm/s²


@dataclass
class Support(_Section):
    enable_support: bool = False
    support_type: str = "normal(auto)"
    support_threshold_angle: float = 30.0


@dataclass
class Multimaterial(_Section):
    enable_prime_tower: bool = True
    prime_tower_width: float = 60.0


@dataclass
class Others(_Section):
    skirt_loops: int = 0
    brim_type: str = "no_brim"
    brim_width: float = 5.0
    spiral_mode: bool = False


# Einheit je Schlüssel; Schlüssel ohne Eintrag sind Anzahlen, Texte oder Schalter
UNITS = {
    "layer_height": "mm",
    "initial_layer_print_height": "mm",
    "line_width": "mm",
    "initial_layer_line_width": "mm",
    "sparse_infill_density": "%",
    "initial_layer_speed": "mm/s",
    "outer_wall_speed": "mm/s",
    "inner_wall_speed": "mm/s",
    "sparse_infill_speed": "mm/s",
    "travel_speed": "mm/s",
    "default_acceleration": "mm/s²",
    "support_threshold_angle": "°",
    "prime_tower_width": "mm",
    "brim_width": "mm",
}

# Auswahlwerte für Textfelder, wie OrcaSlicer sie schreibt
# shortcut: Listen aus dem Gedächtnis, nicht mit OrcaSlicer abgeglichen; die Felder bleiben deshalb frei editierbar
OPTIONS = {
    "seam_position": ["aligned", "nearest", "back", "random"],
    "ironing_type": ["no ironing", "top", "topmost", "solid"],
    "sparse_infill_pattern": ["crosshatch", "grid", "gyroid", "honeycomb", "line", "rectilinear",
                              "triangles", "cubic", "adaptivecubic", "lightning", "concentric"],
    "support_type": ["normal(auto)", "tree(auto)", "normal(manual)", "tree(manual)"],
    "brim_type": ["no_brim", "auto_brim", "outer_only", "inner_only", "outer_and_inner"],
}

# Abschnittsname in der JSON -> Klasse; Reihenfolge = Reihenfolge im Panel
SECTIONS = {
    "quality": Quality,
    "strength": Strength,
    "speed": Speed,
    "support": Support,
    "multimaterial": Multimaterial,
    "others": Others,
}


@dataclass
class Process:
    name: str = "Standard"
    source: str = ""
    compatible_printers: list[str] = field(default_factory=list)
    quality: Quality = field(default_factory=Quality)
    strength: Strength = field(default_factory=Strength)
    speed: Speed = field(default_factory=Speed)
    support: Support = field(default_factory=Support)
    multimaterial: Multimaterial = field(default_factory=Multimaterial)
    others: Others = field(default_factory=Others)

    @classmethod
    def from_dict(cls, data, where):
        check_keys(data, cls, where)
        compatible = data.get("compatible_printers", []) if isinstance(data, dict) else []
        if not isinstance(compatible, list) or not all(isinstance(p, str) for p in compatible):
            warn(f"{where}.compatible_printers: keine Liste aus Texten, wird ignoriert")
            compatible = []
        sections = {}
        for key, section_cls in SECTIONS.items():
            raw = data.get(key) if isinstance(data, dict) else None
            if not isinstance(raw, dict):
                warn(f"{where}.{key}: fehlt oder ist kein Objekt, Standardwerte werden genutzt")
                raw = {}
            sections[key] = section_cls.from_dict(raw, f"{where}.{key}")
        return cls(
            name=get_str(data, "name", where, where),
            source=get_str(data, "source", "", where, allow_empty=True, optional=True),
            compatible_printers=compatible,
            **sections,
        )

    def sections(self):
        """(Abschnittsname, {Schlüssel: Wert}) in Panel-Reihenfolge."""
        for key in SECTIONS:
            section = getattr(self, key)
            yield key, {f.name: getattr(section, f.name) for f in fields(section)}


def load_processes(json_path=PROCESS_JSON) -> list[Process]:
    items = get_list(read_json(json_path), "processes", "process.json")
    if not items:
        warn("process.json: Standardprofil wird genutzt")
        return [Process()]
    return [Process.from_dict(p, f"processes[{i}]") for i, p in enumerate(items)]


def save_processes(processes, json_path=PROCESS_JSON):
    write_json(json_path, {"processes": [asdict(p) for p in processes]})
