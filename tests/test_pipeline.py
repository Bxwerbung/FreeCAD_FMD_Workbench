# Start: "C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe" tests\test_pipeline.py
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
for name in ("cut_stage", "path_stage"):
    def counted(*args, _f=getattr(FDMSlicer, name), _n=name):
        calls.append(_n)
        return _f(*args)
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
    cut = FDMPipeline.run(plate, "cut", settings)
    assert calls == ["cut_stage"] and set(FDMPipeline.results[plate.Name]) == {"cut"}
    assert len(cut) == 50 and all(l.paths == [] for l in cut)

    # next stages reuse the cache: cut is not computed again, the cut layers stay without paths
    assert FDMPipeline.next_stage(plate, settings) == "paths"
    assert FDMPipeline.next_stage(plate, settings) == "gcode"
    assert calls == ["cut_stage", "path_stage"], calls
    assert all(l.paths == [] and l.pre == [] for l in cut)
    assert any(l.paths for l in FDMPipeline.results[plate.Name]["paths"])
    gcode = FDMPipeline.run(plate, "gcode", settings)
    assert gcode.startswith("; generated") and ";LAYER:49" in gcode
    assert FDMPipeline.next_stage(plate, settings) == "gcode" and len(calls) == 2  # all done: nothing runs

    # invalidate empties the cache, the next run computes again
    FDMPipeline.invalidate(plate)
    assert plate.Name not in FDMPipeline.results
    FDMPipeline.run(plate, "paths", settings)
    assert calls[2:] == ["cut_stage", "path_stage"], calls
    FDMPipeline.invalidate()
    assert FDMPipeline.results == {}

    # a change of the original model reaches the plate through its link
    FDMPipeline.install_observer()
    FDMPipeline.results[plate.Name] = {"cut": []}
    FDMJob.models_folder(plate).Group[0].Visibility = False  # the views hide the models: keep the results
    assert plate.Name in FDMPipeline.results
    box.Length = 20
    assert plate.Name not in FDMPipeline.results
    FDMPipeline.uninstall_observer()
finally:
    FreeCAD.closeDocument(doc.Name)

print("test_pipeline: ok")
