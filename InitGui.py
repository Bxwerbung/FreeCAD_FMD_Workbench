# Workbench registration. Runs when FreeCAD starts with its GUI.
import os
import FreeCAD
import FDMGui  # registers the commands before the toolbars refer to them


class FDM(Workbench):
    "FDM-Werkbank"

    MenuText = "FDM"
    ToolTip = "FDM-Werkbank"
    Icon = os.path.join(FreeCAD.getUserAppDataDir(), "Mod", "MeineWerkbank", "icon.png")

    def Initialize(self):
        self.appendToolbar("FDM", ["FDM_NewJob", "FDM_AddPlate", "FDM_AddModel", "MeineWerkbank_Hallo"])
        self.appendMenu("FDM", ["FDM_NewJob", "FDM_AddPlate", "FDM_AddModel", "MeineWerkbank_Hallo", "Separator", "FDM_ShowPrinterPresets", "FDM_ShowProcess"])

    def Activated(self):
        import FDMPlate
        import FDMPanel
        import FDMJob
        FDMPlate.show_plate()
        FDMPanel.show_panel()
        FDMJob.hide_sources()  # only the links on the build plates are visible in this workbench
        import FDMSelection
        FDMSelection.install()  # clicks on model links select the whole model

    def Deactivated(self):
        import FDMPlate
        import FDMPanel
        import FDMJob
        FDMPlate.hide_plate()
        FDMPanel.hide_panel()
        FDMJob.show_sources()
        import FDMSelection
        FDMSelection.uninstall()

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addWorkbench(FDM())
