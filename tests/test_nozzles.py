# Start: "C:\Program Files\FreeCAD 26.3\bin\freecadcmd.exe" tests\test_nozzles.py
# Several nozzles on one plate: every color gets its own closed walls, skins and overhangs ignore the colors.
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD
import Part

import FDMGcode
import FDMJob
import FDMSlicer
from fdm_models.process import Process

V = FreeCAD.Vector
process = Process()
WIDTH = process.quality.line_width
LOOPS = process.strength.wall_loops


def area(shape):
    return shape.Area if shape is not None else 0.0


def plate_of(*bodies):
    """New document with a plate holding bodies [(shape, nozzle)] in their position to each other."""
    doc = FreeCAD.newDocument("Nozzles")
    plate = FDMJob.plates(FDMJob.get_or_create_job(doc))[0]
    sources = []
    for shape, _ in bodies:
        sources.append(doc.addObject("Part::Feature", "Body"))
        sources[-1].Shape = shape
    for link, (_, nozzle) in zip(FDMJob.add_models(plate, sources), bodies):
        FDMJob.set_nozzle(link, nozzle)
    doc.recompute()
    return doc, plate


def kinds_by_nozzle(layer):
    out = {}
    for kind, wires in FDMGcode.layer_kinds(layer).items():
        for w in wires:
            out.setdefault(FDMSlicer.nozzle_of(layer, w, kind), {}).setdefault(kind, []).append(w)
    return out


cube = Part.makeBox(10, 10, 4)
beside = Part.makeBox(10, 10, 4, V(10, 0, 0))

for voxel in (True, False):
    # side by side: both colors have all their closed walls, the face between them gets no skin or overhang
    doc, plate = plate_of((cube, 2), (beside, 3))
    try:
        layers = FDMSlicer.slice_process(plate, process, voxel)
        assert len(layers) == 20 and all(list(l.parts) == [2, 3] and l.nozzle == 2 for l in layers)
        for i, layer in enumerate(layers):
            assert len(layer.wires) == 1 and abs(area(FDMSlicer.region(layer.wires)) - 200) < 0.1, i  # one outline
            found = kinds_by_nozzle(layer)
            assert set(found) == {2, 3}, (i, set(found))
            for n, x in ((2, -5), (3, 5)):
                outer = found[n]["outer_wall"]
                assert len(outer) == 1 and outer[0].isClosed(), (i, n, len(outer))
                box = outer[0].BoundBox
                width = process.quality.initial_layer_line_width if i == 0 else WIDTH
                assert abs(box.Center.x - x) < 0.01 and abs(box.XLength - (10 - width)) < 0.01, (i, n, box)
                assert len(found[n]["inner_wall"]) == LOOPS - 1
                assert any(k in found[n] for k in ("solid_infill", "sparse_infill")), (i, n)
        middle = layers[10]
        assert area(middle.solid) == 0 and area(middle.overhang) == 0 and middle.top is None, area(middle.solid)
        assert middle.same is not None  # equal layers are still reused
    finally:
        FreeCAD.closeDocument(doc.Name)

    # stacked: no skin between the colors (covered is covered), each layer has the nozzle of its body
    doc, plate = plate_of((cube, 1), (Part.makeBox(10, 10, 4, V(0, 0, 4)), 2))
    try:
        layers = FDMSlicer.slice_process(plate, process, voxel)
        assert [list(l.parts) for l in layers] == [[1]] * 20 + [[2]] * 20
        assert layers[20].same is None and area(layers[20].solid) == 0 and area(layers[19].solid) == 0
        assert area(layers[20].overhang) == 0 and area(layers[-1].solid) > 0
        assert set(kinds_by_nozzle(layers[19])) == {1} and set(kinds_by_nozzle(layers[20])) == {2}
    finally:
        FreeCAD.closeDocument(doc.Name)

    # round face between the colors: the two contours differ a little, that must not open a gap
    disc = Part.makeCylinder(6, 4, V(10, 10, 0))
    doc, plate = plate_of((Part.makeBox(20, 20, 4).cut(disc), 1), (disc, 2))
    try:
        layer = FDMSlicer.slice_process(plate, process, voxel)[10]
        assert len(layer.wires) == 1 and abs(area(FDMSlicer.region(layer.wires)) - 400) < 0.1, len(layer.wires)
        assert area(layer.solid) == 0 and area(layer.overhang) == 0, (area(layer.solid), area(layer.overhang))
        found = kinds_by_nozzle(layer)
        assert len(found[1]["outer_wall"]) == 2 and len(found[2]["outer_wall"]) == 1
    finally:
        FreeCAD.closeDocument(doc.Name)

