# Commands of the MeineWerkbank workbench.
import os
import FreeCAD
import FreeCADGui as Gui

import FDMJob
import FDMSlicer
from FDMi18n import tr

ICON_PATH = os.path.join(FreeCAD.getUserAppDataDir(), "Mod", "MeineWerkbank", "icon.png")


class FDMJobViewProvider:
    # Gibt das Icon fÃ¼r den FDM-Job-Ordner im Baum zurÃ¼ck
    def getIcon(self):
        return ICON_PATH

    def doubleClicked(self, vobj):
        # wie Sketch -> Sketcher: Doppelklick auf den Job Ã¶ffnet die FDM-Werkbank
        Gui.activateWorkbench("FDM")
        # ist die Werkbank schon aktiv, lÃ¤uft Activated() nicht erneut; geschlossene Leisten deshalb hier Ã¶ffnen
        import FDMPanel  # erst hier: FDMPanel importiert FDMGui
        FDMPanel.show_panel()
        return True  # True = Doppelklick erledigt, FreeCAD macht nichts weiter

    # Proxy hat keinen Zustand; ohne diese beiden versucht FreeCAD beim Speichern die Instanz zu serialisieren
    def dumps(self):
        return None

    def loads(self, state):
        return None


# key for the active build plate, like "pdbody" for the active PartDesign Body
ACTIVE_PLATE_KEY = "fdmplate"


def active_plate():
    doc = Gui.ActiveDocument
    view = doc.ActiveView if doc else None
    if view is None or not hasattr(view, "getActiveObject"):
        return None  # e.g. a non-3D view is in front
    return view.getActiveObject(ACTIVE_PLATE_KEY)


def set_active_plate(plate):
    """Make plate the active build plate (highlighted in the tree); None clears it."""
    doc = Gui.ActiveDocument
    view = doc.ActiveView if doc else None
    if view is not None and hasattr(view, "setActiveObject"):
        view.setActiveObject(ACTIVE_PLATE_KEY, plate)
    _show_active(plate)


def _show_active(plate):
    """Show only the models of the active plate (all of them if none is active) and name it on the grid."""
    import FDMPlate
    job = FDMJob.get_job(FreeCAD.ActiveDocument)
    if job is None:
        return
    for p in FDMJob.plates(job):
        FDMJob.models_folder(p).ViewObject.Visibility = plate is None or p is plate
    FDMPlate.set_label(FDMJob.plate_caption(plate) if plate is not None else "")
    if _boxes:  # toolbar is up: stage bar and view follow the new active plate
        show_stage_view()


class FDMPlateViewProvider:
    def doubleClicked(self, vobj):
        # toggle like a PartDesign Body: activate, or deactivate if already active
        plate = vobj.Object
        set_active_plate(None if active_plate() is plate else plate)
        return True

    def updateData(self, obj, prop):
        import FDMPipeline
        if prop not in FDMPipeline.NO_EFFECT and not prop.startswith("_"):
            FDMPipeline.invalidate(obj, FDMPipeline.PROP_STAGE.get(prop))
        # keep the grid text in step when the active plate is renamed
        if prop == "Label" and active_plate() is obj:
            import FDMPlate
            FDMPlate.set_label(FDMJob.plate_caption(obj))

    # no state to store; see FDMJobViewProvider
    def dumps(self):
        return None

    def loads(self, state):
        return None


class HalloCommand:
    def GetResources(self):
        return {"MenuText": tr("cmd.hallo.menu"), "ToolTip": tr("cmd.hallo.tooltip")}

    def IsActive(self):
        return True

    def Activated(self):
        FreeCAD.Console.PrintMessage("MeineWerkbank: Hallo aus dem Testbefehl\n")


class FDMNewJobCommand:
    def GetResources(self):
        return {"MenuText": tr("cmd.newjob.menu"), "ToolTip": tr("cmd.newjob.tooltip")}

    def IsActive(self):
        return True

    def Activated(self):
        doc = FreeCAD.ActiveDocument or FreeCAD.newDocument("FDM")
        job = FDMJob.get_or_create_job(doc, FDMJobViewProvider(), FDMPlateViewProvider())
        doc.recompute()
        if active_plate() is None:
            set_active_plate(FDMJob.plates(job)[0])


class FDMAddPlateCommand:
    def GetResources(self):
        return {"MenuText": tr("cmd.addplate.menu"), "ToolTip": tr("cmd.addplate.tooltip")}

    def IsActive(self):
        return FDMJob.get_job(FreeCAD.ActiveDocument) is not None

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        plate = FDMJob.add_plate(FDMJob.get_job(doc), FDMPlateViewProvider())
        doc.recompute()
        set_active_plate(plate)  # a new plate is where the next models go


