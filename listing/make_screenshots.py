"""Store screenshots: opens its own Blender window, stages each shot, saves it, quits.

    blender --factory-startup --window-geometry 0 0 1920 1080 --python listing/make_screenshots.py

Writes:
  listing/screenshots/0N-*.png      2:1, 1920 x 960 (Superhive gallery)
  listing/previews_16x9/0N-*.png    16:9, 1920 x 1080 (extensions.blender.org previews)
  listing/featured.png              16:9, 1920 x 1080 (extensions.blender.org)
  listing/featured.jpg              2:1 (Superhive)
Only the add-on's own overlay is drawn: there is no Blender logo in any shot.
Your own Blender session and files aren't touched.
"""
import math
import os
import sys
from types import SimpleNamespace as NS

import bpy
import numpy as np
from mathutils import Euler, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import shape_draw as sd  # noqa: E402

sd.register()
SHOTS = os.path.join(HERE, "screenshots")
PREVIEWS = os.path.join(HERE, "previews_16x9")
os.makedirs(SHOTS, exist_ok=True)
os.makedirs(PREVIEWS, exist_ok=True)

GROUND = (Vector((0, 0, 0)), Vector((0, 0, 1)), Vector((1, 0, 0)))
K = 0.5523  # cubic handle length for a quarter circle


def corner(x, y):
    return {"co": (x, y), "h_in": (x, y), "h_out": (x, y), "smooth": False}


def smooth(x, y, hin, hout):
    return {"co": (x, y), "h_in": hin, "h_out": hout, "smooth": True}


def circle(cx, cy, r):
    k = K * r
    return [smooth(cx + r, cy, (cx + r, cy - k), (cx + r, cy + k)),
            smooth(cx, cy + r, (cx + k, cy + r), (cx - k, cy + r)),
            smooth(cx - r, cy, (cx - r, cy + k), (cx - r, cy - k)),
            smooth(cx, cy - r, (cx - k, cy - r), (cx + k, cy - r))]


# Plan view of an arch: square front, round back.
ARCH = [corner(0, 0), corner(3, 0), corner(3, 1.5),
        smooth(1.5, 3, (1.5 + 1.5 * K, 3), (1.5 - 1.5 * K, 3)),
        corner(0, 1.5)]


# -- helpers ---------------------------------------------------------------

def ui():
    win = bpy.context.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    return win, area, region


def clear_scene():
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for me in list(bpy.data.meshes):
        bpy.data.meshes.remove(me)


def build(points, height, origin=(0, 0, 0), normal=(0, 0, 1), xaxis=(1, 0, 0), bevel=0.0,
          free_only=True, attach='OFF', target='', taper=1.0, symmetric=False, wrap=True, fillet=0.0,
          rings=(), wall=0.0, floor=0.0, repeat=None, free_plane=False, resolution=24):
    """Run the operator's execute() as the redo panel would. `rings`: holes and other pieces.
    `repeat`: the repeat_... settings, without the prefix, and mode (ROUND or ROW).
    `free_plane`: drawn on a plane of its own, not on a surface."""
    rep = {"mode": 'OFF', "count": 1, "offset": (1.0, 0.0), "rows": 1, "row_spacing": 1.0, "stagger": False,
           "centre": (0.0, 0.0), "angle": math.tau, "from": 0, "to": 1 + len(rings), **(repeat or {})}
    f = NS(points=[NS(**p) for p in points], rings=[NS(points=[NS(**p) for p in r]) for r in rings],
           wrap_method='WALK', use_surface_material=False, surface_material='',
           is_text=False, text="", text_font="", text_box=(0.0, 0.0, 0.0, 0.0),
           plane_origin=origin, plane_normal=normal,
           plane_xaxis=xaxis, height=height, output='MESH', bevel=bevel, bevel_segments=3,
           bevel_free_only=free_only, resolution=resolution, attach=attach, target=target,
           taper=taper, symmetric=symmetric, wrap=wrap, wrap_detail=40, fillet=fillet, fillet_segments=5,
           use_wall=wall > 0, wall=wall, floor=floor, repeat=rep.pop("mode"),
           free_plane=free_plane, edit_attach='AUTO',
           **{f"repeat_{k}": v for k, v in rep.items()},
           report=lambda lvl, msg: print("REPORT", lvl, msg))
    f._repeat = lambda n: sd.VIEW3D_OT_shape_draw._repeat(f, n)
    f._into_mesh = lambda *a: sd.VIEW3D_OT_shape_draw._into_mesh(f, *a)  # (in Edit Mode)
    win, area, region = ui()
    with bpy.context.temp_override(window=win, area=area, region=region):
        sd.VIEW3D_OT_shape_draw.execute(f, bpy.context)
    return bpy.context.view_layer.objects.active


