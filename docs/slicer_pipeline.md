# Slicer pipeline

Status (2026-12-13): stages 1-7 implemented in `FDMSlicer.py`, `FDMOctree.py` and `FDMGcode.py`,
tested with `tests/test_slicer.py` and `tests/test_gcode.py`; not yet printed on a real printer.
Deferred: multi-material / prime tower (no model-to-nozzle assignment yet), tree support, support
interface layers, gyroid and other infill patterns, spiral mode. Values not in `process.json` yet are
marked with `shortcut:` in the code (retraction, start/end G-code, support gaps, skirt distance, ironing).
Views and modes (plan A, done): `FDMSlicer.cut_stage` / `path_stage`, cached per plate in `FDMPipeline.py`
(stages cut -> paths -> gcode, RAM only), views model / Boolean pattern / sliced / G-code preview via
`FDMPlate.show_view` (one node per layer, tubes from `tube_mesh`, G-code read back by `;TYPE`/`;WIDTH`),
view and auto/manual mode boxes in the FDM toolbar. Walls are made in `cut_stage` (skins need `layer.inner`).
Finer stages (plan D, done): `FDMPipeline.STAGES` = layers -> walls -> cut -> infill -> support -> paths -> gcode
(`FDMSlicer.cut_layers/cut_walls/cut_analyse/path_infill/path_support/path_extras`); a run compares the settings
with the cached ones and redoes only from the first affected stage (`FIELD_STAGE`/`SECTION_STAGE`);
manual Slice steps to the next view, `FDM_NextStage` one fine stage.
Region overrides (plan B, done): stage `edit` after `cut` applies `plate.RegionOverrides` (JSON: layer, point,
from-kind, kind, density, pattern, angle); `FDMRegions.py` picks named region nodes of the cut view and edits them.
Path edits (plan C, done): `plate.PathEdits` (JSON: layer, from-kind, index, point + delete/kind/speed/flow/seam)
applied by `FDMGcode.layer_groups`/`order_group` in the gcode stage; `FDMPaths.py` picks by geometry
(no node per path), marks a line by its ends and an arc as a whole. Moving points (SoDragger) is not done.
Voxel mode (toolbar checkbox, stored in the FDM preferences): on = skins and overhangs on the voxel raster
(mixed approach); off = exact with Area booleans (`split_infill_exact`, `find_overhangs_exact`, bridges by the
same two-opposite-sides rule). Switching redoes from stage `cut`.
Layer slider and nozzle (plan E, done): `FDMSliders.py`, layer range per SoSwitch, path scrubber in print order
(`FDMPlate.print_moves`); the nozzle follows the arcs through `wire_points` (0.01 mm deflection).

## Architecture: hybrid

Two representations with separate jobs:

1. **Exact contours for toolpaths.** Per layer, `shape.slice(FreeCAD.Vector(0, 0, 1), z)` on the exact
   B-rep, sampled at mid-layer height (`z + layer_height / 2`). Walls, infill and G-code are built from
   these contours. No rasterization, so no staircase edges and no loss of dimensional accuracy.
2. **Octree for analysis.** Answers *where* something special is needed: overhangs, bridges,
   top/bottom skins, support. 3D neighbourhood makes these lookups simple ("look at the voxel below").
3. **Transfer.** Analysis results are mapped per layer as regions onto the exact contours
   (e.g. "bridge speed here", "support here"). Toolpaths always come from the exact contours.

Why not voxels for everything: binary masks at 0.1 mm are too coarse for dimensional accuracy
(slicers work in micrometres) and need re-vectorization. Why not contours for everything: overhang/bridge
detection via polygon booleans between layers (PrusaSlicer/OrcaSlicer style) works but is more complex
and error-prone than neighbour lookups.

## Octree: coarse-to-fine adaptive voxelization

1. Start with a coarse grid over the build volume (e.g. 8 mm cells).
2. Classify each cell as empty, full, or mixed (surface crosses it).
3. Subdivide only mixed cells; keep empty and full cells as they are.
4. Repeat until the target resolution is reached (e.g. 0.1 mm in XY).

**Z aligned to layers.** Cell height in Z equals the layer height and cells are aligned to the layers,
so "the voxel below" is always exactly the previous layer. Refinement happens in XY only
(quadtree split per layer slab instead of 8 children).

Memory: a full 0.1 mm grid over 220 x 220 x 250 mm would be ~12 billion cells, so refining only near
surfaces is mandatory. Overhangs, bridges and skins only occur at surfaces, where the tree is fine anyway.

### Classification must be conservative

- SDF: a cell is uniform if |distance(center)| > half the cell diagonal. Only valid for a true
  distance (Lipschitz 1); an approximate SDF breaks this bound.
- Triangle-box test (meshes): a cell with no intersecting triangle is uniform; its inside/outside state
  comes from one point test. The point test needs a watertight mesh; for meshes with holes use the
  generalized winding number.
- Thin walls only get lost with point sampling; both tests above are already conservative.
- Store distance values, not only full/empty, so contours can be interpolated (marching squares)
  instead of read off as stairs where they are needed.

## Analysis on the octree

- **Overhang:** full voxel with empty below. The angle follows from the neighbours below.
  Limitation: at 0.2 mm layers a 45° overhang is only 0.2 mm offset per layer (2 cells at 0.1 mm),
  so angles are coarse (40° vs 50° differ by barely a cell). Good enough for support yes/no.
- **Bridge:** connected region of floating voxels in a layer (flood fill) whose boundary rests on full
  voxels on at least two sides.
- **Top/bottom skin:** voxel with empty space within the next N layers above (top) or below (bottom),
  N from `top_shell_layers` / `bottom_shell_layers`.
