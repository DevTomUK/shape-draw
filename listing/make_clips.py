"""Feature clips for the README, the store and GitHub.

    python listing/make_clips.py               # every clip
    python listing/make_clips.py text mirror   # just these

Plain Python with Pillow. It starts Blender in its own window to capture each clip's frames
(the add-on's own overlay on a stand-in for the running tool, as in make_screenshots.py, plus a
drawn mouse cursor and a caption naming the key), then writes for each clip:
  listing/clips/<name>.gif   960 x 540, 15 frames a second, for the README
  listing/clips/<name>.mp4   1920 x 1080, 30 frames a second, encoded by Blender itself
and listing/clips/showreel.mp4 with every clip one after another, plus showreel-720p.mp4, small
enough for GitHub's own video player (only when they're all made).
Your own Blender session and files aren't touched.
"""
import math
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "clips")
FRAMES = os.path.join(HERE, "_clip_frames")
ORDER = ["draw", "shapes", "holes", "repeat", "hollow", "mirror", "text", "wrap", "angle", "edit"]
FPS = 30
GIF_WIDTH = 960

try:
    import bpy  # noqa: F401
    IN_BLENDER = True
except ImportError:
    IN_BLENDER = False


# ---------------------------------------------------------------------------
# Inside Blender: stage and capture the frames
# ---------------------------------------------------------------------------

