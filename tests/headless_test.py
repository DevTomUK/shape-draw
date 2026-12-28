"""Headless Blender test: registers the add-on and builds shapes via execute().
Run: blender --background --factory-startup --python tests/headless_test.py"""
import math, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bpy
import bmesh
from mathutils import Matrix, Vector
import shape_draw as sd
sd.register()
print("REGISTER_OK")

def run(points, height, output='MESH', bevel=0.0, normal=(0, 0, 1), free_only=False, attach='OFF', target='', origin=(0, 0, 0), taper=1.0, symmetric=False, wrap=True, fillet=0.0, method='WALK', rings=(), surface_material='', text=None, wall=0.0, floor=0.0, repeat=None, edit='AUTO', anchor=None, plane=None):
    op_cls = sd.VIEW3D_OT_shape_draw
    win = bpy.context.window_manager.windows[0] if bpy.context.window_manager.windows else None
    # Call execute() through a fake self: background mode has no 3D view to invoke in.
    class Fake:
        pass
    f = Fake()
    f.points = [type("P", (), p) for p in points]
    for p in f.points:
        p.co, p.h_in, p.h_out = p.co, p.h_in, p.h_out
    f.rings = [type("R", (), {"points": [type("P", (), p) for p in ring]}) for ring in rings]
    f.plane_origin, f.plane_normal = origin, normal
    f.plane_xaxis = (0, 1, 0) if abs(normal[0]) > 0.99 else (1, 0, 0)  # never along the normal
    f.free_plane = plane is not None  # Draw On set to a plane of its own: (origin, normal, x axis)
    if plane is not None:
        f.plane_origin, f.plane_normal, f.plane_xaxis = plane
    f.height, f.output, f.bevel, f.bevel_segments, f.resolution = height, output, bevel, 2, 12
    f.bevel_free_only = free_only
    f.attach, f.target, f.edit_attach = attach, target, edit
    f._into_mesh = lambda *a: op_cls._into_mesh(f, *a)
    f.taper, f.symmetric = taper, symmetric
    f.wrap, f.wrap_detail, f.fillet, f.fillet_segments = wrap, 32, fillet, 4
    f.wrap_method = method
    f.has_wrap_anchor, f.wrap_anchor = anchor is not None, anchor or (0, 0)  # the first click
    f.use_wall, f.wall, f.floor = wall > 0, wall, floor
    rp = dict(mode='OFF', count=1, offset=(0, 0), rows=1, row_spacing=0.0, stagger=False, centre=(0, 0),
              angle=math.tau, start=0, end=0)
    rp.update(repeat or {})
    f.repeat, f.repeat_count, f.repeat_offset, f.repeat_rows = rp["mode"], rp["count"], rp["offset"], rp["rows"]
    f.repeat_row_spacing, f.repeat_stagger, f.repeat_centre = rp["row_spacing"], rp["stagger"], rp["centre"]
    f.repeat_angle, f.repeat_from, f.repeat_to = rp["angle"], rp["start"], rp["end"]
    f._repeat = lambda n: op_cls._repeat(f, n)
    f.use_surface_material, f.surface_material = bool(surface_material), surface_material
    f.is_text = text is not None
    f.text, f.text_font, f.text_box = text if text is not None else ("", "", (0, 0, 0, 0))
    f.report = lambda lvl, msg: print("REPORT", lvl, msg)
    sd._point_dict = lambda p: {"co": p.co, "h_in": p.h_in, "h_out": p.h_out, "smooth": p.smooth}
    res = op_cls.execute(f, bpy.context)
    return res, bpy.context.view_layer.objects.active

c = lambda xy: {"co": xy, "h_in": xy, "h_out": xy, "smooth": False}
square = [c((0, 0)), c((2, 0)), c((2, 1)), c((0, 1))]
res, ob = run(square, 1.5)
me = ob.data
print("SQUARE", res, len(me.vertices), len(me.polygons), tuple(round(v, 3) for v in ob.dimensions), tuple(ob.location))
assert res == {'FINISHED'} and len(me.vertices) == 8 and len(me.polygons) == 6
assert abs(ob.dimensions.z - 1.5) < 1e-5

arch = [c((0, 0)), c((2, 0)), dict(c((1, 1)), h_in=(2, 1), h_out=(0, 1), smooth=True)]
res, ob = run(arch[::-1], 0.5, bevel=0.05)  # clockwise input must still face outwards
me = ob.data
print("ARCH", res, len(me.vertices), len(me.polygons), [m.type for m in ob.modifiers])
bpy.context.view_layer.update()
bm = bmesh.new(); bm.from_mesh(me)
vol = bm.calc_volume(signed=True)
print("ARCH_VOLUME", round(vol, 4))
assert vol > 0

res, ob = run(arch, -0.75, output='CURVE', bevel=0.1)
bpy.context.view_layer.update()
print("CURVE", res, ob.type, tuple(round(v, 3) for v in ob.dimensions), tuple(round(v, 3) for v in ob.location))
assert ob.type == 'CURVE' and abs(ob.dimensions.z - 0.75) < 1e-3

res, ob = run(square, 1.0, normal=(0, -1, 0))
print("WALL", res, tuple(round(v, 3) for v in ob.dimensions), tuple(round(v, 3) for v in ob.location))
res, ob = run(square, 1.0, bevel=0.1, free_only=True)
w = ob.data.attributes["bevel_weight_edge"].data
zs = {}
for e in ob.data.edges:
    z = tuple(round(ob.data.vertices[v].co.z, 3) for v in e.vertices)
    zs.setdefault(z, set()).add(round(w[e.index].value, 3))
print("FREE_ONLY", ob.modifiers[0].limit_method, zs)
assert ob.modifiers[0].limit_method == 'WEIGHT'
assert zs[(0.0, 0.0)] == {0.0} and zs[(1.0, 1.0)] == {1.0}
bpy.context.view_layer.update()
ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
low = [v.co.z for v in ev.vertices if 1e-4 < v.co.z < 0.5]
print("FREE_ONLY_LOW_VERTS", len(low))
assert not low  # walls meet the base square: no chamfer at the bottom
res, ob = run(square, 1.0, bevel=0.1, free_only=False)
bpy.context.view_layer.update()
ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
low = [v.co.z for v in ev.vertices if 1e-4 < v.co.z < 0.5]
print("ALL_EDGES_LOW_VERTS", len(low))
assert low  # the default still bevels the base

def volume(ob):
    bpy.context.view_layer.update()
    me = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
    bm = bmesh.new(); bm.from_mesh(me)
    v = bm.calc_volume(signed=True)
    manifold = all(e.is_manifold for e in bm.edges)
    bm.free()
    return round(v, 4), manifold

def fresh_cube():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 0))  # top face at z=1
    return bpy.context.active_object

inner = [c((-0.5, -0.5)), c((0.5, -0.5)), c((0.5, 0.5)), c((-0.5, 0.5))]

cube = fresh_cube()
res, ob = run(inner, 0.5, attach='PARENT', target=cube.name, origin=(0, 0, 1))
print("PARENT", res, ob.name, ob.parent and ob.parent.name, tuple(round(v, 3) for v in ob.matrix_world.translation))
assert ob.parent == cube and abs(ob.matrix_world.translation.z - 1.0) < 1e-6

cube = fresh_cube()
res, ob = run(inner, 0.5, attach='CUT', target=cube.name, origin=(0, 0, 1))
cutter = bpy.data.objects["Cut"]
print("CUT", res, ob.name, [m.type for m in cube.modifiers], cutter.hide_get(), cutter.parent.name, volume(cube))
assert ob == cube and cube.modifiers[-1].object == cutter and cutter.hide_get()
assert volume(cube) == (7.5, True)

cube = fresh_cube()
res, ob = run(inner, 0.25, attach='CUT', target=cube.name, origin=(0, 0, 1))  # positive drag still cuts in
print("CUT_POS", volume(cube))
assert volume(cube)[0] == 7.75

cube = fresh_cube()
res, ob = run(inner, 0.5, attach='JOIN', target=cube.name, origin=(0, 0, 1), output='CURVE')
print("JOIN", res, ob.name, [o.name for o in bpy.data.objects], len(cube.modifiers), volume(cube))
assert ob == cube and len(bpy.data.objects) == 1 and volume(cube) == (8.5, True)

res, ob = run(inner, 0.5, attach='JOIN', target='', origin=(0, 0, 1))  # drawn on the ground: attach ignored
print("NO_TARGET", res, ob.name, ob.parent)
assert ob.name.startswith("Shape") and ob.parent is None


# Parent onto a moved/rotated object whose matrix is stale (as right after undo).
cube = fresh_cube()
bpy.context.view_layer.update()
cube.location = (3, 1, 0.5); cube.rotation_euler = (0.4, 0, 0.9); cube.scale = (2, 1, 1)
res, ob = run(inner, 0.5, attach='PARENT', target=cube.name, origin=(0, 0, 5))
bpy.context.view_layer.update()
print("PARENT_MOVED", tuple(round(v, 4) for v in ob.matrix_world.translation))
assert (ob.matrix_world.translation - Vector((0, 0, 5))).length < 1e-5

# Edge marks: a plain box has no sharp edges or bevel weights, but still shades flat.
res, ob = run(square, 1.0)
me = ob.data
sharp = me.attributes.get("sharp_edge")
n_sharp = sum(1 for d in sharp.data if d.value) if sharp else 0
flat = all(not p.use_smooth for p in me.polygons)
print("MARKS_BOX", n_sharp, "bevel_weight_edge" in me.attributes, flat)
assert n_sharp == 0 and "bevel_weight_edge" not in me.attributes and flat
cn = me.corner_normals
assert all((cn[li].vector - p.normal).length < 1e-5 for p in me.polygons for li in p.loop_indices)
res, ob = run(arch, 0.5)
me = ob.data
print("MARKS_ARCH smooth faces:", sum(p.use_smooth for p in me.polygons), "of", len(me.polygons))
assert 0 < sum(p.use_smooth for p in me.polygons) < len(me.polygons)


# stored_world_matrix matches Blender's own result for a nested, transformed chain.
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
bpy.ops.mesh.primitive_cube_add(location=(2, -1, 3), rotation=(0.3, 0.2, 1.1), scale=(1.5, 1, 0.5))
a = bpy.context.active_object
bpy.ops.mesh.primitive_cube_add(location=(-4, 2, 1), rotation=(1.0, 0, 0.4), scale=(1, 2, 1))
b = bpy.context.active_object
bpy.context.view_layer.update()
sd.parent_keep_world(bpy.context, b, a, b.matrix_world.copy())
b.location.x += 0.7; b.rotation_euler.z += 0.5
bpy.ops.mesh.primitive_cube_add(location=(1, 1, 1), rotation=(0, 0.6, 0))
c = bpy.context.active_object
bpy.context.view_layer.update()
sd.parent_keep_world(bpy.context, c, b, c.matrix_world.copy())
c.scale = (1.2, 0.8, 1)
bpy.context.view_layer.update()
err = max(abs(x - y) for r1, r2 in zip(sd.stored_world_matrix(c), c.matrix_world) for x, y in zip(r1, r2))
print("STORED_WORLD_ERR", round(err, 8))
assert err < 1e-5

# Cut onto a moved/rotated object: the cutter must overlap it.
cube = fresh_cube()
cube.location = (4, -2, 1); cube.rotation_euler = (0, 0, 0.8)
bpy.context.view_layer.update()
top = cube.matrix_world @ Vector((0, 0, 1))
res, ob = run(inner, 0.5, attach='CUT', target=cube.name, origin=tuple(top))
cutter = bpy.data.objects["Cut"]
bpy.context.view_layer.update()
print("CUT_MOVED cutter at", tuple(round(v, 3) for v in cutter.matrix_world.translation), "volume", volume(cube))
assert (cutter.matrix_world.translation - top).length < 0.01 and volume(cube)[0] == 7.5

sd.unregister()
# Curve Segments only shows for outlines that have a curve
P = type("P", (), {})
def as_props(points):
    out = []
    for d in points:
        p = P(); p.co, p.h_in, p.h_out, p.smooth = d["co"], d["h_in"], d["h_out"], d["smooth"]
        out.append(p)
    return out
has = lambda pts: sd.VIEW3D_OT_shape_draw._has_curves(type("F", (), {"points": as_props(pts)})())
print("HAS_CURVES", has(square), has(arch))
assert not has(square) and has(arch)

# Quick shapes build like any outline
res, ob = run(sd.rect_points((0, 0), (2, 1)), 1.0)
print("QUICK_RECT", res, round(volume(ob)[0], 4))
assert volume(ob) == (2.0, True)
res, ob = run(sd.circle_points((0, 0), 1.0), 1.0)
v = volume(ob)
print("QUICK_CIRCLE", res, v)
assert v[1] and abs(v[0] - math.pi) < 0.02  # 12 segments per quarter: close to pi

# Re-edit: the outline is stored on the object and rebuilds it in place
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
res, ob = run(sd.rect_points((0, 0), (2, 1)), 1.0, bevel=0.05, origin=(0, 0, 0))
d = sd.load_outline(ob)
print("STORED", [q["co"] for q in d["points"]], d["height"], d["output"])
assert [q["co"] for q in d["points"]] == [(-1, -0.5), (1, -0.5), (1, 0.5), (-1, 0.5)] and d["height"] == 1.0
ob.location = (5, 0, 0)  # moved by the user afterwards
bpy.context.view_layer.update()
before_matrix = ob.matrix_world.copy()
mats = len(ob.data.materials)
d["points"][1] = sd.corner_point({"co": (2, -0.5)})   # drag a corner out by 1 (handles move with it)
d["points"][2] = sd.corner_point({"co": (2, 0.5)})
old = sd.rebuild_from_outline(ob, d)
bm = bmesh.new(); bm.from_mesh(ob.data); raw = round(bm.calc_volume(signed=True), 4); bm.free()
print("REBUILT", raw, volume(ob), [(m.type, round(m.width, 3), m.segments, m.limit_method) for m in ob.modifiers], old is not ob.data)
assert raw == 3.0 and volume(ob)[1] and [m.type for m in ob.modifiers] == ['BEVEL']
assert ob.matrix_world == before_matrix and len(ob.data.materials) == mats

# the edit operator's own steps, on a fake self
E = sd.VIEW3D_OT_shape_draw_edit
F = type("FE", (), {k: v for k, v in E.__dict__.items() if callable(v) or isinstance(v, property)})
f = F()
f.ob, f.d = ob, sd.load_outline(ob)
f.outlines, f.ring_i = [[dict(q) for q in f.d["points"]]], 0
f.original_data = ob.data
f.report = lambda lvl, msg: print("REPORT", lvl, msg)
i = f._insert(0, 0.5)                    # click the bottom edge: new corner in the middle
assert len(f.pts) == 5 and f.pts[i]["co"] == (0.0, -0.5)
f._toggle_smooth(i)                      # turn it into a curve point
assert f.pts[i]["smooth"]
f.pts[i] = dict(f.pts[i], co=(0.0, -1.0), h_in=(-0.6, -1.0), h_out=(0.6, -1.0))  # pull it down
f._set_height(2.0)
f._rebuild()
v = volume(ob)
print("EDITED", len(f.pts), v)
assert v[1] and v[0] > 2 * 2.0  # taller, and the bulge adds area
assert f._delete(i) and len(f.pts) == 4
f.pts = f.pts[:2]
assert not f._delete(0)                  # can't go below a closable outline

