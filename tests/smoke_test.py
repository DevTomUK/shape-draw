"""Pure-logic checks without Blender. Run: python tests/smoke_test.py"""
import math, os, sys, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
bpy = types.ModuleType("bpy")
bpy.types = types.SimpleNamespace(PropertyGroup=object, Operator=object, Panel=object, WorkSpaceTool=object, Menu=object,
                            VectorFont=object)
_p = lambda *a, **k: None
bpy.props = types.SimpleNamespace(**{n: _p for n in ["StringProperty", "EnumProperty", "BoolProperty", "IntProperty",
    "FloatProperty", "FloatVectorProperty", "PointerProperty", "CollectionProperty"]})
sys.modules["bpy"] = bpy
sys.modules["bpy.props"] = bpy.props
import shape_draw as sd

assert sd.snap_value(0.37, 0.25) == 0.25
assert sd.snap_value(0.38, 0.25) == 0.5
x, y = sd.snap_angle((0, 0), (1, 0.1))
assert abs(y) < 1e-9 and abs(x - (1 + 0.01) ** 0.5) < 1e-9
c = lambda xy: {"co": xy, "h_in": xy, "h_out": xy, "smooth": False}
sq = [c((0, 0)), c((1, 0)), c((1, 1)), c((0, 1))]
s = sd.sample_outline(sq, 12)
assert len(s) == 4 and all(p[1] for p in s)
assert sd.signed_area([p[0] for p in s]) == 1.0
smooth = dict(c((1, 0)), h_in=(1, -0.5), h_out=(1, 0.5), smooth=True)
s2 = sd.sample_outline([c((0, 0)), smooth, c((0, 1))], 8)
assert len(s2) == 3 + 7 + 7, len(s2)
assert sd.bounds_center([(0, 0), (2, 4)]) == (1, 2)
assert len(sd.dedupe_ring([((0, 0), 1, 0), ((0, 0), 1, 0), ((1, 0), 1, 0), ((0, 0), 1, 0)])) == 2
assert abs(sd.segment_length(c((0, 0)), c((3, 4))) - 5) < 1e-9
assert sd.segment_midpoint(c((0, 0)), c((2, 4))) == (1, 2)
k = 0.5523  # cubic quarter circle, radius 1
qa = dict(c((1, 0)), h_out=(1, k), smooth=True)
qb = dict(c((0, 1)), h_in=(k, 1), smooth=True)
assert abs(sd.segment_length(qa, qb) - math.pi / 2) < 1e-3, sd.segment_length(qa, qb)
mx, my = sd.segment_midpoint(qa, qb)
assert abs(math.hypot(mx, my) - 1) < 1e-3
px, py = sd.point_at_length((1, 1), (1, 9), 2.5)
assert abs(px - 1) < 1e-9 and abs(py - 3.5) < 1e-9
assert sd.point_at_length((0, 0), (0, 0), 2) == (2, 0)
qx, qy = sd.point_at_length((0, 0), (3, 4), 10)
assert abs(qx - 6) < 1e-9 and abs(qy - 8) < 1e-9
assert sd.lock_to_axis((1, 1), (5, 1.3)) == ((5, 1), 'X')
assert sd.lock_to_axis((1, 1), (0.8, -3)) == ((1, -3), 'Y')
assert sd.lock_to_axis((0, 0), (2, 1)) == ((2, 1), None)
assert sd.lock_to_axis((0, 0), (0, 0)) == ((0, 0), None)
r = sd.rect_points((1, 1), (3, 2))
assert [q["co"] for q in r] == [(1, 1), (3, 1), (3, 2), (1, 2)] and not any(q["smooth"] for q in r)
sq = sd.rect_points((0, 0), (-2, 0.5), square=True)
assert [q["co"] for q in sq] == [(0, 0), (-2, 0), (-2, 2), (0, 2)]
ci = sd.circle_points((1, 1), 2)
assert all(q["smooth"] for q in ci) and abs(sd.signed_area([q["co"] for q in ci]) - 8) < 1e-9
quarter = sd.segment_length(ci[0], ci[1])
assert abs(quarter - math.pi) < 2e-3, quarter  # a quarter of a radius-2 circle
# re-edit helpers: splitting a curve keeps its shape
a, b = ci[0], ci[1]
a2, mid, b2 = sd.split_segment(a, b, 0.5)
assert mid["smooth"] and abs(math.dist(mid["co"], (1, 1)) - 2) < 1e-3
before = sd.segment_length(a, b)
after = sd.segment_length(a2, mid) + sd.segment_length(mid, b2)
assert abs(before - after) < 1e-3, (before, after)
s1, m1, e1 = sd.split_segment(c((0, 0)), c((4, 0)), 0.25)
assert m1["co"] == (1.0, 0.0) and not m1["smooth"]
sp = sd.smooth_point(c((0, 0)), c((1, 1)), c((2, 0)))
assert sp["smooth"] and abs(sp["h_in"][1] - 1) < 1e-9 and sp["h_in"][0] < 1 < sp["h_out"][0]
assert sd.corner_point(sp)["h_in"] == (1, 1)
assert sd.outline_ok([c((0, 0)), c((1, 0)), c((0, 1))]) and not sd.outline_ok([c((0, 0)), c((1, 0))])
spans = sd.dash_spans(100, 7, 5)
assert spans[0] == (0.0, 0.07) and abs(spans[1][0] - 0.12) < 1e-9 and spans[-1][1] <= 1.0 and len(spans) == 9
assert sd.dash_spans(0) == [] and sd.dash_spans(3) == [(0.0, 1.0)]
# 0.3: the shape library
opts = types.SimpleNamespace(sides=6, star_points=5, teeth=12, petals=6, star_inner=0.5, tooth_depth=0.18,
                             petal_depth=0.35, thickness=0.33, slant=0.25, top_width=0.5, arrow_shaft=0.4,
                             corner_radius=0.25)