def capture(names):
    import blf
    import bpy
    import gpu
    from bpy_extras import view3d_utils
    from gpu_extras.batch import batch_for_shader
    from mathutils import Euler, Vector

    sys.path.insert(0, HERE)
    import make_screenshots as ms
    sd = ms.sd
    corner, smooth = ms.corner, ms.smooth
    GROUND = ms.GROUND
    settings = bpy.context.scene.shape_draw
    op = ms.OVERLAY.op
    ORANGE, GREEN, BLUE = (0.85, 0.55, 0.25), (0.35, 0.75, 0.55), (0.40, 0.58, 0.92)
    PINK, YELLOW, PURPLE = (0.92, 0.42, 0.52), (0.95, 0.80, 0.30), (0.62, 0.48, 0.88)

    cursor = {"xy": None, "plane": GROUND, "down": False}
    cap = {"text": "", "key": ""}
    clip = {"frames": [], "holds": {}}

    # -- the drawn mouse cursor and the caption ----------------------------------
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    arrow = [(0, 0), (0, -21), (5, -16), (9, -25), (12, -24), (8, -15), (15, -15)]

    def fill(pts, col):
        shader.bind()
        shader.uniform_float("color", col)
        tris = [q for i in range(1, len(pts) - 1) for q in (pts[0], pts[i], pts[i + 1])]
        batch_for_shader(shader, 'TRIS', {"pos": tris}).draw(shader)

    def rounded(x, y, w, h, r, col):
        pts = []
        for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90),
                           (x + r, y + r, 180)):
            pts += [(cx + r * math.cos(math.radians(a0 + 15 * k)), cy + r * math.sin(math.radians(a0 + 15 * k)))
                    for k in range(7)]
        fill(pts, col)

    def draw_overlay():
        ctx = bpy.context
        gpu.state.blend_set('ALPHA')
        if cursor["xy"] is not None:
            o, n, x = cursor["plane"]
            y = n.cross(x)
            w = o + x * cursor["xy"][0] + y * cursor["xy"][1]
            sm, pl = getattr(op, "smap", None), getattr(op, "plane", None)
            if sm is not None and pl is not None and (pl[0] - o).length < 1e-6 and (pl[1] - n).length < 1e-6:
                # on a curved surface: where it really is
                ax, ay = op.wrap_anchor
                w = sm.point(cursor["xy"][0] - ax, cursor["xy"][1] - ay)[0]
            p = view3d_utils.location_3d_to_region_2d(ctx.region, ctx.region_data, w)
            if p is not None:
                pts = [(p.x + a, p.y + b) for a, b in arrow]
                for scale, col in ((1.12, (0, 0, 0, 1)), (1.0, (1, 1, 1, 1))):  # black edge, white fill
                    q = [(p.x + (a - p.x) * scale, p.y + (b - p.y) * scale) for a, b in pts]
                    shader.bind()
                    shader.uniform_float("color", col)
                    tris = [(0, 1, 2), (0, 2, 6), (2, 3, 4), (2, 4, 5), (2, 5, 6)]
                    batch_for_shader(shader, 'TRIS', {"pos": [q[i] for t in tris for i in t]}).draw(shader)
                if cursor["down"]:  # click ring
                    ring = [(p.x + 10 * math.cos(a * math.pi / 10), p.y + 10 * math.sin(a * math.pi / 10))
                            for a in range(21)]
                    shader.bind()
                    shader.uniform_float("color", (1, 1, 1, 0.85))
                    batch_for_shader(shader, 'LINE_STRIP', {"pos": ring}).draw(shader)
        if cap["text"]:
            font, size, pad = 0, 36, 22
            blf.size(font, size)
            tw = blf.dimensions(font, cap["text"])[0]
            th = blf.dimensions(font, "Hg")[1]
            kw = blf.dimensions(font, cap["key"])[0] + 26 if cap["key"] else 0
            x0, y0 = 96, 44
            w = tw + pad * 2 + (kw + 16 if kw else 0)
            h = th + pad * 2
            rounded(x0, y0, w, h, 16, (0.07, 0.07, 0.09, 0.86))
            tx = x0 + pad
            if kw:
                rounded(tx - 6, y0 + 10, kw, h - 20, 8, (0.95, 0.95, 0.95, 1.0))
                blf.color(font, 0.08, 0.08, 0.1, 1.0)
                blf.position(font, tx + 7, y0 + pad + 4, 0)
                blf.draw(font, cap["key"])
                tx += kw + 16
            blf.color(font, 1, 1, 1, 1)
            blf.position(font, tx, y0 + pad + 4, 0)
            blf.draw(font, cap["text"])
        gpu.state.blend_set('NONE')

    # -- building blocks -------------------------------------------------------
    def add(fn=None, hold=0):
        clip["frames"].append(fn or (lambda: None))
        if hold:
            clip["holds"][len(clip["frames"]) - 1] = hold

    def wait(n):
        """Keep what's on screen n frames longer."""
        i = len(clip["frames"]) - 1
        clip["holds"][i] = clip["holds"].get(i, 0) + n

    def ease(t):
        return t * t * (3 - 2 * t)

    def lerp(a, b, t):
        return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)

    def state(**kw):
        for k, v in kw.items():
            setattr(op, k, v)

    def say(text, key=""):
        add(lambda: cap.update(text=text, key=key))

    def glide(a, b, n, plane, down=False, each=None):
        for f in range(1, n + 1):
            def fr(t=ease(f / n)):
                xy = lerp(a, b, t)
                cursor.update(xy=xy, plane=plane, down=down)
                if each:
                    each(xy, t)
            add(fr)

    def edit_mode(on):
        """In or out of Edit Mode, with the tool picked there too."""
        ob = bpy.context.view_layer.objects.active
        if ob is None or (ob.mode == 'EDIT') == on:
            return
        win, area, region = ms.ui()
        with bpy.context.temp_override(window=win, area=area, region=region):
            bpy.ops.object.mode_set(mode='EDIT' if on else 'OBJECT')
            if on:
                bpy.ops.wm.tool_set_by_id(name="shape_draw.edit_tool")

    def start(view_at, dist, rot, **show):
        """A fresh scene: no objects, the overlay showing `show`, the camera set."""
        def fr():
            ms.OVERLAY.hide()
            cursor["xy"] = None
            edit_mode(False)
            ms.ui()[1].spaces.active.overlay.show_cursor = False
            ms.clear_scene()
            settings.mirror = 'OFF'
            if "setup" in show:
                show.pop("setup")()
            ms.OVERLAY.show(**{k: (v() if callable(v) else v) for k, v in show.items()})
            ms.view(view_at, dist, rot)
        add(fr)

    def overlay(**show):
        def fr():
            ms.OVERLAY.show(**{k: (v() if callable(v) else v) for k, v in show.items()})
        add(fr)

    def camera(a0, a1, d0, d1, r0, r1, n, hold=24):
        for f in range(1, n + 1):
            def fr(t=ease(f / n)):
                at = tuple(a0[i] + (a1[i] - a0[i]) * t for i in range(3))
                ms.view(at, d0 + (d1 - d0) * t, tuple(r0[i] + (r1[i] - r0[i]) * t for i in range(3)))
            add(fr, hold if f == n else 0)

    def orbit(at, d0, d1, r0, r1, n, hold=24):
        camera(at, at, d0, d1, r0, r1, n, hold)

    def build_now(fn, hold=10):
        """Swap the overlay for the real thing."""
        def fr():
            ms.OVERLAY.hide()
            cursor["xy"] = None
            fn()
            for o in bpy.context.view_layer.objects:
                o.select_set(False)
        add(fr, hold)

    def draw_outline(points, plane, start_from, glide_n=9, drag_n=9, close=True):
        """The cursor glides to each point and clicks it, dragging out the handles of smooth ones.
        With `close` it goes back to the first point; a half outline closes on its last click."""
        placed = []
        prev = start_from
        for k, p in enumerate(points):
            target = p["co"]
            glide(prev, target, glide_n, plane, each=lambda xy, t, done=[dict(q) for q in placed]: state(
                pts=[dict(q) for q in done], hover=xy, lmb_down=False, closing=False))
            placed.append(dict(p, h_in=p["co"], h_out=p["co"], smooth=False))
            if p["smooth"]:
                for f in range(1, drag_n + 1):
                    def fr(t=ease(f / drag_n), p=p, done=[dict(q) for q in placed]):
                        done[-1].update(h_in=lerp(p["co"], p["h_in"], t), h_out=lerp(p["co"], p["h_out"], t),
                                        smooth=True)
                        cursor.update(xy=done[-1]["h_out"], plane=plane, down=True)
                        state(pts=done, hover=None, lmb_down=True, closing=False)
                    add(fr)
                placed[-1] = dict(p)
                prev = p["h_out"]
            else:
                last = not close and k == len(points) - 1
                add(lambda xy=target, done=[dict(q) for q in placed], last=last: (
                    cursor.update(xy=xy, plane=plane, down=True),
                    state(pts=done, hover=None if last else xy, lmb_down=False, closing=last)))
                prev = target
        if close:
            first = points[0]["co"]
            glide(prev, first, glide_n, plane, each=lambda xy, t, done=[dict(q) for q in placed]: state(
                pts=[dict(q) for q in done], hover=xy, lmb_down=False, closing=t > 0.8))
            add(lambda: cursor.update(down=True))
        return placed

    def extrude(points, plane, h1, n=16, h0=0.0, rings=(), taper=(1.0, 1.0), hold=0, aside=(1.6, -1.2), also=None):
        """Pull up (the preview): every outline in `rings` goes up with `points` (a list, or a
        function giving it when the frame is shown, for a shape the wheel has changed). `also`
        is called with how far through it is, 0 to 1."""
        for f in range(1, n + 1):
            def fr(t=ease(f / n)):
                pts = points() if callable(points) else points
                anchor = sd.bounds_center([s[0] for r in [*rings, pts] for s in sd.sample_outline(r, 8)])
                cursor.update(xy=(anchor[0] + aside[0], anchor[1] + aside[1] + h1 * 0.6 * t), plane=plane,
                              down=False)
                state(stage='EXTRUDE', pts=[dict(q) for q in pts], rings_done=[list(r) for r in rings],
                      q_extra=[], anchor_xy=anchor, cur_height=round((h0 + (h1 - h0) * t) / 0.05) * 0.05,
                      cur_taper=taper[0] + (taper[1] - taper[0]) * t, hover=None, q_anchor=None,
                      closing=False, lmb_down=False)
                ms.OVERLAY.place_arrow()
                if also:
                    also(t)
            add(fr, hold if f == n else 0)

    def back_to_draw(mode, rings):
        """H while extruding: the shape so far stays, a new outline starts."""
        def fr():
            settings.mode = mode
            state(stage='DRAW', mode=mode, rings_done=[list(r) for r in rings], pts=[], hover=None,
                  q_anchor=None, q_end=None, q_tip=None, cur_height=0.0)
        add(fr)

    def radial(mode, c, r, ang, plane, start_from, n=12, r0=0.15):
        settings.mode = mode

        def hover(xy, t):
            state(mode=mode, stage='DRAW', hover=xy, q_anchor=None, pts=[])
        glide(start_from, c, 9, plane, each=hover)
        for f in range(1, n + 1):
            def fr(t=ease(f / n)):
                settings.mode = mode
                rr = r0 + (r - r0) * t
                tip = sd._polar(c, rr, ang)
                cursor.update(xy=tip, plane=plane, down=True)
                state(mode=mode, hover=None, q_anchor=c, q_end=tip, q_tip=tip,
                      pts=sd.radial_shape(mode, c, rr, ang, settings))
            add(fr)
        return lambda: sd.radial_shape(mode, c, r, ang, settings)

    def count(attr, values, mode, c, r, ang, hold=7):
        for v in values:
            def fr(v=v):
                setattr(settings, attr, v)
                state(pts=sd.radial_shape(mode, c, r, ang, settings))
            add(fr, hold)

    def drag_box(mode, a, b, plane, start_from, n=14, body=None):
        settings.mode = mode

        def hover(xy, t):
            state(mode=mode, stage='DRAW', hover=xy, q_anchor=None, pts=[], q_extra=[])
        glide(start_from, a, 9, plane, each=hover)
        for f in range(1, n + 1):
            def fr(t=ease(f / n)):
                settings.mode = mode
                end = lerp((a[0] + (b[0] - a[0]) * 0.08, a[1] + (b[1] - a[1]) * 0.08), b, t)
                cursor.update(xy=end, plane=plane, down=True)
                if body is not None:
                    words = sd.text_in_box(body, None, a, end) or [[]]
                    state(mode=mode, hover=None, q_anchor=a, q_end=end, pts=words[0], q_extra=words[1:])
                else:
                    state(mode=mode, hover=None, q_anchor=a, q_end=end, pts=sd.box_shape(mode, a, end, settings))
            add(fr)

    def repeat_on(mode, points, plane, rings, group, h, path, n=14, hold=6, **kw):
        """R while pulling up: the copies follow the cursor along `path` (from, to)."""
        def on():
            state(stage='EXTRUDE', pts=[dict(q) for q in points], rings_done=[list(r) for r in rings], hover=None,
                  q_anchor=None, cur_height=h, repeat=mode, rep_group=group, placing=True, **kw)
            op._rep_measure()
        for f in range(n + 1):
            def fr(t=ease(f / n), first=f == 0):
                if first:
                    on()
                xy = lerp(path[0], path[1], t)
                cursor.update(xy=xy, plane=plane, down=False)
                if mode == 'ROUND':
                    state(repeat_centre=xy)
                else:
                    mid = op._rep_mid
                    dx, dy = xy[0] - mid[0], xy[1] - mid[1]
                    state(repeat_offset=(dx, dy), repeat_row_spacing=op._row_spacing_for(dx, dy))
            add(fr, hold if f == n else 0)

    def steps(attr, values, hold=6):
        for v in values:
            add(lambda v=v: state(**{attr: v}), hold)

    # -- the clips -------------------------------------------------------------
    def clip_draw():
        """Click corners, drag curves, pull it up, bevel it, cut a hole in it."""
        outline = [corner(0, 0), corner(3, 0), corner(3, 1),
                   smooth(4.25, 2, (4.25, 1.3), (4.25, 2.7)),
                   corner(3, 3), corner(3, 4), corner(0, 4), corner(0, 3),
                   smooth(1, 2, (1, 2.6), (1, 1.4)),
                   corner(0, 1)]
        hole = ms.circle(2.0, 2.0, 0.6)
        height, bevel = 1.0, 0.08
        at, dist = (2.1, 1.7, 0.4), 7.8
        start(at, dist, (0.92, 0, 0.55), plane=GROUND, mode='OUTLINE')
        say("Click for a corner, drag for a curve")
        draw_outline(outline, GROUND, (-1.5, -1.0))
        say("Pull it up")
        extrude(outline, GROUND, height, n=18, hold=10)
        name = {}

        def make():
            ob = ms.paint(ms.build(outline, height, bevel=0.01, free_only=False))
            name["n"] = ob.name
        build_now(make, 4)
        say("Bevel it in the redo panel")
        for f in range(1, 13):
            def fr(t=ease(f / 12)):
                mod = next(m for m in bpy.data.objects[name["n"]].modifiers if m.type == 'BEVEL')
                mod.width, mod.segments = 0.01 + (bevel - 0.01) * t, 3
            add(fr, 10 if f == 12 else 0)
        top = (Vector((0, 0, height)), Vector((0, 0, 1)), Vector((1, 0, 0)))
        face = [Vector((x, y, height)) for (x, y), _c, _s in sd.sample_outline(outline, 16)]
        say("Draw on a face to cut into it")
        overlay(plane=top, locked_face=face, locked_target=lambda: name["n"], attach='CUT')
        draw_outline(hole, top, (3.2, 0.6), glide_n=7, drag_n=7)
        extrude(hole, top, -0.5, n=10, hold=6)
        build_now(lambda: ms.build(hole, -0.5, origin=(0, 0, height), attach='CUT', target=name["n"]), 4)
        say("Draw it, pull it up, done")
        orbit(at, dist, dist - 0.8, (0.92, 0, 0.55), (0.8, 0, 1.25), 36)

    def clip_shapes():
        """The library: a cog, a star and a heart drawn, a pyramid tapered, then the rest."""
        up = math.pi / 2
        settings.teeth, settings.tooth_depth = 10, 0.2
        settings.star_points, settings.star_inner = 5, 0.5
        at0, at_mid, at1 = (0.45, 0.9, 0.3), (0.2, -0.3, 0.3), (0.85, -1.6, 0.3)
        r0, r1 = (0.9, 0, 0.3), (0.95, 0, 0.42)
        start(at0, 7.6, r0, plane=GROUND, mode='GEAR')
        say("22 ready-made shapes", "Q")
        wait(14)
        say("Cog: drag out its size")
        cog = radial('GEAR', (-2.6, 0.9), 1.05, up + 0.15, GROUND, (-4.0, -0.5))
        say("More teeth", "Wheel")
        count("teeth", (12, 14, 16), 'GEAR', (-2.6, 0.9), 1.05, up + 0.15)
        say("Pull it up")
        extrude(cog, GROUND, 0.4, n=12, hold=4)
        build_now(lambda: ms.paint(ms.build(sd.radial_shape('GEAR', (-2.6, 0.9), 1.05, up + 0.15, settings),
                                            0.4, bevel=0.03, free_only=False)), 2)
        overlay(plane=GROUND, mode='STAR')
        say("Star")
        star = radial('STAR', (0.0, 0.9), 1.05, up, GROUND, (-1.2, -0.4))
        say("Deeper points", "Shift Wheel")
        for v in (0.42, 0.36):
            def fr(v=v):
                settings.star_inner = v
                state(pts=sd.radial_shape('STAR', (0.0, 0.9), 1.05, up, settings))
            add(fr, 7)
        extrude(star, GROUND, 0.35, n=10, hold=2)
        build_now(lambda: ms.paint(ms.build(sd.radial_shape('STAR', (0.0, 0.9), 1.05, up, settings), 0.35,
                                            bevel=0.03, free_only=False), GREEN), 2)
        overlay(plane=GROUND, mode='HEART')
        say("Heart: corner to corner")
        drag_box('HEART', (1.7, 0.0), (3.5, 1.8), GROUND, (1.0, -0.6))
        heart = sd.box_shape('HEART', (1.7, 0.0), (3.5, 1.8), settings)
        extrude(heart, GROUND, 0.4, n=10, hold=2)
        build_now(lambda: ms.paint(ms.build(heart, 0.4, bevel=0.03, free_only=False), PINK), 2)
        camera(at0, at_mid, 7.6, 9.6, r0, r0, 12, hold=0)
        overlay(plane=GROUND, mode='POLYGON')
        settings.sides = 6
        say("Taper to a point: pyramids and cones", "Wheel")
        poly = radial('POLYGON', (-2.6, -1.8), 0.95, up, GROUND, (-1.0, -0.4), n=10)
        extrude(poly, GROUND, 1.0, n=12)
        extrude(poly, GROUND, 1.0, n=12, h0=1.0, taper=(1.0, 0.0), hold=6)
        build_now(lambda: ms.paint(ms.build(sd.radial_shape('POLYGON', (-2.6, -1.8), 0.95, up, settings), 1.0,
                                            taper=0.0, bevel=0.02, free_only=False), YELLOW), 2)
        say("...and many more")
        camera(at_mid, at1, 9.6, 12.5, r0, r1, 18, hold=0)
        rest = [
            (lambda: sd.radial_shape('FLOWER', (0.0, -1.8), 0.9, up, settings), 0.35, {}, PURPLE),
            (lambda: sd.arrow_points((1.7, -1.8), (3.6, -1.8), 0.4), 0.3, {}, BLUE),
            (lambda: sd.circle_points((-2.6, -4.2), 0.85), 1.2, {"taper": 0.0}, GREEN),
            (lambda: sd.box_shape('SLOT', (-1.1, -4.6), (1.1, -3.8), settings), 0.35, {}, ORANGE),
            (lambda: sd.box_shape('CROSS', (1.6, -5.0), (3.0, -3.6), settings), 0.4, {}, PINK),
            (lambda: sd.box_shape('ROUNDED', (3.9, -0.6), (5.3, 1.2), settings), 0.5, {"taper": 0.6}, BLUE),
            (lambda: sd.box_shape('L_SHAPE', (3.9, -3.0), (5.3, -1.2), settings), 0.4, {}, YELLOW),
            (lambda: sd.box_shape('CHEVRON', (3.9, -5.1), (5.3, -3.6), settings), 0.35, {}, PURPLE),
        ]
        for pts, h, kw, col in rest:
            build_now(lambda pts=pts, h=h, kw=kw, col=col: ms.paint(
                ms.build(pts(), h, bevel=0.03, free_only=False, **kw), col), 3)
        orbit(at1, 12.5, 13.2, r1, (r1[0] + 0.08, 0, r1[2] + 0.5), 36)

    def clip_holes():
        """H while pulling up: a hole, a piece in a hole, another piece beside."""
        settings.corner_radius = 0.35
        settings.star_points, settings.star_inner = 5, 0.45
        at, rot = (0.9, 0.0, 0.2), (0.82, 0, 0.3)
        start(at, 9.4, rot, plane=GROUND, mode='ROUNDED')
        say("Draw a shape")
        drag_box('ROUNDED', (-2.2, -1.3), (2.2, 1.3), GROUND, (-3.4, -2.2))
        plate = sd.box_shape('ROUNDED', (-2.2, -1.3), (2.2, 1.3), settings)
        extrude(plate, GROUND, 0.3, n=12, hold=4)
        say("Draw another outline", "H")
        back_to_draw('CIRCLE', [plate])
        wait(6)
        say("Inside the shape: a hole")
        hole = radial('CIRCLE', (-1.1, 0.05), 0.75, 0.0, GROUND, (0.3, -1.6))()
        extrude(hole, GROUND, 0.3, n=6, h0=0.3, rings=[plate], hold=6)
        say("Inside a hole: a piece again", "H")
        back_to_draw('STAR', [plate, hole])
        star = radial('STAR', (-1.1, 0.05), 0.5, math.pi / 2, GROUND, (0.4, -1.4))()
        extrude(star, GROUND, 0.3, n=6, h0=0.3, rings=[plate, hole], hold=6)
        say("Any shape cuts a hole", "H")
        back_to_draw('HEART', [plate, hole, star])
        drag_box('HEART', (0.35, -0.8), (1.85, 0.85), GROUND, (1.2, -1.6))
        heart = sd.box_shape('HEART', (0.35, -0.8), (1.85, 0.85), settings)
        extrude(heart, GROUND, 0.3, n=6, h0=0.3, rings=[plate, hole, star], hold=6)
        say("Beside it: another piece", "H")
        back_to_draw('GEAR', [plate, hole, star, heart])
        settings.teeth, settings.tooth_depth = 12, 0.22
        gear = radial('GEAR', (3.6, 0.0), 0.95, math.pi / 2, GROUND, (2.4, -1.7))()
        say("They all go up together")
        extrude(gear, GROUND, 0.5, n=14, h0=0.3, rings=[plate, hole, star, heart], hold=8)
        build_now(lambda: ms.paint(ms.build(plate, 0.5, rings=[hole, star, heart, gear], bevel=0.03,
                                            free_only=False), BLUE), 6)
        say("Holes and pieces, all in one shape")
        orbit(at, 9.4, 8.6, rot, (1.05, 0, 0.95), 40)

    def clip_repeat():
        """R while pulling up: bolt holes round a disc, a honeycomb, petals that merge."""
        at, rot = (0.0, 0.0, 0.2), (0.78, 0, 0.3)
        start(at, 7.6, rot, plane=GROUND, mode='CIRCLE')
        say("Draw a shape, pull it up")
        disc = radial('CIRCLE', (0.0, 0.0), 2.0, 0.0, GROUND, (-2.6, -2.2))()
        extrude(disc, GROUND, 0.4, n=10, hold=2)
        say("Add a hole", "H")
        back_to_draw('CIRCLE', [disc])
        hole = radial('CIRCLE', (0.0, -1.4), 0.3, 0.0, GROUND, (1.2, -2.6), n=8, r0=0.1)()
        extrude(hole, GROUND, 0.4, n=4, h0=0.4, rings=[disc], hold=4)
        say("Repeat it round a centre", "R")
        repeat_on('ROUND', hole, GROUND, [disc], (1, None), 0.4, ((0.9, -1.0), (0.0, 0.0)), repeat_count=6)
        say("More copies", "Wheel")
        steps("repeat_count", (7, 8, 9, 10))
        add(lambda: cursor.update(down=True), 3)
        build_now(lambda: ms.paint(ms.build(disc, 0.4, rings=[hole], bevel=0.03, free_only=False,
                                            repeat={"mode": 'ROUND', "count": 10, "from": 1, "to": 2}), BLUE), 4)
        say("A ring of holes, all in one shape")
        orbit(at, 7.6, 7.0, rot, (0.95, 0, 0.8), 24, hold=10)

        settings.sides = 6
        at2, rot2 = (1.7, 1.45, 0.1), (0.72, 0, 0.25)
        start(at2, 8.4, rot2, plane=GROUND, mode='POLYGON')
        say("Or repeat a shape in a row")
        hexagon = radial('POLYGON', (0.0, 0.0), 0.5, math.pi / 2, GROUND, (-1.4, -1.0), n=10)()
        extrude(hexagon, GROUND, 0.3, n=8, hold=2, aside=(0.9, -0.7))
        say("Press it again for a row", "R")
        step = math.sqrt(3) * 0.5 + 0.1
        repeat_on('ROW', hexagon, GROUND, [], (0, None), 0.3, ((0.5, -0.3), (step, 0.0)), repeat_count=4)
        steps("repeat_count", (5,))
        say("More rows make a grid", "Shift Wheel")
        steps("repeat_rows", (2, 3, 4))
        grid = {"mode": 'ROW', "count": 5, "offset": (step, 0.0), "rows": 4, "row_spacing": step * math.sqrt(3) / 2}
        build_now(lambda: ms.paint(ms.build(hexagon, 0.3, bevel=0.03, free_only=False,
                                            repeat={**grid, "row_spacing": step + 0.13}), YELLOW), 8)
        say("Stagger in the redo panel: a honeycomb")

        def honeycomb():
            ms.clear_scene()
            ms.paint(ms.build(hexagon, 0.3, bevel=0.03, free_only=False, repeat={**grid, "stagger": True}), YELLOW)
        build_now(honeycomb, 8)
        orbit(at2, 8.4, 7.8, rot2, (0.9, 0, 0.7), 24, hold=10)

        at3, rot3 = (0.0, 0.0, 0.1), (0.72, 0, 0.2)
        start(at3, 7.2, rot3, plane=GROUND, mode='ELLIPSE')
        say("One petal")
        drag_box('ELLIPSE', (-0.25, -0.42), (2.0, 0.42), GROUND, (-1.2, -1.6), n=10)
        petal = sd.box_shape('ELLIPSE', (-0.25, -0.42), (2.0, 0.42), settings)
        extrude(petal, GROUND, 0.35, n=8, hold=2, aside=(0.6, -1.4))
        say("Copies that overlap become one piece", "R")
        repeat_on('ROUND', petal, GROUND, [], (0, None), 0.35, ((1.0, -1.4), (0.0, 0.0)), repeat_count=6)
        steps("repeat_count", (7, 8))
        build_now(lambda: ms.paint(ms.build(petal, 0.35, bevel=0.04, free_only=False,
                                            repeat={"mode": 'ROUND', "count": 8}), PINK), 6)
        orbit(at3, 7.2, 6.8, rot3, (0.95, 0, 0.9), 34)

    def clip_hollow():
        """W while pulling up: a box, a cutter open right through, a tapered cup."""
        settings.corner_radius = 0.35
        settings.star_points, settings.star_inner = 5, 0.5
        at, rot = (0.0, 0.1, 0.35), (0.85, 0, 0.06)
        start(at, 8.6, rot, plane=GROUND, mode='ROUNDED')
        say("Draw a box, pull it up")
        drag_box('ROUNDED', (-3.6, -0.95), (-1.1, 0.95), GROUND, (-4.4, -2.0), n=10)
        tray = sd.box_shape('ROUNDED', (-3.6, -0.95), (-1.1, 0.95), settings)
        extrude(tray, GROUND, 1.0, n=12, hold=4, aside=(1.7, -1.2))
        say("Hollow it out", "W")
        add(lambda: state(use_wall=True, wall=0.14, floor=0.14), 22)
        build_now(lambda: ms.paint(ms.build(tray, 1.0, bevel=0.025, free_only=False, wall=0.14, floor=0.14), BLUE), 10)
        say("Walls as thick as you like, all the way round")
        wait(20)
        say("Open at both ends, like a cookie cutter")
        overlay(plane=GROUND, mode='STAR')
        star = radial('STAR', (0.45, 0.0), 1.2, math.pi / 2, GROUND, (-0.8, -1.8), n=10)
        say("Floor at 0: open right through")
        add(lambda: state(use_wall=True, wall=0.1, floor=0.0))
        extrude(star, GROUND, 0.7, n=12, hold=10, aside=(1.3, -1.3))
        build_now(lambda: ms.paint(ms.build(sd.radial_shape('STAR', (0.45, 0.0), 1.2, math.pi / 2, settings), 0.7,
                                            bevel=0.02, free_only=False, wall=0.1, floor=0.0), YELLOW), 8)
        say("A circle, hollow and tapered")
        overlay(plane=GROUND, mode='CIRCLE')
        cup = radial('CIRCLE', (2.9, 0.0), 0.75, 0.0, GROUND, (1.8, -1.8), n=8)
        say("Taper it into a cup", "Wheel")
        add(lambda: state(use_wall=True, wall=0.12, floor=0.15))
        extrude(cup, GROUND, 1.3, n=12, taper=(1.0, 1.35), hold=8, aside=(1.2, -1.2))
        build_now(lambda: ms.paint(ms.build(sd.radial_shape('CIRCLE', (2.9, 0.0), 0.75, 0.0, settings), 1.3,
                                            taper=1.35, bevel=0.025, free_only=False, wall=0.12, floor=0.15), PINK), 6)
        say("Boxes, cutters, cups, ready to print")
        orbit(at, 8.6, 8.2, rot, (0.66, 0, 0.5), 40)

    def clip_mirror():
        """M: draw half a fox's face, get the other half; an eye gets its twin."""
        at, rot = (0.0, 0.25, 0.0), (0.62, 0, 0.18)
        line = (0.0, 0.7)
        half = [corner(0.0, 0.7), corner(1.25, 1.95),
                smooth(1.45, 0.4, (1.55, 0.95), (1.35, -0.15)),
                smooth(0.55, -0.85, (0.95, -0.55), (0.25, -1.1)),
                corner(0.0, -1.35)]
        whole = sd.mirror_outline(half, 'X', line)

        def mirror_on():
            settings.mirror = 'X'
        start(at, 6.6, rot, plane=GROUND, mode='OUTLINE', setup=mirror_on, mirror_at=line)
        say("Mirror", "M")
        add(lambda: settings.__setattr__("mirror", 'X'), 10)
        say("Draw half, from the line and back")
        draw_outline(half, GROUND, (-0.9, -1.6), close=False)
        wait(10)
        say("Pull it up")
        extrude(whole, GROUND, 0.3, n=12, hold=4)
        say("An eye gets its twin", "H")
        back_to_draw('ELLIPSE', [whole])
        drag_box('ELLIPSE', (0.3, 0.05), (0.85, 0.42), GROUND, (1.3, -0.6))
        eye = sd.box_shape('ELLIPSE', (0.3, 0.05), (0.85, 0.42), settings)
        twin = sd.mirror_points(eye, 'X', line)
        wait(10)
        extrude(eye, GROUND, 0.35, n=10, h0=0.3, rings=[whole, twin], hold=6)
        build_now(lambda: ms.paint(ms.build(whole, 0.35, rings=[eye, twin], bevel=0.03, free_only=False)), 6)
        say("Draw half, get the whole shape")
        orbit(at, 6.6, 6.0, rot, (0.95, 0, 0.85), 40)

    def clip_text():
        """Text on the ground, cut into a block, wrapped round a mug."""
        at, rot = (0.0, 0.0, 0.3), (0.85, 0, 0.25)
        settings.text = "Shape Draw"
        start(at, 7.6, rot, plane=GROUND, mode='TEXT')
        say("Text: type the words, drag a box")
        drag_box('TEXT', (-3.0, -0.75), (3.0, 0.75), GROUND, (-3.8, -2.0), n=18, body="Shape Draw")
        words = sd.text_in_box("Shape Draw", None, (-3.0, -0.75), (3.0, 0.75))
        wait(6)
        say("Letters and their holes, pulled up")
        extrude(words[0], GROUND, 0.4, n=14, rings=words[1:], hold=6)
        build_now(lambda: ms.paint(ms.build(words[0], 0.4, rings=words[1:], bevel=0.02, free_only=True)), 4)
        orbit(at, 7.6, 7.2, rot, (1.0, 0, 0.65), 24, hold=10)

        # cut into a block
        top = (Vector((0, 0, 1.0)), Vector((0, 0, 1)), Vector((1, 0, 0)))
        face = [Vector(v) for v in ((-3, -1.2, 1), (3, -1.2, 1), (3, 1.2, 1), (-3, 1.2, 1))]

        def block():
            b = ms.box("Block", (6, 2.4, 1), (0, 0, 0.5))
            b.active_material = ms.material("Ball", (0.32, 0.42, 0.55))
        start((0.0, 0.0, 0.8), 7.4, (0.72, 0, 0.2), setup=block, plane=top, mode='TEXT', locked_face=face,
              locked_target="Block", attach='CUT')
        say("Cut into an object")
        drag_box('TEXT', (-2.5, -0.7), (2.5, 0.7), top, (-3.2, -1.6), n=14, body="CUT IN")
        cut = sd.text_in_box("CUT IN", None, (-2.5, -0.7), (2.5, 0.7))
        extrude(cut[0], top, -0.2, n=10, rings=cut[1:], hold=4)
        build_now(lambda: ms.build(cut[0], -0.2, origin=(0, 0, 1.0), rings=cut[1:], attach='CUT', target="Block"),
                  6)
        orbit((0.0, 0.0, 0.8), 7.4, 6.8, (0.72, 0, 0.2), (0.6, 0, -0.25), 24, hold=10)

        # wrapped round a mug
        face_dir = Vector((0.0, -1.0, 0.0))
        side = {}

        def mug():
            bpy.ops.mesh.primitive_cylinder_add(radius=1.2, depth=2.4, vertices=96, location=(0, 0, 1.2))
            c = bpy.context.active_object
            c.name = "Mug"
            for p in c.data.polygons:
                p.use_smooth = len(p.vertices) == 4
            c.active_material = ms.material("Ball", (0.32, 0.42, 0.55))
            c.select_set(False)
            side["plane"] = (Vector((0, 0, 1.2)) + face_dir * 1.2, face_dir, Vector((1, 0, 0)))
            side["wrap"] = ms.wrapped_on(c, side["plane"])
        start((0.0, -0.6, 1.2), 6.4, (1.35, 0, 0.0), setup=mug, plane=lambda: side["plane"], mode='TEXT',
              locked_target="Mug", wrapper=lambda: side["wrap"]["wrapper"], smap=lambda: side["wrap"]["smap"],
              wrap_anchor=(0.0, 0.0))
        settings.text = "HELLO"
        say("Wrapped round a curved object")
        mug_plane = (Vector((0, -1.2, 1.2)), face_dir, Vector((1, 0, 0)))
        drag_box('TEXT', (-1.1, -0.35), (1.1, 0.35), mug_plane, (-1.6, -1.2), n=14, body="HELLO")
        hello = sd.text_in_box("HELLO", None, (-1.1, -0.35), (1.1, 0.35))
        extrude(hello[0], mug_plane, 0.12, n=10, rings=hello[1:], hold=4, aside=(1.2, -0.9))
        build_now(lambda: ms.paint(ms.build(hello[0], 0.12, origin=(0, -1.2, 1.2), normal=(0, -1, 0),
                                            xaxis=(1, 0, 0), rings=hello[1:], target="Mug", attach='PARENT',
                                            bevel=0.01, free_only=True)), 6)
        orbit((0.0, 0.0, 1.2), 6.4, 6.0, (1.35, 0, 0.0), (1.22, 0, 0.5), 40)

    def clip_wrap():
        """A star on a ball (wheel adds points), a slot over a cylinder's rim."""
        radius = 2.0
        top = (Vector((0, 0, radius)), Vector((0, 0, 1)), Vector((1, 0, 0)))
        ball = {}

        def make_ball():
            b = ms.ball("Ball", radius, (0, 0, 0))
            b.select_set(False)
            ball["ob"] = b
            ball["wrap"] = ms.wrapped_on(b, top)
            settings.star_points, settings.star_inner = 5, 0.48
        at, rot = (0.0, -0.2, 1.45), (0.78, 0, 0.35)
        start(at, 4.6, rot, setup=make_ball, plane=top, mode='STAR', locked_target="Ball",
              wrapper=lambda: ball["wrap"]["wrapper"], smap=lambda: ball["wrap"]["smap"], wrap_anchor=(0.0, 0.0))
        say("Wraps onto curved objects")
        ang = math.pi / 2 + 0.35
        star = radial('STAR', (0.0, 0.0), 0.85, ang, top, (-1.6, -1.4), r0=0.2)
        say("More points", "Wheel")
        count("star_points", (6, 7), 'STAR', (0.0, 0.0), 0.85, ang)
        say("Base Fillet: a rounded foot")
        extrude(star, top, 0.25, n=14, hold=8, aside=(1.5, -1.3))
        build_now(lambda: ms.paint(ms.build(sd.radial_shape('STAR', (0.0, 0.0), 0.85, ang, settings), 0.25,
                                            origin=(0, 0, radius), target="Ball", attach='PARENT',
                                            bevel=0.025, fillet=0.06)), 8)
        orbit(at, 4.6, 4.3, rot, (0.88, 0, 1.25), 30, hold=12)

        cyl_top = (Vector((0, 0, 2.0)), Vector((0, 0, 1)), Vector((1, 0, 0)))
        cyl = {}

        def make_cyl():
            bpy.ops.mesh.primitive_cylinder_add(radius=1.0, depth=2.0, vertices=48, location=(0, 0, 1))
            c = bpy.context.active_object
            c.name = "Cylinder"
            c.active_material = ms.material("Ball", (0.32, 0.42, 0.55))
            c.select_set(False)
            cyl["wrap"] = ms.wrapped_on(c, cyl_top)
        at2, rot2 = (0.0, -0.4, 1.4), (1.0, 0, 0.45)
        start(at2, 6.2, rot2, setup=make_cyl, plane=cyl_top, mode='SLOT', locked_target="Cylinder",
              wrapper=lambda: cyl["wrap"]["wrapper"], smap=lambda: cyl["wrap"]["smap"], wrap_anchor=(0.0, 0.0))
        say("Over the rim and down the side")
        a, b = (-0.35, 0.6), (0.35, -1.7)
        drag_box('SLOT', a, b, cyl_top, (-1.4, 1.4), n=18)
        slot = sd.box_shape('SLOT', a, b, settings)
        extrude(slot, cyl_top, 0.2, n=10, hold=6, aside=(1.4, 0.6))
        build_now(lambda: ms.paint(ms.build(slot, 0.2, origin=(0, 0, 2.0), target="Cylinder", attach='PARENT',
                                            bevel=0.025, free_only=True), GREEN), 8)
        orbit(at2, 6.2, 5.8, rot2, (1.1, 0, -0.35), 30, hold=20)

    def clip_angle():
        """Draw On: a star cut right through a ball from the view, a panel on the 3D cursor's slant."""
        def facing(rot, at=(0, 0, 0)):
            turn = Euler(rot).to_matrix()
            return Vector(at), turn.col[2].copy(), turn.col[0].copy()

        def between(a, b, t):
            return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))
        settings.star_points, settings.star_inner = 5, 0.5
        at, r0, r1, r2 = (0.0, 0.0, 0.0), (1.25, 0, -0.5), (1.05, 0, 0.35), (0.95, 0, 1.15)
        start(at, 6.4, r0, setup=lambda: ms.ball("Ball", 1.5, (0, 0, 0)).select_set(True),
              hover_plane=facing(r0), hover=(0.0, 0.0))
        say("Draw On: View. The grid faces you")
        for f in range(31):
            def turn(t=ease(f / 30)):
                rot = between(r0, r1, t)
                ms.view(at, 6.4, rot)
                xy = lerp((-1.0, -1.25), (-1.2, -1.0), t)
                cursor.update(xy=xy, plane=facing(rot), down=False)
                state(hover_plane=facing(rot), hover=xy)
            add(turn, 6 if f == 30 else 0)
        plane = facing(r1)
        say("Attach: Cut, into the selected object")
        overlay(plane=plane, mode='STAR', attach='CUT', free_plane=True, locked_target="Ball")
        star = radial('STAR', (0.0, 0.0), 0.95, math.pi / 2, plane, (-1.2, -1.0))
        wait(4)
        say("Both ways, and turn the view as you pull", "B")
        add(lambda: state(cur_symmetric=True))
        extrude(star, plane, 2.0, n=34, hold=10, aside=(1.9, -1.1),
                also=lambda t: ms.view(at, 6.4 + 0.8 * t, between(r1, r2, t)))
        build_now(lambda: ms.build(sd.radial_shape('STAR', (0.0, 0.0), 0.95, math.pi / 2, settings), 2.0,
                                   origin=plane[0], normal=plane[1], xaxis=plane[2], attach='CUT', target="Ball",
                                   symmetric=True, free_plane=True), 8)
        say("Cut right through, from any side")
        orbit(at, 7.2, 6.2, r2, r1, 26, hold=20)

        # a panel on a post, drawn on the slant of the 3D cursor
        top, lean = Vector((0, 0, 2.0)), 0.75
        at2, rot = (0.0, 0.0, 1.35), (1.12, 0, 0.55)

        def slant(t=1.0, up=0.0):
            o, n, x = facing((lean * t, 0, 0), top)
            return o + n * up, n, x

        def post():
            grey = (0.32, 0.42, 0.55)
            for r, h in ((0.75, 0.14), (0.13, 2.02)):
                ms.paint(ms.build(ms.circle(0, 0, r), h, bevel=0.03, free_only=True), grey)
            bpy.ops.object.select_all(action='DESELECT')
            bpy.context.scene.cursor.location, bpy.context.scene.cursor.rotation_euler = top, (0, 0, 0)
            ms.ui()[1].spaces.active.overlay.show_cursor = True
        start(at2, 8.0, rot, setup=post, hover_plane=slant(0.0), hover=(-1.5, -1.0))
        say("Draw On: 3D Cursor")
        add(lambda: cursor.update(xy=(-1.5, -1.0), plane=slant(0.0), down=False), 14)
        say("Turn the cursor to any angle")
        for f in range(1, 21):
            def tip(t=ease(f / 20)):
                bpy.context.scene.cursor.rotation_euler = (lean * t, 0, 0)
                cursor.update(plane=slant(t))
                state(hover_plane=slant(t))
            add(tip, 6 if f == 20 else 0)
        say("Then draw on its slant")
        settings.corner_radius = 0.15
        a, b = (-1.5, -1.0), (1.5, 1.0)
        overlay(plane=slant(), mode='ROUNDED', free_plane=True)
        drag_box('ROUNDED', a, b, slant(), (-1.9, -1.3), n=14)
        panel = sd.box_shape('ROUNDED', a, b, settings)
        extrude(panel, slant(), 0.15, n=10, hold=4, aside=(1.9, -0.8))

        def make_panel():
            o, n, x = slant()
            ms.paint(ms.build(panel, 0.15, origin=o, normal=n, xaxis=x, bevel=0.03, free_only=False,
                              free_plane=True), (0.80, 0.82, 0.86))
            ms.ui()[1].spaces.active.overlay.show_cursor = False
        build_now(make_panel, 6)
        say("Snap grid and shapes follow the slant")
        face = slant(up=0.15)
        overlay(plane=face, mode='RECT')
        cell_a, cell_b = (-1.36, -0.86), (-0.74, -0.34)
        drag_box('RECT', cell_a, cell_b, face, (-1.9, -1.3), n=8)
        cell = sd.box_shape('RECT', cell_a, cell_b, settings)
        extrude(cell, face, 0.05, n=4, hold=2, aside=(0.6, -0.5))
        say("Repeat it: a solar panel", "R")
        repeat_on('ROW', cell, face, [], (0, None), 0.05, ((-0.7, -0.7), (-0.35, -0.6)), n=8, hold=4, repeat_count=4)
        steps("repeat_rows", (2, 3), hold=5)
        build_now(lambda: ms.paint(ms.build(cell, 0.05, origin=face[0], normal=face[1], xaxis=face[2], bevel=0.015,
                                            free_only=True, repeat={"mode": 'ROW', "count": 4, "offset": (0.7, 0.0),
                                                                    "rows": 3, "row_spacing": 0.6}),
                                   (0.16, 0.28, 0.62)), 6)
        say("Draw at any angle")
        orbit(at2, 8.0, 7.2, rot, (1.0, 0, -0.3), 28, hold=32)

    def clip_edit():
        """Edit Mode: push in to cut, pull out to join, and carry on with the new faces."""
        import bmesh
        size, high = (4.4, 2.6), 1.5
        x1, y1 = size[0] / 2, size[1] / 2
        top = (Vector((0, 0, high)), Vector((0, 0, 1)), Vector((1, 0, 0)))
        front = (Vector((0, -y1, 0)), Vector((0, -1, 0)), Vector((1, 0, 0)))  # local y is world up
        top_face = [Vector((x, y, high)) for x, y in ((-x1, -y1), (x1, -y1), (x1, y1), (-x1, y1))]
        front_face = [Vector((x, -y1, z)) for x, z in ((-x1, 0), (x1, 0), (x1, high), (-x1, high))]
        at, rot = (0.0, -0.1, 0.8), (0.98, 0, 0.42)
        settings.corner_radius = 0.3
        settings.star_points, settings.star_inner = 5, 0.5
        kept = {}

        def block():
            b = ms.box("Block", (*size, high), (0, 0, high / 2))
            b.active_material = ms.material("Ball", (0.32, 0.42, 0.55))
            bpy.context.view_layer.objects.active = b
            b.select_set(True)
            bpy.context.scene.tool_settings.mesh_select_mode = (False, False, True)
            edit_mode(True)

        def into(points, h, plane):
            """The real thing, straight into the mesh being edited."""
            def fr():
                ms.OVERLAY.hide()
                cursor["xy"] = None
                ms.build(points, h, origin=plane[0], normal=plane[1], xaxis=plane[2], target="Block",
                         resolution=12)
            return fr

        def on(plane, face, mode):
            overlay(plane=plane, locked_face=face, locked_target="Block", mode=mode, editing=True)
        start(at, 8.4, rot, setup=block, plane=top, locked_face=top_face, locked_target="Block", mode='ROUNDED',
              editing=True)
        say("In Edit Mode: draw on the mesh")
        wait(8)
        a, b = (-1.75, -0.8), (0.35, 0.8)
        drag_box('ROUNDED', a, b, top, (-2.6, -1.5), n=12)
        pocket = sd.box_shape('ROUNDED', a, b, settings)
        say("Push in to cut")
        extrude(pocket, top, -0.8, n=14, hold=8, aside=(1.4, -0.6))
        add(into(pocket, -0.8, top), 14)
        say("Pull out to join")
        on(top, top_face, 'CIRCLE')
        c, r = (1.3, 0.0), 0.6
        boss = radial('CIRCLE', c, r, 0.0, top, (0.4, -1.1), n=10)()
        extrude(boss, top, 0.75, n=14, hold=6, aside=(1.0, -0.8))
        add(into(boss, 0.75, top), 14)

        def shaped(inset, push):
            """The boss's top, inset and pushed down (from the mesh as it was, each frame)."""
            me = bpy.data.objects["Block"].data
            bm = bmesh.from_edit_mesh(me)
            if "mesh" not in kept:
                kept["mesh"] = bpy.data.meshes.new("kept")
                bm.to_mesh(kept["mesh"])
            bm.clear()
            bm.from_mesh(kept["mesh"])
            for f in bm.faces:
                f.select_set(False)
            cap = max(bm.faces, key=lambda f: f.calc_center_median().z)
            if inset:
                bmesh.ops.inset_region(bm, faces=[cap], thickness=inset, use_even_offset=True)
            if push:
                out = bmesh.ops.extrude_face_region(bm, geom=[cap])["geom"]
                bmesh.ops.delete(bm, geom=[cap], context='FACES_ONLY')
                bmesh.ops.translate(bm, vec=(0, 0, -push), verts=[v for v in out if isinstance(v, bmesh.types.BMVert)])
                cap = next(g for g in out if isinstance(g, bmesh.types.BMFace))
            cap.select_set(True)
            bmesh.update_edit_mesh(me, loop_triangles=True, destructive=True)
        say("Then carry on: inset", "I")
        for f in range(11):
            add(lambda t=ease(f / 10): shaped(0.14 * t, 0.0), 4 if f == 10 else 0)
        say("and extrude", "E")
        for f in range(1, 13):
            add(lambda t=ease(f / 12): shaped(0.14, 0.55 * t), 10 if f == 12 else 0)
        say("Any shape, on any face")
        on(front, front_face, 'STAR')
        star = radial('STAR', (-0.7, 0.68), 0.5, math.pi / 2, front, (-1.6, -0.2), n=10, r0=0.08)()
        extrude(star, front, -0.25, n=8, hold=5, aside=(0.9, -0.4))
        add(into(star, -0.25, front), 10)
        say("All one mesh, still in Edit Mode")
        orbit(at, 8.4, 7.4, rot, (0.86, 0, -0.35), 44)

    makers = {"draw": clip_draw, "shapes": clip_shapes, "holes": clip_holes, "repeat": clip_repeat,
              "hollow": clip_hollow, "mirror": clip_mirror, "text": clip_text, "wrap": clip_wrap, "angle": clip_angle,
              "edit": clip_edit}

    # -- capture loop ----------------------------------------------------------
    queue = list(names)
    run = {"name": None, "i": -1, "phase": "setup"}
    bpy.context.preferences.view.show_splash = False
    bpy.context.preferences.view.show_tooltips = False  # the real mouse may rest on the toolbar

    def next_clip():
        if not queue:
            return False
        run["name"] = queue.pop(0)
        clip["frames"], clip["holds"] = [], {}
        cap.update(text="", key="")
        settings.mode, settings.mirror = 'OUTLINE', 'OFF'
        makers[run["name"]]()
        folder = os.path.join(FRAMES, run["name"])
        if os.path.isdir(folder):
            shutil.rmtree(folder)
        os.makedirs(folder)
        run["i"] = -1
        return True

    def finish_clip():
        with open(os.path.join(FRAMES, run["name"], "holds.txt"), "w") as fh:
            fh.write(repr(clip["holds"]))
        print("CLIP_OK", run["name"], len(clip["frames"]), flush=True)

    def tick():
        try:
            if run["phase"] == "setup":  # once the window is up
                ms.setup_ui()
                space = ms.ui()[1].spaces.active
                space.shading.show_shadows = False  # Workbench's stencil shadows streak across big caps
                space.overlay.show_axis_x = space.overlay.show_axis_y = False
                bpy.types.SpaceView3D.draw_handler_add(draw_overlay, (), 'WINDOW', 'POST_PIXEL')
                run["phase"] = "apply" if next_clip() else "done"
                return 1.0
            if run["phase"] == "apply":
                run["i"] += 1
                if run["i"] >= len(clip["frames"]):
                    finish_clip()
                    run["phase"] = "apply" if next_clip() else "done"
                    return 0.2
                clip["frames"][run["i"]]()
                for a in ms.ui()[0].screen.areas:
                    a.tag_redraw()
                run["phase"] = "capture"
                return 0.04
            if run["phase"] == "capture":
                win, area, _region = ms.ui()
                with bpy.context.temp_override(window=win, area=area):
                    bpy.ops.screen.screenshot_area(
                        filepath=os.path.join(FRAMES, run["name"], f"{run['i']:04d}.png"))
                run["phase"] = "apply"
                return 0.01
            print("FRAMES_OK", flush=True)
            os._exit(0)  # quit without writing a session-recovery file over the user's own
        except Exception:
            import traceback
            traceback.print_exc()
            sys.stdout.flush()
            os._exit(1)

    bpy.app.timers.register(tick, first_interval=1.5)


