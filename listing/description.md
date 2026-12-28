<!-- Listing description. Paste into extensions.blender.org (Description) and Superhive (product page).
     Platform rules: only describe features in the published version, no Blender logo, no "Blender" in the name. -->

**Draw the outline of a shape, curves and all, pick one of 22 ready-made shapes or type some text, then pull it up into a solid on the ground, on a face, at any angle or wrapped round a curved surface.**

Shape Draw is a pen tool for modelling. Click out the outline you want, drag to make curved edges, close it, and move the mouse to give it height. You get a clean mesh with flat caps, crisp corners and smooth curved walls, ready to bevel. It works in Object Mode, and in Edit Mode it goes straight into the mesh you're editing.

### Features

- **Corners and curves in one outline**: click for a sharp corner, click and drag for a smooth curved point, and hold Alt for a sharp corner after a curve.
- **A library of 22 shapes** (press Q): rectangles, rounded rectangles, slots, ellipses, triangles, polygons, stars, cogs, flowers, hearts, arrows, crosses, L, T and U profiles and more. The mouse wheel sets the sides, points or teeth while you size them.
- **Holes and pieces**: press H while pulling a shape up to draw another outline. Inside the shape it cuts a hole, beside the shape it adds another piece, and they all go up together.
- **Repeat**: press R while pulling a shape up to copy the outline round a centre, in a row or in a grid: bolt holes round a disc, a honeycomb, the petals of a flower. Copies that overlap merge into one piece, and editing the outline changes them all.
- **Hollow**: press W to leave just the walls, as thick as you like: boxes, cups, sleeves and cookie cutters, ready for 3D printing.
- **Mirror**: draw half an outline and get the other half mirrored, left / right or up / down.
- **Text**: type the words, pick a font and drag a box. Letters build like any other shape, so text extrudes, wraps, cuts and joins.
- **Draw on any surface, flat or curved**: click a face of another object and the shape starts on that face, with the face highlighted and a snap grid on it. On a sphere, a cylinder or a box the shape wraps over it like a sticker, round curves and over edges, with its height out from each face, and snaps to its vertices. Or project it straight down, for lumpy organic surfaces.
- **Draw at any angle**: Draw On in the tool header starts the shape on the surface under the mouse, on the ground, on a plane facing you, or on the 3D cursor's own plane at whatever angle you've turned it to. Turn the view while you pull, and the height stays put.
- **Edit Mode**: draw on the mesh you're editing, then pull out to join the shape on or push in to cut. The new faces are left selected, ready to extrude, inset or bevel.
- **Crossing warning**: an outline that crosses itself, or an extrusion that would fold through itself, shows in red before you commit.
- **Base Fillet**: a rounded foot where the shape meets the surface, or a rounded edge on a hole.
- **Precise when you need it**: snapping to the corners, edge middles and edges of the face you're drawing on, grid snapping, live edge lengths in your scene's units, typed edge lengths and heights, Shift for 15° angles, and edges that lock onto the grid axis when nearly lined up.
- **Pull it up**: move the mouse to set the height, or type an exact number. B pulls both ways, and the wheel tapers the far end, all the way to a point for pyramids and cones.
- **Attach to what you drew on**: parent to the object, join into it, or cut into it with a live boolean you can still move. Drawing at an angle of your own, that's the selected object, so you can cut right through it from any side.
- **Edit the outline later**: point at a shape and press E to move points, reshape curves, round corners, add or remove points and change the height, on every outline of it. It rebuilds in place, keeping its modifiers, materials and parent.
- **Ready to texture**: a shape drawn on an object takes the material of the face it was drawn on, and every shape gets a real-scale UV map with seams.
- **Tweak afterwards**: the redo panel changes height, bevel (with an *Only Free Edges* option that leaves the base sharp), mesh or curve output, curve smoothness and a text's words.

### How to use

1. Pick **Draw Shape** in the 3D View toolbar, in Object Mode or Edit Mode (or Add > Draw Shape).
2. Click to place corners, drag to make curves. Click the first point (or press Enter) to close.
3. Move the mouse to set the height and click to finish.
4. Change anything in the redo panel at the bottom left.

| While drawing | |
| --- | --- |
| Click / drag | corner / curved point |
| Alt, while dragging or at the next click | sharp corner after a curve |
| Type a number | exact length for the next edge |
| Shift | lock to 15° steps |
| Ctrl | turn grid snapping off |
| Backspace | remove the last point |
| P / R / C | outline / rectangle / circle |
| Q | all shapes |
| M | mirror |
| Wheel | sides, points, teeth |
| E over a shape | edit its outline (Object Mode) |
| Right-click / Esc | cancel |

In Edit Mode, use Q to pick the shape: before the first click E, R, P, C and M keep their usual jobs there.

| While extruding | |
| --- | --- |
| Move the mouse / type a number | height |
| B / wheel | both ways / taper |
| H | add a hole or piece |
| R | repeat, round a centre or in a row |
| W | hollow |
| Click / Enter | finish |
| Right-click | back to drawing |

Works in Blender 4.2 and newer.
