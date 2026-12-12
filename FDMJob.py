"""FDM job structure in the document: job -> build plates -> "Modelle" folder -> links to the models.

The models stay where they are; the job only holds an App::Link. Changes to the
original show up through the link right away (like a PartDesign Body's BaseFeature).
"""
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


def get_or_create_job(doc, view_provider=None):
    """Return the job, creating it if needed; a job without plates gets the first one."""
    job = get_job(doc)
    if job is None:
        job = doc.addObject("App::DocumentObjectGroupPython", JOB_NAME)
        job.Label = "FDM Job"
        if view_provider is not None and FreeCAD.GuiUp:
            job.ViewObject.Proxy = view_provider
    if not plates(job):
        add_plate(job)
    return job


def plates(job):
    return [o for o in job.Group if kind(o) == "Plate"]


def add_plate(job):
    doc = job.Document
    plate = doc.addObject("App::DocumentObjectGroup", "FDM_Plate")
    plate.Label = f"Druckplatte {len(plates(job)) + 1}"
    _mark(plate, "Plate")
    models = doc.addObject("App::DocumentObjectGroup", "FDM_Models")
    models.Label = "Modelle"
    _mark(models, "Models")
    plate.addObject(models)
    job.addObject(plate)
    return plate


def models_folder(plate):
    return next(o for o in plate.Group if kind(o) == "Models")


def _parents(obj):
    """obj and every group containing it, innermost first.
    Groups instead of InList: InList also contains links that merely point at obj."""
    while obj is not None:
        yield obj
        obj = obj.getParentGroup()


def plate_of(obj):
    """Build plate obj belongs to (the plate, its models folder or a link inside), else None."""
    return next((o for o in _parents(obj) if kind(o) == "Plate"), None)


def can_be_model(obj, job):
    """Only objects with a shape that are not themselves inside the job."""
    return hasattr(obj, "Shape") and job not in _parents(obj)


def add_model(plate, source):
    link = plate.Document.addObject("App::Link", "FDM_ModelLink")
    link.setLink(source)
    link.Label = source.Label
    models_folder(plate).addObject(link)
    return link