# in Edit Outline, a handle moved on its own (Alt) makes a corner of it, and stays on its own
def edit_handle(q, kind, xy, alt):
    f.pts = [dict(q), *f.pts[1:]]
    f.drag, f.stage, f._mouse_xy = (kind, 0, None, dict(q)), 'EDIT', lambda c, e, snap=True: xy
    area = type("A", (), {"tag_redraw": lambda s: None})()
    f._modal(type("C", (), {"area": area})(),
             type("E", (), {"type": 'MOUSEMOVE', "value": 'NOTHING', "alt": alt, "ctrl": False, "shift": False})())
    return f.pts[0]


f.outlines = [[dict(q) for q in sd.circle_points((0, 0), 1)]]
q = f.pts[0]
moved = edit_handle(q, 'OUT', (1.5, 1), False)
assert moved["smooth"] and moved["h_in"] == (0.5, -1)
moved = edit_handle(q, 'OUT', (1.5, 1), True)
assert not moved["smooth"] and moved["h_in"] == q["h_in"] and moved["h_out"] == (1.5, 1)
moved = edit_handle(moved, 'IN', (0.7, -0.7), False)
assert not moved["smooth"] and moved["h_in"] == (0.7, -0.7) and moved["h_out"] == (1.5, 1)

# drawing: clicks, drags and Alt, without a view to point at
D = sd.VIEW3D_OT_shape_draw
FD = type("FD", (), {k: v for k, v in D.__dict__.items() if callable(v) or isinstance(v, (property, staticmethod))})


def pen(*steps):
    """Plays (what, xy, alt) steps in outline mode, 100 px to a unit. Returns the operator."""
    g = FD()
    g.pts, g.rings_done, g.stage, g.mode, g.plane, g.lmb_down = [], [], 'DRAW', 'OUTLINE', (0, 0, 0), False
    g.mirror_at, g.wrapper, g.smap, g.closing, g.len_typed, g.hover, g.ended = None, None, None, False, "", None, False
    at = lambda e: (e.mouse_region_x / 100, e.mouse_region_y / 100)
    g._hover_point = lambda c, e: (at(e), g.plane)
    g._mouse_local = lambda c, m, e: at(e)
    g._half = lambda c, p: None
    g._near_first = lambda c, m: len(g.pts) > 2 and sd._same(g.pts[0]["co"], (m[0] / 100, m[1] / 100))
    g._start_extrude = lambda c, e, mirror=True: setattr(g, "ended", True)
    g._settings = lambda c: type("S", (), {"mode": 'OUTLINE', "mirror": 'OFF'})()
    ctx = type("C", (), {"area": type("A", (), {"tag_redraw": lambda s: None})()})()

    def send(t, v, xy, alt):
        g._modal(ctx, type("E", (), {"type": t, "value": v, "alt": alt, "ctrl": False, "shift": False,
                                     "mouse_region_x": xy[0] * 100, "mouse_region_y": xy[1] * 100})())
    for what, xy, alt in steps:
        if what in {'CLICK', 'DOWN'}:
            send('MOUSEMOVE', 'NOTHING', xy, alt)
            send('LEFTMOUSE', 'PRESS', xy, alt)
        elif what == 'MOVE':
            send('MOUSEMOVE', 'NOTHING', xy, alt)
        if what in {'CLICK', 'UP'}:
            send('LEFTMOUSE', 'RELEASE', xy, alt)
        elif what not in {'DOWN', 'MOVE'}:  # a key: alt says if it's going down
            send(what, 'PRESS' if alt else 'RELEASE', xy, not alt)  # (the wrong way round, to be sure it's not used)
    return g


handles = lambda q: (q["h_in"], q["h_out"], q["smooth"])
start = (('CLICK', (0, 0), False), ('DOWN', (2, 0), False), ('MOVE', (3, 0), False))
# as asked for: click, drag a curve, hold Alt and click: straight on from there
g = pen(*start, ('UP', (3, 0), False), ('CLICK', (2, 3), True))
assert len(g.pts) == 3 and handles(g.pts[1]) == ((1, 0), (2, 0), False), g.pts
g._undo_point()
assert handles(g.pts[-1]) == ((1, 0), (3, 0), True)  # and Backspace puts the curve back
# held while still dragging, and let go again
g = pen(*start, ('LEFT_ALT', (3, 0), True))
assert handles(g.pts[1]) == ((1, 0), (2, 0), False)
g = pen(*start, ('LEFT_ALT', (3, 0), True), ('LEFT_ALT', (3, 0), False), ('UP', (3, 0), False), ('CLICK', (2, 3), False))
assert handles(g.pts[1]) == ((1, 0), (3, 0), True)
# the preview shows it before the click
g = pen(*start, ('UP', (3, 0), False), ('MOVE', (2, 3), True))
assert g.sharp and handles(g._preview_points()[1]) == ((1, 0), (2, 0), False) and g.pts[1]["smooth"]
g = pen(*start, ('UP', (3, 0), False), ('MOVE', (2, 3), True), ('LEFT_ALT', (2, 3), False))
assert not g.sharp and g._preview_points()[1]["smooth"]
# dragging the last point again with Alt: its next edge gets a curve of its own
g = pen(*start, ('UP', (3, 0), False), ('DOWN', (2, 0), True), ('MOVE', (2, 1), True), ('UP', (2, 1), True))
assert len(g.pts) == 2 and handles(g.pts[1]) == ((1, 0), (2, 1), False), g.pts
# closing with it held, on the first point or with Enter
for last in (('CLICK', (0, 0), True), ('RET', (0, 0), True)):
    g = pen(('CLICK', (0, 0), False), ('CLICK', (2, 0), False), ('DOWN', (2, 2), False), ('MOVE', (1, 2), False),
            ('UP', (1, 2), False), last)
    assert g.ended and len(g.pts) == 3 and handles(g.pts[2])[1] == ((2, 2) if last[0] == 'CLICK' else (1, 2)), g.pts
# and it builds: a corner on that edge, not a smooth wall
res, bent = run([{k: q[k] for k in ("co", "h_in", "h_out", "smooth")} for q in pen(
    ('CLICK', (0, 0), False), ('CLICK', (2, 0), False), ('DOWN', (2, 2), False), ('MOVE', (1, 2), False),
    ('UP', (1, 2), False), ('CLICK', (0, 2), True)).pts], 0.5)
assert volume(bent)[1] and abs(volume(bent)[0] - 2) < 0.6 and [q["smooth"] for q in sd.load_outline(bent)["points"]] == [False] * 4
bpy.data.objects.remove(bent)

# a cut's outline is reachable from the object it cuts, and stays a cut
cube = fresh_cube()
res, ob = run(inner, 0.5, attach='CUT', target=cube.name, origin=(0, 0, 1))
owner = sd.outline_owner(cube)
dc = sd.load_outline(owner)
print("CUT_OWNER", owner.name, dc["cut"], round(dc["height"], 4))
assert owner.name.startswith("Cut") and dc["cut"] and dc["height"] < 0

# a curve shape stores its base below the object's middle
res, ob = run(arch, 0.8, output='CURVE')
dcv = sd.load_outline(ob)
print("CURVE_STORED", dcv["output"], dcv["base_z"])
assert dcv["output"] == 'CURVE' and abs(dcv["base_z"] + 0.4) < 1e-9

# Typed numbers are read in the scene's display unit
us = bpy.context.scene.unit_settings
def parsed(system, unit, scale, text):
    us.system, us.length_unit, us.scale_length = system, unit, scale
    return round(sd.parse_length(bpy.context, text), 6)
cases = {
    ("METRIC", 'METERS', 1.0, "1.5"): 1.5,
    ("METRIC", 'MILLIMETERS', 0.001, "1"): 1.0,        # the reviewer's setup: 1 means 1 mm = 1 unit
    ("METRIC", 'MILLIMETERS', 1.0, "1"): 0.001,
    ("METRIC", 'CENTIMETERS', 1.0, "25"): 0.25,
    ("METRIC", 'ADAPTIVE', 1.0, "2"): 2.0,
    ("IMPERIAL", 'INCHES', 1.0, "12"): 0.3048,
    ("NONE", 'ADAPTIVE', 1.0, "3"): 3.0,
    ("METRIC", 'MILLIMETERS', 0.001, "-2"): -2.0,
}
for (system, unit, scale, text), want in cases.items():
    got = parsed(system, unit, scale, text)
    print("UNITS", system, unit, scale, text, got)
    assert abs(got - want) < 1e-4, (system, unit, scale, text, got, want)
us.system, us.length_unit, us.scale_length = 'METRIC', 'MILLIMETERS', 0.001
assert sd.typed_label(bpy.context, "1") == "1 mm_"
us.system, us.length_unit, us.scale_length = 'METRIC', 'ADAPTIVE', 1.0
assert sd.parse_length(bpy.context, "x") is None

# 0.3: taper and both ways
def manifold(ob):
    bm = bmesh.new(); bm.from_mesh(ob.data)
    ok = all(e.is_manifold for e in bm.edges)
    bm.free()
    return ok
sq2 = sd.rect_points((0, 0), (2, 2))
res, ob = run(sq2, 3.0, taper=0.0)                       # a pyramid
v = volume(ob)
print("PYRAMID", len(ob.data.vertices), len(ob.data.polygons), v)
assert len(ob.data.vertices) == 5 and len(ob.data.polygons) == 5 and manifold(ob)
assert v[1] and abs(v[0] - 4 * 3 / 3) < 1e-4
res, ob = run(sq2, 2.0, taper=0.5)                       # a frustum
v = volume(ob)
assert v[1] and manifold(ob) and abs(v[0] - 2 / 3 * (4 + 1 + 2)) < 1e-4, v
res, ob = run(sq2, -2.0, taper=0.5)                      # pulled down: still faces outwards
assert volume(ob)[1] and abs(volume(ob)[0] - 2 / 3 * 7) < 1e-4
res, ob = run(sq2, 1.0, symmetric=True)                  # both ways: twice as tall, centred on the drawing
bpy.context.view_layer.update()
zs = [(ob.matrix_world @ vt.co).z for vt in ob.data.vertices]
print("BOTH_WAYS", round(min(zs), 4), round(max(zs), 4), volume(ob))
assert abs(min(zs) + 1) < 1e-6 and abs(max(zs) - 1) < 1e-6 and abs(volume(ob)[0] - 8) < 1e-4
res, ob = run(sq2, 1.0, symmetric=True, taper=0.0)       # a diamond (bipyramid)
assert len(ob.data.vertices) == 6 and manifold(ob) and abs(volume(ob)[0] - 2 * 4 / 3) < 1e-4
res, ob = run(sd.circle_points((0, 0), 1.0), 2.0, taper=0.0)  # a cone, smooth sides
v = volume(ob)
print("CONE", v, sum(p.use_smooth for p in ob.data.polygons))
assert v[1] and manifold(ob) and abs(v[0] - math.pi * 2 / 3) < 0.02
res, ob = run(sq2, 1.0, symmetric=True, taper=0.5, bevel=0.1, free_only=True)
assert manifold(ob) and ob.data.attributes.get("bevel_weight_edge") is not None
res, ob = run(arch, 0.6, output='CURVE', symmetric=True)
bpy.context.view_layer.update()
dcs = sd.load_outline(ob)
print("CURVE_BOTH", tuple(round(x, 3) for x in ob.dimensions), dcs["base_z"], dcs["symmetric"])
assert abs(ob.dimensions.z - 1.2) < 1e-3 and dcs["base_z"] == 0.0 and dcs["symmetric"]
# the taper and both-ways settings are stored and survive a rebuild
res, ob = run(sq2, 2.0, taper=0.5)
dt = sd.load_outline(ob)
assert dt["taper"] == 0.5 and not dt["symmetric"]
sd.rebuild_from_outline(ob, dt)
assert abs(volume(ob)[0] - 2 / 3 * 7) < 1e-4
# a 0.2 outline (no taper / symmetric keys) still loads
legacy = dict(ob["shape_draw"].to_dict()); legacy.pop("taper"); legacy.pop("symmetric")
ob["shape_draw"] = legacy
assert sd.load_outline(ob)["taper"] == 1.0 and sd.load_outline(ob)["symmetric"] is False
# a cut ignores both ways
cube = fresh_cube()
res, ob = run(inner, 0.5, attach='CUT', target=cube.name, origin=(0, 0, 1), symmetric=True, taper=0.5)
assert not sd.load_outline(sd.outline_owner(cube))["symmetric"]

# every library shape builds a clean solid
import types
opts = types.SimpleNamespace(sides=6, star_points=5, teeth=12, petals=6, star_inner=0.5, tooth_depth=0.18,
                             petal_depth=0.35, thickness=0.33, slant=0.25, top_width=0.5, arrow_shaft=0.4,
                             corner_radius=0.25)
for mode, (_name, icon, family, _count, _amount, _tip) in sd.SHAPES.items():
    more = []
    if mode == 'TEXT':
        pts, *more = sd.text_in_box("Ag", None, (0, 0), (2, 1.5))
    elif family == 'BOX':
        pts = sd.box_shape(mode, (0, 0), (2, 1.5), opts)
    elif family == 'RADIAL':
        pts = sd.radial_shape(mode, (0, 0), 1.0, 0.3, opts)
    elif family == 'ARROW':
        pts = sd.arrow_points((0, 0), (2, 0.5), opts.arrow_shaft)
    else:
        continue
    res, ob = run(pts, 0.5, rings=more)
    v = volume(ob)
    print("LIBRARY", mode, res, len(ob.data.vertices), v)
    assert res == {'FINISHED'} and v[1] and v[0] > 0 and manifold(ob), mode
    assert mode == 'OUTLINE' or icon in bpy.types.UILayout.bl_rna.functions["prop"].parameters["icon"].enum_items, icon

# Edit Outline: F rounds a corner, all of them with nothing under the mouse
res, ob = run(sd.rect_points((0, 0), (2, 2)), 1.0)
f = F()
f.ob, f.d = ob, sd.load_outline(ob)
f.outlines, f.ring_i = [[dict(q) for q in f.d["points"]]], 0
f.original_data = ob.data
f.report = lambda lvl, msg: print("REPORT", lvl, msg)
f.hover = ('POINT', 0)
assert f._fillet_targets() == [{0}]
f.hover = None
assert f._fillet_targets() == [{0, 1, 2, 3}]
f.pts = sd.fillet_points(f.pts, 0.5)
f._set_symmetric(True)
f.d["taper"] = 0.5
f._rebuild()
print("EDIT_ROUNDED", len(f.pts), volume(ob))
assert len(f.pts) == 8 and manifold(ob)

