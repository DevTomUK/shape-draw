# Changelog

## 0.6.1

- Shift+A > Draw Shape starts drawing, in Object Mode and Edit Mode. It only said "A shape needs at
  least 3 points" (the Add menu at the top did start it). Edit Outline in the right-click menu opens
  the outline too, where it did nothing.
- Started from a menu, the search or a shortcut of your own, the Draw Shape tool is picked as well, so
  its settings show along the top while you draw, and the shape is made with them. Before, they only
  showed after picking the tool in the toolbar (reported by aussiemike1964-blip on GitHub).
- Q always opens the shapes while drawing. Without the tool picked, it opened Blender's Quick Favorites,
  or the menu of another add-on that uses Q.

## 0.6.0

- Edit Mode: Draw Shape is in Edit Mode's toolbar too (and in its Add menu), and the shape goes
  straight into the mesh you're editing. Pull it out of the mesh to join it on, push it in to cut.
  The setting in the tool header and redo panel can also be fixed to Join, Cut or Separate (added
  as a part of its own). The new faces are left selected, ready to extrude, inset or bevel, and
  hollow, repeat, text, holes, taper, bevel and wrapping all work there. Only the parts of the mesh
  the shape reaches are touched: hidden faces, UV maps, materials, vertex groups and seams stay. With
  modifiers on, you draw on the mesh itself, not on its smoothed or mirrored look. E, R, P, C and M
  keep their Edit Mode jobs there; Q picks the shape.
- Draw On, in the tool header (suggested by Rawz in a review): what the first click starts the shape
  on. Surface is the face under the mouse, as before. Ground is always the ground, even over an
  object. View is a plane facing you, through the 3D cursor, and 3D Cursor is the cursor's own plane,
  at whatever angle it's turned to. The snap grid lies on that plane, starting from the cursor. On
  anything but Surface, Attach works with the selected object, so you can cut right through it from
  any side, either way or both ways at once; in Edit Mode it's the mesh you're editing. It takes the
  place of the Draw on Surfaces tick box: files saved with that off open set to Ground.
- Turning or zooming the view while pulling a shape up no longer changes its height, and the height
  no longer jumps when you look almost straight down at the shape.
- Clicking where the ground can't be drawn on (from a front or side view, say) tells you why nothing
  happened, and a click above the horizon no longer puts a point behind you.
- Alt makes a sharp corner after a curve while drawing: held while you drag, or at the next click,
  the next edge leaves the point straight. Drag the last point again with Alt to give that edge a
  curve of its own. In Edit Outline a point broken with Alt is a real corner now (a crisp edge, and
  bevelled), its two handles stay independent, and corners show their handles too.
- The Curve result follows curved surfaces: Blender only fills flat curves, so there the shape is
  made as a mesh, as it was already drawn before finishing. On flat faces it's still a curve.
- A toolbar icon of its own, designed after an idea by A16D.
- Joining onto a face could leave the shape as a separate piece inside the same mesh, resting on it
  without being connected (a rounding error). It's always connected now, and flush with an edge it no
  longer leaves hair-thin faces there.
- A shape joined onto a curved surface no longer leaves tiny bubbles inside where the two meet.
- Cuts wrapped round a tight bend, deeper than the bend itself: on Blender 4.2 to 4.4 (and on open
  meshes in any version) such a cut could make the whole object vanish, or do nothing. It now cuts.
  Wrapped right round something thin, a cut stops where its sides meet instead of turning inside out
  and leaving a lump in the middle, and in Edit Mode no loose crumbs are left in it.
- Edit Outline says so, instead of undoing the changes, when a shape's mesh has been changed since
  it was drawn (in Edit Mode, or by joining something onto it).

## 0.5.0

