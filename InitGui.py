# Workbench registration. Runs when FreeCAD starts with its GUI.
import os
import FreeCAD
import FDMGui  # registers the commands before the toolbars refer to them


class FDM(Workbench):
    "FDM-Werkbank"

    MenuText = "FDM"
    ToolTip = "FDM-Werkbank"

    def Initialize(self):
        self.appendToolbar("FDM", ["FDM_NewJob", "FDM_AddPlate", "FDM_AddModel", "FDM_ImportModel", "FDM_Nozzle", "FDM_ColorFace", "FDM_Slice", "FDM_NextStage", "FDM_ExportGcode", "FDM_Settings", "MeineWerkbank_Hallo"])
        self.appendMenu("FDM", ["FDM_NewJob", "FDM_AddPlate", "FDM_AddModel", "FDM_ImportModel", "FDM_Slice", "FDM_NextStage", "FDM_ExportGcode", "MeineWerkbank_Hallo", "Separator", "FDM_Nozzle", "FDM_ColorFace", "FDM_Move", "FDM_AutoDrop", "FDM_Center", "Separator", "FDM_ShowPrinterPresets", "FDM_ShowProcess", "FDM_Settings"])

    def Activated(self):
        import FDMPlate
        import FDMPanel
        import FDMJob
        FDMPlate.show_plate()
        FDMPanel.show_panel()
        FDMJob.hide_sources()  # only the links on the build plates are visible in this workbench
        import FDMSelection
        FDMSelection.install()  # clicks on model links select the whole model
        FDMJob.install_auto_drop()
        import FDMGui  # names imported at the top of InitGui are not visible inside methods
        FDMGui.install_edit_observer()
        FDMGui.install_toolbar_boxes()
        import FDMPipeline
        FDMPipeline.install_observer()
        FDMGui.install_model_colors()

    def Deactivated(self):
        import FDMPlate
        import FDMPanel
        import FDMJob
        FDMPlate.hide_plate()
        FDMPlate.show_view("model")  # removes the stage view, models as before
        import FDMSliders
        FDMSliders.hide()
        import FDMRegions
        FDMRegions.hide()
        import FDMPaths
        FDMPaths.hide()
        FDMPanel.hide_panel()
        FDMJob.show_sources()
        import FDMSelection
        FDMSelection.uninstall()
        FDMJob.uninstall_auto_drop()
        import FDMGui
        FDMGui.uninstall_edit_observer()
        FDMGui.uninstall_toolbar_boxes()
        import FDMPipeline
        FDMPipeline.uninstall_observer()
        FDMGui.uninstall_model_colors()

    def ContextMenu(self, recipient):
        # right-click on models in the 3D view: choose the nozzle, move with the dragger, toggle auto-drop, centre
        import FDMGui  # names imported at the top of InitGui are not visible inside methods
        if recipient != "View":
            return
        FDMGui.FDMColorThisFaceCommand.face = FDMGui.face_under_mouse()
        if FDMGui.FDMColorThisFaceCommand.face is not None:
            self.appendContextMenu("", ["Separator", "FDM_ColorThisFace"])
        if FDMGui.selected_models():
            self.appendContextMenu("", ["Separator", "FDM_Nozzle", "FDM_Move", "FDM_AutoDrop", "FDM_Center"])

    def GetClassName(self):
        return "Gui::PythonWorkbench"


# set here, not in the class: FreeCAD runs this file with exec(), class bodies do not see its imports
FDM.Icon = os.path.join(os.path.dirname(FDMGui.__file__), "icon.png")
Gui.addWorkbench(FDM())