def box(name, size, loc):
    me = bpy.data.meshes.new(name)
    import bmesh
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=size, verts=bm.verts)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    ob.location = loc
    bpy.context.collection.objects.link(ob)
    return ob


def view(loc, dist, rot):
    _win, area, _region = ui()
    r3 = area.spaces.active.region_3d
    r3.view_perspective = 'PERSP'
    r3.view_location = loc
    r3.view_distance = dist
    r3.view_rotation = Euler(rot).to_quaternion()


class Overlay:
    """The operator's own drawing code on a stand-in for the running modal."""

    def __init__(self):
        cls = sd.VIEW3D_OT_shape_draw
        Fake = type("Fake", (), {k: v for k, v in cls.__dict__.items()
                                  if callable(v) or isinstance(v, (staticmethod, classmethod))})
        self.op = Fake()
        self.handles = []

    def show(self, **state):
        self.hide()
        s = self.op
        defaults = dict(pts=[], plane=None, hover=None, hover_plane=None, hover_face=None,
                        locked_face=None, hover_target=None, locked_target="", stage='DRAW',
                        lmb_down=False, press_px=None, typed="", len_typed="", cur_height=0.0,
                        anchor_xy=(0, 0), height_zero=0.0, closing=False, attach='OFF', axis=None,
                        mode='OUTLINE', q_anchor=None, q_end=None, q_tip=None, q_square=False,
                        snap_kind=None, cur_taper=1.0, cur_symmetric=False, wrapper=None, smap=None, output='MESH',
                        wrap_anchor=(0.0, 0.0), rings_done=[], q_extra=[], q_text=None, mirror_at=None,
                        mirror_half=None, rings_added=0, text_alone=False,
                        use_wall=False, wall=0.1, floor=0.1, group_starts=[0], rep_group=None, placing=False,
                        rep_typed="", repeat='OFF', repeat_count=6, repeat_offset=(1.0, 0.0), repeat_rows=1,
                        repeat_row_spacing=1.0, repeat_stagger=False, repeat_centre=(0.0, 0.0),
                        repeat_angle=math.tau, snap_world=None, _rep_cache=None, _rep_quick=False, _rep_moves=[],
                        ex_base=None, ex_normal=None, editing=False, edit_attach='AUTO', free_plane=False,
                        sharp=False)
        for k, v in {**defaults, **state}.items():
            setattr(s, k, v)
        if s.plane is not None and s.hover_plane is None:
            s.hover_plane = s.plane
        self.place_arrow()
        add = bpy.types.SpaceView3D.draw_handler_add
        self.handles = [add(lambda: s._draw_3d_impl(bpy.context), (), 'WINDOW', 'POST_VIEW'),
                        add(lambda: s._draw_2d(bpy.context), (), 'WINDOW', 'POST_PIXEL')]

    def place_arrow(self):
        """Where the extrude arrow starts: the shape's middle, on the surface when wrapping."""
        s = self.op
        if s.stage != 'EXTRUDE' or s.plane is None:
            return
        s.ex_base, s.ex_normal = s._to_world(s.anchor_xy, s.plane), s.plane[1]
        if s.smap is not None:
            s.ex_base, s.ex_normal = s.smap.point(s.anchor_xy[0] - s.wrap_anchor[0], s.anchor_xy[1] - s.wrap_anchor[1])

    def hide(self):
        for h in self.handles:
            bpy.types.SpaceView3D.draw_handler_remove(h, 'WINDOW')
        self.handles = []