class FDMAddModelCommand:
    """Put the selected objects as links into a build plate's models folder.
    Target plate: the selected plate (or something inside it), else the active one, else the first."""

    def GetResources(self):
        return {"MenuText": tr("cmd.addmodel.menu"), "ToolTip": tr("cmd.addmodel.tooltip")}

    def IsActive(self):
        return FDMJob.get_job(FreeCAD.ActiveDocument) is not None and bool(Gui.Selection.getSelection())

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        job = FDMJob.get_job(doc)
        selection = Gui.Selection.getSelection()
        plate = FDMJob.target_plate(job, selection, active_plate())
        sources = [o for o in selection if FDMJob.can_be_model(o, job)]
        if not sources:
            FreeCAD.Console.PrintWarning("FDM: " + tr("msg.no_model") + "\n")
            return
        FDMJob.add_models(plate, sources)
        if Gui.activeWorkbench().name() == "FDM":
            FDMJob.hide_sources()  # the new originals as well, like on activating the workbench
        doc.recompute()


class FDMImportModelCommand:
    """Load STL, 3MF, STEP, ... files and put them on a build plate; target plate as for FDM_AddModel."""

    def GetResources(self):
        return {"MenuText": tr("cmd.importmodel.menu"), "ToolTip": tr("cmd.importmodel.tooltip")}

    def IsActive(self):
        return FDMJob.get_job(FreeCAD.ActiveDocument) is not None

    def Activated(self):
        from PySide import QtGui
        patterns = " ".join("*" + ext for ext in FDMJob.IMPORTERS)
        paths, _ = QtGui.QFileDialog.getOpenFileNames(Gui.getMainWindow(), tr("cmd.importmodel.menu"),
                                                      "", f"{tr('cmd.importmodel.filter')} ({patterns})")
        if not paths:
            return
        doc = FreeCAD.ActiveDocument
        job = FDMJob.get_job(doc)
        plate = FDMJob.target_plate(job, Gui.Selection.getSelection(), active_plate())
        sources = []  # of all files: parts of one model in several STL files stay together
        for path in paths:
            try:
                sources += FDMJob.import_file(doc, path)
            except Exception as e:  # a broken file must not stop the others
                FreeCAD.Console.PrintError(f"FDM: {path}: {e}\n")
        FDMJob.add_models(plate, sources)
        if Gui.activeWorkbench().name() == "FDM":
            FDMJob.hide_sources()
        doc.recompute()


def selected_models():
    """Selected model links on build plates (whole objects, see FDMSelection)."""
    import FDMSelection
    links = []
    for sel in Gui.Selection.getSelectionEx("", 0):  # 0 = unresolved, see FDMSelection.install
        for sub in sel.SubElementNames or [""]:
            link = FDMSelection.model_link(sel.Document, sel.ObjectName, sub)
            if link is not None and link not in links:
                links.append(link)
    return links


def _tick(name, on):
    """Set the tick of a checkable command without running it."""
    command = Gui.Command.get(name)
    for action in command.getAction() if command else []:
        if action.isChecked() != on:
            action.blockSignals(True)  # setChecked would otherwise run Activated
            action.setChecked(on)
            action.blockSignals(False)


class FDMAutoDropCommand:
    """Checkbox in the context menu: auto-drop for the selected models; ticked when all of them have it."""

    def GetResources(self):
        return {"MenuText": tr("cmd.autodrop.menu"), "ToolTip": tr("cmd.autodrop.tooltip"), "Checkable": False}

    def IsActive(self):
        # FreeCAD polls this, also before showing a menu: keep the tick in step with the selection
        models = selected_models()
        _tick("FDM_AutoDrop", bool(models) and all(getattr(m, "AutoDrop", False) for m in models))
        return bool(models)

    def Activated(self, checked):
        # use the value passed in: FreeCAD runs IsActive first, which resets the tick to the old state
        for model in selected_models():
            FDMJob.set_auto_drop(model, bool(checked))
        FreeCAD.ActiveDocument.recompute()


def nozzle_menu(used, choose):
    """Menu with every nozzle of the chosen printer (color, filament); calls choose(number). used: set of the numbers
    in use now."""
    from PySide import QtGui, QtWidgets
    menu = QtWidgets.QMenu(Gui.getMainWindow())
    for i, nozzle in enumerate(_printer().nozzles, start=1):
        pixmap = QtGui.QPixmap(16, 16)
        pixmap.fill(QtGui.QColor(nozzle.color))
        action = menu.addAction(QtGui.QIcon(pixmap), tr("nozzle.entry", i=i, filament=nozzle.loaded_filament))
        if used == {i}:
            menu.setDefaultAction(action)  # bold: the nozzle used now
        action.triggered.connect(lambda _=False, n=i: choose(n))
    return menu


