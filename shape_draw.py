# SPDX-License-Identifier: GPL-3.0-or-later
"""Shape Draw: click out a 2D outline (with optional bezier curves) on the
ground or on a surface, then pull it up into a solid mesh in one go.

Use it from the toolbar ("Draw Shape" tool) or Add menu > Draw Shape.

Drawing:
  LMB click          add a sharp corner
  LMB drag           add a smooth point, dragging pulls out its curve handles
  Alt                a sharp corner after a curve: held while dragging or at the next click,
                     the next edge leaves the point straight (drag the last point again
                     with Alt to curve that edge its own way)
  click first point  close the outline (or Enter / Space)
  type a number      exact length for the next edge, aimed with the mouse
                     (Enter / click places it, Esc stops typing)
  Shift              lock the new edge to 15 degree steps
  Ctrl               turn grid snapping off while held (edges still lock onto
                     the X / Y axis when nearly lined up; "Lock to Axis" turns that off)
  Backspace / Ctrl+Z remove the last point
  P / R / C          switch to outline / rectangle / circle (any time with the tool active)
  Q                  every shape: polygons, stars, cogs, slots, brackets, arrows...
  Esc / RMB          cancel
  Near a corner, edge middle or edge of the face you're drawing on, points snap onto it.
  On another object the shape wraps onto it, round curves and over edges (Wrap to Surface:
  Wrap or Project); Base Fillet rounds its foot. Red edges cross: the mesh would overlap itself.
Box shapes (rectangle, rounded rectangle, slot, ellipse, triangles, brackets, heart...):
  click or drag      corner to corner (Shift: square)
Round shapes (circle, polygon, star, cog, flower, semicircle) and the arrow:
  click, then click or drag   centre, then size; the shape turns to face the mouse
                     (Shift: upright; type a number for an exact radius / length)
  wheel / + -        sides, points, teeth or petals
  Shift+wheel / [ ]  depth, thickness, corner radius...
Extruding:
  move mouse         set the height (snaps to the grid step)
  type a number      exact height (Backspace edits, - flips)
  B                  both ways from the drawing
  wheel / [ ]        taper the far end (0% comes to a point)
  LMB / Enter        finish
  RMB                back to drawing
Edit Mode (its own Draw Shape tool in the toolbar, or its Add menu):
  the shape goes straight into the mesh: pull it out to join, push it in to cut (or set it to
  Join, Cut or Separate), and its faces are left selected
Edit Outline (E over a shape with the tool active, the tool header, or the Object / right-click menu):
  drag a point / handle      move it (Alt on a handle makes a corner there, each side on its own)
  click an edge              add a point there, keeping the curve's shape
  V / double-click a point   switch it between corner and curve
  F                          round the corner under the mouse (or every corner): move or type the radius
  X / Delete over a point    remove it
  H                          change the height (move up / down or type a number; B, wheel as above)
  Enter / Space              keep the changes, Esc puts everything back
"""

bl_info = {
    "name": "Shape Draw",
    "author": "DevTomUK",
    "version": (0, 6, 1),
    "blender": (4, 2, 0),
    "location": "3D View > Toolbar > Draw Shape, or Add > Draw Shape",
    "description": "Click out an outline with curved edges, then pull it into a mesh",
    "category": "Add Mesh",
}

import math
import os
import time

import bpy

try:  # ships with Blender; the pure-Python fallbacks below keep the smoke test free of it
    import numpy as np
except ImportError:  # pragma: no cover
    np = None
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty,
                       FloatProperty, FloatVectorProperty, IntProperty,
                       PointerProperty, StringProperty)

try:  # only available inside Blender; the smoke test stubs bpy alone
    import blf
    import bmesh
    import gpu
    from bpy_extras import view3d_utils
    from gpu_extras.batch import batch_for_shader
    from mathutils import Matrix, Vector, geometry
    from mathutils.bvhtree import BVHTree
    from mathutils.kdtree import KDTree
except ImportError:  # pragma: no cover
    pass


# ---------------------------------------------------------------------------
# Pure 2D maths (no bpy): points are (x, y) tuples
# ---------------------------------------------------------------------------

def snap_value(v, step):
    if step <= 0:
        return v
    return round(v / step) * step


def snap_angle(origin, target, step_deg=15.0):
    """Rotate target around origin onto the nearest step_deg direction."""
    dx, dy = target[0] - origin[0], target[1] - origin[1]
    length = math.hypot(dx, dy)
    if length < 1e-9:
        return target
    step = math.radians(step_deg)
    ang = round(math.atan2(dy, dx) / step) * step
    return (origin[0] + math.cos(ang) * length, origin[1] + math.sin(ang) * length)


def lock_to_axis(origin, target, tol_deg=8.0):
    """Pull target onto the grid X or Y axis through origin when the edge is
    within tol_deg of it. Returns (point, 'X' / 'Y' / None)."""
    dx, dy = target[0] - origin[0], target[1] - origin[1]
    if math.hypot(dx, dy) < 1e-9:
        return target, None
    ang = math.degrees(math.atan2(abs(dy), abs(dx)))  # 0 = along X, 90 = along Y
    if ang <= tol_deg:
        return (target[0], origin[1]), 'X'
    if ang >= 90.0 - tol_deg:
        return (origin[0], target[1]), 'Y'
    return target, None


def cubic(p0, p1, p2, p3, t):
    u = 1.0 - t
    a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
    return (a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
            a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1])


def _same(a, b, eps=1e-7):
    return abs(a[0] - b[0]) < eps and abs(a[1] - b[1]) < eps


def segment_is_straight(a, b):
    """a, b: point dicts with co / h_in / h_out. Straight when no handles pull."""
    return _same(a["h_out"], a["co"]) and _same(b["h_in"], b["co"])


def curved(p):
    """Does a handle of the point pull? (A corner can have them too, each its own way.)"""
    return p["smooth"] or not (_same(p["h_in"], p["co"]) and _same(p["h_out"], p["co"]))


def pull_handles(p, xy, alt=False, again=False):
    """The point p with its handles dragged out to xy: a smooth curve through it, or with `alt` a
    corner. A new one's next edge then leaves straight; one dragged `again` gets a handle of its
    own for the next edge, and the edge into it stays as it is."""
    co = tuple(p["co"])
    if alt and again:
        return dict(p, h_out=xy, smooth=False)
    return dict(p, h_in=(2 * co[0] - xy[0], 2 * co[1] - xy[1]), h_out=co if alt else xy,
                smooth=not alt and not _same(xy, co))


def straight_on(p):
    """p with the edge after it leaving straight, or p itself if it does already."""
    return p if _same(p["h_out"], p["co"]) else dict(p, h_out=tuple(p["co"]), smooth=False)


def sample_outline(points, resolution, closed=True):
    """Turn control points into a polyline.

    Returns a list of (xy, is_control, smooth) tuples. Straight segments add only
    their start point; curved ones add `resolution` samples.
    """
    out = []
    n = len(points)
    if n == 0:
        return out
    seg_count = n if closed else n - 1
    for i in range(n):
        a = points[i]
        out.append((tuple(a["co"]), True, a["smooth"]))
        if i >= seg_count:
            break
        b = points[(i + 1) % n]
        if segment_is_straight(a, b):
            continue
        res = max(2, int(resolution))
        for k in range(1, res):
            t = k / res
            out.append((cubic(a["co"], a["h_out"], b["h_in"], b["co"], t), False, True))
    return out


def signed_area(poly):
    area = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return area * 0.5


def dedupe_ring(samples, eps=1e-6):
    """Drop consecutive duplicates (including last == first)."""
    out = []
    for s in samples:
        if out and _same(out[-1][0], s[0], eps):
            continue
        out.append(s)
    while len(out) > 1 and _same(out[-1][0], out[0][0], eps):
        out.pop()
    return out


def bounds_center(poly):
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return ((min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5)


def segment_length(a, b, steps=48):
    """Length of the edge from point a to point b (arc length when curved)."""
    if segment_is_straight(a, b):
        return math.dist(a["co"], b["co"])
    total, prev = 0.0, a["co"]
    for k in range(1, steps + 1):
        cur = cubic(a["co"], a["h_out"], b["h_in"], b["co"], k / steps)
        total += math.dist(prev, cur)
        prev = cur
    return total


CIRCLE_K = 0.5522847498  # cubic handle length for a quarter circle of radius 1


def rect_points(a, b, square=False):
    """Corner points of the rectangle with opposite corners a and b (a square with `square`)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    if square:
        side = max(abs(dx), abs(dy))
        dx = math.copysign(side, dx or 1.0)
        dy = math.copysign(side, dy or 1.0)
    xs = (a[0], a[0] + dx)
    ys = (a[1], a[1] + dy)
    co = [(xs[0], ys[0]), (xs[1], ys[0]), (xs[1], ys[1]), (xs[0], ys[1])]
    return [{"co": c, "h_in": c, "h_out": c, "smooth": False} for c in co]


def circle_points(c, r):
    """Four smooth points (bezier quarter circles) around centre c."""
    k = CIRCLE_K * r
    cx, cy = c
    return [
        {"co": (cx + r, cy), "h_in": (cx + r, cy - k), "h_out": (cx + r, cy + k), "smooth": True},
        {"co": (cx, cy + r), "h_in": (cx + k, cy + r), "h_out": (cx - k, cy + r), "smooth": True},
        {"co": (cx - r, cy), "h_in": (cx - r, cy + k), "h_out": (cx - r, cy - k), "smooth": True},
        {"co": (cx, cy - r), "h_in": (cx - k, cy - r), "h_out": (cx + k, cy - r), "smooth": True},
    ]


def point_at_length(origin, toward, length):
    """Point `length` away from origin, heading for `toward` (+X if they coincide)."""
    dx, dy = toward[0] - origin[0], toward[1] - origin[1]
    d = math.hypot(dx, dy)
    if d < 1e-9:
        dx, dy, d = 1.0, 0.0, 1.0
    return (origin[0] + dx / d * length, origin[1] + dy / d * length)


def _lerp(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def split_segment(a, b, t):
    """Split the edge a -> b at t without changing its shape (de Casteljau).

    Returns (a2, mid, b2): copies of a and b with their inner handles shortened,
    and the new point in between (smooth on a curve, a corner on a straight edge).
    """
    a2, b2 = dict(a), dict(b)
    if segment_is_straight(a, b):
        co = _lerp(a["co"], b["co"], t)
        return a2, {"co": co, "h_in": co, "h_out": co, "smooth": False}, b2
    p01 = _lerp(a["co"], a["h_out"], t)
    p12 = _lerp(a["h_out"], b["h_in"], t)
    p23 = _lerp(b["h_in"], b["co"], t)
    p012 = _lerp(p01, p12, t)
    p123 = _lerp(p12, p23, t)
    co = _lerp(p012, p123, t)
    a2["h_out"] = p01
    b2["h_in"] = p23
    return a2, {"co": co, "h_in": p012, "h_out": p123, "smooth": True}, b2


def smooth_point(prev, p, nxt):
    """p turned into a smooth point, its handles along the prev -> next direction."""
    dx, dy = nxt["co"][0] - prev["co"][0], nxt["co"][1] - prev["co"][1]
    d = math.hypot(dx, dy)
    if d < 1e-9:
        return dict(p, smooth=False)
    ux, uy = dx / d, dy / d
    li = math.dist(prev["co"], p["co"]) / 3
    lo = math.dist(p["co"], nxt["co"]) / 3
    x, y = p["co"]
    return {"co": p["co"], "h_in": (x - ux * li, y - uy * li), "h_out": (x + ux * lo, y + uy * lo), "smooth": True}


def corner_point(p):
    return {"co": p["co"], "h_in": p["co"], "h_out": p["co"], "smooth": False}


def dash_spans(length_px, dash=7.0, gap=5.0):
    """(t0, t1) pieces of a line `length_px` long on screen, as fractions of the line."""
    if length_px <= 1e-6:
        return []
    spans, pos = [], 0.0
    while pos < length_px:
        end = min(pos + dash, length_px)
        spans.append((pos / length_px, end / length_px))
        pos += dash + gap
    return spans


def outline_ok(points):
    """Enough points to close a shape: 3, or 2 with a curve between them."""
    return len(points) >= 3 or (len(points) == 2 and any(curved(q) for q in points))


# Mirror while drawing: the line runs through the first click, 'X' flips left / right and
# 'Y' up / down (like Blender's Mirror modifier)

def mirror_xy(p, axis, at):
    return (2 * at[0] - p[0], p[1]) if axis == 'X' else (p[0], 2 * at[1] - p[1])


def on_mirror(p, axis, at, eps=1e-6):
    return abs(p[0] - at[0]) < eps if axis == 'X' else abs(p[1] - at[1]) < eps


def mirror_side(points, axis, at, eps=1e-6):
    """+1 / -1 when the whole outline (curves too) lies on one side of the line, else 0."""
    k = 0 if axis == 'X' else 1
    vals = [s[0][k] - at[k] for s in sample_outline(points, 12)]
    if vals and all(v > eps for v in vals):
        return 1
    if vals and all(v < -eps for v in vals):
        return -1
    return 0


def mirror_points(points, axis, at):
    """The outline's mirror image as an outline of its own (run backwards, so the handles swap)."""
    return [{"co": mirror_xy(q["co"], axis, at), "h_in": mirror_xy(q["h_out"], axis, at),
             "h_out": mirror_xy(q["h_in"], axis, at), "smooth": q["smooth"]} for q in reversed(points)]


def _settle_on_line(q, key, axis, at):
    """A point on the mirror line whose `key` handle was drawn: the other one mirrors it. A
    curve handle nearly straight across the line is made exactly so, for a smooth curve
    through it; one running along the line leaves a corner."""
    q = dict(q)
    co, h = q["co"], q[key]
    dx, dy = h[0] - co[0], h[1] - co[1]
    across, along = (dx, dy) if axis == 'X' else (dy, dx)
    if q["smooth"] and abs(along) < abs(across):
        h = (co[0] + across, co[1]) if axis == 'X' else (co[0], co[1] + across)
        q[key] = h
    else:
        q["smooth"] = False
    q["h_in" if key == "h_out" else "h_out"] = mirror_xy(h, axis, at)
    return q


def mirror_outline(half, axis, at):
    """The whole outline from the half drawn off the mirror line: the half, then its mirror
    image back to the start. Points on the line are shared, not doubled."""
    if not half:
        return []
    pts = [dict(q) for q in half]
    first_on = on_mirror(pts[0]["co"], axis, at)
    last_on = len(pts) > 1 and on_mirror(pts[-1]["co"], axis, at)
    if last_on:
        pts[-1] = _settle_on_line(pts[-1], "h_in", axis, at)
    if first_on:
        pts[0] = _settle_on_line(pts[0], "h_out", axis, at)
    back = mirror_points(pts, axis, at)
    if last_on:
        back = back[1:]
    if first_on:
        back = back[:-1]
    return pts + back


def segment_midpoint(a, b):
    if segment_is_straight(a, b):
        return ((a["co"][0] + b["co"][0]) * 0.5, (a["co"][1] + b["co"][1]) * 0.5)
    return cubic(a["co"], a["h_out"], b["h_in"], b["co"], 0.5)


# -- rounded corners ----------------------------------------------------------

def _corner(c):
    return {"co": c, "h_in": c, "h_out": c, "smooth": False}


def _unit(dx, dy):
    d = math.hypot(dx, dy)
    return (dx / d, dy / d, d) if d > 1e-12 else (0.0, 0.0, 0.0)


def can_fillet(prev, p, nxt):
    """A sharp corner between two straight edges that aren't lined up."""
    if p["smooth"] or not segment_is_straight(prev, p) or not segment_is_straight(p, nxt):
        return False
    ax, ay, la = _unit(prev["co"][0] - p["co"][0], prev["co"][1] - p["co"][1])
    bx, by, lb = _unit(nxt["co"][0] - p["co"][0], nxt["co"][1] - p["co"][1])
    if la < 1e-9 or lb < 1e-9:
        return False
    return abs(ax * bx + ay * by) < 0.9995  # not a straight run or a spike


def fillet_corner(prev, p, nxt, radius, reach=0.5):
    """Corner p rounded with an arc of `radius`, as two points (or [p] when it can't be).

    The arc never eats more than `reach` of either neighbouring edge, so rounding
    every corner of a shape at once can't make them overlap.
    """
    if radius <= 1e-9 or not can_fillet(prev, p, nxt):
        return [dict(p)]
    cx, cy = p["co"]
    ax, ay, la = _unit(prev["co"][0] - cx, prev["co"][1] - cy)
    bx, by, lb = _unit(nxt["co"][0] - cx, nxt["co"][1] - cy)
    theta = math.acos(max(-1.0, min(1.0, ax * bx + ay * by)))  # inner angle at the corner
    tan_half = math.tan(theta / 2)
    d = radius / tan_half
    d_max = min(la, lb) * reach
    if d > d_max:
        d = d_max
        radius = d * tan_half
    sweep = math.pi - theta
    k = 4.0 / 3.0 * math.tan(sweep / 4) * radius
    t1 = (cx + ax * d, cy + ay * d)
    t2 = (cx + bx * d, cy + by * d)
    return [
        {"co": t1, "h_in": t1, "h_out": (t1[0] - ax * k, t1[1] - ay * k), "smooth": True},
        {"co": t2, "h_in": (t2[0] - bx * k, t2[1] - by * k), "h_out": t2, "smooth": True},
    ]


def merge_coincident(points, eps=1e-7):
    """Merge neighbouring points that sit on top of each other (keeping both curves)."""
    out = []
    for q in points:
        if out and _same(out[-1]["co"], q["co"], eps):
            out[-1] = {"co": out[-1]["co"], "h_in": out[-1]["h_in"], "h_out": q["h_out"],
                       "smooth": out[-1]["smooth"] or q["smooth"]}
        else:
            out.append(dict(q))
    if len(out) > 1 and _same(out[-1]["co"], out[0]["co"], eps):
        last = out.pop()
        out[0] = {"co": out[0]["co"], "h_in": last["h_in"], "h_out": out[0]["h_out"],
                  "smooth": out[0]["smooth"] or last["smooth"]}
    return out


def fillet_points(points, radius, only=None):
    """Round the corners of a closed outline (all of them, or the indices in `only`)."""
    n = len(points)
    out = []
    for i, q in enumerate(points):
        if only is None or i in only:
            out += fillet_corner(points[i - 1], q, points[(i + 1) % n], radius)
        else:
            out.append(dict(q))
    return merge_coincident(out)


# -- the shape library ----------------------------------------------------------
#
# Box shapes fill the rectangle between two corners; radial shapes grow from a
# centre (`ang` is where the mouse is, the shape turns to face it); the arrow runs
# from tail to tip. `s` holds the shape settings (sides, thickness, ...).

def _arc(c, r, a0, a1):
    """Bezier handles for the arc around c from angle a0 to a1: (start handle, end handle)."""
    k = 4.0 / 3.0 * math.tan((a1 - a0) / 4) * r
    p0 = (c[0] + math.cos(a0) * r, c[1] + math.sin(a0) * r)
    p1 = (c[0] + math.cos(a1) * r, c[1] + math.sin(a1) * r)
    return ((p0[0] - math.sin(a0) * k, p0[1] + math.cos(a0) * k),
            (p1[0] + math.sin(a1) * k, p1[1] - math.cos(a1) * k))


def _polar(c, r, a):
    return (c[0] + math.cos(a) * r, c[1] + math.sin(a) * r)


def _arc_ring(c, spans):
    """Points for a closed ring of arcs and straight runs.

    spans: [(radius, a0, a1, curved)] in order; neighbouring spans that don't meet
    are joined by straight edges."""
    pts = []
    for r, a0, a1, curved in spans:
        p0, p1 = _polar(c, r, a0), _polar(c, r, a1)
        if curved:
            h0, h1 = _arc(c, r, a0, a1)
            pts.append({"co": p0, "h_in": p0, "h_out": h0, "smooth": False})
            pts.append({"co": p1, "h_in": h1, "h_out": p1, "smooth": False})
        else:
            pts += [_corner(p0), _corner(p1)]
    return merge_coincident(pts)


def polygon_points(c, r, ang, sides):
    n = max(3, int(sides))
    return [_corner(_polar(c, r, ang + 2 * math.pi * i / n)) for i in range(n)]


def star_points(c, r, ang, count, inner):
    n = max(3, int(count))
    ri = r * max(0.02, min(0.98, inner))
    return [_corner(_polar(c, r if i % 2 == 0 else ri, ang + math.pi * i / n)) for i in range(2 * n)]


def gear_points(c, r, ang, teeth, depth):
    """A spur gear (cog): flat-topped teeth on the outer radius, round gaps on the root circle."""
    n = max(3, int(teeth))
    rr = r * (1.0 - max(0.02, min(0.9, depth)))
    p = 2 * math.pi / n
    spans = []
    for i in range(n):
        a = ang + i * p
        spans.append((rr, a - 0.68 * p, a - 0.32 * p, True))   # the gap before this tooth
        spans.append((r, a - 0.17 * p, a + 0.17 * p, True))     # the tooth's top
    return _arc_ring(c, spans)


def flower_points(c, r, ang, petals, depth):
    """Round petals: arcs bulging out to r, meeting in sharp dips at r * (1 - depth)."""
    n = max(3, int(petals))
    ri = r * (1.0 - max(0.05, min(0.95, depth)))
    p = 2 * math.pi / n
    spread = 0.12 * p
    # handle radius that puts the middle of each petal's curve right on r
    bulge = (8 * r - 2 * ri * math.cos(p / 2)) / (6 * math.cos(p / 2 - spread))
    pts = []
    for i in range(n):
        a0 = ang + (i - 0.5) * p
        pts.append({"co": _polar(c, ri, a0), "h_in": _polar(c, bulge, a0 - spread),
                    "h_out": _polar(c, bulge, a0 + spread), "smooth": False})
    return pts


def semicircle_points(c, r, ang):
    """Half a circle, rounded side towards the mouse, flat side through the centre."""
    pts = _arc_ring(c, [(r, ang - math.pi / 2, ang, True), (r, ang, ang + math.pi / 2, True)])
    pts[1]["smooth"] = True  # the top of the curve is one smooth arc
    return pts


def arrow_points(a, b, shaft):
    ux, uy, length = _unit(b[0] - a[0], b[1] - a[1])
    if length < 1e-9:
        return []
    nx, ny = -uy, ux
    head_len = length * 0.4
    head_w = length * 0.28
    sw = head_w * max(0.05, min(0.95, shaft))
    nk = (a[0] + ux * (length - head_len), a[1] + uy * (length - head_len))
    co = [(a[0] + nx * sw, a[1] + ny * sw), (nk[0] + nx * sw, nk[1] + ny * sw),
          (nk[0] + nx * head_w, nk[1] + ny * head_w), tuple(b),
          (nk[0] - nx * head_w, nk[1] - ny * head_w), (nk[0] - nx * sw, nk[1] - ny * sw),
          (a[0] - nx * sw, a[1] - ny * sw)]
    return [_corner(q) for q in co]


def ellipse_points(c, rx, ry):
    k = CIRCLE_K
    cx, cy = c
    return [
        {"co": (cx + rx, cy), "h_in": (cx + rx, cy - k * ry), "h_out": (cx + rx, cy + k * ry), "smooth": True},
        {"co": (cx, cy + ry), "h_in": (cx + k * rx, cy + ry), "h_out": (cx - k * rx, cy + ry), "smooth": True},
        {"co": (cx - rx, cy), "h_in": (cx - rx, cy + k * ry), "h_out": (cx - rx, cy - k * ry), "smooth": True},
        {"co": (cx, cy - ry), "h_in": (cx - k * rx, cy - ry), "h_out": (cx + k * rx, cy - ry), "smooth": True},
    ]


# Heart in a unit box: (co, h_in, h_out, smooth), tip at the bottom middle
_HEART = (
    ((0.5, 0.0), (0.72, 0.2), (0.28, 0.2), False),
    ((0.0, 0.66), (0.0, 0.42), (0.0, 0.86), True),
    ((0.26, 1.0), (0.1, 1.0), (0.42, 1.0), True),
    ((0.5, 0.8), (0.5, 0.93), (0.5, 0.93), False),
    ((0.74, 1.0), (0.58, 1.0), (0.9, 1.0), True),
    ((1.0, 0.66), (1.0, 0.86), (1.0, 0.42), True),
)


def box_frame(a, b, square=False, upright=True):
    """(x0, y0, w, h) for the box from a to b. Upright shapes always stand the right way up;
    the others grow out of the corner you started from (negative w / h flip them)."""
    w, h = b[0] - a[0], b[1] - a[1]
    if square:
        side = max(abs(w), abs(h))
        w, h = math.copysign(side, w or 1.0), math.copysign(side, h or 1.0)
    if upright:
        return min(a[0], a[0] + w), min(a[1], a[1] + h), abs(w), abs(h)
    return a[0], a[1], w, h


def box_shape(mode, a, b, s, square=False):
    """Points for a box-drawn shape between corners a and b."""
    upright = mode not in {'RIGHT_TRIANGLE', 'L_SHAPE', 'CHEVRON'}
    x0, y0, w, h = box_frame(a, b, square, upright)
    if abs(w) < 1e-9 or abs(h) < 1e-9:
        return []
    m = lambda u, v: (x0 + u * w, y0 + v * h)  # noqa: E731
    poly = lambda uv: [_corner(m(u, v)) for u, v in uv]  # noqa: E731
    small = min(abs(w), abs(h))
    t = max(0.02, min(0.98, s.thickness)) * small
    tx, ty = math.copysign(t, w), math.copysign(t, h)
    if mode == 'RECT':
        return poly([(0, 0), (1, 0), (1, 1), (0, 1)])
    if mode == 'ROUNDED':
        return fillet_points(poly([(0, 0), (1, 0), (1, 1), (0, 1)]), max(0.0, s.corner_radius))
    if mode == 'SLOT':
        return fillet_points(poly([(0, 0), (1, 0), (1, 1), (0, 1)]), small)
    if mode == 'ELLIPSE':
        return ellipse_points((x0 + w / 2, y0 + h / 2), w / 2, h / 2)
    if mode == 'TRIANGLE':
        return poly([(0, 0), (1, 0), (0.5, 1)])
    if mode == 'RIGHT_TRIANGLE':
        return poly([(0, 0), (1, 0), (0, 1)])
    if mode == 'DIAMOND':
        return poly([(0.5, 0), (1, 0.5), (0.5, 1), (0, 0.5)])
    if mode == 'PARALLELOGRAM':
        k = max(0.0, min(0.95, s.slant))
        return poly([(0, 0), (1 - k, 0), (1, 1), (k, 1)])
    if mode == 'TRAPEZOID':
        k = max(0.0, min(1.0, s.top_width)) / 2
        return poly([(0, 0), (1, 0), (0.5 + k, 1), (0.5 - k, 1)])
    if mode == 'HEART':
        return [{"co": m(*co), "h_in": m(*hi), "h_out": m(*ho), "smooth": sm} for co, hi, ho, sm in _HEART]
    if mode == 'CROSS':
        cx, cy = x0 + w / 2, y0 + h / 2
        p, q = t / 2, t / 2
        co = [(cx - p, y0), (cx + p, y0), (cx + p, cy - q), (x0 + w, cy - q), (x0 + w, cy + q), (cx + p, cy + q),
              (cx + p, y0 + h), (cx - p, y0 + h), (cx - p, cy + q), (x0, cy + q), (x0, cy - q), (cx - p, cy - q)]
        return [_corner(c) for c in co]
    if mode == 'L_SHAPE':
        co = [(x0, y0), (x0 + w, y0), (x0 + w, y0 + ty), (x0 + tx, y0 + ty), (x0 + tx, y0 + h), (x0, y0 + h)]
        return [_corner(c) for c in co]
    if mode == 'T_SHAPE':
        cx = x0 + w / 2
        co = [(x0, y0 + h), (x0, y0 + h - t), (cx - t / 2, y0 + h - t), (cx - t / 2, y0), (cx + t / 2, y0),
              (cx + t / 2, y0 + h - t), (x0 + w, y0 + h - t), (x0 + w, y0 + h)]
        return [_corner(c) for c in co]
    if mode == 'CHANNEL':
        co = [(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0 + w - t, y0 + h), (x0 + w - t, y0 + t),
              (x0 + t, y0 + t), (x0 + t, y0 + h), (x0, y0 + h)]
        return [_corner(c) for c in co]
    if mode == 'CHEVRON':
        tx = math.copysign(min(abs(w) * 0.9, t), w)
        co = [(x0, y0), (x0 + tx, y0), (x0 + w, y0 + h / 2), (x0 + tx, y0 + h), (x0, y0 + h),
              (x0 + w - tx, y0 + h / 2)]
        return [_corner(c) for c in co]
    return []


def radial_shape(mode, c, r, ang, s):
    """Points for a shape grown out from centre c to radius r, turned to face angle `ang`."""
    if r < 1e-9:
        return []
    if mode == 'CIRCLE':
        return circle_points(c, r)
    if mode == 'SEMICIRCLE':
        return semicircle_points(c, r, ang)
    if mode == 'POLYGON':
        return polygon_points(c, r, ang, s.sides)
    if mode == 'STAR':
        return star_points(c, r, ang, s.star_points, s.star_inner)
    if mode == 'GEAR':
        return gear_points(c, r, ang, s.teeth, s.tooth_depth)
    if mode == 'FLOWER':
        return flower_points(c, r, ang, s.petals, s.petal_depth)
    return []


_TEXTS = {}  # (text, font name): (outlines at size 1, their bounds)


def text_outlines(body, font=None):
    """The outlines of `body` set in `font` (Blender's own when None) at size 1, each letter's
    outline and the holes in it as separate point lists, and their bounds. Kept for reuse."""
    key = (body, font.name if font is not None else "")
    got = _TEXTS.get(key)
    if got is not None:
        return got
    rings = []
    cu = bpy.data.curves.new("Shape Draw text", 'FONT')
    ob = None
    try:
        cu.body = body
        if font is not None:
            cu.font = font
        ob = bpy.data.objects.new("Shape Draw text", cu)
        splines = ob.to_curve(bpy.context.evaluated_depsgraph_get(), apply_modifiers=False).splines
        for sp in splines:
            if sp.type != 'BEZIER' or len(sp.bezier_points) < 2:
                continue
            ring = []
            for b in sp.bezier_points:
                co = (b.co.x, b.co.y)
                # straight edges come with handles a third of the way along: drop them
                h_in = co if b.handle_left_type == 'VECTOR' else (b.handle_left.x, b.handle_left.y)
                h_out = co if b.handle_right_type == 'VECTOR' else (b.handle_right.x, b.handle_right.y)
                smooth = {b.handle_left_type, b.handle_right_type} <= {'ALIGNED', 'AUTO'}
                ring.append({"co": co, "h_in": h_in, "h_out": h_out, "smooth": smooth})
            rings.append(ring)
        ob.to_curve_clear()
    finally:
        if ob is not None:
            bpy.data.objects.remove(ob)
        bpy.data.curves.remove(cu)
    xy = [s[0] for r in rings for s in sample_outline(r, 8)]
    bounds = (min(p[0] for p in xy), min(p[1] for p in xy), max(p[0] for p in xy), max(p[1] for p in xy)) \
        if xy else None
    if len(_TEXTS) >= 16:
        _TEXTS.pop(next(iter(_TEXTS)))
    _TEXTS[key] = (rings, bounds)
    return rings, bounds


def text_in_box(body, font, a, b):
    """The text's outlines as big as fits in the box from a to b, in the middle of it."""
    rings, bounds = text_outlines(body, font)
    x0, y0, w, h = box_frame(a, b)
    if not rings or bounds is None or w < 1e-9 or h < 1e-9:
        return []
    tw, th = bounds[2] - bounds[0], bounds[3] - bounds[1]
    if tw < 1e-9 or th < 1e-9:
        return []
    k = min(w / tw, h / th)
    ox = x0 + (w - tw * k) / 2 - bounds[0] * k
    oy = y0 + (h - th * k) / 2 - bounds[1] * k

    def place(p):
        return (ox + p[0] * k, oy + p[1] * k)
    return [[{"co": place(q["co"]), "h_in": place(q["h_in"]), "h_out": place(q["h_out"]), "smooth": q["smooth"]}
             for q in r] for r in rings]


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

# mode: (name, icon, how it's drawn, count setting, amount setting, tooltip).
# OUTLINE is clicked out point by point, BOX goes corner to corner, RADIAL from the
# centre out, ARROW from tail to tip. Ids are stable (saved in files), the order is the menu's.
SHAPES = {
    'OUTLINE': ("Outline", 'IPO_BEZIER', 'OUTLINE', None, None, "Click out corners, drag for curves (P)"),
    'RECT': ("Rectangle", 'MESH_PLANE', 'BOX', None, None, "Corner to corner, Shift for a square (R)"),
    'ROUNDED': ("Rounded Rectangle", 'META_PLANE', 'BOX', None, "corner_radius", "A rectangle with round corners"),
    'SLOT': ("Slot", 'META_CAPSULE', 'BOX', None, None, "A rectangle with fully round ends (a pill)"),
    'ELLIPSE': ("Ellipse", 'MESH_UVSPHERE', 'BOX', None, None, "An oval filling the box, Shift for a circle"),
    'TRIANGLE': ("Triangle", 'MARKER', 'BOX', None, None, "A triangle standing in the box"),
    'RIGHT_TRIANGLE': ("Right Triangle", 'MOD_TRIANGULATE', 'BOX', None, None,
                       "A triangle with its square corner where you start"),
    'DIAMOND': ("Diamond", 'DECORATE_KEYFRAME', 'BOX', None, None, "Corners at the middle of each side"),
    'PARALLELOGRAM': ("Parallelogram", 'MOD_LATTICE', 'BOX', None, "slant", "A slanted rectangle"),
    'TRAPEZOID': ("Trapezoid", 'MESH_CONE', 'BOX', None, "top_width", "Narrower at the top"),
    'CROSS': ("Cross", 'ADD', 'BOX', None, "thickness", "A plus sign"),
    'L_SHAPE': ("L Bracket", 'MOD_EDGESPLIT', 'BOX', None, "thickness", "An L, its corner where you start"),
    'T_SHAPE': ("T Section", 'SORT_ASC', 'BOX', None, "thickness", "A T, bar along the top"),
    'CHANNEL': ("Channel", 'SNAP_PEEL_OBJECT', 'BOX', None, "thickness", "A U, open at the top"),
    'CHEVRON': ("Chevron", 'FORWARD', 'BOX', None, "thickness", "A > pointing the way you drag"),
    'HEART': ("Heart", 'FUND', 'BOX', None, None, "A heart in the box"),
    'CIRCLE': ("Circle", 'MESH_CIRCLE', 'RADIAL', None, None, "Centre, then radius (C)"),
    'SEMICIRCLE': ("Semicircle", 'SPHERECURVE', 'RADIAL', None, None, "Half a circle, round side towards the mouse"),
    'POLYGON': ("Polygon", 'SEQ_CHROMA_SCOPE', 'RADIAL', "sides", None, "Any number of sides (wheel)"),
    'STAR': ("Star", 'SOLO_ON', 'RADIAL', "star_points", "star_inner", "Points (wheel) and depth (Shift wheel)"),
    'GEAR': ("Cog", 'PREFERENCES', 'RADIAL', "teeth", "tooth_depth", "A gear: teeth (wheel), depth (Shift wheel)"),
    'FLOWER': ("Flower", 'OUTLINER_OB_FORCE_FIELD', 'RADIAL', "petals", "petal_depth",
               "Round petals (wheel), depth (Shift wheel)"),
    'ARROW': ("Arrow", 'SORT_DESC', 'ARROW', None, "arrow_shaft", "Tail to tip"),
    'TEXT': ("Text", 'OUTLINER_OB_FONT', 'BOX', None, None,
             "Words in any font, as big as the box you drag (type them in the tool's Text box)"),
}
SHAPE_ITEMS = tuple((k, v[0], v[5], v[1], i) for i, (k, v) in enumerate(SHAPES.items()))
COUNT_LABEL = {"sides": "sides", "star_points": "points", "teeth": "teeth", "petals": "petals"}
AMOUNT_LABEL = {"corner_radius": "corner", "slant": "slant", "top_width": "top", "thickness": "thickness",
                "star_inner": "inner", "tooth_depth": "depth", "petal_depth": "depth", "arrow_shaft": "shaft"}


def shape_family(mode):
    return SHAPES.get(mode, SHAPES['OUTLINE'])[2]


class ShapeDrawSettings(bpy.types.PropertyGroup):
    mode: EnumProperty(
        name="Shape", default='OUTLINE',
        description="What a click draws (Q for the list while the tool is active; P, R and C for the basics)",
        items=SHAPE_ITEMS)
    # shape options (mouse wheel / Shift+wheel change them while sizing a shape)
    sides: IntProperty(name="Sides", default=6, min=3, max=128)
    star_points: IntProperty(name="Points", default=5, min=3, max=128)
    teeth: IntProperty(name="Teeth", default=12, min=3, max=256)
    petals: IntProperty(name="Petals", default=6, min=3, max=64)
    star_inner: FloatProperty(name="Inner", description="Inner radius, as a share of the outer one",
                              default=0.5, min=0.05, max=0.95, subtype='FACTOR')
    tooth_depth: FloatProperty(name="Depth", description="Tooth depth, as a share of the radius",
                               default=0.2, min=0.02, max=0.9, subtype='FACTOR')
    petal_depth: FloatProperty(name="Depth", description="How deep the dips between petals go",
                               default=0.35, min=0.05, max=0.95, subtype='FACTOR')
    thickness: FloatProperty(name="Thickness", description="Arm thickness, as a share of the box's short side",
                             default=0.33, min=0.02, max=0.98, subtype='FACTOR')
    slant: FloatProperty(name="Slant", default=0.25, min=0.0, max=0.95, subtype='FACTOR')
    top_width: FloatProperty(name="Top Width", default=0.5, min=0.0, max=1.0, subtype='FACTOR')
    arrow_shaft: FloatProperty(name="Shaft", description="Shaft width, as a share of the head",
                               default=0.4, min=0.05, max=0.95, subtype='FACTOR')
    corner_radius: FloatProperty(name="Corner Radius", default=0.25, min=0.0, soft_max=5.0,
                                 subtype='DISTANCE', unit='LENGTH')
    text: StringProperty(name="Text", default="Text", description="What the Text shape spells out")
    font: PointerProperty(type=bpy.types.VectorFont, name="Font",
                          description="The Text shape's font (Blender's own when empty)")
    snap_geometry: BoolProperty(
        name="Snap to Geometry",
        description="Snap to the corners, edge middles and edges of the face you're drawing on "
                    "(Ctrl turns it off with the grid)",
        default=True)
    snap_step: FloatProperty(
        name="Grid Step", description="Snap points and height to this step (hold Ctrl to draw freely)",
        default=0.25, min=0.0, soft_max=10.0, subtype='DISTANCE', unit='LENGTH')
    use_snap: BoolProperty(name="Snap", description="Snap to the grid step", default=True)
    mirror: EnumProperty(
        name="Mirror", default='OFF',
        description="Draw half an outline and get the other half mirrored, across a line through the first "
                    "click (M while drawing)",
        items=(('OFF', "No Mirror", "Draw outlines as they are"),
               ('X', "Mirror Left / Right", "The line runs up through the first click: draw the right or left "
                                            "half, from the line and back to it"),
               ('Y', "Mirror Up / Down", "The line runs across through the first click: draw the top or bottom "
                                         "half, from the line and back to it")))
    axis_lock: BoolProperty(
        name="Lock to Axis",
        description="Straighten an edge onto the grid's X or Y axis when it's nearly lined up, "
                    "even while Ctrl turns grid snapping off",
        default=True)
    draw_on: EnumProperty(
        name="Draw On", default='SURFACE',
        description="What the first click starts the shape on. On anything but Surface, joins and cuts are "
                    "with the selected object",
        items=(('SURFACE', "Surface", "The face under the mouse, or the ground where there isn't one", 'FACESEL', 0),
               ('GROUND', "Ground", "The ground, even over an object", 'MESH_GRID', 1),
               ('VIEW', "View", "A plane facing you, through the 3D cursor. It stays put after the first click, so "
                                "you can turn the view while pulling the shape up", 'HIDE_OFF', 2),
               ('CURSOR', "3D Cursor", "The 3D cursor's own plane, at whatever angle it's turned to",
                'PIVOT_CURSOR', 3)))
    # Draw on Surfaces, up to 0.5: files saved with it off open with Draw On set to Ground
    on_surface: BoolProperty(default=True, options={'HIDDEN'})


class ShapeDrawPoint(bpy.types.PropertyGroup):
    co: FloatVectorProperty(size=2)
    h_in: FloatVectorProperty(size=2)
    h_out: FloatVectorProperty(size=2)
    smooth: BoolProperty()


def _point_dict(p):
    return {"co": tuple(p.co), "h_in": tuple(p.h_in), "h_out": tuple(p.h_out), "smooth": p.smooth}


class ShapeDrawRing(bpy.types.PropertyGroup):
    """One more outline of a shape: a hole in it, or a separate piece beside it."""
    points: CollectionProperty(type=ShapeDrawPoint)


def _shift_point(p, cx, cy):
    return {"co": (p["co"][0] - cx, p["co"][1] - cy), "h_in": (p["h_in"][0] - cx, p["h_in"][1] - cy),
            "h_out": (p["h_out"][0] - cx, p["h_out"][1] - cy), "smooth": p["smooth"]}


def _flat_points(points):
    flat = []
    for q in points:
        flat += [q["co"][0], q["co"][1], q["h_in"][0], q["h_in"][1], q["h_out"][0], q["h_out"][1],
                 1.0 if q["smooth"] else 0.0]
    return flat


def _unflat_points(flat):
    flat = list(flat)
    pts = []
    for i in range(0, len(flat) - 6, 7):
        x, y, ix, iy, ox, oy, sm = flat[i:i + 7]
        pts.append({"co": (x, y), "h_in": (ix, iy), "h_out": (ox, oy), "smooth": sm > 0.5})
    return pts


# ---------------------------------------------------------------------------
# Geometry building
# ---------------------------------------------------------------------------

def plane_frame(origin, normal, xaxis):
    n = Vector(normal).normalized()
    x = Vector(xaxis).normalized()
    y = n.cross(x).normalized()
    m = Matrix.Identity(4)
    m.col[0][:3] = x
    m.col[1][:3] = y
    m.col[2][:3] = n
    m.col[3][:3] = Vector(origin)
    return m


GROUND = ((0, 0, 0), (0, 0, 1), (1, 0, 0))  # as set_plane gives them
OUT_OF_REACH = {  # clicked, but the plane isn't under the mouse
    'VIEW': "The View plane goes through the 3D cursor, which is behind you: move it with Shift+right-click",
    'CURSOR': "The 3D cursor's plane can't be drawn on from this angle: turn the view, or set Draw On to View"}
GROUND_OUT_OF_REACH = "The ground can't be drawn on from this angle: turn the view, or set Draw On to View"


def set_plane(context, choice):
    """The plane a Draw On setting stands for: (origin, normal, x axis)."""
    cursor = context.scene.cursor
    if choice == 'VIEW':  # facing you: x to the right and y up, as you see it
        turn = context.region_data.view_matrix.inverted().to_3x3()
    elif choice == 'CURSOR':
        turn = cursor.matrix.to_3x3()
    else:
        return tuple(Vector(v) for v in GROUND)
    return cursor.location.copy(), turn.col[2].normalized(), turn.col[0].normalized()


def plane_hit(context, mouse, origin, normal):
    """Where the mouse points at a plane, or None if it's edge-on or behind you."""
    region, rv3d = context.region, context.region_data
    start = view3d_utils.region_2d_to_origin_3d(region, rv3d, mouse)
    along = view3d_utils.region_2d_to_vector_3d(region, rv3d, mouse)
    if abs(along.dot(normal)) < 1e-5:
        return None
    hit = geometry.intersect_line_plane(start, start + along, origin, normal)
    if hit is not None and rv3d.is_perspective and (hit - start).dot(along) <= 0:
        return None
    return hit


def selected_object(context):
    """The object a shape drawn on a plane of its own is joined to or cuts: the active one, if it's selected."""
    ob = context.view_layer.objects.active
    return ob if ob is not None and ob.select_get() and ob.visible_get() else None


def extrude_rings(height, taper=1.0, symmetric=False, fillet=0.0, segments=4, sink=False):
    """The (z, scale, offset) outlines a shape is built from, from the drawing outwards.

    Plain: the drawing at 0 and the top at `height`. Both ways: `height` out to
    either side, the drawing in the middle. Taper scales the far end(s).
    A base fillet adds a quarter-round skirt where the shape meets the surface:
    rings pushed `offset` outwards, curving up into the wall (one way only). With `sink`
    (drawn on an object) the foot starts a little inside the surface, so the fillet crosses
    it cleanly instead of lying along it."""
    h = abs(height) if symmetric else height
    if symmetric:
        if abs(taper - 1.0) < 1e-6:
            return [(-h, 1.0, 0.0), (h, 1.0, 0.0)]
        return [(-h, taper, 0.0), (0.0, 1.0, 0.0), (h, taper, 0.0)]
    r = min(max(0.0, fillet), abs(h) * 0.95)
    rings = []
    if r > 1e-6 and abs(h) > 1e-9:
        sgn = 1.0 if h >= 0 else -1.0
        segments = max(1, int(segments))
        drop = 0.25 * r if sink else 0.0
        for k in range(segments + 1):
            u = math.pi / 2 * k / segments
            z = sgn * (r * (1 - math.cos(u)) - drop * (1 - k / segments))
            rings.append((z, 1.0 + (taper - 1.0) * z / h, r * (1 - math.sin(u))))
    else:
        rings.append((0.0, 1.0, 0.0))
    rings.append((h, taper, 0.0))
    return rings


def resample_ring(samples, spacing, closed=True):
    """Extra points along edges longer than `spacing`, so a wrapped shape can bend."""
    if spacing <= 0:
        return list(samples)
    out = []
    n = len(samples)
    for i in range(n):
        a, b = samples[i], samples[(i + 1) % n]
        out.append(a)
        if not closed and i == n - 1:
            break
        k = math.ceil(math.dist(a[0], b[0]) / spacing)
        for j in range(1, k):
            out.append((_lerp(a[0], b[0], j / k), True, True))  # flat wall, not a corner
    return out


def ring_miters(poly):
    """Outward offset direction per corner of a counter-clockwise ring (miter, capped)."""
    n = len(poly)
    out = []
    for i in range(n):
        p0, p1, p2 = poly[i - 1], poly[i], poly[(i + 1) % n]
        ax, ay, la = _unit(p1[0] - p0[0], p1[1] - p0[1])
        bx, by, lb = _unit(p2[0] - p1[0], p2[1] - p1[1])
        n1 = (ay, -ax) if la else (by, -bx)
        n2 = (by, -bx) if lb else n1
        mx, my, ml = _unit(n1[0] + n2[0], n1[1] + n2[1])
        if ml < 1e-9:
            mx, my = n1
        cos = max(0.5, mx * n1[0] + my * n1[1])  # caps the spike on very sharp corners
        out.append((mx / cos, my / cos))
    return out


def point_in_poly(p, poly):
    x, y = p
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def points_in_poly(pts, poly):
    """point_in_poly for many points at once: with numpy for long rings (the outline of a
    grid of copies merged into one), else one by one."""
    if np is None or len(pts) * len(poly) < 4096:
        return [point_in_poly(p, poly) for p in pts]
    a = np.asarray(poly, dtype=np.float64)
    b = np.roll(a, -1, axis=0)
    x1, y1, x2, y2 = a[:, 0], a[:, 1], b[:, 0], b[:, 1]
    out = []
    with np.errstate(divide='ignore', invalid='ignore'):  # flat edges: never crossed, as above
        for x, y in pts:
            hit = ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1)
            out.append(bool(np.count_nonzero(hit) % 2))
    return out


def _dist_to_ring(p, poly):
    best = float("inf")
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = dx * dx + dy * dy
        u = 0.0 if ln < 1e-18 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ln))
        best = min(best, math.hypot(a[0] + dx * u - p[0], a[1] + dy * u - p[1]))
    return best


def fill_points(poly, spacing):
    """Grid points inside the ring, kept clear of its edge (for a cap that can bend)."""
    return fill_points_rings([poly], spacing)


def fill_points_rings(polys, spacing):
    """Grid points inside a set of rings (even-odd: a ring inside another is a hole), kept
    clear of every edge.

    Row by row: where each grid row crosses the rings gives the inside stretches, and only
    points next to an edge (found through a bucket grid of the edges) are measured against
    it. So it stays quick and small however fine the spacing."""
    polys = [p for p in polys if len(p) >= 3]
    if spacing <= 0 or not polys:
        return []
    clear = spacing * 0.45
    cell = spacing
    edges = []
    for poly in polys:
        n = len(poly)
        edges += [(poly[k], poly[(k + 1) % n]) for k in range(n)]
    buckets = {}
    for k, ((x1, y1), (x2, y2)) in enumerate(edges):
        for ci in range(math.floor((min(x1, x2) - clear) / cell), math.floor((max(x1, x2) + clear) / cell) + 1):
            for cj in range(math.floor((min(y1, y2) - clear) / cell), math.floor((max(y1, y2) + clear) / cell) + 1):
                buckets.setdefault((ci, cj), []).append(k)

    def near_edge(x, y):
        hits = buckets.get((math.floor(x / cell), math.floor(y / cell)))
        if not hits:
            return False
        for k in hits:
            (ax, ay), (bx, by) = edges[k]
            dx, dy = bx - ax, by - ay
            ln = dx * dx + dy * dy
            u = 0.0 if ln < 1e-18 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / ln))
            if math.hypot(ax + dx * u - x, ay + dy * u - y) <= clear:
                return True
        return False

    ys = [q[1] for poly in polys for q in poly]
    pts = []
    for j in range(math.floor(min(ys) / spacing), math.ceil(max(ys) / spacing) + 1):
        y = j * spacing
        xs = []
        for (x1, y1), (x2, y2) in edges:
            if (y1 > y) != (y2 > y):
                xs.append((x2 - x1) * (y - y1) / (y2 - y1) + x1)
        xs.sort()
        for a, b in zip(xs[0::2], xs[1::2], strict=False):  # inside between each pair of crossings
            for i in range(math.ceil(a / spacing), math.floor(b / spacing) + 1):
                x = i * spacing
                if a < x < b and not near_edge(x, y):
                    pts.append((x, y))
    return pts


def _boxes_meet(a, b):
    return a[0] <= b[1] and b[0] <= a[1] and a[2] <= b[3] and b[2] <= a[3]


class _BoxGrid:
    """Boxes (x0, x1, y0, y1) filed by the grid cells they cover, to find the few that may
    hold a point, or overlap each other, without testing every one against every other
    (a grid of a thousand copies, or a plate with a thousand holes)."""

    def __init__(self, boxes, cell=None):
        self.boxes = boxes
        if cell is None:  # about the size of a typical box
            sizes = sorted(max(b[1] - b[0], b[3] - b[2]) for b in boxes) or [1.0]
            cell = sizes[len(sizes) // 2]
        self.cell = max(cell, 1e-9)
        self.cells, self.big = {}, []
        for i, b in enumerate(boxes):
            xs, ys = self._span(b)
            if len(xs) * len(ys) > 64:  # one round lots of others: a candidate for every point
                self.big.append(i)
                continue
            for gx in xs:
                for gy in ys:
                    self.cells.setdefault((gx, gy), []).append(i)

    def _span(self, b):
        c = self.cell
        return range(math.floor(b[0] / c), math.floor(b[1] / c) + 1), range(math.floor(b[2] / c),
                                                                             math.floor(b[3] / c) + 1)

    def at(self, x, y):
        """The boxes that may hold point (x, y)."""
        got = self.cells.get((math.floor(x / self.cell), math.floor(y / self.cell)), ())
        return [*got, *self.big] if self.big else got

    def pairs(self):
        """Pairs of boxes that overlap or touch (some more than once)."""
        b = self.boxes
        for members in self.cells.values():
            for k, i in enumerate(members):
                for j in members[k + 1:]:
                    if _boxes_meet(b[i], b[j]):
                        yield i, j
        for i in self.big:
            for j in range(len(b)):
                if j != i and _boxes_meet(b[i], b[j]):
                    yield i, j


def ring_depths(polys):
    """How many of the other rings each ring sits inside (even: a solid piece, odd: a hole)."""
    boxes = [_bbox(p) for p in polys]
    grid = _BoxGrid(boxes)
    probes = {}  # ring: the rings whose first point is inside its box
    for i, p in enumerate(polys):
        x, y = p[0]
        for j in grid.at(x, y):
            if j != i and boxes[j][0] <= x <= boxes[j][1] and boxes[j][2] <= y <= boxes[j][3]:
                probes.setdefault(j, []).append(i)
    out = [0] * len(polys)
    for j, which in probes.items():
        for i, hit in zip(which, points_in_poly([polys[i][0] for i in which], polys[j]), strict=True):
            out[i] += hit
    return out


def orient_rings(rings):
    """Rings of samples, each wound the way a solid needs: pieces counter-clockwise,
    holes clockwise (even-odd nesting), so walls face out and caps face up."""
    rings = [r for r in rings if len(r) >= 3]
    polys = [[s[0] for s in r] for r in rings]
    out = []
    for r, poly, depth in zip(rings, polys, ring_depths(polys), strict=True):
        ccw = signed_area(poly) > 0
        out.append(r if ccw == (depth % 2 == 0) else r[::-1])
    return out


def _bbox(poly):
    xs = [q[0] for q in poly]
    ys = [q[1] for q in poly]
    return min(xs), max(xs), min(ys), max(ys)


def fill_tris(polys, eps=1e-9):
    """Triangles filling closed 2D rings even-odd, as the caps are built: holes open, pieces
    in them filled, overlaps open. Returns (points, triangles); points where rings cross are
    added after the rings' own."""
    pts, edges, loops = [], [], []
    for poly in polys:
        at, n = len(pts), len(poly)
        pts += poly
        edges += [(at + k, at + (k + 1) % n) for k in range(n)]
        idx = list(range(at, at + n))
        loops.append(idx if signed_area(poly) > 0 else idx[::-1])
    if not pts:
        return [], []
    try:
        out = geometry.delaunay_2d_cdt([Vector(p) for p in pts], edges, loops, 1, eps)
    except Exception:
        return [], []
    return [(v[0], v[1]) for v in out[0]], [t for t, inside in zip(out[2], out[5], strict=True) if len(inside) % 2]


def _piece_groups(polys):
    """Wound rings (pieces counter-clockwise, holes clockwise) grouped as each piece with
    the holes in it, so each can be capped on its own."""
    areas = [signed_area(p) for p in polys]
    pieces = [i for i, a in enumerate(areas) if a > 0]
    groups = {i: [i] for i in pieces}
    grid = _BoxGrid([_bbox(polys[j]) for j in pieces])
    probes = {}  # piece: the holes that may be in it
    for i, a in enumerate(areas):
        if a <= 0:
            for k in grid.at(*polys[i][0]):
                probes.setdefault(pieces[k], []).append(i)
    around = {}
    for j, which in probes.items():
        for i, hit in zip(which, points_in_poly([polys[i][0] for i in which], polys[j]), strict=True):
            if hit:
                around.setdefault(i, []).append(j)
    for i, js in around.items():
        groups[min(js, key=lambda j: areas[j])].append(i)
    return list(groups.values())


def _cap(bm, rings, coords, z, spacing, top):
    """A cap over the rings at one level (BMVerts in `rings`, positions in `coords`): one
    face for a single plain ring, else triangles (with inner points when `spacing` is set)
    covering the solid between them (even-odd, so holes stay open). Returns the faces."""
    if len(rings) == 1:
        ring, poly = rings[0], coords[0]
        inner = fill_points(poly, spacing) if spacing > 0 else []
        if not inner:
            return [bm.faces.new(ring if top else ring[::-1])]
    else:
        inner = fill_points_rings(coords, spacing) if spacing > 0 else []
    pts = [q for poly in coords for q in poly] + inner
    verts = [v for ring in rings for v in ring]
    starts, at = [], 0
    for poly in coords:
        starts.append(at)
        at += len(poly)
    edges = [(s + k, s + (k + 1) % len(poly)) for s, poly in zip(starts, coords, strict=True) for k in range(len(poly))]
    # every ring given counter-clockwise: the triangulator counts a clockwise one as covering
    # what's outside it
    loops = [list(range(s, s + len(poly)))[::1 if signed_area(poly) > 0 else -1]
             for s, poly in zip(starts, coords, strict=True)]
    try:  # type 1: only triangles inside the rings come back, each with the rings it's inside
        out = geometry.delaunay_2d_cdt([Vector(p) for p in pts], edges, loops, 1, 1e-9)
    except Exception:
        out = None
    added = out is None or len(out[0]) != len(pts)  # it had to add points: outlines cross
    meet = not added and len(rings) > 1 and (any(len(e) > 1 for e in out[4])
                                             or sum(1 for e in out[4] if e) != len(edges))
    if added or meet:
        if len(rings) == 1:
            return [bm.faces.new(rings[0] if top else rings[0][::-1])]
        groups = _piece_groups(coords)  # pieces close together, their filleted feet overlapping
        if len(groups) > 1:
            return [f for g in groups
                    for f in _cap(bm, [rings[i] for i in g], [coords[i] for i in g], z, spacing, top)]
        if added:
            return []
    remap = [ids[0] if ids else -1 for ids in out[3]]
    verts += [bm.verts.new((x, y, z)) for x, y in inner]
    tiny = (spacing if spacing > 0 else 1e-3) ** 2 * 1e-6
    faces = []
    for tri, inside in zip(out[2], out[5], strict=True):
        if len(inside) % 2 == 0:  # even-odd: solid inside 1 ring (or 3: a piece in a hole), open inside 2
            continue
        idx = [remap[t] for t in tri]
        if -1 in idx or len(idx) != 3:
            continue
        p0, p1, p2 = (pts[i] for i in idx)
        cross = (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p2[0] - p0[0]) * (p1[1] - p0[1])
        if abs(cross) < tiny:  # three points along one straight run of a rim
            continue
        a, b, c = (verts[i] for i in idx)
        try:
            faces.append(bm.faces.new((a, b, c) if (cross > 0) == top else (a, c, b)))
        except ValueError:
            pass
    return faces


def cut_overshoot(height, spacing):
    """How far a cutter's wall carries on out past the surface before its cap, so the cap
    (which only ever cuts air) is well clear of the surface it would otherwise hug."""
    return max(1e-3, abs(height) * 0.05, spacing * 2)


def wall_rings(rings, wall, floor, height, symmetric):
    """Wall thickness: (more rings, pocket rings). Each ring moved `wall` into the solid
    (wound the other way round, so the walls' solid is on their left). With no floor (or
    both ways) they're more rings, holes all the way through: a tube. With a floor they're
    a pocket from the far end down to `floor` above the drawing: a cup or a box. Nothing
    when the wall is thicker than the shape allows, or the floor is up to the far end."""
    if wall <= 0:
        return [], []
    inner = [r[::-1] for r in erode_rings(rings, wall)]
    if not inner:
        return [], []
    if floor <= 1e-9 or symmetric or abs(height) < 1e-6:
        return inner, []
    if floor >= abs(height) - 1e-6:
        return [], []
    return [], inner


def build_mesh(name, samples, height, free_edges_only=False, taper=1.0, symmetric=False,
               fillet=0.0, fillet_segments=4, spacing=0.0, overshoot=0.0, sink=False, holes=(),
               wall=0.0, floor=0.0):
    """samples: deduped [(xy, is_control, smooth)], already shifted to the origin; holes:
    more rings like it. A ring inside another is a hole, one outside is a separate piece
    (even-odd, like a font), so text and washers come out as one mesh.

    Shading comes from face flags: caps and straight walls are flat, curved
    walls smooth (Blender keeps the edge between a flat and a smooth face
    crisp on its own). An edge is only marked sharp where two curved walls
    meet at a sharp corner, so Edit Mode isn't covered in cyan marks.

    With free_edges_only, also writes a bevel_weight_edge attribute (base rim
    0, top rim and corners 1, curved walls 0) for a Bevel modifier limited by
    weight, so the edges on the drawing surface stay sharp.

    taper scales the far end about the origin (0 comes to a point: a cone or
    pyramid); symmetric pulls the shape out both ways from the drawing; fillet
    rounds the join with the surface. spacing > 0 fills the caps with points that
    far apart (and splits long edges), so the shape can be wrapped onto a surface.
    The mesh gets a UV map in real-world scale: caps laid out flat as drawn (so a
    wrapped shape's texture isn't stretched), walls unrolled into strips beside them.
    wall > 0 hollows it out, leaving walls that thick (see wall_rings): open at both ends,
    or with a floor `floor` thick on the drawing surface.
    """
    rings_s = resolve_rings(orient_rings([list(samples)] + [list(h) for h in holes]))
    more, pocket = wall_rings(rings_s, wall, 0.0 if overshoot > 0 else floor, height, symmetric)
    rings_s = [resample_ring(r, spacing) for r in rings_s + more]
    pocket = [resample_ring(r, spacing) for r in pocket]
    polys = [[s[0] for s in r] for r in rings_s]
    ppolys = [[s[0] for s in r] for r in pocket]
    single = len(rings_s) == 1 and not pocket
    bendy = spacing > 0  # caps shade smooth, their rims stay crisp
    bm = bmesh.new()
    if abs(height) < 1e-6:
        uv = UVLayout(bm, polys)
        level = [[bm.verts.new((x, y, 0.0)) for x, y in poly] for poly in polys]
        faces = _cap(bm, level, polys, 0.0, spacing, True)
        for f in faces:
            f.smooth = bendy
        uv.cap(faces, top=True)
    else:
        taper = max(0.0, taper)
        # Pulled downwards: build bottom-up all the same, so the normals face out.
        steps = extrude_rings(height, taper, symmetric, fillet, fillet_segments, sink)
        if overshoot > 0 and not symmetric:  # carry the wall on out past the surface (cutters)
            z0, sc0, off0 = steps[0]
            steps.append((z0 - math.copysign(overshoot, height), sc0, off0))
        steps = sorted(steps, key=lambda r: r[0])
        uv = UVLayout(bm, polys + ppolys, steps[0][0], steps[-1][0])
        miters = [ring_miters(poly) for poly in polys]
        levels, coords = [], []  # per step: a list (one per ring) of BMVerts, or a single apex vert
        for z, sc, off in steps:
            if single and sc < 1e-4 and off < 1e-9:
                levels.append(bm.verts.new((0.0, 0.0, z)))  # comes to a point
                coords.append(None)
                continue
            sc = max(sc, 1e-3)  # with holes it can't come to one point
            xy = [[(x * sc + mx * off, y * sc + my * off) for (x, y), (mx, my) in zip(poly, mit, strict=True)]
                  for poly, mit in zip(polys, miters, strict=True)]
            levels.append([[bm.verts.new((x, y, z)) for x, y in ring] for ring in xy])
            coords.append(xy)
        p_levels = []  # the pocket's rings: (scale, xy, BMVerts) at its floor and at the far end, lowest first
        for z in sorted((math.copysign(floor, height), height)) if pocket else ():
            sc = max(1.0 + (taper - 1.0) * z / height, 1e-3)
            xy = [[(x * sc, y * sc) for x, y in poly] for poly in ppolys]
            p_levels.append((sc, xy, [[bm.verts.new((x, y, z)) for x, y in ring] for ring in xy]))
        far = len(levels) - 1 if height > 0 else 0
        for k, lv in enumerate(levels):
            if isinstance(lv, list) and k in (0, len(levels) - 1):
                cap_rings, cap_xy = lv, coords[k]
                if p_levels and k == far:  # the far end, open into the pocket
                    p_far = p_levels[1 if height > 0 else 0]
                    cap_rings, cap_xy = lv + p_far[2], coords[k] + p_far[1]
                faces = _cap(bm, cap_rings, cap_xy, steps[k][0], spacing * max(steps[k][1], 0.05), k > 0)
                for f in faces:
                    f.smooth = bendy
                uv.cap(faces, top=k > 0)
                if bendy:  # smooth caps: keep their rims sharp
                    for ring in cap_rings:
                        for i in range(len(ring)):
                            e = bm.edges.get((ring[i], ring[(i + 1) % len(ring)]))
                            if e is not None:
                                e.smooth = False
        if p_levels:  # the pocket's floor, facing the far end
            sc, xy, ring_v = p_levels[0 if height > 0 else 1]
            zf = math.copysign(floor, height)
            # wound round the pocket again (as a solid's are) for _cap: one plain ring is taken as it comes
            faces = _cap(bm, [r[::-1] for r in ring_v], [p[::-1] for p in xy], zf, spacing * max(sc, 0.05),
                         height > 0)
            for f in faces:
                f.smooth = bendy
            uv.cap(faces, top=height > 0)
        weight = bm.edges.layers.float.new("bevel_weight_edge") if free_edges_only else None
        for r, samples_r in enumerate(rings_s):
            n = len(samples_r)
            # Wall i runs from sample i to i+1; it's curved unless both ends are
            # control points (curved segments always have samples in between).
            curved = [not (samples_r[i][1] and samples_r[(i + 1) % n][1]) for i in range(n)]
            corner = [samples_r[i][1] and not samples_r[i][2] for i in range(n)]
            ring_at = [lv if not isinstance(lv, list) else lv[r] for lv in levels]
            bands = []  # (lo, hi, smooth per wall, is skirt)
            for k in range(len(ring_at) - 1):
                lo, hi = ring_at[k], ring_at[k + 1]
                skirt = steps[k][2] > 1e-9 or steps[k + 1][2] > 1e-9
                smooth = [curved[i] or skirt for i in range(n)]
                for i in range(n):
                    j = (i + 1) % n
                    if isinstance(lo, list) and isinstance(hi, list):
                        side, kind = bm.faces.new((lo[i], lo[j], hi[j], hi[i])), 'QUAD'
                    elif isinstance(lo, list):
                        side, kind = bm.faces.new((lo[i], lo[j], hi)), 'TOP_POINT'
                    elif isinstance(hi, list):
                        side, kind = bm.faces.new((lo, hi[j], hi[i])), 'BOTTOM_POINT'
                    else:
                        continue
                    side.smooth = smooth[i]
                    uv.wall(r, i, side, kind)
                if isinstance(lo, list) and isinstance(hi, list):
                    bands.append((lo, hi, smooth, skirt))
            for lo, hi, smooth, _skirt in bands:
                for i in range(n):
                    if corner[i] and smooth[i] and smooth[i - 1]:
                        e = bm.edges.get((lo[i], hi[i]))
                        if e is not None:
                            e.smooth = False
            # the fold of a tapered both-ways shape
            if symmetric and len(ring_at) == 3 and isinstance(ring_at[1], list):
                for i in range(n):
                    e = bm.edges.get((ring_at[1][i], ring_at[1][(i + 1) % n]))
                    if e is not None:
                        e.smooth = False
            if weight is not None:
                for k in (0, len(ring_at) - 1):  # the cap on the drawing surface stays sharp
                    lv = ring_at[k]
                    if isinstance(lv, list) and (symmetric or abs(steps[k][0]) > 1e-9):
                        for i in range(n):
                            e = bm.edges.get((lv[i], lv[(i + 1) % n]))
                            if e is not None:
                                e[weight] = 1.0
                for lo, hi, _smooth, skirt in bands:
                    if skirt:
                        continue
                    for i in range(n):
                        e = bm.edges.get((lo[i], hi[i]))
                        if e is not None and corner[i]:
                            e[weight] = 1.0
        for r, samples_r in enumerate(pocket if p_levels else ()):  # the pocket's walls
            n = len(samples_r)
            curved = [not (samples_r[i][1] and samples_r[(i + 1) % n][1]) for i in range(n)]
            lo, hi = p_levels[0][2][r], p_levels[1][2][r]
            for i in range(n):
                j = (i + 1) % n
                side = bm.faces.new((lo[i], lo[j], hi[j], hi[i]))
                side.smooth = curved[i]
                uv.wall(len(rings_s) + r, i, side, 'QUAD')
            for i in range(n):
                e = bm.edges.get((lo[i], hi[i]))
                corner = samples_r[i][1] and not samples_r[i][2]
                if e is not None and corner:
                    if curved[i] and curved[i - 1]:
                        e.smooth = False
                    if weight is not None:
                        e[weight] = 1.0
            e = bm.edges.get((lo[0], hi[0]))
            if e is not None:
                e.seam = True
            for ring in (lo, hi):  # rims: seams round them (and bevelled, if only free edges are)
                for i in range(n):
                    e = bm.edges.get((ring[i], ring[(i + 1) % n]))
                    if e is not None:
                        e.seam = True
                        if weight is not None:
                            e[weight] = 1.0
        for k in (0, len(levels) - 1):  # UV seams: round each cap...
            lv = levels[k]
            if isinstance(lv, list):
                for ring in lv:
                    for i in range(len(ring)):
                        e = bm.edges.get((ring[i], ring[(i + 1) % len(ring)]))
                        if e is not None:
                            e.seam = True
        for r in range(len(polys)):  # ...and down one corner of each ring's walls
            col = [lv if not isinstance(lv, list) else lv[r][0] for lv in levels]
            for a, b in zip(col, col[1:], strict=False):
                e = bm.edges.get((a, b))
                if e is not None:
                    e.seam = True
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return me


class UVLayout:
    """A real-world-scale UV map for a built shape, with nothing overlapping: the top cap
    as drawn, the bottom cap mirrored beside it, and each ring's walls unrolled into a
    strip below them (along the edge by length, up the wall by height). Wrapped shapes
    are laid out from their flat drawing, so a texture isn't stretched over the surface."""

    def __init__(self, bm, polys, zlo=0.0, zhi=0.0):
        self.layer = bm.loops.layers.uv.new("UVMap")
        xs = [q[0] for p in polys for q in p]
        ys = [q[1] for p in polys for q in p]
        self.x0, self.y0 = min(xs), min(ys)
        self.w, self.h = max(xs) - self.x0, max(ys) - self.y0
        self.gap = max(self.w, self.h, 1e-6) * 0.05
        self.zlo, self.zhi = zlo, zhi
        self.along = []  # distance along each ring to each of its samples (and back round to the start)
        for poly in polys:
            n = len(poly)
            acc = [0.0]
            for i in range(n):
                acc.append(acc[-1] + math.dist(poly[i], poly[(i + 1) % n]))
            self.along.append(acc)

    def cap(self, faces, top):
        for f in faces:
            for lp in f.loops:
                x, y = lp.vert.co.x - self.x0, lp.vert.co.y - self.y0
                # seen from below the bottom cap is mirrored, so it sits mirrored beside the top
                lp[self.layer].uv = (x, y) if top else (2 * self.w + self.gap - x, y)

    def wall(self, r, i, face, kind):
        """Ring r's wall i, built as (lo[i], lo[j], hi[j], hi[i]) ('QUAD'), (lo[i], lo[j], apex)
        ('TOP_POINT') or (apex, hi[j], hi[i]) ('BOTTOM_POINT')."""
        a, b = self.along[r][i], self.along[r][i + 1]
        us = {'QUAD': (a, b, b, a), 'TOP_POINT': (a, b, (a + b) / 2), 'BOTTOM_POINT': ((a + b) / 2, b, a)}[kind]
        strip = self.zhi - self.zlo
        top = -self.gap - r * (strip + self.gap)  # each ring's strip below the last
        for lp, u in zip(face.loops, us, strict=True):
            lp[self.layer].uv = (u, top - (self.zhi - lp.vert.co.z))


SMOOTH_COS = math.cos(math.radians(30.0))
CREASE_COS = math.cos(math.radians(14.9))  # a face this far off its vertex's average: a crease


def mesh_islands(tris, n_verts):
    """Connected piece of each triangle (numpy union-find: hook, then pointer-jump)."""
    t = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
    if not len(t):
        return np.zeros(0, dtype=np.int64)
    return joined_up(np.concatenate([t[:, 0], t[:, 1], t[:, 2]]), np.concatenate([t[:, 1], t[:, 2], t[:, 0]]),
                     n_verts)[t[:, 0]]


def joined_up(e0, e1, n_verts):
    """A number for each vertex, the same for all that edges e0-e1 connect."""
    parent = np.arange(n_verts, dtype=np.int64)
    for _round in range(200):
        a, b = parent[e0], parent[e1]
        diff = a != b
        if not diff.any():
            break
        np.minimum.at(parent, np.maximum(a, b)[diff], np.minimum(a, b)[diff])
        while True:  # every vertex straight to its root
            jumped = parent[parent]
            if np.array_equal(jumped, parent):
                break
            parent = jumped
    return parent


def edge_aware_normals_np(me, nmat):
    """edge_aware_normals, all at once with numpy: a (triangles, 3 corners, xyz) array.

    Where every face round a vertex is within 15 degrees of their average (all of a smooth
    surface) the 30 degree rule takes them all, which is just the vertex's smooth normal;
    only corners at a real crease are worked out face by face."""
    P, L, T, V = len(me.polygons), len(me.loops), len(me.loop_triangles), len(me.vertices)
    tv = np.empty(T * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", tv)
    tv = tv.reshape(T, 3)
    tp = np.empty(T, dtype=np.int64)
    me.loop_triangles.foreach_get("polygon_index", tp)
    area = np.empty(P)
    me.polygons.foreach_get("area", area)  # Blender's own (bent quads differ from their triangles)
    area = np.maximum(area, 1e-12)
    pn = np.empty(P * 3)
    try:
        me.polygon_normals.foreach_get("vector", pn)
    except AttributeError:  # Blender before 4.1
        me.polygons.foreach_get("normal", pn)
    pn = pn.reshape(P, 3) @ np.array(nmat).T
    pn /= np.maximum(np.linalg.norm(pn, axis=1), 1e-12)[:, None]
    lv = np.empty(L, dtype=np.int64)
    me.loops.foreach_get("vertex_index", lv)
    lstart = np.empty(P, dtype=np.int64)
    ltotal = np.empty(P, dtype=np.int64)
    me.polygons.foreach_get("loop_start", lstart)
    me.polygons.foreach_get("loop_total", ltotal)
    lp = np.empty(L, dtype=np.int64)  # which face each loop belongs to
    lp[np.repeat(lstart, ltotal) + _ranges(ltotal)] = np.repeat(np.arange(P), ltotal)
    vsum = np.zeros((V, 3))
    w = area[lp]
    for k in range(3):
        vsum[:, k] = np.bincount(lv, weights=pn[lp, k] * w, minlength=V)
    vn = vsum / np.maximum(np.linalg.norm(vsum, axis=1), 1e-12)[:, None]
    out = vn[tv].copy()  # (T, 3, 3): smooth everywhere to start with
    crease = np.zeros(V, dtype=bool)
    crease[lv[(pn[lp] * vn[lv]).sum(axis=1) < CREASE_COS]] = True
    corners = np.flatnonzero(crease[tv].ravel())
    if len(corners):
        order = np.argsort(lv, kind='stable')
        lp_by_v = lp[order]
        count = np.bincount(lv, minlength=V)
        first = np.concatenate(([0], np.cumsum(count)[:-1]))
        cv = tv.ravel()[corners]
        cp = np.repeat(tp, 3)[corners]
        deg = count[cv]
        which = np.repeat(np.arange(len(corners)), deg)
        q = lp_by_v[np.repeat(first[cv], deg) + _ranges(deg)]
        keep = ((pn[q] * pn[cp][which]).sum(axis=1) > SMOOTH_COS) * area[q]
        acc = np.zeros((len(corners), 3))
        for k in range(3):
            acc[:, k] = np.bincount(which, weights=pn[q, k] * keep, minlength=len(corners))
        ln = np.linalg.norm(acc, axis=1)
        acc = np.where((ln > 1e-12)[:, None], acc / np.maximum(ln, 1e-12)[:, None], pn[cp])
        out.reshape(T * 3, 3)[corners] = acc
    return out


def _ranges(counts):
    """0..n-1 for each n in counts, joined: [2, 3] -> [0, 1, 0, 1, 2]."""
    counts = np.asarray(counts, dtype=np.int64)
    if not len(counts):
        return np.zeros(0, dtype=np.int64)
    ends = np.cumsum(counts)
    return np.arange(ends[-1]) - np.repeat(ends - counts, counts)


def edge_aware_normals(me, nmat):
    """Per triangle corner: the normal smoothed over the faces round that corner that meet
    it at under 30 degrees (Blender's Smooth by Angle rule), whatever the shading. A ball,
    flat-shaded or not, bends smoothly; a cube's faces stay flat right up to their edges."""
    if np is not None:
        return [tuple(Vector(c) for c in tri) for tri in edge_aware_normals_np(me, nmat).tolist()]
    pn = [(nmat @ q.normal).normalized() for q in me.polygons]
    area = [q.area for q in me.polygons]
    around = [[] for _v in me.vertices]
    for q in me.polygons:
        for v in q.vertices:
            around[v].append(q.index)
    out = []
    for t in me.loop_triangles:
        n0 = pn[t.polygon_index]
        corners = []
        for v in t.vertices:
            acc = Vector((0.0, 0.0, 0.0))
            for q in around[v]:
                if pn[q].dot(n0) > SMOOTH_COS:
                    acc += pn[q] * max(area[q], 1e-12)
            corners.append(acc.normalized() if acc.length > 1e-12 else n0.copy())
        out.append(tuple(corners))
    return out


class SurfaceWrap:
    """Projects points from a shape's drawing plane onto another object's surface.

    Each point goes straight along the plane's normal (like a projector) to the
    nearest bit of surface, then out along the surface's own (smooth) normal by its
    height, so a shape's top follows the surface too. Points that miss stay on the plane."""

    def __init__(self, target, depsgraph, reach=None):
        self.tree = None
        self.reach = reach or 1.0
        self.verts, self.tris = [], []
        self._tri_vectors = {}
        self._unit = (Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1)))
        ob_eval = target.evaluated_get(depsgraph)
        editing = being_edited(target)
        try:
            me = cage_mesh(target) if editing else ob_eval.to_mesh()
        except RuntimeError:
            return
        try:
            mw = ob_eval.matrix_world.copy()
            nmat = mw.inverted_safe().transposed().to_3x3()
            me.calc_loop_triangles()
            if np is not None:
                local = np.empty(len(me.vertices) * 3)
                me.vertices.foreach_get("co", local)
                local = local.reshape(-1, 3)
                co = local @ np.array(mw.to_3x3()).T + np.array(mw.translation)
                tv = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
                me.loop_triangles.foreach_get("vertices", tv)
                self.verts = co                      # rows read as Vectors where needed
                self.tris = tv.reshape(-1, 3)
                # single precision: plenty for a direction, half the memory on a dense sculpt
                self.tri_normals = edge_aware_normals_np(me, nmat).astype(np.float32) if len(self.tris) else None
                if len(co):
                    self.reach = reach or max(float(np.linalg.norm(co.max(axis=0) - co.min(axis=0))), 1e-3)
            else:
                self.verts = [mw @ v.co for v in me.vertices]
                self.tris = [tuple(t.vertices) for t in me.loop_triangles]
                self.tri_normals = edge_aware_normals(me, nmat)
                if self.verts:
                    lo = Vector((min(v[k] for v in self.verts) for k in range(3)))
                    hi = Vector((max(v[k] for v in self.verts) for k in range(3)))
                    self.reach = reach or max((hi - lo).length, 1e-3)
        finally:
            if not editing:
                ob_eval.to_mesh_clear()
        self.islands = None
        self._island_trees = {}
        if len(self.tris):
            if np is not None:
                self.tree = BVHTree.FromPolygons(self.verts.tolist(), self.tris.tolist())
                self.islands = mesh_islands(self.tris, len(self.verts))
                if len(self.islands) and self.islands.min() == self.islands.max():
                    self.islands = None  # one piece: nothing to keep apart
            else:
                self.tree = BVHTree.FromPolygons(self.verts, self.tris)

    def surface(self, p, n):
        """(point, normal) where p, sent along -n or +n, first meets the surface; None if it doesn't."""
        if self.tree is None:
            return None
        best = None
        for d in (-n, n):
            loc, nor, idx, dist = self.tree.ray_cast(p, d, self.reach)
            if loc is not None and (best is None or dist < best[3]):
                best = (loc, nor, idx, dist)
        if best is None:
            return None
        loc, nor, idx = best[:3]
        return loc, self.normal_at(loc, nor, idx, n)

    def _tri(self, idx):
        """Triangle idx's corners and corner normals as Vectors, kept (a walk comes back to the
        same few triangles hundreds of times)."""
        got = self._tri_vectors.get(idx)
        if got is None:
            if len(self._tri_vectors) > 200000:
                self._tri_vectors.clear()
            got = (*(Vector(self.verts[i]) for i in self.tris[idx]), *(Vector(n) for n in self.tri_normals[idx]))
            self._tri_vectors[idx] = got
        return got

    def normal_at(self, loc, nor, idx, ref=None):
        """The surface's smooth (interpolated) normal at loc on triangle idx (on ref's side, if given)."""
        a, b, c, na, nb, nc = self._tri(idx)
        w = geometry.barycentric_transform(loc, a, b, c, *self._unit)
        normal = na * w.x + nb * w.y + nc * w.z
        if normal.length < 1e-9:
            normal = nor.copy()
        normal.normalize()
        if ref is not None and normal.dot(ref) < 0:
            normal = -normal
        return normal

    def nearest(self, p, ref=None, island=None):
        """(point, smooth normal) of the surface closest to p, or None (on one piece, if given)."""
        tree, tri_of = self.piece(island)
        if tree is None:
            return None
        loc, nor, idx, _dist = tree.find_nearest(p)
        if loc is None:
            return None
        return loc, self.normal_at(loc, nor, tri_of(idx), ref)

    def island_at(self, p):
        """The connected piece nearest p (None when the surface is all one piece)."""
        if self.islands is None or self.tree is None:
            return None
        _loc, _nor, idx, _dist = self.tree.find_nearest(p)
        return None if idx is None else int(self.islands[idx])

    def piece(self, island):
        """(BVH tree, local index -> triangle index) for one connected piece (or the whole)."""
        if island is None or self.islands is None:
            return self.tree, int
        got = self._island_trees.get(island)
        if got is None:
            idx = np.flatnonzero(self.islands == island)
            tree = BVHTree.FromPolygons(self.verts.tolist(), self.tris[idx].tolist())
            got = (tree, lambda i, idx=idx: int(idx[i]))
            self._island_trees[island] = got
        return got

    def verts_near(self, p, radius):
        """The surface's vertices within `radius` of p."""
        if self.tree is None:
            return []
        out = set()
        for _loc, _nor, idx, _dist in self.tree.find_nearest_range(p, radius):
            out.update(int(i) for i in self.tris[idx])
        near = (Vector(self.verts[i]) for i in out)
        return [v for v in near if (v - p).length <= radius]

    def ray(self, origin, direction, island=None):
        """Where a view ray meets the surface (None if it misses), on one piece if given."""
        tree, _tri_of = self.piece(island)
        if tree is None:
            return None
        loc, _nor, _idx, _dist = tree.ray_cast(origin, direction)
        return loc

    def place(self, p, n, z):
        """World position for plane point p (plane normal n) lifted z off the surface."""
        hit = self.surface(p, n)
        if hit is None:
            return p + n * z
        return hit[0] + hit[1] * z


class SurfaceMap:
    """Lays a drawing's flat coordinates onto a surface by walking over it.

    From the anchor (where the drawing started) a point (du, dv) away is reached by
    walking that far over the surface in that direction, keeping to the surface at every
    step. So distances are kept along the surface and a shape wraps right round a ball
    instead of sliding off past its edge, the way a sticker would. `coords` goes back the
    other way, so a click anywhere on the surface lands exactly where it was clicked."""

    def __init__(self, wrap, anchor, n, xaxis, method='WALK'):
        self.wrap = wrap
        self.method = method
        self.ok = False
        self.cache = {}
        self.sign = 1.0
        self.island = None
        if wrap is None or wrap.tree is None:
            return
        n = Vector(n).normalized()
        anchor = Vector(anchor)
        x = Vector(xaxis)
        if method == 'PROJECT':  # straight down along the drawing's normal, from its plane
            self.origin, self.normal = anchor, n
        else:
            hit = wrap.surface(anchor, n) or wrap.nearest(anchor, n)
            if hit is None:
                return
            self.origin, self.normal = hit
            # Stay on the piece the drawing started on: an eye in its socket, a separate part
            # close by, isn't jumped onto halfway (the walk carries straight on over the gap)
            self.island = wrap.island_at(self.origin)
            raw = wrap.nearest(self.origin)
            # Which side of the surface the drawing is on: settled here once, not step by step
            # (at a square edge the next face's normal is side-on and could flip either way)
            self.sign = 1.0 if raw is None or raw[1].dot(self.normal) >= 0 else -1.0
        tu = x - self.normal * x.dot(self.normal)
        if tu.length < 1e-9:
            tu = self.normal.orthogonal()
        self.tu = tu.normalized()
        self.tv = self.normal.cross(self.tu)
        self.step = max(wrap.reach / 240.0, 1e-5)
        self.ok = True

    def walk(self, du, dv):
        """(point, normal, u axis, v axis) after walking (du, dv) over the surface.

        Steps stretch out on flat ground and shrink round bends and over edges; off an open
        edge (a plane's border) it carries on straight, flat, the way it would hang off."""
        p, nrm, fu, fv = self.origin, self.normal, self.tu, self.tv
        dist = math.hypot(du, dv)
        if dist < 1e-12:
            return p, nrm, fu, fv
        d = (fu * du + fv * dv) / dist
        left = dist
        h = min(self.step * 4, dist)
        for _guard in range(4000):
            if left <= 1e-12:
                break
            hh = min(h, left)
            q = p + d * hh
            hit = self._near(q)
            if hit is None or (hit[0] - q).length > hh * 1.5:
                p, left = q, left - hh  # off the object: straight on
                continue
            loc, nn = hit
            c = nn.dot(nrm)
            if c >= 0.9995 and (loc - q).length > hh * 0.05:
                # Pulled back sideways onto the same flat face: that's its edge. A fold (a rim,
                # a cube's edge) has surface just past and below it; an open edge has none.
                probe = q - nrm * hh
                below = self._near(probe)
                if below is not None and (below[0] - probe).length < hh * 1.2 and below[1].dot(nrm) < 0.9995:
                    if hh > self.step * 1.01:
                        h = max(hh * 0.5, self.step)  # come up to the edge in small steps
                        continue
                    rot = nrm.rotation_difference(below[1])  # over the edge and on down the next face
                    d, fu, fv = rot @ d, rot @ fu, rot @ fv
                    d = d - below[1] * d.dot(below[1])
                    if d.length > 1e-12:
                        d.normalize()
                    left -= min((loc - p).length, hh)
                    p, nrm = loc, below[1]
                    continue
                p, left = q, left - hh  # off an open edge: carry on flat
                continue
            if c < 0.9995 and hh > self.step * 1.01:
                h = max(hh * 0.5, self.step)  # a bend or an edge: take it in smaller steps
                continue
            rot = nrm.rotation_difference(nn)  # carry the heading and the axes over the bend
            d, fu, fv = rot @ d, rot @ fu, rot @ fv
            d = d - nn * d.dot(nn)
            if d.length > 1e-12:
                d.normalize()
            p, nrm, left = loc, nn, left - hh
            if c > 0.99999:
                h = min(h * 2, dist)
        return p, nrm, fu, fv

    def _near(self, q):
        hit = self.wrap.nearest(q, island=self.island)
        return None if hit is None else (hit[0], hit[1] * self.sign)

    def ray(self, origin, direction):
        """Where a view ray meets the surface this map lies on."""
        return self.wrap.ray(origin, direction, self.island)

    def point(self, du, dv):
        """(point, normal) on the surface for drawing coordinates (du, dv) from the anchor."""
        key = (round(du, 7), round(dv, 7))
        got = self.cache.get(key)
        if got is None:
            if len(self.cache) > 150000:  # Wrap Detail 256 on a big shape is about 50000
                self.cache.clear()
            if self.method == 'PROJECT':
                p = self.origin + self.tu * du + self.tv * dv
                got = self.wrap.surface(p, self.normal) or (p, self.normal)
            else:
                got = self.walk(du, dv)[:2]
            self.cache[key] = got
        return got

    def place(self, du, dv, z):
        p, nrm = self.point(du, dv)
        return p + nrm * z

    def flat(self, uvs):
        """Do all these points land on the drawing's own flat plane? Then the shape needn't
        bend at all (it's on one flat face) and stays a light mesh."""
        eps = max(self.wrap.reach * 1e-6, 1e-7)
        for du, dv in uvs:
            pnt, _n = self.point(du, dv)
            if abs((pnt - self.origin).dot(self.normal)) > eps:
                return False
        return True

    def coords(self, world):
        """The drawing coordinates (du, dv) that walk to `world` (a point on the surface)."""
        rel = world - self.origin
        g = [rel.dot(self.tu), rel.dot(self.tv)]
        if self.method == 'PROJECT':
            return g[0], g[1]
        target = self._near(world)
        tn = target[1] if target is not None else None
        for _ in range(24):
            loc, n_loc, fu, fv = self.walk(*g)
            if tn is not None and n_loc.dot(tn) < 0.9999:
                # Measure the miss on the clicked face itself: from a flat top, a click down a
                # side is straight "down" there, which the top's own axes can't see
                rot = n_loc.rotation_difference(tn)
                fu, fv = rot @ fu, rot @ fv
            e = world - loc
            cu, cv = e.dot(fu), e.dot(fv)
            g[0] += cu
            g[1] += cv
            if cu * cu + cv * cv < (self.step * 1e-3) ** 2:
                break
        return g[0], g[1]


def map_for(wrap, matrix, anchor, lift=0.0, method='WALK'):
    """The SurfaceMap for a shape object: anchored at local xy `anchor`, on its drawing plane."""
    if wrap is None or wrap.tree is None:
        return None
    m3 = matrix.to_3x3()
    n = (m3 @ Vector((0, 0, 1))).normalized()
    smap = surface_map(wrap, matrix @ Vector((anchor[0], anchor[1], 0.0)) - n * lift, n,
                       m3 @ Vector((1, 0, 0)), method)
    return smap if smap.ok else None


_MAPS = {}  # (surface, anchor, axes, method) -> SurfaceMap, so its walked points are kept


def clear_caches(*_args):
    _WRAPS.clear()
    _CAGES.clear()
    _OTHERS[:] = [None, [], []]
    _MAPS.clear()


def surface_map(wrap, anchor, n, xaxis, method='WALK'):
    """The SurfaceMap for these, reused while they stay the same (a slider changing the
    height or taper doesn't move anything over the surface, so nothing is walked again)."""
    r = lambda v: tuple(round(c, 6) for c in v)  # noqa: E731
    key = (id(wrap), r(anchor), r(n), r(xaxis), method)
    got = _MAPS.get(key)
    if got is not None and got.wrap is wrap:
        return got
    smap = SurfaceMap(wrap, anchor, n, xaxis, method)
    if len(_MAPS) >= 8:
        _MAPS.pop(next(iter(_MAPS)))
    _MAPS[key] = smap
    return smap


def segments_cross(a, b, c, d):
    """Do 2D segments a-b and c-d properly cross?"""
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    d1, d2 = side(c, d, a), side(c, d, b)
    d3, d4 = side(a, b, c), side(a, b, d)
    return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and 0 not in (d1, d2, d3, d4)


def ring_crossings(poly, closed=True):
    """Indices of the edges of a 2D ring (edge i runs from point i to i+1) that cross another."""
    n = len(poly)
    m = n if closed else n - 1
    out = set()
    boxes = []
    for i in range(m):
        a, b = poly[i], poly[(i + 1) % n]
        boxes.append((min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1])))
    for i in range(m):
        for j in range(i + 2, m):
            if closed and i == 0 and j == m - 1:
                continue  # neighbours across the closing point
            bi, bj = boxes[i], boxes[j]
            if bi[1] < bj[0] or bj[1] < bi[0] or bi[3] < bj[2] or bj[3] < bi[2]:
                continue
            if segments_cross(poly[i], poly[(i + 1) % n], poly[j], poly[(j + 1) % n]):
                out.update((i, j))
    return out


def rings_crossings(polys, own_only=False):
    """(ring, edge) of every edge of some closed 2D rings that crosses another edge, in its
    own ring or another (only its own with `own_only`). A sweep along x, so only edges side
    by side get compared."""
    segs = []
    for r, poly in enumerate(polys):
        n = len(poly)
        for i in range(n):
            a, b = poly[i], poly[(i + 1) % n]
            segs.append((min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1]), r, i, n, a, b))
    segs.sort(key=lambda s: s[0])
    out = set()
    active = []
    for s in segs:
        active = [t for t in active if t[1] >= s[0]]
        for t in active:
            if t[3] < s[2] or s[3] < t[2]:
                continue
            if t[4] == s[4]:
                d = abs(t[5] - s[5])
                if d <= 1 or d == s[6] - 1:  # neighbours share a point
                    continue
            elif own_only:
                continue
            if segments_cross(t[7], t[8], s[7], s[8]):
                out.update(((t[4], t[5]), (s[4], s[5])))
        active.append(s)
    return out


def _edge_key(a, b):
    return (a, b) if a < b else (b, a)


def _cdt_rings(rings, eps):
    """Every triangle between the rings' points, the rings' edges among them (where they
    cross, split there): (samples one after another, their points, ring of each edge, the
    triangulation), or None if it can't be made."""
    flat = [s for r in rings for s in r]
    pts = [s[0] for s in flat]
    edges, edge_ring, at = [], [], 0
    for i, r in enumerate(rings):
        edges += [(at + k, at + (k + 1) % len(r)) for k in range(len(r))]
        edge_ring += [i] * len(r)
        at += len(r)
    try:
        out = geometry.delaunay_2d_cdt([Vector(p) for p in pts], edges, [], 0, eps)
    except Exception:
        return None
    return flat, pts, edges, edge_ring, out


def _faces_by_edge(faces):
    by_edge = {}
    for f, tri in enumerate(faces):
        for k in range(len(tri)):
            by_edge.setdefault(_edge_key(tri[k], tri[(k + 1) % len(tri)]), []).append(f)
    return by_edge


def resolve_rings(rings, eps=1e-9):
    """Rings of samples [(xy, is_control, smooth)] that cross or touch (a hole drawn over the
    edge, pieces that overlap, an outline that crosses itself) traced again as the outlines
    of the solid they make between them, so the walls still meet the caps. Even-odd, like
    the caps and the preview: where a hole hangs over the edge, the part inside is cut out
    and the part outside is solid. Where outlines only touch at a point, each side is
    pulled back a hair there so the mesh stays closed. Rings that don't meet come back as
    they are."""
    got = _cdt_rings(rings, eps)
    if got is None:
        return rings
    flat, pts, edges, edge_ring, out = got
    o_verts, o_edges, o_faces, _o_vorig, o_eorig = out[:5]
    if (len(o_verts) == len(pts) and all(len(e) <= 1 for e in o_eorig)
            and sum(1 for e in o_eorig if e) == len(edges)):
        return rings  # nothing crosses, touches or overlaps
    flip = {_edge_key(a, b) for (a, b), orig in zip(o_edges, o_eorig, strict=True) if len(orig) % 2}
    by_edge = _faces_by_edge(o_faces)
    # solid or open, triangle by triangle: outside is open, and every outline edge crossed
    # swaps it over
    solid = [None] * len(o_faces)
    todo = []
    for e, fs in by_edge.items():
        if len(fs) == 1 and solid[fs[0]] is None:
            solid[fs[0]] = e in flip
            todo.append(fs[0])
    while todo:
        f = todo.pop()
        tri = o_faces[f]
        for k in range(len(tri)):
            e = _edge_key(tri[k], tri[(k + 1) % len(tri)])
            for g in by_edge[e]:
                if solid[g] is None:
                    solid[g] = solid[f] != (e in flip)
                    todo.append(g)
    return _trace_solid(flat, pts, edge_ring, out, solid, by_edge) or rings


def region_rings(rings, inside, eps=1e-9):
    """The outlines of a region the rings' edges mark out: the rings split the plane into
    cells, and `inside(xy)` says, for a point in each cell, whether that cell is in. Wound
    with the region on their left; [] if no cell is."""
    rings = [r for r in rings if len(r) >= 3]
    got = _cdt_rings(rings, eps) if rings else None
    if got is None:
        return []
    flat, pts, _edges, edge_ring, out = got
    o_verts, o_edges, o_faces = out[:3]
    border = {_edge_key(a, b) for (a, b), orig in zip(o_edges, out[4], strict=True) if orig}
    by_edge = _faces_by_edge(o_faces)
    co = [(v[0], v[1]) for v in o_verts]

    def area(f):
        a, b, c = (co[i] for i in o_faces[f][:3])
        return abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]))

    cell = [-1] * len(o_faces)
    keep = []
    for f0 in range(len(o_faces)):
        if cell[f0] >= 0:
            continue
        c, members, todo = len(keep), [f0], [f0]
        cell[f0] = c
        while todo:
            tri = o_faces[todo.pop()]
            for k in range(len(tri)):
                e = _edge_key(tri[k], tri[(k + 1) % len(tri)])
                if e in border:
                    continue
                for g in by_edge[e]:
                    if cell[g] < 0:
                        cell[g] = c
                        members.append(g)
                        todo.append(g)
        big = max(members, key=area)  # tested at its biggest triangle's middle: well clear of its edges
        x, y = (sum(co[i][j] for i in o_faces[big][:3]) / 3 for j in (0, 1))
        keep.append(bool(inside((x, y))))
    return _trace_solid(flat, pts, edge_ring, out, [keep[c] for c in cell], by_edge)


def _trace_solid(flat, pts, edge_ring, out, solid, by_edge):
    """The border of the triangles marked solid, as rings of samples wound with the solid
    on their left ([] if there are none)."""
    o_verts, o_edges, o_faces, o_vorig, o_eorig = out[:5]
    co = [(v[0], v[1]) for v in o_verts]
    from_ring = {_edge_key(a, b): edge_ring[orig[0]] for (a, b), orig in zip(o_edges, o_eorig, strict=True) if orig}
    nxt = {}
    for f, tri in enumerate(o_faces):
        if not solid[f] or len(tri) != 3:
            continue
        a, b, c = tri
        (ax, ay), (bx, by), (cx, cy) = co[a], co[b], co[c]
        if (bx - ax) * (cy - ay) - (cx - ax) * (by - ay) < 0:
            b, c = c, b
        for u, w in ((a, b), (b, c), (c, a)):
            if not any(solid[g] for g in by_edge[_edge_key(u, w)] if g != f):
                nxt.setdefault(u, []).append(w)

    def heading(u, w):
        return math.atan2(co[w][1] - co[u][1], co[w][0] - co[u][0])

    def turn(u, v, w):
        """How far round (clockwise) from looking back along u-v to looking along v-w: the
        open wedge on the solid side at v."""
        return (heading(v, u) - heading(v, w)) % math.tau or math.tau

    loops, used = [], set()
    for u0, ws in nxt.items():
        for w0 in ws:
            if (u0, w0) in used:
                continue
            loop, u, w = [], u0, w0
            while (u, w) not in used:
                used.add((u, w))
                loop.append((u, w))
                options = [x for x in nxt.get(w, ()) if (w, x) not in used or (w, x) == (u0, w0)]
                if not options:
                    break
                u, w = w, min(options, key=lambda x, u=u, w=w: turn(u, w, x))
            if len(loop) >= 3:
                loops.append(loop)
    if not loops:
        return []
    seen = {}
    for loop in loops:
        for _u, w in loop:
            seen[w] = seen.get(w, 0) + 1
    size = max(max(p[0] for p in pts) - min(p[0] for p in pts), max(p[1] for p in pts) - min(p[1] for p in pts))
    result = []
    for loop in loops:
        ring = []
        for k, (u, v) in enumerate(loop):
            w = loop[(k + 1) % len(loop)][1]
            xy = co[v]
            if seen[v] > 1:  # where outlines touch: a hair into the solid, along the middle of its wedge
                reach = min(1e-5 * size, 0.25 * math.dist(co[u], xy), 0.25 * math.dist(xy, co[w]))
                mid = heading(v, u) - turn(u, v, w) * 0.5
                xy = (xy[0] + math.cos(mid) * reach, xy[1] + math.sin(mid) * reach)
            orig = o_vorig[v]
            if len(orig) == 1 and from_ring.get(_edge_key(u, v)) == from_ring.get(_edge_key(v, w)):
                ring.append((xy, flat[orig[0]][1], flat[orig[0]][2]))
            else:  # where outlines cross or meet: a corner
                ring.append((xy, True, False))
        result.append(ring)
    return result


ARC_STEP = math.radians(10.0)  # how finely a wall rounds an inside corner


def offset_ring(samples, dist):
    """A ring of samples (wound with the solid on its left) moved `dist` into the solid,
    edge by edge. Where the solid turns away from it (an inside corner) the moved edges
    are joined by an arc round the corner; where it turns in, they meet at a point. Where
    `dist` is more than the shape allows, the result crosses itself: erode_rings keeps
    only what's really `dist` in."""
    n = len(samples)
    out = []
    for i in range(n):
        p0, p1, p2 = samples[i - 1][0], samples[i][0], samples[(i + 1) % n][0]
        ax, ay, la = _unit(p1[0] - p0[0], p1[1] - p0[1])
        bx, by, lb = _unit(p2[0] - p1[0], p2[1] - p1[1])
        if not la:
            ax, ay = bx, by
        if not lb:
            bx, by = ax, ay
        n1, n2 = (-ay, ax), (-by, bx)  # left of each edge: into the solid
        turn = ax * by - ay * bx
        dot = ax * bx + ay * by
        _xy, ctrl, smooth = samples[i]
        if turn > 1e-9 and 1.0 + dot > 0.02:  # turning in: the moved edges meet
            k = dist / (1.0 + dot)
            out.append(((p1[0] + (n1[0] + n2[0]) * k, p1[1] + (n1[1] + n2[1]) * k), ctrl, smooth))
        elif turn > 1e-9 or (abs(turn) <= 1e-9 and dot > 0):  # straight on, or too sharp to meet
            out.append(((p1[0] + n1[0] * dist, p1[1] + n1[1] * dist), ctrl, smooth))
            if not (abs(turn) <= 1e-9 and dot > 0):
                out.append(((p1[0] + n2[0] * dist, p1[1] + n2[1] * dist), ctrl, smooth))
        else:  # turning away (or straight back): round the corner, `dist` from it
            a1 = math.atan2(n1[1], n1[0])
            sweep = (a1 - math.atan2(n2[1], n2[0])) % math.tau or math.pi
            steps = max(1, math.ceil(sweep / ARC_STEP))
            for k in range(steps + 1):
                a = a1 - sweep * k / steps
                end = k in (0, steps)
                out.append(((p1[0] + math.cos(a) * dist, p1[1] + math.sin(a) * dist), end, True))
    return dedupe_ring(out, eps=dist * 1e-6)


def _far_from(q, segs, limit):
    """Is point q at least `limit` from every segment?"""
    x, y = q
    lim2 = limit * limit
    for (ax, ay), (bx, by) in segs:
        if (min(ax, bx) - x > limit or x - max(ax, bx) > limit
                or min(ay, by) - y > limit or y - max(ay, by) > limit):
            continue
        dx, dy = bx - ax, by - ay
        ln = dx * dx + dy * dy
        u = 0.0 if ln < 1e-18 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / ln))
        ex, ey = ax + dx * u - x, ay + dy * u - y
        if ex * ex + ey * ey < lim2:
            return False
    return True


def erode_rings(rings, dist):
    """The part of a solid at least `dist` in from every edge, as rings of samples wound
    with it on their left ([] when nothing is that far in). `rings`: wound the same way
    and not crossing (as orient_rings and resolve_rings leave them).

    Every ring moved in by `dist` marks out the cells it could be; a cell is in when it's
    inside the solid and `dist` clear of every edge, so overlaps, folds and shapes too
    thin for the wall all come out right without special cases."""
    rings = [r for r in rings if len(r) >= 3]
    if dist <= 0 or not rings:
        return rings
    polys = [[s[0] for s in r] for r in rings]
    segs = [(p[i], p[(i + 1) % len(p)]) for p in polys for i in range(len(p))]
    limit = dist * (1.0 - 1e-6)
    # only the rings round a point, and the edges near it, need looking at (a grid of copies
    # can be thousands of them)
    boxes = [_bbox(p) for p in polys]
    rings_at = _BoxGrid(boxes)
    segs_at = _BoxGrid([(min(a[0], b[0]) - limit, max(a[0], b[0]) + limit,
                         min(a[1], b[1]) - limit, max(a[1], b[1]) + limit) for a, b in segs])

    def inside(q):
        x, y = q
        n = sum(1 for j in rings_at.at(x, y) if boxes[j][0] <= x <= boxes[j][1] and boxes[j][2] <= y <= boxes[j][3]
                and point_in_poly(q, polys[j]))
        return n % 2 == 1 and _far_from(q, [segs[k] for k in segs_at.at(x, y)], limit)

    return region_rings([offset_ring(r, dist) for r in rings], inside)


# ---------------------------------------------------------------------------
# Repeat: copies of some of a shape's outlines in a row (or a grid), or round a centre
# ---------------------------------------------------------------------------

REPEAT_ITEMS = (('OFF', "Off", "No copies"),
                ('ROW', "Row", "Copies in a row, each a step on from the last (more rows make a grid)"),
                ('ROUND', "Round", "Copies turned round a centre: bolt holes, petals, spokes, a clock face"))
REPEAT_MAX = 64  # copies in a row or round, and rows in a grid


def repeat_settings(r):
    """A repeat (the operator's, or one saved with a shape) as a plain dict, or None for none.

    from / to: the run of the shape's outlines it copies (the first is 0)."""
    if not r or r.get("mode", 'OFF') not in {'ROW', 'ROUND'}:
        return None
    return {"mode": str(r["mode"]), "count": max(1, min(REPEAT_MAX, int(r.get("count", 1)))),
            "offset": tuple(float(v) for v in r.get("offset", (0.0, 0.0))),
            "rows": max(1, min(REPEAT_MAX, int(r.get("rows", 1)))), "row_spacing": float(r.get("row_spacing", 0.0)),
            "stagger": bool(r.get("stagger", False)), "centre": tuple(float(v) for v in r.get("centre", (0.0, 0.0))),
            "angle": float(r.get("angle", math.tau)), "from": int(r.get("from", 0)), "to": int(r.get("to", 0))}


def repeat_moves(rep):
    """Where each copy goes, the original first: (cos, sin, dx, dy), a turn about the
    drawing's origin and then a move."""
    n = rep["count"]
    if rep["mode"] == 'ROUND':
        cx, cy = rep["centre"]
        sweep = max(-math.tau, min(math.tau, rep["angle"]))
        if abs(abs(sweep) - math.tau) < 1e-6:  # all the way round: evenly, the last one short of the first
            step = sweep / n
        else:  # part of the way: the first at the start, the last at the end
            step = sweep / (n - 1) if n > 1 else 0.0
        out = []
        for i in range(n):
            c, s = math.cos(step * i), math.sin(step * i)
            out.append((c, s, cx - (c * cx - s * cy), cy - (s * cx + c * cy)))
        return out
    ox, oy = rep["offset"]
    ln = math.hypot(ox, oy)
    px, py = (-oy / ln, ox / ln) if ln > 1e-12 else (0.0, 1.0)  # more rows go off to the row's left
    rs = rep["row_spacing"]
    out = []
    for j in range(rep["rows"]):
        k0 = 0.5 if rep["stagger"] and j % 2 else 0.0  # every other row half a step on: a honeycomb
        out += [(1.0, 0.0, ox * (i + k0) + px * rs * j, oy * (i + k0) + py * rs * j) for i in range(n)]
    return out


def _moved(ring, mv):
    c, s, dx, dy = mv
    return [((c * x - s * y + dx, s * x + c * y + dy), ctrl, smooth) for (x, y), ctrl, smooth in ring]


def repeat_rings(group, rep, merge=True):
    """The rings of `group` (even-odd among themselves, like a letter and its holes) copied
    as `rep` says. Copies that overlap or touch are merged into one piece: a point is in
    if it's in any copy. (merge=False: just the copies, for a quick look.)"""
    group = [r for r in group if len(r) >= 3]
    moves = repeat_moves(rep)
    if len(moves) < 2 or not group:
        return group
    if not merge:
        return [_moved(r, mv) for mv in moves for r in group]
    polys = [[s[0] for s in r] for r in group]
    x0, x1, y0, y1 = _bbox([q for p in polys for q in p])
    pad = max(x1 - x0, y1 - y0) * 1e-6
    copies, boxes = [], []
    for mv in moves:
        rings = [_moved(r, mv) for r in group]
        bx0, bx1, by0, by1 = _bbox([s[0] for r in rings for s in r])
        copies.append(rings)
        boxes.append((bx0 - pad, bx1 + pad, by0 - pad, by1 + pad))
    grid = _BoxGrid(boxes, max(x1 - x0, y1 - y0))
    # copies whose boxes meet, in clusters: each copy on its own is kept as it is
    parent = list(range(len(copies)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, j in grid.pairs():
        parent[root(j)] = root(i)
    clusters = {}
    for i in range(len(copies)):
        clusters.setdefault(root(i), []).append(i)

    def inside(q):
        x, y = q
        for i in grid.at(x, y):
            bx0, bx1, by0, by1 = boxes[i]
            if bx0 <= x <= bx1 and by0 <= y <= by1:
                c, s, dx, dy = moves[i]
                u, v = x - dx, y - dy
                back = (c * u + s * v, c * v - s * u)  # where it is on the original
                if sum(point_in_poly(back, p) for p in polys) % 2:
                    return True
        return False

    out = []
    for members in clusters.values():
        rings = [r for i in members for r in copies[i]]
        if len(members) > 1:
            rings = region_rings(rings, inside) or rings
        out += rings
    return out


def repeat_after_delete(rep, i):
    """The repeat once outline i is taken out of the shape: the run it copies moves with it."""
    if rep is None or i >= rep["to"]:
        return rep
    return dict(rep, **{"from": rep["from"] - (i < rep["from"]), "to": rep["to"] - 1})


def shape_rings(outlines, resolution, rep=None):
    """Rings of samples to build a shape from: its outlines sampled (any too small to make a
    ring left out), with the run of them `rep` repeats copied. Returns (rings, the outlines
    kept, rep with its run counted among those), or None if the first outline is too small."""
    sampled = [dedupe_ring(sample_outline(o, resolution)) for o in outlines]
    if not sampled or len(sampled[0]) < 3:
        return None
    kept = [i for i, s in enumerate(sampled) if len(s) >= 3]
    rings = [sampled[i] for i in kept]
    if rep is not None:
        a = sum(1 for i in kept if i < rep["from"])
        b = sum(1 for i in kept if i < rep["to"])
        rep = dict(rep, **{"from": a, "to": b})
        if b > a:
            rings = rings[:a] + rings[b:] + repeat_rings(rings[a:b], rep)
    return rings, [outlines[i] for i in kept], rep


def smoothed_normals(uvs, points, radius):
    """Each point's surface normal averaged with its neighbours' within `radius` (measured
    over the drawing), so heights can't cross in a crease tighter than the shape is thick."""
    normals = [n for _p, n in points]
    if radius <= 1e-9 or len(uvs) < 2:
        return normals
    if np is not None:
        U = np.asarray(uvs, dtype=float)
        Nn = np.asarray([tuple(n) for n in normals], dtype=float)
        # The normals are summed in small cells (a sixth of the radius across), each weighed
        # at its middle: the same smoothing, without weighing every pair of points (a dense
        # shape has tens of thousands)
        step = radius / 6.0
        cell = np.floor(U / step).astype(np.int64)
        _keys, inv = np.unique(cell, axis=0, return_inverse=True)
        inv = inv.reshape(-1)
        count = np.bincount(inv).astype(float)
        mid = np.zeros((len(count), 2))
        np.add.at(mid, inv, U)
        mid /= count[:, None]
        summed = np.zeros((len(count), 3))
        np.add.at(summed, inv, Nn)
        out = np.empty_like(Nn)
        # the points a square tile at a time (at least the radius across, at most about 1500
        # tiles), each against the cells within reach of its tile
        span = U.max(axis=0) - U.min(axis=0)
        size = max(radius, math.sqrt(float(span[0] * span[1]) / 1500.0))
        tile = np.floor(U / size).astype(np.int64)
        tiles, tinv = np.unique(tile, axis=0, return_inverse=True)
        tinv = tinv.reshape(-1)
        order = np.argsort(tinv, kind='stable')
        ends = np.searchsorted(tinv[order], np.arange(len(tiles) + 1))
        for t in range(len(tiles)):
            lo, hi = tiles[t] * size - radius - step, (tiles[t] + 1) * size + radius + step
            near = np.all((mid >= lo) & (mid <= hi), axis=1)
            m, n_sum = mid[near], summed[near]
            for a in range(ends[t], ends[t + 1], 2048):
                idx = order[a:min(a + 2048, ends[t + 1])]
                d = np.sqrt(((U[idx][:, None, :] - m[None, :, :]) ** 2).sum(axis=2))
                w = np.clip(1.0 - d / radius, 0.0, None) ** 2
                out[idx] = w @ n_sum
        ln = np.linalg.norm(out, axis=1)
        keep = (ln > 1e-9) & ((out * Nn).sum(axis=1) > 0)
        out = np.where(keep[:, None], out / np.maximum(ln, 1e-12)[:, None], Nn)
        return [Vector(n) for n in out.tolist()]
    kd = KDTree(len(uvs))
    for i, (u, v) in enumerate(uvs):
        kd.insert((u, v, 0.0), i)
    kd.balance()
    out = []
    for (u, v), n in zip(uvs, normals, strict=True):
        acc = Vector((0.0, 0.0, 0.0))
        for _co, j, dist in kd.find_range((u, v, 0.0), radius):
            w = 1.0 - dist / radius
            acc += normals[j] * (w * w)
        out.append(acc.normalized() if acc.length > 1e-9 and acc.dot(n) > 0 else n)
    return out


def relax_folds(keys, points, faces, smap, rounds=6, steps=8):
    """Smooth out any patch of a wrapped shape that came out turned inside out.

    On a lumpy or faceted surface (round a low-poly eye socket, say) neighbouring points
    can take different ways over a ridge and cross over. Those faces are found by comparing
    their way round on the surface with their way round in the drawing; the points around
    them (not the outline) are relaxed over the surface until it lies flat again. A ball or
    a cylinder never has any, so nothing moves there."""
    if not faces:
        return points
    n = len(keys)
    nbrs = [set() for _i in range(n)]
    edge_use = {}
    for f in faces:
        for a, b in zip(f, f[1:] + f[:1], strict=True):
            if a != b:
                nbrs[a].add(b)
                nbrs[b].add(a)
                e = (a, b) if a < b else (b, a)
                edge_use[e] = edge_use.get(e, 0) + 1
    ring = {i for e, c in edge_use.items() if c == 1 for i in e}

    def uv_area(f):
        return sum(keys[a][0] * keys[b][1] - keys[b][0] * keys[a][1] for a, b in zip(f, f[1:] + f[:1], strict=True))

    def folded():
        bad = []
        for f in faces:
            ps = [points[i][0] for i in f]
            nm = Vector((0.0, 0.0, 0.0))
            for a, b in zip(ps, ps[1:] + ps[:1], strict=True):
                nm += a.cross(b)
            ref = sum((points[i][1] for i in f), Vector((0.0, 0.0, 0.0)))
            if nm.dot(ref) * uv_area(f) < 0:
                bad.append(f)
        return bad

    bad = folded()
    if not bad:
        return points
    points = list(points)
    for _round in range(rounds):
        region = {i for f in bad for i in f}
        for _grow in range(2):
            region |= {j for i in region for j in nbrs[i]}
        free = [i for i in region if i not in ring and nbrs[i]]
        for _step in range(steps):
            for i in free:
                avg = sum((points[j][0] for j in nbrs[i]), Vector((0.0, 0.0, 0.0))) / len(nbrs[i])
                hit = smap._near(avg)
                if hit is not None:
                    nrm = hit[1] if hit[1].dot(points[i][1]) >= 0 else -hit[1]
                    points[i] = (hit[0], nrm)
        bad = folded()
        if not bad:
            break
    return points


def fold_depths(cells, points, normals, side):
    """How far each point can go along its normal (`side` 1, or -1 for inwards) before a cell it's a
    corner of closes up and turns inside out, as it does past the middle of a bend: {point: distance},
    for those with a limit."""
    out = {}
    for cell in cells:
        for k in range(1, len(cell) - 1):
            i, j, m = cell[0], cell[k], cell[k + 1]
            e, f = points[j] - points[i], points[m] - points[i]
            de, df = (normals[j] - normals[i]) * side, (normals[m] - normals[i]) * side
            up = normals[i] + normals[j] + normals[m]
            # the area seen from above, at distance t: a + b t + c t^2
            a = e.cross(f).dot(up)
            if a < 0:
                e, f, de, df, a = f, e, df, de, -a
            if a < 1e-30:
                continue
            b = (de.cross(f) + e.cross(df)).dot(up)
            c = de.cross(df).dot(up)
            root = b * b - 4 * a * c
            if root < 0 or (b >= 0 and c >= 0):
                continue  # never closes
            low = -b + math.sqrt(root)
            if low <= 0:
                continue
            t = 2 * a / low
            for q in (i, j, m):
                if t < out.get(q, math.inf):
                    out[q] = t
    return out


def wrap_mesh(me, matrix, smap, anchor, lift=0.0, cutter=False):
    """Move a flat-built shape's vertices onto the surface: walked out from the anchor,
    heights out from the surface, along its normal smoothed over about the shape's thickness.
    A cutter goes no deeper than where its sides meet: past there it would be inside out, and
    leave a lump of what it should have cut away."""
    if smap is None:
        return
    inv = matrix.inverted_safe()
    m3 = matrix.to_3x3()
    sx = (m3 @ Vector((1, 0, 0))).length or 1.0
    sy = (m3 @ Vector((0, 1, 0))).length or 1.0
    sz = (m3 @ Vector((0, 0, 1))).length or 1.0
    keys, index, key_of = [], {}, []
    for v in me.vertices:
        key = (round((v.co.x - anchor[0]) * sx, 7), round((v.co.y - anchor[1]) * sy, 7))
        if key not in index:
            index[key] = len(keys)
            keys.append(key)
        key_of.append(index[key])
    points = [smap.point(u, v) for u, v in keys]
    zs = [v.co.z for v in me.vertices]
    z0 = min(zs) if zs else 0.0
    bottom = [[key_of[i] for i in f.vertices] for f in me.polygons
              if all(abs(zs[i] - z0) < 1e-9 for i in f.vertices)]
    fold_key = (hash(tuple(keys)), hash(tuple(map(tuple, bottom))))
    relaxed = smap.cache.get(("relaxed", fold_key))
    if relaxed is None:  # the base doesn't change when only the height or taper does
        relaxed = relax_folds(keys, points, bottom, smap)
        smap.cache[("relaxed", fold_key)] = relaxed
    points = relaxed
    thick = max((abs(z) * sz for z in zs), default=0.0) + abs(lift)
    normals = smoothed_normals(keys, points, thick * 3.0)
    limits = {}
    if cutter:
        ends = {-1: z0, 1: max(zs, default=0.0)}
        for side, z in ends.items():
            cells = [[key_of[i] for i in f.vertices] for f in me.polygons
                     if all(abs(zs[i] - z) < 1e-9 for i in f.vertices)]
            limits[side] = fold_depths(cells, [q[0] for q in points], normals, side)
    for v, i in zip(me.vertices, key_of, strict=True):
        out = v.co.z * sz + lift
        if limits:
            side = -1 if out < 0 else 1
            out = side * min(abs(out), 0.95 * limits[side].get(i, math.inf))
        v.co = inv @ (points[i][0] + normals[i] * out)
    me.update()


def wrap_spacing_xy(poly, detail):
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    size = max(max(xs) - min(xs), max(ys) - min(ys), 1e-6)
    return size / max(4, int(detail))


def build_curve(name, points, height, bevel, bevel_segments, resolution, holes=()):
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '2D'
    cu.fill_mode = 'BOTH'
    cu.resolution_u = max(1, resolution)
    h = abs(height)
    b = min(bevel, h * 0.5) if h > 0 else 0.0
    cu.extrude = max(h * 0.5 - b, 0.0)
    if b > 0:
        cu.bevel_mode = 'ROUND'
        cu.bevel_depth = b
        cu.bevel_resolution = max(0, bevel_segments - 1)
        cu.offset = -b
    # One spline per outline: Blender's 2D fill makes one inside another a hole by itself.
    for ring in [points] + [h for h in holes if len(h) >= 2]:
        sp = cu.splines.new('BEZIER')
        sp.bezier_points.add(len(ring) - 1)
        sp.use_cyclic_u = True
        for bp, p in zip(sp.bezier_points, ring, strict=True):
            bp.co = (p["co"][0], p["co"][1], 0.0)
            if curved(p):
                # smooth points, and corners between curved edges (a cog's rounded gaps)
                bp.handle_left_type = bp.handle_right_type = 'FREE'
                bp.handle_left = (p["h_in"][0], p["h_in"][1], 0.0)
                bp.handle_right = (p["h_out"][0], p["h_out"][1], 0.0)
            else:
                bp.handle_left_type = bp.handle_right_type = 'VECTOR'
    return cu


def stored_world_matrix(ob):
    """An object's world matrix rebuilt from its saved transform and parents.

    The redo panel re-runs the tool right after an undo, when Blender's
    computed matrix_world (even from the evaluated depsgraph) can still be
    identity, which put parented shapes and cutters in the wrong place.
    location/rotation/scale and parent inverses are saved data, so they're
    always right. (Constraints and bone parents aren't taken into account.)
    """
    m = ob.matrix_basis.copy()
    while ob.parent is not None:
        m = ob.matrix_parent_inverse @ m
        ob = ob.parent
        m = ob.matrix_basis @ m
    return m


def parent_keep_world(context, obj, parent, world):
    """Parent obj to parent while keeping obj at `world`."""
    parent_world = stored_world_matrix(parent)
    obj.parent = parent
    obj.matrix_parent_inverse = parent_world.inverted()
    obj.matrix_basis = world


def is_closed(ob, depsgraph):
    """Is the object's evaluated mesh closed (every edge between exactly two faces)?"""
    ob_eval = ob.evaluated_get(depsgraph)
    try:
        me = ob_eval.to_mesh()
    except RuntimeError:
        return False
    try:
        if me is None or not len(me.polygons):
            return False
        if np is not None:
            ei = np.empty(len(me.loops), dtype=np.int64)
            me.loops.foreach_get("edge_index", ei)
            return bool((np.bincount(ei, minlength=len(me.edges)) == 2).all())
        use = [0] * len(me.edges)
        for lp in me.loops:
            use[lp.edge_index] += 1
        return all(u == 2 for u in use)
    finally:
        ob_eval.to_mesh_clear()


def pick_solver(mod, target, depsgraph):
    """Blender 4.5's Manifold boolean when it can be used (it needs closed meshes, and skips
    anything else without a word): far quicker, and clean where Exact leaves stray edges
    with several cuts in one object. Exact otherwise. The shapes themselves are always closed."""
    solvers = {i.identifier for i in mod.bl_rna.properties['solver'].enum_items}
    mod.solver = 'MANIFOLD' if 'MANIFOLD' in solvers and is_closed(target, depsgraph) else 'EXACT'


def folds(me):
    """Does the mesh go through itself? A shape wrapped round a bend tighter than it's deep does.
    (Only worth asking of a wrapped one: sides that just touch, like a wall's two bevels, count.)"""
    if not len(me.polygons):
        return False
    faces = [tuple(p.vertices) for p in me.polygons]
    tree = BVHTree.FromPolygons([v.co for v in me.vertices], faces)
    return any(a < b and set(faces[a]).isdisjoint(faces[b]) for a, b in tree.overlap(tree))


JOIN_DEPTH = 1e-5


def join_depth(target, origin):
    """How far inside the surface a joined shape starts. Resting right on it, rounding can leave it
    a millionth above: not touching, so a separate piece inside the same mesh."""
    corners = [target.matrix_world @ Vector(c) for c in target.bound_box]
    return JOIN_DEPTH * max(1e-3, *(abs(v) for c in (*corners, Vector(origin)) for v in c))


def corners_of(me):
    """The mesh's vertices, as (n, 3) floats."""
    co = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    return co.reshape(-1, 3)


def weld_slivers(me, before, matrix, most):
    """Close up the hair-thin faces a join leaves where the shape is flush with an edge: edges
    shorter than `most` in the world, and only at corners the join made (`before` is corners_of the
    mesh as it was), so fine detail that was there already is never touched."""
    if np is None or before is None or not len(me.edges):
        return
    co = corners_of(me)
    ends = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", ends)
    ends = ends.reshape(-1, 2)
    turn = np.array(matrix.to_3x3(), dtype=np.float64)
    short = ends[(((co[ends[:, 0]] - co[ends[:, 1]]) @ turn.T) ** 2).sum(axis=1) < most * most]
    if not len(short):
        return
    whole = np.dtype((np.void, 12))  # (+ 0.0 turns -0.0 into 0.0: they're compared as bytes)
    ids = np.unique(short)
    kept = np.isin(np.ascontiguousarray(co[ids] + 0.0).view(whole).ravel(),
                   np.ascontiguousarray(before + 0.0).view(whole).ravel())
    old = dict(zip(ids.tolist(), kept.tolist(), strict=True))
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    into = {}
    for a, b in short.tolist():
        while a in into:
            a = into[a]
        while b in into:
            b = into[b]
        if a == b or (old[a] and old[b] and ((co[a] != co[b]).any() or (before == co[a]).all(axis=1).sum() > 1)):
            continue  # both there before (unless a solver has made one corner into two)
        into[b if old[a] else a] = a if old[a] else b
    onto = {}
    for v in into:
        end = into[v]
        while end in into:
            end = into[end]
        onto[bm.verts[v]] = bm.verts[end]
    if onto:
        # a face that would meet itself is dropped by the weld: then the slivers are better left
        was, gaps = bm.calc_volume(signed=True), sum(len(e.link_faces) != 2 for e in bm.edges)
        bmesh.ops.weld_verts(bm, targetmap=onto)
        if sum(len(e.link_faces) != 2 for e in bm.edges) <= gaps \
                and abs(bm.calc_volume(signed=True) - was) <= 1e-3 * abs(was):
            bm.to_mesh(me)
    bm.free()


def match_materials(mod, obj):
    """A shape with a material (the surface's): its faces keep it in the object it joins or
    cuts, through the object's own slot for that material (added if it has none)."""
    if any(m is not None for m in obj.data.materials) and hasattr(mod, "material_mode"):
        mod.material_mode = 'TRANSFER'


def add_bevel(obj, width, segments, free_only):
    mod = obj.modifiers.new("Bevel", 'BEVEL')
    mod.width = width
    mod.segments = segments
    # Edge weights from build_mesh: base rim 0, everything else 1.
    mod.limit_method = 'WEIGHT' if free_only else 'ANGLE'
    mod.harden_normals = False


def join_into(context, obj, target, bent=False):
    """Boolean-union obj (with its modifiers) into target's own mesh, then delete obj.

    The union goes first in target's stack, so target's existing modifiers
    (bevels, mirrors...) now apply to the merged shape too.
    """
    mod = target.modifiers.new("ShapeDrawJoin", 'BOOLEAN')
    mod.operation = 'UNION'
    match_materials(mod, obj)
    mod.show_viewport = False  # judge the object without the union in it
    pick_solver(mod, target, context.evaluated_depsgraph_get())
    mod.use_self = bent and folds(obj.data)
    mod.show_viewport = True
    mod.object = obj
    before = corners_of(target.data) if np is not None else None
    most = 10 * join_depth(target, obj.matrix_world.translation)
    try:
        with context.temp_override(object=target, active_object=target,
                                   selected_objects=[target], selected_editable_objects=[target]):
            bpy.ops.object.modifier_move_to_index(modifier=mod.name, index=0)
            bpy.ops.object.modifier_apply(modifier=mod.name)
    except RuntimeError as exc:
        print("Shape Draw join failed:", exc)
        if mod.name in target.modifiers:
            target.modifiers.remove(mod)
        return False
    weld_slivers(target.data, before, target.matrix_world, most)
    me = obj.data
    bpy.data.objects.remove(obj, do_unlink=True)
    if me.users == 0:
        bpy.data.meshes.remove(me)
    return True


# ---------------------------------------------------------------------------
# Edit Mode: drawing on the mesh being edited, and putting shapes straight into it
# ---------------------------------------------------------------------------

NEW_FACES = "shape_draw_new"  # marks a shape's own faces while it's being merged
OLD_PARTS = "shape_draw_old"  # and what the merged mesh takes the place of
EXACT_MOST = 20000            # faces: a second try with the Exact solver on more could take a minute
_CHANGES = [0, 0]             # go up whenever a mesh / an object changes, so nothing out of date is reused
_CAGES = {}                   # object name -> (change it was read at, BVHTree of the mesh being edited)
_OTHERS = [None, [], []]      # what the boxes were read for, and the other meshes' boxes


def _on_change(_scene, depsgraph):
    if depsgraph.id_type_updated('MESH'):
        _CHANGES[0] += 1
    if depsgraph.id_type_updated('OBJECT'):
        _CHANGES[1] += 1


def being_edited(ob):
    """Is ob a mesh open in Edit Mode?"""
    return ob is not None and ob.type == 'MESH' and ob.mode == 'EDIT'


def edited_object(context, target):
    """The mesh in Edit Mode that a shape drawn on `target` (or on nothing) goes into."""
    if being_edited(target):
        return target
    if being_edited(context.view_layer.objects.active):
        return context.view_layer.objects.active
    return next((o for o in context.objects_in_mode_unique_data if being_edited(o)), None)


def edit_result(choice, height, symmetric, target, free=False):
    """What an Edit Mode shape does ('JOIN', 'CUT' or 'ADD'), for the tool's setting. `free`: it's
    drawn on a plane of its own, which can go anywhere through the mesh."""
    if choice != 'AUTO':
        return choice
    if not free and not being_edited(target):  # drawn on something else, or on the ground beside it
        return 'ADD'
    return 'CUT' if height < 0 and not symmetric else 'JOIN'


def cage_mesh(ob):
    """The mesh being edited as it is now, without its modifiers. Read only."""
    ob.update_from_editmode()
    return ob.data


def cage_tree(ob):
    got = _CAGES.get(ob.name)
    if got is None or got[0] != _CHANGES[0]:
        bm = bmesh.from_edit_mesh(ob.data)
        bm.verts.index_update()
        bm.faces.index_update()
        got = (_CHANGES[0], BVHTree.FromBMesh(bm))
        if len(_CAGES) >= 3:
            _CAGES.pop(next(iter(_CAGES)))
        _CAGES[ob.name] = got
    return got[1]


def _others(context, depsgraph):
    """The other meshes in view while one is being edited, with their boxes in the world (kept
    until an object changes: this is asked on every mouse move)."""
    seen = [o for o in context.visible_objects if o.type == 'MESH' and not being_edited(o)]
    key = (_CHANGES[1], len(seen), hash(tuple(o.name for o in seen)))
    if _OTHERS[0] != key:
        low, high = [], []
        for o in seen:
            corners = [o.matrix_world @ Vector(c) for c in o.evaluated_get(depsgraph).bound_box]
            low.append([min(c[k] for c in corners) for k in range(3)])
            high.append([max(c[k] for c in corners) for k in range(3)])
        _OTHERS[:] = [key, low, high]
    return seen, _OTHERS[1], _OTHERS[2]


def _boxes_hit(low, high, origin, direction):
    """Which of the boxes the ray goes through."""
    if not low:
        return []
    if np is None:
        return list(range(len(low)))
    way = np.array([d if abs(d) > 1e-12 else 1e-12 for d in direction])
    pad = 1e-5
    a, b = (np.array(low) - pad - np.array(origin)) / way, (np.array(high) + pad - np.array(origin)) / way
    near, far = np.minimum(a, b).max(axis=1), np.maximum(a, b).min(axis=1)
    return np.nonzero((far >= near) & (far >= 0))[0].tolist()


def cast(context, depsgraph, origin, direction):
    """What the ray hits first, as Scene.ray_cast gives it. In Edit Mode a mesh being edited is hit
    as it really is, not with its modifiers (a cut into the smoothed or mirrored surface would miss
    the mesh), and from a tree that's kept: Scene.ray_cast makes a new one every time there, which
    takes far too long for each mouse move over a dense mesh."""
    if context.mode != 'EDIT_MESH':
        return context.scene.ray_cast(depsgraph, origin, direction)
    hit, best = (False, Vector(), Vector(), -1, None, Matrix()), math.inf
    seen, low, high = _others(context, depsgraph)
    # the ones being edited first: they win over anything in exactly the same place
    todo = [o for o in context.objects_in_mode_unique_data if being_edited(o) and o.visible_get()]
    todo += [seen[i] for i in _boxes_hit(low, high, origin, direction)]
    for ob in todo:
        mw = ob.matrix_world
        try:
            inv = mw.inverted()
        except ValueError:  # scaled to nothing
            continue
        start, along = inv @ origin, (inv.to_3x3() @ direction).normalized()
        if being_edited(ob):
            loc, nor, idx = _cage_hit(ob, start, along)
        else:
            try:
                ok, loc, nor, idx = ob.evaluated_get(depsgraph).ray_cast(start, along)
            except RuntimeError:  # nothing in it to hit
                continue
            loc = loc if ok else None
        if loc is None:
            continue
        at = mw @ loc
        far = (at - origin).dot(direction)
        if far < best - (1e-6 * max(far, at.length) if hit[0] else 0.0):  # nearer by a rounding error isn't nearer
            best = far
            hit = (True, at, (inv.to_3x3().transposed() @ nor).normalized(), idx, ob, mw.copy())
    return hit


def on_face(point, normal, corners):
    """Where a ray hit a face, moved onto it exactly: how far off it is goes up with how far away
    the ray started. The level is read from the corners, unless the face isn't flat."""
    levels = [c.dot(normal) for c in corners or ()]
    if not levels:
        return point
    low, high = min(levels), max(levels)
    if high - low > 1e-5 * max((c - corners[0]).length for c in corners):
        return point
    return point + normal * ((low if low == high else sum(levels) / len(levels)) - point.dot(normal))


def _cage_hit(ob, start, along):
    """(point, normal, face) where a ray in ob's own space meets the mesh being edited."""
    tree = cage_tree(ob)
    bm = bmesh.from_edit_mesh(ob.data)
    bm.faces.ensure_lookup_table()
    for _hidden in range(256):  # hidden faces don't get in the way
        loc, nor, idx, _d = tree.ray_cast(start, along)
        if loc is None or not bm.faces[idx].hide:
            return loc, nor, idx
        start = loc + along * max(1e-6, (loc - start).length * 1e-5)
    return None, None, -1


def parts_in_box(me, lo, hi):
    """(which faces are in a connected part of me that reaches into the box, are there loose edges
    or vertices)."""
    if np is None:
        return [True] * len(me.polygons), True
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    ends = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", ends)
    _roots, part = np.unique(joined_up(ends[0::2], ends[1::2], n), return_inverse=True)
    low, high = np.full((len(_roots), 3), np.inf), np.full((len(_roots), 3), -np.inf)
    np.minimum.at(low, part, co)
    np.maximum.at(high, part, co)
    reached = ((low <= np.array(hi)) & (high >= np.array(lo))).all(axis=1)
    corner_v, corner_e = np.empty(len(me.loops), dtype=np.int64), np.empty(len(me.loops), dtype=np.int64)
    me.loops.foreach_get("vertex_index", corner_v)
    me.loops.foreach_get("edge_index", corner_e)
    first = np.empty(len(me.polygons), dtype=np.int64)
    me.polygons.foreach_get("loop_start", first)
    loose = len(np.unique(corner_e)) < len(me.edges) or len(np.unique(corner_v)) < n
    return reached[part[corner_v[first]]].tolist(), loose


def volume_and_gaps(me, touching=False):
    """(volume, how many edges aren't between exactly two faces). With `touching`, four is fine too:
    two sides that meet along an edge, as they do where a shape was folded."""
    fine = (2, 4) if touching else (2,)
    bm = bmesh.new()
    bm.from_mesh(me)
    v = bm.calc_volume(signed=True), sum(len(e.link_faces) not in fine for e in bm.edges)
    bm.free()
    return v


def unfolded(context, shape):
    """A copy of a shape that goes through itself, made into one plain solid, or None if Blender
    can't. Cut with as it is, the parts it covers twice would be left in the mesh as crumbs."""
    ob = bpy.data.objects.new("Shape Draw shape", shape)
    context.scene.collection.objects.link(ob)
    try:
        mod = ob.modifiers.new("Unfold", 'BOOLEAN')
        mod.operation, mod.solver, mod.use_self = 'UNION', 'EXACT', True
        mod.operand_type = 'COLLECTION'  # with none picked, it's joined with itself
        dg = context.evaluated_depsgraph_get()
        got = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    finally:
        bpy.data.objects.remove(ob, do_unlink=True)
    was, now = volume_and_gaps(shape)[0], volume_and_gaps(got, touching=True)
    if now[1] == 0 and 0.5 * was < now[0] < 2 * was:
        return got
    bpy.data.meshes.remove(got)
    return None


def drop_crumbs(me, new, size, taken, folded, joined=False):
    """Take out the loose bits a cut can leave behind: any with no thickness to speak of next to
    the shape's `size`, and after a shape that went through itself (`folded`) small ones that are
    mostly cut faces (`new`), and any made of nothing else, since they were inside the cut. Never
    the biggest piece. `taken` is the volume cut away. After a join onto a curved surface (`joined`),
    the specks and bubbles sealed in where the two meet. Returns which faces of what's left are new."""
    if np is None or not len(me.polygons):
        return new
    n = len(me.vertices)
    ends = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", ends)
    root = joined_up(ends[0::2], ends[1::2], n)
    me.calc_loop_triangles()
    tris = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", tris)
    tris = tris.reshape(-1, 3)
    of = np.empty(len(me.loop_triangles), dtype=np.int64)
    me.loop_triangles.foreach_get("polygon_index", of)
    parts, part = np.unique(root[tris[:, 0]], return_inverse=True)
    if len(parts) < 2:
        return new
    co = corners_of(me).astype(np.float64)
    a = co[parts[part]]  # each part measured from a corner of its own
    a, b, c = (co[tris[:, k]] - a for k in range(3))
    volume = np.bincount(part, np.einsum('ij,ij->i', a, np.cross(b, c)) / 6)
    areas = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2
    area = np.bincount(part, areas)
    fresh = np.bincount(part, areas * np.array(new, dtype=np.float64)[of]) / np.maximum(area, 1e-30)
    drop = 3 * np.abs(volume) < 1e-4 * size * area
    if joined:
        drop |= (fresh > 0.4) & (np.abs(volume) < 0.002 * abs(taken))
    elif folded:
        drop |= (fresh > 0.45) & (np.abs(volume) < 0.02 * abs(taken))
        drop |= fresh > 0.95
    drop[np.argmax(volume)] = False
    if not drop.any():
        return new
    gone = np.zeros(len(me.polygons), dtype=bool)
    gone[of] = drop[part]
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.delete(bm, geom=[f for f, g in zip(bm.faces[:], gone.tolist(), strict=True) if g], context='FACES')
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    bm.to_mesh(me)
    bm.free()
    return [f for f, g in zip(new, gone.tolist(), strict=True) if not g]


def _merged(context, ob, shape, how, bent):
    """The part of ob's mesh that `shape` (a mesh, in ob's own space) reaches, joined with it or cut
    by it: (new mesh, which of ob's faces it takes the place of). The mesh is None if nothing would
    change, or False if Blender got it wrong. `bent`: it's wrapped, so it may go through itself."""
    body = cage_mesh(ob).copy()  # its own datablock, not in Edit Mode
    made, objects = [body], []
    try:
        for i, slot in enumerate(ob.material_slots):
            if i < len(body.materials):
                body.materials[i] = slot.material  # (a slot can belong to the object)
        co = [v.co for v in shape.vertices]
        lo, hi = ([f(v[k] for v in co) for k in range(3)] for f in (min, max))
        pad = 1e-5 * max(1e-3, *(b - a for a, b in zip(lo, hi, strict=True)))
        reached, loose = parts_in_box(body, [v - pad for v in lo], [v + pad for v in hi])
        if not any(reached):
            return None, []
        if loose or not all(reached):  # leave the rest of the mesh out of it
            bm = bmesh.new()
            bm.from_mesh(body)
            bmesh.ops.delete(bm, geom=[f for f, r in zip(bm.faces[:], reached, strict=True) if not r], context='FACES')
            bmesh.ops.delete(bm, geom=[e for e in bm.edges if not e.link_faces], context='EDGES')
            bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
            bm.to_mesh(body)
            bm.free()
        folded = bent and folds(shape)
        tidy = unfolded(context, shape) if folded else None
        as_drawn, shape = shape, tidy or shape
        if tidy is not None:
            made.append(tidy)
        objects = [bpy.data.objects.new("Shape Draw body", body), bpy.data.objects.new("Shape Draw shape", shape)]
        for o in objects:
            context.scene.collection.objects.link(o)
        mod = objects[0].modifiers.new("Merge", 'BOOLEAN')
        mod.operation = 'UNION' if how == 'JOIN' else 'DIFFERENCE'
        mod.show_viewport = False
        dg = context.evaluated_depsgraph_get()
        pick_solver(mod, objects[0], dg)
        # What a closed mesh turns into is checked: no more can go or be added than fits in the
        # shape's box, and it stays closed. Now and then (a shape folded through itself round a
        # tight corner) a solver loses the mesh or leaves it in tatters
        was, gaps = volume_and_gaps(body)
        closed = gaps == 0 and was > 0
        most = math.prod(b - a + 2 * pad for a, b in zip(lo, hi, strict=True)) + abs(was) * 1e-4
        least = abs(was) * 1e-4
        mod.object = objects[1]
        mod.show_viewport = True
        # A shape joined onto a surface it's wrapped round stands out from it: more has to be added
        least_added = 0.01 * abs(volume_and_gaps(shape)[0]) if folded and how == 'JOIN' else -least
        tries = [(mod.solver, shape, '')]
        if len(body.polygons) + len(shape.polygons) <= EXACT_MOST:
            if mod.solver == 'MANIFOLD':  # it turns some meshes down, without a word
                tries.append(('EXACT', shape, ''))
            if tidy is not None:  # often neater, but not to be trusted on its own
                tries.append(('EXACT', as_drawn, ''))
                tries.append(('EXACT', as_drawn, 'SELF'))  # slow, but it copes with the most
            tries.append(('EXACT', shape, 'BIGGER'))
        out, new, fewest, changed, volume = None, [], (math.inf, 0), False, was
        for solver, operand, extra in tries:
            if extra and closed and not fewest[0]:
                break  # good enough: no holes, only sides that touch
            if extra == 'BIGGER':
                # Sides that are almost in line with the mesh's, but not quite, can leave gaps: once
                # more with the shape a hair bigger (not if it just didn't touch the mesh)
                if not (closed and changed):
                    break
                mid = Matrix.Translation([(a + b) / 2 for a, b in zip(lo, hi, strict=True)])
                shape.transform(mid @ Matrix.Scale(1 + 2e-5, 4) @ mid.inverted())
            mod.solver, objects[1].data = solver, operand
            mod.use_self = extra == 'SELF' or (folded and tidy is None)
            dg = context.evaluated_depsgraph_get()
            got = bpy.data.meshes.new_from_object(objects[0].evaluated_get(dg), preserve_all_data_layers=True,
                                                  depsgraph=dg)
            made.append(got)
            marks = got.attributes.get(NEW_FACES)
            fresh = [False] * len(got.polygons)
            if marks is not None and marks.domain == 'FACE':
                marks.data.foreach_get("value", fresh)
            if not any(fresh) and (len(got.polygons), len(got.vertices)) == (len(body.polygons), len(body.vertices)):
                continue  # untouched
            changed, v, gaps, holes = True, was, 0, 0
            if closed:
                v, gaps = volume_and_gaps(got)
                # (the sides of a folded shape can touch: that's no hole)
                holes = volume_and_gaps(got, touching=True)[1] if folded and gaps else gaps
                low, high = (-most, least) if how == 'CUT' else (least_added, most)
                if not low <= v - was <= high or holes > 12:  # (a hairline gap is no reason to refuse it)
                    continue
                if out is not None and operand is not shape and abs(v - volume) > 0.01 * abs(volume - was):
                    continue
            if (holes, gaps) < fewest:
                out, new, fewest, volume = got, fresh, (holes, gaps), v
            if not gaps:
                break
        if out is None:
            return (False if changed else None), []
        made.remove(out)
        if closed and (how == 'CUT' or bent):
            new = drop_crumbs(out, new, max(b - a for a, b in zip(lo, hi, strict=True)),
                              was - volume, folded, how == 'JOIN')
        out.vertices.foreach_set("select", [False] * len(out.vertices))
        out.edges.foreach_set("select", [False] * len(out.edges))
        out.polygons.foreach_set("select", new)
        world = stored_world_matrix(ob)
        weld_slivers(out, corners_of(body) if np is not None else None, world,
                     10 * join_depth(ob, world @ shape.vertices[0].co))
        return out, reached
    finally:
        for o in objects:
            bpy.data.objects.remove(o, do_unlink=True)
        for me in made:
            bpy.data.meshes.remove(me)


def into_edit_mesh(context, ob, shape_ob, world, how, material="", bent=False, add_missed=False):
    """Put a finished shape (an object nothing else uses yet, placed at `world`) into ob, a mesh
    open in Edit Mode, and leave its faces selected. Returns what happened: 'JOIN', 'CUT', 'ADD',
    'NONE' if a cut didn't reach the mesh, or 'FAILED' if Blender couldn't make it (nothing is changed).
    `add_missed`: a cut that doesn't reach the mesh is added as a part of its own instead.
    The shape's object is used up."""
    context.scene.collection.objects.link(shape_ob)
    plain = shape_ob.data
    try:
        dg = context.evaluated_depsgraph_get()
        shape = bpy.data.meshes.new_from_object(shape_ob.evaluated_get(dg), depsgraph=dg)  # with its bevel
    finally:
        bpy.data.objects.remove(shape_ob, do_unlink=True)
        bpy.data.meshes.remove(plain)
    out = None
    try:
        to_ob = stored_world_matrix(ob).inverted_safe() @ world
        shape.transform(to_ob)
        if to_ob.determinant() < 0:
            shape.flip_normals()
        weights = shape.attributes.get("bevel_weight_edge")
        if weights is not None:  # its bevel is made: the mesh's own bevels aren't to see them
            shape.attributes.remove(weights)
        # Its UVs go on the mesh's own map, if it has one, and its seams only in with others
        # (they show as red lines)
        cage = cage_mesh(ob)
        for layer in list(shape.uv_layers)[0 if cage.uv_layers.active is None else 1:]:
            shape.uv_layers.remove(layer)
        if shape.uv_layers:
            shape.uv_layers[0].name = cage.uv_layers.active.name
        seams = [False] * len(cage.edges)
        cage.edges.foreach_get("use_seam", seams)
        if not any(seams):
            shape.edges.foreach_set("use_seam", [False] * len(shape.edges))
        # the material of the face it was drawn on, or the one new faces would get
        names = [slot.material.name if slot.material else "" for slot in ob.material_slots]
        index = names.index(material) if material and material in names else ob.active_material_index
        shape.materials.clear()
        for slot in ob.material_slots:
            shape.materials.append(slot.material)
        shape.polygons.foreach_set("material_index", [index if names else 0] * len(shape.polygons))
        shape.attributes.new(NEW_FACES, 'BOOLEAN', 'FACE').data.foreach_set("value", [True] * len(shape.polygons))

        reached = []
        if how != 'ADD':
            out, reached = _merged(context, ob, shape, how, bent)
            if out is False:
                out = None
                return 'FAILED'
            if out is None and how == 'CUT' and not add_missed:
                return 'NONE'
        if out is None:
            how, reached = 'ADD', []
            shape.polygons.foreach_set("select", [True] * len(shape.polygons))
        bpy.ops.mesh.select_all(action='DESELECT')
        bm = bmesh.from_edit_mesh(ob.data)
        # What was there is marked: adding a mesh makes every reference to a face or vertex out of
        # date, and new ones can come before old ones
        if any(reached):
            old = bm.faces.layers.int.new(OLD_PARTS)
            for f, r in zip(bm.faces, reached, strict=True):
                if r:
                    f[old] = 1
        if bm.verts.layers.shape:
            old = bm.verts.layers.int.new(OLD_PARTS)
            for v in bm.verts:
                v[old] = 1
        fresh = out or shape
        marks = fresh.attributes.get(NEW_FACES)
        if marks is not None:  # done with, and it would be left on the mesh
            fresh.attributes.remove(marks)
        bm.from_mesh(fresh)
        old = bm.verts.layers.int.get(OLD_PARTS)
        if old is not None:  # the new ones in place in every shape key, not at the origin
            keys = bm.verts.layers.shape.values()
            for v in bm.verts:
                if not v[old]:
                    for key in keys:
                        v[key] = v.co
            bm.verts.layers.int.remove(old)
        old = bm.faces.layers.int.get(OLD_PARTS)
        if old is not None:
            bmesh.ops.delete(bm, geom=[f for f in bm.faces if f[old]], context='FACES')
            bm.faces.layers.int.remove(bm.faces.layers.int[OLD_PARTS])
        bm.select_flush_mode()
        bmesh.update_edit_mesh(ob.data, loop_triangles=True, destructive=True)
        return how
    finally:
        for me in (shape, out):
            if me is not None:
                bpy.data.meshes.remove(me)


# ---------------------------------------------------------------------------
# Re-editing: the outline is stored on the object it built
# ---------------------------------------------------------------------------

OUTLINE_KEY = "shape_draw"
WRAP_LINK = "shape_draw_wrap_ob"  # the object a shape is wrapped onto


def store_outline(ob, points, height, output, resolution, free_only, bevel, bevel_segments, base_z, cut,
                  taper=1.0, symmetric=False, **extra):
    """Save what built `ob`, in the object's own local XY plane (z = base_z)."""
    holes = [h for h in extra.get("holes", ()) if h]
    ob[OUTLINE_KEY] = {
        "version": 1, "points": _flat_points(points), "height": float(height), "output": output,
        "resolution": int(resolution), "free_only": bool(free_only), "bevel": float(bevel),
        "bevel_segments": int(bevel_segments), "base_z": float(base_z), "cut": bool(cut),
        "taper": float(taper), "symmetric": bool(symmetric),
        # base fillet and wrapping (0.3): wrap_target is the object it's wrapped onto
        "fillet": float(extra.get("fillet", 0.0)), "fillet_segments": int(extra.get("fillet_segments", 4)),
        "wrap_target": str(extra.get("wrap_target", "")), "wrap_detail": int(extra.get("wrap_detail", 32)),
        "lift": float(extra.get("lift", 0.0)), "sink": bool(extra.get("sink", False)),
        "wrap_anchor": [float(v) for v in extra.get("wrap_anchor", (0.0, 0.0))],
        "wrap_method": str(extra.get("wrap_method", 'WALK')),
        # holes and separate pieces (0.4): every extra outline's points, one after another
        "holes": [v for h in holes for v in _flat_points(h)], "hole_sizes": [len(h) for h in holes],
        # wall thickness (0.5): 0 is solid
        "wall": float(extra.get("wall", 0.0)), "floor": float(extra.get("floor", 0.0)),
        # a cut drawn on a plane of its own (0.6): not into a surface, so it can go either way
        "free_cut": bool(extra.get("free_cut", False)),
        # how many vertices it made (0.6): a different number means the mesh has been changed since
        "verts": len(ob.data.vertices) if ob.type == 'MESH' else 0,
    }
    rep = repeat_settings(extra.get("repeat"))
    if rep is not None:  # copies (0.5), of the run of outlines from / to (0 is the first)
        ob[OUTLINE_KEY]["repeat"] = dict(rep, offset=list(rep["offset"]), centre=list(rep["centre"]))
    # A real link to the object it's wrapped onto, which follows a rename (the name above is
    # kept as well, for files from 0.3.0 / 0.3.1)
    target = bpy.data.objects.get(extra.get("wrap_target") or "") if extra.get("wrap_target") else None
    if target is not None:
        ob[WRAP_LINK] = target
    elif WRAP_LINK in ob:
        del ob[WRAP_LINK]


OUTLINE_EXTRA = ("fillet", "fillet_segments", "wrap_target", "wrap_detail", "lift", "sink", "wrap_anchor",
                 "wrap_method", "holes", "wall", "floor", "free_cut", "repeat")


def outline_extra(d):
    return {k: d[k] for k in OUTLINE_EXTRA}


def load_outline(ob):
    """The stored outline as a plain dict (points as point dicts), or None."""
    data = ob.get(OUTLINE_KEY) if ob is not None else None
    if not data:
        return None
    d = data.to_dict() if hasattr(data, "to_dict") else dict(data)
    d["points"] = _unflat_points(d.get("points", []))
    flat = _unflat_points(d.get("holes", []))
    holes, at = [], 0
    for n in d.pop("hole_sizes", []):
        holes.append(flat[at:at + int(n)])
        at += int(n)
    d["holes"] = [h for h in holes if h]
    d.setdefault("taper", 1.0)  # outlines saved by 0.2
    d["symmetric"] = bool(d.get("symmetric", False))
    for k, v in (("fillet", 0.0), ("fillet_segments", 4), ("wrap_target", ""), ("wrap_detail", 32), ("lift", 0.0),
                 ("sink", False), ("wall", 0.0), ("floor", 0.0), ("free_cut", False)):
        d.setdefault(k, v)
    d["wrap_anchor"] = tuple(d.get("wrap_anchor", (0.0, 0.0)))
    d["repeat"] = repeat_settings(d.get("repeat"))
    link = ob.get(WRAP_LINK)
    if link is not None and hasattr(link, "name") and not isinstance(link, str):
        d["wrap_target"] = link.name  # renamed since: follow it
    d.setdefault("wrap_method", 'WALK')
    return d


_WRAPS = {}  # (object, cut ignored) -> (fingerprint, SurfaceWrap): re-read only when it changes


def _fingerprint(ob_eval):
    """Cheap test for "same surface as last time": vertex count, placement and positions.
    (Curves and text are turned into a mesh for a moment to read them.)"""
    if np is None:
        return None
    editing = being_edited(ob_eval.original)
    temp = ob_eval.type != 'MESH' and not editing
    try:
        me = cage_mesh(ob_eval.original) if editing else ob_eval.to_mesh() if temp else ob_eval.data
    except RuntimeError:
        return None
    try:
        if me is None:
            return None
        co = np.empty(len(me.vertices) * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        return (len(me.vertices), len(me.polygons), tuple(round(v, 6) for row in ob_eval.matrix_world for v in row),
                hash(co.tobytes()))
    finally:
        if temp:
            ob_eval.to_mesh_clear()


def make_wrap(target, ignore=None):
    """A SurfaceWrap for `target`, looking past the cut `ignore` makes in it (its own hole).

    The redo panel rebuilds the shape on every slider change: the surface underneath
    hasn't changed, so it's kept and only read again when the object does change."""
    if target is None:
        return None
    mods = [m for m in target.modifiers if m.type == 'BOOLEAN' and ignore is not None
            and m.object is ignore and m.show_viewport]
    for m in mods:
        m.show_viewport = False
    try:
        if mods:
            bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        key = (target.name, ignore.name if ignore is not None else "")
        try:
            fp = _fingerprint(target.evaluated_get(dg))
        except (ReferenceError, RuntimeError):
            fp = None
        got = _WRAPS.get(key)
        if fp is not None and got is not None and got[0] == fp:
            return got[1]
        wrap = SurfaceWrap(target, dg)
        if fp is not None:
            if len(_WRAPS) >= 3:  # a dense sculpt's surface can be big: keep only a few
                _WRAPS.pop(next(iter(_WRAPS)))
            _WRAPS[key] = (fp, wrap)
        return wrap
    finally:
        for m in mods:
            m.show_viewport = True
        if mods:
            bpy.context.view_layer.update()


def outline_owner(ob):
    """The object whose outline an edit should open: `ob` itself, else its newest live cut."""
    if ob is None:
        return None
    if OUTLINE_KEY in ob:
        return ob
    if ob.type == 'MESH':
        for mod in reversed(ob.modifiers):
            if mod.type == 'BOOLEAN' and mod.object is not None and OUTLINE_KEY in mod.object:
                return mod.object
    return None


def rebuild_from_outline(ob, d, wrap=None, smap=None):
    """Replace ob's mesh / curve data from outline dict d, keeping the object as it is.

    Modifiers, materials, transform and parent all stay. Returns the old data
    (no longer used by ob) so callers can restore or free it.
    """
    old = ob.data
    pts = d["points"]
    holes = d.get("holes", [])
    if d["output"] == 'CURVE':
        h = d["height"] * (2 if d.get("symmetric") else 1)
        new = build_curve(old.name, pts, h, d["bevel"], d["bevel_segments"], d["resolution"], holes=holes)
    else:
        got = shape_rings([pts, *holes], d["resolution"], d.get("repeat"))
        if got is None:
            return None
        samples, *hole_samples = got[0]
        target = bpy.data.objects.get(d.get("wrap_target") or "")
        if target is not None and wrap is None:
            wrap = make_wrap(target, ignore=ob)
        if target is None:
            wrap = None
        if wrap is not None and smap is None:
            smap = map_for(wrap, ob.matrix_world, d.get("wrap_anchor", (0.0, 0.0)), d.get("lift", 0.0),
                           d.get("wrap_method", 'WALK'))
            if smap is None:
                wrap = None
        spacing = wrap_spacing_xy([s[0] for r in got[0] for s in r], d.get("wrap_detail", 32)) \
            if wrap is not None else 0.0
        new = build_mesh(old.name, samples, d["height"], free_edges_only=d["free_only"],
                         taper=d.get("taper", 1.0), symmetric=d.get("symmetric", False),
                         fillet=d.get("fillet", 0.0), fillet_segments=d.get("fillet_segments", 4), spacing=spacing,
                         overshoot=cut_overshoot(d["height"], spacing) if d["cut"] else 0.0,
                         sink=d.get("sink", False), holes=hole_samples, wall=d.get("wall", 0.0),
                         floor=d.get("floor", 0.0))
        if wrap is not None:
            wrap_mesh(new, ob.matrix_world, smap, d.get("wrap_anchor", (0.0, 0.0)), d.get("lift", 0.0),
                      cutter=d["cut"])
    for mat in old.materials:
        new.materials.append(mat)
    ob.data = new
    return old


# ---------------------------------------------------------------------------
# Viewport drawing helpers
# ---------------------------------------------------------------------------

def format_length(context, value):
    """Length in the scene's units (2 m, 35 cm, 1' 4\"...), plain metres as a fallback."""
    us = context.scene.unit_settings
    if us.system != 'NONE':
        try:
            return bpy.utils.units.to_string(
                us.system, 'LENGTH', value * us.scale_length, precision=3,
                split_unit=us.use_separate, compatible_unit=False)
        except Exception:
            pass
    return f"{value:.3f}".rstrip("0").rstrip(".")


# Scene length unit -> the suffix Blender's unit parser reads (Adaptive: the system's base unit)
UNIT_SUFFIX = {
    'KILOMETERS': "km", 'METERS': "m", 'CENTIMETERS': "cm", 'MILLIMETERS': "mm", 'MICROMETERS': "um",
    'MILES': "mi", 'FEET': "'", 'INCHES': '"', 'THOU': "thou",
}
UNIT_LABEL = dict(UNIT_SUFFIX, MICROMETERS="µm", FEET="ft", INCHES="in")


def typed_unit(context):
    """The unit a bare typed number is read in, for labels ('' when the scene has no units)."""
    us = context.scene.unit_settings
    if us.system == 'NONE':
        return ""
    if us.length_unit in UNIT_LABEL:
        return UNIT_LABEL[us.length_unit]
    return "m" if us.system == 'METRIC' else "ft"


def typed_label(context, text):
    """What's being typed, with its unit: '1.5 mm_'."""
    unit = typed_unit(context)
    return f"{text} {unit}_" if unit else f"{text}_"


def parse_length(context, text):
    """A typed number in Blender units, read in the scene's display length unit
    (so 1 means 1 mm in a millimetre scene, like Blender's own fields). None if not a number."""
    us = context.scene.unit_settings
    try:
        value = float(text)
    except ValueError:
        return None
    if us.system != 'NONE':
        try:
            value = bpy.utils.units.to_value(us.system, 'LENGTH', text + UNIT_SUFFIX.get(us.length_unit, ""))
        except Exception:
            pass
    return value / (us.scale_length or 1.0)


COL_AXIS_X = (1.0, 0.25, 0.3, 0.6)   # Blender's red / green axis colours
COL_AXIS_Y = (0.45, 0.85, 0.2, 0.6)
COL_LINE = (1.0, 0.62, 0.15, 1.0)
COL_LINE_SOFT = (1.0, 0.62, 0.15, 0.55)
COL_FILL = (1.0, 0.62, 0.15, 0.16)
COL_POINT = (1.0, 1.0, 1.0, 1.0)
COL_FIRST = (0.35, 1.0, 0.45, 1.0)
COL_HANDLE = (0.55, 0.8, 1.0, 1.0)
COL_ARROW = (1.0, 1.0, 1.0, 0.9)
COL_CROSS = (1.0, 0.15, 0.15, 1.0)    # an outline crossing itself, or walls folding over
COL_MIRROR = (0.55, 0.85, 1.0, 0.8)   # the mirror line


def _shader(name):
    return gpu.shader.from_builtin(name)


def _draw_lines(coords, color, width=2.0, mode='LINES'):
    if len(coords) < 2:
        return
    sh = _shader('POLYLINE_UNIFORM_COLOR')
    batch = batch_for_shader(sh, mode, {"pos": coords})
    sh.bind()
    sh.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
    sh.uniform_float("lineWidth", width)
    sh.uniform_float("color", color)
    batch.draw(sh)


def _draw_tris(coords, indices, color):
    if not indices:
        return
    sh = _shader('UNIFORM_COLOR')
    batch = batch_for_shader(sh, 'TRIS', {"pos": coords}, indices=indices)
    sh.bind()
    sh.uniform_float("color", color)
    batch.draw(sh)


def _draw_dashed(context, pairs, color, width=1.5, dash=7.0, gap=5.0):
    """Dashed 3D lines (a, b), with dashes a constant size on screen."""
    coords = []
    for a, b in pairs:
        pa = view3d_utils.location_3d_to_region_2d(context.region, context.region_data, a)
        pb = view3d_utils.location_3d_to_region_2d(context.region, context.region_data, b)
        if pa is None or pb is None:
            coords += [a, b]
            continue
        for t0, t1 in dash_spans((pb - pa).length, dash, gap):
            coords += [a.lerp(b, t0), a.lerp(b, t1)]
    _draw_lines(coords, color, width)


_POINT_SHADER = []  # the name of the point shader this Blender has, once known


def _point_shader():
    """Round points where Blender has a shader for them (4.3 and newer), else the plain one,
    which draws them square at the point size (Blender 4.2)."""
    if not _POINT_SHADER:
        try:
            gpu.shader.from_builtin('POINT_UNIFORM_COLOR')
            _POINT_SHADER.append('POINT_UNIFORM_COLOR')
        except (ValueError, TypeError):
            _POINT_SHADER.append('UNIFORM_COLOR')
    return _shader(_POINT_SHADER[0])


def _draw_points(coords, color, size=8.0):
    if not coords:
        return
    sh = _point_shader()
    batch = batch_for_shader(sh, 'POINTS', {"pos": coords})
    gpu.state.point_size_set(size)
    sh.bind()
    sh.uniform_float("color", color)
    batch.draw(sh)


COL_SNAP = (0.3, 0.95, 1.0, 1.0)
SNAP_SIZE = {'VERT': 13.0, 'MID': 11.0, 'EDGE': 9.0}


def _draw_snap(world, kind):
    """A ring marking a snap to the face's geometry: bigger for corners than for edges."""
    size = SNAP_SIZE.get(kind, 9.0)
    _draw_points([world], COL_SNAP, size)
    _draw_points([world], (0.0, 0.0, 0.0, 0.9), size - 4.0)
    _draw_points([world], COL_SNAP, 4.0 if kind == 'EDGE' else 5.0)


def _draw_hover(world, snap_kind):
    """Where the next click goes: the usual dot, or a snap marker on face geometry."""
    if snap_kind:
        _draw_snap(world, snap_kind)
    else:
        _draw_points([world], COL_LINE, 7.0)


# ---------------------------------------------------------------------------
# Operator
# ---------------------------------------------------------------------------

NUM_KEYS = {
    'ZERO': '0', 'ONE': '1', 'TWO': '2', 'THREE': '3', 'FOUR': '4',
    'FIVE': '5', 'SIX': '6', 'SEVEN': '7', 'EIGHT': '8', 'NINE': '9',
    'NUMPAD_0': '0', 'NUMPAD_1': '1', 'NUMPAD_2': '2', 'NUMPAD_3': '3',
    'NUMPAD_4': '4', 'NUMPAD_5': '5', 'NUMPAD_6': '6', 'NUMPAD_7': '7',
    'NUMPAD_8': '8', 'NUMPAD_9': '9', 'PERIOD': '.', 'NUMPAD_PERIOD': '.',
    'COMMA': '.',
}
NAV_EVENTS = {
    'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'WHEELINMOUSE', 'WHEELOUTMOUSE',
    'TRACKPADPAN', 'TRACKPADZOOM', 'MOUSEROTATE', 'MOUSESMARTZOOM', 'NDOF_MOTION',
}
CLOSE_PX = 14.0
DRAG_PX = 6.0
END_ON = 0.985  # looking this straight along the arrow (within 10 degrees), the mouse can't follow it

DRAW_HINT = ("Click: corner   Drag: curve   Alt: sharp corner after a curve   Type: edge length   "
             "Click first point / Enter: close   "
             "Shift: 15°   Ctrl: no snap   Backspace: undo point   M: mirror   Q: shapes   Esc: cancel")
BOX_HINT = ("Click or drag: corner to corner   Shift: square   Ctrl: no snap   "
            "Backspace: start again   M: mirror   Q: shapes   Esc: cancel")
RADIAL_HINT = ("Click: centre, then click or drag: size   Type: exact radius   Shift: upright   Ctrl: no snap   "
               "Backspace: start again   M: mirror   Q: shapes   Esc: cancel")
ARROW_HINT = ("Click: tail, then click or drag: tip   Type: exact length   Shift: 15°   Ctrl: no snap   "
              "Backspace: start again   M: mirror   Q: shapes   Esc: cancel")
_FAMILY_HINT = {'OUTLINE': DRAW_HINT, 'BOX': BOX_HINT, 'RADIAL': RADIAL_HINT, 'ARROW': ARROW_HINT}


def _mode_hint(mode):
    name, _icon, family, count, amount, _tip = SHAPES[mode]
    extra = []
    if count:
        extra.append(f"Wheel / + -: {COUNT_LABEL[count]}")
    if amount:
        extra.append(f"{'Shift+wheel' if count else 'Wheel'} / [ ]: {AMOUNT_LABEL[amount]}")
    hint = _FAMILY_HINT[family]
    return hint.replace("   Q: shapes", "   " + "   ".join(extra) + "   Q: shapes") if extra else hint


MODE_HINTS = {m: _mode_hint(m) for m in SHAPES}
MODE_KEYS = {'P': 'OUTLINE', 'R': 'RECT', 'C': 'CIRCLE'}
LENGTH_HINT = ("Typing a length: aim with the mouse   Click / Enter: place point   "
               "Shift: 15°   Backspace: edit   Esc: stop typing")
EXTRUDE_HINT = ("Move: height   Type: exact height   Click / Enter: finish   B: both ways   "
                "Wheel / [ ]: taper   H: add a hole or piece   W: hollow   R: repeat   Ctrl: no snap   "
                "RMB: back to drawing   Esc: cancel")
REPEAT_HINTS = {
    'ROUND': ("Move: the centre they turn round   Wheel / + - / type: how many   R: in a row instead   "
              "Ctrl: no snap   Click / Enter: done   RMB / Esc: no repeat"),
    'ROW': ("Move: where the next one goes   Wheel / + - / type: how many   Shift+wheel / [ ]: rows   "
            "R: round instead   Shift: 15°   Ctrl: no snap   Click / Enter: done   RMB / Esc: no repeat"),
}
SNAP_PX = 12.0


ATTACH_VERB = {'PARENT': "parent it to", 'JOIN': "join it to", 'CUT': "cut"}
ATTACH_TO = {'PARENT': "Parent to", 'JOIN': "Join to", 'CUT': "Cut from"}


def option_key(event):
    """('COUNT' / 'AMOUNT', +1 / -1) for the keys that change a shape's options, else (None, 0).

    Wheel and + - change the count (sides, teeth...), Shift+wheel and [ ] the amount."""
    t = event.type
    if event.value != 'PRESS':
        return None, 0
    if t in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
        return ('AMOUNT' if event.shift else 'COUNT'), (1 if t == 'WHEELUPMOUSE' else -1)
    return {'EQUAL': ('COUNT', 1), 'NUMPAD_PLUS': ('COUNT', 1), 'MINUS': ('COUNT', -1),
            'NUMPAD_MINUS': ('COUNT', -1), 'RIGHT_BRACKET': ('AMOUNT', 1),
            'LEFT_BRACKET': ('AMOUNT', -1)}.get(t, (None, 0))


class VIEW3D_OT_shape_draw(bpy.types.Operator):
    """Click out an outline (drag for curves), close it, then pull it up into a solid"""
    bl_idname = "view3d.shape_draw"
    bl_label = "Draw Shape"
    bl_options = {'REGISTER', 'UNDO'}

    height: FloatProperty(name="Height", default=1.0, subtype='DISTANCE', unit='LENGTH')
    symmetric: BoolProperty(name="Both Ways",
                            description="Pull the shape out to both sides of the drawing (B while extruding)",
                            default=False)
    taper: FloatProperty(name="Taper", description="Size of the far end (0 comes to a point; wheel while extruding)",
                         default=1.0, min=0.0, soft_max=2.0, max=10.0, subtype='FACTOR')
    fillet: FloatProperty(name="Base Fillet",
                          description="Round the join where the shape meets the surface it's drawn on "
                                      "(a cut gets a rounded edge)",
                          default=0.0, min=0.0, soft_max=1.0, subtype='DISTANCE', unit='LENGTH')
    fillet_segments: IntProperty(name="Fillet Segments", default=4, min=1, max=32)
    use_wall: BoolProperty(name="Hollow",
                           description="Hollow the shape out, leaving walls of a set thickness: boxes, cups, "
                                       "sleeves, outlined letters (W while pulling it up)",
                           default=False)
    wall: FloatProperty(name="Wall", description="How thick the walls are", default=0.1, min=1e-4,
                        soft_max=1.0, subtype='DISTANCE', unit='LENGTH')
    floor: FloatProperty(name="Floor",
                         description="How thick the closed end on the drawing surface is (0: open at both ends)",
                         default=0.1, min=0.0, soft_max=1.0, subtype='DISTANCE', unit='LENGTH')
    repeat: EnumProperty(name="Repeat", default='OFF', items=REPEAT_ITEMS, options={'SKIP_SAVE'},
                         description="Copies of the shape (or of the outlines added last with H): in a row or a "
                                     "grid, or round a centre. Copies that overlap merge (R while pulling it up)")
    repeat_count: IntProperty(name="Copies", description="How many there are, the first one included",
                              default=6, min=1, max=REPEAT_MAX)
    repeat_offset: FloatVectorProperty(name="Step", description="From one copy to the next", size=2,
                                       subtype='XYZ', unit='LENGTH', options={'SKIP_SAVE'})
    repeat_rows: IntProperty(name="Rows", description="Rows of copies: more than one makes a grid",
                             default=1, min=1, max=REPEAT_MAX, options={'SKIP_SAVE'})
    repeat_row_spacing: FloatProperty(name="Row Step",
                                      description="From one row to the next, square to the row (below 0: the "
                                                  "other way)",
                                      subtype='DISTANCE', unit='LENGTH', options={'SKIP_SAVE'})
    repeat_stagger: BoolProperty(name="Stagger", description="Every other row half a step along, like a honeycomb",
                                 default=False, options={'SKIP_SAVE'})
    repeat_centre: FloatVectorProperty(name="Centre", description="Where the copies turn round, on the drawing",
                                       size=2, subtype='XYZ', unit='LENGTH', options={'SKIP_SAVE'})
    repeat_angle: FloatProperty(name="Angle",
                                description="How far round the copies go: all the way spreads them evenly, less "
                                            "puts the last one at the end",
                                default=math.tau, min=-math.tau, max=math.tau, subtype='ANGLE',
                                options={'SKIP_SAVE'})
    repeat_from: IntProperty(options={'HIDDEN', 'SKIP_SAVE'})  # the run of outlines copied
    repeat_to: IntProperty(options={'HIDDEN', 'SKIP_SAVE'})
    wrap: BoolProperty(name="Wrap to Surface",
                       description="On a curved surface (a sphere, a cylinder...), wrap the shape round it like a "
                                   "sticker, and snap to its vertices",
                       default=True)
    wrap_method: EnumProperty(
        name="Wrap Method", default='WALK',
        items=(('WALK', "Wrap", "Lay the shape over the surface like a sticker: round curves and over edges, "
                                 "heights out from each face"),
               ('PROJECT', "Project", "Shine the shape straight down onto the surface, like a projector: "
                                       "best on lumpy, organic surfaces")))
    wrap_detail: IntProperty(name="Wrap Detail", description="How many points across the shape bend with the surface",
                             default=32, min=4, max=256)
    use_surface_material: BoolProperty(
        name="Surface Material",
        description="Give a shape drawn on an object the material of the face it was drawn on",
        default=True)
    output: EnumProperty(
        name="Result", default='MESH',
        items=(('MESH', "Mesh", "A solid mesh"),
               ('CURVE', "Curve", "An extruded curve you can keep reshaping. Round a curved surface it's "
                                  "always a mesh: a filled curve has to stay flat")))
    bevel: FloatProperty(name="Bevel", default=0.0, min=0.0, soft_max=1.0,
                         subtype='DISTANCE', unit='LENGTH')
    bevel_segments: IntProperty(name="Bevel Segments", description="How round the bevel is",
                                default=2, min=1, max=32)
    bevel_free_only: BoolProperty(
        name="Only Free Edges",
        description="Keep the edges where the shape meets the surface it was drawn on sharp, "
                    "and bevel only the rest",
        default=False)
    resolution: IntProperty(name="Curve Segments",
                            description="How smooth the outline's curved edges are (segments per curve). "
                                        "Bevel roundness is Bevel Segments",
                            default=12, min=2, max=128)
    attach: EnumProperty(
        name="Attach", default='OFF',
        description="What to do with the object the shape was drawn on (the selected one, if Draw On is set to "
                    "anything but Surface)",
        items=(('OFF', "Off", "Make a separate object"),
               ('PARENT', "Parent", "Make the shape a child of the object it was drawn on"),
               ('JOIN', "Join", "Merge the shape into the object it was drawn on"),
               ('CUT', "Cut", "Cut the shape out of the object it was drawn on (stays editable)")))
    edit_attach: EnumProperty(
        name="In Edit Mode", default='AUTO',
        description="What to do with the mesh being edited",
        items=(('AUTO', "Auto", "Pull out of the mesh to join the shape on, push into it to cut. A shape that's off "
                                "the mesh is added to it as a part of its own"),
               ('JOIN', "Join", "Merge the shape into the mesh"),
               ('CUT', "Cut", "Cut the shape out of the mesh"),
               ('ADD', "Separate", "Add the shape to the mesh as a part of its own, not merged")))

    # Captured shape (filled by the modal, replayed by the redo panel).
    target: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    surface_material: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})  # of the face it was drawn on
    points: CollectionProperty(type=ShapeDrawPoint, options={'HIDDEN', 'SKIP_SAVE'})
    rings: CollectionProperty(type=ShapeDrawRing, options={'HIDDEN', 'SKIP_SAVE'})  # holes, more pieces
    plane_origin: FloatVectorProperty(size=3, options={'HIDDEN', 'SKIP_SAVE'})
    plane_normal: FloatVectorProperty(size=3, default=(0, 0, 1), options={'HIDDEN', 'SKIP_SAVE'})
    plane_xaxis: FloatVectorProperty(size=3, default=(1, 0, 0), options={'HIDDEN', 'SKIP_SAVE'})
    # where wrapping starts from (the first click, in drawing coordinates)
    wrap_anchor: FloatVectorProperty(size=2, options={'HIDDEN', 'SKIP_SAVE'})
    has_wrap_anchor: BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})
    # drawn on a plane of its own (Draw On), not on a surface: `target` is the object that was selected
    free_plane: BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})
    bends: BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})  # it went round a curved surface (always a mesh)
    # a Text shape: set again from its words, so they can be changed here
    is_text: BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})
    text: StringProperty(name="Text", description="What the shape spells out", options={'SKIP_SAVE'})
    text_font: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    text_box: FloatVectorProperty(size=4, options={'HIDDEN', 'SKIP_SAVE'})  # the box dragged, corner to corner

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D' \
            and context.mode in {'OBJECT', 'EDIT_MESH'}

    editing = False  # drawing in Edit Mode

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        target = bpy.data.objects.get(self.target) if self.target else None
        editing = context.mode == 'EDIT_MESH'
        if editing:
            cuts = edit_result(self.edit_attach, self.height, self.symmetric, target, self.free_plane) == 'CUT'
            cutting = cuts and being_edited(target)
        else:
            cuts = self.attach == 'CUT' and target is not None
            cutting = cuts and not self.free_plane  # into the surface, so only one way
        if self.is_text:
            layout.prop(self, "text")
        if editing:
            layout.row().prop(self, "edit_attach", expand=True)
        else:
            col = layout.column()
            col.active = target is not None
            col.row().prop(self, "attach", expand=True)
        layout.prop(self, "height")
        row = layout.row()
        row.active = not cutting or (editing and self.edit_attach == 'AUTO')
        row.prop(self, "symmetric")
        forced = editing or (self.attach in {'JOIN', 'CUT'} and target is not None) or self.use_wall \
            or self.repeat != 'OFF'
        as_mesh = self.output == 'MESH' or forced or self.bends  # a curve can't be hollow, repeated, merged or bent
        row = layout.row()
        row.active = as_mesh
        row.prop(self, "taper", slider=True)
        if not editing:
            row = layout.row()
            row.active = not forced
            row.prop(self, "output")
        layout.prop(self, "use_wall")
        if self.use_wall:
            layout.prop(self, "wall")
            row = layout.row()
            row.active = not self.symmetric and not cuts
            row.prop(self, "floor")
        layout.row().prop(self, "repeat", expand=True)
        if self.repeat != 'OFF':
            layout.prop(self, "repeat_count")
            if self.repeat == 'ROW':
                layout.prop(self, "repeat_offset")
                layout.prop(self, "repeat_rows")
                if self.repeat_rows > 1:
                    layout.prop(self, "repeat_row_spacing")
                    layout.prop(self, "repeat_stagger")
            else:
                layout.prop(self, "repeat_centre")
                layout.prop(self, "repeat_angle")
        if target is not None and not self.free_plane:
            row = layout.row()
            row.active = bool(self.surface_material)
            row.prop(self, "use_surface_material")
            row = layout.row()
            row.active = as_mesh
            row.prop(self, "wrap")
            if self.wrap:
                row = layout.row()
                row.active = as_mesh
                row.prop(self, "wrap_method", expand=True)
                row = layout.row()
                row.active = as_mesh
                row.prop(self, "wrap_detail")
        row = layout.row()
        row.active = as_mesh and not (self.symmetric and not cutting)
        row.prop(self, "fillet")
        if self.fillet > 0:
            row = layout.row()
            row.active = as_mesh
            row.prop(self, "fillet_segments")
        if self._has_curves():  # only an outline with curved edges has anything to smooth
            layout.prop(self, "resolution")
        layout.separator()
        layout.prop(self, "bevel")
        if self.bevel > 0:
            layout.prop(self, "bevel_segments")
            row = layout.row()
            row.active = as_mesh
            row.prop(self, "bevel_free_only")

    def _has_curves(self):
        for ring in [self.points, *(r.points for r in getattr(self, "rings", ()))]:
            pts = [_point_dict(p) for p in ring]
            if any(not segment_is_straight(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))):
                return True
        return False

    def _repeat(self, n):
        """The repeat (see repeat_settings) of a shape of n outlines, or None for none."""
        mode = getattr(self, "repeat", 'OFF')
        if mode == 'OFF':
            return None
        a, b = self.repeat_from, self.repeat_to
        if self.is_text or not 0 <= a < b:  # a text on its own, whatever its words are now: all of it
            a, b = 0, n
        return repeat_settings({"mode": mode, "count": self.repeat_count, "offset": tuple(self.repeat_offset),
                                "rows": self.repeat_rows, "row_spacing": self.repeat_row_spacing,
                                "stagger": self.repeat_stagger, "centre": tuple(self.repeat_centre),
                                "angle": self.repeat_angle, "from": a, "to": b})

    # -- building ----------------------------------------------------------

    def execute(self, context):
        pts = [_point_dict(p) for p in self.points]
        extra = [[_point_dict(p) for p in ring.points] for ring in getattr(self, "rings", ())]
        if self.is_text:
            font = bpy.data.fonts.get(self.text_font) if self.text_font else None
            words = text_in_box(self.text, font, self.text_box[:2], self.text_box[2:]) if self.text.strip() else []
            if words:
                pts, extra = words[0], words[1:]
            else:
                self.report({'WARNING'}, "No letters to draw, so the text is as it was")
        if not outline_ok(pts):
            self.report({'WARNING'}, "A shape needs at least 3 points")
            return {'CANCELLED'}
        frame = plane_frame(self.plane_origin, self.plane_normal, self.plane_xaxis)
        got = shape_rings([pts, *extra], self.resolution, self._repeat(1 + len(extra)))
        if got is None:
            self.report({'WARNING'}, "Shape is too small")
            return {'CANCELLED'}
        rings, kept, rep = got  # every ring to build (copies too), and the outlines they came from
        holes = kept[1:]  # holes in it and pieces beside it
        cx, cy = bounds_center([s[0] for ring in rings for s in ring])
        shift = lambda xy: (xy[0] - cx, xy[1] - cy)
        local_holes = [[_shift_point(p, cx, cy) for p in h] for h in holes]
        if rep is not None:
            rep["centre"] = shift(rep["centre"])
        name = "Shape"

        target = bpy.data.objects.get(self.target) if self.target else None
        attach = self.attach if target is not None else 'OFF'
        free = getattr(self, "free_plane", False)
        home, how = None, ''
        if context.mode == 'EDIT_MESH':  # it goes into the mesh being edited
            home = edited_object(context, target)
            how = edit_result(self.edit_attach, self.height, self.symmetric, target, free)
            attach = 'CUT' if how == 'CUT' and home is target else 'OFF'
        elif free and target is None and self.attach != 'OFF':
            self.report({'WARNING'}, f"No object was selected to {ATTACH_VERB[self.attach]}, so the shape is an object "
                                     "of its own")
        if attach in {'JOIN', 'CUT'} and target.type != 'MESH':
            self.report({'WARNING'}, f"{target.name} isn't a mesh, so the shape was only parented")
            attach = 'PARENT'
        if attach == 'JOIN' and target.data.users > 1:
            self.report({'WARNING'},
                        f"{target.name} shares its mesh with other objects, so the shape was only parented")
            attach = 'PARENT'
        wall = self.wall if getattr(self, "use_wall", False) else 0.0
        floor = 0.0 if 'CUT' in {attach, how} else getattr(self, "floor", 0.0)  # a hollow cut is a groove
        # a curve can't be hollow, or merge copies that overlap
        output = 'MESH' if attach in {'JOIN', 'CUT'} or wall > 0 or rep is not None or home is not None \
            else self.output
        height = self.height
        on = None if free else target  # the object whose surface it's on
        into_surface = attach == 'CUT' and on is not None
        symmetric = self.symmetric and not into_surface  # a cut into a surface only goes one way
        lift = 0.0
        if attach == 'CUT':
            name = "Cut"
        if into_surface:
            # Always cut inwards, and start the cutter a hair outside the surface
            # so the boolean never has to deal with coincident faces.
            lift = max(1e-3, abs(height) * 1e-3)
            height = -(abs(height) + lift)
        elif free and {'JOIN', 'CUT'} & {attach, how} and not symmetric and abs(height) > 1e-6:
            # The plane may lie right on a face (the 3D cursor snapped to one): start a hair behind
            # it, so rounding can't leave a film over a cut, or a gap under a join
            back = math.copysign(join_depth(home or target, self.plane_origin), height)
            lift, height = -back, height + back

        mat = frame @ Matrix.Translation((cx, cy, lift))
        local_rings = [[(shift(s[0]), s[1], s[2]) for s in r] for r in rings]
        everything = [q[0] for ring in local_rings for q in ring]
        if getattr(self, "has_wrap_anchor", False):
            anchor = shift(tuple(self.wrap_anchor))
        else:
            anchor = (0.0, 0.0)  # the shape's middle
        wrap = make_wrap(on) if self.wrap and on is not None else None
        method = getattr(self, "wrap_method", 'WALK')
        smap = map_for(wrap, mat, anchor, lift, method)
        if smap is not None:
            step = wrap_spacing_xy(everything, 24)
            edge = [q for ring in local_rings for q in resample_ring(ring, step)]
            if smap.flat([(q[0][0] - anchor[0], q[0][1] - anchor[1]) for q in edge]):
                smap = None  # all on one flat face: nothing to bend, keep the mesh light
        wrap = wrap if smap is not None else None
        self.bends = wrap is not None
        if self.bends and output == 'CURVE':
            output = 'MESH'  # Blender only fills flat curves
            self.report({'INFO'}, "A filled curve has to stay flat, so on this curved surface the shape is a mesh")

        if output == 'CURVE':
            local_pts = [{"co": shift(p["co"]), "h_in": shift(p["h_in"]),
                          "h_out": shift(p["h_out"]), "smooth": p["smooth"]} for p in pts]
            data = build_curve(name, local_pts, self.height * (2 if symmetric else 1), self.bevel,
                               self.bevel_segments, self.resolution, holes=local_holes)
            # Curve extrusion is symmetric, so lift it by half the height (unless that's the point).
            mat = frame @ Matrix.Translation((cx, cy, 0.0 if symmetric else self.height * 0.5))
        else:
            spacing = wrap_spacing_xy(everything, self.wrap_detail) if wrap is not None else 0.0
            if not symmetric and on is not None and (attach == 'JOIN' or (how == 'JOIN' and home is target)):
                into = join_depth(target, self.plane_origin)
                if wrap is not None:
                    # its base lies on the bumps of the surface, not in them: joined like that,
                    # every hollow under it is left as a tiny bubble
                    into = max(into, spacing * 0.25, abs(height) * 1e-3)
                elif self.fillet > 0:
                    into = 0.0  # (`sink` has it well inside already)
                if into and (height > 1e-6 or height < -2 * into) \
                        and is_closed(target, context.evaluated_depsgraph_get()):
                    lift = -into
                    height += into  # its top stays where it is
                    mat = frame @ Matrix.Translation((cx, cy, lift))
            data = build_mesh(name, local_rings[0], height, free_edges_only=self.bevel_free_only, taper=self.taper,
                              symmetric=symmetric, fillet=self.fillet, fillet_segments=self.fillet_segments,
                              spacing=spacing, overshoot=cut_overshoot(height, spacing) if into_surface else 0.0,
                              sink=on is not None, holes=local_rings[1:], wall=wall, floor=floor)
            if wrap is not None:
                wrap_mesh(data, mat, smap, anchor, lift, cutter=into_surface)
            wrapped_on = target.name if wrap is not None else ""
        if home is not None:
            return self._into_mesh(context, home, bpy.data.objects.new(name, data), mat, how)

        surface = bpy.data.materials.get(getattr(self, "surface_material", "")) \
            if on is not None and getattr(self, "use_surface_material", False) else None
        if surface is not None:
            data.materials.append(surface)

        obj = bpy.data.objects.new(name, data)
        context.collection.objects.link(obj)
        obj.matrix_world = mat
        if attach != 'JOIN':  # a joined shape is merged away, nothing left to re-edit
            local_pts = [{"co": shift(p["co"]), "h_in": shift(p["h_in"]),
                          "h_out": shift(p["h_out"]), "smooth": p["smooth"]} for p in pts]
            curve = output == 'CURVE'
            store_outline(obj, local_pts, self.height if curve else height, output, self.resolution,
                          self.bevel_free_only, self.bevel, self.bevel_segments,
                          -self.height * 0.5 if curve and not symmetric else 0.0, into_surface,
                          self.taper, symmetric, fillet=self.fillet, fillet_segments=self.fillet_segments,
                          wrap_target="" if curve else wrapped_on, wrap_detail=self.wrap_detail, lift=lift,
                          wrap_anchor=(0.0, 0.0) if curve else anchor,
                          wrap_method=getattr(self, "wrap_method", 'WALK'),
                          sink=on is not None, holes=local_holes, wall=wall, floor=floor, repeat=rep,
                          free_cut=attach == 'CUT' and free)
        if output == 'MESH' and self.bevel > 0 and abs(height) > 1e-6:
            add_bevel(obj, self.bevel, self.bevel_segments, self.bevel_free_only)

        result = obj
        if attach == 'PARENT':
            parent_keep_world(context, obj, target, mat)
        elif attach == 'CUT':
            parent_keep_world(context, obj, target, mat)
            obj.display_type = 'WIRE'
            obj.hide_render = True
            mod = target.modifiers.new("Cut", 'BOOLEAN')
            mod.operation = 'DIFFERENCE'
            match_materials(mod, obj)
            mod.show_viewport = False  # judge the object as it is, before this cut
            pick_solver(mod, target, context.evaluated_depsgraph_get())
            mod.use_self = self.bends and folds(obj.data)  # without it, Exact can take the whole object away
            mod.show_viewport = True
            mod.object = obj
            result = target
        elif attach == 'JOIN':
            if join_into(context, obj, target, self.bends):
                result = target
            else:
                self.report({'WARNING'}, "Couldn't merge the shape, so it was parented instead")
                parent_keep_world(context, obj, target, mat)

        for o in context.selected_objects:
            o.select_set(False)
        result.select_set(True)
        context.view_layer.objects.active = result
        if attach == 'CUT':
            obj.hide_set(True)  # out of the way (and out of the next ray cast)
        return {'FINISHED'}

    def _into_mesh(self, context, home, obj, mat, how):
        """Edit Mode: the shape goes straight into the mesh being edited."""
        if self.bevel > 0 and abs(self.height) > 1e-6:
            add_bevel(obj, self.bevel, self.bevel_segments, self.bevel_free_only)
        if how != 'ADD' and home.data.shape_keys is not None:
            if how == 'CUT':
                me = obj.data
                bpy.data.objects.remove(obj)
                bpy.data.meshes.remove(me)
                self.report({'WARNING'}, f"{home.name} has shape keys, which a cut would break, so nothing was cut")
                return {'CANCELLED'}
            self.report({'WARNING'}, f"{home.name} has shape keys, which joining would break, so the shape was "
                                     "added without merging it")
            how = 'ADD'
        if abs(self.height) <= 1e-6:
            how = 'ADD'  # flat: nothing to join or cut with
        material = getattr(self, "surface_material", "") if getattr(self, "use_surface_material", False) else ""
        missed = how == 'CUT' and self.edit_attach == 'AUTO' and getattr(self, "free_plane", False)
        did = into_edit_mesh(context, home, obj, mat, how, material, self.bends, add_missed=missed)
        if missed and did == 'ADD':
            self.report({'INFO'}, "It didn't reach the mesh being edited, so it was added as a part of its own")
        elif did == 'NONE':
            self.report({'INFO'}, "The cut didn't reach the mesh being edited")
        elif did == 'FAILED':
            self.report({'WARNING'}, "Blender couldn't merge that shape cleanly, so the mesh is as it was. Try it "
                                     "with Wrap to Surface off, or a little bigger or smaller")
        return {'FINISHED'}

    # -- modal state helpers ---------------------------------------------

    def _settings(self, context):
        return context.scene.shape_draw

    def _ray(self, context, mouse):
        region, rv3d = context.region, context.region_data
        origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, mouse)
        direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, mouse)
        return origin, direction

    def _pick_plane(self, context, mouse):
        """The plane to draw on: the face under the mouse (or the ground), or the one Draw On is set to.

        Returns (plane, face, object) where face is the hit polygon's
        world-space corners (for the highlight); face and object are None off
        a surface.
        """
        choice = self._settings(context).draw_on
        if choice == 'SURFACE':
            origin, direction = self._ray(context, mouse)
            dg = context.evaluated_depsgraph_get()
            hit, loc, nor, idx, ob, mat = cast(context, dg, origin, direction)
            if hit:
                n = nor.normalized()
                if n.dot(direction) > 0:
                    n = -n
                face = self._face_coords(dg, ob, idx, mat)
                return self._make_plane(on_face(loc, n, face), n), face, ob.original
        self.hover_material = ""
        return set_plane(context, choice), None, None

    def _face_coords(self, dg, ob, idx, mat):
        """The hit face's corners in world space (and its material in self.hover_material)."""
        key = (ob.name, idx, tuple(tuple(r) for r in mat), _CHANGES[0])
        if getattr(self, "_face_cache", (None,))[0] == key:
            self.hover_material = self._face_cache[2]
            return self._face_cache[1]
        coords, material = None, ""
        if being_edited(ob.original):
            ob = ob.original
            bm = bmesh.from_edit_mesh(ob.data)
            bm.faces.ensure_lookup_table()
            if 0 <= idx < len(bm.faces):
                face = bm.faces[idx]
                coords = [mat @ v.co for v in face.verts]
                if face.material_index < len(ob.material_slots):
                    m = ob.material_slots[face.material_index].material
                    material = m.name if m is not None else ""
            self._face_cache = (key, coords, material)
            self.hover_material = material
            return coords
        ob_eval = ob.evaluated_get(dg)
        try:
            me = ob_eval.to_mesh()
            if 0 <= idx < len(me.polygons):
                poly = me.polygons[idx]
                coords = [mat @ me.vertices[v].co for v in poly.vertices]
                slots = ob_eval.material_slots
                if poly.material_index < len(slots) and slots[poly.material_index].material is not None:
                    material = slots[poly.material_index].material.name
            ob_eval.to_mesh_clear()
        except RuntimeError:
            pass
        self._face_cache = (key, coords, material)
        self.hover_material = material
        return coords

    @staticmethod
    def _make_plane(point, normal):
        n = Vector(normal).normalized()
        # Align the in-plane X with world X where possible so the grid lines up.
        for ref in (Vector((1, 0, 0)), Vector((0, 1, 0))):
            x = ref - n * ref.dot(n)
            if x.length > 1e-3:
                break
        x.normalize()
        # Plane origin = closest point to world origin, so snapping matches the world grid.
        origin = n * Vector(point).dot(n)
        return origin, n, x

    def _to_local(self, world, plane=None):
        o, n, x = plane or self.plane
        y = n.cross(x)
        d = world - o
        return (d.dot(x), d.dot(y))

    def _to_world(self, xy, plane=None):
        o, n, x = plane or self.plane
        y = n.cross(x)
        return o + x * xy[0] + y * xy[1]

    def _mouse_local(self, context, mouse, event, plane=None, snap=True):
        o, n, _x = plane or self.plane
        smap = getattr(self, "smap", None)
        hit = smap.ray(*self._ray(context, mouse)) if smap is not None and (plane is None or plane is self.plane) \
            else None
        if hit is not None:  # on the surface: exactly where it was clicked
            du, dv = smap.coords(hit)
            xy = (self.wrap_anchor[0] + du, self.wrap_anchor[1] + dv)
        else:
            hit = plane_hit(context, mouse, o, n)
            if hit is None:
                return None
            xy = self._to_local(hit, plane)
        s = self._settings(context)
        if snap and s.use_snap and not event.ctrl:
            xy = (snap_value(xy[0], s.snap_step), snap_value(xy[1], s.snap_step))
        return xy

    def _geo_snap(self, context, event, raw, plane, face):
        """The face's corner, edge middle or edge nearest the mouse (in plane xy), or None.

        Sets self.snap_kind ('VERT' / 'MID' / 'EDGE') for the marker. On a wrapped surface it's
        any of the object's vertices near the mouse."""
        self.snap_kind = None
        self.snap_world = None
        if event.ctrl or not self._settings(context).snap_geometry:
            return None
        if getattr(self, "smap", None) is not None:
            return self._vert_snap(context, event)
        if raw is None or not face:
            return None
        m = Vector((event.mouse_region_x, event.mouse_region_y))
        verts = [self._to_local(v, plane) for v in face]
        n = len(verts)
        mids = [_lerp(verts[i], verts[(i + 1) % n], 0.5) for i in range(n)]
        best, best_d = None, SNAP_PX
        for kind, cands in (('VERT', verts), ('MID', mids)):
            for xy in cands:
                px = self._to_px(context, self._to_world(xy, plane))
                if px is not None and (px - m).length < best_d:
                    best, best_d, self.snap_kind = xy, (px - m).length, kind
                    self.snap_world = self._to_world(xy, plane)
            if best is not None:  # a corner beats a middle that's a bit closer
                return best
        best_d = SNAP_PX * 0.75
        s = self._settings(context)
        ref = (snap_value(raw[0], s.snap_step), snap_value(raw[1], s.snap_step)) if s.use_snap else raw
        for i in range(n):
            a, b = verts[i], verts[(i + 1) % n]
            dx, dy = b[0] - a[0], b[1] - a[1]
            ln = dx * dx + dy * dy
            if ln < 1e-18:
                continue
            # slide along the edge in grid steps when the grid is on
            u = max(0.0, min(1.0, ((ref[0] - a[0]) * dx + (ref[1] - a[1]) * dy) / ln))
            xy = (a[0] + dx * u, a[1] + dy * u)
            px = self._to_px(context, self._to_world(xy, plane))
            if px is not None and (px - m).length < best_d:
                best, best_d, self.snap_kind = xy, (px - m).length, 'EDGE'
                self.snap_world = self._to_world(xy, plane)
        return best

    def _vert_snap(self, context, event):
        """The wrapped object's vertex nearest the mouse (within SNAP_PX), in drawing coordinates."""
        mouse = (event.mouse_region_x, event.mouse_region_y)
        origin, direction = self._ray(context, mouse)
        hit = self.smap.ray(origin, direction)
        if hit is None:
            return None
        rv = context.region_data
        p0 = view3d_utils.region_2d_to_location_3d(context.region, rv, mouse, hit)
        p1 = view3d_utils.region_2d_to_location_3d(context.region, rv, (mouse[0] + SNAP_PX, mouse[1]), hit)
        m = Vector(mouse)
        best, best_d = None, SNAP_PX
        for v in self.wrapper.verts_near(hit, (p1 - p0).length * 1.5):
            px = self._to_px(context, v)
            if px is not None and (px - m).length < best_d:
                best, best_d = v, (px - m).length
        if best is None:
            return None
        self.snap_kind, self.snap_world = 'VERT', best
        du, dv = self.smap.coords(best)
        return (self.wrap_anchor[0] + du, self.wrap_anchor[1] + dv)

    def _to_px(self, context, world):
        return view3d_utils.location_3d_to_region_2d(context.region, context.region_data, world)

    def _pos(self, xy, z, plane=None):
        """World position of plane point xy, z off the drawing (on the surface when wrapping)."""
        plane = plane or self.plane
        smap = getattr(self, "smap", None)
        if smap is not None and plane is self.plane:
            return smap.place(xy[0] - self.wrap_anchor[0], xy[1] - self.wrap_anchor[1], z)
        return self._to_world(xy, plane) + plane[1] * z

    def _lock_plane(self, context, plane, xy):
        """The first click settles what the shape is on. Returns the click, in the plane's coordinates."""
        self.plane = plane
        self.locked_face = self.hover_face
        self.free_plane = self._settings(context).draw_on != 'SURFACE'
        # On a plane of its own, joins and cuts are with the selected object (in Edit Mode, with the
        # mesh being edited anyway)
        on = self.hover_target if not self.free_plane else None if self.editing else selected_object(context)
        self.locked_target = on.name if on else ""
        self.locked_material = getattr(self, "hover_material", "") if on else ""
        xy = self._lock_on_snap(xy)
        self._lock_wrap(context, xy)
        return xy

    def _out_of_reach(self, context):
        if self.plane is None:
            choice = self._settings(context).draw_on
            self.report({'WARNING'}, OUT_OF_REACH.get(choice, GROUND_OUT_OF_REACH))

    def _lock_wrap(self, context, xy):
        """Once the shape is on an object: if its surface is curved there, get ready to wrap
        the shape round it, starting from this first click."""
        self.wrapper = self.smap = None
        self.wrap_anchor = tuple(xy)
        if self.wrap and self.locked_target and not self.free_plane:
            target = bpy.data.objects.get(self.locked_target)
            w = make_wrap(target) if target is not None else None
            if w is not None and w.tree is not None:
                smap = SurfaceMap(w, self._to_world(xy), self.plane[1], self.plane[2],
                                  getattr(self, "wrap_method", 'WALK'))
                if smap.ok:
                    self.wrapper, self.smap = w, smap

    def _lock_on_snap(self, xy):
        """A first click snapped to the object's geometry: start the plane right there."""
        sw = getattr(self, "snap_world", None)
        if self.snap_kind and sw is not None:
            self.plane = self._make_plane(sw, self.plane[1])
            return self._to_local(sw)
        return xy

    def _crossings(self, rings):
        """Edges where an outline crosses itself (one crossing another is fine: a hole over the
        edge cuts a notch), worked out again only when an outline has changed."""
        key = tuple(tuple(r) for r in rings)
        got = getattr(self, "_cross_cache", None)
        if got is None or got[0] != key:
            got = (key, rings_crossings(rings, own_only=True) if sum(len(r) for r in rings) <= 2000 else set())
            self._cross_cache = got
        return got[1]

    def _wrap_samples(self, samples, closed=True):
        """Extra points on long edges, so a wrapped preview follows the surface."""
        if getattr(self, "smap", None) is None or len(samples) < 2:
            return samples
        return resample_ring(samples, wrap_spacing_xy([q[0] for q in samples], 48), closed)

    def _near_first(self, context, mouse):
        if not outline_ok(self.pts):
            return False
        px = self._to_px(context, self._pos(self.pts[0]["co"], 0.0))
        return px is not None and (px - Vector(mouse)).length < CLOSE_PX

    def _hover_point(self, context, event):
        """Where the next point would go (with Shift angle lock)."""
        mouse = (event.mouse_region_x, event.mouse_region_y)
        if self.plane:
            plane = self.plane
        else:
            plane, self.hover_face, self.hover_target = self._pick_plane(context, mouse)
        self.axis = None
        raw = self._mouse_local(context, mouse, event, plane, snap=False)
        geo = self._geo_snap(context, event, raw, plane, self.locked_face if self.plane else self.hover_face)
        if geo is not None:
            return geo, plane  # exactly on the face's geometry: no grid or axis lock on top
        xy = self._mouse_local(context, mouse, event, plane)
        if xy is None:
            return None, plane
        if self.mode != 'OUTLINE':
            return xy, plane
        if event.shift and self.pts:
            xy = snap_angle(self.pts[-1]["co"], xy)
        elif self.pts and self._settings(context).axis_lock:
            xy, self.axis = lock_to_axis(self.pts[-1]["co"], xy)
        m = self._mirror_now(context) if hasattr(self, "mirror_at") else None
        self.on_axis = False
        if m is not None:  # close to the mirror line: onto it
            on = (m[1][0], xy[1]) if m[0] == 'X' else (xy[0], m[1][1])
            a, b = self._to_px(context, self._pos(xy, 0.0, plane)), self._to_px(context, self._pos(on, 0.0, plane))
            if a is not None and b is not None and (a - b).length < CLOSE_PX:
                xy, self.on_axis = on, True
        return xy, plane

    def _typed_point(self, context, event):
        """Next point at the typed length, aimed from the last point at the mouse."""
        length = parse_length(context, self.len_typed)
        if length is None or not self.pts or self.plane is None:
            return None
        last = self.pts[-1]["co"]
        mouse = (event.mouse_region_x, event.mouse_region_y)
        hit = plane_hit(context, mouse, *self.plane[:2])
        if hit is None:
            return None
        aim = self._to_local(hit)
        self.axis = None
        if event.shift:
            aim = snap_angle(last, aim)
        elif self._settings(context).axis_lock:
            aim, self.axis = lock_to_axis(last, aim)
        return point_at_length(last, aim, length)

    def _set_len_typed(self, context, event, text):
        self.len_typed = text
        if text:
            context.area.header_text_set(f"Edge length: {typed_label(context, text)[:-1]}")
            context.workspace.status_text_set(LENGTH_HINT)
        else:
            context.area.header_text_set(None)
            context.workspace.status_text_set(self._draw_hint())
        self._refresh_hover(context, event)

    def _refresh_hover(self, context, event):
        self.hover, self.hover_plane = self._hover_point(context, event)
        self.sharp = self._alt(event)
        if self.len_typed:
            typed = self._typed_point(context, event)
            if typed is not None:
                self.hover = typed
            self.closing = False
        else:
            self.closing = self._near_first(context, (event.mouse_region_x, event.mouse_region_y))

    def _place_typed(self, context, event):
        xy = self._typed_point(context, event)
        if xy is not None and not _same(xy, self.pts[-1]["co"]):
            self._add_point(event, xy)
        self._set_len_typed(context, event, "")

    @staticmethod
    def _alt(event):
        """Is Alt held? (On its own press and release too.)"""
        return event.value == 'PRESS' if event.type in {'LEFT_ALT', 'RIGHT_ALT'} else event.alt

    def _leave_straight(self, event):
        """With Alt held the next edge leaves the last point straight, however it was dragged.
        Returns the point as it was (None if nothing changed)."""
        was = self.pts[-1] if self.pts and self._alt(event) else None
        if was is None or straight_on(was) is was:
            return None
        self.pts[-1] = straight_on(was)
        return was

    def _add_point(self, event, xy):
        was = self._leave_straight(event)
        self.pts.append({"co": xy, "h_in": xy, "h_out": xy, "smooth": False})
        if was is not None:
            self.pts[-1]["before"] = was  # Backspace puts the last point back as it was

    def _undo_point(self):
        was = self.pts.pop().get("before")
        if was is not None:
            self.pts[-1] = was

    # -- quick shapes (rectangle / circle) ----------------------------------

    def _set_mode(self, context, mode):
        self.mode = mode
        self._settings(context).mode = mode
        self._reset_shape(context)

    def _reset_shape(self, context):
        self.pts = []
        if not getattr(self, "rings_done", None):  # adding to a shape keeps its surface
            self.plane = None
            self.wrapper = self.smap = None
            self.locked_face = None
            self.locked_target = ""
            self.mirror_at = None
        self.q_anchor = None
        self.q_end = None
        self.q_tip = None
        self.q_extra = []
        self.len_typed = ""
        context.area.header_text_set(None)
        context.workspace.status_text_set(self._draw_hint())

    def _quick_radius(self, context, event):
        if self.len_typed:
            return parse_length(context, self.len_typed) or 0.0
        r = math.dist(self.q_anchor, self.q_end)
        s = self._settings(context)
        if s.use_snap and not event.ctrl and s.snap_step > 0 and self.snap_kind is None:
            r = max(s.snap_step, snap_value(r, s.snap_step))
        return r

    def _quick_angle(self, context, event):
        """Which way a radial shape faces: at the mouse, in 15° steps while snapping, up with Shift."""
        if event.shift:
            return math.pi / 2
        dx, dy = self.q_end[0] - self.q_anchor[0], self.q_end[1] - self.q_anchor[1]
        if math.hypot(dx, dy) < 1e-9:
            return math.pi / 2
        ang = math.atan2(dy, dx)
        s = self._settings(context)
        if s.use_snap and not event.ctrl and self.snap_kind is None:
            step = math.radians(15.0)
            ang = round(ang / step) * step
        return ang

    def _quick_update(self, context, event):
        """Rebuild the quick shape from the anchor and the mouse."""
        xy, plane = self._hover_point(context, event)
        if self.q_anchor is None:
            self.hover, self.hover_plane = xy, plane
            return
        self.hover = None
        if xy is not None:
            self.q_end = xy
        if self.q_end is None:
            return
        s = self._settings(context)
        family = shape_family(self.mode)
        if self.mode == 'TEXT':
            self.q_square = False
            words = text_in_box(s.text, s.font, self.q_anchor, self.q_end) if s.text.strip() else []
            self.pts, self.q_extra = (words[0], words[1:]) if words else ([], [])
            self.q_text = (s.text, s.font.name if s.font else "", (*self.q_anchor, *self.q_end))
        elif family == 'BOX':
            self.q_square = event.shift
            self.pts = box_shape(self.mode, self.q_anchor, self.q_end, s, square=event.shift)
        elif family == 'ARROW':
            tip = self.q_end
            if event.shift:
                tip = snap_angle(self.q_anchor, tip)
            if self.len_typed:
                tip = point_at_length(self.q_anchor, tip, self._quick_radius(context, event))
            self.q_tip = tip
            self.pts = arrow_points(self.q_anchor, tip, s.arrow_shaft)
        else:
            r = self._quick_radius(context, event)
            ang = self._quick_angle(context, event)
            self.q_tip = _polar(self.q_anchor, r, ang)
            self.pts = radial_shape(self.mode, self.q_anchor, r, ang, s)

    def _adjust_shape(self, context, event, which, step):
        """Wheel / + - / [ ]: change the shape's count or amount setting by one step."""
        _name, _icon, _family, count, amount, _tip = SHAPES[self.mode]
        prop = (count or amount) if which == 'COUNT' else amount  # one option: the wheel drives it
        if prop is None:
            return False
        s = self._settings(context)
        if prop == count:
            setattr(s, prop, getattr(s, prop) + step)
            shown = f"{getattr(s, prop)} {COUNT_LABEL[prop]}"
        elif prop == "corner_radius":
            inc = s.snap_step if s.snap_step > 0 else 0.05
            s.corner_radius = max(0.0, snap_value(s.corner_radius + inc * step, inc))
            shown = f"corner {format_length(context, s.corner_radius)}"
        else:
            setattr(s, prop, round(getattr(s, prop) + 0.05 * step, 3))
            shown = f"{AMOUNT_LABEL[prop]} {round(getattr(s, prop) * 100)}%"
        context.area.header_text_set(f"{SHAPES[self.mode][0]}: {shown}")
        self._quick_update(context, event)
        return True

    def _typed_what(self):
        return "Length" if shape_family(self.mode) == 'ARROW' else "Radius"

    def _quick_valid(self):
        if len(self.pts) < 3:
            return False
        xs = [p["co"][0] for p in self.pts]
        ys = [p["co"][1] for p in self.pts]
        return max(xs) - min(xs) > 1e-6 and max(ys) - min(ys) > 1e-6

    def _quick_press(self, context, event):
        mouse = (event.mouse_region_x, event.mouse_region_y)
        if self.q_anchor is not None:  # second click sets the size
            self._quick_update(context, event)
            if self._quick_valid():
                self._start_extrude(context, event)
            return
        xy, plane = self._hover_point(context, event)
        if xy is None:
            self._out_of_reach(context)
            return
        if not self.rings_done:  # the first outline picks the surface; more go on the same one
            xy = self._lock_plane(context, plane, xy)
            self.mirror_at = None  # through the shape's middle, once it has a size
        self.q_anchor = xy
        self.q_end = xy
        self.hover = None
        self.lmb_down = True
        self.press_px = Vector(mouse)

    def _modal_quick(self, context, event):
        t, v = event.type, event.value
        if t == 'MOUSEMOVE' or t in {'LEFT_SHIFT', 'RIGHT_SHIFT', 'LEFT_CTRL', 'RIGHT_CTRL'}:
            self._quick_update(context, event)
        elif t == 'LEFTMOUSE' and v in {'PRESS', 'DOUBLE_CLICK'}:
            self._quick_press(context, event)
        elif t == 'LEFTMOUSE' and v == 'RELEASE':
            dragged = (self.press_px is not None and self.lmb_down and
                       (Vector((event.mouse_region_x, event.mouse_region_y)) - self.press_px).length >= DRAG_PX)
            self.lmb_down = False
            if dragged and self.q_anchor is not None:  # drag-and-release also sets the size
                self._quick_update(context, event)
                if self._quick_valid():
                    self._start_extrude(context, event)
        elif (v == 'PRESS' and t in NUM_KEYS and shape_family(self.mode) in {'RADIAL', 'ARROW'}
              and self.q_anchor is not None):
            if not (NUM_KEYS[t] == '.' and '.' in self.len_typed):
                self.len_typed += NUM_KEYS[t]
                context.area.header_text_set(f"{self._typed_what()}: {typed_label(context, self.len_typed)[:-1]}")
                self._quick_update(context, event)
        elif v == 'PRESS' and t == 'BACK_SPACE' and self.len_typed:
            self.len_typed = self.len_typed[:-1]
            context.area.header_text_set(f"{self._typed_what()}: {typed_label(context, self.len_typed)[:-1]}"
                                         if self.len_typed else None)
            self._quick_update(context, event)
        elif v == 'PRESS' and (t == 'BACK_SPACE' or (t == 'Z' and event.ctrl)):
            self._reset_shape(context)
            self._quick_update(context, event)
        elif t in {'RET', 'NUMPAD_ENTER', 'SPACE'} and v == 'PRESS':
            if self.q_anchor is not None:
                self._quick_update(context, event)
                if self._quick_valid():
                    self._start_extrude(context, event)
            elif self.rings_done:
                self._back_to_height(context, event)
        elif t == 'RIGHTMOUSE' and v == 'PRESS':
            if self.rings_done:
                self._back_to_height(context, event)
                return {'RUNNING_MODAL'}
            self._cleanup(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    # -- height --------------------------------------------------------------

    def _raw_height(self, context, mouse):
        """How far along the normal the mouse is, or None where that's anywhere (the way out to
        infinity). Only good for telling how far it has moved since _hold_height."""
        n = self.ex_normal
        anchor = self.ex_base
        if self.height_end_on:  # the arrow is just a dot: use vertical mouse travel instead
            p0 = view3d_utils.region_2d_to_location_3d(context.region, context.region_data, (0, 0), anchor)
            p1 = view3d_utils.region_2d_to_location_3d(context.region, context.region_data, (0, 1), anchor)
            return mouse[1] * (p1 - p0).length
        origin, direction = self._ray(context, mouse)
        if abs(direction.normalized().dot(n)) >= END_ON:
            return None
        res = geometry.intersect_line_line(anchor, anchor + n, origin, origin + direction)
        return (res[0] - anchor).dot(n) if res is not None else None

    def _hold_height(self, context, mouse, h):
        """Carry on from height h, wherever the mouse is now, in the view as it is now."""
        rv3d = context.region_data
        self.height_view = rv3d.perspective_matrix.copy()
        # How the mouse is read is settled once for a view: changing over halfway through a move
        # would make the height jump
        ways = [rv3d.view_matrix.inverted().col[2].xyz.normalized()]
        px = self._to_px(context, self.ex_base)
        if px is not None:
            ways.append(self._ray(context, px)[1].normalized())
        self.height_end_on = any(abs(w.dot(self.ex_normal)) >= END_ON for w in ways)
        raw = self._raw_height(context, mouse)
        self.height_zero = raw - h if raw is not None else None
        self.height_free = h

    def _update_height(self, context, event):
        if self.typed:
            h = parse_length(context, self.typed)
            if h is None:
                return
        else:
            mouse = (event.mouse_region_x, event.mouse_region_y)
            if context.region_data.perspective_matrix != self.height_view:
                self._hold_height(context, mouse, self.height_free)  # turning the view mustn't change it
            raw = self._raw_height(context, mouse)
            if raw is not None and self.height_zero is None:
                self.height_zero = raw - self.height_free
            h = self.height_free = raw - self.height_zero if raw is not None else self.height_free
            s = self._settings(context)
            if s.use_snap and not event.ctrl:
                h = snap_value(h, s.snap_step)
        if self._always_cuts():
            h = -abs(h)  # a cut always goes into the surface, whichever way you drag
        self.cur_height = h

    def _always_cuts(self):
        """Set to cut whatever it's drawn on, so it can only go inwards."""
        if not getattr(self, "locked_target", "") or self.free_plane:
            return False
        if self.editing:
            return self.edit_attach == 'CUT' and being_edited(bpy.data.objects.get(self.locked_target))
        return self.attach == 'CUT'

    def _edit_result(self):
        """In Edit Mode, what the shape being pulled up will do to the mesh."""
        target = bpy.data.objects.get(self.locked_target) if self.locked_target else None
        return edit_result(self.edit_attach, self.cur_height, self.cur_symmetric, target, self.free_plane)

    def _extrude_hint(self):
        on_it = self.editing and self.edit_attach == 'AUTO' and (
            self.free_plane or (self.locked_target and being_edited(bpy.data.objects.get(self.locked_target))))
        return ("Pull out: join   Push in: cut   " if on_it else "") + EXTRUDE_HINT

    # -- modal -----------------------------------------------------------

    def invoke(self, context, event):
        if context.space_data.type != 'VIEW_3D':
            return {'CANCELLED'}
        self.editing = context.mode == 'EDIT_MESH'
        self._take_up_tool(context)
        self.pts = []
        self.rings_done = []  # outlines already closed, when adding holes / pieces (H)
        self.mirror_at = None     # where the mirror line runs through (the first click)
        self.mirror_half = None   # the half drawn, while extruding the whole mirrored outline
        self.rings_added = 0     # outlines added with the one being extruded (mirror twins, letters)
        self.q_extra = []        # a quick shape's other outlines (a text's letters)
        self.q_text = None       # (text, font name, box) of a Text shape
        self.on_axis = False
        self.plane = None
        self.wrapper = self.smap = None
        self.wrap_anchor = (0.0, 0.0)
        self.snap_world = None
        self.hover = None
        self.hover_plane = None
        self.hover_face = None
        self.locked_face = None
        self.hover_target = None
        self.locked_target = ""
        self.free_plane = False
        self.stage = 'DRAW'
        self.lmb_down = False
        self.press_px = None
        self.typed = ""
        self.len_typed = ""
        self.cur_height = 0.0
        self.anchor_xy = (0.0, 0.0)
        self.height_zero = self.height_free = 0.0
        self.height_view = None  # the view the height is measured in
        self.height_end_on = False
        self.closing = False
        self.axis = None
        self.mode = self._settings(context).mode
        _RUNNING[0] = True
        _IDLE.clear()
        self.q_anchor = None
        self.q_end = None
        self.q_tip = None
        self.q_square = False
        self.snap_kind = None
        self.cur_taper = 1.0       # every new shape starts straight and one way
        self.cur_symmetric = False
        self._inner_cache = None   # a hollow shape's inner walls, for the preview
        self.group_starts = [0]    # where each set of outlines starts: the shape, then each H
        self.rep_group = None      # (from, to) the outlines Repeat copies; to is None while they're being drawn
        self.placing = False       # R: the mouse places the repeat's centre / step
        self.rep_typed = ""
        self.repeat = 'OFF'
        self._rep_cache = None
        self._rep_quick = False    # the preview's copies aren't merged (a big repeat being placed)
        self._rep_moves = []       # where the preview's copies go

        args = (context,)
        self._h3d = bpy.types.SpaceView3D.draw_handler_add(self._draw_3d, args, 'WINDOW', 'POST_VIEW')
        self._h2d = bpy.types.SpaceView3D.draw_handler_add(self._draw_2d, args, 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set(self._draw_hint())

        # Started by a click (toolbar tool): that click is the first point.
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            if self.mode == 'OUTLINE':
                self._press(context, event)
            else:
                self._quick_press(context, event)
        else:
            self.hover, self.hover_plane = self._hover_point(context, event)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def _take_up_tool(self, context):
        """Started from the Add menu, the search or a shortcut, make Draw Shape the tool in use: its
        settings show in the header, and they're what the shape is drawn with, as when it's started
        by a click with the tool."""
        name = next(t.bl_idname for t in (ShapeDrawTool, ShapeDrawEditTool) if t.bl_context_mode == context.mode)
        in_use = context.workspace.tools.from_space_view3d_mode
        tool = in_use(context.mode, create=False)
        if tool is None or tool.idname != name:
            bpy.ops.wm.tool_set_by_id(name=name)
            tool = in_use(context.mode, create=False)
            if tool is None or tool.idname != name:
                return
        settings = tool.operator_properties(VIEW3D_OT_shape_draw.bl_idname)
        for p in settings.bl_rna.properties.keys():
            # (what's only left from the last shape drawn doesn't count as set)
            if p != 'rna_type' and settings.is_property_set(p) and not self.properties.is_property_set(p):
                setattr(self, p, getattr(settings, p))

    def _mirror_now(self, context):
        """(axis, point on the line) while mirroring, else None."""
        axis = self._settings(context).mirror
        at = getattr(self, "mirror_at", None)
        return (axis, at) if axis != 'OFF' and at is not None else None

    def _half(self, context, pts):
        """Mirroring, and this outline starts on the line: it's half an outline."""
        m = self._mirror_now(context)
        return m if m is not None and self.mode == 'OUTLINE' and pts and on_mirror(pts[0]["co"], *m) else None

    def _floored(self):
        """Does the hollow shape being pulled up get a floor? (Not both ways, and not a cut.)"""
        cutting = self._edit_result() == 'CUT' if self.editing else bool(self.locked_target) and self.attach == 'CUT'
        return self.floor > 1e-9 and not self.cur_symmetric and not cutting

    def _inner_rings(self, bases):
        """The insides of a hollow shape's walls, in drawing coordinates: worked out again
        only when the outlines or the wall change, not on every redraw."""
        key = (self.wall, tuple(s[0] for b in bases for s in b))
        got = getattr(self, "_inner_cache", None)
        if got is None or got[0] != key:
            rings = resolve_rings(orient_rings([dedupe_ring(b) for b in bases]))
            got = (key, erode_rings(rings, self.wall))
            self._inner_cache = got
        return got[1]

    # -- repeat (R while pulling up) ----------------------------------------------------------

    def _group_start(self):
        """Where the set of outlines being drawn starts: 0, or where H was last pressed."""
        while len(self.group_starts) > 1 and self.group_starts[-1] > len(self.rings_done):
            self.group_starts.pop()
        return self.group_starts[-1]

    def _check_repeat(self):
        """After going back into outlines closed earlier: a repeat of ones that aren't there any
        more goes, and one of the set being drawn again takes in what's added to it again."""
        g, n = self.rep_group, len(self.rings_done)
        if g is None:
            return
        if g[0] > n:
            self.rep_group, self.repeat = None, 'OFF'
        elif g[1] is not None and n < g[1]:
            self.rep_group = (g[0], None)

    def _rep_span(self, n):
        """(from, to): the run of the shape's n outlines that the repeat copies."""
        a, b = self.rep_group
        return a, n if b is None else b

    def _rep_measure(self):
        """Measure up the outlines being repeated: their points and middle, and the spots a
        centre to turn them round snaps to: the middle of what was drawn before them, the
        middle of the face they're on, the first click, and their own middle."""
        outlines = [*self.rings_done, self.pts]
        a, b = self._rep_span(len(outlines))
        polys = [[s[0] for s in sample_outline(r, 12)] for r in outlines[a:b]]
        before = [s[0] for r in outlines[:a] for s in sample_outline(r, 12)]
        self._rep_polys = polys
        self._rep_pts = [q for p in polys for q in p]
        self._rep_mid = bounds_center(self._rep_pts)
        spots = []  # most likely first
        if before:
            spots.append(bounds_center(before))
        face = self.locked_face
        if face and getattr(self, "smap", None) is None:
            loc = [self._to_local(v) for v in face]
            spots.append((sum(p[0] for p in loc) / len(loc), sum(p[1] for p in loc) / len(loc)))
        if a == 0:
            first = tuple(self.wrap_anchor)
        else:  # a later set's first click, if it was drawn point by point
            first = tuple(outlines[a][0]["co"]) if self.mode == 'OUTLINE' else None
        self._rep_first = first
        self._rep_spots = spots + ([first] if first is not None else []) + [self._rep_mid]

    def _rep_defaults(self):
        """Start a repeat of the outlines being drawn off somewhere sensible: round the middle
        of what was drawn before them (else of the face they're on, else the first click, if
        that isn't right inside them), or in a row along the drawing's X, half their size apart."""
        self._rep_measure()
        x0, x1, y0, y1 = _bbox(self._rep_pts)
        w, h = x1 - x0, y1 - y0
        size = max(w, h, 1e-6)
        polys = self._rep_polys

        def deep(q):  # well inside them: copies turned round it would only pile up on each other
            return sum(point_in_poly(q, p) for p in polys) % 2 == 1 and all(
                _dist_to_ring(q, p) > size * 0.02 for p in polys)

        # a circle, say, drawn from its middle: round a point below it, so they make a ring
        centre = (self._rep_mid[0], self._rep_mid[1] - size)
        for q in self._rep_spots[:-1]:  # (the last is their own middle)
            if not deep(q):
                centre = q
                break
        self.repeat_centre = centre
        gap = min(w, h) * 0.5 or size * 0.5
        self.repeat_offset = (w + gap, 0.0)
        self.repeat_row_spacing = h + gap

    def _row_spacing_for(self, dx, dy):
        """Rows as far apart as the row's copies are: the same gap between them."""
        ln = math.hypot(dx, dy)
        if ln < 1e-12:
            return self.repeat_row_spacing
        ux, uy = dx / ln, dy / ln
        along = [x * ux + y * uy for x, y in self._rep_pts]
        perp = [y * ux - x * uy for x, y in self._rep_pts]
        spacing = (max(perp) - min(perp)) + ln - (max(along) - min(along))
        return spacing if spacing > 1e-9 else ln

    def _start_repeat(self, context):
        """R while pulling a shape up: repeat the outlines being drawn (in a row or round), and
        let the mouse place them."""
        start = self._group_start()
        if self.rep_group is None or self.rep_group[0] != start:
            if self.rep_group is not None:
                self.report({'INFO'}, "A shape repeats one set of outlines: these ones now")
            self.rep_group = (start, None)
            self.repeat = 'ROUND'
            self._rep_defaults()
        else:
            self._rep_measure()
        self.placing = True
        self.rep_typed = ""
        self.snap_kind = self.snap_world = None
        context.workspace.status_text_set(REPEAT_HINTS[self.repeat])

    def _end_repeat(self, context, event, keep=True):
        """Back to pulling the shape up, from the height it was at (wherever the mouse is now)."""
        if not keep:
            self.repeat, self.rep_group = 'OFF', None
        self.placing = False
        self.rep_typed = ""
        self.snap_kind = self.snap_world = None
        if not self.typed:
            self._hold_height(context, (event.mouse_region_x, event.mouse_region_y), self.cur_height)
        context.workspace.status_text_set(self._extrude_hint())

    def _rep_centre_at(self, context, event):
        """The centre under the mouse, on the drawing: snapped to the spots _rep_measure found,
        then the face's corners and edges, then the grid (none with Ctrl)."""
        mouse = (event.mouse_region_x, event.mouse_region_y)
        raw = self._mouse_local(context, mouse, event, snap=False)
        if raw is None:
            return None
        if not event.ctrl:
            m = Vector(mouse)
            best, best_d = None, SNAP_PX
            for xy in self._rep_spots:
                px = self._to_px(context, self._pos(xy, 0.0))
                if px is not None and (px - m).length < best_d:
                    best, best_d = xy, (px - m).length
            if best is not None:
                self.snap_kind, self.snap_world = 'VERT', self._pos(best, 0.0)
                return best
            got = self._geo_snap(context, event, raw, self.plane, self.locked_face)
            if got is not None:
                return got
        return self._mouse_local(context, mouse, event)

    def _place_repeat(self, context, event):
        """Follow the mouse: the centre the copies turn round, or where the next one in the row goes."""
        self.snap_kind = self.snap_world = None
        if self.repeat == 'ROUND':
            xy = self._rep_centre_at(context, event)
            if xy is not None:
                self.repeat_centre = xy
            return
        xy = self._mouse_local(context, (event.mouse_region_x, event.mouse_region_y), event, snap=False)
        if xy is None:
            return
        g = self._rep_mid
        s = self._settings(context)
        if event.shift:
            xy = snap_angle(g, xy)
        elif s.axis_lock:
            xy = lock_to_axis(g, xy)[0]
        dx, dy = xy[0] - g[0], xy[1] - g[1]
        if s.use_snap and not event.ctrl and s.snap_step > 0:
            if event.shift:  # keep the angle, snap how far
                ln = math.hypot(dx, dy)
                k = snap_value(ln, s.snap_step) / ln if ln > 1e-12 else 0.0
                dx, dy = dx * k, dy * k
            else:
                dx, dy = snap_value(dx, s.snap_step), snap_value(dy, s.snap_step)
        self.repeat_offset = (dx, dy)
        self.repeat_row_spacing = self._row_spacing_for(dx, dy)

    def _repeat_label(self, context):
        n = self.repeat_count
        if self.repeat == 'ROUND':
            return f"{n} round"
        text = f"{n} in a row, {format_length(context, math.hypot(*self.repeat_offset))} apart"
        return text + (f", {self.repeat_rows} rows" if self.repeat_rows > 1 else "")

    def _modal_repeat(self, context, event):
        """Placing a repeat: the mouse sets the centre (round) or the step (in a row)."""
        t, v = event.type, event.value
        which, step = option_key(event)
        if which == 'COUNT':
            self.repeat_count = max(1, min(REPEAT_MAX, self.repeat_count + step))
            self.rep_typed = ""
        elif which == 'AMOUNT' and self.repeat == 'ROW':
            self.repeat_rows = max(1, min(REPEAT_MAX, self.repeat_rows + step))
        elif t in NAV_EVENTS or (t.startswith('NUMPAD_') and t not in NUM_KEYS and t != 'NUMPAD_ENTER'):
            return {'PASS_THROUGH'}
        elif v == 'PRESS' and t in {'ESC', 'RIGHTMOUSE'}:
            self._end_repeat(context, event, keep=False)
        elif v == 'PRESS' and t in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'}:
            self._end_repeat(context, event)
        elif v == 'PRESS' and t == 'R':
            self.repeat = 'ROW' if self.repeat == 'ROUND' else 'ROUND'
            self._place_repeat(context, event)
            context.workspace.status_text_set(REPEAT_HINTS[self.repeat])
        elif v == 'PRESS' and t in NUM_KEYS and NUM_KEYS[t] != '.':
            self.rep_typed = (self.rep_typed + NUM_KEYS[t])[-2:]
            if int(self.rep_typed):
                self.repeat_count = min(REPEAT_MAX, int(self.rep_typed))
        elif v == 'PRESS' and t == 'BACK_SPACE':
            self.rep_typed = self.rep_typed[:-1]
            if self.rep_typed and int(self.rep_typed):
                self.repeat_count = min(REPEAT_MAX, int(self.rep_typed))
        elif t == 'MOUSEMOVE' or t in {'LEFT_CTRL', 'RIGHT_CTRL', 'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            self._place_repeat(context, event)
        if self.placing:
            context.area.header_text_set(f"Repeat: {self._repeat_label(context)}")
        else:
            context.area.header_text_set(None)
        return {'RUNNING_MODAL'}

    def _repeated(self, bases):
        """The rings with the repeat's copies (merged where they overlap), for the preview:
        worked out again only when the outlines or the repeat change."""
        a, b = self._rep_span(len(bases))
        rep = repeat_settings({"mode": self.repeat, "count": self.repeat_count, "offset": tuple(self.repeat_offset),
                               "rows": self.repeat_rows, "row_spacing": self.repeat_row_spacing,
                               "stagger": self.repeat_stagger, "centre": tuple(self.repeat_centre),
                               "angle": self.repeat_angle, "from": a, "to": b})
        # Moving the mouse while placing a big one: just the copies (merging them is left for
        # when it's placed), so the viewport keeps up
        self._rep_moves = repeat_moves(rep)
        merge = not self.placing or len(self._rep_moves) * sum(len(r) for r in bases[a:b]) <= 3000
        self._rep_quick = not merge
        key = (tuple(sorted(rep.items())), merge, tuple(s[0] for r in bases for s in r))
        got = self._rep_cache
        if got is None or got[0] != key:
            rings = [dedupe_ring(r) for r in bases]
            got = (key, rings[:a] + rings[b:] + repeat_rings(rings[a:b], rep, merge))
            self._rep_cache = got
        return got[1]

    def _first_centre(self):
        """The middle of what's drawn so far: the mirror line runs through it for a quick shape
        (all of a text), or when Mirror is turned on after the first outline is done."""
        xy = [s[0] for r in [*self.rings_done, self.pts, *getattr(self, "q_extra", ())] if r
              for s in sample_outline(r, 12)]
        return bounds_center(xy) if xy else None

    def _cycle_mirror(self, context):
        s = self._settings(context)
        s.mirror = {'OFF': 'X', 'X': 'Y', 'Y': 'OFF'}[s.mirror]
        if s.mirror != 'OFF' and self.mirror_at is None:
            if self.rings_done:
                self.mirror_at = self._first_centre()
            elif self.pts and self.mode == 'OUTLINE':
                self.mirror_at = tuple(self.pts[0]["co"])

    def _draw_hint(self):
        hint = MODE_HINTS[self.mode]
        if getattr(self, "rings_done", None):
            hint = hint.replace("Esc: cancel", "Enter / RMB: back to height   Esc: cancel")
        return hint

    def _add_outline(self, context):
        """H while extruding: draw another outline on the same surface. Inside the shape it
        makes a hole (inside a hole, a piece again); beside it, another piece."""
        self.rings_done.append(self.pts)
        n = len(self.rings_done)
        self.group_starts.append(n)  # a new set of outlines
        if self.rep_group is not None and self.rep_group[1] is None:
            self.rep_group = (self.rep_group[0], n)  # the repeat stays with the ones drawn so far
        self.pts = []
        self.mirror_half, self.rings_added = None, 0
        self.text_alone = False
        self.stage = 'DRAW'
        self.typed = ""
        self.len_typed = ""
        self.q_anchor = self.q_end = self.q_tip = None
        self.closing = False
        self.lmb_down = False
        context.area.header_text_set(None)
        context.workspace.status_text_set(self._draw_hint())

    def _back_to_height(self, context, event):
        """Leave the outline being added (if any) and go back to extruding the others."""
        self.pts = self.rings_done.pop()
        self._check_repeat()
        self.q_anchor = self.q_end = self.q_tip = None
        self._start_extrude(context, event, mirror=False)  # mirrored already

    def _cleanup(self, context):
        _RUNNING[0] = False
        if getattr(self, "_h3d", None):
            bpy.types.SpaceView3D.draw_handler_remove(self._h3d, 'WINDOW')
            self._h3d = None
        if getattr(self, "_h2d", None):
            bpy.types.SpaceView3D.draw_handler_remove(self._h2d, 'WINDOW')
            self._h2d = None
        context.workspace.status_text_set(None)
        context.area.header_text_set(None)
        context.area.tag_redraw()

    def _press(self, context, event):
        mouse = (event.mouse_region_x, event.mouse_region_y)
        if self._near_first(context, mouse):
            self._leave_straight(event)
            self._start_extrude(context, event)
            return
        xy, plane = self._hover_point(context, event)
        if xy is None:
            self._out_of_reach(context)
            return
        if self.plane is None:
            xy = self._lock_plane(context, plane, xy)
            self.mirror_at = tuple(xy) if self._settings(context).mirror != 'OFF' else None
        if self.pts and _same(self.pts[-1]["co"], xy):
            # Clicking the last point again: allow dragging out its handles.
            self._leave_straight(event)
            self.pull_from = self.pts[-1]
            self.lmb_down = True
            self.press_px = Vector(mouse)
            return
        self._add_point(event, xy)
        self.pull_from = None
        m = self._half(context, self.pts)
        if m is not None and len(self.pts) > 1 and on_mirror(xy, *m) and \
                any(not on_mirror(q["co"], *m) for q in self.pts):
            self._start_extrude(context, event)  # back on the mirror line: the half is done
            return
        self.lmb_down = True
        self.press_px = Vector(mouse)

    def _drag(self, context, event):
        mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        if not self.pts or (mouse - self.press_px).length < DRAG_PX:
            return
        xy = self._mouse_local(context, mouse, event)
        if xy is None:
            return
        self.pts[-1] = pull_handles(self.pull_from or self.pts[-1], xy, self._alt(event),
                                    again=self.pull_from is not None)

    def _start_extrude(self, context, event, mirror=True):
        self.len_typed = ""
        context.area.header_text_set(None)
        self.stage = 'EXTRUDE'
        self.lmb_down = False
        self.mirror_half, self.rings_added = None, 0
        if mirror and self.mirror_at is None and self._settings(context).mirror != 'OFF':
            self.mirror_at = self._first_centre()
        extra, self.q_extra = list(getattr(self, "q_extra", ())), []
        # a Text shape on its own can have its words changed in the redo panel
        self.text_alone = self.mode == 'TEXT' and not self.rings_done and mirror
        m = self._mirror_now(context) if mirror else None
        twins = []
        if m is not None and self.pts:
            side = mirror_side(self.pts, *m)
            if self._half(context, self.pts) is not None:
                self.mirror_half = self.pts
                self.pts = mirror_outline(self.pts, *m)
            elif side and all(mirror_side(r, *m) == side for r in extra):  # wholly on one side
                twins = [mirror_points(r, *m) for r in [self.pts, *extra]]
                self.text_alone = False
        self.rings_done += extra + twins
        self.rings_added = len(extra) + len(twins)
        samples = [s for ring in [*self.rings_done, self.pts] for s in sample_outline(ring, 12)]
        self.anchor_xy = bounds_center([s[0] for s in samples])
        self.ex_base, self.ex_normal = self._to_world(self.anchor_xy), self.plane[1]
        if self.smap is not None:
            self.ex_base, self.ex_normal = self.smap.point(self.anchor_xy[0] - self.wrap_anchor[0],
                                                           self.anchor_xy[1] - self.wrap_anchor[1])
        self._hold_height(context, (event.mouse_region_x, event.mouse_region_y), 0.0)
        self.cur_height = 0.0
        self.typed = ""
        context.workspace.status_text_set(self._extrude_hint())

    def _finish(self, context):
        self._cleanup(context)
        outlines = [*self.rings_done, self.pts]
        self.points.clear()
        for p in outlines[0]:
            item = self.points.add()
            item.co, item.h_in, item.h_out, item.smooth = p["co"], p["h_in"], p["h_out"], p["smooth"]
        self.rings.clear()
        for ring in outlines[1:]:
            pr = self.rings.add()
            for p in ring:
                item = pr.points.add()
                item.co, item.h_in, item.h_out, item.smooth = p["co"], p["h_in"], p["h_out"], p["smooth"]
        self.is_text = bool(getattr(self, "text_alone", False)) and getattr(self, "q_text", None) is not None
        if self.is_text:
            self.text, self.text_font, self.text_box = self.q_text
        o, n, x = self.plane
        self.plane_origin, self.plane_normal, self.plane_xaxis = o, n, x
        self.height = self.cur_height
        self.symmetric = self.cur_symmetric
        self.taper = self.cur_taper
        self.has_wrap_anchor = True
        self.target = self.locked_target
        self.surface_material = getattr(self, "locked_material", "") if self.locked_target else ""
        if self.repeat == 'OFF' or self.rep_group is None:
            # none, but the redo panel can still turn one on: for the last outlines drawn, set up
            # somewhere sensible
            self.repeat = 'OFF'
            self.rep_group = (self._group_start(), None)
            self._rep_defaults()
        self.repeat_from, self.repeat_to = self._rep_span(len(outlines))
        return self.execute(context)

    def modal(self, context, event):
        try:
            return self._modal(context, event)
        except Exception:
            self._cleanup(context)
            raise

    def _modal(self, context, event):
        context.area.tag_redraw()
        t, v = event.type, event.value
        if self.stage == 'EXTRUDE' and self.placing:
            return self._modal_repeat(context, event)

        # Picked from the Q menu (or the header) while drawing
        if self.stage == 'DRAW' and self._settings(context).mode != self.mode:
            self._set_mode(context, self._settings(context).mode)
            if self.mode == 'OUTLINE':
                self._refresh_hover(context, event)
            else:
                self._quick_update(context, event)

        which, step = option_key(event)
        if which and self.stage == 'EXTRUDE':
            if t not in {'MINUS', 'NUMPAD_MINUS', 'EQUAL', 'NUMPAD_PLUS'}:  # - flips a typed height
                self.cur_taper = max(0.0, round(self.cur_taper + 0.1 * step, 3))
                return {'RUNNING_MODAL'}
        elif which and self.stage == 'DRAW' and self.q_anchor is not None and self.mode != 'OUTLINE':
            if self._adjust_shape(context, event, which, step):
                return {'RUNNING_MODAL'}

        typing_len = self.stage == 'DRAW' and bool(self.len_typed)
        if self.stage == 'DRAW' and t == 'Q' and v == 'PRESS' and not typing_len and not self.lmb_down:
            # (not left to the tool's Q: it's only there while that's the tool in use)
            bpy.ops.wm.call_menu(name=VIEW3D_MT_shape_draw_shapes.bl_idname)
            return {'RUNNING_MODAL'}
        if t in NAV_EVENTS or (t.startswith('NUMPAD_') and self.stage == 'DRAW'
                               and t != 'NUMPAD_ENTER' and not (typing_len and t in NUM_KEYS)):
            return {'PASS_THROUGH'}

        if t == 'ESC' and v == 'PRESS' and typing_len:
            self._set_len_typed(context, event, "")
            return {'RUNNING_MODAL'}
        if t == 'ESC' and v == 'PRESS':
            self._cleanup(context)
            return {'CANCELLED'}

        if self.stage == 'DRAW' and v == 'PRESS' and t == 'M' and not typing_len and not self.lmb_down:
            self._cycle_mirror(context)
            return {'RUNNING_MODAL'}
        if self.stage == 'DRAW' and v == 'PRESS' and t in MODE_KEYS and not typing_len and not self.lmb_down:
            self._set_mode(context, MODE_KEYS[t])
            if self.mode == 'OUTLINE':
                self._refresh_hover(context, event)
            else:
                self._quick_update(context, event)
            return {'RUNNING_MODAL'}
        if self.stage == 'DRAW' and self.mode != 'OUTLINE':
            return self._modal_quick(context, event)

        if self.stage == 'DRAW':
            if t in {'MOUSEMOVE', 'LEFT_ALT', 'RIGHT_ALT'} or (t in {'LEFT_SHIFT', 'RIGHT_SHIFT'} and typing_len):
                if self.lmb_down:
                    self._drag(context, event)
                self._refresh_hover(context, event)
            elif typing_len and v == 'PRESS' and t in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'}:
                self._place_typed(context, event)
            elif v == 'PRESS' and t in NUM_KEYS and self.pts and not self.lmb_down:
                if not (NUM_KEYS[t] == '.' and '.' in self.len_typed):
                    self._set_len_typed(context, event, self.len_typed + NUM_KEYS[t])
            elif v == 'PRESS' and t == 'BACK_SPACE' and typing_len:
                self._set_len_typed(context, event, self.len_typed[:-1])
            elif t == 'LEFTMOUSE':
                if v in {'PRESS', 'DOUBLE_CLICK'}:
                    self._press(context, event)
                elif v == 'RELEASE':
                    self.lmb_down = False
            elif t in {'RET', 'NUMPAD_ENTER', 'SPACE'} and v == 'PRESS':
                if outline_ok(self.pts):
                    self._leave_straight(event)
                    self._start_extrude(context, event)
                elif self.rings_done:
                    self._back_to_height(context, event)
            elif v == 'PRESS' and (t == 'BACK_SPACE' or (t == 'Z' and event.ctrl)):
                if self.pts:
                    self._undo_point()
                    if not self.pts and not self.rings_done:
                        self.plane = None
                        self.wrapper = self.smap = None
                        self.locked_face = None
                        self.locked_target = ""
                        self.mirror_at = None
                elif self.rings_done:  # back into the last outline closed
                    self.pts = self.rings_done.pop()
                    self._check_repeat()
                    context.workspace.status_text_set(self._draw_hint())
            elif t == 'RIGHTMOUSE' and v == 'PRESS':
                if self.rings_done:
                    self._back_to_height(context, event)
                    return {'RUNNING_MODAL'}
                self._cleanup(context)
                return {'CANCELLED'}
            return {'RUNNING_MODAL'}

        # EXTRUDE stage
        if t == 'MOUSEMOVE':
            self._update_height(context, event)
        elif t in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'} and v == 'PRESS':
            return self._finish(context)
        elif t == 'RIGHTMOUSE' and v == 'PRESS':
            self.stage = 'DRAW'
            self.typed = ""
            if self.mirror_half is not None:  # back to the half that was drawn
                self.pts = self.mirror_half
            for _ in range(self.rings_added):
                self.rings_done.pop()
            self._check_repeat()
            self.mirror_half, self.rings_added = None, 0
            context.area.header_text_set(None)
            context.workspace.status_text_set(self._draw_hint())
        elif v == 'PRESS' and t == 'H':
            self._add_outline(context)
            return {'RUNNING_MODAL'}
        elif v == 'PRESS' and t == 'R':
            self._start_repeat(context)
            self._place_repeat(context, event)
            context.area.header_text_set(f"Repeat: {self._repeat_label(context)}")
            return {'RUNNING_MODAL'}
        elif v == 'PRESS' and t in NUM_KEYS:
            self.typed += NUM_KEYS[t]
            self._update_height(context, event)
        elif v == 'PRESS' and t in {'MINUS', 'NUMPAD_MINUS'}:
            self.typed = self.typed[1:] if self.typed.startswith('-') else '-' + self.typed
            self._update_height(context, event)
        elif v == 'PRESS' and t == 'BACK_SPACE':
            self.typed = self.typed[:-1]
            self._update_height(context, event)
        elif t in {'LEFT_CTRL', 'RIGHT_CTRL'}:
            self._update_height(context, event)
        elif v == 'PRESS' and t == 'B':
            if self._always_cuts():
                self.report({'INFO'}, "A cut always goes one way, into the surface")
            else:
                self.cur_symmetric = not self.cur_symmetric
        elif v == 'PRESS' and t == 'W':
            self.use_wall = not self.use_wall

        if self.stage == 'EXTRUDE':
            shown = typed_label(context, self.typed)[:-1] if self.typed else format_length(context, self.cur_height)
            extra = "   Both ways" if self.cur_symmetric else ""
            if self.editing and abs(self.cur_height) > 1e-6:
                extra += {'JOIN': "   Join", 'CUT': "   Cut", 'ADD': "   Separate part"}[self._edit_result()]
            elif self.free_plane and not self.editing and self.attach != 'OFF':
                extra += f"   {ATTACH_TO[self.attach]} {self.locked_target}" if self.locked_target \
                    else f"   Nothing selected to {ATTACH_VERB[self.attach]}"
            if abs(self.cur_taper - 1.0) > 1e-6:
                extra += f"   Taper: {round(self.cur_taper * 100)}%"
            if self.use_wall:
                extra += f"   Hollow: {format_length(context, self.wall)} walls"
                if self._floored():
                    extra += f", {format_length(context, self.floor)} floor"
            if self.repeat != 'OFF':
                extra += f"   Repeat: {self._repeat_label(context)}"
            if getattr(self, "crossing", False):
                extra += "   Red: edges cross or fold over"
            context.area.header_text_set(f"Height: {shown}{extra}")
        return {'RUNNING_MODAL'}

    # -- viewport overlay ------------------------------------------------

    def _preview_points(self):
        pts = [dict(p) for p in self.pts]
        if self.stage == 'DRAW' and pts and not self.lmb_down and getattr(self, "sharp", False):
            pts[-1] = straight_on(pts[-1])
        if self.stage == 'DRAW' and self.hover is not None and not self.lmb_down and not self.closing:
            if not pts or not _same(pts[-1]["co"], self.hover):
                pts.append({"co": self.hover, "h_in": self.hover, "h_out": self.hover, "smooth": False})
        return pts

    def _draw_3d(self, context):
        try:
            self._draw_3d_impl(context)
        except Exception as exc:  # never let a draw error kill the viewport
            print("Shape Draw overlay error:", exc)

    def _draw_3d_impl(self, context):
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_test_set('NONE')
        try:
            self._draw_grid(context)
            self._draw_face_highlight()
            plane = self.plane or self.hover_plane
            if plane is not None:
                self._draw_shape(context, plane)
        finally:
            gpu.state.blend_set('NONE')
            gpu.state.depth_test_set('LESS_EQUAL')

    def _draw_grid(self, context):
        """Snap grid on the drawing plane, covering the face plus what's drawn."""
        if self.stage != 'DRAW':
            return
        s = self._settings(context)
        plane = self.plane or self.hover_plane
        if plane is None or not s.use_snap or s.snap_step <= 0:
            return
        face = self.locked_face if self.plane else self.hover_face
        pts2d = [p["co"] for ring in [*getattr(self, "rings_done", ()), self.pts] for p in ring]
        if self.hover is not None:
            pts2d.append(self.hover)
        if getattr(self, "q_anchor", None) is not None and getattr(self, "q_end", None) is not None:
            pts2d += [self.q_anchor, self.q_end]
        step = s.snap_step
        if getattr(self, "smap", None) is not None and self.plane is not None:
            self._draw_surface_grid(pts2d, step)
            return
        if face:
            pts2d += [self._to_local(v, plane) for v in face]
            pad = step * 2
        else:  # ground: a patch around the cursor and the shape
            pad = max(step * 8, 1.0)
        if not pts2d:
            return
        xs = [p[0] for p in pts2d]
        ys = [p[1] for p in pts2d]
        x0, x1 = min(xs) - pad, max(xs) + pad
        y0, y1 = min(ys) - pad, max(ys) + pad
        # Keep the line count sane on huge faces / tiny steps.
        mult = max(1, math.ceil(max(x1 - x0, y1 - y0) / step / 160))
        g = step * mult
        i0, i1 = math.floor(x0 / g), math.ceil(x1 / g)
        j0, j1 = math.floor(y0 / g), math.ceil(y1 / g)
        x0, x1, y0, y1 = i0 * g, i1 * g, j0 * g, j1 * g
        minor, major = [], []
        w = lambda x, y: self._to_world((x, y), plane)
        for i in range(i0, i1 + 1):
            (major if i % 4 == 0 else minor).extend((w(i * g, y0), w(i * g, y1)))
        for j in range(j0, j1 + 1):
            (major if j % 4 == 0 else minor).extend((w(x0, j * g), w(x1, j * g)))
        alpha = 1.0 if self.plane else 0.6
        _draw_lines(minor, (1.0, 1.0, 1.0, 0.10 * alpha), 1.0)
        _draw_lines(major, (1.0, 1.0, 1.0, 0.25 * alpha), 1.0)

    def _draw_surface_grid(self, pts2d, step):
        """The snap grid laid over a curved surface: the lines bend round it with the shape."""
        if not pts2d:
            return
        pad = step * 3
        off = self.smap.wrap.reach * 0.002  # a hair off the surface, so it isn't hidden by it
        xs = [p[0] for p in pts2d]
        ys = [p[1] for p in pts2d]
        x0, x1 = min(xs) - pad, max(xs) + pad
        y0, y1 = min(ys) - pad, max(ys) + pad
        mult = max(1, math.ceil(max(x1 - x0, y1 - y0) / step / 24))  # at most ~24 lines a side
        g = step * mult
        i0, i1 = math.floor(x0 / g), math.ceil(x1 / g)
        j0, j1 = math.floor(y0 / g), math.ceil(y1 / g)
        # Bend points sit at fixed spots on the grid (not spread along each line), so as the
        # mouse moves and the grid grows, the next frame reuses nearly all of them
        sub = max(1, math.ceil(g / (self.smap.wrap.reach / 30)))
        seg = g / sub
        minor, major = [], []
        # New bend points cost a walk each: work out ~10 ms worth a frame and fill in the rest
        # over the next few, so the grid never holds the viewport up
        smap, ax, ay = self.smap, self.wrap_anchor[0], self.wrap_anchor[1]
        budget = time.perf_counter() + 0.010
        pending = [False]

        def at(xy):
            du, dv = xy[0] - ax, xy[1] - ay
            got = smap.cache.get((round(du, 7), round(dv, 7)))
            if got is None:
                if time.perf_counter() > budget:
                    pending[0] = True
                    return None
                got = smap.point(du, dv)
            return got[0] + got[1] * off

        def line(fixed, lo, hi, along_x, out):
            prev = None
            for t in range(lo * sub, hi * sub + 1):
                xy = (t * seg, fixed) if along_x else (fixed, t * seg)
                cur = at(xy)
                if prev is not None and cur is not None:
                    out += [prev, cur]
                prev = cur

        for i in range(i0, i1 + 1):
            line(i * g, j0, j1, False, major if i % 4 == 0 else minor)
        for j in range(j0, j1 + 1):
            line(j * g, i0, i1, True, major if j % 4 == 0 else minor)
        gpu.state.depth_test_set('LESS_EQUAL')  # only the side of the object you can see
        try:
            _draw_lines(minor, (1.0, 1.0, 1.0, 0.14), 1.0)
            _draw_lines(major, (1.0, 1.0, 1.0, 0.35), 1.0)
        finally:
            gpu.state.depth_test_set('NONE')
        if pending[0]:  # come back for the rest
            area = bpy.context.area

            def again():
                try:
                    area.tag_redraw()
                except ReferenceError:
                    pass
                return None
            bpy.app.timers.register(again, first_interval=0.02)

    def _draw_face_highlight(self):
        """Outline the face the shape will be drawn on (hovered, then locked)."""
        if self.stage != 'DRAW':
            return
        face = self.locked_face if self.plane else self.hover_face
        if not face or len(face) < 3:
            return
        locked = self.plane is not None
        try:
            tris = geometry.tessellate_polygon([face])
        except Exception:
            tris = []
        _draw_tris(face, list(tris), (*COL_HANDLE[:3], 0.06 if locked else 0.14))
        loop = []
        for i in range(len(face)):
            loop += [face[i], face[(i + 1) % len(face)]]
        _draw_lines(loop, (*COL_HANDLE[:3], 0.35 if locked else 0.9), 1.5 if locked else 2.5)

    def _placer(self, plane):
        """pos(xy, z): _pos, set up once per redraw, as it's called for every point drawn (a grid
        of copies can be tens of thousands)."""
        plane = plane or self.plane
        smap = getattr(self, "smap", None)
        if smap is not None and plane is self.plane:
            ax, ay = self.wrap_anchor
            return lambda xy, z: smap.place(xy[0] - ax, xy[1] - ay, z)
        o, n, x = plane
        y = n.cross(x)
        (ox, oy, oz), (nx, ny, nz), (xx, xy_, xz), (yx, yy, yz) = o, n, x, y
        return lambda p, z: Vector((ox + xx * p[0] + yx * p[1] + nx * z, oy + xy_ * p[0] + yy * p[1] + ny * z,
                                    oz + xz * p[0] + yz * p[1] + nz * z))

    def _fill(self, polys):
        """fill_tris for the preview, worked out again only when the outlines change."""
        key = tuple(q for p in polys for q in p)
        got = getattr(self, "_fill_cache", None)
        if got is None or got[0] != key:
            got = (key, fill_tris(polys))
            self._fill_cache = got
        return got[1]

    def _draw_shape(self, context, plane):
        pts = self._preview_points()
        h = self.cur_height if self.stage == 'EXTRUDE' else 0.0
        pos = self._placer(plane)
        to_w = lambda xy: pos(xy, 0.0)  # noqa: E731
        self.crossing = False
        done = [r for r in getattr(self, "rings_done", ()) if len(r) >= 2]  # closed already (H)
        if self.stage == 'DRAW':  # a text's other letters, while sizing it
            done += [r for r in getattr(self, "q_extra", ()) if len(r) >= 2]
        half = self._half(context, pts) if self.stage == 'DRAW' else None
        whole = mirror_outline(pts, *half) if half is not None else pts
        closed = len(whole) >= 2 and (self.stage == 'EXTRUDE' or len(whole) >= 3)
        outlines = done + ([whole] if closed else [])
        drawn = [sample_outline(r, 16, closed=True) for r in outlines]
        repeating = self.stage == 'EXTRUDE' and bool(outlines) and self.repeat != 'OFF' and self.rep_group is not None
        bases = self._repeated(drawn) if repeating else drawn  # with the copies
        wrapped = [self._wrap_samples(b) for b in bases]
        rings_w = [[to_w(s[0]) for s in sm] for sm in wrapped]
        # (not while a big repeat is following the mouse: its walls come back once it's placed)
        hollow = self.stage == 'EXTRUDE' and bool(outlines) and self.use_wall and not (repeating and self._rep_quick)
        inner = [self._wrap_samples(r) for r in self._inner_rings(bases)] if hollow else []
        floored = bool(inner) and self._floored()

        if outlines:
            # translucent fill, holes left open. Only the drawn shape is filled; while extruding,
            # the rest is lines, so the shape stays readable instead of stacking up into a block.
            # Filled as the caps will be: letters side by side, holes, overlaps (and only the
            # walls of a shape hollowed right through).
            fill = wrapped + ([] if floored else inner)
            moves = self._rep_moves if repeating and self._rep_quick and getattr(self, "smap", None) is None else None
            if moves and self._rep_span(len(drawn)) == (0, len(drawn)):
                # a big repeat following the mouse, its copies not merged yet: fill one and stamp it
                # (filled together, the overlaps would show as holes, and take a while)
                co1, tri1 = self._fill([[s[0] for s in sm] for sm in bases[:len(bases) // len(moves)]])
                _draw_tris([to_w((c * x - s * y + dx, s * x + c * y + dy)) for c, s, dx, dy in moves for x, y in co1],
                           [[i + k * len(co1) for i in t] for k in range(len(moves)) for t in tri1], COL_FILL)
            else:
                co2, tris = self._fill([[s[0] for s in sm] for sm in fill])
                fill_w = [to_w(s[0]) for sm in fill for s in sm]
                _draw_tris(fill_w + [to_w(xy) for xy in co2[len(fill_w):]], tris, COL_FILL)
            # an outline that crosses itself: probably not what was meant. Checked on the plain
            # outlines (the extra wrap points can't add a crossing)
            bad = self._crossings([[q[0] for q in b] for b in drawn])
            if bad:
                self.crossing = True
                ends = [(drawn[r][i][0], drawn[r][(i + 1) % len(drawn[r])][0]) for r, i in bad]
                _draw_lines([to_w(xy) for e in ends for xy in e], COL_CROSS, 4.0)
            for rw in rings_w[:len(done)] if self.stage == 'DRAW' else ():  # the ones closed already
                _draw_lines([w for i in range(len(rw)) for w in (rw[i], rw[(i + 1) % len(rw)])], COL_LINE, 2.5)

        if self.stage == 'EXTRUDE' and outlines:
            # tapered about the middle of everything (copies too), as it's built
            ax, ay = bounds_center([s[0] for b in bases for s in b]) if repeating else self.anchor_xy
            as_mesh = self.output == 'MESH' or (self.locked_target and self.attach in {'JOIN', 'CUT'}) \
                or self.use_wall or repeating or self.editing or self._bent(drawn)
            taper = self.cur_taper if as_mesh else 1.0  # curves don't taper
            # A cog or star has dozens of corners: a few guides read better than a cage. Lots of
            # outlines (a grid of copies) get them on a handful only
            guides = max(4, 16 // len(bases))
            every = max(1, math.ceil(len(bases) / 24))
            drawn_l, top_l, folded, dashes = [], [], [], []  # all drawn at once: a grid can be thousands
            for k, (samples, ring) in enumerate(zip(wrapped, rings_w, strict=True)):
                m = len(ring)
                drawn_l += [w for i in range(m) for w in (ring[i], ring[(i + 1) % m])]  # the drawn shape
                xys = [q[0] for q in samples]
                corner_xy = ([q[0] for q in samples if q[1]] or xys[::8]) if k % every == 0 else []
                corner_xy = corner_xy[::max(1, math.ceil(len(corner_xy) / guides))]
                for sign in ((1, -1) if self.cur_symmetric else (1,)):
                    def far(xy, sign=sign):
                        return pos((ax + (xy[0] - ax) * taper, ay + (xy[1] - ay) * taper), h * sign)
                    top = [far(xy) for xy in xys]
                    top_l += [w for i in range(m) for w in (top[i], top[(i + 1) % m])]  # where it ends up
                    # Where the far edge runs backwards the walls have folded through each
                    # other (a tight hollow, or more height than the bend allows): show it in red
                    for i in range(m):
                        e, f = ring[(i + 1) % m] - ring[i], top[(i + 1) % m] - top[i]
                        if f.length > 1e-9 and e.length > 1e-9 and e.dot(f) <= 0:
                            folded += [top[i], top[(i + 1) % m]]
                    dashes += [(to_w(xy), far(xy)) for xy in corner_xy]
            _draw_lines(drawn_l, COL_LINE, 2.5)
            _draw_lines(top_l, COL_LINE_SOFT, 1.5)
            if folded:
                self.crossing = True
                _draw_lines(folded, COL_CROSS, 4.0)
            _draw_dashed(context, dashes, COL_LINE_SOFT, 1.5)
            if inner and abs(h) > 1e-9:  # the inside of the walls: at the far end, and at the floor
                zf = math.copysign(self.floor, h) if floored else 0.0
                levels = [h, -h] if self.cur_symmetric else [h, zf]
                inner_l = []
                for samples in inner:
                    xys = [q[0] for q in samples]
                    for z in levels:
                        sc = 1.0 + (taper - 1.0) * abs(z) / abs(h)
                        ring = [pos((ax + (x - ax) * sc, ay + (y - ay) * sc), z) for x, y in xys]
                        inner_l += [w for i in range(len(ring)) for w in (ring[i], ring[(i + 1) % len(ring)])]
                _draw_lines(inner_l, COL_LINE_SOFT, 1.5)
            base = self.ex_base
            _draw_dashed(context, [(base, base + self.ex_normal * h)], COL_ARROW, 2.0, 9.0, 5.0)  # the shaft
            if self.placing:
                self._draw_repeat_marks(context, to_w)
        elif len(pts) >= 2:
            ring = rings_w[-1] if closed else []
            open_samples = self._wrap_samples(sample_outline(pts, 16, closed=False), closed=False)
            open_line = [to_w(s[0]) for s in open_samples] + [to_w(pts[-1]["co"])]
            m = self._mirror_now(context)
            if half is not None:  # the mirrored half, softer
                back = self._wrap_samples(sample_outline(mirror_points(pts, *half), 16, closed=False), closed=False)
                _draw_lines([to_w(s[0]) for s in back] + [to_w(pts[0]["co"])], COL_LINE_SOFT, 1.5, 'LINE_STRIP')
            elif m is not None and mirror_side(pts, *m):  # its mirrored twin
                twin = mirror_points(pts, *m)
                tw = [to_w(s[0]) for s in self._wrap_samples(sample_outline(twin, 16, closed=closed), closed=closed)]
                _draw_lines(tw + tw[:1] if closed else tw, COL_LINE_SOFT, 1.5, 'LINE_STRIP')
            if self.mode != 'OUTLINE':  # quick shapes are always closed
                loop = []
                for i in range(len(ring)):
                    loop += [ring[i], ring[(i + 1) % len(ring)]]
                _draw_lines(loop, COL_LINE, 2.5)
            else:
                _draw_lines(open_line, COL_LINE, 2.5, 'LINE_STRIP')
                if len(pts) >= 3 and half is None:  # closing edge, faint (over the surface too when wrapping)
                    tail = self._wrap_samples(sample_outline([pts[-1], pts[0]], 16, closed=False) +
                                              [((tuple(pts[0]["co"])), True, False)], closed=False)
                    _draw_lines([to_w(s[0]) for s in tail], COL_LINE_SOFT, 1.5, 'LINE_STRIP')

        self._draw_mirror_line(context, plane)
        axis = getattr(self, "axis", None)
        if (self.stage == 'DRAW' and axis and self.pts and self.hover is not None
                and not self.lmb_down and not self.closing):
            o = self.pts[-1]["co"]
            reach = max(4.0, math.dist(o, self.hover) * 3)
            d = (reach, 0.0) if axis == 'X' else (0.0, reach)
            col = COL_AXIS_X if axis == 'X' else COL_AXIS_Y
            _draw_lines([to_w((o[0] - d[0], o[1] - d[1])), to_w((o[0] + d[0], o[1] + d[1]))], col, 1.5)

        if self.stage == 'DRAW' and self.mode != 'OUTLINE':
            if self.mode == 'TEXT' and self.q_anchor is not None and self.q_end is not None:
                x0, y0, w, h = box_frame(self.q_anchor, self.q_end)  # the box the words fit in
                box = [to_w(xy) for xy in ((x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h))]
                _draw_dashed(context, [(box[i], box[(i + 1) % 4]) for i in range(4)], COL_LINE_SOFT, 1.0)
            if self.q_anchor is not None:
                if shape_family(self.mode) == 'RADIAL' and self.pts and self.q_tip is not None:
                    _draw_lines([to_w(self.q_anchor), to_w(self.q_tip)], COL_LINE_SOFT, 1.5)
                _draw_points([to_w(self.q_anchor)], COL_FIRST, 9.0)
                if self.q_end is not None and self.snap_kind:
                    _draw_snap(to_w(self.q_end), self.snap_kind)
            elif self.hover is not None:
                _draw_hover(to_w(self.hover), self.snap_kind)
        elif self.stage == 'DRAW':
            # handles
            hl = []
            hp = []
            sharp = getattr(self, "sharp", False) and not self.lmb_down
            for i, p in enumerate(self.pts):
                p = straight_on(p) if sharp and i == len(self.pts) - 1 else p
                for h in (p["h_in"], p["h_out"]):
                    if not _same(h, p["co"]):
                        hl += [to_w(h), to_w(p["co"])]
                        hp.append(to_w(h))
            _draw_lines(hl, COL_HANDLE, 1.5)
            _draw_points(hp, COL_HANDLE, 6.0)
            corners = [to_w(p["co"]) for p in self.pts[1:]]
            _draw_points(corners, COL_POINT, 8.0)
            if self.pts:
                _draw_points([to_w(self.pts[0]["co"])], COL_FIRST, 13.0 if self.closing else 9.0)
            if self.hover is not None and not self.closing and not self.lmb_down:
                _draw_hover(to_w(self.hover), self.snap_kind)

    def _bent(self, rings):
        """Do these outlines go round a curved surface or over an edge, rather than lie on one flat face?"""
        smap, at = getattr(self, "smap", None), self.wrap_anchor
        return smap is not None and not smap.flat([(q[0][0] - at[0], q[0][1] - at[1]) for r in rings for q in r])

    def _rep_marker(self):
        """Where the repeat being placed is shown: its centre, or the next one in the row's middle."""
        if self.repeat == 'ROUND':
            return tuple(self.repeat_centre)
        return self._rep_mid[0] + self.repeat_offset[0], self._rep_mid[1] + self.repeat_offset[1]

    def _draw_repeat_marks(self, context, to_w):
        """While placing a repeat: the centre the copies turn round (with the spots it snaps to),
        or the step from the first in the row to the next."""
        mid, at = self._rep_mid, self._rep_marker()
        if self.repeat == 'ROUND':
            _draw_points([to_w(q) for q in self._rep_spots], (*COL_HANDLE[:3], 0.7), 6.0)
        _draw_dashed(context, [(to_w(mid), to_w(at))], COL_LINE_SOFT, 1.5)
        _draw_points([to_w(at)], COL_FIRST, 10.0)
        if self.snap_kind and self.snap_world is not None:
            _draw_snap(self.snap_world, self.snap_kind)

    def _draw_repeat_label(self, context):
        """How many, beside the centre (or the next one in the row) while placing a repeat."""
        px = self._to_px(context, self._pos(self._rep_marker(), 0.0))
        if px is None:
            return
        n = self.repeat_count
        text = f"× {n}" if self.repeat == 'ROUND' or self.repeat_rows < 2 else f"{n} × {self.repeat_rows}"
        font = 0
        blf.size(font, 15)
        blf.color(font, 1, 1, 1, 1)
        blf.enable(font, blf.SHADOW)
        blf.shadow(font, 3, 0, 0, 0, 0.8)
        blf.position(font, px.x + 12, px.y + 8, 0)
        blf.draw(font, text)
        blf.disable(font, blf.SHADOW)

    def _draw_mirror_line(self, context, plane):
        """The mirror line, dashed, through the first click (through the mouse before it, and
        through the middle of a quick shape being sized)."""
        axis = self._settings(context).mirror
        at = self.mirror_at
        if at is None:
            at = self.hover if self.plane is None else self._first_centre()
        if axis == 'OFF' or self.stage != 'DRAW' or at is None:
            return
        k = 1 if axis == 'X' else 0  # the line runs along the drawing's y for a left / right mirror
        vals = [at[k]] + [p["co"][k] for ring in [*self.rings_done, self.pts] for p in ring]
        if self.hover is not None:
            vals.append(self.hover[k])
        lo, hi = min(vals), max(vals)
        pad = max((hi - lo) * 0.5, 1.0)
        lo, hi = lo - pad, hi + pad
        n = 48
        line = [self._pos((at[0], lo + (hi - lo) * i / n) if axis == 'X' else (lo + (hi - lo) * i / n, at[1]),
                          0.0, plane) for i in range(n + 1)]
        _draw_lines([w for i in range(0, n, 2) for w in (line[i], line[i + 1])], COL_MIRROR, 1.5)

    def _draw_lengths(self, context):
        """Length label at the middle of every edge, the one being drawn brightest."""
        if self.stage != 'DRAW':
            return
        plane = self.plane or self.hover_plane
        pts = self._preview_points()
        if plane is None or len(pts) < 2:
            return
        live = len(pts) > len(self.pts) or self.lmb_down  # last edge follows the mouse
        edges = [(i, i + 1) for i in range(len(pts) - 1)]
        if len(pts) >= 3 and self._half(context, pts) is None:
            edges.append((len(pts) - 1, 0))  # closing edge (half an outline closes on the mirror line instead)
        family = shape_family(self.mode)
        if family in {'RADIAL', 'ARROW'}:
            self._draw_radius(context, plane)
            self._draw_option_label(context, plane)
            return
        if family == 'BOX':
            self._draw_box_size(context, plane)
            self._draw_option_label(context, plane)
            return
        font = 0
        blf.enable(font, blf.SHADOW)
        blf.shadow(font, 3, 0, 0, 0, 0.9)
        try:
            for i, j in edges:
                a, b = pts[i], pts[j]
                length = segment_length(a, b)
                if length < 1e-6:
                    continue
                px = self._to_px(context, self._pos(segment_midpoint(a, b), 0.0, plane))
                if px is None:
                    continue
                if live and j == len(pts) - 1:
                    size, col = 15, (1.0, 1.0, 1.0, 1.0)
                elif j == 0:
                    size, col = 12, (1.0, 1.0, 1.0, 0.5)
                else:
                    size, col = 12, (1.0, 0.85, 0.6, 0.9)
                text = format_length(context, length)
                if live and j == len(pts) - 1 and getattr(self, "len_typed", ""):
                    text = typed_label(context, self.len_typed)
                    col = (1.0, 0.85, 0.3, 1.0)
                blf.size(font, size)
                w, h = blf.dimensions(font, text)
                blf.color(font, *col)
                blf.position(font, px.x - w / 2, px.y + 6, 0)
                blf.draw(font, text)
        finally:
            blf.disable(font, blf.SHADOW)

    @staticmethod
    def _label(px, text, size=15, col=(1.0, 1.0, 1.0, 1.0), dy=6):
        font = 0
        blf.enable(font, blf.SHADOW)
        blf.shadow(font, 3, 0, 0, 0, 0.9)
        blf.size(font, size)
        w, _h = blf.dimensions(font, text)
        blf.color(font, *col)
        blf.position(font, px.x - w / 2, px.y + dy, 0)
        blf.draw(font, text)
        blf.disable(font, blf.SHADOW)

    def _draw_radius(self, context, plane):
        if self.q_anchor is None or not self.pts or self.q_tip is None:
            return
        a, b = self.q_anchor, self.q_tip
        px = self._to_px(context, self._pos(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), 0.0, plane))
        if px is None:
            return
        r = math.dist(a, b)
        sym = "" if shape_family(self.mode) == 'ARROW' else "r "
        text = f"{sym}{typed_label(context, self.len_typed)}" if self.len_typed else \
            f"{sym}{format_length(context, r)}"
        self._label(px, text, col=(1.0, 0.85, 0.3, 1.0) if self.len_typed else (1.0, 1.0, 1.0, 1.0))

    def _draw_box_size(self, context, plane):
        """Width under the box, height beside it."""
        if self.q_anchor is None or self.q_end is None or not self.pts:
            return
        x0, y0, w, h = box_frame(self.q_anchor, self.q_end, square=self.q_square)
        x1, y1 = x0 + w, y0 + h
        for xy, value in (((x0 + x1) / 2, y0), x1 - x0), ((x1, (y0 + y1) / 2), y1 - y0):
            if value < 1e-6:
                continue
            px = self._to_px(context, self._pos(xy, 0.0, plane))
            if px is not None:
                self._label(px, format_length(context, value), size=13, col=(1.0, 0.85, 0.6, 0.95))

    def _draw_option_label(self, context, plane):
        """The shape's count / amount by the mouse (6 sides, 12 teeth...)."""
        _n, _i, _f, count, amount, _t = SHAPES[self.mode]
        if self.q_anchor is None or not self.pts or not (count or amount):
            return
        s = self._settings(context)
        bits = []
        if count:
            bits.append(f"{getattr(s, count)} {COUNT_LABEL[count]}")
        if amount == "corner_radius":
            bits.append(f"corner {format_length(context, s.corner_radius)}")
        elif amount:
            bits.append(f"{AMOUNT_LABEL[amount]} {round(getattr(s, amount) * 100)}%")
        anchor = self.q_tip if self.q_tip is not None else self.q_end
        px = self._to_px(context, self._pos(anchor, 0.0, plane)) if anchor is not None else None
        if px is not None:
            self._label(px, "   ".join(bits), size=13, col=(0.55, 0.85, 1.0, 1.0), dy=-26)

    def _draw_2d(self, context):
        try:
            self._draw_lengths(context)
            if self.stage != 'EXTRUDE' or not self.pts:
                return
            if self.placing:
                self._draw_repeat_label(context)
            base = self.ex_base
            tip = base + self.ex_normal * self.cur_height
            px = self._to_px(context, tip)
            if px is None:
                return
            pb = self._to_px(context, base)
            direction = (px - pb) if pb is not None else Vector((0.0, 1.0))
            if direction.length < 4.0:  # no height yet, or looking straight down the arrow
                direction = Vector((0.0, 1.0 if self.cur_height >= 0 else -1.0))
            direction.normalize()
            side = Vector((-direction.y, direction.x))
            shaft = (px - pb).length if pb is not None else 0.0
            if abs(self.cur_height) > 1e-6 and shaft > 18.0:  # room for a head on the shaft
                head = [px, px - direction * 14 + side * 6, px - direction * 14 - side * 6]
                gpu.state.blend_set('ALPHA')
                sh = _shader('UNIFORM_COLOR')
                sh.bind()
                sh.uniform_float("color", COL_ARROW)
                batch_for_shader(sh, 'TRIS', {"pos": [(v.x, v.y) for v in head]}).draw(sh)
                gpu.state.blend_set('NONE')
            text = typed_label(context, self.typed) if self.typed else format_length(context, self.cur_height)
            if self.cur_symmetric:
                text = "± " + text
            if getattr(self, "crossing", False):
                text += "   edges cross!"
            if abs(self.cur_taper - 1.0) > 1e-6:
                text += f"   taper {round(self.cur_taper * 100)}%"
            font = 0
            blf.size(font, 16)
            w, h = blf.dimensions(font, text)
            label = px + direction * 22  # just past the arrowhead
            blf.color(font, 1, 1, 1, 1)
            blf.enable(font, blf.SHADOW)
            blf.shadow(font, 3, 0, 0, 0, 0.8)
            blf.position(font, label.x - w / 2, label.y - h / 2, 0)
            blf.draw(font, text)
            blf.disable(font, blf.SHADOW)
        except Exception as exc:
            print("Shape Draw text error:", exc)


class VIEW3D_OT_shape_draw_mode(bpy.types.Operator):
    """Choose what the Draw Shape tool draws next"""
    bl_idname = "view3d.shape_draw_mode"
    bl_label = "Draw Shape: Choose Shape"
    bl_options = {'INTERNAL'}

    mode: EnumProperty(items=SHAPE_ITEMS)

    @classmethod
    def description(cls, context, props):
        return SHAPES[props.mode][5] if props else cls.__doc__

    def execute(self, context):
        context.scene.shape_draw.mode = self.mode
        self.report({'INFO'}, f"Draw Shape: {SHAPES[self.mode][0]}")
        for area in context.screen.areas:
            area.tag_redraw()
        return {'FINISHED'}


class VIEW3D_OT_shape_draw_mirror(bpy.types.Operator):
    """Mirror outlines as they're drawn: left / right, then up / down, then off again (M)"""
    bl_idname = "view3d.shape_draw_mirror"
    bl_label = "Draw Shape: Mirror"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        s = context.scene.shape_draw
        s.mirror = {'OFF': 'X', 'X': 'Y', 'Y': 'OFF'}[s.mirror]
        self.report({'INFO'}, "Draw Shape: " + s.bl_rna.properties["mirror"].enum_items[s.mirror].name)
        for area in context.screen.areas:
            area.tag_redraw()
        return {'FINISHED'}


# Menu layout: (column title, modes)
SHAPE_MENU = (
    ("Basic", ('OUTLINE', 'RECT', 'ROUNDED', 'SLOT', 'CIRCLE', 'ELLIPSE', 'SEMICIRCLE', 'TEXT')),
    ("Angles", ('TRIANGLE', 'RIGHT_TRIANGLE', 'DIAMOND', 'PARALLELOGRAM', 'TRAPEZOID', 'POLYGON')),
    ("Profiles", ('L_SHAPE', 'T_SHAPE', 'CHANNEL', 'CROSS')),
    ("Fun", ('STAR', 'GEAR', 'FLOWER', 'HEART', 'ARROW', 'CHEVRON')),
)


class VIEW3D_MT_shape_draw_shapes(bpy.types.Menu):
    """Every shape the Draw Shape tool can draw"""
    bl_idname = "VIEW3D_MT_shape_draw_shapes"
    bl_label = "Shapes"

    def draw(self, context):
        row = self.layout.row()
        current = context.scene.shape_draw.mode
        for title, modes in SHAPE_MENU:
            col = row.column()
            col.label(text=title)
            for m in modes:
                name, icon = SHAPES[m][0], SHAPES[m][1]
                op = col.operator(VIEW3D_OT_shape_draw_mode.bl_idname, text=name, icon=icon,
                                  depress=(m == current))
                op.mode = m


_RUNNING = [False]  # a Shape Draw modal is drawing its own overlay


class _IdleHover:
    """What the tool shows before the first click: the drawing operator only starts on a
    click, so this borrows its picking and overlay code to show the same grid, face
    highlight and snap point while the mouse just moves over the viewport."""

    def __init__(self):
        self.clear()

    def clear(self):
        self.area = 0
        self.pts, self.plane, self.hover, self.hover_plane = [], None, None, None
        self.hover_face, self.locked_face, self.hover_target = None, None, None
        self.stage, self.mode, self.axis = 'DRAW', 'OUTLINE', None
        self.snap_kind = None


for _name in ("_settings", "_ray", "_pick_plane", "_face_coords", "_make_plane", "_to_local",
              "_to_world", "_to_px", "_mouse_local", "_geo_snap", "_hover_point", "_draw_grid",
              "_draw_face_highlight"):
    setattr(_IdleHover, _name, VIEW3D_OT_shape_draw.__dict__[_name])

_IDLE = _IdleHover()


class VIEW3D_OT_shape_draw_hover(bpy.types.Operator):
    """Track the mouse for the Draw Shape tool's preview before the first click"""
    bl_idname = "view3d.shape_draw_hover"
    bl_label = "Draw Shape: Hover"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        if _RUNNING[0] or context.region is None or context.region.type != 'WINDOW':
            return {'PASS_THROUGH'}
        _IDLE.mode = context.scene.shape_draw.mode
        _IDLE.area = context.area.as_pointer()
        try:
            _IDLE.hover, _IDLE.hover_plane = _IDLE._hover_point(context, event)
        except Exception as exc:  # never get in the way of the viewport
            print("Shape Draw hover error:", exc)
            _IDLE.clear()
        context.area.tag_redraw()
        return {'PASS_THROUGH'}


def _draw_idle():
    """Viewport overlay for the hover preview (only with the Draw Shape tool, before a click)."""
    context = bpy.context
    if _RUNNING[0] or context.area is None or context.area.as_pointer() != _IDLE.area:
        return
    if _IDLE.hover_plane is None or context.mode not in {'OBJECT', 'EDIT_MESH'}:
        return
    try:
        tool = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
    except Exception:
        tool = None
    if tool is None or tool.idname not in {ShapeDrawTool.bl_idname, ShapeDrawEditTool.bl_idname}:
        return
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    try:
        _IDLE._draw_grid(context)
        _IDLE._draw_face_highlight()
        if _IDLE.hover is not None:
            _draw_hover(_IDLE._to_world(_IDLE.hover, _IDLE.hover_plane), _IDLE.snap_kind)
    except Exception as exc:
        print("Shape Draw hover overlay error:", exc)
    finally:
        gpu.state.blend_set('NONE')
        gpu.state.depth_test_set('LESS_EQUAL')


_IDLE_HANDLE = [None]


EDIT_HINT = ("Drag: move point / handle   Click edge: add point   V / double-click: corner or curve   "
             "F: round corner (all with none under the mouse)   X: delete point   H: height   "
             "Ctrl: no snap   Enter: done   Esc: cancel")
HEIGHT_HINT = ("Move up / down: height   Type: exact height   B: both ways   Wheel / [ ]: taper   "
               "Click / Enter: back to the outline   Ctrl: no snap   Esc: cancel")
FILLET_HINT = ("Move: corner radius   Type: exact radius   Click / Enter: round it   Ctrl: no snap   "
               "RMB: leave it sharp   Esc: cancel")
PICK_PX = 10.0


class VIEW3D_OT_shape_draw_edit(bpy.types.Operator):
    """Reopen the outline a shape was drawn from: move points, reshape curves, change the height"""
    bl_idname = "view3d.shape_draw_edit"
    bl_label = "Edit Outline"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D' and context.mode == 'OBJECT'

    @staticmethod
    def _shape_under_mouse(context, event):
        """The Shape Draw object under the mouse (or the one a cut under it belongs to), if any."""
        if context.region is None or context.region.type != 'WINDOW' or event is None:
            return None
        mouse = (event.mouse_region_x, event.mouse_region_y)
        if not (0 <= mouse[0] < context.region.width and 0 <= mouse[1] < context.region.height):
            return None
        origin = view3d_utils.region_2d_to_origin_3d(context.region, context.region_data, mouse)
        direction = view3d_utils.region_2d_to_vector_3d(context.region, context.region_data, mouse)
        dg = context.evaluated_depsgraph_get()
        hit, _loc, _n, _i, ob, _m = context.scene.ray_cast(dg, origin, direction)
        return outline_owner(ob.original) if hit and ob is not None else None

    # -- coordinates: the object's own local plane z = base_z ----------------

    def _matrix(self):
        return self.ob.matrix_world

    def _to_world(self, xy):
        smap = getattr(self, "smap", None)
        if smap is not None:  # show the outline where it sits on the surface
            ax, ay = self.d["wrap_anchor"]
            sx, sy = self._scale_xy()
            return smap.place((xy[0] - ax) * sx, (xy[1] - ay) * sy, 0.0)
        return self._matrix() @ Vector((xy[0], xy[1], self.d["base_z"]))

    def _scale_xy(self):
        m3 = self._matrix().to_3x3()
        return (m3 @ Vector((1, 0, 0))).length or 1.0, (m3 @ Vector((0, 1, 0))).length or 1.0

    def _to_px(self, context, xy):
        return view3d_utils.location_3d_to_region_2d(context.region, context.region_data, self._to_world(xy))

    def _mouse_xy(self, context, event, snap=True):
        mouse = (event.mouse_region_x, event.mouse_region_y)
        origin = view3d_utils.region_2d_to_origin_3d(context.region, context.region_data, mouse)
        direction = view3d_utils.region_2d_to_vector_3d(context.region, context.region_data, mouse)
        inv = self._matrix().inverted_safe()
        smap = getattr(self, "smap", None)
        hit = smap.ray(origin, direction) if smap is not None else None
        if hit is not None:  # on the surface: exactly where it was clicked
            du, dv = smap.coords(hit)
            ax, ay = self.d["wrap_anchor"]
            sx, sy = self._scale_xy()
            xy = (ax + du / sx, ay + dv / sy)
        else:
            o = inv @ origin
            v = inv.to_3x3() @ direction
            if abs(v.z) < 1e-9:
                return None
            t = (self.d["base_z"] - o.z) / v.z
            xy = (o.x + v.x * t, o.y + v.y * t)
        st = context.scene.shape_draw
        if snap and st.use_snap and not event.ctrl and st.snap_step > 0:
            xy = (snap_value(xy[0], st.snap_step), snap_value(xy[1], st.snap_step))
        return xy

    # Every outline of the shape: the first, then its holes and extra pieces (0.4). The one
    # the mouse was last over is self.pts, which everything below edits.
    @property
    def pts(self):
        return self.outlines[self.ring_i]

    @pts.setter
    def pts(self, value):
        self.outlines[self.ring_i] = value

    # -- picking ------------------------------------------------------------

    def _pick(self, context, event):
        """What's under the mouse, on any outline (that one becomes self.pts):
        ('POINT', i) / ('IN' or 'OUT', i) handle / ('EDGE', i, t) / None."""
        m = Vector((event.mouse_region_x, event.mouse_region_y))
        best, best_d, best_r = None, PICK_PX, self.ring_i
        for r, ring in enumerate(self.outlines):
            for i, q in enumerate(ring):
                for kind, key in (('IN', "h_in"), ('OUT', "h_out")):
                    if not _same(q[key], q["co"]):
                        px = self._to_px(context, q[key])
                        if px is not None and (px - m).length < best_d:
                            best, best_d, best_r = (kind, i), (px - m).length, r
        for r, ring in enumerate(self.outlines):
            for i, q in enumerate(ring):  # points win over handles sitting on top of them
                px = self._to_px(context, q["co"])
                if px is not None and (px - m).length < max(best_d, PICK_PX * 0.8):
                    best, best_d, best_r = ('POINT', i), (px - m).length, r
        if best is None:
            best_d = PICK_PX * 0.8
            for r, ring in enumerate(self.outlines):
                n = len(ring)
                for i in range(n):
                    a, b = ring[i], ring[(i + 1) % n]
                    prev = None
                    for k in range(25):
                        t = k / 24
                        xy = _lerp(a["co"], b["co"], t) if segment_is_straight(a, b) else \
                            cubic(a["co"], a["h_out"], b["h_in"], b["co"], t)
                        px = self._to_px(context, xy)
                        if px is None:
                            prev = None
                            continue
                        if prev is not None:
                            seg = px - prev[0]
                            ln = seg.length_squared
                            u = 0.0 if ln < 1e-9 else max(0.0, min(1.0, (m - prev[0]).dot(seg) / ln))
                            dist = (prev[0] + seg * u - m).length
                            if dist < best_d:
                                best, best_d, best_r = ('EDGE', i, prev[1] + (t - prev[1]) * u), dist, r
                        prev = (px, t)
        if best is not None:
            self.ring_i = best_r
        return best

    # -- editing ------------------------------------------------------------

    def _sync(self):
        self.d["points"] = [dict(q) for q in self.outlines[0]]
        self.d["holes"] = [[dict(q) for q in ring] for ring in self.outlines[1:]]

    def _rebuild(self):
        self._sync()
        old = rebuild_from_outline(self.ob, self.d, wrap=getattr(self, "wrapper", None),
                                   smap=getattr(self, "smap", None))
        if old is not None and old is not self.original_data and old.users == 0:
            if isinstance(old, bpy.types.Mesh):
                bpy.data.meshes.remove(old)
            else:
                bpy.data.curves.remove(old)

    def _set_height(self, h):
        if self.d["cut"]:
            h = -abs(h)
        old_h = self.d["height"]
        self.d["height"] = h
        if self.d["output"] == 'CURVE' and not self.d["symmetric"]:
            # The curve sits around its middle: move the object so the base stays put.
            self.ob.matrix_basis = self.ob.matrix_basis @ Matrix.Translation((0, 0, (h - old_h) * 0.5))
            self.d["base_z"] = -h * 0.5

    def _set_symmetric(self, on):
        if self.d["cut"] or on == self.d["symmetric"]:
            return
        self.d["symmetric"] = on
        if self.d["output"] == 'CURVE':  # the curve's middle moves onto / off the drawing
            h = self.d["height"]
            self.ob.matrix_basis = self.ob.matrix_basis @ Matrix.Translation((0, 0, -h * 0.5 if on else h * 0.5))
            self.d["base_z"] = 0.0 if on else -h * 0.5

    def _fillet_targets(self):
        """Corners F rounds, a set per outline: the one under the mouse, or every sharp one."""
        out = []
        for ring in self.outlines:
            n = len(ring)
            out.append({i for i in range(n) if can_fillet(ring[i - 1], ring[i], ring[(i + 1) % n])})
        if self.hover is not None and self.hover[0] == 'POINT':
            return [ok & {self.hover[1]} if r == self.ring_i else set() for r, ok in enumerate(out)]
        return out

    def _update_fillet(self, context, event):
        if self.typed:
            r = parse_length(context, self.typed)
            if r is None:
                return
        else:
            xy = self._mouse_xy(context, event, snap=False)
            if xy is None:
                return
            r = math.dist(xy, self.fillet_from)
            st = context.scene.shape_draw
            if st.use_snap and not event.ctrl and st.snap_step > 0:
                r = snap_value(r, st.snap_step)
        self.fillet_r = max(0.0, r)
        self.outlines = [fillet_points(base, self.fillet_r, only=idx) if idx else [dict(q) for q in base]
                         for base, idx in zip(self.fillet_base, self.fillet_idx, strict=True)]

    def _toggle_smooth(self, i):
        n = len(self.pts)
        q = self.pts[i]
        self.pts[i] = corner_point(q) if q["smooth"] else smooth_point(self.pts[i - 1], q, self.pts[(i + 1) % n])

    def _delete(self, i):
        trial = self.pts[:i] + self.pts[i + 1:]
        if outline_ok(trial):
            self.pts = trial
            return True
        if len(self.outlines) > 1:  # a hole or extra piece deleted down to nothing: it goes
            del self.outlines[self.ring_i]
            self.d["repeat"] = repeat_after_delete(self.d.get("repeat"), self.ring_i)
            self.ring_i = 0
            return True
        self.report({'WARNING'}, "A shape needs at least 3 points")
        return False

    def _insert(self, i, t):
        n = len(self.pts)
        j = (i + 1) % n
        a2, mid, b2 = split_segment(self.pts[i], self.pts[j], t)
        self.pts[i], self.pts[j] = a2, b2
        self.pts.insert(i + 1, mid)
        return i + 1

    # -- modal --------------------------------------------------------------

    def invoke(self, context, event):
        # The shape under the mouse first: with the Draw Shape tool active a click draws
        # instead of selecting, so "the selected shape" is often just the last one drawn.
        self.ob = self._shape_under_mouse(context, event) or outline_owner(context.active_object)
        _IDLE.clear()
        self.d = load_outline(self.ob)
        if self.d is None or not outline_ok(self.d["points"]):
            self.report({'WARNING'}, "No shape to edit here: point at a shape drawn with Shape Draw 0.2+, "
                                     "or select one")
            return {'CANCELLED'}
        made = int(self.ob[OUTLINE_KEY].get("verts", 0))
        if made and self.ob.type == 'MESH' and len(self.ob.data.vertices) != made:
            self.report({'WARNING'}, f"{self.ob.name}'s mesh has been changed since it was drawn (in Edit Mode, or by "
                                     "a join), and editing its outline would undo that")
            return {'CANCELLED'}
        if context.view_layer.objects.get(self.ob.name) is not None and not self.ob.hide_get():
            for o in context.selected_objects:
                o.select_set(False)
            self.ob.select_set(True)
            context.view_layer.objects.active = self.ob
        self.outlines = [[dict(q) for q in self.d["points"]]] + [[dict(q) for q in h] for h in self.d["holes"]]
        self.ring_i = 0
        wrap_target = bpy.data.objects.get(self.d["wrap_target"]) if self.d["wrap_target"] else None
        if self.d["wrap_target"] and wrap_target is None:
            self.report({'WARNING'}, f"\"{self.d['wrap_target']}\", which this shape was wrapped onto, isn't "
                                     "here any more (renamed or deleted), so an edit will lay it flat")
        self.wrapper = make_wrap(wrap_target, ignore=self.ob) if wrap_target is not None else None
        self.smap = map_for(self.wrapper, self.ob.matrix_world, self.d["wrap_anchor"], self.d["lift"],
                            self.d["wrap_method"])
        if self.smap is None:
            self.wrapper = None
        self.original = {k: (list(v) if isinstance(v, list) else v) for k, v in self.d.items()}
        self.original["points"] = [dict(q) for q in self.d["points"]]
        self.original["holes"] = [[dict(q) for q in h] for h in self.d["holes"]]
        self.original_data = self.ob.data
        self.original_data.use_fake_user = True  # keep it alive in case of Esc
        self.original_basis = self.ob.matrix_basis.copy()
        self.was_hidden = self.ob.hide_get()
        self.ob.hide_set(False)
        self.stage = 'EDIT'
        self.hover = None
        self.drag = None          # (kind, index, start mouse xy, start point copy)
        self.typed = ""
        self.h_start = 0.0
        self.h_mouse = 0.0
        self._h3d = bpy.types.SpaceView3D.draw_handler_add(self._draw_3d, (context,), 'WINDOW', 'POST_VIEW')
        self._h2d = bpy.types.SpaceView3D.draw_handler_add(self._draw_2d, (context,), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        _RUNNING[0] = True
        context.workspace.status_text_set(EDIT_HINT)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def _check_cut_solvers(self, context):
        """A Manifold cut stops cutting, without a word, if the object it's in has been opened
        up since. Put any such cut back on Exact. And Exact has to know if the shape now goes
        through itself, or doesn't any more."""
        folded = None
        for ob in context.scene.objects:
            for mod in getattr(ob, "modifiers", []):
                if mod.type != 'BOOLEAN' or mod.object is not self.ob:
                    continue
                if folded is None:
                    wrapped = self.ob.get(OUTLINE_KEY, {}).get("wrap_target")
                    folded = bool(wrapped) and folds(self.ob.data)
                if mod.use_self != folded:
                    mod.use_self = folded
                if mod.solver == 'MANIFOLD':
                    mod.show_viewport = False
                    try:
                        closed = is_closed(ob, context.evaluated_depsgraph_get())
                    finally:
                        mod.show_viewport = True
                    if not closed:
                        mod.solver = 'EXACT'

    def _end(self, context, keep):
        _RUNNING[0] = False
        bpy.types.SpaceView3D.draw_handler_remove(self._h3d, 'WINDOW')
        bpy.types.SpaceView3D.draw_handler_remove(self._h2d, 'WINDOW')
        context.workspace.status_text_set(None)
        context.area.header_text_set(None)
        self.original_data.use_fake_user = False
        if keep:
            self._sync()
            store_outline(self.ob, self.d["points"], self.d["height"], self.d["output"], self.d["resolution"],
                          self.d["free_only"], self.d["bevel"], self.d["bevel_segments"],
                          self.d["base_z"], self.d["cut"], self.d["taper"], self.d["symmetric"],
                          **outline_extra(self.d))
            if self.d["cut"] or self.d["free_cut"]:
                self._check_cut_solvers(context)
            if self.ob.data is not self.original_data and self.original_data.users == 0:
                if isinstance(self.original_data, bpy.types.Mesh):
                    bpy.data.meshes.remove(self.original_data)
                else:
                    bpy.data.curves.remove(self.original_data)
        else:
            current = self.ob.data
            self.ob.data = self.original_data
            self.ob.matrix_basis = self.original_basis
            if current is not self.original_data and current.users == 0:
                if isinstance(current, bpy.types.Mesh):
                    bpy.data.meshes.remove(current)
                else:
                    bpy.data.curves.remove(current)
        if self.was_hidden:
            self.ob.hide_set(True)
        context.area.tag_redraw()
        return {'FINISHED'} if keep else {'CANCELLED'}

    def modal(self, context, event):
        try:
            return self._modal(context, event)
        except Exception:
            self._end(context, keep=False)
            raise

    def _height_px_scale(self, context):
        """World units per pixel of vertical mouse travel, at the shape."""
        c = bounds_center([q["co"] for ring in self.outlines for q in ring])
        w = self._to_world(c)
        p0 = view3d_utils.region_2d_to_location_3d(context.region, context.region_data, (0, 0), w)
        p1 = view3d_utils.region_2d_to_location_3d(context.region, context.region_data, (0, 1), w)
        scale = self._matrix().to_scale().z or 1.0
        return (p1 - p0).length / abs(scale)

    def _modal(self, context, event):
        context.area.tag_redraw()
        t, v = event.type, event.value
        which, step = option_key(event)
        if which and self.stage == 'HEIGHT' and t not in {'MINUS', 'NUMPAD_MINUS', 'EQUAL', 'NUMPAD_PLUS'}:
            if self.d["output"] == 'MESH':
                self.d["taper"] = max(0.0, round(self.d["taper"] + 0.1 * step, 3))
                self._rebuild()
            else:
                self.report({'INFO'}, "Taper works on mesh shapes")
            return {'RUNNING_MODAL'}
        if t in NAV_EVENTS:
            return {'PASS_THROUGH'}
        if t == 'ESC' and v == 'PRESS':
            return self._end(context, keep=False)

        if self.stage == 'FILLET':
            if t == 'MOUSEMOVE' or t in {'LEFT_CTRL', 'RIGHT_CTRL'}:
                if not self.typed:
                    self._update_fillet(context, event)
            elif v == 'PRESS' and t in NUM_KEYS:
                if not (NUM_KEYS[t] == '.' and '.' in self.typed):
                    self.typed += NUM_KEYS[t]
                    self._update_fillet(context, event)
            elif v == 'PRESS' and t == 'BACK_SPACE':
                self.typed = self.typed[:-1]
                self._update_fillet(context, event)
            elif v == 'PRESS' and t in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE', 'RIGHTMOUSE'}:
                if t == 'RIGHTMOUSE':
                    self.outlines = [[dict(q) for q in base] for base in self.fillet_base]
                self.stage = 'EDIT'
                self.typed = ""
                self.hover = None
                self._rebuild()
                context.area.header_text_set(None)
                context.workspace.status_text_set(EDIT_HINT)
                return {'RUNNING_MODAL'}
            shown = typed_label(context, self.typed)[:-1] if self.typed else format_length(context, self.fillet_r)
            many = sum(len(idx) for idx in self.fillet_idx)
            context.area.header_text_set(f"Corner radius: {shown}" + (f"   ({many} corners)" if many > 1 else ""))
            return {'RUNNING_MODAL'}

        if self.stage == 'HEIGHT':
            if v == 'PRESS' and t == 'B':
                if self.d["cut"]:
                    self.report({'INFO'}, "A cut always goes one way, into the surface")
                else:
                    self._set_symmetric(not self.d["symmetric"])
                    self._rebuild()
                return {'RUNNING_MODAL'}
            st = context.scene.shape_draw
            if t == 'MOUSEMOVE' or t in {'LEFT_CTRL', 'RIGHT_CTRL'}:
                if not self.typed:
                    h = self.h_start + (event.mouse_region_y - self.h_mouse) * self._height_px_scale(context) \
                        * (-1 if self.h_start < 0 else 1)
                    if st.use_snap and not event.ctrl and st.snap_step > 0:
                        h = snap_value(h, st.snap_step)
                    self._set_height(h)
            elif v == 'PRESS' and t in NUM_KEYS:
                self.typed += NUM_KEYS[t]
            elif v == 'PRESS' and t == 'BACK_SPACE':
                self.typed = self.typed[:-1]
            elif v == 'PRESS' and t in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'}:
                self.stage = 'EDIT'
                self._rebuild()
                context.area.header_text_set(None)
                context.workspace.status_text_set(EDIT_HINT)
                return {'RUNNING_MODAL'}
            elif t == 'RIGHTMOUSE' and v == 'PRESS':
                self._set_height(self.h_start)
                self.typed = ""
                self.stage = 'EDIT'
                self._rebuild()
                context.area.header_text_set(None)
                context.workspace.status_text_set(EDIT_HINT)
                return {'RUNNING_MODAL'}
            if self.typed:
                h = parse_length(context, self.typed)
                if h is not None:
                    self._set_height(h if self.h_start >= 0 else -h)
            shown = typed_label(context, self.typed)[:-1] if self.typed else \
                format_length(context, abs(self.d["height"]))
            context.area.header_text_set(f"Height: {shown}")
            if t != 'MOUSEMOVE':
                self._rebuild()
            return {'RUNNING_MODAL'}

        # EDIT stage
        if t == 'MOUSEMOVE':
            if self.drag is not None:
                kind, i, start, orig = self.drag
                xy = self._mouse_xy(context, event, snap=(kind == 'POINT'))
                if xy is not None:
                    q = dict(orig)
                    if kind == 'POINT':
                        dx, dy = xy[0] - orig["co"][0], xy[1] - orig["co"][1]
                        q["co"] = xy
                        q["h_in"] = (orig["h_in"][0] + dx, orig["h_in"][1] + dy)
                        q["h_out"] = (orig["h_out"][0] + dx, orig["h_out"][1] + dy)
                    else:
                        mine, other = ("h_in", "h_out") if kind == 'IN' else ("h_out", "h_in")
                        q[mine] = xy
                        if q["smooth"] and not event.alt:  # the curve stays smooth through the point
                            co = q["co"]
                            q[other] = (2 * co[0] - xy[0], 2 * co[1] - xy[1])
                        else:
                            q["smooth"] = False
                    self.pts[i] = q
            else:
                self.hover = self._pick(context, event)
        elif t == 'LEFTMOUSE' and v == 'PRESS':
            pick = self._pick(context, event)
            if pick is None:
                return {'RUNNING_MODAL'}
            if pick[0] == 'EDGE':
                i = self._insert(pick[1], pick[2])
                pick = ('POINT', i)
            self.drag = (pick[0], pick[1], None, dict(self.pts[pick[1]]))
        elif t == 'LEFTMOUSE' and v == 'DOUBLE_CLICK':
            pick = self._pick(context, event)
            if pick is not None and pick[0] == 'POINT':
                self._toggle_smooth(pick[1])
                self._rebuild()
        elif t == 'LEFTMOUSE' and v == 'RELEASE':
            if self.drag is not None:
                self.drag = None
                self._rebuild()
                self.hover = self._pick(context, event)
        elif v == 'PRESS' and t == 'V':
            if self.hover is not None and self.hover[0] == 'POINT':
                self._toggle_smooth(self.hover[1])
                self._rebuild()
        elif v == 'PRESS' and t in {'X', 'DEL'}:
            if self.hover is not None and self.hover[0] == 'POINT' and self._delete(self.hover[1]):
                self.hover = None
                self._rebuild()
        elif v == 'PRESS' and t == 'F':
            idx = self._fillet_targets()
            if not any(idx):
                self.report({'WARNING'}, "Rounding works on sharp corners between two straight edges")
                return {'RUNNING_MODAL'}
            self.fillet_base = [[dict(q) for q in ring] for ring in self.outlines]
            self.fillet_idx = idx
            self.fillet_from = self._mouse_xy(context, event, snap=False) or (0.0, 0.0)
            self.fillet_r = 0.0
            self.typed = ""
            self.stage = 'FILLET'
            context.workspace.status_text_set(FILLET_HINT)
        elif v == 'PRESS' and t == 'H':
            self.stage = 'HEIGHT'
            self.h_start = self.d["height"]
            self.h_mouse = event.mouse_region_y
            self.typed = ""
            context.workspace.status_text_set(HEIGHT_HINT)
        elif v == 'PRESS' and t in {'RET', 'NUMPAD_ENTER', 'SPACE'}:
            self._rebuild()
            return self._end(context, keep=True)
        elif t == 'RIGHTMOUSE' and v == 'PRESS':
            return self._end(context, keep=False)
        return {'RUNNING_MODAL'}

    # -- drawing --------------------------------------------------------------

    def _draw_3d(self, context):
        try:
            gpu.state.blend_set('ALPHA')
            gpu.state.depth_test_set('NONE')
            n = len(self.pts)
            loop, hl, hp, cos = [], [], [], []
            for outline in self.outlines:
                ring = [self._to_world(q[0]) for q in sample_outline(outline, 16, closed=True)]
                for i in range(len(ring)):
                    loop += [ring[i], ring[(i + 1) % len(ring)]]
                for q in outline:
                    for h in (q["h_in"], q["h_out"]):
                        if not _same(h, q["co"]):
                            hl += [self._to_world(h), self._to_world(q["co"])]
                            hp.append(self._to_world(h))
                    cos.append(self._to_world(q["co"]))
            _draw_lines(loop, COL_LINE, 2.5)
            _draw_lines(hl, COL_HANDLE, 1.5)
            _draw_points(hp, COL_HANDLE, 7.0)
            _draw_points(cos, COL_POINT, 9.0)
            hv = self.hover if self.drag is None else (self.drag[0], self.drag[1])
            if hv is not None and self.stage == 'EDIT':
                if hv[0] == 'POINT' and hv[1] < n:
                    _draw_points([self._to_world(self.pts[hv[1]]["co"])], COL_FIRST, 13.0)
                elif hv[0] in {'IN', 'OUT'} and hv[1] < n:
                    key = "h_in" if hv[0] == 'IN' else "h_out"
                    _draw_points([self._to_world(self.pts[hv[1]][key])], COL_FIRST, 11.0)
                elif hv[0] == 'EDGE':
                    a, b = self.pts[hv[1]], self.pts[(hv[1] + 1) % n]
                    _, mid, _ = split_segment(a, b, hv[2])
                    _draw_points([self._to_world(mid["co"])], COL_LINE, 9.0)
        except Exception as exc:
            print("Shape Draw edit overlay error:", exc)
        finally:
            gpu.state.blend_set('NONE')
            gpu.state.depth_test_set('LESS_EQUAL')

    def _draw_2d(self, context):
        try:
            font = 0
            blf.enable(font, blf.SHADOW)
            blf.shadow(font, 3, 0, 0, 0, 0.9)
            edges = [(ring[i], ring[(i + 1) % len(ring)]) for ring in self.outlines for i in range(len(ring))]
            if self.stage == 'EDIT':
                for a, b in edges:
                    length = segment_length(a, b)
                    if length < 1e-6:
                        continue
                    px = self._to_px(context, segment_midpoint(a, b))
                    if px is None:
                        continue
                    text = format_length(context, length)
                    blf.size(font, 12)
                    w, _h = blf.dimensions(font, text)
                    blf.color(font, 1.0, 0.85, 0.6, 0.9)
                    blf.position(font, px.x - w / 2, px.y + 6, 0)
                    blf.draw(font, text)
            elif self.stage == 'FILLET':
                m = self.fillet_from
                px = self._to_px(context, m)
                if px is not None:
                    text = "r " + (typed_label(context, self.typed) if self.typed else
                                   format_length(context, self.fillet_r))
                    blf.size(font, 16)
                    w, _h = blf.dimensions(font, text)
                    blf.color(font, 1, 1, 1, 1)
                    blf.position(font, px.x - w / 2, px.y + 14, 0)
                    blf.draw(font, text)
            else:
                c = bounds_center([q["co"] for ring in self.outlines for q in ring])
                px = self._to_px(context, c)
                if px is not None:
                    text = typed_label(context, self.typed) if self.typed else \
                        format_length(context, abs(self.d["height"]))
                    if self.d["symmetric"]:
                        text = "± " + text
                    if abs(self.d["taper"] - 1.0) > 1e-6:
                        text += f"   taper {round(self.d['taper'] * 100)}%"
                    blf.size(font, 16)
                    w, _h = blf.dimensions(font, text)
                    blf.color(font, 1, 1, 1, 1)
                    blf.position(font, px.x - w / 2, px.y + 14, 0)
                    blf.draw(font, text)
            blf.disable(font, blf.SHADOW)
        except Exception as exc:
            print("Shape Draw edit text error:", exc)


# ---------------------------------------------------------------------------
# Toolbar tool and menu
# ---------------------------------------------------------------------------

def tool_settings(context, layout, tool):
    """The tool's settings, in the header (Object Mode or Edit Mode)."""
    editing = context.mode == 'EDIT_MESH'
    s = context.scene.shape_draw
    layout.prop(s, "mode", text="")
    if s.mode == 'TEXT':
        layout.prop(s, "text", text="")
        layout.template_ID(s, "font", open="font.open")
    _n, _i, _f, count, amount, _t = SHAPES[s.mode]
    if count or amount:
        row = layout.row(align=True)
        if count:
            row.prop(s, count)
        if amount:
            row.prop(s, amount)
    row = layout.row(align=True)
    row.prop(s, "use_snap", text="", icon='SNAP_ON' if s.use_snap else 'SNAP_OFF')
    sub = row.row(align=True)
    sub.active = s.use_snap
    sub.prop(s, "snap_step", text="Step")
    layout.prop(s, "snap_geometry", text="", icon='SNAP_VERTEX')
    layout.prop(s, "axis_lock")
    layout.prop(s, "mirror", text="", icon='MOD_MIRROR')
    layout.prop(s, "draw_on")
    props = tool.operator_properties("view3d.shape_draw")
    if editing:
        layout.prop(props, "edit_attach", text="Mesh")
    else:
        layout.prop(props, "attach", text="Attach")
    row = layout.row()
    row.active = s.draw_on == 'SURFACE'  # nothing to match or wrap round anywhere else
    row.prop(props, "use_surface_material", text="", icon='MATERIAL')
    row = layout.row(align=True)
    row.active = s.draw_on == 'SURFACE'
    row.prop(props, "wrap", text="", icon='MOD_SHRINKWRAP')
    sub = row.row(align=True)
    sub.active = props.wrap
    sub.prop(props, "wrap_method", text="")
    layout.prop(props, "fillet")
    row = layout.row(align=True)
    row.prop(props, "use_wall", text="", icon='MOD_SOLIDIFY')
    sub = row.row(align=True)
    sub.active = props.use_wall
    sub.prop(props, "wall")
    sub.prop(props, "floor")
    if not editing:
        layout.prop(props, "output", text="")
    layout.prop(props, "bevel")
    if not editing:
        row = layout.row()
        row.enabled = outline_owner(context.active_object) is not None
        row.operator(VIEW3D_OT_shape_draw_edit.bl_idname, text="Edit Outline (E)", icon='CURVE_BEZCURVE')


def tool_icon():
    """The toolbar icon's path without its .dat, as Blender wants it (Blender's own pen if it's missing)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tool_icon")
    return path if os.path.isfile(path + ".dat") else "ops.curve.pen"


class ShapeDrawTool(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "shape_draw.tool"
    bl_label = "Draw Shape"
    bl_description = ("Click out an outline (drag for curves), or drag a rectangle or circle, "
                      "then pull it up into a solid")
    bl_icon = tool_icon()
    bl_widget = None
    bl_keymap = (
        # "any": a first click with Ctrl (free placement) or Shift (square) held must still start
        ("view3d.shape_draw", {"type": 'LEFTMOUSE', "value": 'PRESS', "any": True}, None),
        ("view3d.shape_draw_edit", {"type": 'E', "value": 'PRESS'}, None),
        # Choose the shape before the first click too (while drawing, the tool handles these itself)
        ("view3d.shape_draw_mode", {"type": 'P', "value": 'PRESS'}, {"properties": [("mode", 'OUTLINE')]}),
        ("view3d.shape_draw_mode", {"type": 'R', "value": 'PRESS'}, {"properties": [("mode", 'RECT')]}),
        ("view3d.shape_draw_mode", {"type": 'C', "value": 'PRESS'}, {"properties": [("mode", 'CIRCLE')]}),
        ("wm.call_menu", {"type": 'Q', "value": 'PRESS'}, {"properties": [("name", "VIEW3D_MT_shape_draw_shapes")]}),
        ("view3d.shape_draw_mirror", {"type": 'M', "value": 'PRESS'}, None),
        # The grid / face highlight / snap dot before the first click (passes the event on)
        ("view3d.shape_draw_hover", {"type": 'MOUSEMOVE', "value": 'ANY', "any": True}, None),
    )

    def draw_settings(context, layout, tool):
        tool_settings(context, layout, tool)


class ShapeDrawEditTool(bpy.types.WorkSpaceTool):
    """The same tool in Edit Mode. Only Q changes the shape before the first click here: E, R, P, C
    and M are extrude, rotate, separate and so on, for the faces it leaves selected."""
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'EDIT_MESH'
    bl_idname = "shape_draw.edit_tool"
    bl_label = "Draw Shape"
    bl_description = ("Draw a shape on the mesh, then pull it out to join it on or push it in to cut")
    bl_icon = ShapeDrawTool.bl_icon
    bl_widget = None
    bl_keymap = tuple(k for k in ShapeDrawTool.bl_keymap if k[1]["type"] in {'LEFTMOUSE', 'Q', 'MOUSEMOVE'})

    def draw_settings(context, layout, tool):
        tool_settings(context, layout, tool)


def started(layout):
    """Where to put a menu item that starts something with the mouse: some of Blender's menus would run
    it there and then instead (in a layout of its own, or the items after it would change too)."""
    col = layout.column()
    col.operator_context = 'INVOKE_REGION_WIN'
    return col


def menu_add(self, context):
    started(self.layout).operator(VIEW3D_OT_shape_draw.bl_idname, text="Draw Shape", icon='CURVE_BEZCURVE')


def menu_add_edit(self, context):
    if context.mode == 'EDIT_MESH':  # (Object Mode's Add > Mesh is the same menu, and it's one level up there)
        self.layout.separator()
        menu_add(self, context)


def menu_edit(self, context):
    if outline_owner(context.active_object) is not None:
        self.layout.separator()
        started(self.layout).operator(VIEW3D_OT_shape_draw_edit.bl_idname, icon='CURVE_BEZCURVE')


_classes = (ShapeDrawSettings, ShapeDrawPoint, ShapeDrawRing, VIEW3D_OT_shape_draw, VIEW3D_OT_shape_draw_edit,
            VIEW3D_OT_shape_draw_mode, VIEW3D_OT_shape_draw_mirror, VIEW3D_OT_shape_draw_hover,
            VIEW3D_MT_shape_draw_shapes)


def register():
    for c in _classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.shape_draw = PointerProperty(type=ShapeDrawSettings)
    bpy.types.VIEW3D_MT_add.append(menu_add)
    bpy.types.VIEW3D_MT_mesh_add.append(menu_add_edit)
    bpy.types.VIEW3D_MT_object.append(menu_edit)
    bpy.types.VIEW3D_MT_object_context_menu.append(menu_edit)
    bpy.utils.register_tool(ShapeDrawTool, after={"builtin.measure"}, separator=True)
    bpy.utils.register_tool(ShapeDrawEditTool, after={"builtin.measure"}, separator=True)
    _IDLE_HANDLE[0] = bpy.types.SpaceView3D.draw_handler_add(_draw_idle, (), 'WINDOW', 'POST_VIEW')
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)
    if _on_change not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_change)


def _on_load(*_args):
    clear_caches()
    for scene in bpy.data.scenes:
        s = scene.shape_draw
        if not s.on_surface:
            s.on_surface, s.draw_on = True, 'GROUND'


_on_load._bpy_persistent = True  # what bpy.app.handlers.persistent does: survive loading files
_on_change._bpy_persistent = True


def unregister():
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    if _on_change in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_change)
    clear_caches()
    if _IDLE_HANDLE[0] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_IDLE_HANDLE[0], 'WINDOW')
        _IDLE_HANDLE[0] = None
    _IDLE.clear()
    _RUNNING[0] = False
    bpy.utils.unregister_tool(ShapeDrawEditTool)
    bpy.utils.unregister_tool(ShapeDrawTool)
    bpy.types.VIEW3D_MT_mesh_add.remove(menu_add_edit)
    bpy.types.VIEW3D_MT_add.remove(menu_add)
    bpy.types.VIEW3D_MT_object.remove(menu_edit)
    bpy.types.VIEW3D_MT_object_context_menu.remove(menu_edit)
    del bpy.types.Scene.shape_draw
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()
