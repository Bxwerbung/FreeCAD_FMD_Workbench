"""Slicer stages with a cache per build plate. No GUI.

Fine stages: layers -> walls -> cut -> edit -> infill -> support -> paths -> gcode. "cut" makes skins, overhangs and
bridges, "edit" applies the region overrides of the plate and ends the Boolean pattern view, "paths" ends the sliced view (skirt/brim, ironing); each stage adds to a copy of the
layers of the stage before, so every cached stage keeps its own state.
settings = (printer, process, filament), as FDMGui._slice_settings returns them. A run with other settings than
the cached ones drops only the stages from the earliest one a changed field affects (FIELD_STAGE).
shortcut: results only live in RAM, a reopened document is sliced again; store them in the file if that gets slow.
"""
import copy
import dataclasses

STAGES = ["layers", "walls", "cut", "edit", "infill", "support", "paths", "gcode"]
VIEW_ENDS = ["edit", "paths", "gcode"]  # last stage of each stage view; manual Slice runs to the next of them
results = {}  # plate.Name -> {stage: result}; gcode: text, the others: list of FDMSlicer.Layer
_used = {}    # plate.Name -> settings the cached results were made with
voxel = True  # skins and overhangs on the voxel raster (fast) or exact (FDMSlicer.cut_analyse); set by the toolbar
_used_voxel = {}  # plate.Name -> voxel the cached results were made with
listeners = []  # callables run after the cache changed (toolbar stage bar)

# process field -> first stage it changes; fields not listed use their section's entry in SECTION_STAGE
FIELD_STAGE = {"wall_loops": "walls", "top_shell_layers": "cut", "bottom_shell_layers": "cut",
               "support_threshold_angle": "cut", "seam_position": "gcode", "ironing_type": "paths"}
SECTION_STAGE = {"quality": "layers", "strength": "infill", "speed": "gcode", "support": "support",
                 "multimaterial": "gcode", "others": "paths"}


def _copy_layers(layers):
    """Copies of the layers whose lists can grow without touching the originals."""
    out = []
    for layer in layers:
        new = copy.copy(layer)
        for f in dataclasses.fields(layer):
            value = getattr(layer, f.name)
            if isinstance(value, list):
                setattr(new, f.name, list(value))
        out.append(new)
    return out


def _slicer(name):
    def stage(plate, settings, before):
        import FDMSlicer
        return getattr(FDMSlicer, name)(_copy_layers(before), settings[1])
    return stage


def _layers(plate, settings, _):
    import FDMSlicer
    return FDMSlicer.cut_layers(plate, settings[1])


def _gcode(plate, settings, layers):
    import FDMGcode
    import FDMJob
    printer, process, filament = settings
    edits = {}
    for e in FDMJob.path_edits(plate):
        edits.setdefault(e["layer"], {})[(e["from"], e["index"])] = e
    return FDMGcode.make_gcode(layers, process, printer, filament, edits)


def _edit(plate, settings, before):
    import FDMJob
    import FDMSlicer
    return FDMSlicer.apply_overrides(_copy_layers(before), FDMJob.region_overrides(plate))


def _cut(plate, settings, before):
    import FDMSlicer
    return FDMSlicer.cut_analyse(_copy_layers(before), settings[1], voxel)


_RUN = {"layers": _layers, "walls": _slicer("cut_walls"), "cut": _cut, "edit": _edit,
        "infill": _slicer("path_infill"), "support": _slicer("path_support"), "paths": _slicer("path_extras"),
        "gcode": _gcode}


def first_changed(old, new):
    """Earliest stage that settings new change against old (None: nothing changed)."""
    if old is None:
        return None
    stages = []
    if old[0] != new[0] or old[2] != new[2]:  # printer, filament: only the G-code uses them
        stages.append("gcode")
    for section in SECTION_STAGE:
        a, b = getattr(old[1], section, None), getattr(new[1], section, None)
        if a == b:
            continue
        for f in dataclasses.fields(b) if dataclasses.is_dataclass(b) else []:
            if getattr(a, f.name, None) != getattr(b, f.name):
                stages.append(FIELD_STAGE.get(f.name, SECTION_STAGE[section]))
    return min(stages, key=STAGES.index) if stages else None


def run(plate, upto, settings):
    """Result of stage upto; earlier stages are computed only when not cached with the same settings."""
    changed = first_changed(_used.get(plate.Name), settings)
    if _used_voxel.get(plate.Name, voxel) != voxel:  # the other analysis: contours and walls stay
        changed = min(changed or "cut", "cut", key=STAGES.index)
    if changed is not None:
        invalidate(plate, changed)
    _used[plate.Name] = copy.deepcopy(settings)
    _used_voxel[plate.Name] = voxel
    done = results.setdefault(plate.Name, {})
    previous = None
    for stage in STAGES[:STAGES.index(upto) + 1]:
        if stage not in done:
            done[stage] = _RUN[stage](plate, settings, previous)
        previous = done[stage]
    _notify()
    return previous


def _notify():
    for listener in listeners:
        listener()


def computed_view(plate):
    """Index into ["model"] + VIEW_ENDS of the last view whose stages are all cached (0: only the model)."""
    done = results.get(plate.Name, {}) if plate is not None else {}
    return max([0] + [i + 1 for i, s in enumerate(VIEW_ENDS) if s in done])


def last_done(plate, upto):
    """Latest cached stage up to upto (None if none), e.g. what the sliced view can show in manual mode."""
    done = results.get(plate.Name, {})
    return next((s for s in reversed(STAGES[:STAGES.index(upto) + 1]) if s in done), None)


def next_stage(plate, settings, ends=STAGES):
    """Compute up to the first stage of ends not cached yet (the last one if all are) and return its name.
    ends=VIEW_ENDS steps a whole view at a time, the default one fine stage."""
    done = results.get(plate.Name, {})
    stage = next((s for s in ends if s not in done), ends[-1])
    run(plate, stage, settings)
    return stage


def invalidate(plate=None, from_stage=None):
    """Forget the results of plate (all plates if None) from stage from_stage on (all stages if None)."""
    if plate is None:
        results.clear()
        _used.clear()
    elif from_stage is None:
        results.pop(plate.Name, None)
        _used.pop(plate.Name, None)
    else:
        done = results.get(plate.Name, {})
        for stage in STAGES[STAGES.index(from_stage):]:
            done.pop(stage, None)
    _notify()


PROP_STAGE = {"RegionOverrides": "edit", "PathEdits": "gcode"}  # plate property -> first stage its change affects (others: all)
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
                invalidate(plate, PROP_STAGE.get(prop) if o is obj else None)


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