# 0.3: base fillet
res, ob = run(sq2, 1.0)
plain = volume(ob)[0]
res, ob = run(sq2, 1.0, fillet=0.25)
v = volume(ob)
print("FILLET", len(ob.data.vertices), v, plain)
assert v[1] and manifold(ob) and v[0] > plain
assert abs(v[0] - (plain + 4 * 2 * 0.25 * 0.25 * (1 - math.pi / 4))) < 0.02  # skirt round the 4 sides
bpy.context.view_layer.update()
xs = [(ob.matrix_world @ vt.co).x for vt in ob.data.vertices]
assert abs(min(xs) - (-0.25)) < 1e-6  # the foot reaches out by the fillet radius
res, ob = run(sd.circle_points((0, 0), 1.0), 1.0, fillet=0.2, taper=0.5)
assert volume(ob)[1] and manifold(ob)
dfl = sd.load_outline(ob)
assert dfl["fillet"] == 0.2 and dfl["fillet_segments"] == 4

# 0.3: wrapping onto a curved surface
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
bpy.ops.mesh.primitive_uv_sphere_add(radius=2.0, segments=64, ring_count=32, location=(0, 0, 0))
ball = bpy.context.active_object
ball.name = "Ball"
for p in ball.data.polygons:
    p.use_smooth = True
bpy.context.view_layer.update()
def radii(ob):
    bpy.context.view_layer.update()
    return [(ob.matrix_world @ v.co).length for v in ob.data.vertices]
star = sd.star_points((0, 0), 1.0, math.pi / 2, 5, 0.5)
res, ob = run(star, 0.3, target="Ball", origin=(0, 0, 2.0))
r = radii(ob)
dw = sd.load_outline(ob)
print("WRAP", len(ob.data.vertices), round(min(r), 4), round(max(r), 4), dw["wrap_target"])
assert dw["wrap_target"] == "Ball" and len(ob.data.vertices) > 40 and manifold(ob)
assert abs(min(r) - 2.0) < 0.01 and abs(max(r) - 2.3) < 0.01  # base on the ball, top 0.3 above it
assert volume(ob)[1]
res, ob = run(star, 0.3, target="Ball", origin=(0, 0, 2.0), wrap=False)
assert sd.load_outline(ob)["wrap_target"] == "" and min(radii(ob)) > 2.0 - 1e-6 and max(radii(ob)) > 2.31  # flat
res, ob = run(sd.rect_points((-1, -1), (1, 1)), 0.25, target="Ball", origin=(0, 0, 2.0), fillet=0.1)
assert manifold(ob) and volume(ob)[1] and abs(min(radii(ob)) - (2.0 - 0.025)) < 0.01  # foot sunk r/4
# a flat face doesn't get the extra points
bpy.ops.mesh.primitive_cube_add(size=2, location=(10, 0, 0))
cube = bpy.context.active_object
res, ob = run(inner, 0.5, target=cube.name, origin=(10, 0, 1))
print("FLAT_FACE", len(ob.data.vertices), sd.load_outline(ob)["wrap_target"])
assert len(ob.data.vertices) == 8 and sd.load_outline(ob)["wrap_target"] == ""
# a cut into the ball, wrapped: the cutter starts just outside and the ball loses volume
bv = volume(ball)[0]
res, ob = run(sd.circle_points((0, 0), 0.6), 0.4, attach='CUT', target="Ball", origin=(0, 0, 2.0))
cutter = sd.outline_owner(ball)
rc = radii(cutter)
print("WRAP_CUT", round(min(rc), 4), round(max(rc), 4), bv, volume(ball))
assert max(rc) > 2.0 and min(rc) < 1.7 and volume(ball)[0] < bv - 0.1
# re-editing a wrapped cut wraps onto the ball, not into its own hole
dc = sd.load_outline(cutter)
old = sd.rebuild_from_outline(cutter, dc)
rc2 = radii(cutter)
print("WRAP_CUT_REBUILT", round(min(rc2), 4), round(max(rc2), 4))
assert abs(max(rc2) - max(rc)) < 1e-3 and abs(min(rc2) - min(rc)) < 1e-3

# wrapping walks over the surface: a big shape wraps right round the ball, past its equator
for o in [o for o in bpy.data.objects if o.name != "Ball"]:
    bpy.data.objects.remove(o, do_unlink=True)
for m in list(ball.modifiers):
    ball.modifiers.remove(m)
bpy.context.view_layer.update()
res, ob = run(sd.circle_points((0, 0), 3.5), 0.2, target="Ball", origin=(0, 0, 2.0))
bpy.context.view_layer.update()
r = radii(ob)
zs = [(ob.matrix_world @ v.co).z for v, rv in zip(ob.data.vertices, r) if rv < 2.05]  # the base
print("WRAP_ROUND", round(min(zs), 3), round(min(r), 3), round(max(r), 3))
assert abs(min(zs) - 2.0 * math.cos(3.5 / 2.0)) < 0.03  # the rim is 3.5 along the surface: below the equator
assert min(r) > 1.98 and max(r) < 2.21 and manifold(ob)
# the walk keeps distances along the surface, and coords() finds its way back
wrap = sd.make_wrap(ball)
smap = sd.SurfaceMap(wrap, Vector((0, 0, 2.0)), Vector((0, 0, 1)), Vector((1, 0, 0)))
assert smap.ok and not smap.flat([(0.5, 0.0)])
for du, dv in ((1.0, 0.0), (0.0, -2.5), (2.0, 1.5)):
    pnt, nrm = smap.point(du, dv)
    ang = math.acos(max(-1, min(1, pnt.z / pnt.length)))
    assert abs(ang * 2.0 - math.hypot(du, dv)) < 0.02, (du, dv, ang * 2)
    back = smap.coords(pnt)
    assert math.hypot(back[0] - du, back[1] - dv) < 1e-3, (du, dv, back)
# a shape on one flat face stays a light, flat mesh
bpy.ops.mesh.primitive_cube_add(size=2, location=(10, 0, 0))
cube = bpy.context.active_object
res, ob = run(sd.rect_points((-0.5, -0.5), (0.5, 0.5)), 0.3, target=cube.name, origin=(10, 0, 1))
assert len(ob.data.vertices) == 8 and sd.load_outline(ob)["wrap_target"] == ""
# ...but one hanging over the cube's edges folds down its sides, heights out from each face
res, ob = run(sd.rect_points((-1.5, -0.5), (1.5, 0.5)), 0.3, target=cube.name, origin=(10, 0, 1))
bpy.context.view_layer.update()
co = [ob.matrix_world @ v.co for v in ob.data.vertices]
print("CUBE_FOLD", len(co), round(min(v.x for v in co), 3), round(max(v.x for v in co), 3), round(min(v.z for v in co), 3))
assert sd.load_outline(ob)["wrap_target"] == cube.name
assert abs(min(v.x for v in co) - 8.7) < 0.02 and abs(max(v.x for v in co) - 11.3) < 0.02  # 0.3 out from the sides
assert abs(min(v.z for v in co) - 0.5) < 0.03  # folded 0.5 down each side
# from a cylinder's flat top over its rim and down its round side
bpy.ops.mesh.primitive_cylinder_add(radius=1.0, depth=2.0, vertices=64, location=(20, 0, 0))
cyl = bpy.context.active_object
res, ob = run(sd.rect_points((-0.3, -0.3), (0.3, 1.5)), 0.1, target=cyl.name, origin=(20, 0, 1))
bpy.context.view_layer.update()
base = [ob.matrix_world @ v.co for v in ob.data.vertices]
side = [v for v in base if v.z < 0.99]
print("CYL_FOLD", len(side), side and round(min(v.z for v in side), 3))
assert side and abs(min(v.z for v in side) - 0.5) < 0.05  # 0.5 past the rim (1.0) down the side
assert all(math.hypot(v.x - 20, v.y) < 1.13 for v in base)
# off a plane's open border a shape carries on flat (nothing to fold onto)
bpy.ops.mesh.primitive_plane_add(size=2, location=(30, 0, 0))
plane = bpy.context.active_object
res, ob = run(sd.rect_points((-1.5, -0.5), (1.5, 0.5)), 0.2, target=plane.name, origin=(30, 0, 0))
assert len(ob.data.vertices) == 8 and sd.load_outline(ob)["wrap_target"] == ""
# Project: straight down, like before
res, ob = run(sd.star_points((0, 0), 0.6, math.pi / 2, 5, 0.5), 0.2, target="Ball", origin=(0, 0, 2.0),
              method='PROJECT')
dp = sd.load_outline(ob)
r = radii(ob)
assert dp["wrap_method"] == 'PROJECT' and abs(min(r) - 2.0) < 0.02 and abs(max(r) - 2.2) < 0.02

# 0.3.1: the surface is remembered between redo-panel rebuilds, and re-read when it changes
bpy.ops.mesh.primitive_uv_sphere_add(radius=1.0, location=(40, 0, 0))
orb = bpy.context.active_object
w1 = sd.make_wrap(orb)
assert sd.make_wrap(orb) is w1                      # same surface: kept
orb.location.x += 1.0
bpy.context.view_layer.update()
w2 = sd.make_wrap(orb)
assert w2 is not w1                                 # moved: read again
orb.data.vertices[0].co.z += 0.1
orb.data.update()
bpy.context.view_layer.update()
assert sd.make_wrap(orb) is not w2                  # edited: read again
m1 = sd.surface_map(w2, Vector((41, 0, 1)), Vector((0, 0, 1)), Vector((1, 0, 0)))
assert sd.surface_map(w2, Vector((41, 0, 1)), Vector((0, 0, 1)), Vector((1, 0, 0))) is m1

# 0.3.2: a walk keeps to the piece it started on (an eye in its socket isn't jumped onto)
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
bpy.ops.mesh.primitive_uv_sphere_add(radius=1.0, location=(0, 0, 0))
head = bpy.context.active_object
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.3, location=(0.75, 0, 0.75))  # an "eye" half sunk in
eye = bpy.context.active_object
with bpy.context.temp_override(active_object=head, selected_editable_objects=[head, eye]):
    bpy.ops.object.join()
bpy.context.view_layer.update()
hw = sd.make_wrap(head)
assert hw.islands is not None and len(set(hw.islands.tolist())) == 2
hm = sd.SurfaceMap(hw, Vector((0, 0, 1.0)), Vector((0, 0, 1)), Vector((1, 0, 0)))
for du in (0.6, 0.8, 1.0, 1.2):
    pt, _n = hm.point(du, 0.0)
    assert abs(pt.length - 1.0) < 0.02, ("left the head for the eye", du, pt)  # always on the head
res, ob = run(sd.star_points((0, 0), 0.9, math.pi / 2, 5, 0.5), 0.05, target=head.name, origin=(0, 0, 1.0))
assert manifold(ob)

# 0.3.2: a wrapped shape follows its object through a rename
res, ob = run(sd.star_points((0, 0), 0.4, math.pi / 2, 5, 0.5), 0.05, target=head.name, origin=(0, 0, 1.0))
assert sd.load_outline(ob)["wrap_target"] == head.name
head.name = "RenamedHead"
dl = sd.load_outline(ob)
assert dl["wrap_target"] == "RenamedHead"
sd.rebuild_from_outline(ob, dl)
bpy.context.view_layer.update()
assert all(abs((ob.matrix_world @ v.co).length - 1.0) < 0.07 for v in ob.data.vertices)  # still wrapped

# 0.3.2: Text and Curve objects' surfaces are remembered between rebuilds too
bpy.ops.object.text_add(location=(50, 0, 0))
txt = bpy.context.active_object
txt.data.extrude = 0.1
bpy.context.view_layer.update()
tw = sd.make_wrap(txt)
assert tw.tree is not None and sd.make_wrap(txt) is tw
txt.data.body = "Hi"
bpy.context.view_layer.update()
assert sd.make_wrap(txt) is not tw  # changed text: read again

# 0.3.2: cuts and joins use the Manifold solver on closed objects (Blender 4.5+), Exact otherwise
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
bpy.ops.mesh.primitive_uv_sphere_add(radius=2.0, segments=64, ring_count=32)
ball2 = bpy.context.active_object
for org, nrm in (((0, 0, 2.0), (0, 0, 1)), ((0, 0, -2.0), (0, 0, -1)), ((2.0, 0, 0), (1, 0, 0))):
    run(sd.circle_points((0, 0), 0.6), 0.4, attach='CUT', target=ball2.name, origin=org, normal=nrm)
has_manifold = 'MANIFOLD' in {i.identifier for i in ball2.modifiers[0].bl_rna.properties['solver'].enum_items}
print("SOLVERS", [m.solver for m in ball2.modifiers], "manifold available:", has_manifold)
assert all(m.solver == ('MANIFOLD' if has_manifold else 'EXACT') for m in ball2.modifiers)
v3 = volume(ball2)
bpy.context.view_layer.update()
_me = ball2.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
_bm = bmesh.new(); _bm.from_mesh(_me)
stray = sum(1 for e in _bm.edges if not e.is_manifold)
_bm.free()
print("THREE_CUTS", v3, "stray edges", stray)
assert v3[0] < 4 / 3 * math.pi * 8 - 0.5  # three holes cut
if has_manifold:
    assert stray == 0  # Manifold: clean
else:
    assert stray <= 10  # Exact (Blender before 4.5) can leave a few stray edges with several cuts
bpy.ops.mesh.primitive_monkey_add(location=(10, 0, 0))
monkey = bpy.context.active_object
assert not sd.is_closed(monkey, bpy.context.evaluated_depsgraph_get())
run(sd.circle_points((0, 0), 0.2), 0.1, attach='CUT', target=monkey.name, origin=(10, -0.85, 0.2), normal=(0, -1, 0))
assert monkey.modifiers[-1].solver == 'EXACT'  # an open mesh: Manifold would skip it

