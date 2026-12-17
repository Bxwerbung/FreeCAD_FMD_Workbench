# Start: "C:\MyPrograms\FreeCAD 26.3\bin\FreeCADCmd.exe" tests\test_exact.py
# Exact skins and overhangs (voxel mode off) give the same answers as the voxel analysis on simple shapes.
import os
import sys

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


def shapes_plate(name, *shapes):
    doc = FreeCAD.newDocument(name)
    job = FDMJob.get_or_create_job(doc)
    obj = doc.addObject("Part::Feature", "Model")
    shape = shapes[0]
    for s in shapes[1:]:
        shape = shape.fuse(s)
    obj.Shape = shape.removeSplitter()
    doc.recompute()
    FDMJob.add_model(FDMJob.plates(job)[0], obj)
    return doc, FDMJob.plates(job)[0]


process = Process()
process.support.support_threshold_angle = 30
area = lambda f: f.Area if f is not None else 0

# cube 10 x 10 x 4: bottom and top skins solid, the middle sparse, nothing overhangs
doc, plate = shapes_plate("FDMExactCube", Part.makeBox(10, 10, 4))
try:
    layers = FDMSlicer.slice_process(plate, process, voxel=False)
    for i in list(range(4)) + list(range(16, 20)):
        assert layers[i].sparse is None and area(layers[i].solid) > 0, i
    assert layers[10].solid is None and area(layers[10].sparse) > 0
    assert layers[19].top is not None and layers[10].top is None
    assert all(l.overhang is None and not l.bridges for l in layers)
finally:
    FreeCAD.closeDocument(doc.Name)

# two pillars with a slab on top: the slab's first layer bridges the gap along X
doc, plate = shapes_plate("FDMExactBridge", Part.makeBox(5, 10, 4), Part.makeBox(5, 10, 4, V(15, 0, 0)),
                          Part.makeBox(20, 10, 2, V(0, 0, 4)))
try:
    layers = FDMSlicer.slice_process(plate, process, voxel=False)
    first_slab = layers[20]
    assert len(first_slab.bridges) == 1, first_slab.bridges
    face, angle = first_slab.bridges[0]
    assert angle == 0.0 and face.BoundBox.XLength > 9, (angle, face.BoundBox)
    assert first_slab.overhang is None
    assert any(kind == "bridge" for _, kind in first_slab.paths)
    assert not layers[21].bridges
    # the bridge is cut out of solid and sparse already in the cut stage: each spot is one region
    for voxel in (False, True):
        cut = FDMSlicer.cut_stage(plate, process, voxel)[20]
        bridge = sum(f.Area for f, _ in cut.bridges)
        assert bridge > 50, (voxel, bridge)
        assert abs(area(cut.solid) + area(cut.sparse) + bridge - cut.inner.Area) < 1, (voxel, area(cut.solid), bridge)
finally:
    FreeCAD.closeDocument(doc.Name)

# cone (each layer differs): the voxel pre-filter skips the booleans of covered layers, same result
doc, plate = shapes_plate("FDMExactCone", Part.makeCone(10, 6, 10))
try:
    import FDMOctree
    base = FDMSlicer.cut_inner(FDMSlicer.cut_layers(plate, process), process)
    t, b = process.strength.top_shell_layers, process.strength.bottom_shell_layers
    plain = FDMSlicer.split_infill_exact(FDMPipeline._copy_layers(base), t, b)
    rasters = FDMOctree.Rasters(base, process.quality.line_width / 2)
    fast = FDMSlicer.split_infill_exact(FDMPipeline._copy_layers(base), t, b, rasters=rasters)
    assert sum(l.sparse is l.inner for l in fast) > sum(l.sparse is l.inner for l in plain) + 10
    for p, f in zip(plain, fast):
        for kind in ("solid", "sparse", "top"):
            assert abs(area(getattr(p, kind)) - area(getattr(f, kind))) < 1e-6, (kind, p.z)
finally:
    FreeCAD.closeDocument(doc.Name)

# mushroom: the cap's first layer overhangs all around (exact ring 314 - 28 = 286 mm²), no bridge
doc, plate = shapes_plate("FDMExactMushroom", Part.makeCylinder(3, 4), Part.makeCylinder(10, 2, V(0, 0, 4)))
try:
    layers = FDMSlicer.slice_process(plate, process, voxel=False)
    cap = layers[20]
    assert cap.overhang is not None and not cap.bridges, cap.bridges
    assert 270 < cap.overhang.Area < 290, cap.overhang.Area  # minus the reach ring around the stem
    assert layers[21].overhang is None
finally:
    FreeCAD.closeDocument(doc.Name)

# the pipeline: switching voxel mode redoes from "pattern" on, the contours stay
doc, plate = shapes_plate("FDMExactPipeline", Part.makeBox(10, 10, 4))
try:
    settings = (Printer(), Process(), Filament())
    FDMPipeline.voxel = True
    FDMPipeline.run(plate, "paths", settings)
    contours = FDMPipeline.results[plate.Name]["layers"]
    FDMPipeline.voxel = False
    FDMPipeline.run(plate, "pattern", settings)
    assert FDMPipeline.results[plate.Name]["layers"] is contours and "walls" not in FDMPipeline.results[plate.Name]
finally:
    FDMPipeline.voxel = True
    FDMPipeline.invalidate()
    FreeCAD.closeDocument(doc.Name)

print("test_exact: ok")