# overlapping: the later body gets the area, nothing is printed twice
doc, plate = plate_of((cube, 1), (Part.makeBox(10, 10, 4, V(6, 0, 0)), 2))
try:
    for layer in FDMSlicer.slice_plate(plate, process.quality):  # all: a rounding error in Z missed some of them
        sizes = {n: area(FDMSlicer.region(p.wires)) for n, p in layer.parts.items()}
        assert abs(sizes[1] - 60) < 0.05 and abs(sizes[2] - 100) < 0.01, (layer.z, sizes)
finally:
    FreeCAD.closeDocument(doc.Name)

# the same with edges exactly on each other, turned: the area must not be filled again
strip = Part.makeBox(10, 1, 4)
for angle in range(0, 90, 7):
    doc, plate = plate_of((cube, 1), (strip, 2))
    try:
        for link in FDMJob.plate_links(plate):
            link.Placement = FreeCAD.Placement(V(30, 5, 0), FreeCAD.Rotation(angle, 0, 0))
        for layer in FDMSlicer.slice_plate(plate, process.quality):
            sizes = {n: area(FDMSlicer.region(p.wires)) for n, p in layer.parts.items()}
            assert abs(sizes[1] - 90) < 0.05 and abs(sizes[2] - 10) < 0.05, (angle, layer.z, sizes)
    finally:
        FreeCAD.closeDocument(doc.Name)

# changes by hand: own wall count of one color, and an area without walls across both colors
doc, plate = plate_of((cube, 1), (beside, 2))
try:
    import FDMPipeline
    settings = (None, process, None)
    base = FDMPipeline.run(plate, "pattern", settings)
    FDMJob.set_region_overrides(plate, [{"layer": 5, "point": [-9.9, 0], "from": "wall", "walls": 1}])
    layers = FDMPipeline.run(plate, "infill", settings)
    found = kinds_by_nozzle(layers[5])
    assert "inner_wall" not in found[1] and len(found[2]["inner_wall"]) == LOOPS - 1, found
    assert len(found[1]["outer_wall"]) == len(found[2]["outer_wall"]) == 1
    layers = FDMSlicer.cut_analyse(FDMSlicer.cut_inner(FDMSlicer.cut_layers(plate, process), process), process)
    z = layers[5].z - layers[5].height / 2
    FDMSlicer.set_no_wall(layers, 5, Part.makePlane(6, 4, V(-3, -2, z)))
    FDMSlicer.path_infill(FDMSlicer.cut_walls(layers, process), process)
    for n, (lo, hi) in {1: (-10, 0), 2: (0, 10)}.items():
        solid = kinds_by_nozzle(layers[5])[n]["solid_infill"]
        assert solid and all(lo - 0.1 < w.BoundBox.XMin and w.BoundBox.XMax < hi + 0.1 for w in solid), n
finally:
    FDMPipeline.invalidate()
    FreeCAD.closeDocument(doc.Name)

# all models on one nozzle: no parts, only the number of the nozzle
doc, plate = plate_of((cube, 3), (beside, 3))
try:
    layer = FDMSlicer.slice_plate(plate, process.quality)[0]
    assert layer.parts == {} and layer.nozzle == 3
finally:
    FreeCAD.closeDocument(doc.Name)

# a color too narrow for a wall is reported
doc, plate = plate_of((cube, 1), (Part.makeBox(0.2, 10, 4, V(10, 0, 0)), 2))
try:
    layers = FDMSlicer.slice_process(plate, process)
    assert layers[0].thin == [2], layers[0].thin
finally:
    FreeCAD.closeDocument(doc.Name)

print("test_nozzles: ok")