class FDMNozzleCommand:
    """Choose the nozzle (and with it filament and color) that prints the selected models."""

    def GetResources(self):
        return {"MenuText": tr("cmd.nozzle.menu"), "ToolTip": tr("cmd.nozzle.tooltip")}

    def IsActive(self):
        return bool(selected_models())

    def Activated(self):
        from PySide import QtGui
        models = selected_models()
        nozzle_menu({FDMJob.nozzle(m) for m in models},
                    lambda n: [FDMJob.set_nozzle(m, n) for m in models]).exec(QtGui.QCursor.pos())


class FDMColorFaceCommand:
    """Switch: while on, clicking a face of a model opens the menu with the nozzle that prints it (Plan H)."""

    def GetResources(self):
        return {"MenuText": tr("cmd.colorface.menu"), "ToolTip": tr("cmd.colorface.tooltip"), "Checkable": False}

    def IsActive(self):
        # the other views show layers, no faces to click
        return FDMJob.get_job(FreeCAD.ActiveDocument) is not None and setting("View") == "model"

    def Activated(self, checked):
        pick_faces(bool(checked))


def face_under_mouse():
    """(link, document name, object name, sub-name, point) of the model face the mouse is on, else None."""
    import FDMSelection
    over = Gui.Selection.getPreselection()
    if setting("View") != "model" or not over.ObjectName or not over.SubElementNames:
        return None
    sub = over.SubElementNames[0]
    link = FDMSelection.model_link(FreeCAD.getDocument(over.DocumentName), over.ObjectName, sub)
    if link is None or not sub.rpartition(".")[2].startswith("Face"):
        return None
    return link, over.DocumentName, over.ObjectName, sub, over.PickedPoints[0]


class FDMColorThisFaceCommand:
    """Context menu of the 3D view: nozzle of the face that was right-clicked, without the switch FDM_ColorFace."""

    face = None  # face_under_mouse when the context menu opened; the mouse is elsewhere when an entry is chosen

    def GetResources(self):
        return {"MenuText": tr("cmd.colorthisface.menu"), "ToolTip": tr("cmd.colorthisface.tooltip")}

    def IsActive(self):
        return self.face is not None

    def Activated(self):
        import FDMSelection
        link, doc, obj, sub, point = self.face
        before, FDMSelection.on_pick = FDMSelection.on_pick, lambda *_: None  # highlight the face, not the model
        try:
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(doc, obj, sub)
            _face_picked(link, sub, point)
        finally:
            FDMSelection.on_pick = before


_escape = None  # event filter that ends picking faces


def pick_faces(on):
    """Start or end picking faces to color; Esc ends it too."""
    import FDMSelection
    from PySide import QtCore, QtWidgets
    global _escape
    app = QtWidgets.QApplication.instance()
    if on and _escape is None:
        class Escape(QtCore.QObject):
            def eventFilter(self, _, event):
                if event.type() == QtCore.QEvent.KeyPress and event.key() == QtCore.Qt.Key_Escape \
                        and app.activePopupWidget() is None:  # else Esc only closes the menu
                    QtCore.QTimer.singleShot(0, lambda: pick_faces(False))
                return False

        _escape = Escape()
        app.installEventFilter(_escape)
        Gui.Selection.clearSelection()
    elif not on and _escape is not None:
        app.removeEventFilter(_escape)
        _escape = None
    FDMSelection.on_pick = _face_picked if on else None
    _tick("FDM_ColorFace", on)


def _face_picked(link, sub, point):
    """Ask for the nozzle of the face just clicked; it stays highlighted until the menu closes."""
    from PySide import QtGui
    if hasattr(link.LinkedObject, "Mesh"):
        FreeCAD.Console.PrintWarning("FDM: " + tr("msg.mesh_faces", model=link.Label) + "\n")
    found = FDMJob.picked_face(link, sub, point)
    if found is not None:
        face, on_face = found
        now = next((f["nozzle"] for f in FDMJob.face_nozzles(link) if f["face"] == face), None)
        menu = nozzle_menu({now}, lambda n: FDMJob.set_face_nozzle(link, face, n, on_face))
        like_model = QtGui.QAction(tr("nozzle.like_model"), menu)
        like_model.triggered.connect(lambda: FDMJob.set_face_nozzle(link, face, None))
        menu.insertAction(menu.actions()[0], like_model)
        if now is None:
            menu.setDefaultAction(like_model)
        menu.exec(QtGui.QCursor.pos())
    Gui.Selection.clearSelection()


def _nozzle_problem(plate, printer):
    """Why plate cannot be sliced with the nozzles its models have; None if it can."""
    links = FDMJob.plate_links(plate)
    missing = [o.Label for o in links if not all(1 <= n <= len(printer.nozzles) for n in FDMJob.nozzles_used(o))]
    if missing:
        return tr("msg.nozzle_missing", models=", ".join(missing), printer=printer.name, count=len(printer.nozzles))
    return None


def _warn(text):
    from PySide import QtWidgets
    QtWidgets.QMessageBox.warning(Gui.getMainWindow(), "FDM", text)