OVERLAY = Overlay()


def crop_save(src, dst, aspect, width, fmt='PNG'):
    img = bpy.data.images.load(src)
    w, h = img.size
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    px = px.reshape(h, w, 4)
    th = int(round(w / aspect))
    if th <= h:
        px, ch, cw = px[h - th:], th, w  # keep the top (rows run bottom-up), where the toolbar starts
    else:
        tw = int(round(h * aspect))
        px, ch, cw = px[:, :tw], h, tw  # keep the left edge, where the toolbar is
    out = bpy.data.images.new("crop", cw, ch, alpha=False)
    out.pixels.foreach_set(np.ascontiguousarray(px).ravel())
    out.scale(width, int(round(width / aspect)))
    out.filepath_raw = dst
    out.file_format = fmt
    out.save()
    bpy.data.images.remove(out)
    bpy.data.images.remove(img)
    print("wrote", dst)


# -- shots -----------------------------------------------------------------

def shot_draw():
    clear_scene()
    OVERLAY.show(pts=[dict(p) for p in ARCH[:4]], plane=GROUND, hover=(0.0, 1.5))
    view((1.6, 1.3, 0), 7.0, (0.9, 0, 0.45))


def shot_on_face():
    clear_scene()
    box("Block", (4, 3, 2), (1.5, 0.0, 1.0))
    front = (Vector((0, -1.5, 0)), Vector((0, -1, 0)), Vector((1, 0, 0)))  # local y is world up
    face = [Vector(v) for v in ((-0.5, -1.5, 0), (3.5, -1.5, 0), (3.5, -1.5, 2), (-0.5, -1.5, 2))]
    pts = [corner(1.0, 0.25), corner(2.0, 0.25), corner(2.0, 1.0),
           smooth(1.5, 1.5, (1.5 + 0.5 * K, 1.5), (1.5 - 0.5 * K, 1.5))]
    OVERLAY.show(pts=pts, plane=front, locked_face=face, hover=(1.0, 1.0),
                 locked_target="Block")
    view((1.5, -1.5, 1.0), 6.5, (1.25, 0, 0.35))


def shot_extrude():
    clear_scene()
    samples = sd.sample_outline(ARCH, 12)
    OVERLAY.show(pts=[dict(p) for p in ARCH], plane=GROUND, stage='EXTRUDE', cur_height=1.25,
                 anchor_xy=sd.bounds_center([s[0] for s in samples]))
    view((1.5, 1.3, 0.6), 7.5, (1.05, 0, 0.5))


def shot_typed():
    clear_scene()
    OVERLAY.show(pts=[corner(0, 0), corner(4, 0), corner(4, 1.5)], plane=GROUND,
                 hover=(1.5, 1.5), len_typed="2.5", axis='X')
    view((2.0, 0.8, 0), 7.0, (0.85, 0, 0.3))