def encode(listing, out, width=1920):
    """Blender's own video encoder: an image strip of the listed frames, rendered to MP4."""
    import bpy
    files = [ln.strip() for ln in open(listing, encoding="utf-8") if ln.strip()]
    sc = bpy.context.scene
    sc.render.resolution_x, sc.render.resolution_y = width, width * 9 // 16
    sc.render.resolution_percentage = 100
    sc.render.fps, sc.render.fps_base = FPS, 1.0
    sc.view_settings.view_transform = 'Standard'
    sc.view_settings.look = 'None'
    se = sc.sequence_editor_create()
    strips = se.strips if hasattr(se, "strips") else se.sequences
    runs = []  # (folder, [file names]) for each run of frames from one folder
    for f in files:
        d, n = os.path.split(f)
        if runs and runs[-1][0] == d:
            runs[-1][1].append(n)
        else:
            runs.append((d, [n]))
    at = 1
    for k, (d, ns) in enumerate(runs):
        st = strips.new_image(name=f"clip{k}", filepath=os.path.join(d, ns[0]), channel=1 + k % 2, frame_start=at,
                              fit_method='FIT')  # the whole picture, at any width (the default crops it)
        for n in ns[1:]:
            st.elements.append(n)
        at += len(ns)
    sc.frame_start, sc.frame_end = 1, len(files)
    im = sc.render.image_settings
    if hasattr(im, "media_type"):
        im.media_type = 'VIDEO'
    im.file_format = 'FFMPEG'
    ff = sc.render.ffmpeg
    ff.format, ff.codec = 'MPEG4', 'H264'
    ff.constant_rate_factor = 'HIGH' if width >= 1920 else 'VERYLOW'  # the small one has to stay under 10 MB
    ff.ffmpeg_preset = 'GOOD' if width >= 1920 else 'BEST'
    ff.audio_codec = 'NONE'
    sc.render.use_file_extension = False
    sc.render.filepath = out
    bpy.ops.render.render(animation=True)
    print("ENCODE_OK", out, flush=True)


