# Start: "C:\Program Files\FreeCAD 26.3\bin\freecadcmd.exe" tests\test_faces.py
# Plan H: single faces of a model printed by another nozzle.
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import math

import FreeCAD
import Part

import FDMGcode
import FDMJob
import FDMPipeline
import FDMSlicer
from fdm_models.filament import Filament
from fdm_models.printer import Nozzle, Printer
from fdm_models.process import Process

V = FreeCAD.Vector
process = Process()
DEPTH = FDMJob.FACE_DEPTH
H = process.quality.layer_height


def face_at(shape, test):
    return next(f"Face{i}" for i, f in enumerate(shape.Faces, 1) if test(f.CenterOfMass))


def colored(shape, faces, nozzle=1, depth=None, placement=None):
    """Document with shape on a plate, faces {name: nozzle} colored."""
    doc = FreeCAD.newDocument("Faces")
    plate = FDMJob.plates(FDMJob.get_or_create_job(doc))[0]
    source = doc.addObject("Part::Feature", "Body")
    source.Shape = shape
    link = FDMJob.add_model(plate, source)
    FDMJob.set_nozzle(link, nozzle)
    if placement is not None:
        link.Placement = placement
        FDMJob.drop_to_plate(link)
    for name, n in faces.items():
        FDMJob.set_face_nozzle(link, name, n)
    if depth is not None:
        link.FaceDepth = depth
    doc.recompute()
    return doc, plate, link


def sizes(layer):
    return {n: FDMSlicer.region(p.wires).Area for n, p in layer.parts.items()}


cube = Part.makeBox(10, 10, 4)
top = face_at(cube, lambda c: c.z > 3.9)
front = face_at(cube, lambda c: c.y < 0.1)

# every kind of face gives a closed body with about area * thickness
rounded = Part.makeBox(20, 20, 10)
rounded = rounded.makeFillet(2, rounded.Edges)
for shape in (Part.makeSphere(8), Part.makeCylinder(8, 10), rounded, cube.cut(Part.makeCylinder(2, 4, V(5, 5, 0)))):
    for face in shape.Faces:
        body = FDMSlicer.face_body(face, DEPTH)
        ratio = body.Volume / (face.Area * (DEPTH + FDMSlicer.FACE_OUT))
        assert body.isSolid() and 0.6 < ratio < 1.3, (face.Surface.TypeId, body.isSolid(), ratio)

# top face: only the uppermost layers change the nozzle, the first layer and the height stay those of the model
for voxel in (True, False):
    doc, plate, link = colored(cube, {top: 1}, nozzle=2)
    try:
        assert FDMJob.nozzles_used(link) == {1, 2}
        layers = FDMSlicer.slice_process(plate, process, voxel)
        n = round(DEPTH / H)
        assert [list(l.parts) for l in layers] == [[2]] * (20 - n) + [[1]] * n, [list(l.parts) for l in layers]
        assert all(l.nozzle == 2 for l in layers)
        assert layers[20 - n].solid is None or layers[20 - n].overhang is None  # no overhang between the colors
        FDMJob.set_face_nozzle(link, top, None)  # back to the color of the model
        layer = FDMSlicer.slice_plate(plate, process.quality)[19]
        assert layer.parts == {} and layer.nozzle == 2
    finally:
        FreeCAD.closeDocument(doc.Name)

# side face, the model turned on the plate: a strip as wide as the depth with sharp ends in every layer
doc, plate, link = colored(cube, {front: 2}, placement=FreeCAD.Placement(V(30, 5, 0), FreeCAD.Rotation(30, 0, 0)))
try:
    layers = FDMSlicer.slice_process(plate, process)
    assert len(layers) == 20
    for layer in layers:
        found = sizes(layer)
        assert abs(found[2] - 10 * DEPTH) < 0.05 and abs(found[1] - 10 * (10 - DEPTH)) < 0.05, found
        assert not layer.thin and layer.parts[2].walls is not None
        assert abs(FDMSlicer.region(layer.wires).Area - 100) < 0.05  # together the model as it was
        kinds = {FDMSlicer.nozzle_of(layer, w, k) for k, ws in FDMGcode.layer_kinds(layer).items() for w in ws}
        assert kinds == {1, 2}, kinds
    # the whole way to the G-code, as the workbench goes it; a new depth counts after the next run
    printer = Printer()
    printer.nozzles = [Nozzle(), Nozzle()]
    settings = (printer, process, [Filament(), Filament()])
    FDMPipeline.install_observer()
    gcode = FDMPipeline.run(plate, "gcode", settings)
    assert "\nT1\n" in gcode and "\nT0\n" in gcode
    link.FaceDepth = 2
    assert abs(sizes(FDMPipeline.run(plate, "layers", settings)[5])[2] - 20) < 0.05
finally:
    FDMPipeline.uninstall_observer()
    FDMPipeline.invalidate()
    FreeCAD.closeDocument(doc.Name)

# round face: a ring inside the model, nothing sticks out
doc, plate, link = colored(Part.makeCylinder(8, 4), {"Face1": 2})
try:
    found = sizes(FDMSlicer.slice_plate(plate, process.quality)[5])
    ring = math.pi * (8 ** 2 - (8 - DEPTH) ** 2)
    assert abs(found[2] - ring) < 0.5 and abs(sum(found.values()) - math.pi * 64) < 0.5, (found, ring)
