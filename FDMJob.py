"""FDM job structure in the document: job -> build plates -> "Modelle" folder -> links to the models.

The models stay where they are; the job only holds an App::Link. Changes to the
original show up through the link right away (like a PartDesign Body's BaseFeature).
"""
import os

import FreeCAD

JOB_NAME = "FDM_Job"


def kind(obj):
    """Role of an object in the job: "Plate", "Models" or "" for anything else."""
    return getattr(obj, "FDMType", "")


def _mark(obj, role):
    obj.addProperty("App::PropertyString", "FDMType", "FDM", "Role in the FDM job")
    obj.FDMType = role
    obj.setEditorMode("FDMType", 1)  # read-only


def get_job(doc):
    return doc.getObject(JOB_NAME) if doc else None


def get_or_create_job(doc, view_provider=None, plate_view_provider=None):
    """Return the job, creating it if needed; a job without plates gets the first one.
    The view providers are only used with a GUI (job icon, plate double-click)."""
    job = get_job(doc)
    if job is None:
        job = doc.addObject("App::DocumentObjectGroupPython", JOB_NAME)
        job.Label = "FDM Job"
        if view_provider is not None and FreeCAD.GuiUp:
            job.ViewObject.Proxy = view_provider
    if not plates(job):
        add_plate(job, plate_view_provider)
    return job


def plates(job):
    return [o for o in job.Group if kind(o) == "Plate"]


def add_plate(job, view_provider=None):
    doc = job.Document
    # Python group so the plate can get a view provider (double-click to activate)
    plate = doc.addObject("App::DocumentObjectGroupPython", "FDM_Plate")
    if view_provider is not None and FreeCAD.GuiUp:
        plate.ViewObject.Proxy = view_provider
    plate.Label = f"Druckplatte {len(plates(job)) + 1}"
    _mark(plate, "Plate")
    models = doc.addObject("App::DocumentObjectGroup", "FDM_Models")
    models.Label = "Modelle"
    _mark(models, "Models")
    plate.addObject(models)
    job.addObject(plate)
    return plate


def plate_caption(plate):
    """Plate label with its number among all plates of the job, e.g. "Druckplatte 2 (2/3)"."""
    all_plates = plates(get_job(plate.Document))
    return f"{plate.Label} ({all_plates.index(plate) + 1}/{len(all_plates)})"


def models_folder(plate):
    return next(o for o in plate.Group if kind(o) == "Models")


def _parents(obj):
    """obj and every group containing it, innermost first.
    Groups instead of InList: InList also contains links that merely point at obj."""
    while obj is not None:
        yield obj
        obj = obj.getParentGroup()


def region_overrides(plate):
    """Region overrides of a plate (FDMSlicer.apply_overrides), stored as JSON in the document."""
    import json
    return json.loads(getattr(plate, "RegionOverrides", "") or "[]")


def set_region_overrides(plate, overrides):
    import json
    if not hasattr(plate, "RegionOverrides"):
        plate.addProperty("App::PropertyString", "RegionOverrides", "FDM", "Regions changed by hand (JSON)")
        plate.setEditorMode("RegionOverrides", 2)  # hidden: edited in the region panel
    plate.RegionOverrides = json.dumps(overrides)


SKETCH_KINDS = ["no_wall", "sparse", "solid", "bridge", "empty", "overhang", "none"]  # see FDMSlicer.apply_sketches


def layer_sketches(plate):
    """Layer sketches of a plate (Plan F): Sketcher sketches in its folder "Schicht-Skizzen"."""
    return [s for o in plate.Group if kind(o) == "Sketches" for s in o.Group if kind(s) == "Sketch"]


