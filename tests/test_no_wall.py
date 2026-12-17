# Start: "C:\MyPrograms\FreeCAD 26.3\bin\FreeCADCmd.exe" tests\test_no_wall.py
# Plan F step 2: part of the wall band without walls -> open wall pieces, freed band solid
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD
import numpy as np
import Part

import FDMGcode
import FDMSlicer
from fdm_models.filament import Filament
from fdm_models.printer import Printer
from fdm_models.process import Process

V = FreeCAD.Vector
process = Process()
process.strength.wall_loops = 2
w = process.quality.line_width


def rect(x0, y0, x1, y1, z=0.0):
    return Part.Face(Part.makePolygon([V(x0, y0, z), V(x1, y0, z), V(x1, y1, z), V(x0, y1, z), V(x0, y0, z)]))


def sliced(shape, areas, count=4):
    """count equal layers of shape (a face at z = 0); areas: {layer index: [faces without walls]}."""
    layers = []
    for i in range(count):
        z = 0.2 * (i + 1)
        wires = [x.translated(V(0, 0, z - 0.1)) for x in shape.Wires]
        rings = [np.array([(p.x, p.y) for p in x.discretize(Deflection=0.01)[:-1]]) for x in wires]
        layers.append(FDMSlicer.Layer(z, 0.2, wires, rings))
    FDMSlicer.cut_inner(layers, process)
    for layer in layers:
        layer.sparse = layer.inner
    for i, faces in areas.items():
        for face in faces:
            FDMSlicer.set_no_wall(layers, i, face)
    return FDMSlicer.path_infill(FDMSlicer.cut_walls(layers, process), process)


closed = lambda layer: [[x.isClosed() for x in loop] for loop in layer.walls]
square = rect(-5, -5, 5, 5)

# the right side without walls: on the first layer, on the source the layers above copy, and on a copy
for index in (0, 1, 2):
    layers = sliced(square, {index: [rect(4, -20, 20, 20)]})  # reaches beyond the part
    assert any(layer.same is not None for layer in layers), "equal layers must share their source"
    for i, layer in enumerate(layers):
        assert closed(layer) == ([[False], [False]] if i == index else [[True], [True]]), (index, i, closed(layer))
    cut, width = layers[index], process.quality.initial_layer_line_width if index == 0 else w
    # wall k: three sides, ending half a width before the area
    for k in (0, 1):
        inset = width / 2 + k * FDMSlicer.line_spacing(width, cut.height)
        expected = 2 * (4 - width / 2 - (-5 + inset)) + (10 - 2 * inset)
        assert abs(cut.walls[k][0].Length - expected) < 1e-3, (k, cut.walls[k][0].Length, expected)
    # the freed band is solid and part of the inner area, the sparse infill stays
    depth = FDMSlicer._inner_offset(width, cut.height, 2)
    band = 10 * 1 - (1 - depth) * (10 - 2 * depth)
    assert abs(cut.solid.Area - band) < 1e-3, (cut.solid.Area, band)
    assert abs(cut.inner.Area - cut.solid.Area - cut.sparse.Area) < 1e-3
    assert "solid_infill" in {kind for _, kind in cut.paths}
    assert all(kind == "sparse_infill" for i, layer in enumerate(layers) if i != index for _, kind in layer.paths)

# an area in the middle of one side cuts each loop once, two areas give two pieces
assert closed(sliced(square, {1: [rect(4, -1, 6, 1)]})[1]) == [[False], [False]]
two = sliced(square, {1: [rect(4, -1, 6, 1), rect(-6, -1, -4, 1)]})[1]
assert closed(two) == [[False, False], [False, False]], closed(two)
# only the outer wall's half of the band: the inner loop stays closed
outer = sliced(square, {1: [rect(5 - 0.8 * w, -1, 6, 1)]})[1]  # grown by w / 2: short of the inner wall
assert closed(outer) == [[False], [True]], closed(outer)

# everything free: no walls; an area on the infill or beside the part changes nothing
assert sliced(square, {1: [rect(-6, -6, 6, 6)]})[1].walls == []
for face in (rect(-1, -1, 1, 1), rect(20, 20, 30, 30)):
    layer = sliced(square, {1: [face]})[1]
    assert closed(layer) == [[True], [True]] and layer.no_wall is None and layer.solid is None

# a hole: the area at the hole leaves the outer contour's walls closed; round walls stay arcs after the cut
plate = square.cut(Part.Face(Part.Wire(Part.makeCircle(2))))
holed = sliced(plate, {1: [rect(0, -0.5, 3, 0.5)]})[1]
assert sorted(closed(holed)[0]) == [False, True] and sorted(closed(holed)[1]) == [False, True], closed(holed)

# G-code: open pieces are printed as one line each, nothing is extruded inside the area
layers = sliced(square, {1: [rect(4, -20, 20, 20)]})
printer = Printer()
printer.origin = "center"
read = FDMGcode.read_gcode(FDMGcode.make_gcode(layers, process, printer, Filament()))
walls = [p for p in read[1] if p[0] in ("inner_wall", "outer_wall")]
assert [p[0] for p in walls] == ["inner_wall", "outer_wall"], [p[0] for p in walls]
for _, _, _, points, _ in walls:
    assert points[0] != points[-1] and max(x for x, _ in points) <= 4 - w / 2 + 2e-3, points
full = [p for p in read[2] if p[0] == "outer_wall"]
assert full[0][3][0] == full[0][3][-1]  # the layer above keeps its closed loop

print("test_no_wall: ok")