def shot_results():
    OVERLAY.hide()
    clear_scene()
    base = build([corner(-1, -1), corner(6.5, -1), corner(6.5, 3.5), corner(-1, 3.5)], 0.4,
                 bevel=0.04, free_only=False)
    base.name = "Base"
    arch = build(ARCH, 1.8, origin=(0, 0, 0.4), bevel=0.04, attach='PARENT', target="Base")
    window = [corner(1.0, 0.6), corner(2.0, 0.6), corner(2.0, 1.2),
              smooth(1.5, 1.7, (1.5 + 0.5 * K, 1.7), (1.5 - 0.5 * K, 1.7)), corner(1.0, 1.2)]
    build(window, -0.5, origin=(0, 0, 0.4), normal=(0, -1, 0), attach='CUT', target=arch.name)
    build(circle(4.8, 1.2, 0.75), 1.0, origin=(0, 0, 0.4), bevel=0.06, attach='JOIN', target="Base")
    slot = [corner(4.3, -0.6), corner(5.9, -0.6), corner(5.9, -0.3), corner(4.3, -0.3)]
    build(slot, -0.2, origin=(0, 0, 0.4), attach='CUT', target="Base")
    for ob in bpy.context.view_layer.objects:
        ob.select_set(False)
    view((2.6, 1.2, 0.6), 10.0, (1.1, 0, 0.62))


def shot_quick():
    clear_scene()
    box("Block", (4, 3, 1), (1.5, 0.5, 0.5))
    top = (Vector((0, 0, 1)), Vector((0, 0, 1)), Vector((1, 0, 0)))
    face = [Vector(v) for v in ((-0.5, -1, 1), (3.5, -1, 1), (3.5, 2, 1), (-0.5, 2, 1))]
    OVERLAY.show(mode='CIRCLE', plane=top, locked_face=face, locked_target="Block",
                 q_anchor=(1.5, 0.5), q_end=(2.5, 0.5), pts=sd.circle_points((1.5, 0.5), 1.0))
    view((1.5, 0.5, 0.6), 7.0, (0.95, 0, 0.4))


def material(name, rgb):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.diffuse_color = (*rgb, 1.0)
    return mat


def ball(name, radius, loc):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=radius, segments=96, ring_count=48, location=loc)
    ob = bpy.context.active_object
    ob.name = name
    for p in ob.data.polygons:
        p.use_smooth = True
    ob.active_material = material("Ball", (0.32, 0.42, 0.55))
    return ob


def paint(ob, rgb=(0.85, 0.55, 0.25)):
    ob.active_material = material("Shape" + "".join(str(round(c * 9)) for c in rgb), rgb)
    return ob


def shot_library():
    """A spread of finished library shapes: cog, star, pyramid, heart, slot, cone, flower, arrow..."""
    OVERLAY.hide()
    clear_scene()
    s = bpy.context.scene.shape_draw
    up = math.pi / 2
    items = [
        (sd.gear_points((0, 0), 1.0, up, 14, 0.2), 0.5, {}),
        (sd.star_points((2.6, 0), 1.0, up, 5, 0.45), 0.4, {}),
        (sd.polygon_points((5.2, 0), 0.95, up, 6), 0.9, {"taper": 0.0}),
        (sd.box_shape('HEART', (-1, -3.4), (1, -1.6), s), 0.45, {}),
        (sd.box_shape('SLOT', (1.6, -3.1), (3.6, -1.9), s), 0.35, {"fillet": 0.15}),
        (sd.circle_points((5.2, -2.5), 0.9), 1.4, {"taper": 0.0}),
        (sd.flower_points((0, -5.2), 1.0, up, 6, 0.35), 0.35, {}),
        (sd.arrow_points((1.6, -5.2), (3.7, -5.2), 0.4), 0.3, {}),
        (sd.box_shape('ROUNDED', (4.3, -6.0), (6.1, -4.4), s), 0.5, {"taper": 0.6}),
    ]
    for pts, h, kw in items:
        paint(build(pts, h, bevel=0.03, free_only=False, **kw))
    for ob in bpy.context.view_layer.objects:
        ob.select_set(False)
    view((2.6, -2.6, 0.3), 9.6, (0.95, 0, 0.42))