def add_layer_sketch(plate, region_kind, z_from, z_to, density=15.0, angle=0.0, contours=()):
    """New sketch whose closed profiles become regions of region_kind (SKETCH_KINDS) in all layers between the
    heights z_from and z_to. Heights instead of layer numbers, so it still fits after a change of the layer height.
    Coordinates are those of the plate: moving a model does not move the sketch.
    contours: rings of (x, y) points, drawn as construction lines to snap to; they are no part of the profile."""
    import Part
    import Sketcher  # noqa: F401  registers Sketcher::SketchObject
    doc = plate.Document
    folder = next((o for o in plate.Group if kind(o) == "Sketches"), None)
    if folder is None:
        folder = doc.addObject("App::DocumentObjectGroup", "FDM_Sketches")
        folder.Label = "Schicht-Skizzen"
        _mark(folder, "Sketches")
        plate.addObject(folder)
    sketch = doc.addObject("Sketcher::SketchObject", "FDM_LayerSketch")
    _mark(sketch, "Sketch")
    for type_, name, text in (("App::PropertyEnumeration", "RegionKind", "What the closed profiles become"),
                              ("App::PropertyLength", "ZFrom", "Lower end of the height range it applies to"),
                              ("App::PropertyLength", "ZTo", "Upper end of the height range it applies to"),
                              ("App::PropertyFloat", "Density", "Infill density in % (kind sparse)"),
                              ("App::PropertyAngle", "BridgeAngle", "Print angle (kind bridge)")):
        sketch.addProperty(type_, name, "FDM", text)
    sketch.RegionKind = SKETCH_KINDS
    sketch.RegionKind = region_kind
    sketch.ZFrom, sketch.ZTo, sketch.Density, sketch.BridgeAngle = z_from, z_to, density, angle
    sketch.Placement = FreeCAD.Placement(FreeCAD.Vector(0, 0, z_to), FreeCAD.Rotation())
    V = FreeCAD.Vector
    lines = [Part.LineSegment(V(*a, 0), V(*b, 0)) for ring in contours
             for a, b in zip(ring, list(ring[1:]) + [ring[0]]) if V(*a, 0).distanceToPoint(V(*b, 0)) > 1e-6]
    if lines:
        sketch.addGeometry(lines, True)  # True = construction
    folder.addObject(sketch)
    return sketch


def sketch_regions(plate):
    """Layer sketches as plain values for the "edit" stage (FDMSlicer.apply_sketches): "z" [from, to], "kind",
    "density", "angle" and the closed profiles as "brep" text, so two states can be compared."""
    out = []
    for s in layer_sketches(plate):
        wires = [w for w in s.Shape.Wires if w.isClosed()] if not s.Shape.isNull() else []
        if not wires:
            continue
        import Part
        out.append({"sketch": s.Name, "kind": s.RegionKind, "z": sorted([s.ZFrom.Value, s.ZTo.Value]),
                    "density": s.Density, "angle": s.BridgeAngle.Value,
                    "brep": Part.Compound(wires).exportBrepToString()})
    return out


def path_edits(plate):
    """Path edits of a plate (FDMGcode.layer_groups): list of dicts naming the path by "layer", "from" (its kind)
    and "index" (in FDMGcode.layer_kinds), "point" [x, y] clicked on it, and the changes: "delete", "kind" (new
    kind), "speed", "flow", "seam" [x, y]. Stored as JSON in the document."""
    import json
    return json.loads(getattr(plate, "PathEdits", "") or "[]")


def set_path_edits(plate, edits):
    import json
    if not hasattr(plate, "PathEdits"):
        plate.addProperty("App::PropertyString", "PathEdits", "FDM", "Paths changed by hand (JSON)")
        plate.setEditorMode("PathEdits", 2)  # hidden: edited in the path panel
    plate.PathEdits = json.dumps(edits)


def plate_of(obj):
    """Build plate obj belongs to (the plate, its models folder or a link inside), else None."""
    return next((o for o in _parents(obj) if kind(o) == "Plate"), None)


def target_plate(job, selection=(), active=None):
    """Plate to put new models on: a selected plate (or something inside it) first,
    then the active plate, else the first plate of the job."""
    for obj in selection:
        plate = plate_of(obj)
        if plate is not None:
            return plate
    if active is not None and active in plates(job):
        return active
    return plates(job)[0]


def can_be_model(obj, job):
    """Only objects with a shape or a mesh (STL, 3MF, ...) that are not themselves inside the job."""
    return (hasattr(obj, "Shape") or hasattr(obj, "Mesh")) and job not in _parents(obj)


def _bound_box(link):
    """Bounding box of the model as placed by the link, for shapes and meshes."""
    source = link.LinkedObject
    if hasattr(source, "Mesh"):
        mesh = source.Mesh.copy()
        mesh.Placement = link.Placement  # the link's placement replaces the original's
        return mesh.BoundBox
    import Part
    return Part.getShape(link).BoundBox


