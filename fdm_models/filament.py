"""Filamente aus FDM_jsons/filaments.json."""
import os
from dataclasses import asdict, dataclass

from .common import JSON_DIR, check_keys, defaults, get_list, get_num, get_str, read_json, write_json

FILAMENTS_JSON = os.path.join(JSON_DIR, "filaments.json")

# Zahlenfelder eines Filaments; price darf 0 sein, daher positive=False
FILAMENT_NUMBERS = (
    "firstlayer_headbed_tmp",
    "firstlayer_nozzle_tmp",
    "shrinking_x",
    "shrinking_y",
    "filament_diameter",
    "density",
    "max_volumetric_flow",
    "price",
)


@dataclass
class Filament:
    name: str = ""
    type: str = "PLA"
    firstlayer_headbed_tmp: float = 60.0
    firstlayer_nozzle_tmp: float = 200.0
    shrinking_x: float = 100.0
    shrinking_y: float = 100.0
    filament_diameter: float = 1.75
    density: float = 1.24
    max_volumetric_flow: float = 12.0
    price: float = 0.0

    @classmethod
    def from_dict(cls, data, where):
        d = defaults(cls)
        check_keys(data, cls, where)
        numbers = {
            k: get_num(data, k, d[k], where, positive=(k != "price"))
            for k in FILAMENT_NUMBERS
        }
        return cls(
            name=get_str(data, "name", where, where),  # ohne Namen: Position in der Datei als Name
            type=get_str(data, "type", d["type"], where),
            **numbers,
        )


def load_filaments(json_path=FILAMENTS_JSON) -> list[Filament]:
    items = get_list(read_json(json_path), "filaments", "filaments.json")
    return [Filament.from_dict(f, f"filaments[{i}]") for i, f in enumerate(items)]


def save_filaments(filaments, json_path=FILAMENTS_JSON):
    write_json(json_path, {"filaments": [asdict(f) for f in filaments]})