- Hollow (W while pulling a shape up, or in the tool header and redo panel): hollows the shape
  out, leaving walls of a set thickness, for boxes, cups, sleeves and outlined letters. Floor sets
  how thick the closed end on the drawing surface is; 0 leaves it open at both ends. The walls
  keep the same thickness all round: inside corners are rounded, letters keep their holes, and a
  wall too thick for the shape leaves it solid. Works with taper, Base Fillet, bevel, wrapping,
  holes and Edit Outline; a cut with it makes a groove. A hollow shape is always a mesh.
- Repeat (R while pulling a shape up, or in the redo panel): copies the outline you just drew,
  round a centre or in a row. Round: move the mouse to set the centre (it snaps to the middle of
  the outlines drawn before, the face or the shape itself, then to face corners and the grid), and
  the copies spread evenly all the way round, or over a set angle. Press R again for a row: move
  the mouse to set the step, Shift+wheel for more rows, with a stagger for a honeycomb. The wheel
  or typed digits set how many, up to 64 (a grid of up to 64 x 64). Copies that overlap or touch
  merge into one piece. After H it copies the outlines drawn since, so a ring of bolt holes round
  a disc is a circle, H, a small circle, R. Works with hollow, taper, holes, text, cuts and joins,
  and Edit Outline remakes the copies. A repeated shape is always a mesh.
- Faster building of shapes with lots of holes or pieces (a plate with hundreds of holes).

## 0.4.0

- Holes and separate pieces. Press H while pulling a shape up to draw another outline on the same
  surface: inside the shape it cuts a hole, inside a hole it makes a piece again, and beside the
  shape it adds another piece. Every shape in the library works this way, and so do taper, both
  ways, Base Fillet, wrapping, cuts, joins and Curve output. Right-click drops the outline you're
  on and goes back to the height. Edit Outline edits every outline of the shape.
- Outlines that cross or touch still make a closed mesh. Where two overlap, the overlap is left
  open like a hole: a hole drawn over the edge cuts a notch in the shape, and its part outside the
  shape comes out solid. An outline that crosses itself (a bow tie) makes two pieces that meet at
  a point.
- Mirror (M while drawing, or in the tool header): draw half an outline and get the other half
  mirrored, left / right or up / down, across a line through the first click. Draw from the line
  and click back on it to close. With a library shape the line runs through its middle, and an
  outline added with H on one side of the line gets a mirrored twin on the other.
- Text shape (Q menu, first column): type the words in the tool header, pick a font, and drag a
  box. The text fills it as big as fits, centred. Letters build like any other outline, holes and
  all, so text extrudes, wraps, cuts and joins. Text drawn on its own keeps its words in the redo
  panel, where you can change them.
- Surface Material (on by default, in the tool header and redo panel): a shape drawn on an object
  takes the material of the face it was drawn on. Joins and cuts use the object's own slot for
  that material.
- Shapes now have a UV map at real-world scale, with seams: the caps as drawn and the walls
  unrolled below them, nothing overlapping. A wrapped shape is laid out from its flat drawing, so
  a texture isn't stretched over the surface.
- The preview fills outlines the same way the shape is built, so letters, holes and overlaps show
  as they'll come out.
- Curve output keeps the curves either side of a sharp corner between two curved edges (a cog's
  rounded gaps), where it used to make both edges straight.

## 0.3.2

