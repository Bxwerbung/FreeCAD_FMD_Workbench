# Start: "C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe" tests\test_gcode.py
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD
import Part

import FDMGcode
import FDMSlicer
from fdm_models.filament import Filament
from fdm_models.printer import Printer
from fdm_models.process import Process

V = FreeCAD.Vector

# extrusion by hand: 10 mm line, 0.46 x 0.2 mm, 1.75 mm filament
area = (0.46 - 0.2) * 0.2 + math.pi * 0.2 ** 2 / 4  # 0.0834 mm²
assert abs(FDMGcode.extrusion(10, 0.46, 0.2, 1.75) - 10 * area / (math.pi * 1.75 ** 2 / 4)) < 1e-12
assert abs(FDMGcode.extrusion(10, 0.46, 0.2, 1.75) - 0.3467) < 1e-3

# volumetric flow caps the speed: 12 mm³/s / 0.0834 mm² = 143.9 mm/s
assert abs(FDMGcode.capped_speed(180, 0.46, 0.2, 12) - 12 / area) < 1e-9
assert FDMGcode.capped_speed(60, 0.46, 0.2, 12) == 60

# origin: centre printers keep plate coordinates, corner printers are shifted by half the bed
printer = Printer()
printer.origin = "center"
assert FDMGcode.origin_offset(printer) == (0, 0)
printer.origin = "corner"
printer.dimensions.width, printer.dimensions.depth = 220, 230
assert FDMGcode.origin_offset(printer) == (110, 115)

# G-code for two layers of a 10 mm square with 2 walls
square = Part.makePolygon([V(-5, -5, 0), V(5, -5, 0), V(5, 5, 0), V(-5, 5, 0), V(-5, -5, 0)])
process = Process()
process.strength.wall_loops = 2
layers = []
for z in (0.2, 0.4):
    layer = FDMSlicer.Layer(z, 0.2, [square.translated(V(0, 0, z - 0.1))])
    layers.append(FDMSlicer.make_walls(layer, 2, 0.46))
filament = Filament()
gcode = FDMGcode.make_gcode(layers, process, printer, filament)

assert gcode.count(";LAYER:") == 2
assert "G1 Z0.200" in gcode and "G1 Z0.400" in gcode
assert "M109 S200" in gcode and "M190 S60" in gcode  # filament temperatures
# total extrusion equals the wall lengths: 9.54 and 8.62 squares per layer
e_total = sum(float(m) for m in re.findall(r"^G1 X\S+ Y\S+ E([\d.]+)$", gcode, re.M))
expected = 2 * FDMGcode.extrusion(4 * (9.54 + 8.62), 0.46, 0.2, 1.75)
assert abs(e_total - expected) < 1e-3, (e_total, expected)
# corner printer: all X values shifted into 105..115
xs = [float(x) for x in re.findall(r"X([-\d.]+)", gcode)]
assert min(xs) > 104 and max(xs) < 116, (min(xs), max(xs))
# first layer at initial_layer_speed (30 mm/s = F1800), outer wall later at 60 mm/s = F3600
first, second = gcode.split(";LAYER:1")
assert "G1 F1800" in first and "G1 F3600" in second and "G1 F5400" in second
# the outer wall (9.54) comes after the inner wall (8.62) in each layer
assert second.index("X114.770") > second.index("X114.310"), "inner wall must be printed first"

print("test_gcode: ok")
