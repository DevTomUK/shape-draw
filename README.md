# Shape Draw

[![CI](https://github.com/DevTomUK/shape-draw/actions/workflows/ci.yml/badge.svg)](https://github.com/DevTomUK/shape-draw/actions/workflows/ci.yml)

Draw the outline of a shape in Blender's 3D View, with sharp corners and smooth curves, then pull it up into a solid mesh in one go.

![Drawing a bracket with curved edges, pulling it up, bevelling it and cutting a hole in its top](listing/demo.gif)

## Install

Blender 4.2 or newer.

- **From Blender**: Edit > Preferences > Get Extensions, search for "Shape Draw". *(once it's published)*
- **From a zip**: download `shape_draw-<version>.zip` from [Releases](https://github.com/DevTomUK/shape-draw/releases), then Edit > Preferences > Get Extensions > ⌄ menu > Install from Disk.

## Use

Pick **Draw Shape** in the toolbar (or Add > Draw Shape).

| While drawing | |
| --- | --- |
| Click | sharp corner |
| Click and drag | smooth curved point |
| Click the first point, or Enter | close the outline |
| Type a number | exact length for the next edge (Enter places it, Esc stops typing) |
| Shift | lock the edge to 15° steps |
| Ctrl | turn grid snapping off (edges still lock onto the X / Y axis) |
| Backspace / Ctrl+Z | remove the last point |
| P / R / C | outline / rectangle / circle (also before the first click) |
| Q | every shape: polygons, stars, cogs, slots, brackets, arrows... |
| Right-click / Esc | cancel |

Points snap to the corners, edge middles and edges of the face you're drawing on (a cyan marker shows it), as well as to the grid.

| Shapes (Q) | |
| --- | --- |
| Box shapes: click or drag | corner to corner (Shift for a square). Rectangle, rounded rectangle, slot, ellipse, triangles, diamond, parallelogram, trapezoid, cross, L bracket, T section, channel, chevron, heart |
| Round shapes: click, then click or drag | centre, then size, turned to face the mouse (Shift: upright). Circle, semicircle, polygon, star, cog, flower |
| Arrow: click, then click or drag | tail, then tip |
| Type a number | exact radius / length |
| Wheel or + - | sides, points, teeth or petals |
| Shift+wheel or [ ] | depth, thickness or corner radius |

| While extruding | |
| --- | --- |
| Move the mouse | height (snaps to the grid step) |
| Type a number | exact height (- flips it) |
| B | both ways from the drawing |
| Wheel or [ ] | taper the far end (0% comes to a point: pyramids and cones) |
| Click / Enter | finish |
| Right-click | back to drawing |

### Edit an outline later

With the Draw Shape tool active, point at a shape and press **E** (or select it and use **Edit Outline** in the tool header, the Object menu or the right-click menu). The outline comes back on the object, wherever it is now:

| Edit Outline | |
| --- | --- |
| Drag a point or handle | move it (Alt on a handle breaks the curve) |
| Click an edge | add a point there |
| V / double-click a point | corner or curve |
| F | round the corner under the mouse (or every corner), move or type the radius |
| X / Delete over a point | remove it |
| H | change the height (B and the wheel work here too) |
| Enter / Esc | keep / undo the changes |

The object is rebuilt in place and keeps its position, parent, modifiers and materials. Select an object with a cut in it to edit its newest cut. Shapes made before 0.2.0 don't have a stored outline.

### Curved surfaces

Click a sphere, a cylinder or any curved surface and the shape wraps onto it like a sticker, right round the curve, with its top following the surface. Every click stays where you click on the surface, and points snap to the object's vertices. **Wrap to Surface** (on by default, in the tool header and redo panel) turns it off; flat faces are left as they always were. **Base Fillet** rounds the foot where a shape meets the surface (or the edge of a hole, for a cut).

![A star being pulled up on a ball, with a wrapped cog, a strip and a rounded hole](listing/previews_16x9/03-wrap-on-a-sphere.png)

Click a face of another object to start the shape on that face. Then use **Attach** in the redo panel to parent the shape to that object, join it in, or cut it in with a live boolean.

Tool settings (header or N panel): shape and its options, grid step and snapping, snapping to geometry, Lock to Axis, Draw on Surfaces, Wrap to Surface, Base Fillet.

![Shapes from the library: a cog, star, pyramid, heart, slot with a fillet, cone, flower, arrow and a tapered rounded block](listing/previews_16x9/02-shape-library.png)

## Develop

Everything lives in this folder:

```
shape_draw.py           the add-on (one file)
__init__.py             extension entry point (imports shape_draw)
blender_manifest.toml   extension manifest: id, version, tags, build excludes
LICENSE                 GPL-3.0-or-later
CHANGELOG.md            release notes, one "## <version>" section per release
make.py                 test / check / build / install
tests/                  smoke_test.py (plain Python), headless_test.py (Blender --background)
listing/                store copy, icon, featured image, screenshots, demo.gif (not shipped in the zip)
dist/                   built zips (git-ignored)
PUBLISHING.md           where it's published and the release steps
.github/workflows/      CI: ruff + tests on Blender 4.2 and 5.2; tags v* make a GitHub release
```

```
python make.py test      # both test suites
python make.py build     # version check, validate, test, build dist/shape_draw-<version>.zip
python make.py install   # build, then install into your Blender
python make.py uitest    # opens Blender and clicks, drags and types through every feature
```

Blender is found automatically; set `BLENDER` to its path if it isn't.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