# file endings -> FreeCAD module whose insert() loads them without a Body or BaseFeature
IMPORTERS = {ext: "Mesh" for ext in (".stl", ".ast", ".3mf", ".obj", ".ply", ".off", ".smf", ".bms")}
IMPORTERS.update({ext: "Part" for ext in (".step", ".stp", ".iges", ".igs", ".brep", ".brp")})


def import_file(doc, path):
    """Load a model file into doc as plain objects (meshes or shapes); returns the new top-level objects."""
    import importlib
    module = IMPORTERS.get(os.path.splitext(path)[1].lower())
    if module is None:
        raise ValueError("unsupported file type: " + path)
    before = set(o.Name for o in doc.Objects)
    importlib.import_module(module).insert(path, doc.Name)
    new = [o for o in doc.Objects if o.Name not in before]
    return [o for o in new if not any(p in new for p in o.InList)]  # only the outermost ones


def add_model(plate, source):
    return add_models(plate, [source])[0]


def add_models(plate, sources):
    """Link the sources onto plate, centred in XY on its origin and resting on Z = 0 (the plate is drawn centred on
    the origin, see FDMPlate). Several sources keep their position to each other: the parts of a multi-colour model."""
    links = []
    for source in sources:
        link = plate.Document.addObject("App::Link", "FDM_ModelLink")
        link.setLink(source)
        link.Label = source.Label
        models_folder(plate).addObject(link)
        # a single model starts from its own geometry, without the original's placement
        link.Placement = source.getGlobalPlacement() if len(sources) > 1 else FreeCAD.Placement()
        links.append(link)
    box = _common_box(links)
    if box.isValid():  # else only empty shapes, nothing to centre
        _shift(links, -box.Center.x, -box.Center.y, -box.ZMin)
    for link in links:  # creates the properties, so they can be changed in the property editor
        set_auto_drop(link, False)
        set_nozzle(link, 1)
    return links


def _common_box(links):
    common = FreeCAD.BoundBox()
    for box in map(_bound_box, links):
        if box.isValid():
            common.add(box)
    return common


def _shift(links, x, y, z):
    for link in links:
        placement = link.Placement
        placement.Base += FreeCAD.Vector(x, y, z)
        link.Placement = placement


def center_xy(*links):
    """Move the links together in X and Y so their common bounding box is centred on the plate; height, rotation and
    the position to each other stay."""
    box = _common_box(links)
    if box.isValid():
        _shift(links, -box.Center.x, -box.Center.y, 0)


def set_nozzle(link, number):
    """Nozzle (1 = first of the printer) that prints this model; stored on the link."""
    if "Nozzle" not in link.PropertiesList:
        link.addProperty("App::PropertyInteger", "Nozzle", "FDM", "Nozzle that prints this model (1 = first)")
    link.Nozzle = number


def nozzle(link):
    """Nozzle number of a model; 1 for models from before the property existed."""
    return getattr(link, "Nozzle", 1)


FACE_DEPTH = 0.92  # mm; how deep a colored face goes into the model at first: two lines of 0.46 mm


def face_nozzles(link):
    """Faces of a model printed by another nozzle (Plan H): list of dicts with "face" (see face_shape), "nozzle" and how
    to find the face again after a change of the original: "point" on it, "normal" there (both in the coordinates of
    the model without link.Placement) and "area"; "lost": no such face any more. Meshes have no faces."""
    import json
    if hasattr(link.LinkedObject, "Mesh"):
        return []
    return json.loads(getattr(link, "FaceNozzles", "") or "[]")


def set_face_nozzle(link, face, number, point=None):
    """Print face of a model down to link.FaceDepth with nozzle number; None: like the model again. point: on the
    face, without link.Placement (default: some point inside it)."""
    import json
    if "FaceNozzles" not in link.PropertiesList:
        link.addProperty("App::PropertyString", "FaceNozzles", "FDM", "Faces printed by another nozzle (JSON)")
        link.setEditorMode("FaceNozzles", 2)  # hidden: edited by clicking faces
        link.addProperty("App::PropertyLength", "FaceDepth", "FDM", "How deep the colored faces go into the model")
        link.FaceDepth = FACE_DEPTH
    faces = [f for f in face_nozzles(link) if f["face"] != face]
    if number is not None:
        faces.append(_face_entry(link, face, number, point))
    link.FaceNozzles = json.dumps(faces)


