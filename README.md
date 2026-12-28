# Shape Draw

[![CI](https://github.com/DevTomUK/shape-draw/actions/workflows/ci.yml/badge.svg)](https://github.com/DevTomUK/shape-draw/actions/workflows/ci.yml)

Draw the outline of a shape in Blender's 3D View, with sharp corners and smooth curves, then pull it up into a solid mesh in one go. Cut holes in it, add more pieces, repeat them in a ring or a grid, hollow it out, mirror it as you draw, or spell out text. It works in Object Mode, and in Edit Mode the shape goes straight into the mesh you're editing.

![Drawing a bracket with curved edges, pulling it up, bevelling it and cutting a hole in its top](listing/clips/draw.gif)

Every feature in under a minute and a half:

https://github.com/user-attachments/assets/2968c313-31de-46da-a6b2-63b8c3e36b8c

## Install

Blender 4.2 or newer.

- **From Blender**: Edit > Preferences > Get Extensions, search for "Shape Draw".
- **From a zip**: download `shape_draw-<version>.zip` from [Releases](https://github.com/DevTomUK/shape-draw/releases), then Edit > Preferences > Get Extensions > ⌄ menu > Install from Disk.

## Use

Pick **Draw Shape** in the toolbar (or Add > Draw Shape).

| While drawing | |
| --- | --- |
| Click | sharp corner |
| Click and drag | smooth curved point |
| Alt, while dragging or at the next click | sharp corner after a curve: the next edge leaves it straight |
| Click the first point, or Enter | close the outline |
| Type a number | exact length for the next edge (Enter places it, Esc stops typing) |
| Shift | lock the edge to 15° steps |
| Ctrl | turn grid snapping off (edges still lock onto the X / Y axis) |
| Backspace / Ctrl+Z | remove the last point |
| P / R / C | outline / rectangle / circle (also before the first click) |
| Q | every shape: polygons, stars, cogs, slots, brackets, arrows, text... |
| M | mirror: off, left / right, up / down |
| Right-click / Esc | cancel |

Drag the last point again with **Alt** to give its next edge a curve of its own. (With Blender's *Emulate 3 Button Mouse* on, Alt+click turns the view, so hold Alt while you're still dragging.)

Points snap to the corners, edge middles and edges of the face you're drawing on (a cyan marker shows it), as well as to the grid.

| Shapes (Q) | |
| --- | --- |
| Box shapes: click or drag | corner to corner (Shift for a square). Rectangle, rounded rectangle, slot, ellipse, triangles, diamond, parallelogram, trapezoid, cross, L bracket, T section, channel, chevron, heart |
| Round shapes: click, then click or drag | centre, then size, turned to face the mouse (Shift: upright). Circle, semicircle, polygon, star, cog, flower |
| Arrow: click, then click or drag | tail, then tip |
| Text: click or drag | corner to corner: the words fill the box as big as they fit (type them and pick the font in the tool header) |
| Type a number | exact radius / length |
| Wheel or + - | sides, points, teeth or petals |
| Shift+wheel or [ ] | depth, thickness or corner radius |

![Shapes from the library: a cog given more teeth with the wheel, a star with deeper points, a heart, a pyramid tapered to a point, then the rest of the library](listing/clips/shapes.gif)

| While extruding | |
| --- | --- |
| Move the mouse | height (snaps to the grid step) |
| Type a number | exact height (- flips it) |
| B | both ways from the drawing |
| Wheel or [ ] | taper the far end (0% comes to a point: pyramids and cones) |
| H | draw another outline: a hole inside the shape, another piece beside it |
| R | repeat the outline round a centre (R again: in a row or grid) |
| W | hollow it out, with walls of a set thickness |
| Click / Enter | finish |
| Right-click | back to drawing |

### Edit Mode

**Draw Shape** is in Edit Mode's toolbar too. There the shape goes straight into the mesh you're editing: **pull it out to join it on, push it in to cut**. It leaves the new faces selected, ready to extrude, inset or bevel.

The **Mesh** setting in the tool header (**In Edit Mode** in the redo panel) can also be fixed to **Join**, **Cut** or **Separate**, which adds the shape as a part of its own. A shape drawn off the mesh is always separate, unless you pick Join or Cut.

Everything on this page works there, apart from **Edit Outline** and curve output: once it's in the mesh, it's just mesh. Before the first click only **Q** changes the shape, so E, R, P, C and M keep their Edit Mode jobs. A mesh with shape keys can't be cut or joined without breaking them, so shapes are added to it as separate parts.

![Edit Mode: a rounded shape pushed into a block to cut a pocket, a circle pulled out to join on, its top inset and extruded into a cup, and a star cut into the front](listing/clips/edit.gif)

### Holes and pieces

While pulling a shape up, press **H** to draw another outline on the same surface, by hand or from the Q menu. Inside the shape it cuts a hole, inside a hole it makes a piece again, and beside the shape it adds another piece. Close it and you're back to the height, with every outline going up together (right-click drops the one you're on). Where outlines overlap, the overlap is left open, so a hole drawn over the edge cuts a notch.

![H while pulling up: a round hole, a star inside it, a heart-shaped hole and a cog beside, all going up together](listing/clips/holes.gif)

### Repeat

Press **R** while pulling a shape up to repeat the outline you just drew, then click to finish or right-click to drop the repeat:

| While placing a repeat | |
| --- | --- |
| Move the mouse | the centre the copies turn round, or the step to the next one in a row |
| Wheel, + - or type a number | how many copies (up to 64) |
| R | switch between round a centre and in a row |
| Shift+wheel or [ ] | rows, for a grid |
| Ctrl | turn snapping off |

The centre snaps to the middle of what you drew before, the middle of the face or the shape itself. After **H** only the outlines drawn since are repeated, so a ring of bolt holes is a circle, H, a small circle, R. Copies that overlap or touch merge into one piece. The redo panel has the rest: exact spacing, part of the way round, and **Stagger** for a honeycomb. Edit Outline changes every copy at once.

![Repeat: a ring of holes in a disc, a row of hexagons that becomes a honeycomb, and petals that merge into a flower](listing/clips/repeat.gif)

### Hollow

Press **W** while pulling a shape up (or turn on **Hollow** in the tool header) to leave just its walls: boxes, cups, sleeves, cookie cutters, outlined letters. **Wall** sets how thick they are and **Floor** how thick the closed end is, with 0 leaving it open at both ends. The walls keep the same thickness all the way round, and a cut with it makes a groove.

![Hollow: a box with walls, a star open at both ends like a cookie cutter, and a tapered cup](listing/clips/hollow.gif)

### Mirror

**Mirror** (M while drawing, or in the tool header) switches between off, left / right and up / down. The line runs through your first click: draw half an outline from the line and click back on it to close, and the other half is mirrored. With a library shape the line runs through its middle, and an outline added with H on one side of the line gets a twin on the other.

![Mirror: half a fox's face drawn from the line and back, the other half following, then an eye that gets its twin](listing/clips/mirror.gif)

### Text

Pick **Text** from the Q menu, type the words and pick a font in the tool header, then drag a box: the text fills it as big as fits, centred. Letters build like any other outline, holes and all, so text extrudes, wraps onto curved objects, cuts and joins. Text drawn on its own keeps its words in the redo panel, where you can change them.

![Text: words dragged out in a box and pulled up, cut into a block, and wrapped round a mug](listing/clips/text.gif)

### Materials and UVs

A shape drawn on an object takes the material of the face you drew on (**Surface Material**, on by default). Joins and cuts use the object's own slot for that material. Every shape gets a UV map at real-world scale, with seams: the caps as drawn and the walls unrolled below them. A wrapped shape is laid out from its flat drawing, so a texture isn't stretched over the surface.

### Edit an outline later

With the Draw Shape tool active, point at a shape and press **E** (or select it and use **Edit Outline** in the tool header, the Object menu or the right-click menu). The outline comes back on the object, wherever it is now, with its holes and pieces:

| Edit Outline | |
| --- | --- |
| Drag a point or handle | move it (Alt on a handle makes a corner, each side on its own) |
| Click an edge | add a point there |
| V / double-click a point | corner or curve |
| F | round the corner under the mouse (or every corner), move or type the radius |
| X / Delete over a point | remove it |
| H | change the height (B and the wheel work here too) |
| Enter / Esc | keep / undo the changes |

The object is rebuilt in place and keeps its position, parent, modifiers and materials. Select an object with a cut in it to edit its newest cut. Shapes made before 0.2.0 don't have a stored outline.

### Curved surfaces

Click a sphere, a cylinder or any other object and the shape wraps onto it like a sticker: round curves and over edges, from a cylinder's flat top down its side or over the edge of a box. The height goes out from each face it sits on. Every click stays where you click on the surface, points snap to the object's vertices, and the snap grid bends over the surface with the shape.

In the tool header (and redo panel), **Wrap to Surface** switches this on or off, with a choice of **Wrap** (like a sticker) or **Project** (straight down, like a projector, often better on lumpy organic surfaces). A shape on a single flat face stays a light, flat mesh. **Base Fillet** rounds the foot where a shape meets the surface (or the edge of a hole, for a cut). An outline that crosses itself, or an extrusion that would fold through itself, shows in red before you commit.

![A star wrapped onto a ball and given more points, then a slot dragged over a cylinder's rim and down its side](listing/clips/wrap.gif)

![Shapes folded over a cylinder's rim and a box's edge, each standing out from its own face](listing/previews_16x9/04-over-edges.png)

Click a face of another object to start the shape on that face. Then use **Attach** in the redo panel to parent the shape to that object, join it in, or cut it in with a live boolean.

### Draw at any angle

**Draw On**, in the tool header, sets what the first click starts the shape on:

| Draw On | |
| --- | --- |
| Surface | the face under the mouse, or the ground where there isn't one |
| Ground | the ground, even over an object |
| View | a plane facing you, through the 3D cursor. It stays put after the first click, so you can turn the view while pulling the shape up |
| 3D Cursor | the 3D cursor's own plane, at whatever angle it's turned to |

For a front or side drawing, pick View and press numpad 1 or 3 first. To draw at an angle of your own, turn the 3D cursor (in the sidebar's View tab), or use the Cursor tool with its Orientation set to Geometry to lay it on a face.

On anything but Surface, **Attach** works with the selected object, so a cut can go right through it from any side, either way or (with B) both ways at once. In Edit Mode it's the mesh you're editing: push to cut, pull to join.

![Draw On: a star drawn on a plane facing the view and cut right through a ball, then a solar panel drawn on the slant of the 3D cursor](listing/clips/angle.gif)

Tool settings (header or N panel): shape and its options (and the words and font for Text), grid step and snapping, snapping to geometry, Lock to Axis, Mirror, Hollow (with Wall and Floor), Draw On, Attach, Surface Material, Wrap to Surface, Base Fillet.

![A bit of everything: a name plate with screw holes and raised words, a mug with a word wrapped round it, a star on a ball, a fox's face drawn half and mirrored, a cog with a hub, a cone and a heart](listing/previews_16x9/12-showcase.png)

## Develop

Everything lives in this folder:

```
shape_draw.py           the add-on (one file)
__init__.py             extension entry point (imports shape_draw)
tool_icon.dat           the toolbar icon, made by listing/make_tool_icon.py
blender_manifest.toml   extension manifest: id, version, tags, build excludes
LICENSE                 GPL-3.0-or-later
CHANGELOG.md            release notes, one "## <version>" section per release
make.py                 test / check / build / install
tests/                  smoke_test.py (plain Python), headless_test.py (Blender --background)
listing/                store copy, icon, featured image, screenshots, clips/ (GIFs and videos; not shipped in the zip)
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

Thanks to A16D for the toolbar icon's design.