# 0.4: holes and separate pieces (even-odd, like a font)
import numpy as np
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
rev = lambda pts: [dict(p, h_in=p["h_out"], h_out=p["h_in"]) for p in pts[::-1]]
cp = lambda xy: {"co": xy, "h_in": xy, "h_out": xy, "smooth": False}
sq = lambda x, y, s: [cp((x, y)), cp((x + s, y)), cp((x + s, y + s)), cp((x, y + s))]
R, r, h = 1.0, 0.4, 0.5
washer = math.pi * (R * R - r * r) * h
res, ob = run(sd.circle_points((0, 0), R), h, rings=[sd.circle_points((0, 0), r)])
v = volume(ob)
print("WASHER", res, v, round(washer, 4), len(ob.data.vertices))
assert res == {'FINISHED'} and v[1] and manifold(ob) and abs(v[0] - washer) < 0.02
res, ob = run(rev(sd.circle_points((0, 0), R)), h, rings=[rev(sd.circle_points((0, 0), r))])
assert abs(volume(ob)[0] - v[0]) < 1e-4  # drawn either way round, the same solid
res, ob = run(sq(0, 0, 1), 1.0, rings=[sq(3, 0, 2)])
print("PIECES", volume(ob), tuple(ob.location))
assert volume(ob) == (5.0, True) and abs(ob.location.x - 2.5) < 1e-9 and abs(ob.location.y - 1.0) < 1e-9
res, ob = run(sq(0, 0, 4), 1.0, rings=[sq(1, 1, 2), sq(1.5, 1.5, 1)])  # an island in the hole
assert volume(ob) == (13.0, True) and manifold(ob)
res, ob = run(sq(0, 0, 4), 1.0, rings=[sq(1, 1, 2)], taper=0.5)
assert manifold(ob) and abs(volume(ob)[0] - 12 * (1 - 0.5 + 0.25 / 3)) < 1e-4
res, ob = run(sq(0, 0, 4), 1.0, rings=[sq(1, 1, 2)], taper=0.0)  # can't come to a point round a hole
assert manifold(ob) and volume(ob)[1] and abs(volume(ob)[0] - 12 / 3) < 0.01
res, ob = run(sq(0, 0, 4), 1.0, rings=[sq(1, 1, 2)], symmetric=True)
assert volume(ob) == (24.0, True) and manifold(ob)
res, ob = run(sd.circle_points((0, 0), R), h, rings=[sd.circle_points((0, 0), r)], fillet=0.1, bevel=0.05,
              free_only=True)
print("WASHER_FILLET", volume(ob))
assert manifold(ob) and volume(ob)[1] and volume(ob)[0] > washer
# stored, loaded and rebuilt with its hole
res, ob = run(sd.circle_points((0, 0), R), h, rings=[sd.circle_points((0, 0), r)])
d = sd.load_outline(ob)
assert len(d["holes"]) == 1 and len(d["holes"][0]) == 4 and "hole_sizes" not in d
d["height"] = 2 * h
sd.rebuild_from_outline(ob, d)
assert abs(volume(ob)[0] - 2 * washer) < 0.04 and manifold(ob)
sd.store_outline(ob, d["points"], d["height"], d["output"], d["resolution"], d["free_only"], d["bevel"],
                 d["bevel_segments"], d["base_z"], d["cut"], d["taper"], d["symmetric"], **sd.outline_extra(d))
assert sd.load_outline(ob)["holes"] == d["holes"]
legacy = dict(ob["shape_draw"].to_dict())
del legacy["holes"], legacy["hole_sizes"]
ob["shape_draw"] = legacy
assert sd.load_outline(ob)["holes"] == []  # outlines saved before 0.4
# Curve output: a spline per outline, Blender's fill leaves the hole open
res, ob = run(sd.circle_points((0, 0), R), h, output='CURVE', rings=[sd.circle_points((0, 0), r)])
print("CURVE_HOLE", len(ob.data.splines), volume(ob))
assert len(ob.data.splines) == 2 and abs(volume(ob)[0] - washer) < 0.03
# a corner point with curved edges either side keeps its handles in a curve (a cog's rounded gaps)
bent = [cp((0, 0)), dict(cp((2, 0)), h_out=(2.5, 0.5)), dict(cp((2, 1)), h_in=(2.5, 0.5)), cp((0, 1))]
res, ob = run(bent, 0.5, output='CURVE')
bp = ob.data.splines[0].bezier_points
assert bp[1].handle_right_type == 'FREE' and ((bp[1].handle_right - bp[1].co).xy - Vector((0.5, 0.5))).length < 1e-6
res, ob = run(bent, 0.5)
mesh_vol = volume(ob)[0]
res, ob = run(bent, 0.5, output='CURVE')
assert abs(volume(ob)[0] - mesh_vol) < 0.01  # the same bulge either way
# wrapped onto a ball, hole and all
bpy.ops.mesh.primitive_uv_sphere_add(radius=2.0, segments=64, ring_count=32, location=(20, 0, 0))
ball3 = bpy.context.active_object
res, ob = run(sd.circle_points((0, 0), 1.2), 0.3, rings=[sd.circle_points((0, 0), 0.5)], target=ball3.name,
              origin=(20, 0, 2.0))
bpy.context.view_layer.update()
rr = [(ob.matrix_world @ vv.co - ball3.location).length for vv in ob.data.vertices]
print("WRAP_HOLE", len(ob.data.vertices), round(min(rr), 4), round(max(rr), 4))
assert sd.load_outline(ob)["wrap_target"] == ball3.name and manifold(ob) and volume(ob)[1]
assert abs(min(rr) - 2.0) < 0.01 and abs(max(rr) - 2.3) < 0.01
hole_r = min(math.hypot((ob.matrix_world @ vv.co).x - 20, (ob.matrix_world @ vv.co).y) for vv in ob.data.vertices)
assert hole_r > 0.45  # the hole stays open: nothing near the middle
# cut with a hole: a ring-shaped groove
cube = fresh_cube()
before = volume(cube)[0]
run(sd.circle_points((0, 0), 0.6), 0.5, attach='CUT', target=cube.name, origin=(0, 0, 1),
    rings=[sd.circle_points((0, 0), 0.3)])
groove = before - volume(cube)[0]
print("GROOVE", round(groove, 4), round(math.pi * 0.27 * 0.5, 4))
assert abs(groove - math.pi * 0.27 * 0.5) < 0.02
# UVs: real-world scale, nothing overlapping, seams round the caps and down each wall
res, ob = run(sd.circle_points((0, 0), R), h, rings=[sd.circle_points((0, 0), r)])
me = ob.data
assert me.uv_layers.get("UVMap") is not None and any(e.use_seam for e in me.edges)
me.calc_loop_triangles()
uvl = me.uv_layers["UVMap"].data
tri_uv = np.array([[tuple(uvl[li].uv) for li in t.loops] for t in me.loop_triangles])
tri_xyz = np.array([[tuple(me.vertices[vi].co) for vi in t.vertices] for t in me.loop_triangles])
e1, e2 = tri_uv[:, 1] - tri_uv[:, 0], tri_uv[:, 2] - tri_uv[:, 0]
uv_area = np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) / 2
xyz_area = np.linalg.norm(np.cross(tri_xyz[:, 1] - tri_xyz[:, 0], tri_xyz[:, 2] - tri_xyz[:, 0]), axis=1) / 2
assert np.allclose(uv_area, xyz_area, atol=1e-5)  # straight walls and flat caps: true scale
lo, hi = tri_uv.reshape(-1, 2).min(0), tri_uv.reshape(-1, 2).max(0)
gx, gy = np.meshgrid(np.linspace(lo[0], hi[0], 301)[1:-1], np.linspace(lo[1], hi[1], 301)[1:-1])
P = np.stack([gx.ravel(), gy.ravel()], 1)
cover = np.zeros(len(P), dtype=np.int32)
for a, b, cc in tri_uv:
    d1 = (b[0] - a[0]) * (P[:, 1] - a[1]) - (b[1] - a[1]) * (P[:, 0] - a[0])
    d2 = (cc[0] - b[0]) * (P[:, 1] - b[1]) - (cc[1] - b[1]) * (P[:, 0] - b[0])
    d3 = (a[0] - cc[0]) * (P[:, 1] - cc[1]) - (a[1] - cc[1]) * (P[:, 0] - cc[0])
    e = 1e-9
    cover += ((d1 > e) & (d2 > e) & (d3 > e)) | ((d1 < -e) & (d2 < -e) & (d3 < -e))
print("UV_OVERLAP", int((cover > 1).sum()), "of", int((cover > 0).sum()))
assert (cover > 1).sum() == 0 and (cover > 0).sum() > 0

# Edit Outline on a shape with a hole: the hole is edited like any outline, and can go
res, ob = run(sd.rect_points((0, 0), (4, 4)), 1.0, rings=[sd.rect_points((1, 1), (3, 3))])
f = F()
f.ob, f.d = ob, sd.load_outline(ob)
f.outlines = [[dict(q) for q in f.d["points"]]] + [[dict(q) for q in h] for h in f.d["holes"]]
f.ring_i = 1
f.original_data = ob.data
f.report = lambda lvl, msg: print("REPORT", lvl, msg)
f.hover = None
assert [len(s) for s in f._fillet_targets()] == [4, 4]
f.pts = [dict(q, co=(q["co"][0] * 0.5, q["co"][1] * 0.5), h_in=(q["co"][0] * 0.5, q["co"][1] * 0.5),
              h_out=(q["co"][0] * 0.5, q["co"][1] * 0.5)) for q in f.pts]  # the hole shrinks to 1 x 1
f._rebuild()
assert volume(ob) == (15.0, True) and len(f.d["holes"]) == 1
assert f._delete(0) and len(f.outlines) == 2 and len(f.pts) == 3  # a triangle now
assert f._delete(0) and len(f.outlines) == 1 and f.ring_i == 0  # too few corners left: the hole goes
f._rebuild()
assert volume(ob) == (16.0, True) and f.d["holes"] == []

# 0.4: the material of the face it was drawn on
cube = fresh_cube()
for nm in ("A", "B", "Top"):
    cube.data.materials.append(bpy.data.materials.get(nm) or bpy.data.materials.new(nm))
for p in cube.data.polygons:
    p.material_index = 2 if p.normal.z > 0.9 else 0
res, ob = run(inner, 0.5, target=cube.name, origin=(0, 0, 1), surface_material="Top")
assert [m.name for m in ob.data.materials] == ["Top"]
res, ob = run(inner, 0.5, target=cube.name, origin=(0, 0, 1))  # turned off
assert len(ob.data.materials) == 0
res, ob = run(inner, 0.5, target=cube.name, origin=(0, 0, 1), output='CURVE', surface_material="Top")
assert [m.name for m in ob.data.materials] == ["Top"]
def faces_where(ob, test):
    bpy.context.view_layer.update()
    me = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
    names = [ob.material_slots[p.material_index].material.name if p.material_index < len(ob.material_slots)
             and ob.material_slots[p.material_index].material else None for p in me.polygons if test(p)]
    return names
cube = fresh_cube()
for nm in ("A", "B", "Top"):
    cube.data.materials.append(bpy.data.materials[nm])
for p in cube.data.polygons:
    p.material_index = 2 if p.normal.z > 0.9 else 0
run(inner, 0.5, attach='JOIN', target=cube.name, origin=(0, 0, 1), surface_material="Top")
raised = faces_where(cube, lambda p: p.center.z > 1.01)
print("JOIN_MATERIALS", sorted(set(raised)), len(cube.material_slots))
assert raised and set(raised) == {"Top"} and len(cube.material_slots) == 3
cube = fresh_cube()
for nm in ("A", "B", "Top"):
    cube.data.materials.append(bpy.data.materials[nm])
for p in cube.data.polygons:
    p.material_index = 2 if p.normal.z > 0.9 else 0
run(inner, 0.5, attach='CUT', target=cube.name, origin=(0, 0, 1), surface_material="Top")
floor = faces_where(cube, lambda p: abs(p.center.z - 0.5) < 1e-3 and p.normal.z > 0.9)
walls = faces_where(cube, lambda p: 0.5 < p.center.z < 0.99 and abs(p.normal.z) < 0.1 and abs(p.center.x) < 0.51
                    and abs(p.center.y) < 0.51)
print("CUT_MATERIALS", sorted(set(floor)), sorted(set(walls)), cube.modifiers[-1].solver)
assert floor and set(floor) == {"Top"} and walls and set(walls) == {"Top"}

# 0.4: mirror while drawing
assert sd.mirror_xy((3, 1), 'X', (1, 5)) == (-1, 1) and sd.mirror_xy((3, 1), 'Y', (1, 5)) == (3, 9)
right = sd.rect_points((1, -1), (2, 1))
assert sd.mirror_side(right, 'X', (0, 0)) == 1 and sd.mirror_side(right, 'X', (3, 0)) == -1
assert sd.mirror_side(right, 'X', (1.5, 0)) == 0 and sd.mirror_side(right, 'X', (1, 0)) == 0  # across / touching
assert sd.mirror_side(right, 'Y', (0, -2)) == 1 and sd.mirror_side(right, 'Y', (0, 0)) == 0
# a bulge that pokes over the line counts as crossing it
bulge = [dict(cp((0.2, 0)), smooth=True, h_out=(-1.5, -0.2)),
         dict(cp((1, 0)), smooth=True, h_in=(1, -0.5), h_out=(1, 0.5)), cp((0.2, 1))]
assert sd.mirror_side(bulge, 'X', (0, 0)) == 0
# the twin: run backwards, so it winds the same way round once flipped
twin = sd.mirror_points(right, 'X', (0, 0))
assert sorted(q["co"] for q in twin) == sorted((-x, y) for x, y in (q["co"] for q in right))
assert sd.signed_area([q["co"] for q in twin]) * sd.signed_area([q["co"] for q in right]) > 0
# half a house, drawn from the line and back onto it: the points on the line aren't doubled
house = sd.mirror_outline([cp((0, 0)), cp((1, 0)), cp((1, 1)), cp((0, 2))], 'X', (0, 0))
print("MIRROR_HOUSE", [q["co"] for q in house])
assert [q["co"] for q in house] == [(0, 0), (1, 0), (1, 1), (0, 2), (-1, 1), (-1, 0)]
res, ob = run(house, 0.5)
assert manifold(ob) and abs(volume(ob)[0] - 1.5) < 1e-6
# closed on its first point instead: the last edge crosses the line
cup = sd.mirror_outline([cp((0, 0)), cp((1, 0)), cp((1, 1))], 'X', (0, 0))
assert [q["co"] for q in cup] == [(0, 0), (1, 0), (1, 1), (-1, 1), (-1, 0)]
# up / down
diamond = sd.mirror_outline([cp((0, 1)), cp((1, 2)), cp((2, 1))], 'Y', (0, 1))
assert [q["co"] for q in diamond] == [(0, 1), (1, 2), (2, 1), (1, 0)]
# half a circle, curving through the line both ends: as round as the whole one
k = 0.5523
half_circle = [dict(cp((0, 1)), smooth=True, h_in=(-k, 1), h_out=(k, 1.02)),  # a little off level
               dict(cp((1, 0)), smooth=True, h_in=(1, k), h_out=(1, -k)),
               dict(cp((0, -1)), smooth=True, h_in=(k, -1), h_out=(-k, -1))]
whole = sd.mirror_outline(half_circle, 'X', (0, 0))
assert len(whole) == 4 and all(q["smooth"] for q in whole)
assert whole[0]["h_out"] == (k, 1) and whole[0]["h_in"] == (-k, 1)  # levelled for a smooth join
res, ob = run(whole, 0.5)
v_half = volume(ob)[0]
res, ob = run(sd.circle_points((0, 0), 1.0), 0.5)
print("MIRROR_CIRCLE", round(v_half, 4), round(volume(ob)[0], 4))
assert abs(v_half - volume(ob)[0]) < 0.01
# a handle drawn along the line leaves a corner there
pointed = sd.mirror_outline([dict(cp((0, 1)), smooth=True, h_in=(0, 0.5), h_out=(0.1, 1.5)), cp((1, 0)),
                             cp((0, -1))], 'X', (0, 0))