def _blocked(plate, printer):
    """Tell the user about a _nozzle_problem; True if there is one."""
    problem = _nozzle_problem(plate, printer)
    if problem is not None:
        _warn(problem)
    return problem is not None


BED_TOLERANCE = 10.0  # °C the bed temperatures of the filaments on one plate may differ without a warning


def _bed_warning(plate, filaments):
    """Text when the filaments used on plate want clearly different bed temperatures, else None."""
    used = [filaments[n - 1] for n in sorted({n for o in FDMJob.plate_links(plate) for n in FDMJob.nozzles_used(o)})]
    beds = {f"{f.name} ({f.firstlayer_headbed_tmp:.0f} °C)": f.firstlayer_headbed_tmp for f in used}
    if not beds or max(beds.values()) - min(beds.values()) <= BED_TOLERANCE:
        return None
    return tr("msg.bed_temps", filaments=", ".join(beds), bed=f"{max(beds.values()):.0f}")


class _ColorObserver:
    """Colors the models of a document that was opened or brought to the front, saves them without the changes of the
    stage views."""

    def __init__(self):
        self.saving = {}  # document name -> function that ends own_look

    def slotStartSaveDocument(self, doc, path):
        import FDMPlate
        self.saving[doc.Name] = FDMPlate.own_look(doc)

    def slotFinishSaveDocument(self, doc, path):
        put_back = self.saving.pop(doc.Name, None)
        if put_back is not None:
            gui_doc = Gui.getDocument(doc.Name)
            modified = gui_doc.Modified
            put_back()
            gui_doc.Modified = modified  # else the file just saved counts as changed

    def slotDeletedDocument(self, doc):
        import FDMPlate
        FDMPlate.forget(doc)

    def slotActivateDocument(self, doc):
        _color_models_later()

    def slotFinishRestoreDocument(self, doc):
        _color_models_later()


_color_observer = None
_colors_pending = False


def _color_models_later():
    """Color the models once the current change is complete; many changes in a row (dragging) color once."""
    global _colors_pending
    if _colors_pending:
        return
    _colors_pending = True
    from PySide import QtCore
    QtCore.QTimer.singleShot(0, _color_models)


def _color_models():
    global _colors_pending
    _colors_pending = False
    if _color_observer is not None:  # the workbench may have been left meanwhile
        import FDMPlate
        _update_faces()
        FDMPlate.color_models([n.color for n in _printer().nozzles])
        _recolor_view()


def _update_faces():
    """Find the colored faces again after a change of the originals and tell when one needs a look."""
    import FDMPlate
    for doc in FreeCAD.listDocuments().values():
        for link in FDMPlate._links(doc):
            if link.LinkedObject is None or not FDMJob.face_nozzles(link):
                continue
            moved, lost = FDMJob.update_faces(link)
            for key, nozzles in (("msg.faces_moved", moved), ("msg.faces_lost", lost)):
                if nozzles:  # shown as a bubble, not only in the report view
                    FreeCAD.Console.PrintTranslatedUserWarning(
                        "FDM", tr(key, model=link.Label, count=len(nozzles)) + "\n")


def _recolor_view():
    """Draw the shown stage view again when the nozzle colors changed; only what is already computed."""
    import FDMPipeline
    import FDMPlate
    colors = view_colors()
    if colors is None or FDMPlate.shown_colors in (None, tuple(colors)):
        return
    plate = _plate()
    stage = VIEW_STAGES.get(setting("View"))
    if plate is not None and stage in FDMPipeline.results.get(plate.Name, {}):
        show_stage_view()


def install_model_colors():
    """Show the models in the color of their nozzle while the workbench is active."""
    import FDMPipeline
    global _color_observer
    if _color_observer is None:
        _color_observer = _ColorObserver()
        FreeCAD.addDocumentObserver(_color_observer)
        FDMPipeline.listeners.append(_color_models_later)  # nozzle, printer or models changed
    _color_models_later()


def uninstall_model_colors():
    import FDMPipeline
    import FDMPlate
    pick_faces(False)
    global _color_observer
    if _color_observer is not None:
        FreeCAD.removeDocumentObserver(_color_observer)
        FDMPipeline.listeners.remove(_color_models_later)
        _color_observer = None
    FDMPlate.color_models([])


def _plate():
    """Plate the slice buttons and the stage bar work on: the active one, else the first (None without a job)."""
    job = FDMJob.get_job(FreeCAD.ActiveDocument)
    return FDMJob.target_plate(job, [], active_plate()) if job is not None else None


class FDMSliceCommand:
    """Slice the active plate through all stages, then show the G-code preview (in both modes)."""

    def GetResources(self):
        return {"MenuText": tr("cmd.slice.menu"), "ToolTip": tr("cmd.slice.tooltip")}

    def IsActive(self):
        return FDMJob.get_job(FreeCAD.ActiveDocument) is not None

    def Activated(self):
        import time
        import FDMPipeline
        plate = _plate()
        if _blocked(plate, _printer()):
            return
        start = time.time()
        FDMPipeline.invalidate(plate)
        try:
            FDMPipeline.run(plate, "gcode", _slice_settings())
        except FDMSlicer.SliceError as e:
            _warn(str(e))
            return
        _sliced(plate, "gcode", start)