def _face_entry(link, face, number, point=None):
    shape = face_shape(link, face)
    if point is None:
        points, triangles = shape.tessellate(0.1)
        a, b, c = max(([points[k] for k in t] for t in triangles), key=lambda t: (t[1] - t[0]).cross(t[2] - t[0]).Length)
        point = link.Placement.inverse().multVec(_nearest(shape, (a + b + c) / 3)[1])
    normal = _normal(shape, link.Placement.multVec(FreeCAD.Vector(*point)))
    return {"face": face, "nozzle": number, "point": list(point), "area": shape.Area,
            "normal": normal and list(link.Placement.Rotation.inverted().multVec(normal))}


def _nearest(face, point):
    """(distance, nearest point on face) of a point."""
    import Part
    distance, points, _ = face.distToShape(Part.Vertex(point))
    return distance, points[0][0]


def _normal(face, point):
    """Outward direction of face at a point on it; None where it has none (tip of a cone)."""
    try:
        return face.normalAt(*face.Surface.parameter(point))
    except Exception:
        return None


FACE_SAME = 0.05  # mm; a stored point this close to a face lies on it
FACE_DIRECTION = 0.99  # cosine between the old and the new direction of a face that count as the same (8 degrees)


def located_faces(link):
    """face_nozzles with the names the faces have now. The original may have changed and FreeCAD numbers faces anew
    then. The face is the one through the stored point, facing the same way. If there is none (the part got higher, a
    hole was drilled right there): the nearest one facing the same way and of similar size, marked "moved" as that is
    a guess. Else the entry is marked "lost"."""
    import Part
    out = []
    for entry in face_nozzles(link):
        entry.pop("lost", None)
        child, _, _ = entry["face"].rpartition(".")
        child += "." if child else ""
        try:
            faces = {f"{child}Face{i}": f for i, f in enumerate(Part.getShape(link, child).Faces, start=1)}
        except Exception:  # the part of the assembly is gone
            faces = {}
        if "area" not in entry:  # from before this search existed: only the name is known
            out.append(entry if entry["face"] in faces else {**entry, "lost": True})
            continue
        point = link.Placement.multVec(FreeCAD.Vector(*entry["point"]))
        normal = entry["normal"] and link.Placement.Rotation.multVec(FreeCAD.Vector(*entry["normal"]))
        best = None
        for face in sorted(faces, key=lambda f: f != entry["face"]):  # the old name first: mostly nothing changed
            similar = 0.5 < faces[face].Area / entry["area"] < 2
            distance, on_face = _nearest(faces[face], point)
            if best is not None and distance >= best[0]:
                continue
            here = _normal(faces[face], on_face)
            if normal and here and normal.dot(here) < FACE_DIRECTION:
                continue
            if distance > FACE_SAME and not similar:
                continue
            best = distance, face
            if distance <= FACE_SAME:
                break
        if best is None:
            out.append({**entry, "lost": True})
        elif best[0] > FACE_SAME:
            out.append({**_face_entry(link, best[1], entry["nozzle"]), "moved": True})
        else:
            area = faces[best[1]].Area
            out.append({**entry, "face": best[1], "area": entry["area"] if abs(area - entry["area"]) < 1e-3 else area})
    return out


def update_faces(link):
    """Store the names the colored faces have now; returns the numbers of the nozzles of faces that were found again
    only by guess and of those that are gone since the last call."""
    import json
    old, new = face_nozzles(link), located_faces(link)
    moved = [f["nozzle"] for f in new if f.pop("moved", False)]
    lost = [b["nozzle"] for a, b in zip(old, new) if "lost" in b and "lost" not in a]
    if new != old:
        link.FaceNozzles = json.dumps(new)
    return moved, lost


def face_shape(link, face):
    """Face of a model ("Face6", in an App::Part "Child.Face6") as placed on the plate."""
    import Part
    return Part.getShape(link, face, needSubElement=True)