assert not pointed[0]["smooth"] and pointed[0]["h_in"] == (-0.1, 1.5)
# eye holes: a hole drawn on one side gets its twin
res, ob = run(sd.rect_points((-3, -3), (3, 3)), 1.0, rings=[right, twin])
print("MIRROR_EYES", volume(ob))
assert volume(ob) == (32.0, True)

# 0.4: outlines that cross or touch still make a closed mesh (even-odd, like the preview)
plate = sd.rect_points((-0.75, -1), (0.75, 1))   # 1.5 x 2
plain = sd.orient_rings([sd.sample_outline(plate, 12), sd.sample_outline(sd.circle_points((0, 0), 0.3), 12)])
assert sd.resolve_rings(plain) is plain  # nothing meets: left as it is
def shape_area(ring):
    return abs(sd.signed_area([s[0] for s in sd.sample_outline(ring, 12)]))
for name, rings, want in [
        ("hole touching the edge", [sd.circle_points((0.5, 0), 0.25)], 3 - shape_area(sd.circle_points((0.5, 0), 0.25))),
        ("hole along the edge", [sd.rect_points((0.25, -0.25), (0.75, 0.25))], 2.75),
        ("hole over the edge", [sd.rect_points((0.25, -0.25), (1.25, 0.25))], 3.0),  # notch, and a piece outside
        ("hole right across", [sd.rect_points((-1, -0.25), (1, 0.25))], 2.5),
        ("pieces touching corners", [sd.rect_points((0.75, 1), (1.75, 2))], 4.0)]:
    res, ob = run(plate, 1.0, rings=rings)
    print("MEET", name, volume(ob))
    assert volume(ob)[1] and abs(volume(ob)[0] - want) < 2e-3, name
res, ob = run([cp((0, 0)), cp((1, 1)), cp((1, 0)), cp((0, 1))], 1.0)  # a bow tie: crosses itself
assert volume(ob) == (0.5, True)
# close pieces with a base fillet: their wider feet overlap, and the bottom stays closed
for rings in ([sd.rect_points((0.85, -1), (1.5, 1))], [sd.rect_points((0.25, -0.25), (1.25, 0.25))]):
    res, ob = run(plate, 1.0, rings=rings, fillet=0.1)
    assert volume(ob)[1], rings
# wrapped onto a ball, and cut into a block
bpy.ops.mesh.primitive_uv_sphere_add(radius=2.0, segments=64, ring_count=32, location=(30, 0, 0))
ball4 = bpy.context.active_object
res, ob = run(sd.circle_points((0, 0), 1.0), 0.3, rings=[sd.circle_points((0.8, 0), 0.4)], target=ball4.name,
              origin=(30, 0, 2.0))
assert manifold(ob) and volume(ob)[1]
cube = fresh_cube()
before = volume(cube)[0]
run(sd.rect_points((-0.25, -0.25), (0.25, 0.25)), 0.5, attach='CUT', target=cube.name, origin=(0, 0, 1),
    rings=[sd.rect_points((0, -0.1), (0.5, 0.1))])
print("CUT_NOTCH", round(before - volume(cube)[0], 4))
assert abs((before - volume(cube)[0]) - 0.5 * (0.25 - 0.05 + 0.05)) < 1e-3

# 0.4: text, each letter's outline and the holes in it
rings_o, bounds_o = sd.text_outlines("O")
assert len(rings_o) == 2 and bounds_o[2] > bounds_o[0] and bounds_o[3] > bounds_o[1]
assert sd.text_outlines("O")[0] is rings_o  # kept for reuse
words = sd.text_in_box("Hi!", None, (4, 3), (0, 1))  # dragged either way round
xy = [s[0] for r in words for s in sd.sample_outline(r, 12)]
x0, x1, y0, y1 = min(p[0] for p in xy), max(p[0] for p in xy), min(p[1] for p in xy), max(p[1] for p in xy)
print("TEXT_BOX", len(words), [round(v, 3) for v in (x0, x1, y0, y1)])
assert len(words) >= 4 and x0 >= -1e-6 and x1 <= 4 + 1e-6 and y0 >= 1 - 1e-6 and y1 <= 3 + 1e-6
assert abs(x1 - x0 - 4) < 1e-6 or abs(y1 - y0 - 2) < 1e-6  # fills the box one way
assert abs((x0 + x1) / 2 - 2) < 1e-6 and abs((y0 + y1) / 2 - 2) < 1e-6  # in the middle of it
assert sd.text_in_box("   ", None, (0, 0), (1, 1)) == [] and sd.text_in_box("A", None, (0, 0), (0, 1)) == []
# straight edges stay straight (no handles), so walls between them shade flat
straight = [q for r in sd.text_outlines("H")[0] for q in r]
assert straight and all(q["h_in"] == q["co"] and q["h_out"] == q["co"] for q in straight)
res, ob = run(words[0], 0.25, rings=words[1:])
print("TEXT", res, len(ob.data.vertices), volume(ob))
assert res == {'FINISHED'} and volume(ob)[1] and volume(ob)[0] > 0.1
# the redo panel sets it again from its words: changed words, same box
box = (0.0, 0.0, 3.0, 1.0)
o_words = sd.text_in_box("O", None, box[:2], box[2:])
res, ob = run(o_words[0], 0.5, rings=o_words[1:], text=("O", "", box))
v_o = volume(ob)[0]
res, ob = run(o_words[0], 0.5, rings=o_words[1:], text=("OO", "", box))
d = sd.load_outline(ob)
print("TEXT_REDO", v_o, volume(ob), len(d["holes"]))
assert len(d["holes"]) == 3 and volume(ob)[1] and volume(ob)[0] > v_o  # two Os side by side fill the box
res, ob = run(o_words[0], 0.5, rings=o_words[1:], text=("  ", "", box))  # no letters: kept as it was
assert abs(volume(ob)[0] - v_o) < 1e-6 and len(sd.load_outline(ob)["holes"]) == 1
# on a ball, wrapped
bpy.ops.mesh.primitive_uv_sphere_add(radius=2.0, segments=64, ring_count=32, location=(40, 0, 0))
ball5 = bpy.context.active_object
w2 = sd.text_in_box("AB", None, (-1, -0.4), (1, 0.4))
res, ob = run(w2[0], 0.1, rings=w2[1:], target=ball5.name, origin=(40, 0, 2.0))
assert volume(ob)[1] and sd.load_outline(ob)["wrap_target"] == ball5.name

# 0.5: wall thickness, open right through (a tube) or with a floor (a cup / box)
def oriented(ob):
    """Every edge run one way by one face and the other way by the other: normals all agree."""
    bm = bmesh.new(); bm.from_mesh(ob.data)
    ok = all(len(e.link_loops) == 2 and e.link_loops[0].vert != e.link_loops[1].vert for e in bm.edges)
    bm.free()
    return ok
fresh_cube()
pt = lambda xy: {"co": xy, "h_in": xy, "h_out": xy, "smooth": False}
box = [pt((0, 0)), pt((2, 0)), pt((2, 1)), pt((0, 1))]
res, ob = run(box, 1.0, wall=0.1)
v = volume(ob)
print("WALL_TUBE", v, len(ob.data.vertices))
assert oriented(ob)
assert v[1] and abs(v[0] - (2.0 - 1.8 * 0.8)) < 1e-4
res, ob = run(box, 1.0, wall=0.1, floor=0.2)
v = volume(ob)
print("WALL_CUP", v)
assert oriented(ob)
assert v[1] and abs(v[0] - (2.0 - 1.8 * 0.8 * 0.8)) < 1e-4
assert abs(ob.dimensions.z - 1.0) < 1e-6
res, ob = run(box, -1.0, wall=0.1, floor=0.2)  # pulled down: still faces out, floor on the surface
v = volume(ob)
print("WALL_CUP_DOWN", v)
assert oriented(ob)
assert v[1] and abs(v[0] - (2.0 - 1.8 * 0.8 * 0.8)) < 1e-4
res, ob = run(box, 1.0, wall=0.6, floor=0.2)  # thicker than the shape allows: solid
assert volume(ob) == (2.0, True)
res, ob = run(box, 1.0, wall=0.1, floor=1.0)  # floor up to the top: solid
assert volume(ob) == (2.0, True)
res, ob = run(box, 1.0, wall=0.1, floor=0.2, symmetric=True)  # both ways: open right through
v = volume(ob)
assert v[1] and abs(v[0] - 2 * (2.0 - 1.8 * 0.8)) < 1e-4
res, ob = run(box, 1.0, wall=0.1, floor=0.2, output='CURVE')  # a curve can't be hollow: a mesh
assert ob.type == 'MESH' and volume(ob)[1]
d = sd.load_outline(ob)
assert d["wall"] == 0.1 and d["floor"] == 0.2 and d["output"] == 'MESH'
v_cup = volume(ob)[0]
old = sd.rebuild_from_outline(ob, d)  # Edit Outline builds it the same way
bpy.data.meshes.remove(old)
assert abs(volume(ob)[0] - v_cup) < 1e-6
L = [pt((0, 0)), pt((2, 0)), pt((2, 1)), pt((1, 1)), pt((1, 2)), pt((0, 2))]
res, ob = run(L, 1.0, wall=0.1, floor=0.1)  # an inside corner: the wall rounds it
v = volume(ob)
inner = 2.24 + (0.01 - math.pi * 0.01 / 4)  # inner L, plus the corner the round leaves
print("WALL_L", v, round(3.0 - inner * 0.9, 4))
assert oriented(ob)
assert v[1] and abs(v[0] - (3.0 - inner * 0.9)) < 2e-3
for kw in (dict(taper=0.6), dict(fillet=0.1), dict(taper=1.4, fillet=0.05), dict(bevel=0.02),
           dict(bevel=0.02, free_only=True)):
    res, ob = run(sd.circle_points((0, 0), 1.0), 1.0, wall=0.15, floor=0.2, **kw)
    v = volume(ob)
    print("WALL_CIRCLE", kw, v)
    assert oriented(ob)
    assert v[1] and 0 < v[0] < math.pi * 1.0 * (1.6 if kw.get("taper", 1) > 1 else 1.0)
o_words = sd.text_in_box("Ob", None, (0, 0), (3, 1))  # letters with holes in them
for fl in (0.0, 0.05):
    res, ob = run(o_words[0], 0.3, rings=o_words[1:], wall=0.03, floor=fl)
    v = volume(ob)
    print("WALL_TEXT", fl, v)
    assert oriented(ob)
    assert v[1] and v[0] > 0
washer = [sd.circle_points((0, 0), 1.0), sd.circle_points((0, 0), 0.5)]
res, ob = run(washer[0], 0.5, rings=washer[1:], wall=0.1, floor=0.1)
v = volume(ob)
print("WALL_WASHER", v)
assert oriented(ob)
assert v[1] and v[0] > 0
# hollow round a sphere (wrapped), and a ring groove cut into a cube
bpy.ops.mesh.primitive_uv_sphere_add(radius=2.0, segments=64, ring_count=32, location=(60, 0, 0))
ball6 = bpy.context.active_object
res, ob = run(sd.rect_points((-0.6, -0.4), (0.6, 0.4)), 0.3, target=ball6.name, origin=(60, 0, 2.0),
              wall=0.08, floor=0.08)
v = volume(ob)
print("WALL_WRAPPED", v)
assert oriented(ob)
assert v[1] and v[0] > 0
cube = fresh_cube()
before = volume(cube)[0]
res, _ = run(sd.circle_points((0, 0), 0.5), 0.25, attach='CUT', target=cube.name, origin=(0, 0, 1), wall=0.1,
             floor=0.1)
groove = before - volume(cube)[0]
print("WALL_GROOVE", round(groove, 4), round(math.pi * (0.25 - 0.16) * 0.25, 4))
assert volume(cube)[1] and abs(groove - math.pi * (0.25 - 0.16) * 0.25) < 0.01

# 0.5: repeat, in a row (or a grid) or round a centre; copies that overlap merge
def pieces(ob):
    """How many separate pieces the mesh is."""
    bm = bmesh.new(); bm.from_mesh(ob.data)
    seen, n = set(), 0
    for v in bm.verts:
        if v.index in seen:
            continue
        n += 1
        todo = [v]
        seen.add(v.index)
        while todo:
            for e in todo.pop().link_edges:
                for u in e.verts:
                    if u.index not in seen:
                        seen.add(u.index)
                        todo.append(u)
    bm.free()
    return n
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
disc, hole = sd.circle_points((0, 0), 2.0), sd.circle_points((1.2, 0), 0.25)
a_disc, a_hole = shape_area(disc), shape_area(hole)
bolts = dict(mode='ROUND', count=6, centre=(0, 0), start=1, end=2)  # the hole (added with H) round the disc
res, ob = run(disc, 0.5, rings=[hole], repeat=bolts)
v = volume(ob)
print("REPEAT_BOLTS", v, round((a_disc - 6 * a_hole) * 0.5, 4))
assert res == {'FINISHED'} and v[1] and oriented(ob)
assert abs(v[0] - (a_disc - 6 * a_hole) * 0.5) < 2e-3
d = sd.load_outline(ob)
assert d["repeat"]["mode"] == 'ROUND' and d["repeat"]["count"] == 6 and (d["repeat"]["from"], d["repeat"]["to"]) == (1, 2)
assert len(d["holes"]) == 1  # the copies aren't saved, only how to make them
old = sd.rebuild_from_outline(ob, d)  # Edit Outline makes them again
bpy.data.meshes.remove(old)
assert abs(volume(ob)[0] - v[0]) < 1e-6
res, ob = run(disc, 0.5, rings=[hole], repeat=dict(bolts, angle=math.pi / 2, count=3))  # part way round
assert abs(volume(ob)[0] - (a_disc - 3 * a_hole) * 0.5) < 2e-3
res, ob = run(disc, 0.5, rings=[hole], repeat=dict(bolts, count=1))  # just the one
assert abs(volume(ob)[0] - (a_disc - a_hole) * 0.5) < 2e-3
sq = sd.rect_points((0, 0), (1, 1))
res, ob = run(sq, 1.0, repeat=dict(mode='ROW', count=4, offset=(1, 0), end=1))  # side by side: one bar
v = volume(ob)
print("REPEAT_ROW_TOUCHING", v, len(ob.data.vertices), pieces(ob))
assert v == (4.0, True) and pieces(ob) == 1 and oriented(ob)
assert abs(ob.dimensions.x - 4.0) < 1e-6
res, ob = run(sq, 1.0, repeat=dict(mode='ROW', count=3, offset=(1.5, 0), rows=2, row_spacing=2.0, end=1))
assert volume(ob) == (6.0, True) and pieces(ob) == 6
assert abs(ob.dimensions.x - 4.0) < 1e-6 and abs(ob.dimensions.y - 3.0) < 1e-6
hexa = sd.polygon_points((0, 0), 0.5, 0.0, 6)
a_hex = shape_area(hexa)
res, ob = run(hexa, 0.2, repeat=dict(mode='ROW', count=4, offset=(1.2, 0), rows=3, row_spacing=1.0, stagger=True,
                                     end=1))  # a honeycomb