def wrapped_on(ob, plane, anchor=(0.0, 0.0)):
    """Overlay state for a preview wrapped onto `ob`, walked out from `anchor` on `plane`."""
    o, n, x = plane
    wrap = sd.make_wrap(ob)
    y = n.cross(x)
    smap = sd.SurfaceMap(wrap, o + x * anchor[0] + y * anchor[1], n, x)
    return {"wrapper": wrap, "smap": smap, "wrap_anchor": anchor}


def shot_wrap():
    """Shapes wrapped onto a ball, and a star being pulled up on it."""
    OVERLAY.hide()
    clear_scene()
    b = ball("Ball", 2.0, (0, 0, 0))
    paint(build(sd.gear_points((0, 0), 0.75, math.pi / 2, 12, 0.22), 0.18, origin=(2.0, 0, 0),
                normal=(1, 0, 0), xaxis=(0, 1, 0), bevel=0.02, free_only=True, target=b.name, attach='PARENT',
                fillet=0.06))
    build(sd.circle_points((0, 0), 0.45), 0.35, origin=(0, -2.0, 0), normal=(0, -1, 0), xaxis=(1, 0, 0),
          target=b.name, attach='CUT', fillet=0.08)
    paint(build(sd.box_shape('SLOT', (-1.8, -0.3), (1.8, 0.3), bpy.context.scene.shape_draw), 0.15,
                origin=(1.414, -1.414, 0), normal=(0.7071, -0.7071, 0), xaxis=(0, 0, 1),
                target=b.name, attach='PARENT', bevel=0.02, free_only=True), (0.35, 0.75, 0.55))
    for ob in bpy.context.view_layer.objects:
        ob.select_set(False)
    top = (Vector((0, 0, 2.0)), Vector((0, 0, 1)), Vector((1, 0, 0)))
    star = sd.star_points((0, 0), 1.0, math.pi / 2 + 0.3, 5, 0.48)
    OVERLAY.show(pts=star, plane=top, stage='EXTRUDE', cur_height=0.35, anchor_xy=(0.0, 0.0),
                 locked_target=b.name, mode='STAR', **wrapped_on(b, top))
    view((0.4, -0.3, 0.6), 7.2, (1.05, 0, 0.62))


def shot_edges():
    """Shapes folded over a cylinder's rim and a box's edges, each part standing out from its face."""
    OVERLAY.hide()
    clear_scene()
    bpy.ops.mesh.primitive_cylinder_add(radius=1.0, depth=2.0, vertices=48, location=(-1.6, 0, 1))
    cyl = bpy.context.active_object
    cyl.name = "Cylinder"
    cyl.active_material = material("Ball", (0.32, 0.42, 0.55))
    paint(build(sd.box_shape('SLOT', (-1.95, -1.7), (-1.25, 0.6), bpy.context.scene.shape_draw), 0.15,
                origin=(0, 0, 2.0), target=cyl.name, attach='PARENT', bevel=0.02, free_only=True))
    bpy.ops.mesh.primitive_cube_add(size=1.6, location=(1.6, 0, 0.8))
    box = bpy.context.active_object
    box.name = "Box"
    box.active_material = material("Ball", (0.32, 0.42, 0.55))
    paint(build(sd.rect_points((1.25, -1.2), (1.95, 1.2)), 0.2, origin=(0, 0, 1.6), target=box.name,
                attach='PARENT', bevel=0.02, free_only=True), (0.35, 0.75, 0.55))
    paint(build(sd.gear_points((0, 0), 0.38, math.pi / 2, 10, 0.22), 0.12, origin=(1.6, -0.8, 0.5),
                normal=(0, -1, 0), xaxis=(1, 0, 0), target=box.name, attach='PARENT', bevel=0.015,
                free_only=True))
    for ob in bpy.context.view_layer.objects:
        ob.select_set(False)
    view((0.0, 0.0, 0.9), 7.2, (1.1, 0, 0.55))

