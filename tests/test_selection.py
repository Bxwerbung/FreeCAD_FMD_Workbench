# Start: "C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe" tests\test_selection.py
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD

import FDMJob
from FDMSelection import model_link, whole_object

doc = FreeCAD.newDocument("FDMSelectionTest")
try:
    job = FDMJob.get_or_create_job(doc)
    plate = FDMJob.plates(job)[0]
    box = doc.addObject("Part::Box", "Box")
    other = doc.addObject("Part::Box", "Other")
    doc.recompute()
    link = FDMJob.add_model(plate, box)
    doc.recompute()

    # a face, edge or vertex of the link becomes the whole link
    for element in ("Face3", "Edge2", "Vertex1"):
        assert whole_object(doc, link.Name, element) == (link.Name, ""), element

    # element below the link inside a path (e.g. link to a Body: "Pad.Face3")
    assert whole_object(doc, link.Name, "Pad.Face3") == (link.Name, "")

    # link reached through a parent path keeps the path down to the link
    assert whole_object(doc, "Parent", link.Name + ".Face1") == ("Parent", link.Name + ".")

    # already whole object: nothing to change
    assert whole_object(doc, link.Name, "") is None
    assert whole_object(doc, "Parent", link.Name + ".") is None

    # objects that are not model links keep sub-element selection
    assert whole_object(doc, other.Name, "Face1") is None
    assert whole_object(doc, box.Name, "Face1") is None  # the original itself

    # unresolved picks as FreeCAD reports them from the 3D view: top object is the job
    path = plate.Name + "." + FDMJob.models_folder(plate).Name + "." + link.Name + "."
    assert model_link(doc, job.Name, path + "Face3") is link
    assert model_link(doc, job.Name, path) is link  # whole link selected
    assert model_link(doc, link.Name, "") is link  # picked in the tree
    assert model_link(doc, other.Name, "Face1") is None
finally:
    FreeCAD.closeDocument(doc.Name)

print("test_selection: ok")