v = volume(ob)
print("REPEAT_HONEYCOMB", v, pieces(ob))
assert v[1] and pieces(ob) == 12 and abs(v[0] - 12 * a_hex * 0.2) < 1e-4
assert abs(ob.dimensions.x - (3.5 * 1.2 + 1.0)) < 1e-4
petal = sd.ellipse_points((1.0, 0), 1.0, 0.35)
a_petal = shape_area(petal)
res, ob = run(petal, 0.3, repeat=dict(mode='ROUND', count=6, centre=(0.1, 0), end=1))  # a flower: overlapping
v = volume(ob)
print("REPEAT_FLOWER", v, pieces(ob), round(6 * a_petal * 0.3, 4))
assert v[1] and oriented(ob) and pieces(ob) == 1 and 0 < v[0] < 6 * a_petal * 0.3 - 0.01
res, ob = run(petal, 0.3, repeat=dict(mode='ROUND', count=6, centre=(0.1, 0), end=1), wall=0.05, floor=0.05)
v2 = volume(ob)
print("REPEAT_FLOWER_HOLLOW", v2)
assert v2[1] and oriented(ob) and 0 < v2[0] < v[0]
res, ob = run(petal, 0.3, repeat=dict(mode='ROUND', count=6, centre=(0.1, 0), end=1), output='CURVE')
assert ob.type == 'MESH' and abs(volume(ob)[0] - v[0]) < 1e-6  # a curve can't merge copies: a mesh
o_words = sd.text_in_box("O", None, (0, 0), (0.6, 1))
res, ob = run(o_words[0], 0.2, rings=o_words[1:], text=("O", "", (0, 0, 0.6, 1)))
v_o = volume(ob)[0]
res, ob = run(o_words[0], 0.2, rings=o_words[1:], text=("O", "", (0, 0, 0.6, 1)),
              repeat=dict(mode='ROW', count=3, offset=(1.0, 0), start=0, end=0))  # holes in the letters kept
assert volume(ob)[1] and abs(volume(ob)[0] - 3 * v_o) < 3e-4 and pieces(ob) == 3
res, ob = run(o_words[0], 0.2, rings=o_words[1:], text=("OO", "", (0, 0, 0.6, 1)),
              repeat=dict(mode='ROW', count=2, offset=(0, 1.5), start=0, end=2))  # new words: all of them repeat
assert pieces(ob) == 4
# a ring of holes cut into a cube's top
cube = fresh_cube()
before = volume(cube)[0]
small = sd.circle_points((0.6, 0), 0.15)
res, _ = run(small, 0.3, attach='CUT', target=cube.name, origin=(0, 0, 1),
             repeat=dict(mode='ROUND', count=5, centre=(0, 0), end=1))
cut = before - volume(cube)[0]
print("REPEAT_CUT", round(cut, 4), round(5 * shape_area(small) * 0.3, 4))
assert volume(cube)[1] and abs(cut - 5 * shape_area(small) * 0.3) < 2e-3
# a plate with a 12 x 12 grid of holes: every hole found inside the one big outline
plate, pin = sd.rect_points((0, 0), (13, 13)), sd.circle_points((1, 1), 0.3)
res, ob = run(plate, 0.2, rings=[pin], repeat=dict(mode='ROW', count=12, offset=(1, 0), rows=12, row_spacing=1.0,
                                                   start=1, end=2))
v = volume(ob)
print("REPEAT_PLATE", v, pieces(ob), round((169 - 144 * shape_area(pin)) * 0.2, 4))
assert v[1] and oriented(ob) and pieces(ob) == 1 and abs(v[0] - (169 - 144 * shape_area(pin)) * 0.2) < 2e-3
holes = sd.repeat_rings([sd.dedupe_ring(sd.sample_outline(pin, 12))[::-1]],
                        sd.repeat_settings(dict(mode='ROW', count=12, offset=(1, 0), rows=12, row_spacing=1.0,
                                                **{"from": 0, "to": 1})))
polys = [[s[0] for s in sd.sample_outline(plate, 12)]] + [[s[0] for s in r] for r in holes]
assert sd.ring_depths(polys) == [0] + [1] * 144
assert sorted(len(g) for g in sd._piece_groups(polys)) == [145]
# an outline deleted in Edit Outline moves the run of copied outlines with it
rp = sd.repeat_settings(dict(mode='ROW', count=2, offset=(1, 0), **{"from": 1, "to": 3}))
assert sd.repeat_after_delete(rp, 0)[("from")] == 0 and sd.repeat_after_delete(rp, 0)["to"] == 2
assert sd.repeat_after_delete(rp, 2)["from"] == 1 and sd.repeat_after_delete(rp, 2)["to"] == 2
assert sd.repeat_after_delete(rp, 3) == rp

# -- Edit Mode: straight into the mesh being edited, without leaving it --------------------------
sd.register()
corner = lambda xy: {"co": xy, "h_in": xy, "h_out": xy, "smooth": False}
middle = [corner(xy) for xy in ((-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5))]
def mesh_stats(ob):
    """(volume, closed, turned the same way, pieces) of the mesh being edited, modifiers aside."""
    bm = bmesh.from_edit_mesh(ob.data)
    closed = all(len(e.link_faces) == 2 for e in bm.edges)
    same = all(e.is_contiguous for e in bm.edges if len(e.link_faces) == 2)
    seen, n = set(), 0
    for v in bm.verts:
        if v in seen:
            continue
        n, todo = n + 1, [v]
        seen.add(v)
        while todo:
            for e in todo.pop().link_edges:
                for w in e.verts:
                    if w not in seen:
                        seen.add(w)
                        todo.append(w)
    return round(bm.calc_volume(signed=True), 3), closed, same, n
def edit_cube(**kw):
    if bpy.context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    ob = fresh_cube()
    for k, v in kw.items():
        setattr(ob, k, v)
    bpy.context.view_layer.update()
    bpy.ops.object.mode_set(mode='EDIT')
    return ob
def picked(ob):
    return sum(f.select for f in bmesh.from_edit_mesh(ob.data).faces)
def edit(ob, points, height, **kw):
    """Draw in Edit Mode, and nothing but ob's mesh may be left changed."""
    before = {o.name for o in bpy.data.objects}, len(bpy.data.meshes)
    kw.setdefault("anchor", points[0]["co"])
    res, _ = run(points, height, target=kw.pop("target", ob.name), **kw)
    assert ({o.name for o in bpy.data.objects}, len(bpy.data.meshes)) == before, "something left behind"
    assert bpy.context.mode == 'EDIT_MESH' and bpy.context.view_layer.objects.active is ob
    return res

# Edit Outline opens a shape as it was drawn, but not once its mesh has been changed by hand


class Opened(Exception):
    pass


class NoView:
    active_object = None

    @property
    def view_layer(self):  # the first thing it wants once it has taken the shape on
        raise Opened


def opens(ob):
    said = []
    op = type("FakeEdit", (), {"_shape_under_mouse": lambda self, c, e: ob, "report": lambda self, t, m: said.append(m)})()
    try:
        assert sd.VIEW3D_OT_shape_draw_edit.invoke(op, NoView(), None) == {'CANCELLED'}
        assert said and "has been changed" in said[0], said
        return False
    except Opened:
        return True


run(middle, 0.5, origin=(0, 0, 5))
drawn = bpy.context.view_layer.objects.active
assert opens(drawn)
run([corner(xy) for xy in ((0, 0), (0.2, 0), (0.1, 0.2))], 0.2, target=drawn.name, attach='JOIN', origin=(0, 0, 5.5))
assert not opens(drawn)
del drawn[sd.OUTLINE_KEY]["verts"]  # drawn before 0.6: there's no telling
assert opens(drawn)
bpy.data.objects.remove(drawn)
# the toolbar icon is there, and Blender can read it
assert sd.ShapeDrawTool.bl_icon == sd.ShapeDrawEditTool.bl_icon and sd.ShapeDrawTool.bl_icon.endswith("tool_icon")
assert bpy.app.icons.new_triangles_from_file(sd.ShapeDrawTool.bl_icon + ".dat") > 0

# curve output: on a curved surface the shape follows it, as a mesh; on a flat face it's a curve still
bpy.ops.object.mode_set(mode='OBJECT') if bpy.context.mode != 'OBJECT' else None
bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=1, location=(20, 0, 0))
ball = bpy.context.active_object
bpy.context.view_layer.update()
seat = dict(target=ball.name, origin=(20, 0, 1), anchor=(0, 0))
made = {}
for out in ('CURVE', 'MESH'):
    _res, made[out] = run(sd.circle_points((0, 0), 0.4), 0.2, output=out, attach='PARENT', **seat)
assert made['CURVE'].type == 'MESH' and len(made['CURVE'].data.vertices) == len(made['MESH'].data.vertices)
assert all((a.co - b.co).length < 1e-6 for a, b in zip(made['CURVE'].data.vertices, made['MESH'].data.vertices, strict=True))
assert sd.load_outline(made['CURVE'])["output"] == 'MESH' and sd.load_outline(made['CURVE'])["wrap_target"] == ball.name
low = min((made['CURVE'].matrix_world @ v.co - ball.location).length for v in made['CURVE'].data.vertices)
assert low > 0.9, low  # its base is on the ball
assert run(sd.circle_points((0, 0), 0.4), 0.2, output='CURVE', attach='PARENT', wrap=False, **seat)[1].type == 'CURVE'
bpy.ops.mesh.primitive_cube_add(size=2, location=(20, 0, 5))
flat = bpy.context.active_object
bpy.context.view_layer.update()
assert run(middle, 0.2, output='CURVE', attach='PARENT', target=flat.name, origin=(20, 0, 6), anchor=(0, 0))[1].type == 'CURVE'
for o in [*made.values(), ball, flat]:
    bpy.data.objects.remove(o, do_unlink=True)

# a drawing plane a rounding error off the face still joins on, as one piece
for off in (-1e-6, 0, 1e-6, 3e-6):
    cube = edit_cube()
    edit(cube, middle, 0.5, origin=(0, 0, 1 + off))
    assert mesh_stats(cube)[-1] == 1 and picked(cube) == 5, (off, mesh_stats(cube), picked(cube))
cube = edit_cube()
assert edit(cube, middle, -0.5, origin=(0, 0, 1)) == {'FINISHED'}
print("EDIT_CUT", mesh_stats(cube), picked(cube))
assert mesh_stats(cube) == (7.5, True, True, 1) and picked(cube) == 5
assert edit(cube, [corner((0.6, 0.6)), corner((0.9, 0.6)), corner((0.9, 0.9)), corner((0.6, 0.9))], 0.5, origin=(0, 0, 1)) == {'FINISHED'}
print("EDIT_JOIN", mesh_stats(cube), picked(cube))
assert mesh_stats(cube) == (7.545, True, True, 1) and picked(cube) == 5
bpy.ops.object.mode_set(mode='OBJECT')
assert volume(cube) == (7.545, True) and sd.load_outline(cube) is None
# the setting wins over the way it's pulled, and off the mesh it's a part of its own
cube = edit_cube()
edit(cube, middle, 0.5, origin=(0, 0, 1), edit='CUT')
assert mesh_stats(cube) == (7.5, True, True, 1)
cube = edit_cube()
edit(cube, middle, 0.5, origin=(0, 0, 1), edit='ADD')
print("EDIT_ADD", mesh_stats(cube))
assert mesh_stats(cube)[3] == 2 and picked(cube) == 6
cube = edit_cube()
edit(cube, [corner((x + 4, y)) for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))], 1.0, target="")
assert mesh_stats(cube) == (9.0, True, True, 2)
edit(cube, middle, 3.0, target="", edit='CUT', origin=(0, 0, -1.5))  # from off the mesh, right through it
print("EDIT_CUT_THROUGH", mesh_stats(cube))
assert mesh_stats(cube) == (7.0, True, True, 2)
# many cuts and joins one after another stay clean (Blender's own Edit Mode boolean loses the mesh here)
cube = edit_cube()
for i in range(9):
    a = i * 0.8
    pts = sd.circle_points((0.7 * math.cos(a), 0.7 * math.sin(a)), 0.22) if i % 2 else \
        sd.rect_points((0.7 * math.cos(a) - .2, 0.7 * math.sin(a) - .2), (0.7 * math.cos(a) + .2, 0.7 * math.sin(a) + .2))
    edit(cube, pts, -0.5 if i % 3 else 0.4, origin=(0, 0, 1))