finally:
    FreeCAD.closeDocument(doc.Name)

# sloped and rounded faces: narrow strips stay with the model, no color is left too thin for a wall
for i in range(1, len(rounded.Faces) + 1):
    doc, plate, link = colored(rounded, {f"Face{i}": 2})
    try:
        layers = FDMSlicer.slice_plate(plate, process.quality)
        FDMSlicer.cut_walls(FDMSlicer.cut_inner(layers, process), process)
        assert any(2 in l.parts for l in layers), i
        assert not any(l.thin for l in layers), (i, [(k, l.thin) for k, l in enumerate(layers) if l.thin])
        for layer in layers:
            whole = FDMSlicer.region(layer.wires).Area
            assert abs(sum(sizes(layer).values()) - whole) < 0.2, (i, layer.z, sizes(layer), whole)
    finally:
        FreeCAD.closeDocument(doc.Name)

# every face colored: one closed shell, the model's own color only inside
doc, plate, link = colored(rounded, {f"Face{i}": 2 for i in range(1, len(rounded.Faces) + 1)})
try:
    layers = FDMSlicer.slice_plate(plate, process.quality)
    assert list(layers[0].parts) == [2] and list(layers[-1].parts) == [2]
    middle = layers[len(layers) // 2]
    assert len(middle.parts[2].wires) == 2 and len(middle.parts[1].wires) == 1, {n: len(p.wires) for n, p in middle.parts.items()}
    assert abs(sizes(middle)[1] - (20 - 2 * DEPTH) ** 2) < 2, sizes(middle)
finally:
    FreeCAD.closeDocument(doc.Name)

# depth below a line: nothing colored, no hole either
doc, plate, link = colored(cube, {front: 2}, depth=0.3)
try:
    assert all(list(l.parts) == [1] and abs(sizes(l)[1] - 100) < 0.05 for l in FDMSlicer.slice_plate(plate, process.quality))
finally:
    FreeCAD.closeDocument(doc.Name)

# the original changes: the color stays on its face although FreeCAD numbers the faces anew
def top_of(link):
    """Colored faces of a model: [(center without placement, lost?)]."""
    back = link.Placement.inverse()
    return [None if "lost" in f else back.multVec(FDMJob.face_shape(link, f["face"]).CenterOfMass) for f in FDMJob.located_faces(link)]


box = Part.makeBox(20, 20, 10)
roof = face_at(box, lambda c: c.z > 9.9)
turned = FreeCAD.Placement(V(30, 5, 0), FreeCAD.Rotation(30, 0, 0))
hole = Part.makeCylinder(3, 10, V(4, 4, 0))
for name, changed, z, guess in (
        ("same", box, 10, False),
        ("hole", box.cut(hole), 10, False),
        ("hole at the clicked point", box.cut(Part.makeCylinder(3, 10, V(10, 10, 0))), 10, True),
        ("higher", Part.makeBox(20, 20, 15), 15, True),
        ("rounded", box.makeFillet(1, [e for e in box.Edges if e.Length == 10]), 10, False),
        ("cone", Part.makeCone(10, 0, 10, V(10, 10, 0)), None, None)):
    doc, plate, link = colored(box, {}, placement=turned)
    try:
        FDMJob.set_face_nozzle(link, roof, 2, V(10, 10, 10))
        link.LinkedObject.Shape = changed
        doc.recompute()
        [center] = top_of(link)
        if z is None:  # nothing similar: told, and printed like the model without an error
            assert center is None, (name, center)
            assert FDMJob.update_faces(link) == ([], [2]) and FDMJob.update_faces(link) == ([], []), name
            assert FDMJob.nozzles_used(link) == {1}
            assert all(l.parts == {} or list(l.parts) == [1] for l in FDMSlicer.slice_plate(plate, process.quality))
            link.LinkedObject.Shape = box  # undone: back again
            doc.recompute()
            assert FDMJob.update_faces(link) == ([], []) and abs(top_of(link)[0].z - 10) < 1e-6
            continue
        assert center is not None and abs(center.z - z) < 1e-6, (name, center)
        layers = FDMSlicer.slice_plate(plate, process.quality)  # before anything was stored
        assert 2 in layers[-1].parts and 2 not in layers[0].parts, name
        assert FDMJob.update_faces(link) == ([2] if guess else [], []), name
        assert FDMJob.update_faces(link) == ([], []), name  # told once
        assert abs(FDMJob.face_shape(link, FDMJob.face_nozzles(link)[0]["face"]).BoundBox.ZMax - z) < 1e-3, name
    finally:
        FreeCAD.closeDocument(doc.Name)

# a small raised part is removed: its color must not jump to the big face below
raised = box.fuse(Part.makeBox(4, 4, 2, V(8, 8, 10))).removeSplitter()
doc, plate, link = colored(raised, {face_at(raised, lambda c: c.z > 11.9): 2})
try:
    link.LinkedObject.Shape = box
    doc.recompute()
    assert top_of(link) == [None] and FDMJob.update_faces(link) == ([], [2])
finally:
    FreeCAD.closeDocument(doc.Name)

print("test_faces: ok")
