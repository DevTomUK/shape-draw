# Changelog

## 0.2.1

Fixes from a review (thank you):

- Typed numbers now use your scene's length unit everywhere. In a millimetre scene, typing 1
  for an edge, a circle's radius or a height means 1 mm (edges and radii were read as metres
  before). What you type shows its unit, for example "1 mm".
- With the Draw Shape tool active, the snap grid, face highlight and snap point now show as
  soon as you hover, before the first click, the same as starting it from the Add menu.

## 0.2.0

**Edit Outline**
- Point at a shape and press E (with the Draw Shape tool active) to bring its outline back.
  Drag points and curve handles, click an edge to add a point, V or double-click to switch a
  point between corner and curve, X to remove one, H to change the height. Enter keeps the
  changes, Esc puts everything back.
- The shape is rebuilt in place and keeps its position, parent, modifiers and materials.
  Point at an object with a cut in it to edit the cut. Also in the tool header and the
  Object and right-click menus.

**A clearer extrude preview** (suggested in a review, thank you)
- Only the shape you drew is filled. The top outline is a line, the corners rise as dotted
  lines, and a dotted arrow shows which way and how far it's being pulled.
- The height label and header use your scene's units.

**Fixes**
- P / R / C pick outline, rectangle or circle any time the tool is active, not only after the
  first click (before, R and C fell through to rotate and circle select).
- A first click with Ctrl (free placement) or Shift (square) already held now starts drawing.
- Listing tags are now Modeling and Add Mesh.

## 0.1.0

First release.

- Draw Shape tool in the 3D View toolbar, and Add > Draw Shape
- Click for sharp corners, drag for smooth curved points
- Quick rectangle (Shift for a square) and circle (typed radius) shapes: P / R / C or the tool header
- Draw on the ground or on any face, with the face highlighted and a snap grid shown on it
- Live edge lengths while drawing, in the scene's units
- Type a number for an exact edge length; Shift locks to 15 degree steps
- Edges lock onto the grid's X / Y axis when nearly lined up, even with snapping off
- Pull the outline up into a solid with the mouse, or type an exact height
- Redo panel: height, mesh or curve output, bevel (with Bevel Segments and an Only Free Edges option), Curve Segments for curved outlines
- Attach to the clicked object: parent to it, join into it, or cut into it with a live boolean
