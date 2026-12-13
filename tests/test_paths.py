# Start: "C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe" tests\test_paths.py
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD
import Part

import FDMGcode
import FDMJob
import FDMPipeline
import FDMSlicer
from fdm_models.filament import Filament
from fdm_models.printer import Printer
from fdm_models.process import Process

V = FreeCAD.Vector

# path parts: a rectangle grown outwards gets round corners: 4 lines + 4 arcs
rect = Part.Face(Part.makePolygon([V(0, 0, 0), V(10, 0, 0), V(10, 5, 0), V(0, 5, 0), V(0, 0, 0)]))
rounded = rect.makeOffset2D(1.0, join=0).OuterWire
kinds = [k for k, *_ in FDMGcode.path_parts(rounded)]
assert sorted(kinds) == ["arc"] * 4 + ["line"] * 4, kinds
assert all(kinds[n] != kinds[n - 1] for n in range(len(kinds))), kinds  # lines and arcs take turns
arc = next(p for p in FDMGcode.path_parts(rounded) if p[0] == "arc")
assert abs(arc[3][0].Curve.Radius - 1.0) < 1e-6 and abs(arc[1].distanceToPoint(arc[2]) - 2 ** 0.5) < 1e-6
# a slanted line is one part; two edges running on in one direction are one part; a turn starts a new one
slanted = Part.makePolygon([V(0, 0, 0), V(3, 4, 0)])
assert [(k, round((e - s).Length, 6)) for k, s, e, _ in FDMGcode.path_parts(slanted)] == [("line", 5.0)]
bent = Part.makePolygon([V(0, 0, 0), V(2, 0, 0), V(5, 0, 0), V(5, 3, 0)])
parts = FDMGcode.path_parts(bent)
assert [(k, len(edges)) for k, _, _, edges in parts] == [("line", 2), ("line", 1)], parts
assert parts[0][2] == V(5, 0, 0)

# path edits in the G-code
doc = FreeCAD.newDocument("FDMPathsTest")
extrusion = lambda text: sum(float(m) for m in re.findall(r"^G1 X\S+ Y\S+ E([\d.]+)$", text, re.M))
try:
    plate = FDMJob.plates(FDMJob.get_or_create_job(doc))[0]
    box = doc.addObject("Part::Box", "Box")
    doc.recompute()
    FDMJob.add_model(plate, box)
    doc.recompute()
    settings = (Printer(), Process(), Filament())
    FDMPipeline.install_observer()
    plain = FDMPipeline.run(plate, "gcode", settings)
    layer = FDMPipeline.results[plate.Name]["paths"][10]
    outer = FDMGcode.layer_kinds(layer)["outer_wall"][0]
    p = outer.Vertexes[0].Point
    name = {"layer": 10, "from": "outer_wall", "index": 0, "point": [p.x, p.y]}

    # a click on the outside of the box at layer 10 height finds its outer wall and the part under the click
    import FDMPaths
    layers = FDMPipeline.results[plate.Name]["paths"]
    z = FDMPaths._path_z(layers[10])
    mid = outer.Edges[0].CenterOfMass
    hit = FDMPaths.pick(layers, range(len(layers)), (mid.x, mid.y, z + 0.05))
    assert hit[:3] == (10, "outer_wall", 0), hit[:3]
    assert hit[4][3][0].distToShape(Part.Vertex(mid))[0] < 1e-6
    assert FDMPaths.pick(layers, [], (0, 0, 0)) is None

    # delete: the outer wall of layer 10 is gone, the paths stage is kept
    FDMJob.set_path_edits(plate, [dict(name, delete=True)])
    assert "paths" in FDMPipeline.results[plate.Name] and "gcode" not in FDMPipeline.results[plate.Name]
    deleted = FDMPipeline.run(plate, "gcode", settings)
    layer10 = lambda text: text.split(";LAYER:10\n")[1].split(";LAYER:11\n")[0]
    assert ";TYPE:outer_wall" in layer10(plain) and ";TYPE:outer_wall" not in layer10(deleted)
    assert ";TYPE:outer_wall" in deleted.split(";LAYER:11\n")[1]  # other layers keep theirs
    assert extrusion(layer10(deleted)) < extrusion(layer10(plain))

    # flow 2: the outer wall of layer 10 gets twice the filament
    FDMJob.set_path_edits(plate, [dict(name, flow=2.0)])
    doubled = FDMPipeline.run(plate, "gcode", settings)
    wall_e = lambda text: extrusion(layer10(text).split(";TYPE:outer_wall\n")[1].split(";TYPE:")[0])
    assert abs(wall_e(doubled) - 2 * wall_e(plain)) < 1e-3 * wall_e(plain), (wall_e(doubled), wall_e(plain))

    # new kind and seam: printed as support, starting at the corner nearest to the seam point
    corner = min((v.Point for v in outer.Vertexes), key=lambda v: (v.x, v.y))
    FDMJob.set_path_edits(plate, [dict(name, kind="support", seam=[corner.x, corner.y])])
    changed = layer10(FDMPipeline.run(plate, "gcode", settings))
    assert ";TYPE:outer_wall" not in changed and ";TYPE:support" in changed
    first = changed.split(";TYPE:support\n")[1].splitlines()
    start = next(l for l in first if l.startswith("G0 "))  # travel to the start of the re-typed wall
    x, y = (float(v) for v in re.search(r"X([-\d.]+) Y([-\d.]+)", start).groups())
    dx, dy = FDMGcode.origin_offset(settings[0])
    assert abs(x - dx - corner.x) < 0.5 and abs(y - dy - corner.y) < 0.5, (x - dx, y - dy, corner)

    # an edit whose point is far from its path (geometry changed) is not applied
    FDMJob.set_path_edits(plate, [dict(name, point=[p.x + 50, p.y], delete=True)])
    assert ";TYPE:outer_wall" in layer10(FDMPipeline.run(plate, "gcode", settings))
finally:
    FDMPipeline.uninstall_observer()
    FDMPipeline.invalidate()
    FreeCAD.closeDocument(doc.Name)

print("test_paths: ok")