print("EDIT_MANY", mesh_stats(cube))
assert mesh_stats(cube)[1:] == (True, True, 1) and 7.0 < mesh_stats(cube)[0] < 8.2
# moved, turned, stretched and mirrored objects
for scale in ((1, 1, 1), (2, 1, 0.5), (-1, 1, 1)):
    cube = edit_cube(scale=scale, location=(3, -2, 1), rotation_euler=(0, 0, 0.6))
    det = abs(scale[0] * scale[1] * scale[2])
    top = 1 + scale[2]
    small = [corner((3 + x * 0.4, -2 + y * 0.4)) for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    edit(cube, small, -0.2, origin=(0, 0, top))
    got = mesh_stats(cube)
    print("EDIT_SCALED", scale, got, round(8 - 0.64 * 0.2 / det, 3))
    assert got[1:] == (True, True, 1) and abs(got[0] - (8 - 0.64 * 0.2 / det)) < 2e-3
# everything else on the mesh is left alone: other parts, hidden faces, UVs, groups, seams, loose edges
bpy.ops.object.mode_set(mode='OBJECT')
cube = fresh_cube()
me = cube.data
for name in ("Red", "Blue"):
    me.materials.append(bpy.data.materials.get(name) or bpy.data.materials.new(name))
me.uv_layers.new(name="Second")
me.uv_layers.active_index = 1
cube.vertex_groups.new(name="Keep").add([0, 1], 0.5, 'REPLACE')
bpy.ops.object.mode_set(mode='EDIT')
bm = bmesh.from_edit_mesh(me)
far = bmesh.ops.create_cube(bm, size=1, matrix=Matrix.Translation((6, 0, 0)))["verts"]
wire = [bm.verts.new((x, 0, 3)) for x in (0, 1)]
bm.edges.new(wire)
bm.faces.ensure_lookup_table()
for f in bm.faces:
    f.material_index = 1 if f.normal.z > 0.9 else 0
    if f.normal.x < -0.9:
        f.hide_set(True)
for e in bm.edges:
    e.seam = all(v.co.z < -0.9 for v in e.verts)
hidden, seams, uvs = sum(f.hide for f in bm.faces), sum(e.seam for e in bm.edges), sorted(bm.loops.layers.uv.keys())
bmesh.update_edit_mesh(me)
assert hidden == 2 and seams == 4
edit(cube, middle, -0.5, origin=(0, 0, 1), surface_material="Blue")
bm = bmesh.from_edit_mesh(me)
groups = bm.verts.layers.deform.active
print("EDIT_REST", mesh_stats(cube), sum(f.hide for f in bm.faces), sum(e.seam for e in bm.edges),
      bm.loops.layers.uv.keys(), bm.loops.layers.uv.active.name, [f.material_index for f in bm.faces if f.select])
assert mesh_stats(cube)[0] == 8.5 and mesh_stats(cube)[3] == 3  # both cubes, and the loose edge
assert sum(f.hide for f in bm.faces) == hidden
assert sum(e.seam for e in bm.edges if all(v.co.z < -0.9 for v in e.verts)) == seams
uv = bm.loops.layers.uv["Second"]  # the shape's UVs, on the map in use
assert all(len({tuple(round(c, 4) for c in lp[uv].uv) for lp in f.loops}) == 4 for f in bm.faces if f.select)
assert sorted(bm.loops.layers.uv.keys()) == uvs and bm.loops.layers.uv.active.name == "Second"
assert all(f.material_index == 1 for f in bm.faces if f.select) and picked(cube) == 5
assert sum(1 for e in bm.edges if not e.link_faces) == 1
kept = [v for v in bm.verts if v[groups] and abs(v.co.x + 1) + abs(v.co.y + 1) < 1e-5]
assert len(kept) == 2 and all(v[groups][0] == 0.5 for v in kept) and [g.name for g in cube.vertex_groups] == ["Keep"]
assert not [k for k in bm.faces.layers.int.keys() + getattr(bm.faces.layers, "bool", bm.faces.layers.int).keys() if "shape_draw" in k]
bpy.ops.object.mode_set(mode='OBJECT')
assert len(me.materials) == 2 and me.uv_layers.active.name == "Second"
# no seams (red lines) on a mesh without any, and no UV map or bevel weights it didn't have
cube = edit_cube()
bm = bmesh.from_edit_mesh(cube.data)
bm.loops.layers.uv.remove(bm.loops.layers.uv[0])
bmesh.update_edit_mesh(cube.data)
edit(cube, middle, -0.5, origin=(0, 0, 1), bevel=0.02, free_only=True)
bm = bmesh.from_edit_mesh(cube.data)
print("EDIT_CLEAN", mesh_stats(cube), bm.loops.layers.uv.keys(), bm.edges.layers.float.keys(), sum(e.seam for e in bm.edges))
assert mesh_stats(cube)[1:] == (True, True, 1)
assert not bm.loops.layers.uv.keys() and not bm.edges.layers.float.keys() and not any(e.seam for e in bm.edges)
# a cut that misses says so and changes nothing
cube = edit_cube()
edit(cube, [corner((x + 4, y)) for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))], 1.0, target="", edit='CUT')
assert mesh_stats(cube) == (8.0, True, True, 1)
# shape keys can't be merged: joined on as a part (in place in every key), never cut
bpy.ops.object.mode_set(mode='OBJECT')
cube = fresh_cube()
cube.shape_key_add(name="Basis")
cube.shape_key_add(name="Tall").data[0].co.z -= 1
bpy.ops.object.mode_set(mode='EDIT')
assert edit(cube, middle, -0.5, origin=(0, 0, 1)) == {'CANCELLED'} and mesh_stats(cube)[0] == 8.0
edit(cube, middle, 0.5, origin=(0, 0, 1))
assert mesh_stats(cube)[3] == 2
bpy.ops.object.mode_set(mode='OBJECT')
key = cube.data.shape_keys.key_blocks["Tall"].data
print("EDIT_KEYS", len(key), [tuple(round(v, 2) for v in key[i].co) for i in range(8, 10)])
assert len(key) == 16 and all(k.co.z > 0.9 for k in key[8:])
# open meshes: a hole in a plane, and a block standing on it
for h, sel in ((-0.5, 0), (0.5, 5)):
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    bpy.ops.mesh.primitive_plane_add(size=2)
    flat = bpy.context.active_object
    bpy.ops.object.mode_set(mode='EDIT')
    edit(flat, middle, h, origin=(0, 0, 0))
    area = sum(f.calc_area() for f in bmesh.from_edit_mesh(flat.data).faces)
    print("EDIT_PLANE", h, len(bmesh.from_edit_mesh(flat.data).faces), picked(flat), round(area, 3))
    assert picked(flat) == sel and abs(area - (3.0 if h < 0 else 6.0)) < 0.01
    bpy.ops.object.mode_set(mode='OBJECT')
# two meshes open at once: only the one drawn on changes
one = fresh_cube()
bpy.ops.mesh.primitive_cube_add(size=2, location=(5, 0, 0))
two = bpy.context.active_object
one.select_set(True)
bpy.ops.object.mode_set(mode='EDIT')
edit(two, middle, -0.5, origin=(0, 0, 1), target=one.name)
print("EDIT_TWO", mesh_stats(one), mesh_stats(two))
assert mesh_stats(one)[0] == 7.5 and mesh_stats(two)[0] == 8.0
# with modifiers on, the mesh itself is what's under the mouse
cube = edit_cube()
dg = bpy.context.evaluated_depsgraph_get
hit = sd.cast(bpy.context, dg(), Vector((0.2, 0.1, 10)), Vector((0, 0, -1)))
assert hit[0] and abs(hit[1].z - 1) < 1e-5 and hit[4].original is cube
# another object in the way is hit too, unless it's in the same place, give or take a rounding error
for z, name in ((0, cube.name), (1e-6, cube.name), (0.001, "Lid"), (3, "Lid")):
    lid = bpy.data.objects.new("Lid", cube.data.copy())
    lid.location.z = z
    bpy.context.collection.objects.link(lid)
    bpy.context.view_layer.update()
    hit = sd.cast(bpy.context, dg(), Vector((0.2, 0.1, 10)), Vector((0, 0, -1)))
    assert hit[0] and abs(hit[1].z - 1 - z) < 1e-5 and hit[4].name == name, (z, hit)
    assert not sd.cast(bpy.context, dg(), Vector((3, 0, 10)), Vector((0, 0, -1)))[0]
    bpy.data.objects.remove(lid)
    bpy.context.view_layer.update()
cube.modifiers.new("Smooth", 'SUBSURF').levels = 2
hit = sd.cast(bpy.context, dg(), Vector((0.2, 0.1, 10)), Vector((0, 0, -1)))
print("EDIT_CAGE", tuple(round(v, 3) for v in hit[1]), hit[3], hit[4].name)
assert hit[0] and abs(hit[1].z - 1) < 1e-5 and hit[4] is cube
bm = bmesh.from_edit_mesh(cube.data)
bm.faces.ensure_lookup_table()
assert bm.faces[hit[3]].normal.z > 0.9
bm.faces[hit[3]].hide_set(True)
bmesh.update_edit_mesh(cube.data)
bpy.context.view_layer.update()
hit = sd.cast(bpy.context, dg(), Vector((0.2, 0.1, 10)), Vector((0, 0, -1)))
assert hit[0] and abs(hit[1].z + 1) < 1e-5  # a hidden face doesn't get in the way
# wrapped onto a sphere being edited, moved since it went into Edit Mode; beveled, hollow, repeated
bpy.ops.object.mode_set(mode='OBJECT')
fresh_cube()
bpy.data.objects.remove(bpy.context.active_object)
bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=1)
ball = bpy.context.active_object
bpy.ops.object.mode_set(mode='EDIT')
bm = bmesh.from_edit_mesh(ball.data)
for v in bm.verts:
    v.co.z += 1
bmesh.update_edit_mesh(ball.data)
before = mesh_stats(ball)[0]
spot = sd.circle_points((0, 0), 0.4)
edit(ball, spot, -0.2, origin=(0, 0, 2))
cut = before - mesh_stats(ball)[0]
print("EDIT_WRAP", mesh_stats(ball), round(cut, 4), round(shape_area(spot) * 0.2, 4))
assert mesh_stats(ball)[1:] == (True, True, 1) and 0.07 < cut < 0.1
cube = edit_cube()
edit(cube, middle, 0.5, origin=(0, 0, 1), bevel=0.05, wall=0.1, floor=0.1)
print("EDIT_HOLLOW", mesh_stats(cube))
assert mesh_stats(cube)[1:] == (True, True, 1) and 8.2 < mesh_stats(cube)[0] < 8.32
edit(cube, sd.circle_points((0.75, 0), 0.1), -0.3, origin=(0, 0, 1), repeat=dict(mode='ROUND', count=6, centre=(0, 0), end=1))
print("EDIT_REPEAT", mesh_stats(cube))
want = 8.238 - 6 * shape_area(sd.circle_points((0.75, 0), 0.1)) * 0.3
assert mesh_stats(cube)[1:] == (True, True, 1) and abs(mesh_stats(cube)[0] - want) < 3e-3
# holes wrapped up and over the block, folded through each other: whatever a solver makes of them,
# the mesh isn't lost
cube = edit_cube()
edit(cube, middle, 0.5, origin=(0, 0, 1))
edit(cube, sd.circle_points((0.75, 0), 0.1), -0.3, origin=(0, 0, 1), repeat=dict(mode='ROUND', count=6, centre=(0, 0), end=1), anchor=(0, 0))
print("EDIT_FOLDED", mesh_stats(cube))
assert 8.0 < mesh_stats(cube)[0] <= 8.5
bpy.ops.object.mode_set(mode='OBJECT')
# a cut wrapped over a corner, deeper than the bend: the cutter goes through itself there, and Exact
# used to take the whole object away (or leave crumbs in the cut)
two = bpy.data.meshes.new("two")
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=2)
bm.to_mesh(two)
assert not sd.folds(two)
bmesh.ops.create_cube(bm, size=2, matrix=Matrix.Translation((0.7, 0.6, 0.5)))
bm.to_mesh(two)
one = sd.unfolded(bpy.context, two)
print("FOLDS", sd.folds(two), sd.volume_and_gaps(two), sd.volume_and_gaps(one))
assert sd.folds(two) and not sd.folds(one) and abs(sd.volume_and_gaps(one)[0] - (16 - 1.3 * 1.4 * 1.5)) < 1e-4
cube = edit_cube()
edit(cube, sd.circle_points((0, 0), 0.5), -0.6, origin=(0.8, 0.7, 1), anchor=(0, 0))
print("CORNER_EDIT", mesh_stats(cube))
assert mesh_stats(cube)[1:] == (True, True, 1) and 7.7 < mesh_stats(cube)[0] < 7.75
cube = edit_cube()
edit(cube, sd.circle_points((0, 0), 0.5), 0.3, origin=(0.8, 0.7, 1), anchor=(0, 0), bevel=0.05)
print("CORNER_JOIN", mesh_stats(cube))
assert mesh_stats(cube)[1:] == (True, True, 1) and 8.2 < mesh_stats(cube)[0] < 8.4
bpy.ops.object.mode_set(mode='OBJECT')
fresh_cube()
cube = bpy.context.active_object
run(sd.circle_points((0, 0), 0.5), -0.6, attach='CUT', target=cube.name, origin=(0.8, 0.7, 1), anchor=(0, 0))
mod = cube.modifiers[0]
print("CORNER_CUT", mod.solver, mod.use_self, volume(cube))
assert mod.use_self and 7.7 < volume(cube)[0] < 7.75
# Edit Outline keeps that up to date when the shape changes
fake = type("F", (), {"ob": mod.object})()
flat_cutter = bpy.data.meshes.new("flat cutter")
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=0.5)
bm.to_mesh(flat_cutter)
folded_cutter, mod.object.data = mod.object.data, flat_cutter
sd.VIEW3D_OT_shape_draw_edit._check_cut_solvers(fake, bpy.context)
assert not mod.use_self
mod.object.data = folded_cutter
sd.VIEW3D_OT_shape_draw_edit._check_cut_solvers(fake, bpy.context)
assert mod.use_self
# nearly all the way round a rod and past its middle: no more goes than was there, and no lump is left
bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.5, depth=4, rotation=(math.pi / 2, 0, 0))
rod = bpy.context.active_object
bpy.ops.object.transform_apply()
bpy.ops.object.mode_set(mode='EDIT')
whole = mesh_stats(rod)[0]
edit(rod, sd.rect_points((-1.5, -0.5), (1.5, 0.5)), -0.6, origin=(0, 0, 0.5), anchor=(0, 0))
print("ROD", round(whole, 4), mesh_stats(rod))
assert mesh_stats(rod)[1:] == (True, True, 1) and 0.75 * whole < mesh_stats(rod)[0] < 0.755 * whole
bpy.ops.object.mode_set(mode='OBJECT')
# crumbs go, a piece that was really cut off stays, whatever its size
bm = bmesh.new()
sizes = [(4, 4, 4), (0.1, 0.1, 0.1), (0.1, 0.1, 0.1), (0.5, 0.5, 0.5), (0.5, 0.5, 1e-6)]
for i, size in enumerate(sizes):
    bmesh.ops.create_cube(bm, size=1, matrix=Matrix.Translation((5 * i, 0, 0)) @ Matrix.Diagonal((*size, 1)))