def picked_face(link, sub, point):
    """(name for set_face_nozzle, point on the face) of the face clicked on a model, else None (edge, corner, mesh,
    tree). sub: the sub-name the selection reports, point: clicked in the 3D view."""
    path = sub.split(".")
    if hasattr(link.LinkedObject, "Mesh") or not path[-1].startswith("Face"):
        return None
    if link.Name in path:
        path = path[path.index(link.Name) + 1:]
    # a single object (also a Body) counts by its own shape: naming a feature in it would miss later features
    face = path[-1] if link.LinkedObject.isDerivedFrom("Part::Feature") else ".".join(path)
    _, nearest = _nearest(face_shape(link, face), FreeCAD.Vector(*point))  # the click hits the display mesh
    return face, link.Placement.inverse().multVec(nearest)


def nozzles_used(link):
    """Numbers of all nozzles that print a model: its own and those of its colored faces."""
    return {nozzle(link)} | {f["nozzle"] for f in face_nozzles(link) if "lost" not in f}


def plate_links(plate):
    """Model links on plate that still have their original."""
    return [o for o in models_folder(plate).Group if getattr(o, "LinkedObject", None) is not None]


def drop_to_plate(link):
    """Move link up or down so its lowest point lies on the plate (Z = 0); X, Y and rotation stay."""
    box = _bound_box(link)
    if box.isValid() and abs(box.ZMin) > 1e-6:  # tolerance also stops the observer from re-triggering itself
        placement = link.Placement
        placement.Base.z -= box.ZMin
        link.Placement = placement


def set_auto_drop(link, on):
    """Switch auto-drop for one model; stored on the link so it is saved with the document."""
    if "AutoDrop" not in link.PropertiesList:
        link.addProperty("App::PropertyBool", "AutoDrop", "FDM", "Keep the lowest point on the build plate")
    link.AutoDrop = on
    if on:
        drop_to_plate(link)


class _AutoDropObserver:
    """Drops models with AutoDrop back onto the plate whenever they are moved or rotated."""

    def slotChangedObject(self, obj, prop):
        # also on switching AutoDrop on in the property editor
        if prop in ("Placement", "AutoDrop") and getattr(obj, "AutoDrop", False) and not _in_edit(obj):
            drop_to_plate(obj)


def _in_edit(obj):
    """True while obj is being moved with the dragger; the drop then follows when editing ends (FDMGui)."""
    if not FreeCAD.GuiUp:
        return False
    import FreeCADGui
    gui_doc = FreeCADGui.getDocument(obj.Document.Name)
    vp = gui_doc.getInEdit() if gui_doc else None
    return vp is not None and vp.Object is obj


_auto_drop_observer = None


def install_auto_drop():
    global _auto_drop_observer
    if _auto_drop_observer is None:
        _auto_drop_observer = _AutoDropObserver()
        FreeCAD.addDocumentObserver(_auto_drop_observer)


def uninstall_auto_drop():
    global _auto_drop_observer
    if _auto_drop_observer is not None:
        FreeCAD.removeDocumentObserver(_auto_drop_observer)
        _auto_drop_observer = None


def model_sources(job):
    """Originals referenced by the links on all build plates."""
    return [link.LinkedObject
            for plate in plates(job)
            for link in models_folder(plate).Group
            if getattr(link, "LinkedObject", None) is not None]


# (document name, object name) of originals hidden by hide_sources(); only these get shown again,
# so an original the user had hidden before stays hidden
_hidden_by_us = set()


def hide_sources():
    """Hide the originals of all model links in all open documents."""
    for doc in FreeCAD.listDocuments().values():
        job = get_job(doc)
        if job is None:
            continue
        for source in model_sources(job):
            if source.Visibility:
                source.Visibility = False
                _hidden_by_us.add((doc.Name, source.Name))


def show_sources():
    """Show again the originals that hide_sources() hid."""
    docs = FreeCAD.listDocuments()
    for doc_name, obj_name in _hidden_by_us:
        doc = docs.get(doc_name)
        obj = doc.getObject(obj_name) if doc else None
        if obj is not None:  # document closed or object deleted in the meantime
            obj.Visibility = True
    _hidden_by_us.clear()