def _sliced(plate, stage, start):
    """Report a finished stage in the console and status bar and show the view it belongs to."""
    import time
    import FDMPipeline
    layers = FDMPipeline.results[plate.Name]["layers"]
    FreeCAD.Console.PrintMessage("FDM: " + tr("msg.sliced", plate=plate.Label, layers=len(layers),
                                              seconds=f"{time.time() - start:.1f}") + "\n")
    Gui.getMainWindow().statusBar().showMessage("FDM: " + tr("msg.stage", stage=tr("stage." + stage)))
    set_view(STAGE_VIEW[stage])


class FDMNextStageCommand:
    """Compute only the next fine slicer stage (FDMPipeline.STAGES) of the active plate (in both modes)."""

    def GetResources(self):
        return {"MenuText": tr("cmd.nextstage.menu"), "ToolTip": tr("cmd.nextstage.tooltip")}

    def IsActive(self):
        return FDMJob.get_job(FreeCAD.ActiveDocument) is not None

    def Activated(self):
        import time
        import FDMPipeline
        plate = _plate()
        if _blocked(plate, _printer()):
            return
        start = time.time()
        try:
            stage = FDMPipeline.next_stage(plate, _slice_settings())
        except FDMSlicer.SliceError as e:
            _warn(str(e))
            return
        _sliced(plate, stage, start)


def _printer():
    """Printer chosen in the panel."""
    import fdm_models
    import FDMPanel  # imported here: FDMPanel imports FDMGui
    return fdm_models.load_printers()[FDMPanel.selected_index("printer")]


def _slice_settings():
    """(printer, process, filaments) as chosen in the panels; filaments: the one loaded in each nozzle."""
    import fdm_models
    import FDMPanel
    printer = _printer()
    process = fdm_models.load_processes()[FDMPanel.selected_index("process")]
    filaments = fdm_models.load_filaments()
    default = filaments[0] if filaments else fdm_models.Filament()
    return printer, process, [next((f for f in filaments if f.name == n.loaded_filament), default)
                              for n in printer.nozzles]


# --- toolbar: stage view and auto/manual mode ---
PARAMS = "User parameter:BaseApp/Preferences/Mod/FDM"
MODES = ["auto", "manual"]
COLORS = ["kind", "nozzle"]  # what the colors of the stage views show
VIEW_STAGES = {"cut": "edit", "sliced": "paths", "gcode": "gcode"}  # view -> last FDMPipeline stage it shows
# fine stage -> view that shows it; layers/pattern/edit have no paths yet, the cut view fits them
STAGE_VIEW = {"layers": "cut", "pattern": "cut", "edit": "cut", "walls": "sliced", "infill": "sliced", "support": "sliced",
              "paths": "sliced", "gcode": "gcode"}
_boxes = {}  # "View"/"Mode"/"Color" -> QComboBox in the FDM toolbar
_box_actions = []  # toolbar actions of the boxes, removed again on Deactivated


def _choices():
    import FDMPlate
    return {"View": FDMPlate.VIEWS, "Mode": MODES, "Color": COLORS}


def setting(key):
    """Stored choice of the toolbar box key ("View", "Mode", "Color")."""
    values = _choices()[key]
    value = FreeCAD.ParamGet(PARAMS).GetString(key, values[0])
    return value if value in values else values[0]


def _chosen(key, index):
    FreeCAD.ParamGet(PARAMS).SetString(key, _choices()[key][index])
    if key in ("View", "Color"):
        show_stage_view()


def view_colors():
    """Nozzle colors for FDMPlate.show_view, None when the views show the kinds of paths."""
    return [n.color for n in _printer().nozzles] if setting("Color") == "nozzle" else None


