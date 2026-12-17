# Start: "C:\MyPrograms\FreeCAD 26.3\bin\FreeCADCmd.exe" tests\test_job.py
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD
import Part

import FDMJob

doc = FreeCAD.newDocument("FDMJobTest")
try:
    # a new job has exactly one build plate with a models folder
    job = FDMJob.get_or_create_job(doc)
    assert [p.Label for p in FDMJob.plates(job)] == ["Druckplatte 1"]
    plate1 = FDMJob.plates(job)[0]
    assert FDMJob.models_folder(plate1).Label == "Modelle"

    # calling again creates nothing twice
    assert FDMJob.get_or_create_job(doc) is job and len(FDMJob.plates(job)) == 1

    plate2 = FDMJob.add_plate(job)
    assert plate2.Label == "Druckplatte 2"
    assert FDMJob.plate_caption(plate2) == "Druckplatte 2 (2/2)"

    # model as link: the original stays outside the job
    box = doc.addObject("Part::Box", "Box")
    doc.recompute()
    assert FDMJob.can_be_model(box, job)
    link = FDMJob.add_model(plate2, box)
    doc.recompute()
    assert link in FDMJob.models_folder(plate2).Group
    assert box not in FDMJob.models_folder(plate2).Group
    # the same original can go onto more plates even though a link already points at it
    assert FDMJob.can_be_model(box, job)

    # a change to the original shows up in the link
    box.Length = 42
    doc.recompute()
    assert abs(Part.getShape(link).BoundBox.XLength - 42) < 1e-6

    # a model is placed centred on the plate and resting on it, wherever the original sits
    moved = doc.addObject("Part::Box", "Moved")
    moved.Length, moved.Width, moved.Height = 20, 10, 5
    moved.Placement.Base = FreeCAD.Vector(100, -50, 30)
    doc.recompute()
    moved_link = FDMJob.add_model(plate1, moved)
    doc.recompute()
    bb = Part.getShape(moved_link).BoundBox
    assert abs(bb.Center.x) < 1e-6 and abs(bb.Center.y) < 1e-6 and abs(bb.ZMin) < 1e-6, bb
    assert moved.Placement.Base == FreeCAD.Vector(100, -50, 30)  # the original is not moved

    # target plate: selection wins over the active plate, which wins over the first plate
    assert FDMJob.target_plate(job) is plate1
    assert FDMJob.target_plate(job, active=plate2) is plate2
    assert FDMJob.target_plate(job, [moved_link], active=plate2) is plate1
    assert FDMJob.target_plate(job, [box], active=plate2) is plate2  # original is not on a plate
    assert FDMJob.target_plate(job, active=box) is plate1  # active object that is no plate is ignored

    # plate lookup and exclusion of job objects
    assert FDMJob.plate_of(link) is plate2
    assert FDMJob.plate_of(FDMJob.models_folder(plate1)) is plate1
    assert FDMJob.plate_of(box) is None
    assert not FDMJob.can_be_model(link, job)
    assert not FDMJob.can_be_model(plate1, job)

    # hiding: originals of links get hidden and shown again
    assert set(FDMJob.model_sources(job)) == {box, moved}
    FDMJob.hide_sources()
    assert box.Visibility is False
    FDMJob.show_sources()
    assert box.Visibility is True

    # an original that was already hidden stays hidden after leaving
    cyl = doc.addObject("Part::Cylinder", "Cyl")
    doc.recompute()
    FDMJob.add_model(plate1, cyl)
    cyl.Visibility = False
    FDMJob.hide_sources()
    FDMJob.show_sources()
    assert cyl.Visibility is False and box.Visibility is True

    # auto-drop: after moving or rotating, the lowest point is back on Z = 0
    def zmin(obj):
        return Part.getShape(obj).BoundBox.ZMin

    drop = FDMJob.add_model(plate1, box)  # 10 mm cube
    FDMJob.install_auto_drop()
    try:
        assert drop.AutoDrop is False  # every new model has the switch, off by default
        drop.Placement = FreeCAD.Placement(FreeCAD.Vector(0, 0, 20), FreeCAD.Rotation())
        drop.AutoDrop = True  # as in the property editor
        assert abs(zmin(drop)) < 1e-6, zmin(drop)
        FDMJob.set_auto_drop(drop, True)
        drop.Placement = FreeCAD.Placement(FreeCAD.Vector(5, 6, 30), FreeCAD.Rotation(0, 45, 0))
        assert abs(zmin(drop)) < 1e-6, zmin(drop)
        assert (drop.Placement.Base.x, drop.Placement.Base.y) == (5, 6)  # only the height changes
        rotation = drop.Placement.Rotation
        FDMJob.center_xy(drop)
        centred = FDMJob._bound_box(drop)
        assert abs(centred.Center.x) < 1e-6 and abs(centred.Center.y) < 1e-6, centred
        assert abs(centred.ZMin) < 1e-6 and drop.Placement.Rotation.isSame(rotation)  # height, rotation stay
        FDMJob.set_auto_drop(drop, False)
        drop.Placement = FreeCAD.Placement(FreeCAD.Vector(0, 0, 30), FreeCAD.Rotation())
        assert abs(zmin(drop) - 30) < 1e-6  # switched off: stays where it was put
    finally:
        FDMJob.uninstall_auto_drop()

    # several sources at once (parts of a multi-colour model) keep their position to each other
    base = doc.addObject("Part::Box", "Base")
    cap = doc.addObject("Part::Box", "Cap")
    base.Placement = FreeCAD.Placement(FreeCAD.Vector(50, 0, 5), FreeCAD.Rotation())
    cap.Placement = FreeCAD.Placement(FreeCAD.Vector(60, 0, 15), FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), 90))
    doc.recompute()
    offset = cap.Placement.Base - base.Placement.Base
    pair = FDMJob.add_models(plate1, [base, cap])
    assert (pair[1].Placement.Base - pair[0].Placement.Base).isEqual(offset, 1e-9)
    assert pair[1].Placement.Rotation.isSame(cap.Placement.Rotation)
    common = FDMJob._common_box(pair)
    assert abs(common.Center.x) < 1e-6 and abs(common.Center.y) < 1e-6 and abs(common.ZMin) < 1e-6, common
    pair[0].Placement.Base.x += 30
    pair[1].Placement.Base.x += 30
    FDMJob.center_xy(*pair)
    assert abs(FDMJob._common_box(pair).Center.x) < 1e-6
    assert (pair[1].Placement.Base - pair[0].Placement.Base).isEqual(offset, 1e-9)

    # nozzle per model: 1 for new models and for links from files without the property, saved with the document
    import tempfile
    assert [FDMJob.nozzle(p) for p in pair] == [1, 1]
    FDMJob.set_nozzle(pair[1], 3)
    pair[0].removeProperty("Nozzle")
    assert [FDMJob.nozzle(p) for p in pair] == [1, 3]
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "nozzles.FCStd")
        doc.saveCopy(path)
        copy_ = FreeCAD.openDocument(path, True)
        try:
            assert [FDMJob.nozzle(copy_.getObject(p.Name)) for p in pair] == [1, 3]
        finally:
            FreeCAD.closeDocument(copy_.Name)
    FreeCAD.setActiveDocument(doc.Name)

    # STL file straight onto the plate: a mesh without Body, centred and resting on Z = 0
    import tempfile
    import Mesh
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "cube.stl")
        cube = Mesh.createBox(10, 20, 30)
        cube.translate(100, 100, 50)
        cube.write(path)
        sources = FDMJob.import_file(doc, path)
    assert len(sources) == 1 and sources[0].TypeId == "Mesh::Feature", sources
    assert FDMJob.can_be_model(sources[0], job)
    mesh_link = FDMJob.add_model(plate1, sources[0])
    box_m = FDMJob._bound_box(mesh_link)
    assert abs(box_m.Center.x) < 1e-6 and abs(box_m.Center.y) < 1e-6 and abs(box_m.ZMin) < 1e-6, box_m
    mesh_link.AutoDrop = True
    FDMJob.install_auto_drop()
    try:
        mesh_link.Placement = FreeCAD.Placement(FreeCAD.Vector(0, 0, 40), FreeCAD.Rotation())
        assert abs(FDMJob._bound_box(mesh_link).ZMin) < 1e-6
    finally:
        FDMJob.uninstall_auto_drop()
    try:
        FDMJob.import_file(doc, "model.xyz")
        assert False, "unknown ending must fail"
    except ValueError:
        pass
finally:
    FreeCAD.closeDocument(doc.Name)

print("test_job: ok")