- Blender 4.2: the dots for corners, curve handles and snapping show again, while drawing and
  in Edit Outline (4.2 has no shader for round dots, so they're drawn square there).
- A high Wrap Detail is far quicker. At 128 a wrapped shape builds in about a second the first
  time and a third of a second for each change in the redo panel after, and the top setting,
  256, no longer stalls Blender on every change.
- Better wrapping on lumpy, organic surfaces (Suzanne, sculpts). A shape now stays on the piece
  of the object it was started on, so it no longer jumps onto an eye in its socket or a
  separate part close by. Its height directions are smoothed over about its thickness, so a
  thick shape no longer folds through itself in a tight crease, and any patch of a wrapped shape
  that comes out turned inside out on a faceted surface is smoothed back flat.
- Wrapped shapes keep a real link to the object they're wrapped onto, so renaming that object
  no longer stops Edit Outline from wrapping them.
- Cuts and joins use Blender's Manifold boolean (Blender 4.5 and newer) when the object is
  closed: much quicker, and clean where several wrapped cuts in one object could leave stray
  edges. Open meshes still use Exact, and Edit Outline switches a cut back to Exact if its
  object has been opened up since.
- Curve and Text objects you draw on are remembered between redo-panel changes too.
- The snap grid that bends over a curved surface fills in over a few frames instead of pausing
  the viewport the first time it appears.
- Tested on Blender 5.3.

## 0.3.1

- Much faster redo panel on wrapped shapes (thanks for the report, Anton). Changing Height,
  Taper, Bevel or any other setting after drawing on a curved object used to rebuild everything,
  including re-reading the whole surface underneath, so the sliders lagged, more so on dense
  meshes. The surface and the wrapped points are now kept between changes (and re-read when the
  object changes), and the heavy maths uses numpy. A slider change on a wrapped shape takes
  about 20 ms, down from 0.2 to 0.9 s.
- Smoother drawing on curved objects: the snap grid that bends over the surface no longer
  recalculates as you move the mouse, and the first click on a very dense mesh is over twice as
  quick.
- A high Wrap Detail no longer uses huge amounts of memory (the top setting could use several
  gigabytes on a large shape).
- Edit Outline tells you if the object a shape was wrapped onto has been renamed or deleted.

## 0.3.0

**Draw on curved surfaces, and over edges** (suggested in a review, thank you)
- Click a sphere, a cylinder or any other object and the shape wraps onto it like a sticker:
  round curves and over edges, from a cylinder's flat top down its side or over the edge of a
  box. Distances are measured along the surface, so a long strip curls round a ball instead of
  sliding off it.
- The height goes out from each face the shape sits on: up on a box's top, sideways on its
  sides. Works for every shape, for Join and Cut, and with Edit Outline.
- Every click stays exactly where you click on the surface, points snap to the object's
  vertices, and the snap grid bends over the surface with the shape.
- Wrap (like a sticker) or Project (straight down, like a projector, often better on lumpy
  organic surfaces), in the tool header and redo panel, or switch wrapping off. A shape on a
  single flat face is the same light mesh as before.

**Crossing warning**
- Where an outline crosses itself, or an extrusion would fold through itself (cutting deeper
  than a curve, or going tall inside a hollow), the edges turn red before you commit.

**Base Fillet**
- A rounded foot where the shape meets the surface it was drawn on (tool header and redo panel).
  On a cut it rounds the edge of the hole.

**A shape library** (Q with the tool active, or the tool header)
- 22 ready-made shapes besides the outline. Box shapes go corner to corner: rectangle, rounded
  rectangle, slot, ellipse, triangle, right triangle, diamond, parallelogram, trapezoid, cross,
  L bracket, T section, channel, chevron and heart. Round shapes grow from the centre and turn to
  face the mouse: circle, semicircle, polygon, star, cog and flower. The arrow goes tail to tip.
- While sizing one, the mouse wheel (or + and -) changes the sides, points, teeth or petals, and
  Shift+wheel (or [ and ]) changes the depth, thickness or corner radius. Shift stands round
  shapes upright, and you can type an exact radius.
- Every shape is a normal outline, so Edit Outline, bevels and attaching all work on it.

**Snap to the face you're drawing on**
- Points snap to the corners, edge middles and edges of the face under the mouse, shown with a
  cyan marker. Ctrl turns it off along with the grid, or switch it off in the tool header.

**Rounded corners**
- In Edit Outline, press F over a corner and move the mouse (or type a number) to round it.
  Press F with no point under the mouse to round every sharp corner at once.

**Both ways and taper**
- While extruding, B pulls the shape out to both sides of the drawing, and the mouse wheel
  (or [ and ]) tapers the far end. At 0% it comes to a point, so a polygon makes a pyramid and a
  circle makes a cone. Both are in the redo panel, and H in Edit Outline can change them later.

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