# ---------------------------------------------------------------------------
# Plain Python: run Blender, then build the GIFs and videos
# ---------------------------------------------------------------------------

def frames_of(name):
    folder = os.path.join(FRAMES, name)
    names = sorted(f for f in os.listdir(folder) if f.endswith(".png"))
    holds = eval(open(os.path.join(folder, "holds.txt")).read())  # our own repr of a dict
    return [os.path.join(folder, n) for n in names], holds


def to_16x9(path, width):
    from PIL import Image
    im = Image.open(path).convert("RGB")
    w, h = im.size
    if w * 9 >= h * 16:
        tw, th = h * 16 // 9, h
    else:
        tw, th = w, w * 9 // 16
    im = im.crop((0, 0, tw, th))  # from the top-left, keeping the toolbar whole
    return im.resize((width, width * 9 // 16), Image.LANCZOS)


def make_gif(name):
    from PIL import Image
    paths, holds = frames_of(name)
    keep, durs = [], []
    for i, p in enumerate(paths):  # 15 a second: every other frame, unless it's held
        d = (1 + holds.get(i, 0)) * 1000 / FPS
        if i % 2 == 1 and not holds.get(i) and keep:
            durs[-1] += d
            continue
        keep.append(p)
        durs.append(d)
    imgs = [to_16x9(p, GIF_WIDTH) for p in keep]
    h = imgs[0].size[1]
    picks = [int(len(imgs) * k / 10) for k in range(10)] + [len(imgs) - 1]
    sample = Image.new("RGB", (GIF_WIDTH, h * len(picks)))
    for k, idx in enumerate(picks):
        sample.paste(imgs[idx], (0, k * h))
    pal = sample.quantize(colors=255, method=Image.Quantize.MEDIANCUT)
    frames = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in imgs]
    out = os.path.join(OUT, f"{name}.gif")
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=[round(d) for d in durs],
                   loop=0, optimize=False, disposal=1)
    print(f"wrote {out}: {len(frames)} frames, {sum(durs) / 1000:.1f} s, {os.path.getsize(out) / 1e6:.2f} MB")


