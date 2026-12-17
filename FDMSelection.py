"""Whole-object selection for models on build plates.

The FDM workbench positions and rotates models, so clicking a face, edge or vertex of a
model link selects the whole link instead of the sub-element.
"""
import FDMJob


def _is_model_link(obj):
    return obj is not None and obj.TypeId == "App::Link" and FDMJob.plate_of(obj) is not None


def model_link(doc, obj_name, sub):
    """Model link on a build plate that the unresolved pick (obj_name, sub) lies in, else None."""
    names = [obj_name] + sub.split(".")[:-1]  # drop the element name (or the empty end of "Link.")
    return next((o for o in map(doc.getObject, names) if _is_model_link(o)), None)


def whole_object(doc, obj_name, sub):
    """Selection to use instead of (obj_name, sub), or None if nothing needs to change.

    sub is FreeCAD's sub-name: an optional object path ending in an element, e.g. "Face3"
    or "Pad.Face3" or "Body.Pad.Edge2". Returns (obj_name, sub_up_to_the_link).
    """
    if not sub or sub.endswith("."):
        return None  # already a whole object, no element picked
    path = sub.split(".")[:-1]  # drop the element name
    names = [obj_name] + path
    for i, name in enumerate(names):
        if _is_model_link(doc.getObject(name)):
            # keep the path down to the link so FreeCAD still knows where it sits in the tree
            return obj_name, "".join(n + "." for n in names[1:i + 1])
    return None


on_pick = None  # while set (FDMGui.pick_faces): called with (link, sub, point) instead of selecting the whole model


class _Observer:
    """Replaces sub-element picks on model links with the whole link while the workbench is active."""

    def addSelection(self, doc_name, obj_name, sub, pnt):
        import FreeCAD
        from PySide import QtCore
        doc = FreeCAD.getDocument(doc_name)
        if on_pick is not None:
            link = model_link(doc, obj_name, sub)
            if link is not None:
                QtCore.QTimer.singleShot(0, lambda: on_pick and on_pick(link, sub, pnt))
            return
        target = whole_object(doc, obj_name, sub)
        if target is None:
            return
        # changing the selection inside the callback re-enters the observer; do it right after
        QtCore.QTimer.singleShot(0, lambda: _reselect(doc_name, obj_name, sub, *target))


def _reselect(doc_name, obj_name, sub, new_obj_name, new_sub):
    import FreeCADGui as Gui
    Gui.Selection.removeSelection(doc_name, obj_name, sub)
    Gui.Selection.addSelection(doc_name, new_obj_name, new_sub)


_observer = None


def install():
    global _observer
    if _observer is None:
        import FreeCADGui as Gui
        _observer = _Observer()
        Gui.Selection.addObserver(_observer, 0)  # 0 = unresolved: the default reports the original, not the link


def uninstall():
    global _observer
    if _observer is not None:
        import FreeCADGui as Gui
        Gui.Selection.removeObserver(_observer)
        _observer = None
