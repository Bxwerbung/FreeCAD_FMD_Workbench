# Start: "C:\MyPrograms\FreeCAD 26.3\bin\FreeCADCmd.exe" tests\test_gcode.py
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
min_layer_time, FDMGcode.MIN_LAYER_TIME = FDMGcode.MIN_LAYER_TIME, 0.0  # the speeds below as set; checked further down
gcode = FDMGcode.make_gcode(layers, process, printer, filament)

assert gcode.count(";LAYER:") == 2
assert "G1 Z0.200" in gcode and "G1 Z0.400" in gcode
assert "M109 S200" in gcode and "M190 S60" in gcode  # filament temperatures
# start / end G-code come from the printer; {bed} / {nozzle} filled in, other braces stay
printer.start_gcode, printer.end_gcode = "M190 S{bed} ; {own}", "M84 ; my end"
custom = FDMGcode.make_gcode(layers, process, printer, filament)
assert "M190 S60 ; {own}" in custom and custom.rstrip().endswith("M84 ; my end")
assert custom.index("M83") < custom.index(";LAYER:0")
printer.start_gcode = "G1 E5 F{max_e_feed}"  # 12 mm³/s / 2.4053 mm² * 60 = 299 mm/min, like OrcaSlicer's purge line
assert "G1 E5 F299\n" in FDMGcode.make_gcode(layers, process, printer, filament)  # relative extrusion even if the start code lacks it
printer.start_gcode, printer.end_gcode = Printer().start_gcode, Printer().end_gcode
# total extrusion equals the wall lengths: 9.54 and one line spacing further in per layer
e_total = sum(float(m) for m in re.findall(r"^G1 X\S+ Y\S+ E([\d.]+)$", gcode, re.M))
inner = 9.54 - 2 * FDMSlicer.line_spacing(0.46, 0.2)
expected = 2 * FDMGcode.extrusion(4 * (9.54 + inner), 0.46, 0.2, 1.75)
assert abs(e_total - expected) < 1e-3, (e_total, expected)
# corner printer: all X values shifted into 105..115
xs = [float(x) for x in re.findall(r"X([-\d.]+)", gcode)]
assert min(xs) > 104 and max(xs) < 116, (min(xs), max(xs))
# first layer at initial_layer_speed (30 mm/s = F1800), outer wall later at 60 mm/s = F3600
first, second = gcode.split(";LAYER:1")
assert "G1 F1800" in first and "G1 F3600" in second and "G1 F5400" in second
# the outer wall (9.54) comes after the inner wall (8.62) in each layer
assert second.index("X114.770") > second.index(f"X{110 + inner / 2:.3f}"), "inner wall must be printed first"

# every group starts with its kind and width; read_gcode gets the walls back per layer
assert first.count(";TYPE:inner_wall") == 1 and first.count(";TYPE:outer_wall") == 1, first
assert ";WIDTH:0.460" in first
read = FDMGcode.read_gcode(gcode)
assert len(read) == 2
walls = [p for p in read[1] if p[0] != "travel"]
assert [p[0] for p in walls] == ["inner_wall", "outer_wall"], [p[0] for p in walls]
assert walls[0][1] == 0.46 and abs(walls[0][2] - 0.4) < 1e-9 and len(walls[0][3]) == 5
assert any(p[0] == "travel" for p in read[1])

# cooling and acceleration like OrcaSlicer: fan from the second layer (PETG: fourth) and off at the end,
# 500 mm/s² on the first layer, a layer below MIN_LAYER_TIME printed slower
assert "M204 S500" in first and f"M204 S{process.speed.default_acceleration:.0f}" in second
assert "M106 S255" in second and "M106 S255" not in first
assert gcode.index("M106 S0 ; part cooling fan off") > gcode.index(";LAYER:1")
FDMGcode.MIN_LAYER_TIME = min_layer_time
slow = FDMGcode.make_gcode(layers, process, printer, filament)
seconds = []
for part in slow.split(";LAYER:")[1:]:
    t, pos, f = 0.0, None, None
    for x, y, feed in re.findall(r"^G[01](?: X(\S+) Y(\S+))?(?: E\S+)?(?: F(\d+))?", part, re.M):
        f = float(feed) / 60 if feed else f
        if x:
            p = (float(x), float(y))
            t += math.dist(p, pos) / f if pos else 0.0
            pos = p
    seconds.append(t)
# 73 mm of walls a layer would need 9 mm/s for 8 s: they stop at SLOW_DOWN_MIN_SPEED (F600), 7.3 s per layer
assert "G1 F600\n" in slow and "G1 F3600" not in slow, slow
assert all(6.5 < t < FDMGcode.MIN_LAYER_TIME for t in seconds), seconds
petg = Filament(type="PETG")
cool = FDMGcode.make_gcode(layers * 4, process, printer, petg).split(";LAYER:")
assert all("M106 S255" not in cool[i] for i in (1, 2, 3)) and "M106 S255" in cool[4]
FDMGcode.MIN_LAYER_TIME = 0.0  # the tiny test parts below would all be slowed down

print("test_gcode: ok")

# --- stage 7: seam, order, flow ---
# seam "aligned": every wall loop starts at its back (max Y) corner region
starts = []
lines = gcode.splitlines()
for n, line in enumerate(lines):
    if line.startswith("G1 F") and n > 0 and lines[n - 1].startswith("G0"):
        starts.append(float(re.search(r"Y([-\d.]+)", lines[n - 1]).group(1)))
assert starts and all(y > 115 + 4 for y in starts), starts  # corner printer: plate Y 4.x -> 119.x

# nearest first: four small squares in a row are printed left to right, not criss-cross
def sq(cx, z=0.1):
    return Part.makePolygon([V(cx - 1, -1, z), V(cx + 1, -1, z), V(cx + 1, 1, z), V(cx - 1, 1, z), V(cx - 1, -1, z)])

layer = FDMSlicer.Layer(0.2, 0.2, [sq(x) for x in (0, 30, 10, 20)])
FDMSlicer.make_walls(layer, 1, 0.46)
group = FDMGcode.layer_groups(layer, process, False)[0]
ordered, _ = FDMGcode.order_group(group, V(-5, 0, 0), "aligned")
centres = [round(sum(p.x for p in pts) / len(pts)) for pts, *_ in ordered]
assert centres == [0, 10, 20, 30], centres

# ironing extrudes 10 % of a normal line
layer = FDMSlicer.Layer(0.2, 0.2, [])
line = Part.makePolygon([V(0, 0, 0.1), V(10, 0, 0.1)])
layer.paths = [(line, "ironing")]
iron = FDMGcode.make_gcode([layer], process, printer, filament)
e = sum(float(m) for m in re.findall(r"^G1 X\S+ Y\S+ E([\d.]+)$", iron, re.M))
assert abs(e - 0.1 * FDMGcode.extrusion(10, 0.46, 0.2, 1.75)) < 1e-4, e
assert "F1800" in iron  # first layer: initial layer speed

print("test_gcode extras: ok")
