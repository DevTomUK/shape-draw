"""Headless Blender test: registers the add-on and builds shapes via execute().
Run: blender --background --factory-startup --python tests/headless_test.py"""
import math, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bpy
import bmesh
from mathutils import Vector
import shape_draw as sd
sd.register()
print("REGISTER_OK")

def run(points, height, output='MESH', bevel=0.0, normal=(0, 0, 1), free_only=False, attach='OFF', target='', origin=(0, 0, 0), taper=1.0, symmetric=False, wrap=True, fillet=0.0, method='WALK', rings=(), surface_material='', text=None, wall=0.0, floor=0.0, repeat=None):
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
    f.plane_origin, f.plane_normal, f.plane_xaxis = origin, normal, (1, 0, 0)
    f.height, f.output, f.bevel, f.bevel_segments, f.resolution = height, output, bevel, 2, 12
    f.bevel_free_only = free_only
    f.attach, f.target = attach, target
    f.taper, f.symmetric = taper, symmetric
    f.wrap, f.wrap_detail, f.fillet, f.fillet_segments = wrap, 32, fillet, 4
    f.wrap_method = method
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
    bpy.ops.mesh.primitive_cube_add(size=2)  # top face at z=1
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

print("ALL_OK")
