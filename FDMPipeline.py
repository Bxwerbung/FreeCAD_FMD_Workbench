"""Slicer stages with a cache per build plate. No GUI.

Fine stages: layers -> pattern -> edit -> walls -> infill -> support -> paths -> gcode. "pattern" splits every layer
into regions (inner area, skins, overhangs, bridges), "edit" applies the region overrides of the plate and ends the
Boolean pattern view, "walls" makes the wall loops of the (edited) pattern, "paths" ends the sliced view (skirt/brim,
ironing); each stage adds to a copy of the layers of the stage before, so every cached stage keeps its own state.
settings = (printer, process, filaments), as FDMGui._slice_settings returns them (filaments: one per nozzle). A run with other settings than
the cached ones drops only the stages from the earliest one a changed field affects (FIELD_STAGE).
shortcut: results only live in RAM, a reopened document is sliced again; store them in the file if that gets slow.
"""
import copy
import dataclasses

STAGES = ["layers", "pattern", "edit", "walls", "infill", "support", "paths", "gcode"]
VIEW_ENDS = ["edit", "paths", "gcode"]  # last stage of each stage view; manual Slice runs to the next of them
results = {}  # plate.Name -> {stage: result}; gcode: text, the others: list of FDMSlicer.Layer
_used = {}    # plate.Name -> settings the cached results were made with
voxel = True  # skins and overhangs on the voxel raster (fast) or exact (FDMSlicer.cut_analyse); set by the toolbar
_used_voxel = {}  # plate.Name -> voxel the cached results were made with
listeners = []  # callables run after the cache changed (toolbar stage bar, model colors)
_edit_used = {}  # plate.Name -> region overrides and layer sketches the cached "edit" stage was made with
_before_edit = {}  # plate.Name -> {"overrides", "walls", "infill", "support"} from before the last override change

# process field -> first stage it changes; fields not listed use their section's entry in SECTION_STAGE
FIELD_STAGE = {"wall_loops": "pattern", "top_shell_layers": "pattern", "bottom_shell_layers": "pattern",
               "support_threshold_angle": "pattern", "seam_position": "gcode", "ironing_type": "paths"}
SECTION_STAGE = {"quality": "layers", "strength": "infill", "speed": "gcode", "support": "support",
                 "multimaterial": "paths", "others": "paths"}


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


def _paths(plate, settings, before):
    import FDMSlicer
    return FDMSlicer.path_extras(_copy_layers(before), settings[1], getattr(settings[0], "dimensions", None))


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


def _changes_by_hand(plate):
    """Region overrides and layer sketches of plate (the latter with "z"), everything "edit" applies."""
    import FDMJob
    return FDMJob.region_overrides(plate) + FDMJob.sketch_regions(plate)


def _edit(plate, settings, before):
    import FDMSlicer
    changes = _edit_used[plate.Name] = _changes_by_hand(plate)
    layers = FDMSlicer.apply_overrides(_copy_layers(before), [o for o in changes if "z" not in o], settings[1])
    return FDMSlicer.apply_sketches(layers, [o for o in changes if "z" in o], settings[1])


def _override_changes(plate, layers):
    """(layers whose overrides changed, whether an overhang override changed) since the results kept in
    _before_edit, or None when there are none to compare with."""
    import FDMSlicer
    kept = _before_edit.get(plate.Name)
    if kept is None:
        return None
    old, new = kept["overrides"], _edit_used[plate.Name]
    changed = [o for o in old if o not in new] + [o for o in new if o not in old]
    overhang = any(o.get("from") in FDMSlicer.OVERHANG_KINDS or o.get("kind") in FDMSlicer.OVERHANG_KINDS
                   for o in changed)
    return {i for o in changed for i in FDMSlicer.override_layers(layers, o)}, overhang


def _partly(name, field, stage):
    """Stage that after a region override change only redoes the layers it touches; the others keep field
    from the stage's result before the change."""
    def run(plate, settings, before):
        import FDMSlicer
        layers, changes = _copy_layers(before), _override_changes(plate, before)
        if changes is None:
            return getattr(FDMSlicer, name)(layers, settings[1])
        old = _before_edit[plate.Name][stage]
        for i, layer in enumerate(layers):
            if i not in changes[0]:
                setattr(layer, field, list(getattr(old[i], field)))
        return getattr(FDMSlicer, name)(layers, settings[1], only=changes[0])
    return run


