# Start: "C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe" tests\test_slicer.py
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD
import Mesh

import FDMJob
import FDMSlicer
from fdm_models.process import Quality

# layer tops: 10 mm at 0.2 mm -> 50 layers, last top exactly at 10
tops = FDMSlicer.layer_tops(10, 0.2, 0.2)
assert len(tops) == 50 and abs(tops[-1] - 10) < 1e-9, (len(tops), tops[-1])
assert len(FDMSlicer.layer_tops(10, 0.16, 0.2)) == 63  # 0.2 + 62 * 0.16 = 10.12 covers 10
assert FDMSlicer.layer_tops(0.1, 0.2, 0.2) == [0.2]  # thinner than one layer: still one layer

doc = FreeCAD.newDocument("FDMSlicerTest")
try:
    job = FDMJob.get_or_create_job(doc)
    plate = FDMJob.plates(job)[0]
    quality = Quality()  # 0.2 mm layers

    # cube 10 mm: 50 layers, each one 10 x 10 square
    box = doc.addObject("Part::Box", "Box")
    doc.recompute()
    cube = FDMJob.add_model(plate, box)
    doc.recompute()
    layers = FDMSlicer.slice_plate(plate, quality)
    assert len(layers) == 50, len(layers)
    for layer in layers:
        assert len(layer.wires) == 1, (layer.z, len(layer.wires))
        bb = layer.wires[0].BoundBox
        assert abs(bb.XLength - 10) < 1e-3 and abs(bb.YLength - 10) < 1e-3, bb
        assert abs(bb.Center.x) < 1e-3 and abs(bb.Center.y) < 1e-3  # model is centred on the plate
        assert abs(bb.ZMin - (layer.z - layer.height / 2)) < 1e-6  # cut in the middle of the layer

    # tube (cylinder with a hole): outer and inner contour in every layer
    FDMJob.models_folder(plate).removeObject(cube)
    doc.removeObject(cube.Name)
    import Part
    tube = doc.addObject("Part::Feature", "Tube")
    tube.Shape = Part.makeCylinder(10, 5).cut(Part.makeCylinder(4, 5))
    doc.recompute()
    FDMJob.add_model(plate, tube)
    doc.recompute()
    layers = FDMSlicer.slice_plate(plate, quality)
    assert len(layers) == 25, len(layers)
    sizes = sorted(round(w.BoundBox.XLength) for w in layers[10].wires)
    assert sizes == [8, 20], sizes

    # mesh model (STL path) with its own placement and a moved link: contours in world coordinates
    mesh_obj = doc.addObject("Mesh::Feature", "MeshBox")
    mesh_obj.Mesh = Mesh.createBox(4, 4, 2)  # centred on its own origin
    mesh_obj.Placement.Base = FreeCAD.Vector(100, 0, 0)  # ignored: the link's placement wins
    doc.recompute()
    mlink = FDMJob.add_model(plate, mesh_obj)
    mlink.Placement = FreeCAD.Placement(FreeCAD.Vector(30, 0, 1), FreeCAD.Rotation())
    world = FDMSlicer.world_mesh(mlink).BoundBox
    assert abs(world.XMin - 28) < 1e-6 and abs(world.ZMin) < 1e-6, world
    layers = FDMSlicer.slice_plate(plate, quality)
    mesh_wires = [w for w in layers[0].wires if w.BoundBox.Center.x > 20]
    assert len(mesh_wires) == 1 and abs(mesh_wires[0].BoundBox.XLength - 4) < 1e-6, mesh_wires

    # empty plate: no layers
    empty = FDMJob.add_plate(job)
    assert FDMSlicer.slice_plate(empty, quality) == []
finally:
    FreeCAD.closeDocument(doc.Name)

print("test_slicer: ok")