def video_frames(name):
    """Each frame at 1920 x 1080 (as JPEG, to keep the folder small), held frames listed again."""
    paths, holds = frames_of(name)
    folder = os.path.join(FRAMES, name, "hd")
    os.makedirs(folder, exist_ok=True)
    listed = []
    for i, p in enumerate(paths):
        dst = os.path.join(folder, os.path.basename(p)[:-4] + ".jpg")
        to_16x9(p, 1920).save(dst, quality=94)
        listed += [dst] * (1 + holds.get(i, 0))
    return listed


def make_video(blender, listed, out, width=1920):
    listing = os.path.join(FRAMES, os.path.basename(out) + ".txt")
    with open(listing, "w", encoding="utf-8") as fh:
        fh.write("\n".join(listed))
    env = dict(os.environ, SHAPE_DRAW_ENCODE=listing, SHAPE_DRAW_ENCODE_OUT=out, SHAPE_DRAW_ENCODE_WIDTH=str(width))
    res = subprocess.run([blender, "--background", "--factory-startup", "--python", os.path.abspath(__file__)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    if "ENCODE_OK" not in res.stdout:
        print(res.stdout[-2000:], res.stderr[-2000:])
        sys.exit(f"Blender didn't encode {out}")
    print(f"wrote {out}: {len(listed) / FPS:.1f} s, {os.path.getsize(out) / 1e6:.2f} MB")


def main():
    sys.path.insert(0, os.path.dirname(HERE))
    from make import find_blender
    blender = find_blender()
    names = [n for n in sys.argv[1:] if n in ORDER] or ORDER
    # three Blenders share the capturing; then the GIFs and videos are made a few at a time
    groups = [g for g in (names[k::3] for k in range(3)) if g]
    runs = [subprocess.Popen([blender, "--factory-startup", "--window-geometry", "0", "0", "1920", "1080",
                              "--python", os.path.abspath(__file__)], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                             env=dict(os.environ, SHAPE_DRAW_CLIPS=",".join(g))) for g in groups]
    outs = [r.communicate()[0] for r in runs]
    for out in outs:
        if "FRAMES_OK" not in out or "Shape Draw overlay error" in out:
            print(out[-4000:])
            sys.exit("Blender didn't finish capturing the frames")
    os.makedirs(OUT, exist_ok=True)

    def finish(name):
        make_gif(name)
        listed = video_frames(name)
        make_video(blender, listed, os.path.join(OUT, f"{name}.mp4"))
        return listed

    with ThreadPoolExecutor(3) as pool:
        reel = [f for listed in pool.map(finish, names) for f in listed]
        if names == ORDER:
            # and a smaller copy for GitHub's own video player, which takes 10 MB on a free account
            jobs = [pool.submit(make_video, blender, reel, os.path.join(OUT, out), width)
                    for out, width in (("showreel.mp4", 1920), ("showreel-720p.mp4", 1280))]
            for j in jobs:
                j.result()
    shutil.rmtree(FRAMES)


if IN_BLENDER:
    if os.environ.get("SHAPE_DRAW_ENCODE"):
        encode(os.environ["SHAPE_DRAW_ENCODE"], os.environ["SHAPE_DRAW_ENCODE_OUT"],
               int(os.environ.get("SHAPE_DRAW_ENCODE_WIDTH", "1920")))
    else:
        capture([n for n in os.environ.get("SHAPE_DRAW_CLIPS", ",".join(ORDER)).split(",") if n])
elif __name__ == "__main__":
    main()