def area_of(pts, res=64):
    return abs(sd.signed_area([q[0] for q in sd.dedupe_ring(sd.sample_outline(pts, res))]))
for mode, (_name, _icon, family, count, amount, _tip) in sd.SHAPES.items():
    if family == 'OUTLINE' or mode == 'TEXT':  # text needs Blender's fonts: headless test
        continue
    for a, b in (((0, 0), (2, 1)), ((1, 1), (-1, -2))):
        if family == 'BOX':
            pts = sd.box_shape(mode, a, b, opts)
        elif family == 'ARROW':
            pts = sd.arrow_points(a, b, opts.arrow_shaft)
        else:
            pts = sd.radial_shape(mode, a, math.dist(a, b), math.atan2(b[1] - a[1], b[0] - a[0]), opts)
        assert sd.outline_ok(pts), mode
        assert all(math.isfinite(v) for q in pts for k in ("co", "h_in", "h_out") for v in q[k]), mode
        assert area_of(pts) > 0.05, (mode, area_of(pts))
    assert count is None or count in sd.COUNT_LABEL, mode
    assert amount is None or amount in sd.AMOUNT_LABEL, mode
    assert sd.MODE_HINTS[mode]
in_menu = [m for _t, ms in sd.SHAPE_MENU for m in ms]
assert sorted(in_menu) == sorted(sd.SHAPES), set(sd.SHAPES) ^ set(in_menu)
assert len(sd.star_points((0, 0), 1, 0, 7, 0.5)) == 14
assert len(sd.polygon_points((0, 0), 1, 0, 9)) == 9
hexa = sd.polygon_points((0, 0), 1, math.pi / 2, 6)
assert abs(hexa[0]["co"][0]) < 1e-9 and abs(hexa[0]["co"][1] - 1) < 1e-9  # a corner faces the mouse
g = area_of(sd.gear_points((0, 0), 1, 0, 12, 0.2))
assert math.pi * 0.8 ** 2 < g < math.pi, g
f = sd.flower_points((0, 0), 1, 0, 6, 0.35)
far = max(math.hypot(*sd.cubic(f[i]["co"], f[i]["h_out"], f[(i + 1) % 6]["h_in"], f[(i + 1) % 6]["co"], 0.5))
          for i in range(6))
