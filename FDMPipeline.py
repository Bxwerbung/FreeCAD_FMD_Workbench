"""Slicer stages with a cache per build plate: cut -> paths -> gcode. No GUI.

settings = (printer, process, filament), as FDMGui._slice_settings returns them.
shortcut: results only live in RAM, a reopened document is sliced again; store them in the file if that gets slow.
"""
import copy

STAGES = ["cut", "paths", "gcode"]
results = {}  # plate.Name -> {stage: result}; cut/paths: list of FDMSlicer.Layer, gcode: text


def _cut(plate, settings, _):
    import FDMSlicer
    return FDMSlicer.cut_stage(plate, settings[1])


def _paths(plate, settings, cut):
    import FDMSlicer
    layers = [copy.copy(layer) for layer in cut]  # the cut view keeps its own layers
    for layer in layers:
        layer.pre = list(layer.pre)
    return FDMSlicer.path_stage(layers, settings[1])


def _gcode(plate, settings, layers):
    import FDMGcode
    printer, process, filament = settings
    return FDMGcode.make_gcode(layers, process, printer, filament)


_RUN = {"cut": _cut, "paths": _paths, "gcode": _gcode}


def run(plate, upto, settings):
    """Result of stage upto; earlier stages are computed only when not cached."""
    done = results.setdefault(plate.Name, {})
    previous = None
    for stage in STAGES[:STAGES.index(upto) + 1]:
        if stage not in done:
            done[stage] = _RUN[stage](plate, settings, previous)
        previous = done[stage]
    return previous


def next_stage(plate, settings):
    """Compute the first stage not cached yet (the last one if all are) and return its name."""
    done = results.get(plate.Name, {})
    stage = next((s for s in STAGES if s not in done), STAGES[-1])
    run(plate, stage, settings)
    return stage


def invalidate(plate=None):
    """Forget the results of plate, or of all plates."""
    if plate is None:
        results.clear()
    else:
        results.pop(plate.Name, None)


NO_EFFECT = {"Visibility", "Label", "Label2"}  # properties that do not change the print; views toggle Visibility


class _ModelObserver:
    """Forgets a plate's results when it, one of its model links or a linked original changes."""

    def slotChangedObject(self, obj, prop):
        import FDMJob
        if prop in NO_EFFECT or prop.startswith("_"):  # _GroupTouched follows every Visibility change
            return
        for o in [obj] + obj.InListRecursive:  # InList: the links pointing at a changed original
            plate = FDMJob.plate_of(o)
            if plate is not None:
                invalidate(plate)


_observer = None


def install_observer():
    import FreeCAD
    global _observer
    if _observer is None:
        _observer = _ModelObserver()
        FreeCAD.addDocumentObserver(_observer)


def uninstall_observer():
    import FreeCAD
    global _observer
    if _observer is not None:
        FreeCAD.removeDocumentObserver(_observer)
        _observer = None
