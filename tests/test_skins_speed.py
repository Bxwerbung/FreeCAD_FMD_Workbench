# Start: "C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe" tests\test_skins_speed.py
# Top/bottom skins (split_infill, voxel and exact): time per mode and sane results on a part whose
# middle layers repeat (tube) with a cone on top, so most layers need no skin.
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD
import Part

import FDMJob
import FDMOctree
import FDMSlicer
from fdm_models.process import Process

V = FreeCAD.Vector
area = lambda f: f.Area if f is not None else 0.0

doc = FreeCAD.newDocument("FDMSkinsSpeed")
try:
    job = FDMJob.get_or_create_job(doc)
    obj = doc.addObject("Part::Feature", "Model")
    tube = Part.makeCylinder(30, 20).cut(Part.makeCylinder(10, 20))
    obj.Shape = tube.fuse(Part.makeCone(25, 5, 10, V(0, 0, 20))).removeSplitter()
    doc.recompute()
    plate = FDMJob.plates(job)[0]
    FDMJob.add_model(plate, obj)

    process = Process()
    top, bottom = process.strength.top_shell_layers, process.strength.bottom_shell_layers
    layers = FDMSlicer.cut_walls(FDMSlicer.cut_layers(plate, process), process)
    n = len(layers)

    t = time.time()
    rasters = FDMOctree.Rasters(layers, process.quality.line_width / 2, keep=top + bottom + 4)
    FDMSlicer.split_infill(layers, top, bottom, rasters)
    voxel_time = time.time() - t
    voxel = [(area(l.inner), area(l.solid), area(l.sparse), area(l.top)) for l in layers]

    t = time.time()
    FDMSlicer.split_infill_exact(layers, top, bottom)
    exact_time = time.time() - t
    exact = [(area(l.inner), area(l.solid), area(l.sparse), area(l.top)) for l in layers]
    print(f"skins, {n} layers: voxel {voxel_time:.1f} s, exact {exact_time:.1f} s")

    tube_top = next(i for i, l in enumerate(layers) if l.z > 20) - 1  # last layer of the tube
    for name, result in (("voxel", voxel), ("exact", exact)):
        for i, (inner, solid, sparse, top_area) in enumerate(result):
            assert abs(solid + sparse - inner) < 0.01 * inner + 1, (name, i, inner, solid, sparse)
        for i in range(bottom):
            assert result[i][2] < 0.05 * result[i][0], (name, i, result[i])  # bottom skins: solid
        mid = tube_top // 2
        assert result[mid][1] == 0 and result[mid][3] == 0, (name, result[mid])  # middle: sparse, no top
        assert result[tube_top][3] > 0, (name, tube_top)  # the tube's ring under the cone shows on top
        assert result[n - 1][2] == 0 and result[n - 1][3] > 0, (name, result[n - 1])  # cone tip: all top
    # voxel and exact agree on the solid area up to the raster's slop
    for i, (v, e) in enumerate(zip(voxel, exact)):
        assert abs(v[1] - e[1]) < 0.15 * v[0] + 5, (i, v, e)

    out = os.environ.get("FDM_SKINS_DUMP")  # optional: compare areas before and after a change
    if out:
        with open(out, "w") as f:
            json.dump({"voxel": voxel, "exact": exact}, f)
finally:
    FreeCAD.closeDocument(doc.Name)

print("test_skins_speed: ok")