def install_toolbar_boxes():
    """View, mode and color boxes at the end of the FDM toolbar."""
    from PySide import QtWidgets
    bar = Gui.getMainWindow().findChild(QtWidgets.QToolBar, "FDM")
    if bar is None or _boxes:
        return
    import FDMPipeline
    stages = _make_stage_bar()
    _boxes["View"] = stages
    _box_actions.append((bar, bar.addWidget(stages)))
    FDMPipeline.listeners.append(stages.update)  # cache changed (sliced, invalidated): repaint the fill
    for key, values in [("Mode", MODES), ("Color", COLORS)]:
        box = QtWidgets.QComboBox()
        # shortcut: texts are set once, a language change shows them after the next workbench switch
        box.addItems([tr(f"{key.lower()}.{v}") for v in values])
        box.setCurrentIndex(values.index(setting(key)))
        box.currentIndexChanged.connect(lambda i, k=key: _chosen(k, i))
        _boxes[key] = box
        _box_actions.append((bar, bar.addWidget(box)))
    import FDMPipeline
    FDMPipeline.voxel = FreeCAD.ParamGet(PARAMS).GetBool("Voxel", True)
    check = QtWidgets.QCheckBox(tr("toolbar.voxel"))
    check.setToolTip(tr("toolbar.voxel.tooltip"))
    check.setChecked(FDMPipeline.voxel)
    check.toggled.connect(_voxel_toggled)
    _boxes["Voxel"] = check
    _box_actions.append((bar, bar.addWidget(check)))
    spacer = QtWidgets.QWidget()  # pushes Slice / Next stage to the right end of the toolbar
    spacer.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)
    _box_actions.append((bar, bar.addWidget(spacer)))
    for name in ("FDM_Slice", "FDM_NextStage"):
        texts = (name, tr(COMMAND_KEYS[name] + ".menu"))
        action = next((a for a in bar.actions() if a.objectName() in texts or a.text().replace("&", "") in texts), None)
        if action is not None:  # move FreeCAD's own action: enabled state and tooltip stay
            bar.removeAction(action)
            bar.addAction(action)


STAGE_BAR_VIEWS = ["model", "cut", "sliced", "gcode"]  # anchor points; index = FDMPipeline.computed_view


def _make_stage_bar():
    """Anchor points Model - Bool - sliced - export: light blue up to the last view computed for the active plate,
    dark blue the shown view, white not computed; a click shows that view."""
    from PySide import QtCore, QtGui, QtWidgets

    class StageBar(QtWidgets.QWidget):
        R, GAP = 14, 46  # circle radius, connector length

        def sizeHint(self):
            n = len(STAGE_BAR_VIEWS)
            return QtCore.QSize(n * 2 * self.R + (n - 1) * self.GAP + 2, 2 * self.R + 2)

        def _x(self, i):
            return 1 + self.R + i * (2 * self.R + self.GAP)

        def paintEvent(self, event):
            import FDMPipeline
            done = FDMPipeline.computed_view(_plate())
            shown = STAGE_BAR_VIEWS.index(setting("View"))
            p = QtGui.QPainter(self)
            p.setRenderHint(QtGui.QPainter.Antialiasing)
            p.setPen(QtGui.QPen(QtGui.QColor("#1a1a1a"), 1))
            light, dark, white = QtGui.QColor("#a5d8ff"), QtGui.QColor("#228be6"), QtGui.QColor("white")
            cy, h = self.height() / 2, self.R * 0.6
            for i in range(len(STAGE_BAR_VIEWS) - 1):
                p.setBrush(light if i + 1 <= done else white)
                p.drawRect(QtCore.QRectF(self._x(i), cy - h / 2, 2 * self.R + self.GAP, h))
            font = p.font()
            font.setPointSizeF(font.pointSizeF() * 0.75)
            p.setFont(font)
            for i, view in enumerate(STAGE_BAR_VIEWS):
                p.setBrush(dark if i == shown else light if i <= done else white)
                rect = QtCore.QRectF(self._x(i) - self.R, cy - self.R, 2 * self.R, 2 * self.R)
                p.drawEllipse(rect)
                p.drawText(rect, QtCore.Qt.AlignCenter, tr(f"stagebar.{view}"))
            p.end()

        def mousePressEvent(self, event):
            x = event.position().x() if hasattr(event, "position") else event.x()
            i = min(range(len(STAGE_BAR_VIEWS)), key=lambda k: abs(self._x(k) - x))
            set_view(STAGE_BAR_VIEWS[i])

    bar = StageBar()
    bar.setToolTip(tr("stagebar.tooltip"))
    return bar


def _voxel_toggled(on):
    """Voxel mode on: skins and overhangs on the voxel raster (fast); off: exact with Area booleans (slow)."""
    import FDMPipeline
    FreeCAD.ParamGet(PARAMS).SetBool("Voxel", on)
    FDMPipeline.voxel = on
    show_stage_view()  # auto mode slices the shown view again, manual mode waits for Slice


def uninstall_toolbar_boxes():
    import FDMPipeline
    stages = _boxes.get("View")
    if stages is not None and stages.update in FDMPipeline.listeners:
        FDMPipeline.listeners.remove(stages.update)
    for bar, action in _box_actions:
        bar.removeAction(action)
    _box_actions.clear()
    _boxes.clear()


def set_view(name):
    """Choose view name in the box (stored) and show it."""
    FreeCAD.ParamGet(PARAMS).SetString("View", name)
    show_stage_view()
    if "View" in _boxes:
        _boxes["View"].update()


