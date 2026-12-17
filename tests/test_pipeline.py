# Start: "C:\MyPrograms\FreeCAD 26.3\bin\FreeCADCmd.exe" tests\test_pipeline.py
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD

import FDMJob
import FDMPipeline
import FDMSlicer
from fdm_models.filament import Filament
from fdm_models.printer import Printer
from fdm_models.process import Process

# count how often each stage really runs
calls = []
FINE = ["cut_layers", "cut_inner", "cut_analyse", "cut_walls", "path_infill", "path_support", "path_extras"]
for name in FINE:
    def counted(*args, _f=getattr(FDMSlicer, name), _n=name, **kw):
        calls.append(_n)
        return _f(*args, **kw)
    setattr(FDMSlicer, name, counted)

doc = FreeCAD.newDocument("FDMPipelineTest")
try:
    job = FDMJob.get_or_create_job(doc)
    plate = FDMJob.plates(job)[0]
    box = doc.addObject("Part::Box", "Box")
    doc.recompute()
    FDMJob.add_model(plate, box)
    doc.recompute()
    settings = (Printer(), Process(), Filament())

    # only up to the stage asked for
    cut = FDMPipeline.run(plate, "pattern", settings)
    assert calls == FINE[:3] and set(FDMPipeline.results[plate.Name]) == {"layers", "pattern"}, calls
    assert len(cut) == 50 and all(l.paths == [] and l.walls == [] and l.inner is not None for l in cut)

    # next stages reuse the cache: the pattern is not computed again, its layers stay without walls and paths
    assert FDMPipeline.next_stage(plate, settings) == "edit"  # one fine stage
    assert FDMPipeline.next_stage(plate, settings) == "walls"
    assert FDMPipeline.next_stage(plate, settings) == "infill"
    assert calls == FINE[:5], calls
    assert FDMPipeline.next_stage(plate, settings, FDMPipeline.VIEW_ENDS) == "paths"  # up to the next view
    assert FDMPipeline.next_stage(plate, settings, FDMPipeline.VIEW_ENDS) == "gcode"
    assert calls == FINE, calls
    assert FDMPipeline.last_done(plate, "paths") == "paths"
    assert all(l.paths == [] and l.pre == [] and l.walls == [] for l in cut)
    assert any(l.paths for l in FDMPipeline.results[plate.Name]["paths"])
    gcode = FDMPipeline.run(plate, "gcode", settings)
    assert gcode.startswith("; generated") and ";LAYER:49" in gcode
    assert FDMPipeline.next_stage(plate, settings) == "gcode" and len(calls) == 7  # all done: nothing runs

    # a changed setting redoes only the stages from the first one it affects
    import copy
    denser = copy.deepcopy(settings)
    denser[1].strength.sparse_infill_density = 40
    assert FDMPipeline.first_changed(settings, denser) == "infill"
    del calls[:]
    FDMPipeline.run(plate, "gcode", denser)
    assert calls == FINE[4:], calls  # contours, pattern and walls are kept
    fast = copy.deepcopy(denser)
    fast[1].speed.outer_wall_speed = 30
    del calls[:]
    FDMPipeline.run(plate, "gcode", fast)
    assert calls == [] and FDMPipeline.first_changed(denser, fast) == "gcode"
    loops = copy.deepcopy(fast)
    loops[1].strength.wall_loops = 3
    assert FDMPipeline.first_changed(fast, loops) == "pattern"  # the inner area depends on it
    # a nozzle's color is only display, its filament changes the G-code
    import fdm_models
    nozzles = (fdm_models.Printer(), fast[1], fast[2])
    other = copy.deepcopy(nozzles)
    other[0].nozzles[0].color = "#123456"
    assert FDMPipeline.first_changed(nozzles, other) is None
    other[0].nozzles[0].loaded_filament = "X"
    assert FDMPipeline.first_changed(nozzles, other) == "gcode"
    # stage bar: index of the last computed view (0 model, 1 Bool, 2 sliced, 3 export); listeners hear each change
    heard = []
    FDMPipeline.listeners.append(lambda: heard.append(FDMPipeline.computed_view(plate)))
    assert FDMPipeline.computed_view(plate) == 3 and FDMPipeline.computed_view(None) == 0
    FDMPipeline.invalidate(plate, "support")
    assert set(FDMPipeline.results[plate.Name]) == {"layers", "pattern", "edit", "walls", "infill"}
    FDMPipeline.invalidate(plate, "edit")  # a region override in the Bool view drops sliced and export
    FDMPipeline.run(plate, "edit", fast)
    assert heard == [1, 0, 1], heard
    FDMPipeline.listeners.clear()

    # invalidate empties the cache, the next run computes again
    FDMPipeline.invalidate(plate)
    assert plate.Name not in FDMPipeline.results
    FDMPipeline.run(plate, "paths", settings)
    assert calls[-7:] == FINE, calls
    FDMPipeline.invalidate()
    assert FDMPipeline.results == {}

    # a region override redoes the infill of its layer only and keeps the support; same G-code as a full run
    FDMPipeline.run(plate, "gcode", settings)
    b = FDMPipeline.results[plate.Name]["pattern"][25].sparse.BoundBox
    FDMJob.set_region_overrides(plate, [{"layer": 25, "point": [b.Center.x, b.Center.y], "from": "sparse",
                                         "density": 40}])
    FDMPipeline.invalidate(plate, "edit")
    del calls[:]
    seen = []
    FDMSlicer.make_infill, made = (lambda layer, i, *a: seen.append(i) or made(layer, i, *a)), FDMSlicer.make_infill
    part = FDMPipeline.run(plate, "gcode", settings)
    FDMSlicer.make_infill = made
    assert calls == ["cut_walls", "path_infill", "path_extras"] and seen == [25], (calls, seen)
    FDMPipeline.invalidate(plate)
    assert FDMPipeline.run(plate, "gcode", settings) == part
    FDMJob.set_region_overrides(plate, [])
    FDMPipeline.invalidate()

    # a change of the original model reaches the plate through its link
    FDMPipeline.install_observer()
    FDMPipeline.results[plate.Name] = {"pattern": []}
    FDMJob.models_folder(plate).Group[0].Visibility = False  # the views hide the models: keep the results
    assert plate.Name in FDMPipeline.results
    box.Length = 20
    assert plate.Name not in FDMPipeline.results
    FDMPipeline.uninstall_observer()
finally:
    FreeCAD.closeDocument(doc.Name)

print("test_pipeline: ok")