bits = bpy.data.meshes.new("bits")
bm.to_mesh(bits)
cut_faces = [k // 6 in (2, 3) for k in range(30)]  # the second small cube and the bigger one are all cut faces
for folded, left in ((False, [0, 1, 2, 3]), (True, [0, 1])):
    me = bits.copy()
    new = sd.drop_crumbs(me, cut_faces, 1.0, 5.0, folded)
    there = sorted({round(p.center.x / 5) for p in me.polygons})
    print("CRUMBS", folded, there, len(new), sum(new))
    assert there == left and len(new) == len(me.polygons) == 6 * len(left) and sum(new) == (0 if folded else 12)
# -- Draw On: a plane of its own, facing you or turned with the 3D cursor ------------------------
from types import SimpleNamespace as Bag
scene = bpy.context.scene
scene.cursor.location, scene.cursor.rotation_euler = (0.1, -0.2, 0.3), (0.5, 0.3, 0.2)
looking = (Matrix.Translation((5, -6, 4)) @ Matrix.Rotation(0.7, 4, 'Z') @ Matrix.Rotation(1.1, 4, 'X')).inverted()
seen = Bag(scene=scene, region_data=Bag(view_matrix=looking))
by_view, by_cursor, ground = (sd.set_plane(seen, k) for k in ('VIEW', 'CURSOR', 'GROUND'))
assert [tuple(v) for v in ground] == [(0, 0, 0), (0, 0, 1), (1, 0, 0)]
for (o, n, x), m in ((by_view, looking.inverted()), (by_cursor, scene.cursor.matrix)):
    assert (o - scene.cursor.location).length < 1e-6 and (n - m.col[2].xyz).length < 1e-6 and (x - m.col[0].xyz).length < 1e-6
assert sd.edit_result('AUTO', -1, False, None) == 'ADD' and sd.edit_result('AUTO', -1, False, None, True) == 'CUT'
assert sd.edit_result('AUTO', 1, False, None, True) == sd.edit_result('AUTO', -1, True, None, True) == 'JOIN'
flush = (Vector((0, 0, 1)), Vector((0, 0, 1)), Vector((1, 0, 0)))  # right on the cube's top
def on_plane(plane, height, attach='CUT', **kw):
    fresh_cube()
    ob = bpy.context.active_object
    for o in list(bpy.data.objects):
        if o is not ob:
            bpy.data.objects.remove(o)
    assert sd.selected_object(bpy.context) is ob
    _res, now = run(middle, height, attach=attach, target=ob.name, plane=plane, **kw)
    assert now is (ob if attach in {'JOIN', 'CUT'} else now)
    return ob
bpy.ops.object.mode_set(mode='OBJECT') if bpy.context.mode != 'OBJECT' else None
for what, plane, height, kw, want in (
        ("cut away from you", by_view, -0.5, {}, 7.5), ("cut towards you", by_view, 0.5, {}, 7.5),
        ("cut both ways", by_cursor, 0.25, dict(symmetric=True), 7.5),
        ("cut right through", flush, -5, {}, 6.0), ("flush with a face", flush, -0.5, {}, 7.5),
        ("a groove, whatever the floor", flush, -5, dict(wall=0.1, floor=0.3), 8 - 2 * 0.36),
        ("join", ((0, 0, 0), (0, 0, 1), (1, 0, 0)), 3, dict(attach='JOIN'), 10.0),
        ("join, flush with a face", flush, 0.5, dict(attach='JOIN'), 8.5)):
    ob = on_plane(plane, height, **kw)
    print("PLANE", what, volume(ob), [m.solver for m in ob.modifiers])
    assert abs(volume(ob)[0] - want) < 2e-4 and volume(ob)[1]
    if kw.get("attach") == 'JOIN':
        assert not ob.modifiers and len(ob.data.polygons) < 14  # (14 is two separate boxes)
# its outline can be edited, and the cut turned round (it isn't into a surface)
ob = on_plane(by_view, -0.5)
cutter = ob.modifiers[0].object
d = sd.load_outline(cutter)
assert d["free_cut"] and not d["cut"] and not d["sink"] and cutter.parent is ob and cutter.display_type == 'WIRE'
fake = type("F", (), {"d": d, "ob": cutter})()
sd.VIEW3D_OT_shape_draw_edit._set_height(fake, 0.4)
assert d["height"] == 0.4 and sd.outline_extra(d)["free_cut"]
sd.rebuild_from_outline(cutter, d)
assert abs(volume(ob)[0] - 7.6) < 2e-4 and sd.outline_owner(ob) is cutter
ob = on_plane(by_view, 0.5, attach='PARENT')
assert ob.children and not ob.modifiers and volume(ob)[0] == 8.0
# nothing selected: an object of its own
bpy.ops.object.select_all(action='DESELECT')
assert sd.selected_object(bpy.context) is None
_res, alone = run(middle, 0.5, attach='CUT', plane=by_view)
turned = alone.matrix_world.to_3x3()
assert alone.parent is None and (turned.col[2] - by_view[1]).length < 1e-5 and (turned.col[0] - by_view[2]).length < 1e-5
assert volume(alone) == (0.5, True) and not sd.load_outline(alone)["free_cut"]
# Edit Mode: push to cut, pull to join, and a part of its own where it doesn't reach the mesh
for what, plane, height, kw, want in (
        ("cut", by_view, -0.5, {}, (7.5, True, True, 2)), ("flush cut", flush, -0.5, {}, (7.5, True, True, 1)),
        ("flush join", flush, 0.5, {}, (8.5, True, True, 1)), ("join", ground, 3, {}, (10.0, True, True, 1)),
        ("through, both ways", ground, 3, dict(edit='CUT', symmetric=True), (6.0, True, True, 1)),
        ("out of reach", (Vector((0, 0, 5)), *flush[1:]), -0.5, {}, (8.5, True, True, 2)),
        ("a cut out of reach", (Vector((0, 0, 5)), *flush[1:]), -0.5, dict(edit='CUT'), (8.0, True, True, 1))):
    cube = edit_cube()
    edit(cube, middle, height, target="", plane=plane, **kw)
    print("PLANE_EDIT", what, mesh_stats(cube))
    assert mesh_stats(cube) == want, want
bpy.ops.object.mode_set(mode='OBJECT')
# a file saved with Draw on Surfaces off (0.5 and before) opens drawing on the ground
s = scene.shape_draw
assert s.draw_on == 'SURFACE'
s.on_surface = False
sd._on_load()
assert s.draw_on == 'GROUND' and s.on_surface
s.draw_on = 'VIEW'
sd._on_load()
assert s.draw_on == 'VIEW'
s.draw_on = 'SURFACE'

# The drawing itself, with a made-up view and mouse (background Blender has neither)


class Shapes(list):
    def add(self):
        self.append(Bag(points=Shapes()))
        return self[-1]


class Camera:
    """What view3d_utils reads of a 3D view 1000 x 800 pixels big, looking from `eye` at `at`."""
    def __init__(self, eye, at=(0, 0, 0), ortho=0.0, up='Y'):
        way = Vector(at) - Vector(eye)
        self.turned = Matrix.Translation(eye) @ way.to_track_quat('-Z', up).to_matrix().to_4x4()
        self.view_matrix = self.turned.inverted()
        self.is_perspective, self.view_perspective = not ortho, 'ORTHO' if ortho else 'PERSP'
        n, f, a = 0.1, 100.0, 1000 / 800
        if ortho:  # `ortho` is how high the view is
            rows = ((2 / (ortho * a), 0, 0, 0), (0, 2 / ortho, 0, 0), (0, 0, -2 / (f - n), -(f + n) / (f - n)), (0, 0, 0, 1))
        else:
            rows = ((2 / a, 0, 0, 0), (0, 2, 0, 0), (0, 0, -(f + n) / (f - n), -2 * f * n / (f - n)), (0, 0, -1, 0))
        self.perspective_matrix = Matrix(rows) @ self.view_matrix


class Hand:
    """The drawing operator, driven by hand: every method of it is the real one but the last two."""
    def __init__(self, camera, **props):
        rna = bpy.ops.view3d.shape_draw.get_rna_type().properties
        for q in rna:
            if q.type == 'COLLECTION':
                setattr(self, q.identifier, Shapes())
            elif q.type != 'POINTER':
                setattr(self, q.identifier, tuple(q.default_array) if getattr(q, "is_array", False) else q.default)
        for k, v in props.items():
            setattr(self, k, v)
        self.said, self.header, self.done = [], "", False
        area = Bag(type='VIEW_3D', tag_redraw=lambda: None, header_text_set=lambda s: setattr(self, "header", s or ""))
        self.context = Bag(
            scene=scene, view_layer=bpy.context.view_layer, mode=bpy.context.mode, region=Bag(width=1000, height=800),
            region_data=camera, area=area, space_data=area, workspace=Bag(status_text_set=lambda s: None),
            window_manager=Bag(modal_handler_add=lambda op: None), visible_objects=bpy.context.visible_objects,
            evaluated_depsgraph_get=bpy.context.evaluated_depsgraph_get,
            objects_in_mode_unique_data=[o for o in bpy.context.view_layer.objects if o.mode == 'EDIT'])
        self.mouse = (500, 400)

    def report(self, _kind, text):
        self.said.append(text)

    def _take_up_tool(self, context):
        pass  # (no toolbar without a window: ui_events_test.py tries it)

    def _finish(self, context):
        self._cleanup(context)
        self.done = True
        return {'FINISHED'}

    def ev(self, t, v='PRESS', mouse=None, start=False, ctrl=True):
        self.mouse = mouse or self.mouse
        e = Bag(type=t, value=v, mouse_region_x=self.mouse[0], mouse_region_y=self.mouse[1], ctrl=ctrl, shift=False,
                alt=False, oskey=False)
        return self.invoke(self.context, e) if start else self._modal(self.context, e)

    def click(self, x, y, start=False):
        self.ev('LEFTMOUSE', mouse=(x, y), start=start)
        if not self.done:
            self.ev('LEFTMOUSE', 'RELEASE')

    def rect(self, a, b):
        scene.shape_draw.mode = 'RECT'
        self.click(*a, start=True)
        self.click(*b)
        return self


for _k, _v in sd.VIEW3D_OT_shape_draw.__dict__.items():
    if _k not in Hand.__dict__ and _k not in {'bl_rna', 'properties', '__annotations__', '__doc__', '__module__'}:
        setattr(Hand, _k, _v)
fresh_cube()
box = bpy.context.active_object
bpy.context.view_layer.update()
scene.cursor.location, scene.cursor.rotation_euler = (0.5, 0.2, 1.5), (0.3, -0.4, 0.5)
corner_view, side = Camera((6, -7, 5)), Camera((-6, -5, 7))
for draw_on, ortho in (('VIEW', 0), ('VIEW', 6), ('CURSOR', 0), ('CURSOR', 6), ('GROUND', 0)):
    s.draw_on = draw_on
    cam = Camera((6, -7, 5), ortho=ortho)
    h = Hand(cam).rect((300, 300), (650, 520))
    assert h.stage == 'EXTRUDE' and h.free_plane and h.smap is None and h.locked_target == box.name and not h.said, h.said
    o, n, x = h.plane
    want = cam.turned if draw_on == 'VIEW' else scene.cursor.matrix if draw_on == 'CURSOR' else Matrix()
    assert (n - want.col[2].xyz).length < 1e-5 and (x - want.col[0].xyz).length < 1e-5
    assert abs((o - (scene.cursor.location if draw_on != 'GROUND' else Vector())).dot(n)) < 1e-5
    # every corner is where it was clicked
    spots = [h._to_px(h.context, h._to_world(q["co"])) for q in h.pts]
    assert min((p - Vector((300, 300))).length for p in spots) < 0.1 and min((p - Vector((650, 520))).length for p in spots) < 0.1
    h.ev('MOUSEMOVE', '', (650, 620))
    up = h.cur_height
    assert up > 0.05, up
    # turning the view, zooming, or straight on and then not: the height stays, and goes on from there
    for cam in (side, Camera((3, -3, 3)), Camera((0.5, 0.2, 9), at=(0.5, 0.2, 0)), Camera((6, -7, 5), ortho=9)):
        h.context.region_data = cam
        h.ev('MOUSEMOVE', '', (430, 350))
        assert abs(h.cur_height - up) < 1e-4, (h.cur_height, up)
        h.ev('MOUSEMOVE', '', (430, 351))
        assert 0 < abs(h.cur_height - up) < 0.2, (h.cur_height, up)
        h.ev('MOUSEMOVE', '', (430, 350))
    h.ev('LEFTMOUSE')
    assert h.done and not sd._RUNNING[0]
    print("DRAW_ON", draw_on, "ortho" if ortho else "perspective", round(up, 3))
# the height never jumps while the mouse moves, however near to straight down the view is
s.draw_on = 'GROUND'
for lean in (0, 1, 2.5, 4, 8):
    h = Hand(Camera((0.01, -lean, 9))).rect((600, 480), (700, 560))
    was, steps = h.cur_height, []
    for k in range(1, 300):
        h.ev('MOUSEMOVE', '', (700, 560 - 2 * k if k < 150 else 260 + 2 * (k - 150)))
        steps.append(abs(h.cur_height - was))
        was = h.cur_height
    usual = sorted(steps)[len(steps) // 2]
    print("SMOOTH", lean, round(usual, 4), round(max(steps), 4))
    assert usual > 0 and max(steps) < 1.0, (lean, usual, max(steps))
    h.ev('ESC')
# on a surface, it's the face under the mouse (and the ground off it)
s.draw_on = 'SURFACE'
h = Hand(Camera((0.5, -1, 9), at=(0.5, -1, 0), ortho=8)).rect((430, 480), (470, 520))
assert not h.free_plane and h.locked_target == box.name and h.plane[1].z > 0.999 and abs(h.plane[0].z - 1) < 1e-5
h.ev('ESC')
h = Hand(Camera((0.5, -1, 9), at=(0.5, -1, 0), ortho=8)).rect((800, 100), (900, 200))
assert not h.free_plane and not h.locked_target and abs(h.plane[0].z) < 1e-6
h.ev('ESC')
# a cut on a plane of its own goes whichever way it's pulled, and says what it cuts
s.draw_on = 'VIEW'
h = Hand(corner_view, attach='CUT', use_wall=True, floor=0.1).rect((300, 300), (650, 520))
h.ev('MOUSEMOVE', '', (650, 560))
assert h.cur_height > 0 and "Cut from Cube" in h.header and not h._floored(), h.header
h.ev('MOUSEMOVE', '', (650, 400))
assert h.cur_height < 0
h.ev('B')
assert h.cur_symmetric
h.ev('ESC')
box.select_set(False)
h = Hand(corner_view, attach='CUT').rect((300, 300), (650, 520))
h.ev('MOUSEMOVE', '', (650, 560))
assert not h.locked_target and "Nothing selected to cut" in h.header, h.header
h.ev('ESC')
# where the plane can't be reached it says so, and drawing goes on from a better one
for draw_on, cam, word in (('GROUND', Camera((0, -9, 0), ortho=8, up='Y'), "ground"),
                           ('GROUND', Camera((0, -9, 1), at=(0, 0, 4)), "ground"),
                           ('SURFACE', Camera((4, -9, 0), at=(4, 0, 0), ortho=1), "ground"),
                           ('VIEW', Camera((0, -9, 0), at=(0, -20, 0)), "behind you")):
    s.draw_on, s.mode = draw_on, 'OUTLINE'
    h = Hand(cam)
    h.click(500, 400, start=True)
    assert h.plane is None and not h.pts and len(h.said) == 1 and word in h.said[0], (draw_on, h.said)
    s.draw_on, h.context.region_data = 'VIEW', corner_view
    for x, y in ((300, 300), (600, 300), (600, 500), (300, 300)):
        h.click(x, y)
    assert h.stage == 'EXTRUDE' and len(h.pts) == 3 and len(h.said) == 1
    h.ev('ESC')
# in Edit Mode it's the mesh being edited, pushed to cut and pulled to join
box.select_set(True)
bpy.ops.object.mode_set(mode='EDIT')
h = Hand(corner_view).rect((300, 300), (650, 520))
h.ev('MOUSEMOVE', '', (650, 560))
assert h.header.endswith("Join") and not h.locked_target, h.header
h.ev('MOUSEMOVE', '', (650, 400))
assert h.header.endswith("Cut"), h.header
h.ev('ESC')
bpy.ops.object.mode_set(mode='OBJECT')
s.draw_on, s.mode = 'SURFACE', 'OUTLINE'
scene.cursor.location, scene.cursor.rotation_euler = (0, 0, 0), (0, 0, 0)

# off and on again leaves nothing of it behind
sd.unregister()
assert sd._on_change not in bpy.app.handlers.depsgraph_update_post and not sd._CAGES and not sd._WRAPS
sd.register()
sd.unregister()

print("ALL_OK")