def show_stage_view():
    """Show the chosen view for the target plate; auto mode computes what is missing,
    manual mode shows only cached results (empty view and a hint otherwise)."""
    import FDMGcode
    import FDMPipeline
    import FDMPlate
    name = setting("View")
    job = FDMJob.get_job(FreeCAD.ActiveDocument)
    import FDMPaths
    import FDMRegions
    import FDMSliders
    FDMRegions.hide()
    FDMPaths.hide()
    if name != "model":
        pick_faces(False)
    if name == "model" or job is None:
        FDMPlate.show_view("model")
        FDMSliders.hide()
        return
    plate = _plate()
    printer, process, filaments = _slice_settings()
    problem = _nozzle_problem(plate, printer)
    if problem is not None:
        FreeCAD.Console.PrintWarning("FDM: " + problem + "\n")
    elif setting("Mode") == "auto":
        try:
            FDMPipeline.run(plate, VIEW_STAGES[name], (printer, process, filaments))
        except FDMSlicer.SliceError as e:  # shows what is there up to the stage that failed
            problem = str(e)
            FreeCAD.Console.PrintWarning("FDM: " + problem + "\n")
    # manual mode: the latest stage computed so far (sliced view with only walls, ...); G-code only when done
    stage = VIEW_STAGES[name] if name == "gcode" else FDMPipeline.last_done(plate, VIEW_STAGES[name])
    result = FDMPipeline.results.get(plate.Name, {}).get(stage)
    if result is None and problem is None:
        FreeCAD.Console.PrintMessage("FDM: " + tr("msg.slice_first", plate=plate.Label) + "\n")
    FDMPlate.show_view(name, result, process.quality.line_width, FDMGcode.origin_offset(printer), view_colors())
    FDMSliders.show(name, [f"{i + 1}   {z:.2f}" for i, z in enumerate(FDMPlate.layer_z)], process)
    if name == "cut" and result is not None:
        FDMRegions.show(plate)
    if name == "sliced" and result is not None:
        FDMPaths.show(plate)


class FDMExportGcodeCommand:
    """Slice the target plate and save it as a G-code file."""

    def GetResources(self):
        return {"MenuText": tr("cmd.gcode.menu"), "ToolTip": tr("cmd.gcode.tooltip")}

    def IsActive(self):
        return FDMJob.get_job(FreeCAD.ActiveDocument) is not None

    def Activated(self):
        from PySide import QtGui
        import FDMPipeline
        job = FDMJob.get_job(FreeCAD.ActiveDocument)
        plate = FDMJob.target_plate(job, Gui.Selection.getSelection(), active_plate())
        settings = _slice_settings()
        if _blocked(plate, settings[0]):
            return
        bed = _bed_warning(plate, settings[2])
        if bed is not None:
            _warn(bed)
        path, _ = QtGui.QFileDialog.getSaveFileName(Gui.getMainWindow(), tr("cmd.gcode.menu"),
                                                    plate.Label + ".gcode", "G-code (*.gcode)")
        if not path:
            return
        try:
            gcode = FDMPipeline.run(plate, "gcode", settings)  # reuses the stages already computed
        except FDMSlicer.SliceError as e:
            _warn(str(e))
            return
        layers = FDMPipeline.results[plate.Name]["layers"]
        with open(path, "w", encoding="ascii") as f:
            f.write(gcode)
        FreeCAD.Console.PrintMessage("FDM: " + tr("msg.gcode_saved", path=path, layers=len(layers)) + "\n")


class FDMCenterCommand:
    """Centre the selected models on the build plate in X and Y; height and rotation stay."""

    def GetResources(self):
        return {"MenuText": tr("cmd.center.menu"), "ToolTip": tr("cmd.center.tooltip")}

    def IsActive(self):
        return bool(selected_models())

    def Activated(self):
        FDMJob.center_xy(*selected_models())
        FreeCAD.ActiveDocument.recompute()


class FDMMoveCommand:
    """Move one model with FreeCAD's dragger; Std_TransformManip resolves the link to the original and stays greyed out."""

    def GetResources(self):
        return {"MenuText": tr("cmd.move.menu"), "ToolTip": tr("cmd.move.tooltip")}

    def IsActive(self):
        return len(selected_models()) == 1

    def Activated(self):
        Gui.ActiveDocument.setEdit(selected_models()[0], 1)  # 1 = Transform (dragger)


class _EditObserver:
    """Drops an auto-drop model onto the plate once moving it with the dragger has ended."""

    def slotResetEdit(self, vp):
        obj = vp.Object
        if getattr(obj, "AutoDrop", False):
            FDMJob.drop_to_plate(obj)
            obj.Document.recompute()


class _SketchObserver:
    """Shows the cut view below a layer sketch while it is edited and applies the sketch once it is closed."""

    def slotInEdit(self, vp):
        if FDMJob.kind(getattr(vp, "Object", None)) == "Sketch":
            import FDMRegions
            FDMRegions.sketch_opened(vp.Object)

    def slotResetEdit(self, vp):
        obj = getattr(vp, "Object", None)
        if FDMJob.kind(obj) == "Sketch":
            from PySide import QtCore
            import FDMRegions
            QtCore.QTimer.singleShot(0, lambda: FDMRegions.sketch_closed(obj))  # after the Sketcher has cleaned up