def shot_cog():
    """Sizing a cog: the wheel sets the teeth, the label says how many."""
    OVERLAY.hide()
    clear_scene()
    box("Plate", (5, 4, 0.4), (0.0, 0.0, 0.2))
    top = (Vector((0, 0, 0.4)), Vector((0, 0, 1)), Vector((1, 0, 0)))
    face = [Vector(v) for v in ((-2.5, -2, 0.4), (2.5, -2, 0.4), (2.5, 2, 0.4), (-2.5, 2, 0.4))]
    s = bpy.context.scene.shape_draw
    s.mode, s.teeth, s.tooth_depth = 'GEAR', 16, 0.2
    ang = math.radians(30)
    OVERLAY.show(mode='GEAR', plane=top, locked_face=face, locked_target="Plate",
                 q_anchor=(0.0, 0.0), q_end=(1.3, 0.75), q_tip=sd._polar((0, 0), 1.5, ang),
                 pts=sd.gear_points((0, 0), 1.5, ang, 16, 0.2))
    view((0.2, 0.0, 0.3), 6.8, (0.9, 0, 0.35))


def shot_holes_text():
    """Holes and pieces, and text: a name plate with screw holes, a cog with a hub in its hole,
    and words wrapped round a cylinder."""
    OVERLAY.hide()
    clear_scene()
    s = bpy.context.scene.shape_draw
    s.mirror = 'OFF'
    up = math.pi / 2
    screws = [sd.circle_points((x, y), 0.2) for x in (-2.75, 2.75) for y in (-0.85, 0.85)]
    plate = paint(build(sd.box_shape('ROUNDED', (-3.2, -1.3), (3.2, 1.3), s), 0.3, bevel=0.03,
                        free_only=False, rings=screws), (0.32, 0.42, 0.55))
    plate.name = "Plate"
    words = sd.text_in_box("SHAPES", None, (-2.3, -0.7), (2.3, 0.7))
    paint(build(words[0], 0.2, origin=(0, 0, 0.3), rings=words[1:], target="Plate", attach='PARENT',
                bevel=0.01, free_only=True))
    cog = sd.gear_points((4.4, 2.6), 1.3, up, 14, 0.2)
    paint(build(cog, 0.5, bevel=0.03, free_only=False,
                rings=[sd.circle_points((4.4, 2.6), 0.7), sd.polygon_points((4.4, 2.6), 0.4, up, 6)]),
          (0.35, 0.75, 0.55))
    bpy.ops.mesh.primitive_cylinder_add(radius=1.0, depth=2.2, vertices=64, location=(-3.7, 2.9, 1.1))
    cyl = bpy.context.active_object
    cyl.name = "Cylinder"
    for f in cyl.data.polygons:
        f.use_smooth = len(f.vertices) == 4
    cyl.active_material = material("Ball", (0.32, 0.42, 0.55))
    face = Vector((0.532, -0.847, 0))  # the side of the cylinder that faces the camera
    words = sd.text_in_box("Hello", None, (-0.85, -0.3), (0.85, 0.3))
    paint(build(words[0], 0.12, origin=Vector((-3.7, 2.9, 1.1)) + face, normal=face,
                xaxis=(-face.y, face.x, 0),
                rings=words[1:], target=cyl.name, attach='PARENT', bevel=0.01, free_only=True))
    for ob in bpy.context.view_layer.objects:
        ob.select_set(False)
    view((0.3, 1.0, 0.7), 11.5, (1.05, 0, 0.32))