def _support(plate, settings, before):
    """Support; after a region override change that leaves the overhangs alone the old support is kept
    (it only depends on the overhangs and the contours)."""
    import FDMSlicer
    layers, changes = _copy_layers(before), _override_changes(plate, before)
    kept = _before_edit.get(plate.Name)
    if changes is None or changes[1] or kept["support"] is None:
        return FDMSlicer.path_support(layers, settings[1])
    infill, support = kept["infill"], kept["support"]
    for layer, a, b in zip(layers, infill, support):
        layer.support = b.support
        layer.paths += b.paths[len(a.paths):]  # what the support stage added after the infill
    return layers


def _pattern(plate, settings, before):
    import FDMSlicer
    return FDMSlicer.cut_analyse(FDMSlicer.cut_inner(_copy_layers(before), settings[1]), settings[1], voxel)


_RUN = {"layers": _layers, "pattern": _pattern, "edit": _edit, "walls": _partly("cut_walls", "walls", "walls"),
        "infill": _partly("path_infill", "paths", "infill"), "support": _support, "paths": _paths,
        "gcode": _gcode}


def first_changed(old, new):
    """Earliest stage that settings new change against old (None: nothing changed)."""
    if old is None:
        return None
    stages = []
    if old[0] != new[0] or old[2] != new[2]:  # printer, filament: only the G-code uses them
        stages.append("gcode")
        if getattr(old[0], "dimensions", None) != getattr(new[0], "dimensions", None):
            stages.append("paths")  # place of the prime tower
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
        changed = min(changed or "pattern", "pattern", key=STAGES.index)
    if changed is not None:
        invalidate(plate, changed)
    # compared here too: the observer is off while another workbench edits a layer sketch
    if "edit" in results.get(plate.Name, {}) and _edit_used.get(plate.Name) != _changes_by_hand(plate):
        invalidate(plate, "edit")
    _used[plate.Name] = copy.deepcopy(settings)
    _used_voxel[plate.Name] = voxel
    done = results.setdefault(plate.Name, {})
    previous = None
    for stage in STAGES[:STAGES.index(upto) + 1]:
        if stage not in done:
            done[stage] = _RUN[stage](plate, settings, previous)
        previous = done[stage]
    notify()
    return previous


def notify():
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
        _before_edit.clear()
    elif from_stage is None:
        results.pop(plate.Name, None)
        _used.pop(plate.Name, None)
        _before_edit.pop(plate.Name, None)
    else:
        done = results.get(plate.Name, {})
        if from_stage == "edit":  # a region override: keep walls, infill and support to reuse unchanged layers
            if "infill" in done and plate.Name in _edit_used:
                _before_edit[plate.Name] = {"overrides": _edit_used[plate.Name], "walls": done["walls"],
                                            "infill": done["infill"], "support": done.get("support")}
        elif STAGES.index(from_stage) <= STAGES.index("support"):
            _before_edit.pop(plate.Name, None)
        for stage in STAGES[STAGES.index(from_stage):]:
            done.pop(stage, None)
    notify()


# plate property -> first stage its change affects (others: all); Group: a folder for layer sketches, the models
# are in a folder of their own
PROP_STAGE = {"RegionOverrides": "edit", "PathEdits": "gcode", "Group": "edit"}
# layer sketch properties that change the print; the Shape follows every edit of the geometry on recompute
SKETCH_PROPS = {"Shape", "Placement", "RegionKind", "ZFrom", "ZTo", "Density", "BridgeAngle"}
# properties that do not change the print; views toggle Visibility and ColoredElements (how colored faces look)
NO_EFFECT = {"Visibility", "Label", "Label2", "ColoredElements"}


class _ModelObserver:
    """Forgets a plate's results when it, one of its model links or a linked original changes."""

    def slotChangedObject(self, obj, prop):
        import FDMJob
        if prop in NO_EFFECT or prop.startswith("_"):  # _GroupTouched follows every Visibility change
            return
        role = FDMJob.kind(obj)
        if role in ("Sketch", "Sketches"):
            plate = FDMJob.plate_of(obj)
            if plate is not None and prop in (SKETCH_PROPS if role == "Sketch" else {"Group"}):
                invalidate(plate, "edit")
            return
        if role == "Plate":
            invalidate(obj, PROP_STAGE.get(prop))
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
