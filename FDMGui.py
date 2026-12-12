# Commands of the MeineWerkbank workbench.
import os
import FreeCAD
import FreeCADGui as Gui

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
    # (interner Name, Anzeigename)
    SUBFOLDERS = (("Platte", "Platte"), ("Modelle", "Modelle"), ("Filamente", "Filamente"), ("Qualitaet", "Qualität"))

    def GetResources(self):
        return {"MenuText": tr("cmd.newjob.menu"), "ToolTip": tr("cmd.newjob.tooltip")}

    def IsActive(self):
        return True

    def Activated(self):
        doc = FreeCAD.ActiveDocument or FreeCAD.newDocument("FDM")
        job = doc.getObject("FDM_Job")
        if job is None:
            job = doc.addObject("App::DocumentObjectGroupPython", "FDM_Job")
            job.Label = "FDM Job"
            job.ViewObject.Proxy = FDMJobViewProvider()
        # fehlende Unterordner nachtragen, vorhandene bleiben unverändert
        for name, label in self.SUBFOLDERS:
            if doc.getObject("FDM_" + name) is None:
                sub = doc.addObject("App::DocumentObjectGroup", "FDM_" + name)
                sub.Label = label
                job.addObject(sub)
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
Gui.addCommand("FDM_ShowPrinterPresets", ShowPanelCommand("printer", "cmd.show_printer"))
Gui.addCommand("FDM_ShowProcess", ShowPanelCommand("process", "cmd.show_process"))

# Befehlsname -> Schlüsselanfang in lang/*.json
COMMAND_KEYS = {
    "MeineWerkbank_Hallo": "cmd.hallo",
    "FDM_NewJob": "cmd.newjob",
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
