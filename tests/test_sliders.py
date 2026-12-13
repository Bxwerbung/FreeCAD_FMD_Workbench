# Start: "C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe" tests\test_sliders.py
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FDMPlate
from pivy import coin

# path scrubber: a 10 mm line then a 5 mm line around a corner
moves = [("outer_wall", 0.4, [(0, 0, 0.2), (10, 0, 0.2)]), ("inner_wall", 0.4, [(10, 0, 0.2), (10, 5, 0.2)])]
assert abs(FDMPlate.path_length(moves) - 15) < 1e-9
done, point = FDMPlate.moves_until(moves, 4)
assert [k for k, _, _ in done] == ["outer_wall"] and point == (4, 0, 0.2), (done, point)
done, point = FDMPlate.moves_until(moves, 12)  # past the corner: second path started
assert [k for k, _, _ in done] == ["outer_wall", "inner_wall"] and point == (10, 2, 0.2), point
assert done[0][2][-1] == (10, 0, 0.2)
done, point = FDMPlate.moves_until(moves, 99)  # past the end: everything, nozzle at the last point
assert len(done) == 2 and point == (10, 5, 0.2)
assert FDMPlate.moves_until([], 3) == ([], None)

# layer range: only switches lo..hi are on
FDMPlate._layer_switches = [coin.SoSwitch() for _ in range(5)]
assert FDMPlate.set_layer_range(1, 3) == 3
assert [s.whichChild.getValue() for s in FDMPlate._layer_switches] == [-1, 0, 0, 0, -1]
FDMPlate._layer_switches = []

# print order of the scrubber = order of the G-code (kinds in sequence)
import FreeCAD
import FDMGcode
import FDMJob
import FDMPipeline
from fdm_models.filament import Filament
from fdm_models.printer import Printer
from fdm_models.process import Process
doc = FreeCAD.newDocument("FDMSlidersTest")
try:
    plate = FDMJob.plates(FDMJob.get_or_create_job(doc))[0]
    box = doc.addObject("Part::Box", "Box")
    doc.recompute()
    FDMJob.add_model(plate, box)
    doc.recompute()
    settings = (Printer(), Process(), Filament())
    layers = FDMPipeline.run(plate, "paths", settings)
    gcode = FDMGcode.read_gcode(FDMPipeline.run(plate, "gcode", settings))
    for i in (0, 1, 25, len(layers) - 1):
        mine = [k for k, _, pts in FDMPlate.print_moves(layers[i], settings[1], i == 0)]
        theirs = [k for k, _, _, _ in gcode[i] if k != "travel"]
        # read_gcode joins touching paths of one kind; compare the kind sequence without repeats
        squeeze = lambda ks: [k for n, k in enumerate(ks) if n == 0 or ks[n - 1] != k]
        assert squeeze(mine) == squeeze(theirs), (i, squeeze(mine), squeeze(theirs))
finally:
    FDMPipeline.invalidate()
    FreeCAD.closeDocument(doc.Name)

# layer slider leaves room for the navigation cube in the top right or bottom right corner
from PySide import QtWidgets
import FDMSliders
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
cube = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/NaviCube")
view = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/View")
saved = (cube.GetInt("CornerNaviCube", 1), cube.GetInt("CubeSize", 132), view.GetBool("ShowNaviCube", True))
widget = QtWidgets.QWidget()
widget.resize(800, 600)
overlay = FDMSliders._Overlay(widget)
try:
    view.SetBool("ShowNaviCube", True)
    cube.SetInt("CubeSize", 132)
    cube.SetInt("CornerNaviCube", 1)
    overlay.place()
    assert overlay.layers.y() >= 132, overlay.layers.geometry()
    cube.SetInt("CornerNaviCube", 3)
    overlay.place()
    g = overlay.layers.geometry()
    assert g.y() < 132 and g.y() + g.height() <= 600 - 132, g
    view.SetBool("ShowNaviCube", False)
    overlay.place()
    assert overlay.layers.y() < 132
finally:
    cube.SetInt("CornerNaviCube", saved[0])
    cube.SetInt("CubeSize", saved[1])
    view.SetBool("ShowNaviCube", saved[2])

print("test_sliders: ok")