assert abs(far - 1) < 1e-6, far  # petals reach the radius
semi = sd.semicircle_points((0, 0), 1, math.pi / 2)
assert abs(area_of(semi) - math.pi / 2) < 2e-3, area_of(semi)
assert abs(area_of(sd.box_shape('ELLIPSE', (0, 0), (4, 2), opts)) - math.pi * 2) < 1e-2
# rounded corners
sq4 = sd.rect_points((0, 0), (2, 2))
assert sd.can_fillet(sq4[3], sq4[0], sq4[1]) and not sd.can_fillet(c((0, 0)), c((1, 0)), c((2, 0)))
t1, t2 = sd.fillet_corner(sq4[3], sq4[0], sq4[1], 0.5)
assert math.dist(t1["co"], (0, 0.5)) < 1e-9 and math.dist(t2["co"], (0.5, 0)) < 1e-9 and t1["smooth"] and t2["smooth"]
mx, my = sd.cubic(t1["co"], t1["h_out"], t2["h_in"], t2["co"], 0.5)
assert abs(math.dist((mx, my), (0.5, 0.5)) - 0.5) < 1e-3  # on the arc around the corner's centre
rr = sd.fillet_points(sq4, 0.5)
assert len(rr) == 8 and abs(area_of(rr) - (4 - (4 - math.pi) * 0.25)) < 1e-3, area_of(rr)
assert len(sd.fillet_points(sq4, 0.5, only={2})) == 5
slot = sd.box_shape('SLOT', (0, 0), (2, 1), opts)
assert len(slot) == 6 and abs(area_of(slot) - (2 - (4 - math.pi) * 0.25)) < 1e-3, (len(slot), area_of(slot))
huge = sd.fillet_points(sq4, 50)  # capped at half of each edge: a circle
assert len(huge) == 4 and abs(area_of(huge) - math.pi) < 1e-2
assert sd.fillet_corner(c((0, 0)), c((1, 0)), c((2, 0)), 1) == [c((1, 0))]
# extrude rings
assert sd.extrude_rings(2) == [(0.0, 1.0, 0.0), (2, 1.0, 0.0)]
assert sd.extrude_rings(-2, 0.5) == [(0.0, 1.0, 0.0), (-2, 0.5, 0.0)]
assert sd.extrude_rings(2, 1.0, True) == [(-2, 1.0, 0.0), (2, 1.0, 0.0)]
assert sd.extrude_rings(-2, 0.0, True) == [(-2, 0.0, 0.0), (0.0, 1.0, 0.0), (2, 0.0, 0.0)]
# base fillet: a quarter-round skirt from (offset r, z 0) up to (0, r), then the wall
fr = sd.extrude_rings(2, 1.0, False, 0.5, 4)
assert len(fr) == 6 and fr[0] == (0.0, 1.0, 0.5) and abs(fr[4][0] - 0.5) < 1e-9 and abs(fr[4][2]) < 1e-9
assert all(abs(math.hypot(0.5 - off, 0.5 - z) - 0.5) < 1e-9 for z, _sc, off in fr[:5])  # on the arc
cr = sd.extrude_rings(-1, 1.0, False, 0.25, 2)  # a cut: the skirt goes down, rounding the hole's edge
assert cr[0] == (0.0, 1.0, 0.25) and cr[2][0] < 0 and cr[-1] == (-1, 1.0, 0.0)
assert sd.extrude_rings(0.1, 1.0, False, 5.0)[-2][0] <= 0.1  # never taller than the shape
assert len(sd.extrude_rings(1, 1.0, True, 0.5)) == 2       # both ways: no surface to fillet
# wrapping helpers
sq_s = [((0, 0), True, False), ((4, 0), True, False), ((4, 4), True, False), ((0, 4), True, False)]
rs = sd.resample_ring(sq_s, 1.0)
assert len(rs) == 16 and sum(1 for q in rs if not q[2]) == 4
mit = sd.ring_miters([(0, 0), (1, 0), (1, 1), (0, 1)])
assert all(abs(abs(mx) - 1) < 1e-9 and abs(abs(my) - 1) < 1e-9 for mx, my in mit) and mit[0] == (-1.0, -1.0)
assert sd.point_in_poly((0.5, 0.5), [(0, 0), (1, 0), (1, 1), (0, 1)])
assert not sd.point_in_poly((1.5, 0.5), [(0, 0), (1, 0), (1, 1), (0, 1)])
fp = sd.fill_points([(0, 0), (4, 0), (4, 4), (0, 4)], 1.0)
assert sorted(fp) == [(x, y) for x in (1.0, 2.0, 3.0) for y in (1.0, 2.0, 3.0)], fp
assert sd.fill_points([(0, 0), (4, 0), (4, 4), (0, 4)], 0) == []
# option keys
ev = lambda t, shift=False, value='PRESS': types.SimpleNamespace(type=t, shift=shift, value=value)
assert sd.option_key(ev('WHEELUPMOUSE')) == ('COUNT', 1)
assert sd.option_key(ev('WHEELDOWNMOUSE', True)) == ('AMOUNT', -1)
assert sd.option_key(ev('LEFT_BRACKET')) == ('AMOUNT', -1) and sd.option_key(ev('NUMPAD_PLUS')) == ('COUNT', 1)
assert sd.option_key(ev('A')) == (None, 0) and sd.option_key(ev('EQUAL', value='RELEASE')) == (None, 0)
# crossing edges
assert sd.ring_crossings([(0, 0), (1, 0), (1, 1), (0, 1)]) == set()
assert sd.ring_crossings([(0, 0), (1, 1), (1, 0), (0, 1)]) == {0, 2}  # a bow tie
assert sd.ring_crossings([(0, 0), (2, 0), (1, 1), (1, -1)], closed=False) == {0, 2}
assert len(sd.resample_ring([((0, 0), True, False), ((4, 0), True, False)], 1.0, closed=False)) == 5
# cap filling (row by row) matches the brute-force inside + distance test exactly
def brute_fill(poly, sp):
    xs = [q[0] for q in poly]; ys = [q[1] for q in poly]; out = []
    for i in range(math.floor(min(xs) / sp), math.ceil(max(xs) / sp) + 1):
        for j in range(math.floor(min(ys) / sp), math.ceil(max(ys) / sp) + 1):
            q = (i * sp, j * sp)
            if sd.point_in_poly(q, poly) and sd._dist_to_ring(q, poly) > sp * 0.45:
                out.append(q)
    return sorted(out)