- **Support:** walk down from overhang voxels until the plate or the model is hit.

## Remaining pipeline steps

After contours and analysis:

1. Contours -> walls (inward offsets, `wall_loops`, `line_width`)
2. Infill, top and bottom skins
3. Support structures
4. Path ordering and travel moves
5. G-code with the values from `FDM_jsons/process.json`

## Plan (2026-12-13)

### Building blocks FreeCAD already has

| Need | FreeCAD tool | Note |
|------|--------------|------|
| Slice B-rep (Body, STEP) | `shape.slice()` or `Path.Area.makeSections()` | `makeSections` slices a whole Z range in one call |
| Slice meshes (STL, 3MF) | `Mesh.crossSections()` | returns polylines per plane; close them into wires |
| Walls (inward offsets) | `Path.Area.makeOffset()` | Clipper-based, several loops in one call (`ExtraPass`, `Stepover`) |
| Infill / skins | `Path.Area.makePocket()` | patterns ZigZag, Line, Grid, Triangle, Offset, with angle and stepover |
| Boolean per layer (skin regions, support areas) | `Path.Area` operations (union, difference, intersection) | 2D, much faster than 3D OCC booleans |
| Preview | Part wires / Coin lines | same approach as the plate grid in `FDMPlate.py` |

`Path.Area` comes from the CAM workbench (installed with FreeCAD 1.1). To check first: import works
in `freecadcmd`, speed on a 3DBenchy (about 240 layers).

### Input: what gets sliced

- Every model on a plate is an `App::Link`; slice it in world coordinates (link placement applied),
  as `FDMJob._bound_box` already does.
- Models are shapes (Body, STEP) or meshes (STL, 3MF). Open decision: two slicing paths (exact
  `slice()` for shapes, `crossSections()` for meshes) or one path for all (shapes tessellated
  finely, then `crossSections()`). One path is less code; the accuracy loss at 0.01 mm
  tessellation is below printer accuracy.
- Only the active plate is sliced (one plate = one G-code file).

### Stages, each usable and testable on its own

1. **Layers.** Layer heights from `layer_height` / `initial_layer_print_height`, contours per layer as
   closed wires (outer boundary + holes). Preview of the contours in the 3D view.
   Test: cube 10 mm at 0.2 mm -> 50 layers, each a 10 x 10 square; cylinder with hole -> 2 wires.
2. **Walls.** `wall_loops` inward offsets at `line_width` (first offset half a line width).
   Test: 10 mm cube, 2 loops at 0.46 mm -> squares at 9.54 and 8.62 mm.
3. **G-code for walls only.** Start/end code, extrusion length from line width x layer height x
   path length / filament cross-section, speeds from `process.json`, travel moves with retraction.
   Result: first real print (hollow vase-like walls). Test: compare E values with a hand calculation.
4. **Infill and skins (without octree).** Skin regions per layer by 2D booleans:
   region minus the union of the next `top_shell_layers` layers above = top skin (same for bottom).
   Rest = sparse infill with `sparse_infill_density` / `sparse_infill_pattern`.
   This is the contour-based method from the architecture section. It is enough to start;
   the octree comes in only where 2D booleans fail or get slow.
5. **Analysis with the octree.** Overhangs and bridges, as described above.
6. **Support.** Areas from stage 5, walked down to the plate, filled with a sparse pattern.
7. **Extras.** Skirt/brim, seam position, path ordering for short travels, ironing, multi-material.

### Where the code lives

- `FDMSlicer.py` (or a `fdm_slicer/` package if it grows): stages 1, 2, 4 to 6, pure geometry,
  no GUI, so `freecadcmd` tests can run it.
- `FDMGcode.py`: stage 3, text output only.
- `FDMPipeline.py`: stage cache per plate (`run`, `next_stage`, `invalidate`).
- `FDMPlate.py`: stage views (`show_view`), `tube_mesh`.
- `FDMGui.py`: "Slice" command (auto / manual), view and mode boxes in the toolbar.

### Decisions taken

- One slicing path for all models: shapes are tessellated at 0.01 mm, then `Mesh.crossSections()`.
- Contour points are put exactly on the cut height (mesh points are float32, `Path.Area` needs coplanar input).
- `Path.Area` booleans are done one pair at a time; chains of several operations in one Area gave wrong results.
- Infill density is calibrated per pattern (line length x stepover / area, measured once), because the
  pocket modes interpret the stepover differently.
- The analysis uses a uniform layer-aligned voxel raster (numpy, cells of half a line width) instead of an
  adaptive octree: only two layers are in memory at a time, and numpy/scipy (dilation, labelling) made it
  about 12x faster than the pure-Python quadtree.
- Faces come straight from `Path.Area` (Fill=Auto) instead of `Part.makeFace`; unions of the voxel
  rectangles use the even-odd fill rule (the default non-zero rule gave too much area).

### Open questions

- One or two slicing paths (see Input)?
- Printer start/end G-code: where from? `printer.json` has no field for it yet.
- Temperatures: `filaments.json` has `filament_diameter` and first-layer temperatures
  (`firstlayer_nozzle_tmp`, `firstlayer_headbed_tmp`), but no temperatures for the other layers yet.
- Coordinates: the plate is drawn centred on the origin, printers usually have (0, 0) at a corner.
  G-code needs an offset of half the width and depth, unless `printer.json` (`origin`) says "center".
- `max_volumetric_flow` from `filaments.json` should cap the speeds (mm³/s = speed x width x height).
- Preview: layer slider in the panel, or only "show all / show layer N" at first?
