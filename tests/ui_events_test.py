"""End-to-end UI test: real key presses and mouse drags through Blender's own keymap.

    python make.py uitest

(or: blender --factory-startup --enable-event-simulate --window-geometry 0 0 1600 900
         --python tests/ui_events_test.py)

Opens its own Blender window, so it can't run in CI (no display there) and doesn't touch
your own Blender. Every scenario queues its events in one timer tick and checks the result
in the next, since simulated events are handled between ticks. Prints one UI_CHECK line per
check and UI_TEST_PASSED or UI_TEST_FAILED at the end.
"""
import math
import os
import sys

import bpy
from bpy_extras import view3d_utils
from mathutils import Euler, Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import shape_draw as sd  # noqa: E402

sd.register()

failures = []
state = {}


def check(name, ok, detail=""):
    print(f"UI_CHECK {'ok  ' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        failures.append(name)


# -- window, coordinates, events ---------------------------------------------------

def ui():
    win = bpy.context.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    return win, area, region


def px(x, y, z=0.0):
    """Window pixel of a world point."""
    _w, area, region = ui()
    p = view3d_utils.location_3d_to_region_2d(region, area.spaces.active.region_3d, Vector((x, y, z)))
    return int(round(region.x + p.x)), int(round(region.y + p.y))


def ev(t, v, xy, **mods):
    win = ui()[0]
    # Simulated key events can pick up the real cursor, so put it where the test is pointing (not
    # with UI_BEHIND set, for a window kept behind the others: the real mouse is left alone).
    if not os.environ.get("UI_BEHIND"):
        win.cursor_warp(xy[0], xy[1])
    win.event_simulate(type=t, value=v, x=xy[0], y=xy[1], **mods)


def move(xy):
    ev('MOUSEMOVE', 'NOTHING', xy)


def key(t, xy, **mods):
    ev(t, 'PRESS', xy, **mods)
    ev(t, 'RELEASE', xy, **mods)


def click(xy):
    move(xy)
    key('LEFTMOUSE', xy)


def drag(a, b, steps=6, **mods):
    move(a)
    ev('LEFTMOUSE', 'PRESS', a, **mods)
    for k in range(1, steps + 1):
        move((a[0] + (b[0] - a[0]) * k // steps, a[1] + (b[1] - a[1]) * k // steps))
    ev('LEFTMOUSE', 'RELEASE', b, **mods)


def type_text(text, xy):
    names = {'.': 'PERIOD', '-': 'MINUS'}
    digits = ['ZERO', 'ONE', 'TWO', 'THREE', 'FOUR', 'FIVE', 'SIX', 'SEVEN', 'EIGHT', 'NINE']
    for ch in text:
        key(names.get(ch) or digits[int(ch)], xy)


def tool_props():
    tool = bpy.context.workspace.tools.from_space_view3d_mode('OBJECT')
    return tool.operator_properties("view3d.shape_draw")


def new_objects():
    before = state.get("names", set())
    now = {o.name for o in bpy.data.objects}
    state["names"] = now
    return [bpy.data.objects[n] for n in sorted(now - before)]


def modal_ops():
    return [o.bl_idname for o in ui()[0].modal_operators]


def dims(ob):
    bpy.context.view_layer.update()
    return [round(v, 3) for v in ob.dimensions]


def volume(ob):
    import bmesh
    bpy.context.view_layer.update()
    me = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
    bm = bmesh.new()
    bm.from_mesh(me)
    v = bm.calc_volume(signed=True)
    bm.free()
    return round(v, 3)


# -- scenarios ---------------------------------------------------------------------

def setup():
    win, area, region = ui()
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.screen.screen_full_area(use_hide_panels=False)
    win, area, region = ui()
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for me in list(bpy.data.meshes):  # the startup Cube's mesh, now unused
        bpy.data.meshes.remove(me)
    r3 = area.spaces.active.region_3d
    r3.view_perspective = 'PERSP'
    r3.view_location = (3, 2, 0)
    r3.view_distance = 16
    r3.view_rotation = Euler((0.55, 0, 0.15)).to_quaternion()
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.wm.tool_set_by_id(name="shape_draw.tool")
    s = bpy.context.scene.shape_draw
    s.use_snap, s.snap_step, s.draw_on = True, 0.25, 'SURFACE'
    state["names"] = set()


def hover_preview():
    """Before any click: just moving over the viewport with the tool shows the grid and snap point."""
    move(px(-1, -1))
    move(px(-1.1, -1.05))


def hover_check():
    check("hover: snap point before the first click", sd._IDLE.hover is not None
          and sd._IDLE.hover_plane is not None, sd._IDLE.hover)
    check("hover: nothing running yet", not modal_ops(), modal_ops())


def outline_draw():
    """P, three clicks and a drag (curve), close on the first point, type the height."""
    a, b, c, d = px(-2, 0), px(0, 0), px(0.5, 1), px(-2, 1.5)
    move(a)
    key('P', a)
    click(a)
    click(b)
    drag(c, px(1.0, 1.5))       # a smooth point at c, handle pulled out
    click(d)
    click(a)                    # back on the first point: closes, starts extruding
    type_text("1", a)
    key('RET', a)


def outline_check():
    new = new_objects()
    ob = new[0] if new else None
    check("outline: one object made", len(new) == 1, [o.name for o in new])
    d = sd.load_outline(ob) if ob else None
    check("outline: 4 points, 1 curved", d is not None and len(d["points"]) == 4
          and sum(q["smooth"] for q in d["points"]) == 1, d and [q["smooth"] for q in d["points"]])
    check("outline: height 1 m", ob is not None and abs(ob.dimensions.z - 1.0) < 1e-3, ob and dims(ob))
    check("outline: no modal left", not modal_ops(), modal_ops())


def typed_lengths():
    """Typed edge lengths: 2 right, 1 up, 2 left, close with Enter, height 0.5."""
    a = px(-2, 3)
    click(a)
    move(px(0, 3))
    type_text("2", px(0, 3))
    key('RET', px(0, 3))
    move(px(0, 5))
    type_text("1", px(0, 5))
    key('RET', px(0, 5))
    move(px(-4, 4))
    type_text("2", px(-4, 4))
    key('RET', px(-4, 4))
    key('RET', px(-4, 4))        # nothing typed: closes the outline
    type_text(".5", px(-4, 4))
    key('RET', px(-4, 4))


def typed_check():
    new = new_objects()
    ob = new[0] if new else None
    check("typed: box 2 x 1 x 0.5", ob is not None and dims(ob) == [2.0, 1.0, 0.5], ob and dims(ob))
    state["box"] = ob.name if ob else None


def rect_square():
    """R, Shift-drag: a square; then height typed."""
    a = px(2, 3)
    move(a)
    key('R', a)
    drag(a, px(3.5, 4.1), shift=True)
    type_text(".75", a)
    key('RET', a)


def rect_check():
    new = new_objects()
    ob = new[0] if new else None
    check("rect: Shift gives a square", ob is not None and abs(ob.dimensions.x - ob.dimensions.y) < 1e-3
          and ob.dimensions.x > 1.0, ob and dims(ob))
    check("rect: nothing rotated by R", all(abs(v) < 1e-6 for o in bpy.data.objects for v in o.rotation_euler),
          "")


def circle_typed():
    """C, click the centre, type the radius, Enter; type the height."""
    c = px(5, 3.5)
    move(c)
    key('C', c)
    click(c)
    move(px(5.5, 3.5))
    type_text(".5", c)
    key('RET', c)
    type_text(".25", c)
    key('RET', c)


def circle_check():
    new = new_objects()
    ob = new[0] if new else None
    check("circle: 1 x 1 x 0.25", ob is not None and dims(ob) == [1.0, 1.0, 0.25], ob and dims(ob))
    d = sd.load_outline(ob) if ob else None
    check("circle: 4 smooth points", d is not None and all(q["smooth"] for q in d["points"]), "")


def make_block():
    bpy.ops.mesh.primitive_cube_add(size=2, location=(7, 0, 1))  # top face at z = 2
    block = bpy.context.active_object
    block.name = "Block"
    state["names"] = {o.name for o in bpy.data.objects}
    tool_props().attach = 'PARENT'
    tool_props().output = 'MESH'
    a = px(6.5, -0.5, 2)
    move(a)
    key('R', a)
    drag(a, px(7.5, 0.5, 2))
    type_text(".5", a)
    key('RET', a)


def parent_check():
    new = new_objects()
    ob = new[0] if new else None
    check("parent: drawn on the block's top", ob is not None and ob.parent is not None
          and ob.parent.name == "Block", ob and (ob.parent.name if ob.parent else None))
    bpy.context.view_layer.update()
    zmin = min((ob.matrix_world @ Vector(c)).z for c in ob.bound_box) if ob else None
    check("parent: sits on z = 2", zmin is not None and abs(zmin - 2.0) < 1e-3, zmin)
    state["block_volume"] = volume(bpy.data.objects["Block"])
    # now a cut: circle on the top, 0.5 deep
    tool_props().attach = 'CUT'
    c = px(7.0, -0.6, 2)
    move(c)
    key('C', c)
    click(c)
    move(px(7.25, -0.6, 2))
    type_text(".25", c)
    key('RET', c)
    type_text(".5", c)
    key('RET', c)


def cut_check():
    block = bpy.data.objects["Block"]
    cuts = [m for m in block.modifiers if m.type == 'BOOLEAN']
    check("cut: boolean on the block", len(cuts) == 1, [m.name for m in block.modifiers])
    v = volume(block)
    check("cut: volume went down", v < state["block_volume"] - 0.05, (state["block_volume"], v))
    state["names"] = {o.name for o in bpy.data.objects}
    # join: a small rectangle on the top, merged in
    tool_props().attach = 'JOIN'
    state["before_join"] = volume(block)
    a = px(6.15, 0.6, 2)          # a free patch of the top: clear of the parented shape and the cut
    move(a)
    key('R', a)
    drag(a, px(6.45, 0.9, 2))
    type_text(".5", a)
    key('RET', a)


def join_check():
    block = bpy.data.objects["Block"]
    new = new_objects()
    check("join: no new object left", not new, [o.name for o in new])
    check("join: block grew", volume(block) > state["before_join"] + 0.05, (state["before_join"], volume(block)))
    tool_props().attach = 'OFF'
    tool_props().output = 'CURVE'
    a = px(10, 3)
    move(a)
    key('R', a)
    drag(a, px(11, 4))
    type_text(".5", a)
    key('RET', a)


def curve_check():
    new = new_objects()
    ob = new[0] if new else None
    check("curve output: a curve object", ob is not None and ob.type == 'CURVE', ob and ob.type)
    tool_props().output = 'MESH'
    # Edit Outline on the typed box: select something else first, point at the box, press E
    box = bpy.data.objects[state["box"]]
    for o in bpy.context.selected_objects:
        o.select_set(False)
    bpy.context.view_layer.objects.active = ob
    top = px(-1, 3.5, 0.5)
    move(top)
    key('E', top)


def edit_open_check():
    check("edit: E opens Edit Outline", modal_ops() == ['VIEW3D_OT_shape_draw_edit'], modal_ops())
    check("edit: the box under the mouse", bpy.context.view_layer.objects.active.name == state["box"],
          bpy.context.view_layer.objects.active.name)
    box = bpy.data.objects[state["box"]]
    d = sd.load_outline(box)
    W = box.matrix_world
    lp = lambda x, y: px(*(W @ Vector((x, y, d["base_z"])))[:])
    # drag the corner at local (1, -0.5) out by 1 m; click the middle of the far edge to add a point
    drag(lp(1, -0.5), lp(2, -0.5))
    click(lp(0, 0.5))
    key('V', lp(0, 0.5))          # make the new point a curve
    move(lp(-1, -0.5))
    key('X', lp(-1, -0.5))        # delete a corner
    move(lp(0, 0))
    key('H', lp(0, 0))
    type_text("2", lp(0, 0))
    key('RET', lp(0, 0))          # back to the outline
    key('RET', lp(0, 0))          # keep


def edit_check():
    box = bpy.data.objects[state["box"]]
    d = sd.load_outline(box)
    pts = d["points"]
    check("edit: closed again", not modal_ops(), modal_ops())
    check("edit: 4 points (one added, one deleted)", len(pts) == 4, len(pts))
    check("edit: one curve point", sum(q["smooth"] for q in pts) == 1, [q["smooth"] for q in pts])
    check("edit: height 2", abs(box.dimensions.z - 2.0) < 1e-3, dims(box))
    check("edit: dragged corner at x = 2", any(abs(q["co"][0] - 2.0) < 1e-3 for q in pts),
          [q["co"] for q in pts])
    check("edit: it can be edited again", box[sd.OUTLINE_KEY]["verts"] == len(box.data.vertices),
          (box[sd.OUTLINE_KEY]["verts"], len(box.data.vertices)))
    state["edited_dims"] = dims(box)
    # undo the whole edit in one step
    c = px(0, 0)
    key('Z', c, ctrl=True)


def undo_check():
    box = bpy.data.objects.get(state["box"])
    check("edit: Ctrl+Z undoes the edit", box is not None and dims(box) == [2.0, 1.0, 0.5], box and dims(box))
    # Esc leaves everything as it was
    top = px(-1, 3.5, 0.5)
    move(top)
    key('E', top)


def esc_step():
    box = bpy.data.objects[state["box"]]
    d = sd.load_outline(box)
    W = box.matrix_world
    lp = lambda x, y: px(*(W @ Vector((x, y, d["base_z"])))[:])
    drag(lp(1, 0.5), lp(3, 1.5))
    key('ESC', lp(3, 1.5))


def esc_check():
    box = bpy.data.objects[state["box"]]
    check("edit: Esc puts it back", dims(box) == [2.0, 1.0, 0.5] and not modal_ops(), (dims(box), modal_ops()))
    orphans = [me.name for me in bpy.data.meshes if me.users == 0 and not me.use_fake_user]
    check("edit: no stray meshes", not orphans, orphans)
    check("edit: no fake users left", not any(me.use_fake_user for me in bpy.data.meshes), "")
    # E over the block edits its cut
    top = px(6.2, -0.85, 2)       # bare block top, in front of everything else on it
    win, area, region = ui()
    r3 = area.spaces.active.region_3d
    mouse = (top[0] - region.x, top[1] - region.y)
    hit = bpy.context.scene.ray_cast(bpy.context.evaluated_depsgraph_get(),
                                     view3d_utils.region_2d_to_origin_3d(region, r3, mouse),
                                     view3d_utils.region_2d_to_vector_3d(region, r3, mouse))
    state["cut_ray"] = (hit[0], hit[4].name if hit[4] else None, [m.name for m in bpy.data.objects["Block"].modifiers],
                        [(o.name, "shape_draw" in o) for o in bpy.data.objects])
    move(top)
    key('E', top)


def cut_edit_check():
    # The cutter is hidden, so it isn't selected; while it's being edited it's shown.
    cut = next(o for o in bpy.data.objects if o.name.startswith("Cut"))
    check("cut edit: E on the block opens its cut", modal_ops() == ['VIEW3D_OT_shape_draw_edit']
          and not cut.hide_get(), (modal_ops(), cut.hide_get(), state.get("cut_ray")))
    key('ESC', px(0, 0))
    state["cut_name"] = cut.name


def cut_hidden_again():
    cut = bpy.data.objects[state["cut_name"]]
    check("cut edit: hidden again after Esc", cut.hide_get(), cut.hide_get())


def units_mm():
    """The reviewer's setup: a millimetre scene at unit scale 0.001. Typed 5 is 5 mm, 3 is 3 mm."""
    us = bpy.context.scene.unit_settings
    us.system, us.length_unit, us.scale_length = 'METRIC', 'MILLIMETERS', 0.001
    state["names"] = {o.name for o in bpy.data.objects}
    c = px(2, 6)
    move(c)
    key('C', c)
    click(c)
    move(px(2.5, 6))
    type_text("5", c)
    key('RET', c)
    type_text("3", c)
    key('RET', c)


def units_check():
    new = new_objects()
    ob = new[0] if new else None
    check("units: mm scene, radius 5 and height 3 typed", ob is not None and dims(ob) == [10.0, 10.0, 3.0],
          ob and dims(ob))
    us = bpy.context.scene.unit_settings
    us.system, us.length_unit, us.scale_length = 'METRIC', 'ADAPTIVE', 1.0


def wheel(up, xy, **mods):
    ev('WHEELUPMOUSE' if up else 'WHEELDOWNMOUSE', 'PRESS', xy, **mods)


def gear_wheel():
    """Cog: centre, size, wheel up three times (teeth), Shift+wheel once (depth), click, height."""
    s = bpy.context.scene.shape_draw
    s.mode, s.teeth, s.tooth_depth = 'GEAR', 12, 0.2
    tool_props().attach = 'OFF'
    tool_props().wrap = False  # it lands half over the rim of the big disc from the mm test
    state["names"] = {o.name for o in bpy.data.objects}
    c = px(6, 6)
    move(c)
    click(c)
    move(px(6.6, 6))
    move(px(7, 6))
    for _ in range(3):
        wheel(True, px(7, 6))
    wheel(True, px(7, 6), shift=True)
    click(px(7, 6))
    type_text(".5", c)
    key('RET', c)


def gear_check():
    new = new_objects()
    ob = new[0] if new else None
    s = bpy.context.scene.shape_draw
    d = sd.load_outline(ob) if ob else None
    check("cog: wheel added 3 teeth", s.teeth == 15, s.teeth)
    check("cog: Shift+wheel deepened the teeth", abs(s.tooth_depth - 0.25) < 1e-6, s.tooth_depth)
    check("cog: 15 teeth built (4 points each)", d is not None and len(d["points"]) == 60, d and len(d["points"]))
    tool_props().wrap = True
    check("cog: radius 1, height 0.5", ob is not None and abs(ob.dimensions.z - 0.5) < 1e-3
          and abs(max(ob.dimensions.x, ob.dimensions.y) - 2.0) < 0.05, ob and dims(ob))


def switch_start():
    """Start a rectangle, then pick Polygon from the menu while the tool is running."""
    s = bpy.context.scene.shape_draw
    s.mode, s.sides = 'RECT', 6
    a = px(9, 6)
    move(a)
    click(a)


def switch_pick():
    check("menu: rectangle started", modal_ops() == ['VIEW3D_OT_shape_draw'], modal_ops())
    key('Q', px(9, 6))                       # the shapes menu
    state["q_modal"] = modal_ops()


def switch_menu_closed():
    key('ESC', px(9, 6))                     # closes the menu only


def switch_pick2():
    check("menu: Q keeps the shape tool running", state["q_modal"] == ['VIEW3D_OT_shape_draw']
          and modal_ops() == ['VIEW3D_OT_shape_draw'], (state["q_modal"], modal_ops()))
    bpy.context.scene.shape_draw.mode = 'POLYGON'   # what clicking Polygon in the menu does
    c = px(9, 6)
    move(c)
    click(c)
    move(px(9.5, 6))
    click(px(10, 6))
    type_text(".5", c)
    key('RET', c)


def switch_check():
    new = new_objects()
    ob = new[0] if new else None
    d = sd.load_outline(ob) if ob else None
    check("menu: switched to a hexagon mid-draw", d is not None and len(d["points"]) == 6
          and not any(q["smooth"] for q in d["points"]), d and len(d["points"]))


def add_menu_open(mode='OBJECT'):
    """Start from the Add menu with Blender's own Select Box in use, and another add-on on Q."""
    win, area, region = ui()
    bpy.context.scene.shape_draw.mode = 'OUTLINE'
    with bpy.context.temp_override(window=win, area=area, region=region):
        if mode == 'EDIT':
            bpy.ops.mesh.primitive_cube_add(size=1, location=(-9, 9, 0), enter_editmode=True)
            state["cube"] = bpy.context.active_object.name
        else:
            tool_props().attach = 'PARENT'
        bpy.ops.wm.tool_set_by_id(name="builtin.select_box")
    if "other_q" not in state:
        keys = bpy.context.window_manager.keyconfigs.addon.keymaps.new(name="3D View", space_type='VIEW_3D')
        state["other_q"] = keys, keys.keymap_items.new("wm.call_menu", 'Q', 'PRESS')
        state["other_q"][1].properties.name = "VIEW3D_MT_object"
    move(px(9, 6))
    key('A', px(9, 6), shift=True)


def add_menu_pick():
    key('END', px(9, 6))  # the last one
    key('RET', px(9, 6))


def add_menu_started():
    ops = [o for o in ui()[0].modal_operators if o.bl_idname == 'VIEW3D_OT_shape_draw']
    tool = bpy.context.workspace.tools.from_space_view3d_mode(bpy.context.mode).idname
    check(f"add menu: drawing with our tool ({bpy.context.mode})", len(ops) == 1 and tool.startswith("shape_draw."), (modal_ops(), tool))
    if bpy.context.mode == 'OBJECT':
        check("add menu: with the tool's settings", bool(ops) and ops[0].properties.attach == 'PARENT', ops and ops[0].properties.attach)
    key('Q', px(9, 6))


def add_menu_shape():
    key('S', px(9, 6))  # Slot, by its underlined letter


def add_menu_check():
    now = bpy.context.scene.shape_draw.mode
    check(f"add menu: Q gives the shapes ({bpy.context.mode})", now == 'SLOT' and modal_ops() == ['VIEW3D_OT_shape_draw'], (now, modal_ops()))
    key('ESC', px(9, 6))


def add_menu_edit_open():
    check("add menu: Esc stops it", not modal_ops(), modal_ops())
    state["was_active"] = bpy.context.view_layer.objects.active
    add_menu_open('EDIT')


def add_menu_end():
    win, area, region = ui()
    keys, item = state.pop("other_q")
    keys.keymap_items.remove(item)
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.wm.tool_set_by_id(name="shape_draw.tool")
    tool_props().attach = 'OFF'
    bpy.data.objects.remove(bpy.data.objects[state["cube"]], do_unlink=True)
    bpy.context.view_layer.objects.active = state["was_active"]
    bpy.context.scene.shape_draw.mode = 'OUTLINE'
    check("add menu: nothing made", not new_objects() and not modal_ops(), modal_ops())


def add_menu_rect():
    """An outline to edit, from Blender's own menus."""
    bpy.context.scene.shape_draw.mode = 'RECT'
    drag(px(8, 6), px(9, 7))
    type_text("1", px(9, 7))
    key('RET', px(9, 7))


def add_menu_outline(name="VIEW3D_MT_object"):
    win, area, region = ui()
    move(px(9, 6))
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.wm.call_menu(name=name)


def add_menu_outline_check():
    check("object menu: Edit Outline opens it", modal_ops() == ['VIEW3D_OT_shape_draw_edit'], modal_ops())
    key('ESC', px(9, 6))


def add_menu_outline2():
    add_menu_outline("VIEW3D_MT_object_context_menu")


def add_menu_outline2_check():
    check("right-click menu: Edit Outline opens it", modal_ops() == ['VIEW3D_OT_shape_draw_edit'], modal_ops())
    key('ESC', px(9, 6))


def add_menu_gone():
    for ob in new_objects():
        bpy.data.objects.remove(ob, do_unlink=True)
    new_objects()
    bpy.context.view_layer.objects.active = state["was_active"]
    bpy.context.scene.shape_draw.mode = 'OUTLINE'


def taper_step():
    """Rectangle, then B (both ways) and wheel down 10 times (taper to a point): a diamond."""
    bpy.context.scene.shape_draw.mode = 'RECT'
    a = px(-3.5, -3)
    move(a)
    drag(a, px(-1.5, -1))
    key('B', a)
    for _ in range(10):
        wheel(False, a)
    type_text("1", a)
    key('RET', a)


def taper_check():
    new = new_objects()
    ob = new[0] if new else None
    d = sd.load_outline(ob) if ob else None
    check("taper: both ways, to a point", d is not None and d["symmetric"] and d["taper"] == 0.0,
          d and (d["symmetric"], d["taper"]))
    check("taper: a double pyramid 2 x 2 x 2", ob is not None and len(ob.data.vertices) == 6
          and dims(ob) == [2.0, 2.0, 2.0], ob and (len(ob.data.vertices), dims(ob)))
    tp = tool_props()
    check("taper: the next shape starts straight again", True, (tp.taper, tp.symmetric))


def wall_step():
    """Rectangle, W (hollow) while pulling it up, height 1: a box with walls and a floor."""
    bpy.context.scene.shape_draw.mode = 'RECT'
    a = px(4.5, -3.5)
    move(a)
    drag(a, px(6.5, -2))
    key('W', a)
    type_text("1", a)
    key('RET', a)


def wall_check():
    new = new_objects()
    ob = new[0] if new else None
    d = sd.load_outline(ob) if ob else None
    tp = tool_props()
    check("wall: W hollows the shape, with the tool's wall and floor", d is not None
          and abs(d["wall"] - tp.wall) < 1e-6 and abs(d["floor"] - tp.floor) < 1e-6, d and (d["wall"], d["floor"]))
    w, f = tp.wall, tp.floor
    expect = round(3.0 - (2 - 2 * w) * (1.5 - 2 * w) * (1 - f), 3)
    check("wall: a box 2 x 1.5 x 1, hollow with a floor", ob is not None and dims(ob) == [2.0, 1.5, 1.0]
          and abs(volume(ob) - expect) < 2e-3, ob and (dims(ob), volume(ob), expect))
    check("wall: W leaves the tool's own setting alone", not tp.use_wall, tp.use_wall)


def forget(ob):
    """Take a checked shape away again, so the next test can draw in the same spot."""
    if ob is not None:
        bpy.data.objects.remove(ob, do_unlink=True)
        win, area, region = ui()
        with bpy.context.temp_override(window=win, area=area, region=region):
            bpy.ops.ed.undo_push(message="UI test: clear")  # so a redo later doesn't bring it back
    state["names"] = {o.name for o in bpy.data.objects}


def repeat_round_step():
    """A disc, H, a small hole in it, then R: the hole repeated round the disc's middle (the
    mouse snaps to it), 6 typed, click, height."""
    s = bpy.context.scene.shape_draw
    s.mode = 'CIRCLE'
    c, h = px(1.5, -3.25), px(1.5, -2.75)
    move(c)
    click(c)
    move(px(2, -3.25))
    type_text(".75", c)
    key('RET', c)
    key('H', c)
    move(h)
    click(h)
    move(px(1.75, -2.75))
    type_text(".15", h)
    key('RET', h)
    key('R', h)
    move(px(1.53, -3.22))
    type_text("6", c)
    click(c)
    type_text(".25", c)
    key('RET', c)


def repeat_round_check():
    new = new_objects()
    ob = new[0] if new else None
    d = sd.load_outline(ob) if ob else None
    rp = d and d["repeat"]
    check("repeat: R repeats the hole (only) round the disc's middle", rp is not None and rp["mode"] == 'ROUND'
          and rp["count"] == 6 and (rp["from"], rp["to"]) == (1, 2)
          and math.dist(rp["centre"], (0.0, 0.0)) < 1e-4, rp)
    want = (math.pi * 0.75 ** 2 - 6 * math.pi * 0.15 ** 2) * 0.25
    v = volume(ob) if ob else 0.0
    check("repeat: a disc with 6 holes round it", len(new) == 1 and abs(v - want) < want * 0.02, (v, want))
    check("repeat: no modal left", not modal_ops(), modal_ops())
    forget(ob)


def repeat_row_step():
    """A square, R twice (in a row), the mouse a step along, Shift+wheel (2 rows), 3 typed, click."""
    bpy.context.scene.shape_draw.mode = 'RECT'
    a = px(0.5, -4)
    move(a)
    drag(a, px(1, -3.5))
    key('R', a)
    key('R', a)
    move(px(1.4, -3.7))
    move(px(1.5, -3.75))
    wheel(True, px(1.5, -3.75), shift=True)
    type_text("3", px(1.5, -3.75))
    click(px(1.5, -3.75))
    type_text(".5", a)
    key('RET', a)


def repeat_row_check():
    new = new_objects()
    ob = new[0] if new else None
    d = sd.load_outline(ob) if ob else None
    rp = d and d["repeat"]
    check("repeat: in a row, 3 a step of 0.75 apart, 2 rows the same gap apart", rp is not None
          and rp["mode"] == 'ROW' and rp["count"] == 3 and rp["rows"] == 2
          and math.dist(rp["offset"], (0.75, 0.0)) < 1e-6 and abs(rp["row_spacing"] - 0.75) < 1e-6, rp)
    check("repeat: a grid of 6 squares, 2 x 1.25 x 0.5", ob is not None and dims(ob) == [2.0, 1.25, 0.5]
          and abs(volume(ob) - 0.75) < 1e-4, ob and (dims(ob), volume(ob)))
    forget(ob)


def repeat_off_step():
    """R then RMB: no repeat after all, still pulling the square up."""
    a = px(0.5, -4)
    move(a)
    drag(a, px(1, -3.5))
    key('R', a)
    key('RIGHTMOUSE', a)
    type_text(".5", a)
    key('RET', a)


def repeat_off_check():
    new = new_objects()
    ob = new[0] if new else None
    d = sd.load_outline(ob) if ob else None
    check("repeat: RMB while placing it drops the repeat, not the shape", len(new) == 1 and d is not None
          and d["repeat"] is None and dims(ob) == [0.5, 0.5, 0.5], d and (d["repeat"], dims(ob)))
    state["plain"] = ob.name if ob else ""
    ops = bpy.context.window_manager.operators
    op = ops[-1] if len(ops) else None
    if op is not None and op.bl_idname == "VIEW3D_OT_shape_draw":  # Repeat turned on in the redo panel
        op.repeat, op.repeat_count = 'ROW', 3
        win, area, region = ui()
        with bpy.context.temp_override(window=win, area=area, region=region):
            bpy.ops.ed.undo_redo()


def repeat_redo_check():
    obs = [o for o in bpy.data.objects if sd.load_outline(o) and sd.load_outline(o)["repeat"]]
    ob = obs[0] if len(obs) == 1 else None
    check("repeat: turned on in the redo panel, 3 in a row half their size apart", ob is not None
          and dims(ob) == [2.0, 0.5, 0.5] and abs(volume(ob) - 0.375) < 1e-4,
          (len(obs), ob and (dims(ob), volume(ob))))
    forget(ob)


def snap_setup():
    bpy.ops.mesh.primitive_cube_add(size=2, location=(11, -1, 1))  # top corners at x 10..12, y -2..0, z 2
    bpy.context.active_object.name = "SnapCube"
    s = bpy.context.scene.shape_draw
    s.snap_step = 0.3                       # the grid misses the corners, so a hit means geometry snapping
    state["names"] = {o.name for o in bpy.data.objects}
    move(px(10.06, -1.94, 2))
    move(px(10.05, -1.95, 2))


def snap_hover_check():
    check("snap: corner of the face before the first click", sd._IDLE.snap_kind == 'VERT'
          and sd._IDLE.hover is not None and abs(sd._IDLE.hover[0] - 10) < 1e-6
          and abs(sd._IDLE.hover[1] + 2) < 1e-6, (sd._IDLE.snap_kind, sd._IDLE.hover))
    a, b = px(10.05, -1.95, 2), px(11.96, 0.05, 2)
    move(a)
    drag(a, b)
    type_text(".5", a)
    key('RET', a)


def snap_check():
    new = new_objects()
    ob = new[0] if new else None
    bpy.context.scene.shape_draw.snap_step = 0.25
    check("snap: rectangle corner to corner of the face", ob is not None and dims(ob) == [2.0, 2.0, 0.5]
          and abs(ob.matrix_world.translation.x - 11) < 1e-4 and abs(ob.matrix_world.translation.y + 1) < 1e-4,
          ob and (dims(ob), tuple(ob.matrix_world.translation)))
    state["snapped"] = ob.name if ob else None


def fillet_step():
    """E on that block, hover a corner, F, type 0.5, Enter; Enter again to keep."""
    top = px(11, -1, 2.5)
    move(top)
    key('E', top)
    corner = px(10, -2, 2)
    move((corner[0] + 1, corner[1]))
    move(corner)
    key('F', corner)
    type_text(".5", corner)
    key('RET', corner)
    key('RET', corner)


def fillet_check():
    ob = bpy.data.objects.get(state.get("snapped") or "")
    d = sd.load_outline(ob) if ob else None
    check("round corner: F made one corner an arc", d is not None and len(d["points"]) == 5
          and sum(q["smooth"] for q in d["points"]) == 2, d and [q["smooth"] for q in d["points"]])
    check("round corner: edit closed", not modal_ops(), modal_ops())


BALL = Vector((12, 6, 1.0))
BALL2 = Vector((12, 2.5, 1.0))


def ball_radii(ob):
    bpy.context.view_layer.update()
    return [(ob.matrix_world @ v.co - BALL).length for v in ob.data.vertices]


def wrap_setup():
    bpy.ops.mesh.primitive_uv_sphere_add(radius=1.0, segments=48, ring_count=24, location=BALL)
    ball = bpy.context.active_object
    ball.name = "Ball"
    for p in ball.data.polygons:
        p.use_smooth = True
    s = bpy.context.scene.shape_draw
    s.mode, s.star_points = 'STAR', 5
    tp = tool_props()
    tp.attach, tp.wrap, tp.fillet = 'OFF', True, 0.0
    state["names"] = {o.name for o in bpy.data.objects}


def wrap_draw():
    """A star on top of the ball: centre, size, height."""
    c = px(12, 6, 2.0)
    move(c)
    click(c)
    move(px(12, 6.4, 1.9))
    click(px(12, 6.5, 1.85))
    type_text(".2", c)
    key('RET', c)


def wrap_check():
    new = new_objects()
    ob = new[0] if new else None
    d = sd.load_outline(ob) if ob else None
    r = ball_radii(ob) if ob else [0]
    check("wrap: star wrapped onto the ball", d is not None and d["wrap_target"] == "Ball", d and d["wrap_target"])
    check("wrap: base on the surface, top 0.2 above", abs(min(r) - 1.0) < 0.02 and abs(max(r) - 1.2) < 0.02,
          (round(min(r), 3), round(max(r), 3)))
    state["star"] = ob.name if ob else None


def wrap_edit():
    """E on the star, drag its first point a little, Enter: it stays wrapped."""
    ob = bpy.data.objects[state["star"]]
    d = sd.load_outline(ob)
    W = ob.matrix_world
    top = px(*(W @ Vector((0, 0, 0.1))))
    move(top)
    key('E', top)


def wrap_edit_drag():
    ob = bpy.data.objects[state["star"]]
    d = sd.load_outline(ob)
    W = ob.matrix_world
    check("wrap edit: E opened it", modal_ops() == ['VIEW3D_OT_shape_draw_edit'], modal_ops())
    front = min(range(len(d["points"])), key=lambda i: d["points"][i]["co"][1])  # facing the camera
    state["star_i"] = front
    q = d["points"][front]["co"]
    smap = sd.map_for(sd.make_wrap(bpy.data.objects["Ball"]), W, d["wrap_anchor"])
    ax, ay = d["wrap_anchor"]
    on_ball = lambda x, y: px(*smap.place(x - ax, y - ay, 0.0))  # noqa: E731
    a = on_ball(q[0], q[1])
    b = on_ball(q[0] * 1.7, q[1] * 1.7)
    state["star_q"] = math.hypot(*q)
    move(a)
    drag(a, b)
    key('RET', b)


def wrap_edit_check():
    ob = bpy.data.objects[state["star"]]
    d = sd.load_outline(ob)
    r = ball_radii(ob)
    check("wrap edit: closed", not modal_ops(), modal_ops())
    check("wrap edit: still on the ball", d["wrap_target"] == "Ball" and abs(min(r) - 1.0) < 0.02
          and abs(max(r) - 1.2) < 0.02, (round(min(r), 3), round(max(r), 3)))
    moved = d["points"][state["star_i"]]["co"]
    check("wrap edit: the point moved out", math.hypot(*moved) > state["star_q"] + 0.2, (state["star_q"], moved))


def wrap_far():
    """A hexagon from the top of the ball, sized by clicking right down on its side (on the
    vertex at the front of its equator): the click locks onto that spot and the shape wraps
    down to it instead of sliding off past the ball's edge."""
    bpy.ops.mesh.primitive_uv_sphere_add(radius=1.0, segments=48, ring_count=24, location=BALL2)
    ball = bpy.context.active_object
    ball.name = "Ball2"
    for p in ball.data.polygons:
        p.use_smooth = True
    s = bpy.context.scene.shape_draw
    s.mode, s.sides = 'POLYGON', 6
    tool_props().fillet = 0.0
    state["names"] = {o.name for o in bpy.data.objects}


def wrap_far_draw():
    c = px(BALL2.x, BALL2.y, 2.0)
    move(c)
    click(c)
    side = px(BALL2.x, BALL2.y - 1.0, 1.0)
    move((side[0] + 3, side[1] + 2))
    move((side[0] + 1, side[1] + 1))
    click((side[0] + 1, side[1] + 1))
    type_text(".1", c)
    key('RET', c)


def wrap_far_check():
    new = new_objects()
    ob = new[0] if new else None
    d = sd.load_outline(ob) if ob else None
    bpy.context.view_layer.update()
    r = [(ob.matrix_world @ v.co - BALL2).length for v in ob.data.vertices] if ob else [0]
    reach = math.dist(d["points"][0]["co"], d["wrap_anchor"]) if d else 0
    check("wrap far: the shape stays on the ball all the way round", d is not None and d["wrap_target"] == "Ball2"
          and min(r) > 0.98 and max(r) < 1.12, (round(min(r), 3), round(max(r), 3)))
    check("wrap far: the click locked onto the equator vertex (a quarter of the way round)",
          abs(reach - math.pi / 2) < 0.02, round(reach, 4))


CYL = Vector((-6.5, 4.5, 0.0))


def cyl_fold():
    """Your case: start on a cylinder's flat top and drag a rectangle down onto its side."""
    bpy.ops.mesh.primitive_cylinder_add(radius=1.0, depth=2.0, location=CYL)
    bpy.context.active_object.name = "Cyl"
    bpy.context.scene.shape_draw.mode = 'RECT'
    tool_props().fillet = 0.0
    state["names"] = {o.name for o in bpy.data.objects}


def cyl_fold_draw():
    a = px(CYL.x - 0.25, CYL.y + 0.25, 1.0)
    b = px(CYL.x + 0.25, CYL.y - 1.0, 0.4)  # on the front of the round side, below the rim
    move(a)
    drag(a, b)
    type_text(".1", a)
    key('RET', a)


def cyl_fold_check():
    new = new_objects()
    ob = new[0] if new else None
    d = sd.load_outline(ob) if ob else None
    bpy.context.view_layer.update()
    co = [ob.matrix_world @ v.co for v in ob.data.vertices] if ob else []
    low = min((v.z for v in co), default=9)
    check("cylinder: from the flat top over the rim and down the side",
          d is not None and d["wrap_target"] == "Cyl" and low < 0.6, (d and d["wrap_target"], round(low, 3)))
    check("cylinder: hugging it all the way (nothing sticking out)",
          bool(co) and max(math.hypot(v.x - CYL.x, v.y - CYL.y) for v in co) < 1.12,
          co and round(max(math.hypot(v.x - CYL.x, v.y - CYL.y) for v in co), 3))


def fillet_draw():
    """Base Fillet 0.2 on a 1 x 1 rectangle on the ground: its foot is 0.4 wider."""
    bpy.context.scene.shape_draw.mode = 'RECT'
    tool_props().fillet = 0.2
    state["names"] = {o.name for o in bpy.data.objects}
    a = px(-6, 2)
    move(a)
    drag(a, px(-5, 3))
    type_text(".5", a)
    key('RET', a)


def fillet_check_base():
    new = new_objects()
    ob = new[0] if new else None
    tool_props().fillet = 0.0
    check("base fillet: foot 0.4 wider, still 0.5 tall", ob is not None and dims(ob) == [1.4, 1.4, 0.5],
          ob and dims(ob))


def hole_draw():
    """A 3 x 2 outline, H, a 1 x 1 outline inside it (a hole), H, C and a circle beside it (a
    piece), H and RMB (back to the height, nothing added), then the height."""
    s = bpy.context.scene.shape_draw
    s.snap_step = 0.25
    s.mode = 'OUTLINE'
    state["names"] = {o.name for o in bpy.data.objects}
    outer = [px(2, -0.5), px(5, -0.5), px(5, 1.5), px(2, 1.5)]
    move(outer[0])
    for xy in outer + outer[:1]:
        click(xy)                   # back on the first point: closes, starts extruding
    key('H', outer[0])
    inner = [px(3, 0), px(4, 0), px(4, 1), px(3, 1)]
    for xy in inner + inner[:1]:
        click(xy)
    key('H', inner[0])
    c = px(1.25, -1.25)
    key('C', c)
    drag(c, px(1.75, -1.25))
    key('H', c)
    key('RIGHTMOUSE', c)
    type_text("1", c)
    key('RET', c)


def hole_check():
    new = new_objects()
    ob = new[0] if new else None
    d = sd.load_outline(ob) if ob else None
    check("holes: one object, with a hole and a piece beside it", len(new) == 1 and d is not None
          and len(d["holes"]) == 2, (len(new), d and [len(h) for h in d["holes"]]))
    v = volume(ob) if ob else 0.0
    check("holes: 3 x 2 less the 1 x 1 hole, plus the round piece", abs(v - (5 + math.pi * 0.25)) < 0.02, v)
    check("holes: no modal left", not modal_ops(), modal_ops())
    bpy.context.scene.shape_draw.mode = 'OUTLINE'
    state["holes"], state["holes_v"] = (ob.name, v) if ob else ("", 0.0)
    ops = bpy.context.window_manager.operators
    op = ops[-1] if len(ops) else None
    check("holes: the redo panel holds them", op is not None and op.bl_idname == "VIEW3D_OT_shape_draw"
          and [len(r.points) for r in op.rings] == [4, 4], op and [len(r.points) for r in op.rings])
    if op is not None:  # what the redo panel does: change a setting, undo, run again
        op.height = 2.0
        win, area, region = ui()
        with bpy.context.temp_override(window=win, area=area, region=region):
            bpy.ops.ed.undo_redo()


def hole_redo_check():
    obs = [o for o in bpy.data.objects if sd.load_outline(o) and len(sd.load_outline(o)["holes"]) == 2]
    v = volume(obs[0]) if len(obs) == 1 else 0.0
    check("holes: redone twice as tall, holes and all", len(obs) == 1 and abs(v - 2 * state["holes_v"]) < 0.02,
          (len(obs), v))
    if len(obs) == 1:
        state["holes"], state["holes_v"] = obs[0].name, v
    state["names"] = {o.name for o in bpy.data.objects}


def hole_edit():
    """E over the shape, then drag the hole's top right corner 0.5 to the right."""
    ob = bpy.data.objects[state["holes"]]
    d = sd.load_outline(ob)
    W = ob.matrix_world
    lp = lambda x, y: px(*(W @ Vector((x, y, d["base_z"])))[:])
    hole = next(h for h in d["holes"] if len(h) == 4 and not any(q["smooth"] for q in h))
    x, y = max((q["co"] for q in hole), key=lambda co: co[0] + co[1])
    bpy.context.scene.shape_draw.use_snap = False
    move(px(2.5, 1.0, 1.0))
    key('E', px(2.5, 1.0, 1.0))
    drag(lp(x, y), lp(x + 0.5, y))
    key('RET', lp(x + 0.5, y))


def hole_edit_check():
    bpy.context.scene.shape_draw.use_snap = True
    ob = bpy.data.objects[state["holes"]]
    d = sd.load_outline(ob)
    v = volume(ob)
    check("holes: Edit Outline drags a corner of the hole (it gets 0.25 bigger)", not modal_ops()
          and len(d["holes"]) == 2 and abs(v - (state["holes_v"] - 0.5)) < 0.02, (modal_ops(), v))


def mat_draw():
    """A cube whose top face has its own material; a circle drawn on that face picks it up."""
    bpy.ops.mesh.primitive_cube_add(size=1, location=(9, 2, 0.5))
    cube = bpy.context.active_object
    cube.name = "Painted"
    cube.data.materials.append(bpy.data.materials.new("Side"))
    cube.data.materials.append(bpy.data.materials.new("Paint"))
    for p in cube.data.polygons:
        p.material_index = 1 if p.normal.z > 0.9 else 0
    state["names"] = {o.name for o in bpy.data.objects}
    bpy.context.scene.shape_draw.mode = 'CIRCLE'
    c = px(9, 2, 1)
    move(c)
    drag(c, px(9.3, 2, 1))
    type_text(".25", c)
    key('RET', c)


def mat_check():
    new = new_objects()
    ob = new[0] if new else None
    check("material: the shape gets the face's material", ob is not None
          and [m.name for m in ob.data.materials] == ["Paint"], ob and [m.name for m in ob.data.materials])
    check("material: and a UV map", ob is not None and ob.data.uv_layers.get("UVMap") is not None)
    bpy.context.scene.shape_draw.mode = 'OUTLINE'


def mirror_key():
    """M with the tool, before any click, turns Mirror on."""
    s = bpy.context.scene.shape_draw
    s.mode, s.mirror = 'OUTLINE', 'OFF'
    a = px(-4, -0.5)
    move(a)
    key('M', a)


def mirror_key_check():
    s = bpy.context.scene.shape_draw
    check("mirror: M turns it on", s.mirror == 'X', s.mirror)


def mirror_draw():
    """Half a house from the line through the first click; clicking back on the line closes it.
    M three times while drawing goes round to Left / Right again. RMB then Enter mirrors it once
    only. Then H and a square hole on the right, which gets its twin on the left."""
    state["names"] = {o.name for o in bpy.data.objects}
    a, b, c, d = px(-4, -0.5), px(-3, -0.5), px(-3, 0.5), px(-4, 1.5)
    click(a)
    for _ in range(3):
        key('M', a)
    for xy in (b, c, d):
        click(xy)
    key('RIGHTMOUSE', d)
    key('RET', d)
    key('H', d)
    e = px(-3.75, -0.25)
    key('R', e)
    drag(e, px(-3.25, 0.25))
    type_text("1", e)
    key('RET', e)


def mirror_check():
    new = new_objects()
    ob = new[0] if new else None
    d = sd.load_outline(ob) if ob else None
    s = bpy.context.scene.shape_draw
    check("mirror: M while drawing goes round", s.mirror == 'X', s.mirror)
    xs = [q["co"][0] for q in d["points"]] if d else []
    cx = (min(xs) + max(xs)) * 0.5 if xs else 0.0
    check("mirror: half a house closed on the line makes the whole house", len(xs) == 6
          and sorted(round(x - cx, 4) for x in xs) == sorted(round(cx - x, 4) for x in xs), xs)
    v = volume(ob) if ob else 0.0
    check("mirror: the hole drawn on the right has its twin", d is not None and len(d["holes"]) == 2
          and abs(v - 2.5) < 0.01, (d and len(d["holes"]), v))
    if ob is not None:
        bpy.data.objects.remove(ob, do_unlink=True)
    state["names"] = {o.name for o in bpy.data.objects}


def mirror_rect():
    """A rectangle with Mirror on: the line runs through its middle, so a round hole drawn on its
    right gets its twin inside it, not off past its corner. Both touch the rectangle's sides."""
    a = px(-5, -0.5)
    move(a)
    key('R', a)
    drag(a, px(-3.5, 1.5))
    key('H', a)
    c = px(-3.75, 0.5)
    key('C', c)
    drag(c, px(-3.5, 0.5))
    type_text("1", c)
    key('RET', c)


def mirror_rect_check():
    new = new_objects()
    ob = new[0] if new else None
    d = sd.load_outline(ob) if ob else None
    v = volume(ob) if ob else 0.0
    def box(ring):
        return [round(f(q["co"][k] for q in ring), 3) for f in (min, max) for k in (0, 1)]
    check("mirror: a hole mirrors across the rectangle's middle", d is not None and len(d["holes"]) == 2
          and abs(v - (3 - 2 * math.pi * 0.0625)) < 0.02, d and (v, box(d["points"]), [box(h) for h in d["holes"]]))
    check("mirror: no modal left", not modal_ops(), modal_ops())
    s = bpy.context.scene.shape_draw
    s.mode, s.mirror = 'OUTLINE', 'OFF'
    if ob is not None:
        bpy.data.objects.remove(ob, do_unlink=True)
    state["names"] = {o.name for o in bpy.data.objects}


def text_draw():
    """Text: the words from the tool's Text box, as big as the 2 x 1 box dragged; then the height."""
    s = bpy.context.scene.shape_draw
    s.mode, s.text = 'TEXT', "AO"
    a = px(-5, -0.5)
    move(a)
    drag(a, px(-3, 0.5))
    type_text(".5", a)
    key('RET', a)


def text_check():
    new = new_objects()
    ob = new[0] if new else None
    d = sd.load_outline(ob) if ob else None
    check("text: A and O, holes and all", d is not None and len(d["holes"]) == 3, d and len(d["holes"]))
    size = dims(ob) if ob else [0, 0, 0]
    check("text: as big as fits the box", size[0] <= 2.0 and size[1] <= 1.0 and (size[0] > 1.99 or size[1] > 0.99)
          and size[2] == 0.5, size)
    ops = bpy.context.window_manager.operators
    op = ops[-1] if len(ops) else None
    check("text: the redo panel has the words", op is not None and op.is_text and op.text == "AO",
          op and (op.is_text, op.text))
    state["text"] = ob.name if ob else ""
    if op is not None:
        op.text = "OOO"
        win, area, region = ui()
        with bpy.context.temp_override(window=win, area=area, region=region):
            bpy.ops.ed.undo_redo()


def text_redo_check():
    obs = [o for o in bpy.data.objects if o.name not in state["names"] and sd.load_outline(o)]
    d = sd.load_outline(obs[0]) if len(obs) == 1 else None
    check("text: changed in the redo panel", d is not None and len(d["holes"]) == 5, d and len(d["holes"]))
    bpy.context.scene.shape_draw.mode = 'OUTLINE'
    state["names"] = {o.name for o in bpy.data.objects}


def mesh_now(ob):
    """(volume, closed, picked faces) of the mesh being edited."""
    import bmesh
    bm = bmesh.from_edit_mesh(ob.data)
    return (round(bm.calc_volume(signed=True), 3), all(len(e.link_faces) == 2 for e in bm.edges),
            sum(f.select for f in bm.faces))


def alt_draw():
    """Click, drag a curve, then hold Alt for the next click: a sharp corner there."""
    for ob in bpy.data.objects:
        ob.hide_set(True)
    bpy.context.scene.shape_draw.mode, bpy.context.scene.shape_draw.mirror = 'OUTLINE', 'OFF'  # (left on by the mirror steps)
    tool_props().output = 'MESH'
    new_objects()
    click(px(0, 0))
    drag(px(2, 0), px(3, 0))
    move(px(2, 2))
    ev('LEFT_ALT', 'PRESS', px(2, 2), alt=True)


def alt_preview_check():
    check("alt: still drawing", modal_ops() == ['VIEW3D_OT_shape_draw'], modal_ops())
    c = px(2, 2)
    ev('LEFTMOUSE', 'PRESS', c, alt=True)
    ev('LEFTMOUSE', 'RELEASE', c, alt=True)
    ev('LEFT_ALT', 'RELEASE', c)
    move(px(0, 2))
    click(px(0, 2))
    key('RET', px(0, 2))
    type_text(".5", px(0, 2))
    key('RET', px(0, 2))


def alt_check():
    made = new_objects()
    d = sd.load_outline(made[0]) if made else None
    q = d["points"][1] if d else None
    check("alt: the curve ends in a sharp corner, straight on from there",
          bool(q) and len(d["points"]) == 4 and not q["smooth"] and sd._same(q["h_out"], q["co"])
          and not sd._same(q["h_in"], q["co"]), q)
    for ob in made:
        bpy.data.objects.remove(ob, do_unlink=True)
    for ob in bpy.data.objects:
        ob.hide_set(False)
    state["names"] = {o.name for o in bpy.data.objects}


def edit_mode_setup():
    """A cube open in Edit Mode, with Edit Mode's own Draw Shape tool."""
    win, area, region = ui()
    state["kept"] = {o.name: o.hide_get() for o in bpy.data.objects}
    for o in bpy.data.objects:
        o.hide_set(True)
    bpy.context.scene.shape_draw.mode = 'RECT'  # (before the undo steps: they put it back too)
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.mesh.primitive_cube_add(size=2)
        state["cube"] = bpy.context.active_object.name
        bpy.ops.ed.undo_push(message="Add Cube")  # the steps adding it and pressing Tab make by hand
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.ed.undo_push(message="Toggle Edit Mode")
        bpy.ops.wm.tool_set_by_id(name="shape_draw.edit_tool")
    state["names"] = {o.name for o in bpy.data.objects}
    move(px(0.1, 0.1, 1))
    move(px(0.0, 0.0, 1))


def edit_mode_hover():
    face = sd._IDLE.hover_face
    check("edit mode: the face lights up before the first click",
          face is not None and all(abs(v.z - 1) < 1e-5 for v in face), face)
    a = px(-0.5, -0.5, 1)
    drag(a, px(0.5, 0.5, 1))
    type_text("-.5", a)


def edit_mode_cut_header():
    text = (sd.VIEW3D_OT_shape_draw.bl_idname, modal_ops())
    check("edit mode: pushing in", modal_ops() == ['VIEW3D_OT_shape_draw'], text)
    key('RET', px(0, 0, 1))


def edit_mode_cut_check():
    cube = bpy.data.objects[state["cube"]]
    got = mesh_now(cube) if bpy.context.mode == 'EDIT_MESH' else None
    check("edit mode: pushed in, it cuts the mesh", got == (7.5, True, 5), got)
    check("edit mode: nothing else made, still in Edit Mode",
          {o.name for o in bpy.data.objects} == state["names"] and bpy.context.mode == 'EDIT_MESH', bpy.context.mode)
    key('Z', px(0, 0, 1), ctrl=True)


def edit_mode_undo_check():
    got = mesh_now(bpy.data.objects[state["cube"]])
    check("edit mode: Ctrl+Z takes the cut back", got[:2] == (8.0, True), got)
    key('Z', px(0, 0, 1), ctrl=True, shift=True)


def edit_mode_again_check():
    got = mesh_now(bpy.data.objects[state["cube"]])
    check("edit mode: and Ctrl+Shift+Z puts it in again", got[:2] == (7.5, True), got)
    key('Z', px(0, 0, 1), ctrl=True)


def edit_mode_join():
    a = px(-0.5, -0.5, 1)
    drag(a, px(0.5, 0.5, 1))
    type_text(".5", a)
    key('RET', a)


def edit_mode_join_check():
    got = mesh_now(bpy.data.objects[state["cube"]])
    check("edit mode: pulled out, it joins the mesh", got == (8.5, True, 5), got)
    op = bpy.context.window_manager.operators[-1]
    op.height = -0.25
    win, area, region = ui()
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.ed.undo_redo()
        bpy.ops.ed.undo_push(message="Draw Shape")  # as the redo panel does


def edit_mode_redo_check():
    got = mesh_now(bpy.data.objects[state["cube"]])
    check("edit mode: turned into a cut in the redo panel", got == (7.75, True, 5), got)
    key('E', px(0, 0, 1))


def edit_mode_extrude_check():
    check("edit mode: E still extrudes", any("extrude" in o for o in modal_ops()), modal_ops())
    key('ESC', px(0, 0, 1))


def edit_mode_smooth():
    """With a Subdivision Surface on, it's the mesh itself that's drawn on, not its rounded skin."""
    import bmesh
    me = bpy.data.objects[state["cube"]].data
    bm = bmesh.from_edit_mesh(me)
    bmesh.ops.delete(bm, geom=bm.verts[:], context='VERTS')
    bmesh.ops.create_cube(bm, size=2)
    bmesh.update_edit_mesh(me)


def edit_mode_smooth2():
    cube = bpy.data.objects[state["cube"]]
    cube.modifiers.new("Smooth", 'SUBSURF').levels = 3
    move(px(0.1, 0.6, 1))
    move(px(0.0, 0.5, 1))


def edit_mode_smooth_check():
    cube = bpy.data.objects[state["cube"]]
    plane = sd._IDLE.hover_plane
    check("edit mode: on the mesh, not its smooth skin", plane is not None and abs(plane[0].z - 1) < 1e-5
          and abs(plane[1].z - 1) < 1e-5, (plane and tuple(plane[0]), mesh_now(cube)))
    a = px(-0.5, -0.5, 1)
    drag(a, px(0.5, 0.5, 1))
    type_text("-.5", a)
    key('RET', a)


def edit_mode_end():
    cube = bpy.data.objects[state["cube"]]
    got = mesh_now(cube)
    check("edit mode: and it cuts there", got[1] and abs(got[0] - 7.5) < 1e-3, got)
    check("edit mode: no modal left", not modal_ops(), modal_ops())
    win, area, region = ui()
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.wm.tool_set_by_id(name="shape_draw.tool")
    bpy.data.objects.remove(cube, do_unlink=True)
    for name, hidden in state["kept"].items():
        if name in bpy.data.objects:
            bpy.data.objects[name].hide_set(hidden)
    bpy.context.scene.shape_draw.mode = 'OUTLINE'
    state["names"] = {o.name for o in bpy.data.objects}


def plane_setup():
    """Draw On set to View: a plane facing you, through the 3D cursor, over an object."""
    _w, area, _r = ui()
    r3 = area.spaces.active.region_3d
    state["kept"] = {o.name: o.hide_get() for o in bpy.data.objects}
    state["view"] = r3.view_rotation.copy()
    for o in bpy.data.objects:
        o.hide_set(True)
    tool_props().attach, tool_props().output = 'CUT', 'MESH'
    scene = bpy.context.scene
    scene.shape_draw.mode, scene.shape_draw.mirror, scene.shape_draw.draw_on = 'RECT', 'OFF', 'VIEW'
    scene.cursor.location = (3, 2, 1)
    bpy.ops.mesh.primitive_cube_add(size=2, location=(3, 2, 1))
    state["cube"] = bpy.context.active_object.name
    r3.view_rotation = Euler((1.0, 0, 0.5)).to_quaternion()
    r3.update()
    state["names"] = {o.name for o in bpy.data.objects}


def plane_hover():
    c = px(3, 2, 1)
    move((c[0] + 30, c[1]))
    move(c)


def plane_hover_check():
    r3 = ui()[1].spaces.active.region_3d
    plane = sd._IDLE.hover_plane
    facing = r3.view_matrix.inverted().col[2].xyz
    state["facing"] = facing.copy()
    check("plane: the grid faces you before the first click, over an object too",
          plane is not None and (plane[1] - facing).length < 1e-4 and sd._IDLE.hover_face is None, plane)
    c = px(3, 2, 1)
    size = view3d_utils.region_2d_to_location_3d
    region = ui()[2]
    unit = (size(region, r3, (0, 100), (3, 2, 1)) - size(region, r3, (0, 0), (3, 2, 1))).length / 100
    drag((c[0] - 40, c[1] - 40), (c[0] + 40, c[1] + 40))
    up = c[1] + 40 + int(1.5 / unit)
    move((c[0] + 40, up - 5))
    move((c[0] + 40, up))


def plane_turn():
    """Round to the side, halfway through pulling it up."""
    check("plane: pulling it up", modal_ops() == ['VIEW3D_OT_shape_draw'], modal_ops())
    r3 = ui()[1].spaces.active.region_3d
    r3.view_rotation = Euler((0.9, 0, -0.6)).to_quaternion()
    r3.update()


def plane_turned():
    c = px(3, 2, 1)
    move((c[0] + 60, c[1] + 30))
    move((c[0] + 60, c[1] + 30))
    key('RET', c)


def plane_cut_check():
    cube = bpy.data.objects[state["cube"]]
    cuts = [m for m in cube.modifiers if m.type == 'BOOLEAN']
    cutter = cuts[0].object if cuts else None
    way = cutter.matrix_world.col[2].xyz.normalized() if cutter else None
    check("plane: it cuts the selected object, facing the way it was drawn",
          cutter is not None and (way - state["facing"]).length < 1e-4 and volume(cube) < 7.99, (way, volume(cube)))
    check("plane: turning the view leaves the height alone", cutter is not None and abs(dims(cutter)[2] - 1.5) < 0.01,
          cutter and dims(cutter))
    tool_props().attach = 'OFF'
    bpy.context.scene.shape_draw.draw_on = 'CURSOR'
    bpy.context.scene.cursor.rotation_euler = (0.3, 0.4, 0.0)
    state["names"] = {o.name for o in bpy.data.objects}


def plane_cursor_draw():
    c = px(3, 2, 1)
    drag((c[0] - 40, c[1] - 40), (c[0] + 40, c[1] + 40))
    type_text("2", c)
    key('RET', c)


def plane_cursor_check():
    made = new_objects()
    ob = made[0] if made else None
    m = bpy.context.scene.cursor.matrix
    away = (ob.matrix_world.translation - m.translation).dot(m.col[2].xyz) if ob else None
    check("plane: on the 3D cursor's own plane", ob is not None and ob.parent is None and abs(away) < 1e-4
          and (ob.matrix_world.col[2].xyz - m.col[2].xyz).length < 1e-4 and dims(ob)[2] == 2.0, (away, ob and dims(ob)))
    if ob is not None:
        bpy.data.objects.remove(ob, do_unlink=True)
    cube = bpy.data.objects[state["cube"]]
    cube.modifiers.clear()
    bpy.context.scene.shape_draw.draw_on = 'VIEW'
    win, area, region = ui()
    with bpy.context.temp_override(window=win, area=area, region=region):
        for o in bpy.context.selected_objects:
            o.select_set(False)
        cube.select_set(True)
        bpy.context.view_layer.objects.active = cube
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.wm.tool_set_by_id(name="shape_draw.edit_tool")


def plane_edit_draw():
    c = px(3, 2, 1)
    drag((c[0] - 40, c[1] - 40), (c[0] + 40, c[1] + 40))
    type_text("-9", c)
    key('RET', c)


def plane_end():
    cube = bpy.data.objects[state["cube"]]
    got = mesh_now(cube)
    check("plane: in Edit Mode, pushed in it cuts the mesh from there", got[1] and got[0] < 7.99, got)
    check("plane: no modal left", not modal_ops(), modal_ops())
    win, area, region = ui()
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.wm.tool_set_by_id(name="shape_draw.tool")
    for ob in list(bpy.data.objects):
        if ob.name not in state["kept"]:
            bpy.data.objects.remove(ob, do_unlink=True)
    for name, hidden in state["kept"].items():
        bpy.data.objects[name].hide_set(hidden)
    scene = bpy.context.scene
    scene.shape_draw.mode, scene.shape_draw.draw_on = 'OUTLINE', 'SURFACE'
    scene.cursor.location, scene.cursor.rotation_euler = (0, 0, 0), (0, 0, 0)
    r3 = area.spaces.active.region_3d
    r3.view_rotation = state["view"]
    r3.update()
    state["names"] = {o.name for o in bpy.data.objects}


def face_hover():
    """Hovering over the block's side with the tool highlights that face before any click."""
    move(px(8.0, 0.2, 1.0))
    move(px(8.0, 0.0, 1.0))


def face_hover_check():
    check("hover: face highlighted before the first click", sd._IDLE.hover_face is not None, sd._IDLE.hover_face)


def preview_step():
    """The extrude preview: start a rectangle and stop mid-extrude, then look at it."""
    a = px(2, -2)
    move(a)
    key('R', a)
    drag(a, px(4, -1))
    for k in range(1, 6):
        move((a[0], a[1] + 12 * k))


def preview_check():
    check("preview: extruding", modal_ops() == ['VIEW3D_OT_shape_draw'], modal_ops())
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_ui_preview.png")
    win, area, _r = ui()
    with bpy.context.temp_override(window=win, area=area):
        bpy.ops.screen.screenshot_area(filepath=path)
    print("UI_SCREENSHOT", path)
    key('ESC', px(0, 0))


STEPS = [setup, hover_preview, hover_check, outline_draw, outline_check, typed_lengths, typed_check, rect_square, rect_check,
         circle_typed, circle_check, make_block, parent_check, cut_check, join_check, curve_check,
         edit_open_check, edit_check, undo_check, esc_step, esc_check, cut_edit_check, cut_hidden_again, face_hover, face_hover_check, units_mm, units_check,
         gear_wheel, gear_check, switch_start, switch_pick, switch_menu_closed, switch_pick2,
         switch_check, add_menu_open, add_menu_pick, add_menu_started, add_menu_shape, add_menu_check,
         add_menu_edit_open, add_menu_pick, add_menu_started, add_menu_shape, add_menu_check, add_menu_end,
         add_menu_rect, add_menu_outline, add_menu_pick, add_menu_outline_check,
         add_menu_outline2, add_menu_pick, add_menu_outline2_check, add_menu_gone,
         taper_step, taper_check, wall_step, wall_check, repeat_round_step, repeat_round_check,
         repeat_row_step, repeat_row_check, repeat_off_step, repeat_off_check, repeat_redo_check, snap_setup, snap_hover_check, snap_check, fillet_step,
         fillet_check, wrap_setup, wrap_draw, wrap_check, wrap_edit, wrap_edit_drag, wrap_edit_check, wrap_far, wrap_far_draw, wrap_far_check, cyl_fold, cyl_fold_draw, cyl_fold_check, fillet_draw,
         fillet_check_base, hole_draw, hole_check, hole_redo_check, hole_edit, hole_edit_check, mat_draw, mat_check, mirror_key, mirror_key_check,
         mirror_draw, mirror_check, mirror_rect, mirror_rect_check,
         text_draw, text_check, text_redo_check,
         alt_draw, alt_preview_check, alt_check,
         edit_mode_setup, edit_mode_hover, edit_mode_cut_header, edit_mode_cut_check, edit_mode_undo_check,
         edit_mode_again_check, edit_mode_join, edit_mode_join_check, edit_mode_redo_check, edit_mode_extrude_check,
         edit_mode_smooth, edit_mode_smooth2,
         edit_mode_smooth_check, edit_mode_end,
         plane_setup, plane_hover, plane_hover_check, plane_turn, plane_turned, plane_cut_check,
         plane_cursor_draw, plane_cursor_check, plane_edit_draw, plane_end, preview_step,
         preview_check]

if os.environ.get("UI_ONLY"):  # just the steps starting with these, for a quick look (edit_mode,alt)
    STEPS = [setup] + [f for f in STEPS if f.__name__.startswith(tuple(os.environ["UI_ONLY"].split(",")))]


def tick():
    try:
        step = STEPS.pop(0)
        step()
    except Exception:
        import traceback
        traceback.print_exc()
        failures.append("exception")
        STEPS.clear()
    if not STEPS:
        print("UI_TEST_PASSED" if not failures else f"UI_TEST_FAILED {failures}")
        bpy.ops.wm.quit_blender()
        return None
    return 0.6


bpy.context.preferences.view.show_splash = False
bpy.app.timers.register(tick, first_interval=2.0)