_edit_observer = None
_sketch_observer = None


def install_edit_observer():
    global _edit_observer, _sketch_observer
    if _sketch_observer is None:  # stays for good: editing a sketch leaves the FDM workbench before slotInEdit
        _sketch_observer = _SketchObserver()
        Gui.addDocumentObserver(_sketch_observer)
    if _edit_observer is None:
        _edit_observer = _EditObserver()
        Gui.addDocumentObserver(_edit_observer)


def uninstall_edit_observer():
    global _edit_observer
    if _edit_observer is not None:
        Gui.removeDocumentObserver(_edit_observer)
        _edit_observer = None


class ShowPanelCommand:
    """Blendet eine Seitenleiste wieder ein, z. B. nachdem sie mit dem X geschlossen wurde."""

    def __init__(self, panel, key):
        self.panel = panel  # SchlÃ¼ssel in FDMPanel.PANELS
        self.key = key      # SchlÃ¼sselanfang in lang/*.json

    def GetResources(self):
        return {"MenuText": tr(self.key + ".menu"), "ToolTip": tr(self.key + ".tooltip")}

    def IsActive(self):
        return True

    def Activated(self):
        import FDMPanel  # erst hier: FDMPanel importiert FDMGui
        FDMPanel.show_panel(self.panel)


class SettingsCommand:
    """Opens the window for editing printer and filament presets."""

    def GetResources(self):
        return {"MenuText": tr("cmd.settings.menu"), "ToolTip": tr("cmd.settings.tooltip")}

    def IsActive(self):
        return True

    def Activated(self):
        import FDMSettings  # here: FDMSettings imports FDMPanel, which imports FDMGui
        FDMSettings.show_settings()


Gui.addCommand("MeineWerkbank_Hallo", HalloCommand())
Gui.addCommand("FDM_NewJob", FDMNewJobCommand())
Gui.addCommand("FDM_AddPlate", FDMAddPlateCommand())
Gui.addCommand("FDM_AddModel", FDMAddModelCommand())
Gui.addCommand("FDM_AutoDrop", FDMAutoDropCommand())
Gui.addCommand("FDM_ImportModel", FDMImportModelCommand())
Gui.addCommand("FDM_Move", FDMMoveCommand())
Gui.addCommand("FDM_Center", FDMCenterCommand())
Gui.addCommand("FDM_Nozzle", FDMNozzleCommand())
Gui.addCommand("FDM_ColorFace", FDMColorFaceCommand())
Gui.addCommand("FDM_ColorThisFace", FDMColorThisFaceCommand())
Gui.addCommand("FDM_Slice", FDMSliceCommand())
Gui.addCommand("FDM_NextStage", FDMNextStageCommand())
Gui.addCommand("FDM_ExportGcode", FDMExportGcodeCommand())
Gui.addCommand("FDM_ShowPrinterPresets", ShowPanelCommand("printer", "cmd.show_printer"))
Gui.addCommand("FDM_ShowProcess", ShowPanelCommand("process", "cmd.show_process"))
Gui.addCommand("FDM_Settings", SettingsCommand())

# Befehlsname -> SchlÃ¼sselanfang in lang/*.json
COMMAND_KEYS = {
    "MeineWerkbank_Hallo": "cmd.hallo",
    "FDM_NewJob": "cmd.newjob",
    "FDM_AddPlate": "cmd.addplate",
    "FDM_AddModel": "cmd.addmodel",
    "FDM_AutoDrop": "cmd.autodrop",
    "FDM_ImportModel": "cmd.importmodel",
    "FDM_Move": "cmd.move",
    "FDM_Center": "cmd.center",
    "FDM_Nozzle": "cmd.nozzle",
    "FDM_ColorFace": "cmd.colorface",
    "FDM_ColorThisFace": "cmd.colorthisface",
    "FDM_Slice": "cmd.slice",
    "FDM_NextStage": "cmd.nextstage",
    "FDM_ExportGcode": "cmd.gcode",
    "FDM_ShowPrinterPresets": "cmd.show_printer",
    "FDM_ShowProcess": "cmd.show_process",
    "FDM_Settings": "cmd.settings",
}


def retranslate():
    """Texte der Befehle in MenÃ¼ und Werkzeugleiste neu setzen.
    FreeCAD merkt sich GetResources() vom ersten Aufruf und ruft es beim Sprachwechsel nicht erneut auf."""
    for name, key in COMMAND_KEYS.items():
        command = Gui.Command.get(name)
        for action in command.getAction() if command else []:
            action.setText(tr(key + ".menu"))
            action.setToolTip(tr(key + ".tooltip"))
            action.setStatusTip(tr(key + ".tooltip"))
