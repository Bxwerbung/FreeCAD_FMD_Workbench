# Start: "C:\MyPrograms\FreeCAD 26.3\bin\FreeCADCmd.exe" tests\test_layer_sketches.py
# Plan F step 3: sketches per layer range and kind, applied in the "edit" stage; overrides "from - to"
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD
import Part

import FDMJob
import FDMPipeline
import FDMSlicer
from fdm_models.filament import Filament
from fdm_models.printer import Printer
from fdm_models.process import Process

V = FreeCAD.Vector
area = lambda shape: shape.Area if shape is not None else 0
near = lambda a, b: abs(a - b) < 1e-3


def draw(sketch, x0, y0, x1, y1):
    pts = [V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0)]
    sketch.addGeometry([Part.LineSegment(a, b) for a, b in zip(pts, pts[1:] + pts[:1])], False)
    sketch.Document.recompute()


doc = FreeCAD.newDocument("FDMSketchTest")
FDMPipeline.install_observer()
try:
    plate = FDMJob.plates(FDMJob.get_or_create_job(doc))[0]
    box = doc.addObject("Part::Box", "Box")  # 10 mm cube, centred on the plate
    doc.recompute()
    FDMJob.add_model(plate, box)
    doc.recompute()
    settings = (Printer(), Process(), Filament())
    settings[1].support.enable_support = True
    h, w = settings[1].quality.layer_height, settings[1].quality.line_width
    run = lambda stage: FDMPipeline.run(plate, stage, settings)
    base = run("paths")
    pattern = FDMPipeline.results[plate.Name]["pattern"]
    z = lambda i: (base[i].z - base[i].height, base[i].z)
    sparse = area(base[20].sparse)
    corner = base[25].rings[0].tolist()

    # a new sketch keeps the pattern; without a profile (only the construction contour) nothing changes
    sketch = FDMJob.add_layer_sketch(plate, "solid", z(20)[0], z(22)[1], contours=[corner])
    doc.recompute()
    assert FDMJob.layer_sketches(plate) == [sketch] and FDMJob.plate_of(sketch) is plate
    assert not FDMJob.can_be_model(sketch, FDMJob.get_job(doc))
    assert FDMPipeline.results[plate.Name].get("pattern") is pattern, "a sketch must not drop the pattern"
    assert FDMJob.sketch_regions(plate) == [] and area(run("edit")[20].solid) == 0

    # solid square of 2 x 3 mm in the layers 20 to 22 only; the rest of the infill stays sparse
    draw(sketch, -1, -1, 1, 2)
    assert "edit" not in FDMPipeline.results[plate.Name] and FDMPipeline.results[plate.Name]["pattern"] is pattern
    layers = run("paths")
    for i in range(19, 24):
        inside = 20 <= i <= 22
        assert near(area(layers[i].solid), 6 if inside else 0) and near(area(layers[i].sparse), sparse - 6 * inside), i
        assert ("solid_infill" in {k for _, k in layers[i].paths}) == inside, i
    assert pattern[20].solid is None and near(area(pattern[20].sparse), sparse)  # pattern layers untouched
    # partly recomputed layers are the same as a full run
    partly = [(len(l.paths), round(sum(x.Length for x, _ in l.paths), 3), [len(k) for k in l.walls]) for l in layers]
    FDMPipeline.invalidate(plate)
    full = [(len(l.paths), round(sum(x.Length for x, _ in l.paths), 3), [len(k) for k in l.walls]) for l in run("paths")]
    assert partly == full

    # other kinds; profiles reach into the wall band, the walls stay closed
    sketch.RegionKind, sketch.BridgeAngle = "bridge", 30
    bridged = run("paths")[21]
    assert near(area(bridged.bridges[0][0]), 6) and bridged.bridges[0][1] == 30 and bridged.solid is None
    sketch.RegionKind = "empty"
    assert near(area(run("edit")[21].sparse), sparse - 6) and not run("edit")[21].bridges
    sketch.RegionKind, sketch.Density = "sparse", 60
    assert run("edit")[21].custom[0][1] == 60 and near(area(run("edit")[21].custom[0][0]), 6)
    sketch.Density = settings[1].strength.sparse_infill_density
    assert not run("edit")[21].custom and near(area(run("edit")[21].sparse), sparse)

    # overhang by hand: support grows below it only (inside the part nothing is printed as support);
    # "none" takes it away again
    sketch.RegionKind = "overhang"
    assert near(area(run("paths")[21].overhang), 6)
    other = FDMJob.add_layer_sketch(plate, "none", z(21)[0], z(21)[1])
    draw(other, -5, -5, 5, 5)
    assert area(run("edit")[21].overhang) == 0 and near(area(run("edit")[22].overhang), 6)
    doc.removeObject(other.Name)
    assert near(area(run("edit")[21].overhang), 6), "a deleted sketch must not stay applied"

    # no wall on the right side + solid: open walls only in the range, other layers keep closed loops
    sketch.RegionKind = "no_wall"
    sketch.Placement.Base = V(4.5, 0, 0)  # the profile now spans x 3.5 .. 5.5, y -1 .. 2
    doc.recompute()
    layers = run("gcode") and FDMPipeline.results[plate.Name]["paths"]
    for i in range(19, 24):
        assert all(x.isClosed() != (20 <= i <= 22) for loop in layers[i].walls for x in loop), i
    loops = settings[1].strength.wall_loops
    depth = FDMSlicer._inner_offset(w, h, loops)  # the freed band: as deep as the walls reach
    assert near(area(layers[21].solid), 3 * depth), area(layers[21].solid)

    # changes while the observer is off (another workbench) are noticed by the next run
    FDMPipeline.uninstall_observer()
    sketch.ZTo = z(21)[1]
    assert run("edit")[22].no_wall is None and run("edit")[21].no_wall is not None
    FDMPipeline.install_observer()

    # the range is stored as heights: half the layer height, twice the layers
    settings[1].quality.layer_height = h / 2
    fine = run("edit")
    hit = [l.z for l in fine if l.no_wall is not None]
    assert len(hit) == 4 and z(20)[0] < hit[0] and hit[-1] <= z(21)[1] + 1e-6, (hit, z(20), z(21))
    settings[1].quality.layer_height = h

    # saved with the document
    path = os.path.join(tempfile.mkdtemp(), "sketches.FCStd")
    before = FDMJob.sketch_regions(plate)
    doc.saveAs(path)
    FreeCAD.closeDocument(doc.Name)
    doc = FreeCAD.openDocument(path)
    plate = FDMJob.plates(FDMJob.get_job(doc))[0]
    after = FDMJob.sketch_regions(plate)
    assert [(s["kind"], s["z"]) for s in after] == [(s["kind"], s["z"]) for s in before] and len(after) == 1

    # a tilted sketch is skipped with a warning instead of breaking the slicing
    FDMJob.layer_sketches(plate)[0].Placement.Rotation = FreeCAD.Rotation(V(1, 0, 0), 20)
    doc.recompute()
    assert all(l.no_wall is None for l in run("edit"))
    doc.removeObject(FDMJob.layer_sketches(plate)[0].Name)

    # region overrides over several layers: wall count and infill kind
    FDMJob.set_region_overrides(plate, [{"layer": 10, "to": 12, "point": [4.9, 0], "from": "wall", "walls": 1},
                                        {"layer": 11, "to": 13, "point": [0, 0], "from": "sparse", "kind": "solid"}])
    layers = run("paths")
    assert [len(layers[i].walls) for i in range(9, 14)] == [loops, 1, 1, 1, loops]
    assert [layers[i].sparse is None for i in range(9, 15)] == [False, False, True, True, True, False]

    # panel: shows the range of the existing override and keeps its original kind when it is changed again
    import FDMRegions
    from PySide import QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    edited = run("edit")
    n = FDMSlicer.region_at(edited[13], 0, 0, "solid")
    stored, drawn = [], []
    kept = (FDMRegions._store, FDMRegions._process, FDMRegions.draw_sketch)
    FDMRegions._layers, FDMRegions._plate, FDMRegions._selected = edited, plate, (13, n, (0, 0), None)
    FDMRegions._store, FDMRegions._process = stored.append, lambda: settings[1]
    FDMRegions.draw_sketch = lambda *a: drawn.append(a)
    try:
        page = FDMRegions._form()
        start, end = page.findChildren(QtWidgets.QSpinBox)
        assert (start.value(), end.value()) == (12, 14)
        end.setValue(16)
        page.findChildren(QtWidgets.QComboBox)[0].setCurrentIndex(FDMSlicer.INFILL_KINDS.index("bridge"))
        buttons = page.findChildren(QtWidgets.QPushButton)
        buttons[0].click()
        buttons[2].click()
    finally:
        FDMRegions._store, FDMRegions._process, FDMRegions.draw_sketch = kept
        FDMRegions._layers = FDMRegions._plate = FDMRegions._selected = None
    assert stored[0][0]["from"] == "wall" and len(stored[0]) == 2
    new = stored[0][1]
    assert (new["layer"], new["to"], new["from"], new["kind"]) == (11, 15, "sparse", "bridge"), new
    assert drawn[0][:2] == ("bridge", {"layer": 11, "to": 15}), drawn
    FDMJob.set_region_overrides(plate, stored[0])
    assert [bool(l.bridges) for l in run("edit")[10:17]] == [False] + [True] * 5 + [False]

    # snap lines stay few enough for the solver
    import numpy as np
    t = np.linspace(0, 2 * np.pi, 3000, endpoint=False)
    assert 3 < sum(len(r) for r in FDMRegions._guide([np.column_stack([np.cos(t), np.sin(t)]) * 40])) <= 600
finally:
    FDMPipeline.uninstall_observer()
    FDMPipeline.invalidate()
    FreeCAD.closeDocument(doc.Name)

print("test_layer_sketches: ok")
