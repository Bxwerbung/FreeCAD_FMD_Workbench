# Commands of the MeineWerkbank workbench.
import os
import FreeCAD
import FreeCADGui as Gui

import FDMJob
from FDMi18n import tr

ICON_PATH = os.path.join(FreeCAD.getUserAppDataDir(), "Mod", "MeineWerkbank", "icon.png")


class FDMJobViewProvider:
    # Gibt das Icon für den FDM-Job-Ordner im Baum zurück
    def getIcon(self):
        return ICON_PATH

    def doubleClicked(self, vobj):
        # wie Sketch -> Sketcher: Doppelklick auf den Job öffnet die FDM-Werkbank
        Gui.activateWorkbench("FDM")
        # ist die Werkbank schon aktiv, läuft Activated() nicht erneut; geschlossene Leisten deshalb hier öffnen
        import FDMPanel  # erst hier: FDMPanel importiert FDMGui
        FDMPanel.show_panel()
        return True  # True = Doppelklick erledigt, FreeCAD macht nichts weiter

    # Proxy hat keinen Zustand; ohne diese beiden versucht FreeCAD beim Speichern die Instanz zu serialisieren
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
        FDMJob.get_or_create_job(doc, FDMJobViewProvider())
        doc.recompute()


class FDMAddPlateCommand:
    def GetResources(self):
        return {"MenuText": tr("cmd.addplate.menu"), "ToolTip": tr("cmd.addplate.tooltip")}

    def IsActive(self):
        return FDMJob.get_job(FreeCAD.ActiveDocument) is not None

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        FDMJob.add_plate(FDMJob.get_job(doc))
        doc.recompute()


class FDMAddModelCommand:
    """Put the selected objects as links into a build plate's models folder.
    Target plate: the selected plate (or something inside it), else the first one."""

    def GetResources(self):
        return {"MenuText": tr("cmd.addmodel.menu"), "ToolTip": tr("cmd.addmodel.tooltip")}

    def IsActive(self):
        return FDMJob.get_job(FreeCAD.ActiveDocument) is not None and bool(Gui.Selection.getSelection())

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        job = FDMJob.get_job(doc)
        selection = Gui.Selection.getSelection()
        chosen = [FDMJob.plate_of(o) for o in selection if FDMJob.plate_of(o)]
        plate = chosen[0] if chosen else FDMJob.plates(job)[0]
        sources = [o for o in selection if FDMJob.can_be_model(o, job)]
        if not sources:
            FreeCAD.Console.PrintWarning("FDM: " + tr("msg.no_model") + "\n")
            return
        for source in sources:
            FDMJob.add_model(plate, source)
        if Gui.activeWorkbench().name() == "FDM":
            FDMJob.hide_sources()  # the new originals as well, like on activating the workbench
        doc.recompute()


class ShowPanelCommand:
    """Blendet eine Seitenleiste wieder ein, z. B. nachdem sie mit dem X geschlossen wurde."""

    def __init__(self, panel, key):
        self.panel = panel  # Schlüssel in FDMPanel.PANELS
        self.key = key      # Schlüsselanfang in lang/*.json

    def GetResources(self):
        return {"MenuText": tr(self.key + ".menu"), "ToolTip": tr(self.key + ".tooltip")}

    def IsActive(self):
        return True

    def Activated(self):
        import FDMPanel  # erst hier: FDMPanel importiert FDMGui
        FDMPanel.show_panel(self.panel)


Gui.addCommand("MeineWerkbank_Hallo", HalloCommand())
Gui.addCommand("FDM_NewJob", FDMNewJobCommand())
Gui.addCommand("FDM_AddPlate", FDMAddPlateCommand())
Gui.addCommand("FDM_AddModel", FDMAddModelCommand())
Gui.addCommand("FDM_ShowPrinterPresets", ShowPanelCommand("printer", "cmd.show_printer"))
Gui.addCommand("FDM_ShowProcess", ShowPanelCommand("process", "cmd.show_process"))

# Befehlsname -> Schlüsselanfang in lang/*.json
COMMAND_KEYS = {
    "MeineWerkbank_Hallo": "cmd.hallo",
    "FDM_NewJob": "cmd.newjob",
    "FDM_AddPlate": "cmd.addplate",
    "FDM_AddModel": "cmd.addmodel",
    "FDM_ShowPrinterPresets": "cmd.show_printer",
    "FDM_ShowProcess": "cmd.show_process",
}


def retranslate():
    """Texte der Befehle in Menü und Werkzeugleiste neu setzen.
    FreeCAD merkt sich GetResources() vom ersten Aufruf und ruft es beim Sprachwechsel nicht erneut auf."""
    for name, key in COMMAND_KEYS.items():
        command = Gui.Command.get(name)
        for action in command.getAction() if command else []:
            action.setText(tr(key + ".menu"))
            action.setToolTip(tr(key + ".tooltip"))
            action.setStatusTip(tr(key + ".tooltip"))