def shot_showcase():
    """Everything at once, for the featured image: a name plate with screw holes and raised
    words, a mug with a word wrapped round it, a star on a ball, a fox's face drawn half and
    mirrored, a cog with a hub in its hole, a cone and a heart."""
    OVERLAY.hide()
    clear_scene()
    s = bpy.context.scene.shape_draw
    s.mirror = 'OFF'
    s.corner_radius = 0.3
    up = math.pi / 2
    slate, orange, green = (0.32, 0.42, 0.55), (0.85, 0.55, 0.25), (0.35, 0.75, 0.55)
    yellow, pink = (0.95, 0.8, 0.3), (0.92, 0.42, 0.52)
    screws = [sd.circle_points((x, y), 0.18) for x in (-2.85, 2.85) for y in (-0.8, 0.8)]
    plate = paint(build(sd.box_shape('ROUNDED', (-3.3, -1.25), (3.3, 1.25), s), 0.3, bevel=0.03,
                        free_only=False, rings=screws), slate)
    plate.name = "Plate"
    words = sd.text_in_box("SHAPE DRAW", None, (-2.6, -0.6), (2.6, 0.6))
    paint(build(words[0], 0.2, origin=(0, 0, 0.3), rings=words[1:], target="Plate", attach='PARENT',
                bevel=0.01, free_only=True), orange)
    mug_mid = Vector((-4.6, 3.6, 1.15))
    bpy.ops.mesh.primitive_cylinder_add(radius=1.1, depth=2.3, vertices=96, location=mug_mid)
    mug = bpy.context.active_object
    mug.name = "Mug"
    for f in mug.data.polygons:
        f.use_smooth = len(f.vertices) == 4
    mug.active_material = material("Ball", slate)
    face = Vector((0.29, -0.96, 0.0)).normalized()  # the side facing the camera
    hello = sd.text_in_box("HELLO", None, (-0.9, -0.3), (0.9, 0.3))
    paint(build(hello[0], 0.1, origin=mug_mid + face * 1.1, normal=face, xaxis=(-face.y, face.x, 0),
                rings=hello[1:], target="Mug", attach='PARENT', bevel=0.01, free_only=True), yellow)
    b = ball("Ball", 1.45, (4.5, 3.8, 1.45))
    paint(build(sd.star_points((0, 0), 0.75, up + 0.3, 6, 0.5), 0.22, origin=(4.5, 3.8, 2.9), target=b.name,
                attach='PARENT', bevel=0.02, fillet=0.05), green)
    line = (0.0, 0.7)
    half = [corner(0.0, 0.7), corner(1.25, 1.95), smooth(1.45, 0.4, (1.55, 0.95), (1.35, -0.15)),
            smooth(0.55, -0.85, (0.95, -0.55), (0.25, -1.1)), corner(0.0, -1.35)]
    eye = sd.box_shape('ELLIPSE', (0.3, 0.05), (0.85, 0.42), s)
    fox = paint(build(sd.mirror_outline(half, 'X', line), 0.3, rings=[eye, sd.mirror_points(eye, 'X', line)],
                      bevel=0.03, free_only=False), orange)
    fox.location, fox.scale = (5.7, -0.2, 0.0), (0.85, 0.85, 0.85)
    cog = paint(build(sd.gear_points((0, 0), 1.1, up, 14, 0.2), 0.45, bevel=0.03, free_only=False,
                      rings=[sd.circle_points((0, 0), 0.55), sd.polygon_points((0, 0), 0.3, up, 6)]), green)
    cog.location = (-5.6, -0.4, 0.0)
    paint(build(sd.circle_points((-1.6, 3.6), 0.7), 1.3, taper=0.0, bevel=0.02, free_only=False), yellow)
    paint(build(sd.box_shape('HEART', (0.9, 2.8), (2.5, 4.4), s), 0.4, bevel=0.03, free_only=False), pink)
    for ob in bpy.context.view_layer.objects:
        ob.select_set(False)
    overlay = ui()[1].spaces.active.overlay
    overlay.show_axis_x = overlay.show_axis_y = False  # just the floor grid behind them
    view((0.0, 1.2, 0.9), 12.4, (1.0, 0, 0.0))


