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
        FDMPlate.show_plate()
        FDMPanel.show_panel()

    def Deactivated(self):
        import FDMPlate
        import FDMPanel
        FDMPlate.hide_plate()
        FDMPanel.hide_panel()

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addWorkbench(FDM())