for pts in (sd.star_points((0.13, 0.07), 1, 1.3, 5, 0.4), sd.gear_points((0, 0), 1, 0.2, 15, 0.25),
            sd.box_shape('CHANNEL', (0, 0), (2, 1.5), opts), sd.flower_points((0, 0), 1, 0, 6, 0.4)):
    ring = [q[0] for q in sd.dedupe_ring(sd.sample_outline(pts, 12))]
    sp = sd.wrap_spacing_xy(ring, 24)
    ring = [q[0] for q in sd.resample_ring([(q, True, False) for q in ring], sp)]
    assert sorted(sd.fill_points(ring, sp)) == brute_fill(ring, sp)
# handles: a curve, a corner with Alt, and a corner whose next edge curves its own way
pt = c((1, 1))
pulled = sd.pull_handles(pt, (2, 1))
assert pulled == {"co": (1, 1), "h_in": (0, 1), "h_out": (2, 1), "smooth": True}
sharp = sd.pull_handles(pt, (2, 1), alt=True)
assert sharp == {"co": (1, 1), "h_in": (0, 1), "h_out": (1, 1), "smooth": False} == sd.straight_on(pulled)
own = sd.pull_handles(pulled, (1, 3), alt=True, again=True)
assert own == {"co": (1, 1), "h_in": (0, 1), "h_out": (1, 3), "smooth": False}
assert sd.pull_handles(sharp, (1, 3), again=True)["h_in"] == (1, -1)  # without Alt: a smooth curve again
assert sd.straight_on(pt) is pt and not sd.curved(pt) and sd.curved(sharp) and sd.curved(pulled)
assert sd.outline_ok([pt, dict(sharp, co=(3, 1), h_out=(3, 1), h_in=(2, 3))]) and not sd.outline_ok([pt, pt])
assert sd.segment_is_straight(sharp, c((4, 4))) and not sd.segment_is_straight(c((0, 0)), sharp)
print("SMOKE_OK")