def shot_mirror():
    """Mirror: the right half of a shield drawn, the left half follows."""
    OVERLAY.hide()
    clear_scene()
    s = bpy.context.scene.shape_draw
    s.mode, s.mirror = 'OUTLINE', 'X'
    x = 2.0  # off the world's Y axis, so the mirror line shows
    pts = [corner(x, 1.6), corner(x + 1.7, 2.0),
           smooth(x + 1.5, 0.0, (x + 1.75, 0.9), (x + 1.25, -0.9))]
    OVERLAY.show(pts=pts, plane=GROUND, hover=(x, -2.0), mirror_at=(x, 1.6))
    view((x, 0.0, 0.0), 7.6, (0.8, 0, 0.3))


SHOT_LIST = [("01-draw", shot_draw), ("02-shape-library", shot_library), ("03-wrap-on-a-sphere", shot_wrap),
             ("04-over-edges", shot_edges),
             ("05-cog", shot_cog), ("06-on-a-face", shot_on_face), ("07-extrude", shot_extrude),
             ("08-typed-length", shot_typed), ("09-results", shot_results),
             ("10-holes-and-text", shot_holes_text), ("11-mirror", shot_mirror), ("12-showcase", shot_showcase)]
ONLY = os.environ.get("SHAPE_DRAW_SHOTS")  # e.g. "10,11": retake just those


def setup_ui():
    win, area, region = ui()
    space = area.spaces.active
    space.shading.type = 'SOLID'
    space.shading.light = 'STUDIO'
    space.shading.show_cavity = True
    space.shading.show_shadows = True
    space.shading.color_type = 'MATERIAL'
    space.overlay.show_stats = False
    space.show_region_ui = False
    space.show_gizmo_navigate = False
    space.overlay.show_text = False
    space.overlay.show_cursor = False
    space.overlay.show_object_origins = False
    space.show_region_header = False       # no headers: nothing but the toolbar and the viewport
    space.show_region_tool_header = False
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.screen.screen_full_area(use_hide_panels=False)
        bpy.ops.wm.tool_set_by_id(name="shape_draw.tool")
    sd._RUNNING[0] = True  # the staged overlay stands in for the tool: no live hover preview too
    bpy.context.preferences.view.show_tooltips = False  # the real mouse may rest on the toolbar


def run():
    steps = []

    def first():
        setup_ui()
        return 1.0

    steps.append(first)
    for name, stage in SHOT_LIST:
        if ONLY and name.split("-")[0] not in ONLY.split(","):
            continue

        def do_stage(stage=stage):
            stage()
            for a in ui()[0].screen.areas:
                a.tag_redraw()
            return 1.0

        def do_capture(name=name):
            win, area, _region = ui()
            raw = os.path.join(SHOTS, f"_{name}_raw.png")
            with bpy.context.temp_override(window=win, area=area):
                bpy.ops.screen.screenshot_area(filepath=raw)
            crop_save(raw, os.path.join(SHOTS, f"{name}.png"), 2.0, 1920)
            # 16:9 copies for extensions.blender.org, which shows previews at that ratio
            crop_save(raw, os.path.join(PREVIEWS, f"{name}.png"), 16 / 9, 1920)
            if name == "12-showcase":  # featured images: a bit of everything, built
                crop_save(raw, os.path.join(HERE, "featured.png"), 16 / 9, 1920)
                crop_save(raw, os.path.join(HERE, "featured.jpg"), 2.0, 1920, 'JPEG')
            os.remove(raw)
            return 0.2

        steps += [do_stage, do_capture]

    def done():
        OVERLAY.hide()
        bpy.context.scene.shape_draw.mirror = 'OFF'
        print("SCREENSHOTS_OK", flush=True)
        os._exit(0)  # quit without writing a session-recovery file over the user's own

    steps.append(done)

    def tick():
        try:
            return steps.pop(0)()
        except Exception:
            import traceback
            traceback.print_exc()
            bpy.ops.wm.quit_blender()
            return None

    bpy.app.timers.register(tick, first_interval=1.5)


if __name__ == "__main__":
    run()
